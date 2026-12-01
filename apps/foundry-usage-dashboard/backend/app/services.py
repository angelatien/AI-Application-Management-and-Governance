"""Data providers and shaping logic.

Two providers implement the same interface:
  * LiveProvider — runs KQL against Log Analytics (real Foundry telemetry)
  * DemoProvider — deterministic synthetic data (no Azure required)

The FastAPI layer picks one based on configuration.
"""
import datetime as dt
import json
from collections import defaultdict

from . import demo_data, kql
from .config import (budget_for_sop, estimate_cost, settings, step_def_for,
                     tier_for_model)


# --------------------------------------------------------------------------
# shared shaping helpers (operate on "run rows": one dict per agent run)
# --------------------------------------------------------------------------

def _extract_message_text(raw) -> str:
    """Flatten a `gen_ai.input.messages` / `gen_ai.output.messages` JSON
    value into plain text. SDKs vary between a plain string `content` and a
    `parts: [{type, content}]` list, so this handles both."""
    if not raw:
        return ""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return str(raw)
    if isinstance(data, str):
        return data
    if not isinstance(data, list):
        return str(data)

    def part_text(part):
        if isinstance(part, str):
            return part
        if isinstance(part, dict):
            return part.get("content") or part.get("text") or ""
        return ""

    lines = []
    for msg in data:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role", "")
        content = msg.get("content", msg.get("parts"))
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text = " ".join(t for t in (part_text(p) for p in content) if t)
        else:
            text = ""
        if text:
            lines.append(f"{role}: {text}" if role else text)
    return "\n".join(lines)


def _as_list(v) -> list:
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.strip().startswith("["):
        try:
            return json.loads(v)
        except ValueError:
            return []
    return []


def build_sankey(runs: list[dict], max_users: int = 6) -> dict:
    """Fold run rows into 4-layer Sankey: user -> agent -> tool -> outcome."""
    user_totals = defaultdict(int)
    for r in runs:
        user_totals[r.get("userId") or "unknown"] += 1
    top_users = {u for u, _ in sorted(user_totals.items(),
                                      key=lambda kv: -kv[1])[:max_users]}

    def user_node(u):
        return u if u in top_users else "Other users"

    links = defaultdict(int)
    nodes = {}

    def nid(name, layer):
        key = (name, layer)
        if key not in nodes:
            nodes[key] = {"name": name, "layer": layer}
        return key

    for r in runs:
        u = user_node(r.get("userId") or "unknown")
        agent = r.get("agent") or "Unknown agent"
        tools = _as_list(r.get("toolSeq"))
        outcome = "Success" if r.get("runOk") else "Failed"
        links[(nid(u, 0), nid(agent, 1))] += 1
        if tools:
            first = tools[0]
            links[(nid(agent, 1), nid(first, 2))] += 1
            links[(nid(first, 2), nid(outcome, 3))] += 1
        else:
            links[(nid(agent, 1), nid("Direct answer", 2))] += 1
            links[(nid("Direct answer", 2), nid(outcome, 3))] += 1

    ordered = sorted(nodes.values(), key=lambda n: (n["layer"], n["name"]))
    index = {(n["name"], n["layer"]): i for i, n in enumerate(ordered)}
    return {
        "nodes": ordered,
        "links": [
            {"source": index[s], "target": index[t], "value": v}
            for (s, t), v in links.items()
        ],
    }


def build_top_paths(runs: list[dict], limit: int = 8) -> list[dict]:
    """Rank distinct workflow paths: agent -> tool sequence -> answer."""
    groups = defaultdict(list)
    for r in runs:
        tools = _as_list(r.get("toolSeq"))
        key = (r.get("agent") or "Unknown agent", tuple(dict.fromkeys(tools)))
        groups[key].append(r)

    paths = []
    for (agent, tools), rs in groups.items():
        n = len(rs)
        ok = sum(1 for r in rs if r.get("runOk"))
        durs = [r.get("runDurMs") or 0 for r in rs]
        toks = [r.get("runTokens") or (r.get("inTok", 0) + r.get("outTok", 0))
                for r in rs]
        steps = ["User", agent, *tools, "Answer"] if tools else \
                ["User", agent, "Answer"]
        paths.append({
            "path": steps,
            "runs": n,
            "successRate": round(100.0 * ok / n, 1) if n else 0,
            "avgLatencyMs": round(sum(durs) / n, 0) if n else 0,
            "avgTokens": round(sum(toks) / n, 0) if n else 0,
        })
    paths.sort(key=lambda p: -p["runs"])
    return paths[:limit]


def _f(v) -> float:
    """Float coercion that also maps None/NaN to 0.0 — KQL avg()/percentile()
    over zero rows return NaN, which is truthy and not JSON-serializable."""
    try:
        x = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if x != x else x


def _success_rate(ok, total):
    return round(100.0 * ok / total, 1) if total else 0.0


# --------------------------------------------------------------------------
# run-detail shaping (shared by both providers; bundle shape produced by
# demo_data.demo_run_bundles and _bundles_from_rows below)
# --------------------------------------------------------------------------

def shape_run_steps(sop: str, raw_steps: list[dict]) -> tuple[list[dict], int]:
    steps, alerts = [], 0
    for i, s in enumerate(raw_steps, start=1):
        tool = s.get("tool") or None
        model = s.get("model") or None
        kind = ("tool+model" if tool and model
                else "tool" if s.get("op") == "execute_tool" else "model")
        d = step_def_for(sop, i, tool)
        tokens = (int(s.get("inTok") or 0)) + (int(s.get("outTok") or 0))
        tokens = tokens if tokens > 0 else None
        soft = d.get("soft") if d else None
        if not s.get("ok", True):
            status = "failed"
        elif tokens is not None and soft is not None and tokens > soft:
            status = "soft_exceeded"
            alerts += 1
        else:
            status = "ok"
        steps.append({
            "seq": i,
            "name": (d or {}).get("name") or tool or model or s.get("op") or "",
            "rawName": tool or model or s.get("op") or "",
            "kind": kind,
            "tier": tier_for_model(model) if model else None,
            "durationMs": round(_f(s.get("durMs")), 0),
            "tokens": tokens,
            "softLimit": soft,
            "hardLimit": d.get("hard") if d else None,
            "status": status,
        })
    return steps, alerts


def shape_run_detail(bundle: dict) -> dict:
    steps, alerts = shape_run_steps(bundle["sop"], bundle["steps"])
    total_tokens = sum(s["tokens"] or 0 for s in steps)
    est = sum(estimate_cost(s.get("model") or "",
                            int(s.get("inTok") or 0), int(s.get("outTok") or 0))
              for s in bundle["steps"] if s.get("model"))
    limit = budget_for_sop(bundle["sop"])
    return {
        "operationId": bundle["operationId"],
        "sop": bundle["sop"],
        "user": bundle["user"],
        "startTime": bundle["startTime"],
        "durationMs": bundle["durationMs"],
        "totalTokens": total_tokens,
        "estCost": round(est, 4),
        "status": "success" if bundle["ok"] else "failed",
        "alerts": alerts,
        "budget": {"limit": limit, "used": total_tokens} if limit else None,
        "steps": steps,
    }


def shape_run_summary(bundle: dict) -> dict:
    d = shape_run_detail(bundle)
    return {k: d[k] for k in ("operationId", "sop", "user", "startTime",
                              "durationMs", "totalTokens", "estCost",
                              "status", "alerts")}


def _bundles_from_rows(rows: list[dict]) -> list[dict]:
    """Group kql.RUNS_RECENT / kql.RUN_DETAIL rows (one per child span, run
    header repeated; stepOp empty when a run has no child spans) into
    bundles, newest run first."""
    by_op: dict = {}
    seen: set = set()
    for r in rows:
        b = by_op.setdefault(r.get("OperationId"), {
            "operationId": r.get("OperationId"),
            "sop": r.get("agent") or "Unknown agent",
            "user": r.get("userId") or "unknown",
            "startTime": str(r.get("runStart") or ""),
            "durationMs": round(_f(r.get("runDurMs")), 0),
            "ok": bool(r.get("runOk")),
            "steps": [],
        })
        if r.get("stepOp"):
            # Defensive dedupe: if a run's invoke_agent span fans out (e.g.
            # not fully deduped upstream in KQL), the leftouter join can
            # repeat the same child-span row once per duplicate run row.
            # Skip exact repeats so totals aren't double-counted.
            key = (r.get("OperationId"), r.get("stepTime"), r.get("stepOp"),
                   r.get("tool"), r.get("model"), r.get("inTok"),
                   r.get("outTok"))
            if key in seen:
                continue
            seen.add(key)
            b["steps"].append({
                "op": r.get("stepOp"), "tool": r.get("tool") or "",
                "model": r.get("model") or "",
                "durMs": _f(r.get("stepDurMs")),
                "inTok": int(r.get("inTok") or 0),
                "outTok": int(r.get("outTok") or 0),
                "ok": bool(r.get("stepOk")),
                "time": str(r.get("stepTime") or ""),
            })
    bundles = list(by_op.values())
    for b in bundles:
        b["steps"].sort(key=lambda s: s["time"])
    bundles.sort(key=lambda b: b["startTime"], reverse=True)
    return bundles


# --------------------------------------------------------------------------
# demo provider
# --------------------------------------------------------------------------

class DemoProvider:
    mode = "demo"

    def _runs(self, days):
        return demo_data.demo_raw_runs(days)

    def overview(self, days: int) -> dict:
        runs = self._runs(days)
        daily = defaultdict(lambda: {"runs": 0, "okRuns": 0, "users": set(),
                                     "inputTokens": 0, "outputTokens": 0,
                                     "durs": []})
        models = defaultdict(lambda: {"calls": 0, "inputTokens": 0,
                                      "outputTokens": 0})
        for r in runs:
            day = r["runStart"][:10]
            d = daily[day]
            d["runs"] += 1
            d["okRuns"] += 1 if r["runOk"] else 0
            d["users"].add(r["userId"])
            d["inputTokens"] += r["inTok"]
            d["outputTokens"] += r["outTok"]
            d["durs"].append(r["runDurMs"])
            m = models[r["model"]]
            m["calls"] += 1
            m["inputTokens"] += r["inTok"]
            m["outputTokens"] += r["outTok"]

        daily_rows = []
        for day in sorted(daily):
            d = daily[day]
            daily_rows.append({
                "day": day,
                "runs": d["runs"],
                "okRuns": d["okRuns"],
                "successRate": _success_rate(d["okRuns"], d["runs"]),
                "users": len(d["users"]),
                "inputTokens": d["inputTokens"],
                "outputTokens": d["outputTokens"],
                "tokens": d["inputTokens"] + d["outputTokens"],
                "avgLatencyMs": round(sum(d["durs"]) / len(d["durs"]), 0)
                                if d["durs"] else 0,
            })

        model_rows = [
            {"model": m, **v,
             "estCost": round(estimate_cost(m, v["inputTokens"],
                                            v["outputTokens"]), 2)}
            for m, v in sorted(models.items(),
                               key=lambda kv: -(kv[1]["inputTokens"] +
                                                kv[1]["outputTokens"]))
        ]

        total_in = sum(r["inTok"] for r in runs)
        total_out = sum(r["outTok"] for r in runs)
        ok_runs = sum(1 for r in runs if r["runOk"])
        durs = sorted(r["runDurMs"] for r in runs)
        totals = {
            "runs": len(runs),
            "okRuns": ok_runs,
            "successRate": _success_rate(ok_runs, len(runs)),
            "activeUsers": len({r["userId"] for r in runs
                                if r["userId"] != "unknown"}),
            "agents": len({r["agent"] for r in runs}),
            "inputTokens": total_in,
            "outputTokens": total_out,
            "totalTokens": total_in + total_out,
            "estCost": round(sum(m["estCost"] for m in model_rows), 2),
            "avgLatencyMs": round(sum(durs) / len(durs), 0) if durs else 0,
            "p95LatencyMs": round(durs[int(len(durs) * 0.95) - 1], 0)
                            if durs else 0,
        }
        return {"totals": totals, "daily": daily_rows, "models": model_rows}

    def users(self, days: int) -> dict:
        runs = self._runs(days)
        agg = defaultdict(lambda: {"runs": 0, "okRuns": 0, "toolCalls": 0,
                                   "llmCalls": 0, "inputTokens": 0,
                                   "outputTokens": 0, "durs": [],
                                   "agents": set(), "last": "",
                                   "models": defaultdict(lambda: [0, 0])})
        daily = defaultdict(lambda: defaultdict(lambda: {"tokens": 0,
                                                         "runs": 0}))
        for r in runs:
            a = agg[r["userId"]]
            a["runs"] += 1
            a["okRuns"] += 1 if r["runOk"] else 0
            a["toolCalls"] += len(r["toolSeq"])
            a["llmCalls"] += 1 + len(r["toolSeq"])
            a["inputTokens"] += r["inTok"]
            a["outputTokens"] += r["outTok"]
            a["durs"].append(r["runDurMs"])
            a["agents"].add(r["agent"])
            a["last"] = max(a["last"], r["runStart"])
            a["models"][r["model"]][0] += r["inTok"]
            a["models"][r["model"]][1] += r["outTok"]
            d = daily[r["runStart"][:10]][r["userId"]]
            d["tokens"] += r["inTok"] + r["outTok"]
            d["runs"] += 1

        users = []
        for uid, a in agg.items():
            cost = sum(estimate_cost(m, tin, tout)
                       for m, (tin, tout) in a["models"].items())
            users.append({
                "userId": uid,
                "runs": a["runs"],
                "okRuns": a["okRuns"],
                "successRate": _success_rate(a["okRuns"], a["runs"]),
                "toolCalls": a["toolCalls"],
                "llmCalls": a["llmCalls"],
                "inputTokens": a["inputTokens"],
                "outputTokens": a["outputTokens"],
                "totalTokens": a["inputTokens"] + a["outputTokens"],
                "estCost": round(cost, 2),
                "avgLatencyMs": round(sum(a["durs"]) / len(a["durs"]), 0),
                "agentsUsed": sorted(a["agents"]),
                "lastActive": a["last"],
            })
        users.sort(key=lambda u: -u["totalTokens"])
        daily_rows = [{"day": day, "userId": uid, **v}
                      for day in sorted(daily)
                      for uid, v in daily[day].items()]
        return {"users": users, "daily": daily_rows}

    def workflows(self, days: int) -> dict:
        runs = self._runs(days)
        steps = defaultdict(lambda: {"durs": [], "calls": 0})
        for r in runs:
            steps["invoke_agent"]["durs"].append(r["runDurMs"])
            steps["invoke_agent"]["calls"] += 1
            for _t in r["toolSeq"]:
                steps["execute_tool"]["durs"].append(r["runDurMs"] * 0.22)
                steps["execute_tool"]["calls"] += 1
            steps["chat"]["durs"].append(r["runDurMs"] * 0.55)
            steps["chat"]["calls"] += 1 + len(r["toolSeq"])
        step_rows = [
            {"op": op,
             "avgMs": round(sum(v["durs"]) / len(v["durs"]), 0),
             "p95Ms": round(sorted(v["durs"])[int(len(v["durs"]) * 0.95) - 1], 0),
             "calls": v["calls"]}
            for op, v in steps.items()
        ]
        agents = defaultdict(lambda: {"runs": 0, "okRuns": 0, "users": set(),
                                      "inputTokens": 0, "outputTokens": 0,
                                      "durs": []})
        for r in runs:
            a = agents[r["agent"]]
            a["runs"] += 1
            a["okRuns"] += 1 if r["runOk"] else 0
            a["users"].add(r["userId"])
            a["inputTokens"] += r["inTok"]
            a["outputTokens"] += r["outTok"]
            a["durs"].append(r["runDurMs"])
        agent_rows = [
            {"agent": name, "runs": a["runs"],
             "successRate": _success_rate(a["okRuns"], a["runs"]),
             "users": len(a["users"]),
             "inputTokens": a["inputTokens"],
             "outputTokens": a["outputTokens"],
             "avgLatencyMs": round(sum(a["durs"]) / len(a["durs"]), 0)}
            for name, a in sorted(agents.items(),
                                  key=lambda kv: -kv[1]["runs"])
        ]
        return {
            "sankey": build_sankey(runs),
            "topPaths": build_top_paths(runs),
            "steps": step_rows,
            "agents": agent_rows,
        }

    def conversations(self, days: int, limit: int = 50) -> dict:
        runs = self._runs(days)
        out = []
        for r in runs[-limit:]:
            q, a = _demo_qa(r["agent"], len(out))
            out.append({
                "timestamp": r["runStart"][:19].replace("T", " "),
                "userId": r["userId"],
                "agent": r["agent"],
                "model": r["model"],
                "ok": r["runOk"],
                "durationMs": r["runDurMs"],
                "question": q,
                "answer": a,
                "runId": "",
            })
        out.sort(key=lambda c: c["timestamp"], reverse=True)
        return {"conversations": out}

    def runs(self, days: int) -> list[dict]:
        return [shape_run_summary(b)
                for b in demo_data.demo_run_bundles(days)]

    def run_detail(self, operation_id: str, days: int) -> dict | None:
        for b in demo_data.demo_run_bundles(settings.max_query_days):
            if b["operationId"] == operation_id:
                return shape_run_detail(b)
        return None


_DEMO_QA = {
    "HR Agent": [
        ("How many annual leave days do I have left this year?",
         "You have 9 of your 14 annual leave days remaining. Unused days "
         "expire on Dec 31 unless carried over via an HR exception."),
        ("What's the process to update my dependent for health insurance?",
         "Submit the dependent form in the HR portal under Benefits > "
         "Life Events; changes take effect the following pay cycle."),
    ],
    "Sales Agent": [
        ("What's the current pipeline value for the Acme account?",
         "Acme has $184,000 across 3 open opportunities, with the "
         "renewal stage deal expected to close this month."),
        ("Draft a follow-up email for the demo we did yesterday.",
         "Drafted a follow-up referencing the integration questions "
         "raised and attached the pricing sheet discussed on the call."),
    ],
    "IT Support Agent": [
        ("My VPN keeps disconnecting, what should I check?",
         "Checked your device logs: the disconnects correlate with sleep "
         "mode. Disabling network adapter power-saving should resolve it."),
        ("How do I request access to the shared finance drive?",
         "Submitted an access request for the Finance shared drive to "
         "your manager for approval; you'll get an email once approved."),
    ],
    "Legal Agent": [
        ("Does this vendor contract include an auto-renewal clause?",
         "Yes, Section 8.2 auto-renews annually unless either party gives "
         "60 days' written notice before the term end date."),
        ("Summarize the liability cap in this NDA.",
         "Liability is capped at the fees paid in the prior 12 months, "
         "with carve-outs for confidentiality breaches and IP claims."),
    ],
}


def _demo_qa(agent: str, seed: int) -> tuple[str, str]:
    pairs = _DEMO_QA.get(agent) or [("How can you help me?",
                                      "I can look up information and take "
                                      "action on your behalf via connected "
                                      "tools.")]
    return pairs[seed % len(pairs)]


# --------------------------------------------------------------------------
# live provider (Log Analytics)
# --------------------------------------------------------------------------

class LiveProvider:
    mode = "live"

    def _query(self, template: str, days: int) -> list[dict]:
        from .azure_client import run_query
        return run_query(kql.render(template, days), days)

    def overview(self, days: int) -> dict:
        totals_rows = self._query(kql.OVERVIEW_TOTALS, days)
        t = totals_rows[0] if totals_rows else {}
        model_rows = self._query(kql.MODEL_USAGE, days)
        models = []
        for m in model_rows:
            tin = int(m.get("inputTokens") or 0)
            tout = int(m.get("outputTokens") or 0)
            models.append({
                "model": m.get("model") or "unknown",
                "calls": int(m.get("calls") or 0),
                "inputTokens": tin, "outputTokens": tout,
                "estCost": round(estimate_cost(m.get("model") or "",
                                               tin, tout), 2),
            })
        runs = int(t.get("runs") or 0)
        ok = int(t.get("okRuns") or 0)
        tin = int(t.get("inputTokens") or 0)
        tout = int(t.get("outputTokens") or 0)
        totals = {
            "runs": runs, "okRuns": ok,
            "successRate": _success_rate(ok, runs),
            "activeUsers": int(t.get("activeUsers") or 0),
            "agents": int(t.get("agents") or 0),
            "inputTokens": tin, "outputTokens": tout,
            "totalTokens": tin + tout,
            "estCost": round(sum(m["estCost"] for m in models), 2),
            "avgLatencyMs": round(_f(t.get("avgLatencyMs")), 0),
            "p95LatencyMs": round(float(t.get("p95LatencyMs") or 0), 0),
        }
        daily = []
        for d in self._query(kql.OVERVIEW_DAILY, days):
            din = int(d.get("inputTokens") or 0)
            dout = int(d.get("outputTokens") or 0)
            druns = int(d.get("runs") or 0)
            dok = int(d.get("okRuns") or 0)
            daily.append({
                "day": str(d.get("day"))[:10],
                "runs": druns, "okRuns": dok,
                "successRate": _success_rate(dok, druns),
                "users": int(d.get("users") or 0),
                "inputTokens": din, "outputTokens": dout,
                "tokens": din + dout,
                "avgLatencyMs": round(_f(d.get("avgLatencyMs")), 0),
            })
        return {"totals": totals, "daily": daily, "models": models}

    def users(self, days: int) -> dict:
        rows = self._query(kql.USER_USAGE, days)
        per_model = self._query(kql.USER_MODEL_USAGE, days)
        cost_by_user = defaultdict(float)
        for r in per_model:
            cost_by_user[r.get("userId")] += estimate_cost(
                r.get("model") or "",
                int(r.get("inputTokens") or 0),
                int(r.get("outputTokens") or 0))
        users = []
        for r in rows:
            runs = int(r.get("runs") or 0)
            ok = int(r.get("okRuns") or 0)
            tin = int(r.get("inputTokens") or 0)
            tout = int(r.get("outputTokens") or 0)
            users.append({
                "userId": r.get("userId") or "unknown",
                "runs": runs, "okRuns": ok,
                "successRate": _success_rate(ok, runs),
                "toolCalls": int(r.get("toolCalls") or 0),
                "llmCalls": int(r.get("llmCalls") or 0),
                "inputTokens": tin, "outputTokens": tout,
                "totalTokens": tin + tout,
                "estCost": round(cost_by_user.get(r.get("userId"), 0.0), 2),
                "avgLatencyMs": round(_f(r.get("avgLatencyMs")), 0),
                "agentsUsed": _as_list(r.get("agentsUsed")),
                "lastActive": r.get("lastActive"),
            })
        daily = [
            {"day": str(d.get("day"))[:10],
             "userId": d.get("userId") or "unknown",
             "tokens": int(d.get("tokens") or 0),
             "runs": int(d.get("runs") or 0)}
            for d in self._query(kql.USER_DAILY, days)
        ]
        return {"users": users, "daily": daily}

    def workflows(self, days: int) -> dict:
        runs = self._query(kql.WORKFLOW_RUNS, days)
        for r in runs:
            r["toolSeq"] = _as_list(r.get("toolSeq"))
            r["runOk"] = bool(r.get("runOk"))
        steps = [
            {"op": s.get("op"),
             "avgMs": round(_f(s.get("avgMs")), 0),
             "p95Ms": round(float(s.get("p95Ms") or 0), 0),
             "calls": int(s.get("calls") or 0)}
            for s in self._query(kql.STEP_LATENCY, days)
        ]
        agents = []
        for a in self._query(kql.AGENT_USAGE, days):
            aruns = int(a.get("runs") or 0)
            aok = int(a.get("okRuns") or 0)
            agents.append({
                "agent": a.get("agent"),
                "runs": aruns,
                "successRate": _success_rate(aok, aruns),
                "users": int(a.get("users") or 0),
                "inputTokens": int(a.get("inputTokens") or 0),
                "outputTokens": int(a.get("outputTokens") or 0),
                "avgLatencyMs": round(_f(a.get("avgLatencyMs")), 0),
            })
        return {
            "sankey": build_sankey(runs),
            "topPaths": build_top_paths(runs),
            "steps": steps,
            "agents": agents,
        }

    def conversations(self, days: int, limit: int = 50) -> dict:
        from .azure_client import QueryError
        try:
            rows = self._query(kql.CONVERSATIONS, days)
        except QueryError:
            # AppGenAIContent missing or not readable by this identity —
            # fall back to the text still carried on the spans themselves.
            rows = self._query(kql.CONVERSATIONS_LEGACY, days)
        out = []
        for r in rows[:limit]:
            out.append({
                "timestamp": str(r.get("TimeGenerated") or "")[:19]
                                 .replace("T", " "),
                "userId": r.get("userId") or "unknown",
                "agent": r.get("agent") or "",
                "model": r.get("model") or "",
                "ok": bool(r.get("ok")),
                "durationMs": round(_f(r.get("DurationMs")), 0),
                "question": _extract_message_text(r.get("inputMsgs")),
                "answer": _extract_message_text(r.get("outputMsgs")),
                "runId": r.get("runId") or "",
            })
        return {"conversations": out}

    def runs(self, days: int) -> list[dict]:
        rows = self._query(kql.RUNS_RECENT, days)
        return [shape_run_summary(b) for b in _bundles_from_rows(rows)]

    def run_detail(self, operation_id: str, days: int) -> dict | None:
        from .azure_client import run_query
        try:
            q = kql.render_run(kql.RUN_DETAIL, days, operation_id)
        except ValueError:
            return None
        bundles = _bundles_from_rows(run_query(q, days))
        return shape_run_detail(bundles[0]) if bundles else None


USER_FIELD_CANDIDATES = [
    "enduser.id", "gen_ai.user.id", "user.id", "user_id",
    "aad.user.oid", "http.request.header.x_ms_client_principal_name",
]


def diagnose_live(days: int = 3) -> dict:
    """Inspect recent telemetry: which attributes exist, and is any
    user-identity field populated? Helps decide how to wire attribution."""
    from .azure_client import run_query
    deps = run_query(kql.render(kql.DIAGNOSE_DEPS, days), days)
    reqs = run_query(kql.render(kql.DIAGNOSE_REQS, days), days)

    def parse_props(row):
        p = row.get("Properties")
        if isinstance(p, str):
            try:
                p = json.loads(p)
            except ValueError:
                p = {}
        return p or {}

    def scan(rows):
        keys = set()
        user_hits = defaultdict(set)
        for r in rows:
            if r.get("UserId"):
                user_hits["UserId"].add(str(r["UserId"])[:60])
            if r.get("UserAuthenticatedId"):
                user_hits["UserAuthenticatedId"].add(
                    str(r["UserAuthenticatedId"])[:60])
            props = parse_props(r)
            keys.update(props.keys())
            for k, v in props.items():
                lk = k.lower()
                if v and (k in USER_FIELD_CANDIDATES or "user" in lk
                          or "principal" in lk or "upn" in lk or "oid" in lk):
                    user_hits[k].add(str(v)[:60])
        return keys, user_hits

    dep_keys, dep_users = scan(deps)
    req_keys, req_users = scan(reqs)
    return {
        "sampledSpans": len(deps),
        "sampledRequests": len(reqs),
        "genaiPropertyKeys": sorted(dep_keys),
        "requestPropertyKeys": sorted(req_keys),
        "userIdentityFieldsFound": {
            "genaiSpans": {k: sorted(v)[:5] for k, v in dep_users.items()},
            "requests": {k: sorted(v)[:5] for k, v in req_users.items()},
        },
        "verdict": (
            "user identity present — dashboard will attribute per user"
            if (dep_users or req_users) else
            "no user identity found in telemetry — all usage will show as "
            "'unknown'; add attribution at the calling side (see README)"
        ),
    }


def get_provider():
    return DemoProvider() if settings.demo_mode else LiveProvider()

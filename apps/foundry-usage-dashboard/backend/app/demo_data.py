"""Deterministic demo dataset.

Used automatically when LOG_ANALYTICS_WORKSPACE_ID is not configured, so the
dashboard renders end-to-end before Azure is wired up. The generator emits the
*same row shapes* the KQL queries return, so the transformation layer
(services.py) is identical for demo and live data.
"""
import datetime as dt
import random

from .config import SOP_INVEST

USERS = [
    ("emily.johnson@contoso.com", "HR"),
    ("michael.chen@contoso.com", "Sales"),
    ("david.lee@contoso.com", "Marketing"),
    ("sophie.martin@contoso.com", "Finance"),
    ("james.wilson@contoso.com", "IT"),
    ("laura.garcia@contoso.com", "Sales"),
    ("kevin.wu@contoso.com", "IT"),
    ("anna.kim@contoso.com", "HR"),
    ("unknown", "-"),
]

AGENTS = ["HR Agent", "Sales Agent", "IT Support Agent", "Legal Agent"]
TOOLS = {
    "HR Agent": ["kb_search", "payroll_api"],
    "Sales Agent": ["crm_api", "kb_search", "database_query"],
    "IT Support Agent": ["kb_search", "ticket_api", "database_query"],
    "Legal Agent": ["doc_search", "file_processing"],
}
MODELS = ["gpt-4o", "gpt-4o-mini", "gpt-4.1-mini"]

# per-user preference weights over agents (stable workflows)
_AGENT_PREF = {u: i % len(AGENTS) for i, (u, _) in enumerate(USERS)}


def _runs(days: int) -> list[dict]:
    rng = random.Random(20260807)
    today = dt.date.today()
    rows = []
    for d in range(days):
        day = today - dt.timedelta(days=days - 1 - d)
        weekday_factor = 1.0 if day.weekday() < 5 else 0.35
        for user, _dept in USERS:
            n = max(0, int(rng.gauss(9, 4) * weekday_factor))
            for _ in range(n):
                pref = _AGENT_PREF[user]
                agent = AGENTS[pref] if rng.random() < 0.62 else rng.choice(AGENTS)
                tool_pool = TOOLS[agent]
                n_tools = rng.choices([0, 1, 2, 3], weights=[18, 52, 24, 6])[0]
                tools = [rng.choice(tool_pool) for _ in range(n_tools)]
                ok = rng.random() < (0.955 if n_tools <= 1 else 0.91)
                model = rng.choices(MODELS, weights=[45, 40, 15])[0]
                in_tok = int(rng.gauss(1800, 700)) + 600 * n_tools
                out_tok = int(rng.gauss(420, 160))
                dur = abs(rng.gauss(2600, 900)) + 900 * n_tools
                ts = dt.datetime.combine(
                    day, dt.time(hour=rng.randint(1, 14), minute=rng.randint(0, 59))
                )
                rows.append({
                    "runStart": ts.isoformat(),
                    "userId": user,
                    "agent": agent,
                    "model": model,
                    "runOk": ok,
                    "runDurMs": round(dur, 1),
                    "toolSeq": tools,
                    "inTok": max(200, in_tok),
                    "outTok": max(50, out_tok),
                })
    return rows


def demo_raw_runs(days: int) -> list[dict]:
    """Row shape ~= kql.WORKFLOW_RUNS output (plus model/token detail)."""
    return _runs(days)


# ---------------------------------------------------------------- run detail ---
# Flagship scenario mirroring 需求01.jpg (執行明細 #inv-0812). Step tuples:
# (op, tool, model, durMs, inTok, outTok, ok)
#
# Model names use the real tier trio from config.DEFAULT_SOP_CONFIG's
# model_tiers (gpt-5-nano=small, gpt-5-mini=medium, gpt-5=advanced) rather than
# the gpt-4o-mini/gpt-4o/gpt-4.1 placeholders in the original spec, so
# tier_for_model() resolves each step to a tier for display. Token/duration
# figures are unchanged from 需求01.jpg.
_FLAGSHIP_STEPS = [
    ("execute_tool", "fetch_reports", None, 14000, 500, 300, True),
    ("chat", None, "gpt-5-nano", 22000, 8200, 1400, True),
    ("chat", None, "gpt-5-nano", 9000, 2600, 500, True),
    ("chat", None, "gpt-5", 41000, 13200, 2200, True),
    ("chat", None, "gpt-5-mini", 28000, 10100, 1800, True),
    ("chat", None, "gpt-5", 67000, 24500, 4200, True),   # 28.7K > soft 25K
    ("execute_tool", "export_files", None, 11000, 150, 50, True),
    ("execute_tool", "valuation_model", "gpt-5-mini", 33000, 7200, 1300, True),
]

# Same SOP, all steps under their limits (previous day's clean run).
_FLAGSHIP_OK_STEPS = [
    ("execute_tool", "fetch_reports", None, 12000, 400, 250, True),
    ("chat", None, "gpt-5-nano", 19000, 7100, 1200, True),
    ("chat", None, "gpt-5-nano", 8000, 2300, 450, True),
    ("chat", None, "gpt-5", 37000, 12500, 2000, True),
    ("chat", None, "gpt-5-mini", 25000, 9400, 1600, True),
    ("chat", None, "gpt-5", 52000, 19000, 3400, True),
    ("execute_tool", "export_files", None, 10000, 120, 40, True),
    ("execute_tool", "valuation_model", "gpt-5-mini", 30000, 6800, 1200, True),
]

# Run aborted at step 4 (step failed, later steps never ran).
_FLAGSHIP_FAILED_STEPS = [
    ("execute_tool", "fetch_reports", None, 15000, 520, 310, True),
    ("chat", None, "gpt-5-nano", 21000, 7900, 1300, True),
    ("chat", None, "gpt-5-nano", 9000, 2500, 480, True),
    ("chat", None, "gpt-5", 18000, 6200, 0, False),
]


def _bundle(op_id, sop, user, start, steps):
    return {
        "operationId": op_id, "sop": sop, "user": user,
        "startTime": start.isoformat(),
        "durationMs": sum(s[3] for s in steps),
        "ok": all(s[6] for s in steps),
        "steps": [{"op": s[0], "tool": s[1] or "", "model": s[2] or "",
                   "durMs": s[3], "inTok": s[4], "outTok": s[5], "ok": s[6]}
                  for s in steps],
    }


def demo_run_bundles(days: int) -> list[dict]:
    """Deterministic recent runs, newest first. Three 投資部 SOP runs exercise
    the configured-SOP path (warning / clean / failed); the generated ones use
    the existing demo agents and exercise the no-config fallback (raw names,
    no limits, tool steps with no tokens)."""
    today = dt.date.today()

    def at(days_ago, hh, mm):
        return dt.datetime.combine(today - dt.timedelta(days=days_ago),
                                   dt.time(hh, mm))

    bundles = [
        _bundle("inv-0812", SOP_INVEST, "投資部・陳OO", at(0, 9, 0),
                _FLAGSHIP_STEPS),
        _bundle("inv-0811", SOP_INVEST, "投資部・陳OO", at(1, 9, 30),
                _FLAGSHIP_OK_STEPS),
        _bundle("inv-0810", SOP_INVEST, "投資部・林OO", at(2, 14, 10),
                _FLAGSHIP_FAILED_STEPS),
    ]

    rng = random.Random(20260812)
    for i in range(6):
        agent = AGENTS[i % len(AGENTS)]
        tool_pool = TOOLS[agent]
        steps = []
        for j in range(rng.randint(2, 4)):
            if j % 2 == 0:
                steps.append(("execute_tool", rng.choice(tool_pool), None,
                              rng.randint(800, 6000), 0, 0, True))
            else:
                steps.append(("chat", None, rng.choice(MODELS),
                              rng.randint(2000, 20000),
                              rng.randint(800, 6000),
                              rng.randint(150, 1200), True))
        # days_ago starts at 1 (never 0): day 0 is reserved for the flagship
        # inv-0812 run, which must be the single most-recent run overall.
        bundles.append(_bundle(f"run-{i:03d}", agent, USERS[i % len(USERS)][0],
                               at(1 + i % 5, 10 + i % 5, (7 * i) % 60), steps))

    cutoff = (today - dt.timedelta(days=days - 1)).isoformat()
    bundles = [b for b in bundles if b["startTime"][:10] >= cutoff]
    bundles.sort(key=lambda b: b["startTime"], reverse=True)
    return bundles

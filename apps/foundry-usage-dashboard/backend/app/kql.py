"""KQL query templates for Microsoft Foundry agent telemetry.

Foundry agent tracing (server-side or via AIProjectInstrumentor) writes
OpenTelemetry GenAI spans into the Application Insights resource connected to
the Foundry project. In the *workspace-based* Log Analytics schema those spans
land in the `AppDependencies` table, with GenAI semantic-convention attributes
inside the dynamic `Properties` column:

    gen_ai.operation.name   invoke_agent | chat | execute_tool | ...
    gen_ai.agent.name / gen_ai.agent.id
    gen_ai.request.model / gen_ai.response.model
    gen_ai.tool.name
    gen_ai.usage.input_tokens / gen_ai.usage.output_tokens
    (older SDKs: gen_ai.usage.prompt_tokens / completion_tokens)

End-user attribution is not part of the GenAI conventions, so we coalesce the
most common conventions. To attribute usage to real users, set one of these in
your agent application:
  * App Insights `UserId` (operation context / telemetry initializer), or
  * OTel attribute `enduser.id` on the request span, or
  * a custom attribute `gen_ai.user.id`.
Anything unattributed shows up as "unknown".
"""

import re

# Shared prelude: normalize GenAI spans out of AppDependencies.
#
# User attribution is resolved in two passes:
#   1. per-span:      UserId / enduser.id / gen_ai.user.id on the span itself
#   2. per-operation: if any span in the same trace (OperationId) carries a
#      user — e.g. the authenticated entry-point request span — every other
#      span of that trace inherits it.
# So instrumenting ONE place (the Entra ID-authenticated entry point) is
# enough to attribute the whole workflow (agent runs, LLM calls, tool calls).
GENAI_BASE = r"""
let raw = AppDependencies
| where TimeGenerated > ago({days}d)
| extend op = tostring(Properties['gen_ai.operation.name'])
| where isnotempty(op)
| extend agent = coalesce(tostring(Properties['gen_ai.agent.name']),
                          tostring(Properties['gen_ai.agent.id']), '')
| extend model = coalesce(tostring(Properties['gen_ai.response.model']),
                          tostring(Properties['gen_ai.request.model']), '')
| extend tool = tostring(Properties['gen_ai.tool.name'])
| extend spanUser = coalesce(UserId,
                             UserAuthenticatedId,
                             tostring(Properties['enduser.id']),
                             tostring(Properties['gen_ai.user.id']),
                             tostring(Properties['user.id']),
                             'unknown')
| extend inTok = tolong(coalesce(Properties['gen_ai.usage.input_tokens'],
                                 Properties['gen_ai.usage.prompt_tokens'], '0'))
| extend outTok = tolong(coalesce(Properties['gen_ai.usage.output_tokens'],
                                  Properties['gen_ai.usage.completion_tokens'], '0'))
| extend ok = Success == true;
// users reported on the authenticated entry-point (requests table) too
let reqUser = AppRequests
| where TimeGenerated > ago({days}d)
// Azure Monitor's OTel exporter maps the `enduser.id` span attribute to the
// native UserAuthenticatedId column (NOT into the Properties bag) — found by
// querying real telemetry from agent01-public-chat, not assumed.
| extend u = coalesce(UserId,
                      UserAuthenticatedId,
                      tostring(Properties['enduser.id']),
                      tostring(Properties['gen_ai.user.id']), '')
| where isnotempty(u) and u != 'unknown'
| summarize reqUserId = take_any(u) by OperationId;
let opUser = raw
| where spanUser != 'unknown'
| summarize opUserId = take_any(spanUser) by OperationId
| union (reqUser | project OperationId, opUserId = reqUserId)
| summarize opUserId = take_any(opUserId) by OperationId;
let genai = raw
| join kind=leftouter opUser on OperationId
| extend userId = iff(spanUser != 'unknown', spanUser,
                      coalesce(opUserId, 'unknown'))
| project-away OperationId1, opUserId, spanUser;
"""

# ---------------------------------------------------------------- overview ---
OVERVIEW_TOTALS = GENAI_BASE + r"""
genai
| summarize
    runs = countif(op == 'invoke_agent'),
    okRuns = countif(op == 'invoke_agent' and ok),
    activeUsers = dcountif(userId, userId != 'unknown'),
    allUsers = dcount(userId),
    agents = dcountif(agent, isnotempty(agent)),
    inputTokens = sum(inTok),
    outputTokens = sum(outTok),
    avgLatencyMs = avgif(DurationMs, op == 'invoke_agent'),
    p95LatencyMs = percentile(iff(op == 'invoke_agent', DurationMs, real(null)), 95)
"""

OVERVIEW_DAILY = GENAI_BASE + r"""
genai
| summarize
    runs = countif(op == 'invoke_agent'),
    okRuns = countif(op == 'invoke_agent' and ok),
    users = dcount(userId),
    inputTokens = sum(inTok),
    outputTokens = sum(outTok),
    avgLatencyMs = avgif(DurationMs, op == 'invoke_agent')
  by day = bin(TimeGenerated, 1d)
| order by day asc
"""

# tokens by model -> cost estimation happens in Python with the price table
MODEL_USAGE = GENAI_BASE + r"""
genai
| where isnotempty(model)
| summarize calls = count(), inputTokens = sum(inTok), outputTokens = sum(outTok)
  by model
| order by inputTokens + outputTokens desc
"""

# ------------------------------------------------------------- conversations ---
# Actual prompt/response text. These come from the GenAI semantic-convention
# "sensitive content" attributes (gen_ai.input.messages / .output.messages),
# which Foundry server-side tracing records by default alongside the metadata
# used everywhere else in this file. See:
#   https://learn.microsoft.com/azure/foundry/observability/how-to/traces-sensitive-content
# From 2026-09-30 Application Insights routes these values to the dedicated
# AppGenAIContent table and leaves only a short pointer in AppDependencies
# (rollout is per-workspace: one test workspace was still dual-writing full text to
# both tables on 2026-11-14). CONVERSATIONS therefore prefers AppGenAIContent
# (joined on SpanId == AppDependencies.Id, verified against real rows) and
# falls back to the span's own Properties. CONVERSATIONS_LEGACY is the
# span-only variant, used when AppGenAIContent can't be read — once the table
# is set to Protected the querying identity needs "Privileged Monitoring Data
# Reader"; "Log Analytics Reader" alone is refused.
#
# runId: best-effort correlation key for "was this conversation served from
# the knowledge base or freshly scraped" (see the KnowledgeBase project's
# GET /api/knowledge/activity?run_id=...). gen_ai.response.id is the
# semconv-idiomatic slot for a run/response id; falls back to the
# Application Insights OperationId (the distributed-trace id) if absent.
# NOT verified against live Foundry telemetry yet — if badges never match,
# inspect `Properties` on a real span (see DIAGNOSE_DEPS below) for the
# actual attribute key and adjust the coalesce() below.
CONVERSATIONS = GENAI_BASE + r"""
let content = AppGenAIContent
| where TimeGenerated > ago({days}d)
| summarize cIn = take_any(InputMessages), cOut = take_any(OutputMessages)
  by SpanId;
genai
| where op in ('chat', 'invoke_agent')
| join kind=leftouter content on $left.Id == $right.SpanId
| extend inputMsgs = iff(isnotempty(cIn), cIn,
                         tostring(Properties['gen_ai.input.messages'])),
         outputMsgs = iff(isnotempty(cOut), cOut,
                          tostring(Properties['gen_ai.output.messages']))
| where isnotempty(inputMsgs) or isnotempty(outputMsgs)
| extend runId = coalesce(tostring(Properties['gen_ai.response.id']), OperationId)
| project TimeGenerated, userId, agent, model, ok, DurationMs,
          inputMsgs, outputMsgs, runId
| order by TimeGenerated desc
| take 200
"""

CONVERSATIONS_LEGACY = GENAI_BASE + r"""
genai
| where op in ('chat', 'invoke_agent')
| extend inputMsgs = tostring(Properties['gen_ai.input.messages']),
         outputMsgs = tostring(Properties['gen_ai.output.messages'])
| where isnotempty(inputMsgs) or isnotempty(outputMsgs)
| extend runId = coalesce(tostring(Properties['gen_ai.response.id']), OperationId)
| project TimeGenerated, userId, agent, model, ok, DurationMs,
          inputMsgs, outputMsgs, runId
| order by TimeGenerated desc
| take 200
"""

# ------------------------------------------------------------------- users ---
USER_USAGE = GENAI_BASE + r"""
genai
| summarize
    runs = countif(op == 'invoke_agent'),
    okRuns = countif(op == 'invoke_agent' and ok),
    toolCalls = countif(op == 'execute_tool'),
    llmCalls = countif(op == 'chat'),
    inputTokens = sum(inTok),
    outputTokens = sum(outTok),
    avgLatencyMs = avgif(DurationMs, op == 'invoke_agent'),
    agentsUsed = make_set_if(agent, isnotempty(agent), 20),
    modelTokens = sum(inTok + outTok),
    lastActive = max(TimeGenerated)
  by userId
| order by inputTokens + outputTokens desc
"""

USER_DAILY = GENAI_BASE + r"""
genai
| summarize tokens = sum(inTok + outTok), runs = countif(op == 'invoke_agent')
  by userId, day = bin(TimeGenerated, 1d)
| order by day asc
"""

# per-user, per-model token split (for accurate per-user cost estimation)
USER_MODEL_USAGE = GENAI_BASE + r"""
genai
| where isnotempty(model)
| summarize inputTokens = sum(inTok), outputTokens = sum(outTok)
  by userId, model
"""

# --------------------------------------------------------------- workflows ---
# One row per traced operation (one end-to-end agent run) with the sequence of
# agents and tools it touched. The Python layer folds these into Sankey links
# and "top workflow path" rankings.
WORKFLOW_RUNS = GENAI_BASE + r"""
let runs = genai
| where op == 'invoke_agent'
| project OperationId, runStart = TimeGenerated, userId, agent,
          runOk = ok, runDurMs = DurationMs;
let tools = genai
| where op == 'execute_tool' and isnotempty(tool)
| summarize toolSeq = make_list(tool, 10) by OperationId;
let toks = genai
| summarize runTokens = sum(inTok + outTok) by OperationId;
runs
| join kind=leftouter tools on OperationId
| join kind=leftouter toks on OperationId
| project runStart, userId, agent, runOk, runDurMs, toolSeq, runTokens
| top 10000 by runStart desc
"""

# average latency per workflow step type
STEP_LATENCY = GENAI_BASE + r"""
genai
| summarize avgMs = avg(DurationMs), p95Ms = percentile(DurationMs, 95),
            calls = count()
  by op
| order by calls desc
"""

# per-agent usage summary
AGENT_USAGE = GENAI_BASE + r"""
genai
| where isnotempty(agent)
| summarize
    runs = countif(op == 'invoke_agent'),
    okRuns = countif(op == 'invoke_agent' and ok),
    users = dcount(userId),
    inputTokens = sum(inTok),
    outputTokens = sum(outTok),
    avgLatencyMs = avgif(DurationMs, op == 'invoke_agent')
  by agent
| order by runs desc
"""


# ------------------------------------------------------------- run detail ---
# One row per child span of the most recent agent runs, with the run-header
# columns (runStart/userId/agent/runOk/runDurMs) repeated on every row.
# services._bundles_from_rows() groups them back into per-run bundles.
# Runs with no child spans still yield one row (leftouter) with empty stepOp.
RUNS_RECENT = GENAI_BASE + r"""
let recent = genai
| where op == 'invoke_agent'
| top 50 by TimeGenerated desc
| project OperationId, runStart = TimeGenerated, userId, agent,
          runOk = ok, runDurMs = DurationMs
// A trace can legitimately emit >1 invoke_agent span (e.g. retries); dedupe
// to one row per OperationId here so the leftouter join below can't fan out
// and double-count step tokens/duration per run.
| summarize arg_max(runStart, *) by OperationId;
let steps = genai
| where op != 'invoke_agent'
| project OperationId, stepTime = TimeGenerated, stepOp = op, tool, model,
          stepDurMs = DurationMs, inTok, outTok, stepOk = ok;
recent
| join kind=leftouter steps on OperationId
| project OperationId, runStart, userId, agent, runOk, runDurMs,
          stepTime, stepOp, tool, model, stepDurMs, inTok, outTok, stepOk
| order by runStart desc, stepTime asc
"""

# Same row shape for a single operation. {operation_id} is substituted by
# render_run() after strict charset validation (KQL-injection guard).
RUN_DETAIL = GENAI_BASE + r"""
let root = genai
| where op == 'invoke_agent' and OperationId == '{operation_id}'
| top 1 by TimeGenerated desc
| project OperationId, runStart = TimeGenerated, userId, agent,
          runOk = ok, runDurMs = DurationMs;
let steps = genai
| where OperationId == '{operation_id}' and op != 'invoke_agent'
| project OperationId, stepTime = TimeGenerated, stepOp = op, tool, model,
          stepDurMs = DurationMs, inTok, outTok, stepOk = ok;
root
| join kind=leftouter steps on OperationId
| project OperationId, runStart, userId, agent, runOk, runDurMs,
          stepTime, stepOp, tool, model, stepDurMs, inTok, outTok, stepOk
| order by stepTime asc
"""


# ------------------------------------------------------------- diagnostics ---
# Sample recent GenAI spans + request spans so /api/diagnose can report which
# telemetry attributes exist — in particular whether ANY user-identity field
# (UserId / enduser.id / gen_ai.user.id / AAD oid) is being populated.
DIAGNOSE_DEPS = r"""
AppDependencies
| where TimeGenerated > ago({days}d)
| where isnotempty(tostring(Properties['gen_ai.operation.name']))
| project TimeGenerated, UserId, UserAuthenticatedId, AppRoleName, Properties
| take 300
"""

DIAGNOSE_REQS = r"""
AppRequests
| where TimeGenerated > ago({days}d)
| project TimeGenerated, UserId, UserAuthenticatedId, Name, Properties
| take 300
"""


def render(template: str, days: int) -> str:
    return template.replace("{days}", str(int(days)))


def render_run(template: str, days: int, operation_id: str) -> str:
    if not re.fullmatch(r"[\w.\-]{4,128}", operation_id):
        raise ValueError(f"invalid operation id: {operation_id!r}")
    return render(template, days).replace("{operation_id}", operation_id)

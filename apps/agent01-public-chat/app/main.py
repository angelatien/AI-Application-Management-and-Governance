"""Public, unauthenticated chat proxy in front of a single Microsoft Foundry
agent (agent01).

The Foundry agent endpoint only accepts Microsoft Entra ID callers (see
agent_endpoint.authorization_schemes on the agent object) — there is no
anonymous or API-key option. This service holds that Entra identity (a
user-assigned managed identity with the Foundry User role on the project)
and exposes a plain HTTP endpoint so people with no Microsoft account can
use the agent from a browser.

Because anyone on the internet can call this without signing in, requests
are rate-limited per client IP — see slowapi limiter below.

User attribution — two things checked against real telemetry, not assumed:

1. An earlier version sent the display name as the OpenAI-style `user`
   request field, assuming Foundry's server-side tracing would surface it as
   a GenAI user-identity attribute. It doesn't; none of the GenAI span
   properties Foundry actually emits carry it.
2. A later version instrumented this service with `azure-monitor-
   opentelemetry` and set `enduser.id` on its own request span, assuming
   Foundry's downstream GenAI spans would inherit it via shared W3C trace
   context (foundry-usage-dashboard's kql.py resolves identity per
   *OperationId*, not just per span). Also wrong: queried Log Analytics
   directly and found Foundry's `invoke_agent`/`chat` spans always land
   under a completely different OperationId than the request that triggered
   them — Foundry starts its own disconnected trace and never records any
   caller-identity attribute on its own spans, regardless of auth method.

So per-user token/usage attribution is only possible if this service records
it itself, rather than relying on anything Foundry emits. `chat()` below
creates its own OTel span shaped like Foundry's GenAI spans (same
`gen_ai.*` property names foundry-usage-dashboard's kql.py already reads)
and puts `enduser.id` AND the token usage from Foundry's response on that
SAME span — sidestepping the cross-trace correlation problem entirely, since
nothing needs to be joined across traces anymore.
"""
import json
import logging
import os
import re

import httpx
from azure.identity import DefaultAzureCredential
from azure.monitor.opentelemetry import configure_azure_monitor
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("agent01-chat")

if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    configure_azure_monitor()
else:
    log.warning("APPLICATIONINSIGHTS_CONNECTION_STRING not set — user attribution "
                "and tracing are disabled, only local logging is active.")

ACCOUNT = os.environ.get("FOUNDRY_ACCOUNT", "your-foundry-account")
PROJECT = os.environ.get("FOUNDRY_PROJECT", "your-foundry-project")
AGENT = os.environ.get("FOUNDRY_AGENT", "agent01")
API_VERSION = os.environ.get("FOUNDRY_API_VERSION", "2025-11-15-preview")
AGENT_ENDPOINT = (
    f"https://{ACCOUNT}.services.ai.azure.com/api/projects/{PROJECT}"
    f"/agents/{AGENT}/endpoint/protocols/openai/responses"
    f"?api-version={API_VERSION}"
)
# Identity this proxy reports as on its own invoke_agent span. To see these
# traces in Foundry governance, register an external agent whose
# `otel_agent_id` equals this value. Deliberately NOT just "agent01": that
# name belongs to the Foundry-hosted agent, whose own spans already carry
# gen_ai.agent.id "agent01:<version>".
OTEL_AGENT_ID = os.environ.get("OTEL_AGENT_ID", f"{AGENT}-public-chat")
MAX_MESSAGE_CHARS = 2000
MAX_NAME_CHARS = 40
RATE_LIMIT = os.environ.get("RATE_LIMIT", "20/hour")

_CONTROL_CHARS_RE = re.compile(r"[\r\n\t\x00-\x1f]")

credential = DefaultAzureCredential()
tracer = trace.get_tracer("agent01-public-chat")


def _real_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return get_remote_address(request)


limiter = Limiter(key_func=_real_ip)

app = FastAPI(title="agent01 public chat")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# configure_azure_monitor()'s auto-instrumentation does NOT pick up FastAPI's
# own request spans without this explicit call — confirmed the hard way: with
# only configure_azure_monitor(), outbound httpx calls showed up in
# AppDependencies but AppRequests stayed completely empty, which meant
# trace.get_current_span() in chat() below was returning a no-op span and
# every enduser.id attribute was silently going nowhere.
if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    FastAPIInstrumentor.instrument_app(app)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    sessionId: str = Field(min_length=1, max_length=100)
    # No Entra ID on this public entry point, so there's no real identity to
    # attribute usage to — the frontend prompts for a display name once and
    # persists it in localStorage. Combined with sessionId below so two
    # people who happen to type the same name still show up as distinct
    # users in the dashboard, rather than merging into one "user" row.
    userName: str = Field(min_length=1, max_length=MAX_NAME_CHARS)


def _user_identity(user_name: str, session_id: str) -> str:
    """Combines the display name with a session id fragment, so two people
    who happen to type the same name still show up as distinct users in the
    dashboard rather than merging into one row. Set as this request's
    `enduser.id` span attribute (see chat()) and also still passed as
    Foundry's `user` field for whatever it's worth there. Name is untrusted
    free text: strip control chars, trim, fall back to "訪客" if empty."""
    name = _CONTROL_CHARS_RE.sub(" ", user_name).strip()[:MAX_NAME_CHARS] or "訪客"
    return f"{name}#{session_id[:8]}"


def _extract_text(payload: dict) -> str:
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    chunks = []
    for item in payload.get("output", []):
        if item.get("type") != "message":
            continue
        for part in item.get("content", []):
            if part.get("type") in ("output_text", "text") and part.get("text"):
                chunks.append(part["text"])
    return "\n".join(chunks)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/chat")
@limiter.limit(RATE_LIMIT)
async def chat(request: Request, body: ChatRequest):
    identity = _user_identity(body.userName, body.sessionId)
    # Also set on the FastAPI request span (AppRequests) — used as a fallback
    # by foundry-usage-dashboard's per-operation user join. Harmless either
    # way; the span below is what actually drives per-user usage now.
    trace.get_current_span().set_attribute("enduser.id", identity)

    token = credential.get_token("https://ai.azure.com/.default").token

    # Shaped like Foundry's own GenAI spans (same gen_ai.* property names —
    # see foundry-usage-dashboard/backend/app/kql.py's GENAI_BASE) so it
    # slots straight into the existing per-user/per-day queries there, but
    # with enduser.id set directly on it — no cross-trace join required.
    with tracer.start_as_current_span("chat agent01") as span:
        span.set_attribute("enduser.id", identity)
        span.set_attribute("gen_ai.operation.name", "invoke_agent")
        span.set_attribute("gen_ai.agent.name", AGENT)
        span.set_attribute("gen_ai.agent.id", OTEL_AGENT_ID)
        span.set_attribute(
            "gen_ai.input.messages",
            json.dumps([{"role": "user", "parts": [{"type": "text", "content": body.message}]}],
                       ensure_ascii=False),
        )

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(
                    AGENT_ENDPOINT,
                    headers={"Authorization": f"Bearer {token}"},
                    json={"input": body.message, "user": identity},
                )
        except httpx.HTTPError as exc:
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            log.error("agent call failed: %s", exc)
            raise HTTPException(status_code=502, detail="Agent call failed") from exc

        # Foundry cost controls (preview) block over-budget requests with
        # HTTP 429 + `x-ms-budget-cause: budget_exceeded`. Surface that as its
        # own error so users aren't told "try again later" — retrying can't
        # help until the budget period resets. 503 rather than 429 because
        # the frontend reads 429 as this service's own per-IP rate limit.
        if (resp.status_code == 429
                and resp.headers.get("x-ms-budget-cause") == "budget_exceeded"):
            span.set_status(Status(StatusCode.ERROR, "budget_exceeded"))
            log.warning("agent call blocked by Foundry cost control (budget exceeded)")
            raise HTTPException(status_code=503, detail="budget_exceeded")

        if resp.status_code >= 400:
            span.set_status(Status(StatusCode.ERROR, f"HTTP {resp.status_code}"))
            log.error("agent returned %s: %s", resp.status_code, resp.text[:500])
            raise HTTPException(status_code=502,
                                detail=f"Agent returned {resp.status_code}")

        payload = resp.json()
        reply = _extract_text(payload)
        usage = payload.get("usage") or {}
        span.set_attribute("gen_ai.usage.input_tokens", int(usage.get("input_tokens") or 0))
        span.set_attribute("gen_ai.usage.output_tokens", int(usage.get("output_tokens") or 0))
        if payload.get("model"):
            span.set_attribute("gen_ai.response.model", payload["model"])
        span.set_attribute(
            "gen_ai.output.messages",
            json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": reply}]}],
                       ensure_ascii=False),
        )

    return {"reply": reply or "(no response text)"}


STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

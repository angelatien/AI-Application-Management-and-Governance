"""ScraperAgent backed by an Azure AI Foundry Agent Service agent.

Requires FOUNDRY_PROJECT_ENDPOINT (Foundry project Overview -> "Project
endpoint") and either FOUNDRY_AGENT_ID or FOUNDRY_AGENT_NAME (resolved to an
id once, then cached) in the environment.

If your Foundry project has tracing connected (Agents -> Traces -> Connect —
see foundry-usage-dashboard/README.md), every run through this scraper is
recorded server-side into the same Application Insights resource the
dashboard already queries, with no extra instrumentation needed here. The
run id returned by the SDK (`run.id`) is stashed on ScrapedResult.metadata
and threaded through to fetch_log.agent_run_id (see orchestrator.py) so the
dashboard can look up "was this conversation served from the knowledge base
or freshly scraped" via GET /api/knowledge/activity?run_id=...

Caveat: the exact GenAI-semconv attribute Foundry uses to expose this run id
back out through Log Analytics (candidates: gen_ai.response.id) hasn't been
verified against live telemetry — see kql.py's CONVERSATIONS query on the
dashboard side for the extraction logic, and confirm it once real traffic
flows through agent01.
"""
import logging
import threading

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential

from .config import settings
from .scraper_interface import ScrapedResult

logger = logging.getLogger(__name__)

_client_lock = threading.Lock()
_client: AIProjectClient | None = None
_resolved_agent_id: str | None = None


def _get_client() -> AIProjectClient:
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                if not settings.foundry_project_endpoint:
                    raise RuntimeError("FOUNDRY_PROJECT_ENDPOINT is not set")
                cred_kwargs = {}
                if settings.foundry_client_id:
                    cred_kwargs["managed_identity_client_id"] = settings.foundry_client_id
                _client = AIProjectClient(
                    endpoint=settings.foundry_project_endpoint,
                    credential=DefaultAzureCredential(**cred_kwargs),
                )
    return _client


def _resolve_agent_id(client: AIProjectClient) -> str:
    global _resolved_agent_id
    if settings.foundry_agent_id:
        return settings.foundry_agent_id
    if _resolved_agent_id is not None:
        return _resolved_agent_id
    with _client_lock:
        if _resolved_agent_id is not None:
            return _resolved_agent_id
        for agent in client.agents.list_agents():
            if agent.name == settings.foundry_agent_name:
                _resolved_agent_id = agent.id
                return _resolved_agent_id
    raise RuntimeError(
        f"No Foundry agent named {settings.foundry_agent_name!r} found in "
        f"project {settings.foundry_project_endpoint!r}"
    )


class FoundryAgentScraper:
    """Wraps one Foundry agent as a ScraperAgent. Register per category via
    scraper_interface.register_scraper(category_slug, FoundryAgentScraper())
    — the same instance can back multiple categories."""

    def scrape(self, query_text: str, source_url: str | None, category_slug: str) -> ScrapedResult:
        client = _get_client()
        agents = client.agents
        agent_id = _resolve_agent_id(client)

        prompt = query_text if not source_url else f"{query_text}\n\n來源參考：{source_url}"

        thread = agents.threads.create()
        agents.messages.create(thread_id=thread.id, role="user", content=prompt)
        run = agents.runs.create_and_process(
            thread_id=thread.id,
            agent_id=agent_id,
            polling_interval=settings.foundry_run_poll_interval_seconds,
        )

        if run.status == "failed":
            raise RuntimeError(f"Foundry agent run failed: {run.last_error}")

        reply_text = None
        for message in agents.messages.list(thread_id=thread.id):
            if message.role == "assistant" and message.text_messages:
                reply_text = message.text_messages[-1].text.value
                break

        if not reply_text:
            raise RuntimeError(f"Foundry agent {agent_id} returned no text reply for thread {thread.id}")

        return ScrapedResult(
            content=reply_text,
            title=query_text[:120],
            source_url=source_url,
            metadata={
                "foundry_agent_id": agent_id,
                "foundry_thread_id": thread.id,
                "foundry_run_id": run.id,
            },
        )

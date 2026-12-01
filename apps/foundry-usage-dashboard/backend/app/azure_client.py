"""Thin wrapper around the Azure Monitor Logs query API.

Auth uses DefaultAzureCredential, which works in every environment:
  * local dev        -> `az login` (Azure CLI credential)
  * Container Apps   -> managed identity (set AZURE_CLIENT_ID for user-assigned)
  * CI / service     -> AZURE_TENANT_ID / AZURE_CLIENT_ID / AZURE_CLIENT_SECRET

The identity needs the "Log Analytics Reader" role on the workspace that backs
the Application Insights resource connected to your Foundry project.
"""
import datetime as dt
import logging
from functools import lru_cache

from azure.core.exceptions import HttpResponseError
from azure.identity import DefaultAzureCredential
from azure.monitor.query import LogsQueryClient, LogsQueryStatus

from .config import settings

log = logging.getLogger("dashboard.azure")


class QueryError(Exception):
    pass


@lru_cache(maxsize=1)
def _client() -> LogsQueryClient:
    kwargs = {}
    if settings.azure_client_id:
        kwargs["managed_identity_client_id"] = settings.azure_client_id
    credential = DefaultAzureCredential(**kwargs)
    return LogsQueryClient(credential)


def run_query(kql: str, days: int) -> list[dict]:
    """Execute KQL against the configured workspace; return rows as dicts."""
    timespan = dt.timedelta(days=days)
    try:
        response = _client().query_workspace(
            workspace_id=settings.log_analytics_workspace_id,
            query=kql,
            timespan=timespan,
        )
    except HttpResponseError as exc:
        log.error("Log Analytics query failed: %s", exc.message)
        raise QueryError(exc.message) from exc

    if response.status == LogsQueryStatus.PARTIAL:
        table = response.partial_data[0]
    else:
        table = response.tables[0]

    cols = table.columns
    rows = []
    for row in table.rows:
        item = {}
        for col, val in zip(cols, row):
            if isinstance(val, dt.datetime):
                val = val.isoformat()
            item[col] = val
        rows.append(item)
    return rows

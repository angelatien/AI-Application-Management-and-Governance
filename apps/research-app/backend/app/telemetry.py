"""OTel GenAI 遙測。屬性名刻意對齊 dashboard kql.py 的 GENAI_BASE:
spans 由 azure-monitor exporter 寫進 App Insights 的 AppDependencies,
attributes 落在 Properties 欄。沒設 connection string 時不掛 exporter,
opentelemetry API 仍可用(no-op 或測試自掛的 provider)。"""
from opentelemetry import trace

from .config import settings

_configured = False


def setup_telemetry() -> None:
    global _configured
    if _configured or not settings.applicationinsights_connection_string:
        return
    _configured = True
    from azure.monitor.opentelemetry import configure_azure_monitor
    configure_azure_monitor(
        connection_string=settings.applicationinsights_connection_string,
    )


def tracer():
    return trace.get_tracer("research-app")

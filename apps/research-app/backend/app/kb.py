"""KnowledgeBase 客戶端。KB_BASE_URL 留空時不會被呼叫(tools.py 走本地檔案)。"""
import httpx

from .config import settings

CATEGORY = "earnings-materials"


def fetch_document(doc_key: str) -> str:
    resp = httpx.post(
        f"{settings.kb_base_url.rstrip('/')}/api/knowledge/query",
        json={"category": CATEGORY, "query_text": doc_key},
        timeout=30.0,
    )
    resp.raise_for_status()
    return resp.json()["entry"]["content"]

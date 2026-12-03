"""Two-stage dedup: exact (category_id, source_key) key match, then
pgvector cosine-similarity search for near-duplicate content that arrived
under a different URL or wording.
"""
import hashlib
import re
import unicodedata
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import KnowledgeEntry

_SLUG_STRIP_RE = re.compile(r"[^\w\s-]", re.UNICODE)
_SLUG_HYPHENATE_RE = re.compile(r"[\s_]+")


def content_hash(text: str) -> str:
    normalized = " ".join(text.strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def canonicalize_source_key(source_url: str | None, query_text: str) -> str:
    """Exact-match dedup key. Prefers the source URL (stripped of tracking
    params/fragment); falls back to a slugified query when no URL exists
    (e.g. an agent answering from several pages, not one document).
    """
    if source_url:
        url = source_url.strip()
        url = url.split("#", 1)[0]
        url = re.sub(r"[?&](utm_[^=]+|ref|fbclid)=[^&]*", "", url)
        return url.rstrip("?&")
    value = unicodedata.normalize("NFKC", query_text.strip().lower())
    value = _SLUG_STRIP_RE.sub("", value)
    return _SLUG_HYPHENATE_RE.sub("-", value).strip("-")[:200]


def find_by_source_key(session: Session, category_id: uuid.UUID, source_key: str) -> KnowledgeEntry | None:
    stmt = select(KnowledgeEntry).where(
        KnowledgeEntry.category_id == category_id,
        KnowledgeEntry.source_key == source_key,
    )
    return session.execute(stmt).scalar_one_or_none()


def find_by_similarity(
    session: Session,
    category_id: uuid.UUID,
    query_embedding: list[float],
    threshold: float,
) -> tuple[KnowledgeEntry, float] | None:
    """Returns (entry, similarity) for the nearest neighbor within `threshold`
    cosine similarity, or None if nothing qualifies. pgvector's
    cosine_distance() = 1 - cosine_similarity.
    """
    distance_expr = KnowledgeEntry.embedding.cosine_distance(query_embedding)
    stmt = (
        select(KnowledgeEntry, distance_expr.label("distance"))
        .where(KnowledgeEntry.category_id == category_id, KnowledgeEntry.embedding.is_not(None))
        .order_by(distance_expr)
        .limit(1)
    )
    row = session.execute(stmt).first()
    if row is None:
        return None
    entry, distance = row
    similarity = 1 - distance
    if similarity < threshold:
        return None
    return entry, similarity

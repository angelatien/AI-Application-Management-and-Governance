"""Per-category TTL policy: staleness check + apply-refresh.

Freshness is lazy: nothing expires proactively. A category's ttl_seconds
(stored on KnowledgeCategory, editable via the API) is only consulted when
an entry is looked up. See orchestrator.py for the stale-while-revalidate
flow that uses this.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .dedup import content_hash
from .models import KnowledgeCategory, KnowledgeEntry, KnowledgeEntryVersion


def compute_expiry(category: KnowledgeCategory, fetched_at: datetime) -> datetime:
    return fetched_at + timedelta(seconds=category.ttl_seconds)


def is_stale(entry: KnowledgeEntry, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return now > entry.expires_at


def apply_refresh(
    session: Session,
    entry: KnowledgeEntry,
    *,
    title: str | None,
    content: str,
    source_url: str | None,
    metadata: dict,
    embedding: list[float] | None,
    fetched_at: datetime,
) -> KnowledgeEntry:
    """Writes a re-scraped result back onto an existing entry.

    If content is byte-for-byte unchanged (same content_hash), skips the
    re-embed and just bumps fetched_at/expires_at — avoids paying for an
    embedding call when nothing actually changed. Otherwise archives the
    old content into knowledge_entry_versions before overwriting.
    """
    new_hash = content_hash(content)
    category = entry.category

    if new_hash != entry.content_hash:
        session.add(
            KnowledgeEntryVersion(
                entry_id=entry.id,
                content=entry.content,
                content_hash=entry.content_hash,
                source_url=entry.source_url,
                fetched_at=entry.fetched_at,
            )
        )
        entry.content = content
        entry.content_hash = new_hash
        entry.title = title
        entry.metadata_ = metadata
        if embedding is not None:
            entry.embedding = embedding

    entry.source_url = source_url or entry.source_url
    entry.fetched_at = fetched_at
    entry.expires_at = compute_expiry(category, fetched_at)
    entry.last_checked_at = fetched_at
    entry.status = "fresh"
    entry.fetch_error = None
    return entry


def mark_checked_only(entry: KnowledgeEntry, now: datetime | None = None) -> KnowledgeEntry:
    """Used when a lookup finds a fresh entry — no scrape needed, just
    records that it was looked at (useful for cache-hit metrics)."""
    entry.last_checked_at = now or datetime.now(timezone.utc)
    return entry

"""Core "check KB, only scrape on miss" flow.

    1. Exact (category, source_key) lookup.
    2. If no exact match: embed the query and do a semantic
       (cosine-similarity) lookup within the category.
    3. Fresh hit  -> return immediately, no network call.
    4. Stale hit  -> return the stale entry immediately (stale-while-
       revalidate: never make the caller wait on a re-scrape) and schedule
       a background refresh.
    5. Miss       -> scrape synchronously (there is nothing else to return),
       store the result, and hand it back.

Every lookup is written to fetch_log, so hit/miss/stale-serve rates per
category are queryable later to tune ttl_seconds.
"""
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .dedup import canonicalize_source_key, content_hash, find_by_similarity, find_by_source_key
from .embeddings import embed_text
from .models import FetchLog, KnowledgeCategory, KnowledgeEntry
from .scraper_interface import get_scraper
from .ttl import apply_refresh, compute_expiry, is_stale, mark_checked_only


class CategoryNotFoundError(LookupError):
    pass


@dataclass
class KnowledgeResult:
    entry: KnowledgeEntry
    hit_type: str  # "exact" | "semantic" | "new"
    stale: bool
    similarity: float | None = None


def _get_category(session: Session, category_slug: str) -> KnowledgeCategory:
    category = session.execute(
        select(KnowledgeCategory).where(KnowledgeCategory.slug == category_slug)
    ).scalar_one_or_none()
    if category is None:
        raise CategoryNotFoundError(f"Unknown knowledge category: {category_slug!r}")
    return category


def _log(
    session, *, category_id, entry_id, trigger, query_text, source_url, outcome, latency_ms,
    agent_run_id=None, error=None,
):
    session.add(
        FetchLog(
            category_id=category_id,
            entry_id=entry_id,
            trigger=trigger,
            query_text=query_text,
            source_url=source_url,
            outcome=outcome,
            agent_run_id=agent_run_id,
            latency_ms=latency_ms,
            error_message=error,
        )
    )


def _scrape_and_store_new(
    session: Session, category: KnowledgeCategory, query_text: str, source_url: str | None, source_key: str
):
    scraper = get_scraper(category.slug)
    scraped = scraper.scrape(query_text, source_url, category.slug)
    now = datetime.now(timezone.utc)
    entry = KnowledgeEntry(
        category_id=category.id,
        source_url=scraped.source_url or source_url,
        source_key=source_key,
        title=scraped.title,
        content=scraped.content,
        content_hash=content_hash(scraped.content),
        embedding=embed_text(scraped.content),
        metadata_=scraped.metadata,
        status="fresh",
        fetched_at=now,
        expires_at=compute_expiry(category, now),
        last_checked_at=now,
    )
    session.add(entry)
    session.flush()
    return entry, scraped


def _scrape_and_refresh(
    session: Session, category: KnowledgeCategory, entry: KnowledgeEntry, query_text: str, source_url: str | None
):
    scraper = get_scraper(category.slug)
    scraped = scraper.scrape(query_text, source_url or entry.source_url, category.slug)
    now = datetime.now(timezone.utc)
    new_hash = content_hash(scraped.content)
    # Skip the embedding call when content didn't actually change.
    embedding = embed_text(scraped.content) if new_hash != entry.content_hash else None
    entry = apply_refresh(
        session,
        entry,
        title=scraped.title,
        content=scraped.content,
        source_url=scraped.source_url or source_url,
        metadata=scraped.metadata,
        embedding=embedding,
        fetched_at=now,
    )
    return entry, scraped


def get_or_fetch(
    session: Session,
    category_slug: str,
    query_text: str,
    source_url: str | None = None,
    on_stale_refresh=None,  # e.g. FastAPI BackgroundTasks.add_task; falls back to inline refresh
) -> KnowledgeResult:
    start = time.monotonic()
    category = _get_category(session, category_slug)
    source_key = canonicalize_source_key(source_url, query_text)

    entry = find_by_source_key(session, category.id, source_key)
    hit_type = "exact"
    similarity: float | None = None

    if entry is None:
        query_embedding = embed_text(query_text)
        found = find_by_similarity(session, category.id, query_embedding, category.similarity_threshold)
        if found is not None:
            entry, similarity = found
            hit_type = "semantic"

    if entry is not None:
        if not is_stale(entry):
            mark_checked_only(entry)
            _log(
                session, category_id=category.id, entry_id=entry.id, trigger="miss",
                query_text=query_text, source_url=source_url, outcome="kb_hit_fresh",
                latency_ms=int((time.monotonic() - start) * 1000),
            )
            session.commit()
            return KnowledgeResult(entry=entry, hit_type=hit_type, stale=False, similarity=similarity)

        # Stale: serve what we have now, refresh happens out-of-band.
        entry.status = "stale"
        _log(
            session, category_id=category.id, entry_id=entry.id, trigger="stale_lazy",
            query_text=query_text, source_url=source_url, outcome="kb_hit_stale_served",
            latency_ms=int((time.monotonic() - start) * 1000),
        )
        session.commit()

        entry_id = entry.id
        if on_stale_refresh is not None:
            on_stale_refresh(refresh_entry, entry_id, category_slug, query_text, source_url)
        else:
            refresh_entry(entry_id, category_slug, query_text, source_url)

        return KnowledgeResult(entry=entry, hit_type=hit_type, stale=True, similarity=similarity)

    # True miss: nothing in the KB matches even semantically. Scrape now.
    try:
        entry, scraped = _scrape_and_store_new(session, category, query_text, source_url, source_key)
    except Exception as exc:
        _log(
            session, category_id=category.id, entry_id=None, trigger="miss",
            query_text=query_text, source_url=source_url, outcome="scrape_failed",
            latency_ms=int((time.monotonic() - start) * 1000), error=str(exc),
        )
        session.commit()
        raise

    _log(
        session, category_id=category.id, entry_id=entry.id, trigger="miss",
        query_text=query_text, source_url=source_url, outcome="scraped_new",
        latency_ms=int((time.monotonic() - start) * 1000),
        agent_run_id=scraped.metadata.get("foundry_run_id"),
    )
    session.commit()
    return KnowledgeResult(entry=entry, hit_type="new", stale=False)


def refresh_entry(entry_id: uuid.UUID, category_slug: str, query_text: str, source_url: str | None) -> None:
    """Re-scrapes one entry. Runs as a background task (or inline if the
    caller passed no on_stale_refresh), so it opens its own session rather
    than reusing the request-scoped one, which may already be closed."""
    from .db import SessionLocal  # local import: avoids a circular import at module load time

    session = SessionLocal()
    try:
        category = _get_category(session, category_slug)
        entry = session.get(KnowledgeEntry, entry_id)
        if entry is None:
            return
        try:
            entry, scraped = _scrape_and_refresh(session, category, entry, query_text, source_url)
            _log(
                session, category_id=category.id, entry_id=entry.id, trigger="stale_lazy",
                query_text=query_text, source_url=source_url, outcome="scraped_refresh", latency_ms=None,
                agent_run_id=scraped.metadata.get("foundry_run_id"),
            )
        except Exception as exc:
            entry.status = "error"
            entry.fetch_error = str(exc)
            _log(
                session, category_id=category.id, entry_id=entry.id, trigger="stale_lazy",
                query_text=query_text, source_url=source_url, outcome="scrape_failed",
                latency_ms=None, error=str(exc),
            )
        session.commit()
    finally:
        session.close()

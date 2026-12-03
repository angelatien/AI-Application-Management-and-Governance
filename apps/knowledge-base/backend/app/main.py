"""Knowledge base API.

Query flow: POST /api/knowledge/query checks the KB (exact key, then
semantic similarity) before ever calling a scraping agent — see
orchestrator.get_or_fetch for the full decision tree.

Register your scraping agents before serving traffic, e.g.:

    from .scraper_interface import register_scraper
    register_scraper("stock-prices", MyStockPriceAgent())
"""
import logging
import uuid
from datetime import datetime, timezone

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import orchestrator
from .config import settings
from .db import SessionLocal, get_session
from .dedup import canonicalize_source_key, content_hash, find_by_source_key
from .embeddings import embed_text
from .models import FetchLog, KnowledgeCategory, KnowledgeEntry
from .ttl import compute_expiry

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Knowledge Base API", version="1.0.0")

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.on_event("startup")
def _register_default_scrapers():
    """If a Foundry agent is configured, back every existing category with it
    unless that category already has its own scraper registered."""
    if not settings.foundry_project_endpoint:
        return
    from .foundry_agent_scraper import FoundryAgentScraper
    from .scraper_interface import is_registered, register_scraper

    agent = FoundryAgentScraper()
    session = SessionLocal()
    try:
        for category in session.execute(select(KnowledgeCategory)).scalars():
            if not is_registered(category.slug):
                register_scraper(category.slug, agent)
                logger.info("Registered Foundry agent %r as default scraper for %r",
                            settings.foundry_agent_name, category.slug)
    finally:
        session.close()


@app.get("/api/health")
def health():
    return {"status": "ok"}


# ---- categories: this is where per-knowledge-type TTL lives ----

class CategoryIn(BaseModel):
    slug: str
    name: str
    description: str | None = None
    ttl_seconds: int = settings.default_ttl_seconds
    similarity_threshold: float = settings.default_similarity_threshold


class CategoryPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    ttl_seconds: int | None = None
    similarity_threshold: float | None = None


class CategoryOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str | None
    ttl_seconds: int
    similarity_threshold: float

    class Config:
        from_attributes = True


@app.get("/api/knowledge/categories", response_model=list[CategoryOut])
def list_categories(session: Session = Depends(get_session)):
    return session.execute(select(KnowledgeCategory)).scalars().all()


@app.post("/api/knowledge/categories", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryIn, session: Session = Depends(get_session)):
    existing = session.execute(
        select(KnowledgeCategory).where(KnowledgeCategory.slug == body.slug)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(409, f"Category slug {body.slug!r} already exists")
    category = KnowledgeCategory(**body.model_dump())
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


@app.patch("/api/knowledge/categories/{slug}", response_model=CategoryOut)
def update_category(slug: str, body: CategoryPatch, session: Session = Depends(get_session)):
    category = session.execute(
        select(KnowledgeCategory).where(KnowledgeCategory.slug == slug)
    ).scalar_one_or_none()
    if category is None:
        raise HTTPException(404, f"Unknown category: {slug!r}")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(category, field, value)
    session.commit()
    session.refresh(category)
    return category


# ---- query: check KB first, scrape only on miss ----

class QueryIn(BaseModel):
    category: str
    query_text: str
    source_url: str | None = None


class EntryOut(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    source_url: str | None
    title: str | None
    content: str
    status: str
    fetched_at: datetime
    expires_at: datetime

    class Config:
        from_attributes = True


class QueryOut(BaseModel):
    entry: EntryOut
    hit_type: str
    stale: bool
    similarity: float | None = None


@app.post("/api/knowledge/query", response_model=QueryOut)
def query_knowledge(body: QueryIn, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    try:
        result = orchestrator.get_or_fetch(
            session,
            category_slug=body.category,
            query_text=body.query_text,
            source_url=body.source_url,
            on_stale_refresh=background_tasks.add_task,
        )
    except orchestrator.CategoryNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return QueryOut(
        entry=EntryOut.model_validate(result.entry),
        hit_type=result.hit_type,
        stale=result.stale,
        similarity=result.similarity,
    )


@app.get("/api/knowledge/entries/{entry_id}", response_model=EntryOut)
def get_entry(entry_id: uuid.UUID, session: Session = Depends(get_session)):
    entry = session.get(KnowledgeEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "Entry not found")
    return entry


class IngestIn(BaseModel):
    category: str
    query_text: str
    content: str
    title: str | None = None
    source_url: str | None = None


@app.post("/api/knowledge/ingest", response_model=EntryOut, status_code=201)
def ingest_knowledge(body: IngestIn, session: Session = Depends(get_session)):
    """直接寫入一筆知識(不經 scraper)。research-app 的 seed 腳本用;
    同 (category, source_key) 重打即更新。不寫 fetch_log(ingest 不是 fetch)。"""
    try:
        category = orchestrator._get_category(session, body.category)
    except orchestrator.CategoryNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc

    source_key = canonicalize_source_key(body.source_url, body.query_text)
    now = datetime.now(timezone.utc)
    embedding = embed_text(body.content)
    entry = find_by_source_key(session, category.id, source_key)
    if entry is None:
        entry = KnowledgeEntry(
            category_id=category.id,
            source_url=body.source_url,
            source_key=source_key,
            title=body.title,
            content=body.content,
            content_hash=content_hash(body.content),
            embedding=embedding,
            status="fresh",
            fetched_at=now,
            expires_at=compute_expiry(category, now),
            last_checked_at=now,
        )
        session.add(entry)
    else:
        entry.content = body.content
        entry.content_hash = content_hash(body.content)
        entry.embedding = embedding
        if body.title is not None:
            entry.title = body.title
        entry.status = "fresh"
        entry.fetched_at = now
        entry.last_checked_at = now
        entry.expires_at = compute_expiry(category, now)
    session.commit()
    session.refresh(entry)
    return entry


class ActivityOut(BaseModel):
    category_slug: str
    outcome: str
    query_text: str | None
    created_at: datetime

    class Config:
        from_attributes = True


@app.get("/api/knowledge/activity", response_model=list[ActivityOut])
def get_activity(run_id: str, session: Session = Depends(get_session)):
    """Looks up fetch_log rows by the external agent run id (e.g. a Foundry
    Agent Service run.id) stashed on agent_run_id when that agent was used
    as the scraper. Lets a caller who only knows the run id — the usage
    dashboard, correlating via its own telemetry — ask "was this run served
    from the knowledge base or freshly scraped?" See foundry_agent_scraper.py
    and orchestrator.py for how agent_run_id gets populated."""
    rows = session.execute(
        select(FetchLog, KnowledgeCategory.slug)
        .join(KnowledgeCategory, FetchLog.category_id == KnowledgeCategory.id)
        .where(FetchLog.agent_run_id == run_id)
        .order_by(FetchLog.created_at.desc())
    ).all()
    return [
        ActivityOut(
            category_slug=slug, outcome=log.outcome, query_text=log.query_text, created_at=log.created_at
        )
        for log, slug in rows
    ]


@app.post("/api/knowledge/entries/{entry_id}/refresh", response_model=EntryOut)
def force_refresh(entry_id: uuid.UUID, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    entry = session.get(KnowledgeEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "Entry not found")
    category = entry.category
    background_tasks.add_task(
        orchestrator.refresh_entry, entry.id, category.slug, entry.title or "", entry.source_url
    )
    entry.status = "refreshing"
    session.commit()
    session.refresh(entry)
    return entry

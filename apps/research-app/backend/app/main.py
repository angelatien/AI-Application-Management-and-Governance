import asyncio
import json
import logging
import os
import secrets
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import engine, llm, models, usage
from .config import settings
from .events import bus
from .sop import ID_PATTERN, validate_sop_dict
from .sop_store import get_store
from .telemetry import setup_telemetry
from .tools import TOOL_INFO

logger = logging.getLogger(__name__)

app = FastAPI(title="research-app")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _require_admin(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")):
    if settings.admin_api_key and not secrets.compare_digest(x_admin_key or "", settings.admin_api_key):
        raise HTTPException(401, "admin key 無效")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@app.on_event("startup")
async def _startup():
    setup_telemetry()
    bus.attach_loop(asyncio.get_running_loop())
    models.mark_interrupted_runs()
    usage.seed_today()
    app.state.run_queue = asyncio.Queue()
    app.state.worker_tasks = [
        asyncio.create_task(_worker(app.state.run_queue))
        for _ in range(settings.max_concurrent_runs)
    ]


@app.on_event("shutdown")
async def _shutdown():
    for task in app.state.worker_tasks:
        task.cancel()
    await asyncio.gather(*app.state.worker_tasks, return_exceptions=True)


async def _process_run(run_id: str) -> None:
    run = models.load_run(run_id)
    if run is None or run.status != "queued":
        return
    sop = get_store().get(run.sop_id)
    if sop is None:
        # SOP 在排隊期間被 admin 刪除:誠實標記失敗,不要讓 run 卡在 queued 永遠不動。
        run.status = "failed"
        run.error = "SOP 已被刪除,無法執行"
        run.finished_at = _now()
        models.save_run(run)
        return
    await asyncio.to_thread(engine.execute_run, run, sop)


async def _worker(queue: asyncio.Queue):
    while True:
        run_id = await queue.get()
        try:
            await _process_run(run_id)
        except Exception:
            logger.exception("run %s 執行失敗於 worker 層", run_id)


@app.get("/api/health")
def health():
    return {"status": "ok", "fake_models": settings.fake_models}


@app.get("/api/sops")
def list_sops():
    return [{
        "id": s.id, "name": s.name, "budget": s.budget, "enabled": s.enabled,
        "steps": [{
            "seq": st.seq, "id": st.id, "kind": st.kind, "name": st.name,
            "tier": st.tier, "model": st.model, "tool": st.tool,
            "soft_limit": st.soft_limit, "hard_limit": st.hard_limit,
        } for st in s.steps],
    } for s in get_store().list() if s.enabled]


@app.get("/api/admin/sops", dependencies=[Depends(_require_admin)])
def admin_list_sops():
    return [s.to_raw() for s in get_store().list()]


@app.get("/api/admin/sops/{sop_id}", dependencies=[Depends(_require_admin)])
def admin_get_sop(sop_id: str):
    sop = get_store().get(sop_id)
    if sop is None:
        raise HTTPException(404, "查無此 SOP")
    return sop.to_raw()


def _validate_tools(sop) -> None:
    """存檔時就擋掉執行期才會爆的工具設定:未知工具、工具種類與步驟種類不符、
    缺必要參數。(放在這裡而非 sop.py:tools 模組 import sop,反向會循環。)"""
    for st in sop.steps:
        if st.kind == "model":
            continue
        info = TOOL_INFO.get(st.tool)
        if info is None:
            raise ValueError(f"步驟 {st.seq}「{st.name}」: 未知的工具 {st.tool}")
        if info["kind"] != st.kind:
            raise ValueError(
                f"步驟 {st.seq}「{st.name}」: 工具 {st.tool} 屬於「{info['kind']}」步驟,"
                f"不能用在「{st.kind}」步驟")
        for key, schema in info["args_schema"].items():
            if schema.get("required") and not st.args.get(key):
                raise ValueError(f"步驟 {st.seq}「{st.name}」: 缺少必要參數 {key}")


@app.get("/api/admin/models", dependencies=[Depends(_require_admin)])
def admin_list_models(refresh: bool = False):
    """canvas 模型選單:tier 對應 + Foundry 上實際的部署清單(見 llm.list_deployments)。"""
    return llm.list_deployments(refresh=refresh)


@app.put("/api/admin/sops/{sop_id}", dependencies=[Depends(_require_admin)])
def admin_put_sop(sop_id: str, body: dict):
    if body.get("id") != sop_id:
        raise HTTPException(400, "路徑與內容的 id 不一致")
    try:
        sop = validate_sop_dict(body)
        _validate_tools(sop)
    except ValueError as e:
        raise HTTPException(400, str(e))
    get_store().save(sop)
    return sop.to_raw()


@app.delete("/api/admin/sops/{sop_id}", status_code=204, dependencies=[Depends(_require_admin)])
def admin_delete_sop(sop_id: str):
    if not ID_PATTERN.fullmatch(sop_id) or not get_store().delete(sop_id):
        raise HTTPException(404, "查無此 SOP")


@app.get("/api/tools")
def list_tools():
    return [{"name": n, **TOOL_INFO[n]} for n in sorted(TOOL_INFO)]


class RunIn(BaseModel):
    sop_id: str
    user: str = "demo-user"


@app.post("/api/runs", status_code=202)
async def create_run(body: RunIn, request: Request):
    sop = get_store().get(body.sop_id)
    if sop is None:
        raise HTTPException(404, f"未知的 SOP: {body.sop_id}")
    if not sop.enabled:
        raise HTTPException(403, "此 SOP 未啟用")
    if settings.daily_token_budget > 0 and usage.today_total() >= settings.daily_token_budget:
        raise HTTPException(429, "今日平台總用量已達上限,請明日再試")
    queued = sum(1 for r in models.list_runs() if r.status == "queued")
    if queued >= settings.max_queued_runs:
        raise HTTPException(429, "排隊已滿,請稍後再試")
    run = models.new_run(sop, user=body.user)
    models.save_run(run)
    await request.app.state.run_queue.put(run.id)
    return run.to_dict()


@app.get("/api/runs")
def list_runs():
    return [r.to_dict() for r in models.list_runs()]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    run = models.load_run(run_id)
    if run is None:
        raise HTTPException(404, "查無此執行")
    return run.to_dict()


TERMINAL = {"succeeded", "failed", "budget_exceeded", "interrupted"}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str):
    run = models.load_run(run_id)
    if run is None:
        raise HTTPException(404, "查無此執行")

    async def gen():
        q = bus.subscribe(run_id)
        try:
            fresh = models.load_run(run_id) or run
            snapshot = {"type": "snapshot", "run": fresh.to_dict(), "step": None}
            yield f"data: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
            if fresh.status in TERMINAL:
                return
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event["type"] == "run_finished":
                    return
        finally:
            bus.unsubscribe(run_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/runs/{run_id}/artifacts/{filename}")
def get_artifact(run_id: str, filename: str):
    run = models.load_run(run_id)
    if run is None or filename not in run.artifacts:
        raise HTTPException(404, "查無此產出檔")
    path = os.path.join(models.run_dir(run_id), filename)
    return FileResponse(path, filename=filename)


# admin-frontend 的 build 產出(Dockerfile 多階段建置時 copy 進 static-admin)。
# SPA 用 hash routing,StaticFiles(html=True) 只對目錄路徑回 index.html,404 不會 fallback。
# 掛在所有 /api 路由之後,本機 dev(用 vite 另開埠)沒有這個目錄時直接跳過。
STATIC_ADMIN = os.environ.get("STATIC_ADMIN_DIR", "static-admin")
if os.path.isdir(STATIC_ADMIN):
    app.mount("/admin", StaticFiles(directory=STATIC_ADMIN, html=True), name="admin")

# user-frontend 的 build 產出(Dockerfile 多階段建置時 copy 進 static-user)。
# SPA 用 hash routing,StaticFiles(html=True) 只對目錄路徑回 index.html,404 不會 fallback。
# 必須掛在所有 /api 路由之後才不會搶走它們的請求。本機 dev(用 vite 另開埠)沒有這個目錄時直接跳過。
STATIC_USER = os.environ.get("STATIC_USER_DIR", "static-user")
if os.path.isdir(STATIC_USER):
    app.mount("/", StaticFiles(directory=STATIC_USER, html=True), name="user")

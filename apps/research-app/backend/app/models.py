"""Run/StepResult 資料模型與檔案儲存。V1 不用資料庫:一個 run 一個目錄
data/runs/{run_id}/,狀態在 run.json,產出檔平放同目錄。"""
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from .config import settings
from .sop import SopDefinition

RUN_STATUSES = {"queued", "running", "succeeded", "failed", "budget_exceeded", "interrupted"}
STEP_STATUSES = {"ok", "soft_exceeded", "hard_exceeded", "failed"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class StepResult:
    seq: int
    id: str
    name: str
    kind: str
    tier: str | None
    tool: str | None
    status: str
    duration_ms: int
    tokens: int | None
    input_tokens: int
    output_tokens: int
    soft_limit: int
    hard_limit: int
    error: str | None
    # 以下兩欄為後加,舊 run.json 沒有 → 給預設值才能讀回
    model: str | None = None      # 實際呼叫的部署名
    output: str | None = None     # 步驟輸出預覽(截斷),供 canvas 試跑時調 prompt


@dataclass
class Run:
    id: str
    sop_id: str
    sop_name: str
    user: str
    status: str
    created_at: str
    budget_limit: int
    started_at: str | None = None
    finished_at: str | None = None
    tokens_used: int = 0
    est_cost: float = 0.0
    alerts: int = 0
    steps: list[StepResult] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Run":
        steps = [StepResult(**s) for s in d.pop("steps", [])]
        return cls(steps=steps, **d)


def new_run(sop: SopDefinition, user: str) -> Run:
    return Run(
        id="run-" + uuid.uuid4().hex[:12],
        sop_id=sop.id, sop_name=sop.name, user=user,
        status="queued", created_at=_now(), budget_limit=sop.budget,
    )


def runs_root() -> str:
    return os.path.join(settings.data_dir, "runs")


def run_dir(run_id: str) -> str:
    return os.path.join(runs_root(), run_id)


def save_run(run: Run) -> None:
    d = run_dir(run.id)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "run.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(run.to_dict(), f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(d, "run.json"))


def load_run(run_id: str) -> Run | None:
    path = os.path.join(run_dir(run_id), "run.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return Run.from_dict(json.load(f))


def list_runs() -> list[Run]:
    root = runs_root()
    if not os.path.isdir(root):
        return []
    runs = [r for rid in os.listdir(root) if (r := load_run(rid)) is not None]
    runs.sort(key=lambda r: r.created_at, reverse=True)
    return runs


def mark_interrupted_runs() -> None:
    """服務啟動時呼叫:上次沒跑完的 run 誠實標記,不假裝還在跑。"""
    for run in list_runs():
        if run.status in ("running", "queued"):
            run.status = "interrupted"
            run.error = "服務重啟,執行中斷"
            run.finished_at = _now()
            save_run(run)

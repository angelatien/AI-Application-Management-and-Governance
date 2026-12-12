"""SOP 執行引擎:依序執行步驟、結算 token、強制軟/硬上限與總預算。
同步函式——API 層用 worker thread 跑,事件經 events.bus 送回 event loop。"""
import time
from datetime import datetime, timezone

from opentelemetry.trace import SpanKind, Status, StatusCode

from . import models, tools, usage
from .config import estimate_cost, settings
from .events import bus
from .llm import call_model
from .models import Run, StepResult
from .sop import SopDefinition, SopStep, render_prompt
from .telemetry import tracer


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _publish(run: Run, type_: str, step: StepResult | None = None) -> None:
    bus.publish(run.id, {
        "type": type_,
        "run": run.to_dict(),
        "step": None if step is None else step.__dict__,
    })


OUTPUT_PREVIEW_CHARS = 4000


def _preview(text: str | None) -> str | None:
    if not text:
        return None
    if len(text) <= OUTPUT_PREVIEW_CHARS:
        return text
    return text[:OUTPUT_PREVIEW_CHARS] + f"\n…(已截斷,全文 {len(text)} 字)"


def _step_model(step: SopStep) -> str | None:
    """步驟會呼叫的部署名;純工具步驟或未設定模型時為 None。"""
    if "model" not in step.kind:
        return None
    try:
        return settings.resolve_deployment(step.tier, step.model)
    except ValueError:
        return None


def _run_step(step: SopStep, run: Run, ctx: dict[str, str]) -> StepResult:
    t0 = time.monotonic()
    input_tokens = output_tokens = 0
    tokens: int | None = None
    error: str | None = None
    status = "ok"
    try:
        if step.kind == "model":
            mr = call_model(settings.resolve_deployment(step.tier, step.model),
                            render_prompt(step.prompt or "", ctx),
                            step.hard_limit, fake_key=step.id)
            ctx[step.id] = mr.text
            input_tokens, output_tokens = mr.input_tokens, mr.output_tokens
            tokens = input_tokens + output_tokens
            run.est_cost += estimate_cost(mr.model, input_tokens, output_tokens)
        else:
            tr = tools.run_tool(step, run, ctx)
            ctx[step.id] = tr.text
            tokens = tr.tokens
            input_tokens, output_tokens = tr.input_tokens, tr.output_tokens
            run.artifacts.extend(tr.artifacts)
            if tr.model:
                run.est_cost += estimate_cost(tr.model, tr.input_tokens, tr.output_tokens)
    except Exception as e:  # noqa: BLE001 — 步驟失敗要落成狀態,不能讓 run 懸空
        status, error = "failed", f"{type(e).__name__}: {e}"

    if status != "failed" and tokens is not None:
        if tokens > step.hard_limit:
            status = "hard_exceeded"
        elif tokens > step.soft_limit:
            status = "soft_exceeded"

    return StepResult(
        seq=step.seq, id=step.id, name=step.name, kind=step.kind,
        tier=step.tier, tool=step.tool, status=status,
        duration_ms=int((time.monotonic() - t0) * 1000),
        tokens=tokens, input_tokens=input_tokens, output_tokens=output_tokens,
        soft_limit=step.soft_limit, hard_limit=step.hard_limit, error=error,
        model=_step_model(step), output=_preview(ctx.get(step.id)),
    )


def _step_op(step: SopStep) -> str:
    return "chat" if step.kind == "model" else "execute_tool"


def _set_step_span_attrs(span, step: SopStep, sr: StepResult) -> None:
    span.set_attribute("gen_ai.operation.name", _step_op(step))
    if step.tool:
        span.set_attribute("gen_ai.tool.name", step.tool)
    if sr.model:
        span.set_attribute("gen_ai.request.model", sr.model)
    if sr.input_tokens:
        span.set_attribute("gen_ai.usage.input_tokens", sr.input_tokens)
    if sr.output_tokens:
        span.set_attribute("gen_ai.usage.output_tokens", sr.output_tokens)
    if sr.status == "failed":
        span.set_status(Status(StatusCode.ERROR, sr.error or ""))


def execute_run(run: Run, sop: SopDefinition) -> Run:
    tr = tracer()
    with tr.start_as_current_span(f"invoke_agent {sop.name}", kind=SpanKind.INTERNAL) as root:
        root.set_attribute("gen_ai.operation.name", "invoke_agent")
        root.set_attribute("gen_ai.agent.name", sop.name)
        # 註冊為 Foundry governance 外部 Agent 時,otel_agent_id 須等於此值
        root.set_attribute("gen_ai.agent.id", sop.id)
        root.set_attribute("enduser.id", run.user)
        root.set_attribute("gen_ai.user.id", run.user)
        result = _execute_run_inner(run, sop, tr)
        if result.status != "succeeded":
            root.set_status(Status(StatusCode.ERROR, result.error or result.status))
        usage.add(result.tokens_used)
        return result


def _execute_run_inner(run: Run, sop: SopDefinition, tr) -> Run:
    ctx: dict[str, str] = {}
    run.status = "running"
    run.started_at = _now()
    models.save_run(run)
    _publish(run, "run_started")

    for step in sop.steps:
        _publish(run, "step_started",
                 StepResult(seq=step.seq, id=step.id, name=step.name, kind=step.kind,
                            tier=step.tier, tool=step.tool, status="ok", duration_ms=0,
                            tokens=None, input_tokens=0, output_tokens=0,
                            soft_limit=step.soft_limit, hard_limit=step.hard_limit, error=None,
                            model=_step_model(step)))
        with tr.start_as_current_span(
            f"{_step_op(step)} {step.name}", kind=SpanKind.INTERNAL
        ) as step_span:
            sr = _run_step(step, run, ctx)
            _set_step_span_attrs(step_span, step, sr)
        run.steps.append(sr)
        if sr.tokens:
            run.tokens_used += sr.tokens
        if sr.status == "soft_exceeded":
            run.alerts += 1
        models.save_run(run)
        _publish(run, "step_finished", sr)

        if sr.status == "failed":
            run.status = "failed"
            run.error = f"步驟 {step.seq}「{step.name}」失敗:{sr.error}"
            break
        if sr.status == "hard_exceeded":
            run.status = "budget_exceeded"
            run.error = f"步驟 {step.seq}「{step.name}」超過硬上限({sr.tokens}/{step.hard_limit}),斷點中止,已完成產出已保存"
            break
        if run.tokens_used > sop.budget:
            run.status = "budget_exceeded"
            run.error = f"超過單次執行總預算({run.tokens_used}/{sop.budget}),斷點中止,已完成產出已保存"
            break
    else:
        run.status = "succeeded"

    run.finished_at = _now()
    models.save_run(run)
    _publish(run, "run_finished")
    return run

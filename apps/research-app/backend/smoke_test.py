"""離線端到端 smoke test。執行:FAKE_MODELS=1 python smoke_test.py
所有 test_* 依序執行,任何 assert 失敗即非零退出。不需 Azure 或 KnowledgeBase。"""
import os

os.environ["FAKE_MODELS"] = "1"
os.environ["KB_BASE_URL"] = ""

from fastapi.testclient import TestClient   # noqa: E402


def test_health():
    from app.main import app
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200, r.text
        assert r.json()["fake_models"] is True


def test_sop_loads():
    from app.sop import load_all
    sops = load_all()
    sop = sops["invest-ab-comparison"]
    assert sop.name == "投資部 SOP:標的A vs 標的B 季度法說比較"
    assert sop.budget == 100000
    assert len(sop.steps) == 8
    assert [s.seq for s in sop.steps] == list(range(1, 9))
    kinds = {s.id: s.kind for s in sop.steps}
    assert kinds["fetch_reports"] == "tool"
    assert kinds["valuation"] == "tool+model"
    s6 = next(s for s in sop.steps if s.id == "comparison_analysis")
    assert (s6.soft_limit, s6.hard_limit) == (25000, 30000)


def test_sop_roundtrip_and_store():
    import shutil, json as _json
    from app.sop import validate_sop_dict, load_all
    from app.sop_store import SopStore
    sop = load_all()["invest-ab-comparison"]
    assert sop.enabled is True
    raw = sop.to_raw()
    again = validate_sop_dict(_json.loads(_json.dumps(raw)))
    assert again == sop
    # explicit "args": null (T3 admin editor writes this) must normalize to {} just like a
    # missing key, so to_raw() round-trip equality still holds
    null_args_raw = _json.loads(_json.dumps(raw))
    null_args_raw["steps"][0]["args"] = None
    sop_null = validate_sop_dict(null_args_raw)
    assert sop_null.steps[0].args == {}
    assert validate_sop_dict(_json.loads(_json.dumps(sop_null.to_raw()))) == sop_null
    # store CRUD in a temp dir
    shutil.rmtree("data/test-sops", ignore_errors=True)
    import os as _os; _os.makedirs("data/test-sops")
    st = SopStore("data/test-sops")
    assert st.list() == []
    st.save(sop)
    assert st.get("invest-ab-comparison").budget == 100000
    st2 = SopStore("data/test-sops")          # 重新載入=持久
    assert st2.get("invest-ab-comparison") is not None
    assert st.delete("invest-ab-comparison") is True
    assert st.get("invest-ab-comparison") is None
    assert st.delete("nope") is False
    # invalid id
    bad = dict(raw); bad["id"] = "Bad ID!"
    try:
        validate_sop_dict(bad); assert False
    except ValueError as e:
        assert "id" in str(e)


def test_run_store_roundtrip():
    import shutil
    from app import models
    from app.sop import load_all
    shutil.rmtree("data", ignore_errors=True)
    sop = load_all()["invest-ab-comparison"]
    run = models.new_run(sop, user="demo-user")
    assert run.status == "queued" and run.budget_limit == 100000
    run.status = "running"
    run.steps.append(models.StepResult(
        seq=1, id="fetch_reports", name="抓取標的A/B 法說與財報", kind="tool",
        tier=None, tool="fetch_reports", status="ok", duration_ms=1200,
        tokens=800, input_tokens=0, output_tokens=0, soft_limit=5000, hard_limit=5000,
        error=None))
    models.save_run(run)
    loaded = models.load_run(run.id)
    assert loaded is not None and loaded.steps[0].tokens == 800
    assert models.load_run("run-nonexistent") is None
    assert [r.id for r in models.list_runs()] == [run.id]


def test_interrupted_marking():
    from app import models
    from app.sop import load_all
    sop = load_all()["invest-ab-comparison"]
    r1 = models.new_run(sop, user="demo-user"); r1.status = "running"; models.save_run(r1)
    r2 = models.new_run(sop, user="demo-user"); r2.status = "succeeded"; models.save_run(r2)
    models.mark_interrupted_runs()
    assert models.load_run(r1.id).status == "interrupted"
    assert models.load_run(r2.id).status == "succeeded"


def test_fake_model_deterministic():
    import json as _json
    from app.llm import call_model
    r1 = call_model("small", "任意 prompt 內容", 1000, fake_key="summarize")
    r2 = call_model("small", "任意 prompt 內容", 1000, fake_key="summarize")
    assert r1.text == r2.text and r1.input_tokens == r2.input_tokens  # 確定性
    assert r1.model == "gpt-5-nano"
    rj = call_model("advanced", "x", 1000, fake_key="comparison_analysis")
    parsed = _json.loads(rj.text)
    assert "rows" in parsed and "analysis" in parsed
    rv = call_model("medium", "x", 1000, fake_key="valuation")
    pv = _json.loads(rv.text)
    assert pv["eps_a"] == 16.2 and pv["eps_b"] == 21.5


def test_seed_docs_exist():
    import os as _os
    from app.config import settings as _s
    keys = ["a-earnings-call", "a-financials", "b-earnings-call", "b-financials"]
    for k in keys:
        path = _os.path.join(_s.seed_data_dir, k + ".md")
        assert _os.path.exists(path), f"缺 {path}"
        content = open(path, encoding="utf-8").read()
        assert "示意資料" in content, f"{k} 未標示示意資料"
    assert "16.2" in open(_os.path.join(_s.seed_data_dir, "a-earnings-call.md"), encoding="utf-8").read()
    assert "21.5" in open(_os.path.join(_s.seed_data_dir, "b-earnings-call.md"), encoding="utf-8").read()


def test_fetch_reports_local():
    from app.sop import load_all
    from app.tools import run_tool
    sop = load_all()["invest-ab-comparison"]
    step = sop.steps[0]
    result = run_tool(step, run=None, ctx={})
    assert "昕曜半導體" in result.text and "宏芯科技" in result.text
    assert result.tokens > 0 and result.artifacts == []


def test_export_files():
    import shutil
    from openpyxl import load_workbook
    from pptx import Presentation
    from app import models
    from app.llm import FAKE_RESPONSES
    from app.sop import load_all
    from app.tools import run_tool
    shutil.rmtree("data", ignore_errors=True)
    sop = load_all()["invest-ab-comparison"]
    run = models.new_run(sop, user="demo-user")
    models.save_run(run)
    step = next(s for s in sop.steps if s.id == "export_files")
    ctx = {"comparison_analysis": FAKE_RESPONSES["comparison_analysis"]}
    result = run_tool(step, run, ctx)
    assert set(result.artifacts) == {"comparison.xlsx", "analysis.pptx"}
    wb = load_workbook(f"data/runs/{run.id}/comparison.xlsx")
    assert wb.active.max_row >= 7  # 標題列 + 6 rows
    prs = Presentation(f"data/runs/{run.id}/analysis.pptx")
    assert len(prs.slides) >= 2
    # fallback:壞 JSON 也要產檔
    r2 = models.new_run(sop, user="demo-user"); models.save_run(r2)
    result2 = run_tool(step, r2, {"comparison_analysis": "這不是 JSON"})
    assert set(result2.artifacts) == {"comparison.xlsx", "analysis.pptx"}


def test_valuation_model():
    from pptx import Presentation
    from app import models
    from app.llm import FAKE_RESPONSES
    from app.sop import load_all
    from app.tools import run_tool
    sop = load_all()["invest-ab-comparison"]
    run = models.new_run(sop, user="demo-user")
    models.save_run(run)
    step = next(s for s in sop.steps if s.id == "valuation")
    result = run_tool(step, run, {"forecast": FAKE_RESPONSES["forecast"]})
    assert result.artifacts == ["valuation.pptx"]
    assert result.input_tokens > 0 and result.model == "gpt-5-mini"
    prs = Presentation(f"data/runs/{run.id}/valuation.pptx")
    text = "\n".join(sh.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame)
    assert "194.4" in text  # 16.2 × 12
    assert "387.0" in text  # 21.5 × 18


def _mini_sop(soft, hard, budget=100000):
    from app.sop import SopDefinition, SopStep
    return SopDefinition(id="mini", name="mini", budget=budget, steps=(
        SopStep(seq=1, id="fetch_reports", kind="tool", name="抓取", tool="fetch_reports",
                soft_limit=soft, hard_limit=hard,
                args={"doc_keys": ["a-earnings-call"]}),
        SopStep(seq=2, id="summarize", kind="model", name="摘要", tier="small",
                soft_limit=100000, hard_limit=100000, prompt="{fetch_reports}"),
    ))


def test_render_prompt():
    from app.sop import render_prompt
    ctx = {"step-1": "資料", "summarize": "摘要"}
    # 只替換已執行步驟的 id;JSON 大括號與未知佔位符原樣保留(舊版 str.format 會直接丟例外)
    out = render_prompt('輸出 {"rows": [{"a": {"b": 1}}]} {step-1} {nope}', ctx)
    assert out == '輸出 {"rows": [{"a": {"b": 1}}]} 資料 {nope}', out
    # 舊式跳脫寫法(種子 SOP)照舊還原成單一大括號
    assert render_prompt('{{"eps": 1}} {summarize}', ctx) == '{"eps": 1} 摘要'
    # 步驟輸出本身含大括號不能被二次解讀
    assert render_prompt("{step-1}", {"step-1": "{summarize}"}) == "{summarize}"


def test_step_model_override():
    import copy
    from app import models
    from app.engine import execute_run
    from app.sop import SopDefinition, SopStep, load_all, validate_sop_dict
    sop = SopDefinition(id="pick", name="pick", budget=100000, steps=(
        SopStep(seq=1, id="step-1", kind="model", name="指定部署", model="my-new-deploy",
                soft_limit=1000, hard_limit=1000, prompt='輸出 {"k": 1}'),
        SopStep(seq=2, id="step-2", kind="model", name="依層級", tier="small",
                soft_limit=1000, hard_limit=1000, prompt="{step-1}"),
    ))
    run = models.new_run(sop, user="demo-user"); models.save_run(run)
    run = execute_run(run, sop)
    assert run.status == "succeeded", run.error
    assert run.steps[0].model == "my-new-deploy" and run.steps[1].model == "gpt-5-nano"
    assert run.steps[0].output and "fake:step-1" in run.steps[0].output
    # 舊 run.json 沒有 model/output 欄位也要讀得回來
    d = run.to_dict()
    for s in d["steps"]:
        s.pop("model"); s.pop("output")
    assert models.Run.from_dict(d).steps[0].model is None
    # model 欄位 round-trip;模型步驟必須有 tier 或 model,且 prompt 不可為空
    raw = sop.to_raw()
    assert raw["steps"][0]["model"] == "my-new-deploy" and "tier" not in raw["steps"][0]
    assert validate_sop_dict(copy.deepcopy(raw)) == sop
    for mutate in (lambda r: r["steps"][0].pop("model"),
                   lambda r: r["steps"][1].update(prompt="  ")):
        bad = copy.deepcopy(raw); mutate(bad)
        try:
            validate_sop_dict(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("應拒絕缺模型/空 prompt 的模型步驟")
    assert load_all()["invest-ab-comparison"].steps[1].model is None  # 種子 SOP 不受影響


def test_export_files_uses_previous_step():
    import shutil
    from openpyxl import load_workbook
    from app import models
    from app.sop import SopDefinition, SopStep
    from app.tools import run_tool
    shutil.rmtree("data", ignore_errors=True)
    step = SopStep(seq=2, id="step-2", kind="tool", name="輸出", tool="export_files",
                   soft_limit=1000, hard_limit=1000)
    sop = SopDefinition(id="exp", name="exp", budget=1000, steps=(step,))
    run = models.new_run(sop, user="demo-user"); models.save_run(run)
    # canvas 自建 SOP 沒有 comparison_analysis 這個 id → 取上一步;模型包了 code fence 也要解析得出來
    fenced = '```json\n{"columns": ["項目", "甲", "乙", "判定"], "rows": [{"item": "毛利率", "a": "48%", "b": "39%", "verdict": "甲"}], "analysis": "甲較優"}\n```'
    run_tool(step, run, {"step-0": "無關", "step-1": fenced})
    ws = load_workbook(f"data/runs/{run.id}/comparison.xlsx").active
    assert [c.value for c in ws[1]] == ["項目", "甲", "乙", "判定"]
    assert ws.max_row == 2 and ws["A2"].value == "毛利率"


def test_admin_models_and_tool_validation():
    import copy
    from app import llm
    from app.sop import load_all
    from app.sop_store import get_store
    from app.main import app
    base = load_all()["invest-ab-comparison"].to_raw()
    base["id"] = "test-sop-b"
    try:
        with TestClient(app) as client:
            m = client.get("/api/admin/models").json()
            assert m["tiers"] == {"small": "gpt-5-nano", "medium": "gpt-5-mini", "advanced": "gpt-5"}
            assert {d["name"] for d in m["deployments"]} >= {"gpt-5-nano", "gpt-5-mini", "gpt-5"}
            assert m["discovery_error"] is None       # fake 模式不打 Azure
            for mutate, needle in (
                (lambda r: r["steps"][0].update(tool="nope"), "未知的工具"),
                (lambda r: r["steps"][0].update(args={}), "缺少必要參數"),
                (lambda r: r["steps"][6].update(tool="valuation_model"), "不能用在"),
            ):
                bad = copy.deepcopy(base); mutate(bad)
                r = client.put("/api/admin/sops/test-sop-b", json=bad)
                assert r.status_code == 400 and needle in r.json()["detail"], r.text
            ok = copy.deepcopy(base); ok["steps"][1]["model"] = "custom-deploy"; ok["steps"][1].pop("tier")
            r = client.put("/api/admin/sops/test-sop-b", json=ok)
            assert r.status_code == 200 and r.json()["steps"][1]["model"] == "custom-deploy"
            listed = next(s for s in client.get("/api/sops").json() if s["id"] == "test-sop-b")
            assert listed["steps"][1]["model"] == "custom-deploy"
    finally:
        get_store().delete("test-sop-b")
        llm._deploy_cache.update(at=0.0, value=None)


def test_engine_failed_step():
    from app import models
    from app.engine import execute_run
    from app.sop import SopDefinition, SopStep
    sop = SopDefinition(id="bad", name="bad", budget=100000, steps=(
        SopStep(seq=1, id="boom", kind="tool", name="爆炸工具", tool="no_such_tool",
                soft_limit=1000, hard_limit=1000),
    ))
    run = models.new_run(sop, user="demo-user"); models.save_run(run)
    run = execute_run(run, sop)
    assert run.status == "failed"
    assert run.steps[0].status == "failed" and "NotImplementedError" in run.steps[0].error


def test_engine_full_run():
    import shutil
    from app import models
    from app.engine import execute_run
    from app.sop import load_all
    shutil.rmtree("data", ignore_errors=True)
    sop = load_all()["invest-ab-comparison"]
    run = models.new_run(sop, user="demo-user")
    models.save_run(run)
    run = execute_run(run, sop)
    assert run.status == "succeeded", run.error
    assert len(run.steps) == 8
    assert all(s.status == "ok" for s in run.steps)
    assert run.tokens_used > 0 and run.est_cost > 0
    assert set(run.artifacts) == {"comparison.xlsx", "analysis.pptx", "valuation.pptx"}
    persisted = models.load_run(run.id)
    assert persisted.status == "succeeded" and len(persisted.steps) == 8


def test_engine_soft_and_hard_limits():
    from app import models
    from app.engine import execute_run
    # soft:上限 1 token 必超,hard 夠大 → 告警續跑
    sop = _mini_sop(soft=1, hard=100000)
    run = models.new_run(sop, user="demo-user"); models.save_run(run)
    run = execute_run(run, sop)
    assert run.status == "succeeded"
    assert run.steps[0].status == "soft_exceeded" and run.alerts == 1
    # hard:1 token 必超 → 斷點中止,第 2 步不跑
    sop = _mini_sop(soft=1, hard=1)
    run = models.new_run(sop, user="demo-user"); models.save_run(run)
    run = execute_run(run, sop)
    assert run.status == "budget_exceeded"
    assert run.steps[0].status == "hard_exceeded" and len(run.steps) == 1


def test_engine_budget_abort():
    from app import models
    from app.engine import execute_run
    sop = _mini_sop(soft=100000, hard=100000, budget=10)  # 總預算 10 tokens,第 1 步後即爆
    run = models.new_run(sop, user="demo-user"); models.save_run(run)
    run = execute_run(run, sop)
    assert run.status == "budget_exceeded"
    assert len(run.steps) == 1 and "總預算" in run.error


def test_engine_emits_genai_spans():
    import shutil
    from opentelemetry import trace as _trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    _trace.set_tracer_provider(provider)   # 每個 process 只能設一次;本 smoke 只在這裡設

    shutil.rmtree("data", ignore_errors=True)
    from app import models
    from app.engine import execute_run
    from app.sop import load_all
    sop = load_all()["invest-ab-comparison"]
    run = models.new_run(sop, user="陳OO"); models.save_run(run)
    execute_run(run, sop)

    spans = exporter.get_finished_spans()
    assert len(spans) == 9, f"expected 9 spans, got {len(spans)}"
    root = next(s for s in spans if s.attributes.get("gen_ai.operation.name") == "invoke_agent")
    assert root.attributes["gen_ai.agent.name"] == sop.name
    assert root.attributes["enduser.id"] == "陳OO"
    assert root.attributes["gen_ai.user.id"] == "陳OO"
    assert all(s.context.trace_id == root.context.trace_id for s in spans)
    chat = [s for s in spans if s.attributes.get("gen_ai.operation.name") == "chat"]
    assert len(chat) == 5
    assert all(s.attributes.get("gen_ai.usage.input_tokens", 0) > 0 for s in chat)
    assert any(s.attributes.get("gen_ai.request.model") == "gpt-5-nano" for s in chat)
    tools = [s for s in spans if s.attributes.get("gen_ai.operation.name") == "execute_tool"]
    assert len(tools) == 3
    assert any(s.attributes.get("gen_ai.tool.name") == "fetch_reports" for s in tools)
    valuation = next(s for s in tools if s.attributes.get("gen_ai.tool.name") == "valuation_model")
    assert valuation.attributes.get("gen_ai.request.model") == "gpt-5-mini"
    assert valuation.attributes.get("gen_ai.usage.output_tokens", 0) > 0


def test_api_queue_cap():
    import shutil
    shutil.rmtree("data", ignore_errors=True)
    from app.config import settings as _s
    from app.main import app
    # 佇列上限 0:任何 POST 都直接 429,不需要真的塞滿佇列
    old = _s.max_queued_runs
    _s.max_queued_runs = 0
    try:
        with TestClient(app) as client:
            r = client.post("/api/runs", json={"sop_id": "invest-ab-comparison"})
            assert r.status_code == 429, r.text
            assert "排隊已滿" in r.json()["detail"]
    finally:
        _s.max_queued_runs = old


def test_concurrent_runs():
    # worker pool(預設 max_concurrent_runs=2)要能同時跑兩個 run,不是排隊序列執行:
    # monkeypatch engine.execute_run 為記錄起訖時間戳、sleep 0.3 的 stub,兩個 run 的
    # [start, end] 區間必須重疊,才代表兩個 worker 真的並行處理。
    import shutil
    import threading
    import time as _time
    shutil.rmtree("data", ignore_errors=True)
    from app import engine as _engine
    from app import models
    from app.main import app

    intervals: dict[str, tuple[float, float]] = {}
    lock = threading.Lock()

    def fake_execute_run(run, sop):
        t0 = _time.monotonic()
        _time.sleep(0.3)
        t1 = _time.monotonic()
        with lock:
            intervals[run.id] = (t0, t1)
        run.status = "succeeded"
        run.finished_at = "2026-01-01T00:00:00+00:00"
        models.save_run(run)
        return run

    old_execute_run = _engine.execute_run
    _engine.execute_run = fake_execute_run
    try:
        with TestClient(app) as client:
            assert len(app.state.worker_tasks) == 2
            r1 = client.post("/api/runs", json={"sop_id": "invest-ab-comparison"})
            r2 = client.post("/api/runs", json={"sop_id": "invest-ab-comparison"})
            assert r1.status_code == 202 and r2.status_code == 202
            id1, id2 = r1.json()["id"], r2.json()["id"]

            deadline = _time.time() + 10
            while _time.time() < deadline and len(intervals) < 2:
                _time.sleep(0.05)
            assert len(intervals) == 2, f"兩個 run 沒有都跑完: {intervals}"

        s1, e1 = intervals[id1]
        s2, e2 = intervals[id2]
        assert s1 < e2 and s2 < e1, f"pool=2 應同時起跑、時間須重疊,實際未重疊: {intervals}"
    finally:
        _engine.execute_run = old_execute_run
        shutil.rmtree("data", ignore_errors=True)


def test_daily_budget_cap():
    # 佇列上限(test_api_queue_cap)與日總量上限是兩種不同的 429,訊息不同,不能混淆。
    import shutil
    shutil.rmtree("data", ignore_errors=True)
    from app.config import settings as _s
    from app import models
    from app.main import app
    from app.sop import load_all

    sop = load_all()["invest-ab-comparison"]
    seed_run = models.new_run(sop, user="demo-user")
    seed_run.status = "succeeded"
    seed_run.tokens_used = 500
    models.save_run(seed_run)

    old = _s.daily_token_budget
    _s.daily_token_budget = 1
    try:
        with TestClient(app) as client:
            r = client.post("/api/runs", json={"sop_id": "invest-ab-comparison"})
            assert r.status_code == 429, r.text
            assert "今日平台總用量" in r.json()["detail"]
    finally:
        _s.daily_token_budget = old
        shutil.rmtree("data", ignore_errors=True)


def test_sops_filter_enabled():
    # GET /api/sops(公開)只回 enabled 的 SOP;/api/admin/sops 不受影響,仍看得到停用項目。
    import copy
    from app.main import app
    from app.sop import load_all, validate_sop_dict
    from app.sop_store import get_store

    base = load_all()["invest-ab-comparison"].to_raw()
    disabled_raw = copy.deepcopy(base)
    disabled_raw["id"] = "test-sop-disabled"
    disabled_raw["name"] = "停用測試 SOP"
    disabled_raw["enabled"] = False
    try:
        get_store().save(validate_sop_dict(disabled_raw))
        with TestClient(app) as client:
            ids_public = {s["id"] for s in client.get("/api/sops").json()}
            assert "test-sop-disabled" not in ids_public
            ids_admin = {s["id"] for s in client.get("/api/admin/sops").json()}
            assert "test-sop-disabled" in ids_admin
    finally:
        get_store().delete("test-sop-disabled")


def test_tools_registry():
    from app.tools import TOOLS, TOOL_INFO
    assert set(TOOL_INFO) == set(TOOLS)
    from app.main import app
    with TestClient(app) as client:
        r = client.get("/api/tools"); assert r.status_code == 200
        items = r.json()
        assert [i["name"] for i in items] == sorted(TOOL_INFO)
        fr = next(i for i in items if i["name"] == "fetch_reports")
        assert fr["title"] == "抓取知識庫文件" and fr["kind"] == "tool"
        assert "doc_keys" in fr["args_schema"]


def test_admin_sop_crud():
    import copy
    from app.config import settings as _s
    from app.sop import load_all
    from app.sop_store import get_store
    from app.main import app
    base = load_all()["invest-ab-comparison"].to_raw()
    try:
        with TestClient(app) as client:
            # 無 key 設定 → 放行
            r = client.get("/api/admin/sops"); assert r.status_code == 200
            assert any(s["id"] == "invest-ab-comparison" for s in r.json())
            # 建立新 SOP
            new = copy.deepcopy(base); new["id"] = "test-sop-a"; new["name"] = "測試SOP A"
            r = client.put("/api/admin/sops/test-sop-a", json=new)
            assert r.status_code == 200 and r.json()["name"] == "測試SOP A"
            assert any(s["id"] == "test-sop-a" and s["enabled"] for s in client.get("/api/sops").json())
            # 驗證錯誤
            bad = copy.deepcopy(new); bad["steps"][0]["kind"] = "wat"
            assert client.put("/api/admin/sops/test-sop-a", json=bad).status_code == 400
            assert client.put("/api/admin/sops/mismatch", json=new).status_code == 400
            # 型別錯誤要 400,不能變成未捕捉的 TypeError → 500
            bad_budget = copy.deepcopy(new); bad_budget["budget"] = "lots"
            assert client.put("/api/admin/sops/test-sop-a", json=bad_budget).status_code == 400
            bad_steps = copy.deepcopy(new); bad_steps["steps"] = "abc"
            assert client.put("/api/admin/sops/test-sop-a", json=bad_steps).status_code == 400
            bad_soft_limit = copy.deepcopy(new); bad_soft_limit["steps"][0]["soft_limit"] = "10"
            assert client.put("/api/admin/sops/test-sop-a", json=bad_soft_limit).status_code == 400
            bad_name = copy.deepcopy(new); bad_name["name"] = None
            assert client.put("/api/admin/sops/test-sop-a", json=bad_name).status_code == 400
            # 殘缺 body(缺欄位)要回 400,不能變成未捕捉的 KeyError → 500
            missing_steps = copy.deepcopy(new); del missing_steps["steps"]
            r = client.put("/api/admin/sops/test-sop-a", json=missing_steps)
            assert r.status_code == 400, r.text
            missing_kind = copy.deepcopy(new); del missing_kind["steps"][0]["kind"]
            r = client.put("/api/admin/sops/test-sop-a", json=missing_kind)
            assert r.status_code == 400, r.text
            # 不合法 id pattern 的刪除要 404,不要讓奇怪字元流進檔案路徑
            assert client.delete("/api/admin/sops/Not_Valid_ID!").status_code == 404
            # 停用 → run 被拒
            new["enabled"] = False
            client.put("/api/admin/sops/test-sop-a", json=new)
            r = client.post("/api/runs", json={"sop_id": "test-sop-a"})
            assert r.status_code == 403 and "未啟用" in r.json()["detail"]
            # 刪除
            assert client.delete("/api/admin/sops/test-sop-a").status_code == 204
            assert client.get("/api/admin/sops/test-sop-a").status_code == 404
            assert client.delete("/api/admin/sops/test-sop-a").status_code == 404
        # key gate
        _s.admin_api_key = "sekret"
        try:
            with TestClient(app) as client:
                assert client.get("/api/admin/sops").status_code == 401
                assert client.get("/api/admin/sops", headers={"X-Admin-Key": "wrong"}).status_code == 401
                assert client.get("/api/admin/sops", headers={"X-Admin-Key": "sekret"}).status_code == 200
                assert client.get("/api/sops").status_code == 200   # 公開端點不受影響
        finally:
            _s.admin_api_key = ""
    finally:
        # 確保測試殘留的 test-sop-a 檔案(不論成功或失敗)都清掉,repeated runs 才會維持綠燈
        get_store().delete("test-sop-a")


def test_admin_static_mount():
    # main.py 在模組載入當下(頂層)判斷 STATIC_ADMIN_DIR 存不存在來決定要不要掛載
    # /admin,不是每個 request 才判斷。但 app.main 在本檔案較早的 test(如
    # test_admin_sop_crud)已經被 import 過並快取進 sys.modules,那時目錄還不存在,
    # 所以掛載判斷已經跑過且結果是「不掛」。要驗證「目錄存在時會掛載」,得先建立
    # 假目錄、設好環境變數,再用 importlib.reload 讓 app.main 重新執行一次頂層程式碼
    # ——比另開 subprocess 簡單,且測完馬上把環境變數與模組狀態復原,不留副作用讓
    # 後面的 test 意外看到 /admin 掛載或殘留目錄。
    import importlib
    import shutil
    from app import main as main_module

    static_dir = os.path.abspath("data/test-static-admin")
    shutil.rmtree(static_dir, ignore_errors=True)
    os.makedirs(static_dir)
    marker = "SMOKE-ADMIN-MARKER-42"
    with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(f"<html><body>{marker}</body></html>")

    old_env = os.environ.get("STATIC_ADMIN_DIR")
    os.environ["STATIC_ADMIN_DIR"] = static_dir
    try:
        importlib.reload(main_module)
        with TestClient(main_module.app) as client:
            r = client.get("/admin/")
            assert r.status_code == 200 and marker in r.text, r.text
            # 掛載 /admin 不能弄壞既有 API 路由
            assert client.get("/api/health").status_code == 200
            assert client.get("/api/sops").status_code == 200
    finally:
        if old_env is None:
            os.environ.pop("STATIC_ADMIN_DIR", None)
        else:
            os.environ["STATIC_ADMIN_DIR"] = old_env
        shutil.rmtree(static_dir, ignore_errors=True)
        importlib.reload(main_module)  # 還原成未掛載狀態,不讓後續 test 看到殘留掛載


def test_user_static_mount():
    # 根路徑掛載必須在 /admin 與所有 /api 路由「之後」才安全:StaticFiles(html=True) 會回應
    # 任何沒被前面路由攔到的路徑(含 404 fallback 到 index.html)。FastAPI 依註冊順序解析路
    # 由,掛載順序若錯了(例如 root 掛在 /admin 前面),root mount 可能搶走 /admin/* 或
    # /api/* 的請求。這裡同時準備 static-admin 與 static-user 兩個假目錄(各自不同
    # marker),用 importlib.reload 讓 app.main 依現有環境變數重新掛載,一次驗證兩者都路由
    # 到各自內容、且 /api 端點不受影響,測完復原環境變數與模組狀態不留副作用。
    import importlib
    import shutil
    from app import main as main_module

    admin_dir = os.path.abspath("data/test-static-admin-2")
    user_dir = os.path.abspath("data/test-static-user")
    shutil.rmtree(admin_dir, ignore_errors=True)
    shutil.rmtree(user_dir, ignore_errors=True)
    os.makedirs(admin_dir)
    os.makedirs(user_dir)
    admin_marker = "SMOKE-ADMIN-MARKER-99"
    user_marker = "SMOKE-USER-MARKER-77"
    with open(os.path.join(admin_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(f"<html><body>{admin_marker}</body></html>")
    with open(os.path.join(user_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(f"<html><body>{user_marker}</body></html>")

    old_admin_env = os.environ.get("STATIC_ADMIN_DIR")
    old_user_env = os.environ.get("STATIC_USER_DIR")
    os.environ["STATIC_ADMIN_DIR"] = admin_dir
    os.environ["STATIC_USER_DIR"] = user_dir
    try:
        importlib.reload(main_module)
        with TestClient(main_module.app) as client:
            r = client.get("/")
            assert r.status_code == 200 and user_marker in r.text, r.text
            r_admin = client.get("/admin/")
            assert r_admin.status_code == 200 and admin_marker in r_admin.text, r_admin.text
            assert user_marker not in r_admin.text
            assert admin_marker not in r.text
            # 根掛載不能弄壞既有 API 路由與 /admin
            assert client.get("/api/health").status_code == 200
            assert client.get("/api/sops").status_code == 200
    finally:
        if old_admin_env is None:
            os.environ.pop("STATIC_ADMIN_DIR", None)
        else:
            os.environ["STATIC_ADMIN_DIR"] = old_admin_env
        if old_user_env is None:
            os.environ.pop("STATIC_USER_DIR", None)
        else:
            os.environ["STATIC_USER_DIR"] = old_user_env
        shutil.rmtree(admin_dir, ignore_errors=True)
        shutil.rmtree(user_dir, ignore_errors=True)
        importlib.reload(main_module)  # 還原成未掛載狀態,不讓後續 test 意外看到殘留掛載


def test_worker_deleted_sop():
    # SOP 被刪除發生在 run 進 queue 之後、worker 撈到之前——TestClient 裡真的排隊競速時機
    # 抓不準,所以直接呼叫 worker 的核心邏輯 _process_run,決定性地驗證「SOP 已消失」分支:
    # run 要被誠實標記 failed,而不是卡在 queued 永遠不動。
    import asyncio as _asyncio
    from app import models
    from app.sop import load_all
    from app.main import _process_run
    sop = load_all()["invest-ab-comparison"]
    run = models.new_run(sop, user="demo-user")
    run.sop_id = "no-such-sop-deleted"   # 模擬 get_store().get() 找不到的情況
    models.save_run(run)
    _asyncio.run(_process_run(run.id))
    loaded = models.load_run(run.id)
    assert loaded.status == "failed"
    assert loaded.error == "SOP 已被刪除,無法執行"
    assert loaded.finished_at is not None


def test_api_end_to_end():
    import shutil
    import time as _time
    shutil.rmtree("data", ignore_errors=True)
    from app.main import app
    with TestClient(app) as client:
        sops = client.get("/api/sops").json()
        assert sops[0]["id"] == "invest-ab-comparison"
        assert "prompt" not in sops[0]["steps"][0]

        assert client.post("/api/runs", json={"sop_id": "no-such"}).status_code == 404

        r = client.post("/api/runs", json={"sop_id": "invest-ab-comparison"})
        assert r.status_code == 202
        run_id = r.json()["id"]

        deadline = _time.time() + 30
        status = None
        while _time.time() < deadline:
            status = client.get(f"/api/runs/{run_id}").json()["status"]
            if status in ("succeeded", "failed", "budget_exceeded"):
                break
            _time.sleep(0.3)
        assert status == "succeeded", f"run 終態 {status}"

        final = client.get(f"/api/runs/{run_id}").json()
        assert final["user"] == "demo-user" and len(final["steps"]) == 8

        listed = client.get("/api/runs").json()
        assert listed[0]["id"] == run_id

        x = client.get(f"/api/runs/{run_id}/artifacts/comparison.xlsx")
        assert x.status_code == 200 and len(x.content) > 1000
        assert client.get(f"/api/runs/{run_id}/artifacts/../run.json").status_code in (404, 422)
        assert client.get(f"/api/runs/{run_id}/artifacts/nope.xlsx").status_code == 404


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(
        (n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)
    ):
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL {name}: {e}")
    raise SystemExit(1 if failures else 0)

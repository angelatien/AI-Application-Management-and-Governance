"""工具步驟實作。每個工具回傳 ToolResult;token 估算慣例 max(1, len(text)//4)。"""
import json
import os
from dataclasses import dataclass, field

from openpyxl import Workbook
from pptx import Presentation

from . import kb, models
from .config import settings
from .llm import call_model
from .sop import SopStep, render_prompt


@dataclass
class ToolResult:
    text: str
    tokens: int
    artifacts: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    model: str | None = None


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _artifact_path(run, filename: str) -> str:
    d = models.run_dir(run.id)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, filename)


def _loads_lenient(text: str):
    """解析模型輸出的 JSON。模型常無視「不要 code fence」而包上 ```json … ```,
    或在前後加說明文字——取第一個 { 到最後一個 } 之間再解析。失敗丟 ValueError。"""
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start:end + 1])


def _fetch_reports(step: SopStep, run, ctx: dict[str, str]) -> ToolResult:
    parts = []
    for key in step.args["doc_keys"]:
        if settings.kb_base_url:
            content = kb.fetch_document(key)
        else:
            path = os.path.join(settings.seed_data_dir, key + ".md")
            if not os.path.isfile(path):
                available = sorted(fn[:-3] for fn in os.listdir(settings.seed_data_dir)
                                   if fn.endswith(".md"))
                raise FileNotFoundError(
                    f"找不到文件 key「{key}」;可用的 key:{'、'.join(available) or '(無)'}")
            with open(path, encoding="utf-8") as f:
                content = f.read()
        parts.append(f"<!-- doc: {key} -->\n{content}")
    text = "\n\n".join(parts)
    return ToolResult(text=text, tokens=_estimate_tokens(text))


def _export_files(step: SopStep, run, ctx: dict[str, str]) -> ToolResult:
    # 匯出來源:id 為 comparison_analysis 的步驟輸出;canvas 自建的 SOP 步驟 id 是
    # step-N,沒有這個 id → 改用「上一步」的輸出,而不是默默匯出空檔。
    raw = ctx.get("comparison_analysis")
    if raw is None:
        raw = list(ctx.values())[-1] if ctx else ""
    headers = ["比較項目", "標的A 昕曜半導體", "標的B 宏芯科技", "優劣判定"]
    try:
        data = _loads_lenient(raw)
        rows = data["rows"]
        analysis = data.get("analysis", "")
        cols = data.get("columns")
        if isinstance(cols, list) and len(cols) == 4 and all(isinstance(c, str) for c in cols):
            headers = cols
    except (ValueError, KeyError, TypeError, AttributeError):
        rows, analysis = None, raw

    wb = Workbook()
    ws = wb.active
    ws.title = "AB比較"
    if rows is not None:
        ws.append(headers)
        for r in rows:
            ws.append([r.get("item", ""), r.get("a", ""), r.get("b", ""), r.get("verdict", "")])
    else:
        ws["A1"] = analysis
    wb.save(_artifact_path(run, "comparison.xlsx"))

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "標的A vs 標的B 季度法說比較(示意)"
    slide.placeholders[1].text = run.sop_name if run else ""
    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "整體優劣總評"
    slide2.placeholders[1].text = analysis if isinstance(analysis, str) else ""
    prs.save(_artifact_path(run, "analysis.pptx"))

    text = raw
    return ToolResult(
        text=text, tokens=_estimate_tokens(text),
        artifacts=["comparison.xlsx", "analysis.pptx"],
    )


def _valuation_model(step: SopStep, run, ctx: dict[str, str]) -> ToolResult:
    prompt = render_prompt(step.prompt or "", ctx)
    mr = call_model(settings.resolve_deployment(step.tier, step.model),
                    prompt, step.hard_limit, fake_key=step.id)
    try:
        data = _loads_lenient(mr.text)
        eps = {"標的A 昕曜半導體": (float(data["eps_a"]), data.get("narrative_a", "")),
               "標的B 宏芯科技": (float(data["eps_b"]), data.get("narrative_b", ""))}
    except (ValueError, KeyError, TypeError, AttributeError):
        eps = {}

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "估價模型:EPS → 年底目標價(示意)"
    slide.placeholders[1].text = "P/E 情境:" + " / ".join(
        str(p) for p in step.args["pe_scenarios"])
    for name, (e, narrative) in eps.items():
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = f"{name}(全年 EPS {e})"
        lines = [f"P/E {p} → 目標價 {round(e * p, 1)}" for p in step.args["pe_scenarios"]]
        s.placeholders[1].text = "\n".join(lines + ["", narrative])
    if not eps:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = "估值解析失敗"
        s.placeholders[1].text = mr.text[:500]
    prs.save(_artifact_path(run, "valuation.pptx"))

    return ToolResult(
        text=mr.text, tokens=mr.input_tokens + mr.output_tokens,
        artifacts=["valuation.pptx"],
        input_tokens=mr.input_tokens, output_tokens=mr.output_tokens, model=mr.model,
    )


TOOLS = {
    "fetch_reports": _fetch_reports,
    "export_files": _export_files,
    "valuation_model": _valuation_model,
}

TOOL_INFO = {
    "fetch_reports": {
        "title": "抓取知識庫文件",
        "description": "依 doc_keys 從 KnowledgeBase(或本地範例)取回文件內容",
        "kind": "tool", "has_model": False,
        "args_schema": {"doc_keys": {"type": "list[str]", "required": True,
                                     "description": "要抓取的文件 key 清單"}},
    },
    "export_files": {
        "title": "輸出 Excel+PPT",
        "description": "把比較分析結果輸出為 comparison.xlsx 與 analysis.pptx。"
                       "來源是 id 為 comparison_analysis 的步驟輸出,沒有時用上一步的輸出;"
                       "內容需為 JSON:{\"rows\": [{\"item\", \"a\", \"b\", \"verdict\"}], "
                       "\"analysis\": \"…\"}(可套用範例 prompt「比較表 JSON」)",
        "kind": "tool", "has_model": False, "args_schema": {},
    },
    "valuation_model": {
        "title": "估價模型",
        "description": "EPS × P/E 情境計算目標價並輸出 valuation.pptx(含模型解讀)。"
                       "prompt 需讓模型輸出 JSON:{\"eps_a\", \"eps_b\", \"narrative_a\", "
                       "\"narrative_b\"}(可套用範例 prompt「估值 JSON」)",
        "kind": "tool+model", "has_model": True,
        "args_schema": {"pe_scenarios": {"type": "list[number]", "required": True,
                                         "description": "P/E 倍數情境"}},
    },
}


def run_tool(step: SopStep, run, ctx: dict[str, str]) -> ToolResult:
    fn = TOOLS.get(step.tool)
    if fn is None:
        raise NotImplementedError(f"未知工具: {step.tool}")
    return fn(step, run, ctx)

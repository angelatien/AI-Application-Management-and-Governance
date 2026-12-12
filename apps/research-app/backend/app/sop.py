"""SOP 定義載入。SOP 是資料不是程式:V2 的 canvas 編輯器就是編輯這些 JSON。"""
import json
import os
import re
from dataclasses import dataclass, field

from .config import settings

VALID_KINDS = {"tool", "model", "tool+model"}
VALID_TIERS = {"small", "medium", "advanced"}
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")


@dataclass(frozen=True)
class SopStep:
    seq: int
    id: str
    kind: str
    name: str
    soft_limit: int
    hard_limit: int
    tool: str | None = None
    tier: str | None = None
    prompt: str | None = None
    args: dict = field(default_factory=dict)
    # 明確指定的 Foundry 部署名;None = 依 tier 由平台設定對應
    model: str | None = None


@dataclass(frozen=True)
class SopDefinition:
    id: str
    name: str
    budget: int
    steps: tuple[SopStep, ...]
    enabled: bool = True

    def to_raw(self) -> dict:
        """完整 round-trip dict:validate_sop_dict(json 轉一圈) == self。"""
        steps = []
        for s in self.steps:
            sd = {
                "seq": s.seq, "id": s.id, "kind": s.kind, "name": s.name,
                "soft_limit": s.soft_limit, "hard_limit": s.hard_limit,
            }
            if s.tool is not None:
                sd["tool"] = s.tool
            if s.tier is not None:
                sd["tier"] = s.tier
            if s.model is not None:
                sd["model"] = s.model
            if s.prompt is not None:
                sd["prompt"] = s.prompt
            if s.args:
                sd["args"] = s.args
            steps.append(sd)
        return {
            "id": self.id, "name": self.name, "budget": self.budget,
            "enabled": self.enabled, "steps": steps,
        }


def validate_sop_dict(raw: dict) -> SopDefinition:
    sop_id = raw.get("id", "")
    if not isinstance(sop_id, str) or not ID_PATTERN.fullmatch(sop_id):
        raise ValueError(f"{sop_id}: id 只能含小寫英數與連字號")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError(f"{sop_id}: enabled 必須是布林值")
    try:
        name = raw["name"]
        budget = raw["budget"]
        raw_steps = raw["steps"]
    except KeyError as e:
        raise ValueError(f"{sop_id}: 缺少必要欄位 {e}") from e

    if not isinstance(name, str) or not name:
        raise ValueError(f"{sop_id}: name 必須是非空字串")
    if not isinstance(budget, int) or isinstance(budget, bool) or budget <= 0:
        raise ValueError(f"{sop_id}: budget 必須是正整數")
    if (
        not isinstance(raw_steps, list)
        or not raw_steps
        or not all(isinstance(s, dict) for s in raw_steps)
    ):
        raise ValueError(f"{sop_id}: steps 必須是非空陣列")

    try:
        steps = []
        seen_ids: set[str] = set()
        for s in raw_steps:
            seq = s["seq"]
            if not isinstance(seq, int) or isinstance(seq, bool):
                raise ValueError(f"{sop_id}: step {seq}: seq 必須是整數")
            step_id = s["id"]
            if not isinstance(step_id, str) or not step_id:
                raise ValueError(f"{sop_id}: step {seq}: id 必須是字串")
            kind = s["kind"]
            if not isinstance(kind, str):
                raise ValueError(f"{sop_id}: step {seq}: kind 必須是字串")
            step_name = s["name"]
            if not isinstance(step_name, str) or not step_name:
                raise ValueError(f"{sop_id}: step {seq}: name 必須是字串")
            soft_limit = s["soft_limit"]
            if not isinstance(soft_limit, int) or isinstance(soft_limit, bool):
                raise ValueError(f"{sop_id}: step {seq}: soft_limit 必須是整數")
            hard_limit = s["hard_limit"]
            if not isinstance(hard_limit, int) or isinstance(hard_limit, bool):
                raise ValueError(f"{sop_id}: step {seq}: hard_limit 必須是整數")
            tool = s.get("tool")
            if tool is not None and not isinstance(tool, str):
                raise ValueError(f"{sop_id}: step {seq}: tool 必須是字串或 null")
            tier = s.get("tier")
            if tier is not None and not isinstance(tier, str):
                raise ValueError(f"{sop_id}: step {seq}: tier 必須是字串或 null")
            model = s.get("model") or None
            if model is not None and (not isinstance(model, str) or not model.strip()
                                      or len(model) > 128):
                raise ValueError(f"{sop_id}: step {seq}: model 必須是非空字串(部署名)")
            model = model.strip() if model else None
            prompt = s.get("prompt")
            if prompt is not None and not isinstance(prompt, str):
                raise ValueError(f"{sop_id}: step {seq}: prompt 必須是字串或 null")
            # explicit "args": null and a missing "args" key must normalize to the same
            # value ({}), otherwise to_raw() (which omits falsy args) round-trips a null-args
            # step into a different SopStep than the one that was validated from it.
            args = s.get("args") or {}
            if not isinstance(args, dict):
                raise ValueError(f"{sop_id}: step {seq}: args 必須是物件")

            if kind not in VALID_KINDS:
                raise ValueError(f"{sop_id}: step {seq} 不合法的 kind: {kind}")
            if tier is not None and tier not in VALID_TIERS:
                raise ValueError(f"{sop_id}: step {seq} 不合法的 tier: {tier}")
            if "model" in kind and not (tier or model):
                raise ValueError(f"{sop_id}: step {seq} 含模型但未選擇模型(tier 或 model)")
            if "model" in kind and not (prompt or "").strip():
                raise ValueError(f"{sop_id}: step {seq} 含模型但 prompt 為空")
            if kind != "model" and not tool:
                raise ValueError(f"{sop_id}: step {seq} 為工具步驟但缺 tool")
            if step_id in seen_ids:
                raise ValueError(f"{sop_id}: 重複的 step id: {step_id}")
            seen_ids.add(step_id)
            if soft_limit > hard_limit:
                raise ValueError(f"{sop_id}: step {seq} soft_limit > hard_limit")
            steps.append(SopStep(
                seq=seq, id=step_id, kind=kind, name=step_name,
                soft_limit=soft_limit, hard_limit=hard_limit,
                tool=tool, tier=tier, prompt=prompt, args=args, model=model,
            ))
        steps.sort(key=lambda s: s.seq)
    except KeyError as e:
        raise ValueError(f"{sop_id}: 缺少必要欄位 {e}") from e
    return SopDefinition(
        id=sop_id, name=name, budget=budget,
        steps=tuple(steps), enabled=enabled,
    )


_PLACEHOLDER = re.compile(r"\{([A-Za-z0-9_][A-Za-z0-9_-]*)\}")


class _KeepUnknown(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def render_prompt(template: str, ctx: dict[str, str]) -> str:
    """把 prompt 裡的 {步驟id} 換成該步驟的輸出。

    只替換「已執行步驟的 id」;其他大括號原樣保留,所以 prompt 可以直接寫 JSON
    範例(例如 {"rows": [...]}),不必跳脫。原本用 str.format 時,任何字面大括號
    都會讓步驟以 KeyError/ValueError 失敗。

    相容舊寫法:含有 `{{` 的 prompt 視為依 str.format 規則跳脫過(種子 SOP 即是),
    照舊規則處理,`{{`/`}}` 還原為單一大括號。
    """
    if "{{" in template:
        try:
            return template.format_map(_KeepUnknown(ctx))
        except (ValueError, IndexError, KeyError, AttributeError):
            pass  # 新舊寫法混用 → 退回下面的寬鬆替換
    return _PLACEHOLDER.sub(
        lambda m: ctx[m.group(1)] if m.group(1) in ctx else m.group(0), template)


def load_sop(path: str) -> SopDefinition:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    try:
        return validate_sop_dict(raw)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from e


def load_all() -> dict[str, SopDefinition]:
    out: dict[str, SopDefinition] = {}
    for fn in sorted(os.listdir(settings.sops_dir)):
        if fn.endswith(".json"):
            sop = load_sop(os.path.join(settings.sops_dir, fn))
            out[sop.id] = sop
    return out

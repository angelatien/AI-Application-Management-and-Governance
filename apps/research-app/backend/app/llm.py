"""模型呼叫層。FAKE_MODELS=1 → 依 fake_key 回確定性 canned 回應(離線開發/smoke);
否則走 Azure OpenAI(Foundry 部署)+ AAD,禁用 API key。"""
import json
import logging
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

from .config import settings

logger = logging.getLogger(__name__)


@dataclass
class ModelResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str


FAKE_RESPONSES: dict[str, str] = {
    "summarize": (
        "【昕曜半導體】\n- Q2 營收 82.4 億,QoQ +8.3%\n- 毛利率 48.2%,優於財測區間上緣\n"
        "- EPS 4.12,QoQ +12.9%\n- 資本支出 21 億,聚焦先進封裝\n- 下半年展望審慎樂觀\n"
        "【宏芯科技】\n- Q2 營收 121.7 億,QoQ +3.0%\n- 毛利率 39.6%,持平\n"
        "- EPS 5.48,YoY +25.7%\n- 資本支出 35 億,擴充車用產能\n- 車用需求為主要成長動能"
    ),
    "classify": (
        "[財務面][昕曜] Q2 營收 82.4 億,QoQ +8.3%\n[財務面][昕曜] 毛利率 48.2%\n"
        "[基本面][昕曜] 先進封裝產能擴充\n[財務面][宏芯] Q2 營收 121.7 億\n"
        "[財務面][宏芯] EPS 5.48,YoY +25.7%\n[基本面][宏芯] 車用需求為主要成長動能"
    ),
    "cross_compare": (
        "昕曜半導體:營收 QoQ +8.3%(76.1→82.4 億)、YoY +27.2%(64.8→82.4 億);"
        "EPS QoQ +12.9%(3.65→4.12)、YoY +38.3%(2.98→4.12)。毛利率較前季上升。\n"
        "宏芯科技:營收 QoQ +3.0%(118.2→121.7 億)、YoY +17.6%(103.5→121.7 億);"
        "EPS QoQ +5.2%(5.21→5.48)、YoY +25.7%(4.36→5.48)。資本支出強度較高。"
    ),
    "forecast": (
        "昕曜半導體:下季營收 86~90 億,毛利率 47~49%,全年 EPS 預估 16.2。\n"
        "宏芯科技:下季營收 125~130 億,毛利率 38~40%,全年 EPS 預估 21.5。"
    ),
    "comparison_analysis": json.dumps({
        "rows": [
            {"item": "營收規模與成長", "a": "82.4 億,QoQ +8.3%", "b": "121.7 億,QoQ +3.0%",
             "verdict": "規模宏芯較大,成長動能昕曜較強"},
            {"item": "毛利率", "a": "48.2%", "b": "39.6%", "verdict": "昕曜較優,產品組合較佳"},
            {"item": "EPS 與成長", "a": "4.12,YoY +38.3%", "b": "5.48,YoY +25.7%",
             "verdict": "絕對值宏芯高,成長率昕曜勝"},
            {"item": "資本支出強度", "a": "21 億(營收占比 25%)", "b": "35 億(占比 29%)",
             "verdict": "宏芯投入較重,短期折舊壓力較大"},
            {"item": "下季展望", "a": "86~90 億", "b": "125~130 億", "verdict": "兩者皆正向,昕曜增幅較大"},
            {"item": "全年 EPS 預估", "a": "16.2", "b": "21.5", "verdict": "宏芯較高"},
        ],
        "analysis": "昕曜半導體成長性與毛利率結構較佳,宏芯科技規模與獲利絕對值領先;"
                    "若重視成長動能選昕曜,重視穩定規模選宏芯。(示意分析,非投資建議)",
    }, ensure_ascii=False),
    "valuation": json.dumps({
        "eps_a": 16.2, "eps_b": 21.5,
        "narrative_a": "以全年 EPS 16.2 計,對應本益比情境之目標價區間如表。(示意)",
        "narrative_b": "以全年 EPS 21.5 計,對應本益比情境之目標價區間如表。(示意)",
    }, ensure_ascii=False),
}


def _fake_call(prompt: str, fake_key: str, deployment: str) -> ModelResult:
    text = FAKE_RESPONSES.get(fake_key, f"[fake:{fake_key}] 無 canned 回應")
    return ModelResult(
        text=text,
        input_tokens=max(1, len(prompt) // 4),
        output_tokens=max(1, len(text) // 4),
        model=deployment,
    )


OPENAI_SCOPE = "https://cognitiveservices.azure.com/.default"
ARM_SCOPE = "https://management.azure.com/.default"
# 資料平面的「列出部署」只存在於舊 api-version(2024-10-21 會回 404);
# 2023-03-15-preview 已實測可用。
LIST_DEPLOYMENTS_API_VERSION = "2023-03-15-preview"
ARM_DEPLOYMENTS_API_VERSION = "2023-05-01"
# 不能當聊天模型用的部署,不放進 canvas 的模型選單
_NON_CHAT_MARKERS = ("embedding", "whisper", "tts", "dall-e", "gpt-image", "sora")


@lru_cache(maxsize=1)
def _credential():
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential()


@lru_cache(maxsize=1)
def _client():
    from azure.identity import get_bearer_token_provider
    from openai import AzureOpenAI
    if not settings.foundry_openai_endpoint:
        raise RuntimeError("FOUNDRY_OPENAI_ENDPOINT 未設定,且 FAKE_MODELS!=1")
    provider = get_bearer_token_provider(_credential(), OPENAI_SCOPE)
    return AzureOpenAI(
        azure_endpoint=settings.foundry_openai_endpoint,
        azure_ad_token_provider=provider,
        api_version="2024-10-21",
    )


# ------------------------------------------------------------ 部署清單 ---
def _discover_data_plane() -> list[dict]:
    import httpx
    token = _credential().get_token(OPENAI_SCOPE).token
    url = (settings.foundry_openai_endpoint.rstrip("/")
           + f"/openai/deployments?api-version={LIST_DEPLOYMENTS_API_VERSION}")
    r = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
    r.raise_for_status()
    return [{"name": d["id"], "model": d.get("model") or ""}
            for d in r.json().get("data", [])
            if d.get("id") and d.get("status", "succeeded") == "succeeded"]


def _discover_arm() -> list[dict]:
    import httpx
    token = _credential().get_token(ARM_SCOPE).token
    url = ("https://management.azure.com" + settings.foundry_resource_id.rstrip("/")
           + f"/deployments?api-version={ARM_DEPLOYMENTS_API_VERSION}")
    out: list[dict] = []
    while url:
        r = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        r.raise_for_status()
        body = r.json()
        for d in body.get("value", []):
            props = d.get("properties") or {}
            if d.get("name") and props.get("provisioningState", "Succeeded") == "Succeeded":
                out.append({"name": d["name"],
                            "model": (props.get("model") or {}).get("name") or ""})
        url = body.get("nextLink")
    return out


_deploy_cache: dict = {"at": 0.0, "value": None}
_deploy_lock = threading.Lock()
DEPLOYMENTS_TTL_SECONDS = 60


def list_deployments(refresh: bool = False) -> dict:
    """canvas 模型選單的資料來源。回傳:
        {"tiers": {tier: 部署名}, "deployments": [{"name", "model", "source"}],
         "discovery_error": str | None}
    source: foundry = 從 Foundry 列舉到的;config = MODEL_DEPLOYMENTS 手動補的;
            tier = 只出現在 tier 對應裡(列舉不到,可能尚未部署)。
    列舉失敗不丟例外——選單仍可用 tier / 手動輸入,錯誤放在 discovery_error。"""
    with _deploy_lock:
        cached = _deploy_cache["value"]
        if (cached is not None and not refresh
                and time.monotonic() - _deploy_cache["at"] < DEPLOYMENTS_TTL_SECONDS):
            return cached

        found: dict[str, dict] = {}
        errors: list[str] = []
        if settings.fake_models:
            pass  # 離線模式不打 Azure;下面仍會列出 tier 與手動設定的部署
        else:
            sources = []
            if settings.foundry_openai_endpoint:
                sources.append(("Foundry 端點", _discover_data_plane))
            if settings.foundry_resource_id:
                sources.append(("ARM", _discover_arm))
            if not sources:
                errors.append("FOUNDRY_OPENAI_ENDPOINT 未設定,無法列舉部署")
            for label, fn in sources:
                try:
                    for d in fn():
                        found.setdefault(d["name"], {**d, "source": "foundry"})
                except Exception as e:  # noqa: BLE001 — 列舉失敗不能讓編輯器開不起來
                    logger.warning("列舉 Foundry 部署失敗(%s): %s", label, e)
                    errors.append(f"{label}: {type(e).__name__}: {e}"[:300])
            if found:
                errors = []  # 任一來源成功即可,另一來源的失敗不必打擾使用者

        for name in (n.strip() for n in settings.model_deployments.split(",")):
            if name:
                found.setdefault(name, {"name": name, "model": "", "source": "config"})
        for name in settings.tier_deployments.values():
            found.setdefault(name, {"name": name, "model": "", "source": "tier"})

        deployments = sorted(
            (d for d in found.values()
             if not any(m in (d["model"] or d["name"]).lower() for m in _NON_CHAT_MARKERS)),
            key=lambda d: d["name"])
        value = {
            "tiers": settings.tier_deployments,
            "deployments": deployments,
            "discovery_error": "; ".join(errors) or None,
        }
        _deploy_cache.update(at=time.monotonic(), value=value)
        return value


# ------------------------------------------------------------ 模型呼叫 ---
def _is_budget_block(exc: Exception) -> bool:
    """Foundry 成本控制(預覽)封鎖超出預算的請求時回 HTTP 429 並帶
    `x-ms-budget-cause: budget_exceeded`,與一般限流的 429 不同:重試無效。"""
    if getattr(exc, "status_code", None) != 429:
        return False
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    return headers.get("x-ms-budget-cause") == "budget_exceeded"


def _friendly_error(exc: Exception, deployment: str) -> Exception | None:
    """把常見的 Foundry 錯誤換成操作者看得懂、知道下一步的訊息。"""
    if _is_budget_block(exc):
        return RuntimeError("已被 Foundry 成本控制封鎖:本期預算用盡 (budget_exceeded)")
    status = getattr(exc, "status_code", None)
    text = str(exc)
    if status == 404 or "DeploymentNotFound" in text:
        return RuntimeError(
            f"Foundry 找不到部署「{deployment}」。請確認部署名稱(不是模型名稱)正確、"
            "且部署在 FOUNDRY_OPENAI_ENDPOINT 指向的同一個資源;剛建立的部署需等幾分鐘。")
    if status in (401, 403):
        return RuntimeError(
            f"沒有權限呼叫部署「{deployment}」({status})。執行身分需要該 Foundry 資源的 "
            "Cognitive Services OpenAI User 角色。")
    return None


def _create(deployment: str, prompt: str, max_completion_tokens: int):
    kwargs = dict(model=deployment, messages=[{"role": "user", "content": prompt}])
    try:
        return _client().chat.completions.create(
            **kwargs, max_completion_tokens=max_completion_tokens)
    except Exception as e:
        # 部分非 OpenAI 模型不認得 max_completion_tokens,只收舊參數 max_tokens
        if getattr(e, "status_code", None) == 400 and "max_completion_tokens" in str(e):
            return _client().chat.completions.create(**kwargs, max_tokens=max_completion_tokens)
        raise


def call_model(model: str, prompt: str, max_completion_tokens: int, fake_key: str) -> ModelResult:
    """model 可以是部署名,或 tier(small/medium/advanced,依設定對應到部署)。"""
    deployment = settings.tier_deployments.get(model, model)
    if settings.fake_models:
        return _fake_call(prompt, fake_key, deployment)
    try:
        resp = _create(deployment, prompt, max_completion_tokens)
    except Exception as e:
        friendly = _friendly_error(e, deployment)
        if friendly is not None:
            raise friendly from e
        raise
    usage = resp.usage
    choice = resp.choices[0]
    text = choice.message.content or ""
    if not text.strip() and choice.finish_reason == "length":
        # 推理模型(gpt-5 系列)的推理 token 也算在 max_completion_tokens 內;
        # 上限太低時整個額度被推理用完,回傳空字串——不擋下來後面步驟會拿到空輸入。
        raise RuntimeError(
            f"模型「{deployment}」在輸出任何內容前就用完了 token 上限"
            f"({max_completion_tokens})。請調高此步驟的 hard limit,或改用非推理模型。")
    return ModelResult(
        text=text,
        input_tokens=usage.prompt_tokens if usage else 0,
        output_tokens=usage.completion_tokens if usage else 0,
        model=deployment,
    )

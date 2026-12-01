"""Application configuration.

All settings come from environment variables (or a local .env file).

LOG_ANALYTICS_WORKSPACE_ID:
    The *workspace ID* (GUID) of the Log Analytics workspace that backs the
    Application Insights resource connected to your Microsoft Foundry project.
    Azure Portal -> Application Insights resource -> Overview -> "Workspace"
    link -> Overview -> "Workspace ID".

If LOG_ANALYTICS_WORKSPACE_ID is empty the API falls back to deterministic
demo data so the dashboard can be previewed before Azure is wired up.
"""
import json
import os

from pydantic_settings import BaseSettings


# USD price per 1K tokens: {model_substring: (input_price, output_price)}
# Override with env MODEL_PRICES_JSON, e.g.
#   MODEL_PRICES_JSON='{"gpt-4o": [0.0025, 0.01], "gpt-4o-mini": [0.00015, 0.0006]}'
DEFAULT_MODEL_PRICES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.00015, 0.0006),
    "gpt-4o": (0.0025, 0.01),
    "gpt-4.1-mini": (0.0004, 0.0016),
    "gpt-4.1": (0.002, 0.008),
    "gpt-5-nano": (0.00005, 0.0004),
    "gpt-5-mini": (0.00025, 0.002),
    "gpt-5": (0.00125, 0.01),
    "o4-mini": (0.0011, 0.0044),
    "o3": (0.002, 0.008),
    "claude": (0.003, 0.015),
    "default": (0.0025, 0.01),
}

# --- Run-detail view configuration -----------------------------------------
# SOP step names, per-step token limits, per-SOP run budgets, and model tier
# labels. None of this exists in telemetry — it is dashboard-side definition.
# Override with env SOP_CONFIG_JSON; top-level keys replace wholesale, e.g.
#   SOP_CONFIG_JSON='{"budgets": {"My SOP": 50000}}'
SOP_INVEST = "投資部 SOP:標的A vs 標的B 季度法說比較"

DEFAULT_SOP_CONFIG: dict = {
    "budgets": {SOP_INVEST: 100_000},
    "model_tiers": {
        "gpt-5-nano": "small", "gpt-5-mini": "medium", "gpt-5": "advanced",
    },
    "steps": {
        SOP_INVEST: [
            {"seq": 1, "tool": "fetch_reports", "name": "抓取標的A/B 法說與財報",
             "soft": 5_000, "hard": 5_000},
            {"seq": 2, "name": "法說重點摘要", "soft": 15_000, "hard": 15_000},
            {"seq": 3, "name": "分類:財務面/基本面", "soft": 8_000, "hard": 8_000},
            {"seq": 4, "name": "交叉比對前季/前年差異", "soft": 20_000, "hard": 20_000},
            {"seq": 5, "name": "擷取下一季/未來財測", "soft": 15_000, "hard": 15_000},
            {"seq": 6, "name": "比較表+A/B 優劣逐項分析", "soft": 25_000, "hard": 30_000},
            {"seq": 7, "tool": "export_files", "name": "輸出 Excel+PPT",
             "soft": 3_000, "hard": 3_000},
            {"seq": 8, "tool": "valuation_model",
             "name": "估價模型精算 EPS→年底股價,輸出 PPT",
             "soft": 12_000, "hard": 12_000},
        ],
    },
}


class Settings(BaseSettings):
    log_analytics_workspace_id: str = ""
    # Optional: user-assigned managed identity client id (Container Apps)
    azure_client_id: str = ""
    model_prices_json: str = ""
    sop_config_json: str = ""
    max_query_days: int = 90
    cors_origins: str = "*"

    class Config:
        env_file = ".env"
        extra = "ignore"

    @property
    def demo_mode(self) -> bool:
        return not self.log_analytics_workspace_id.strip()

    @property
    def model_prices(self) -> dict[str, tuple[float, float]]:
        prices = dict(DEFAULT_MODEL_PRICES)
        if self.model_prices_json.strip():
            try:
                overrides = json.loads(self.model_prices_json)
                for k, v in overrides.items():
                    prices[k] = (float(v[0]), float(v[1]))
            except (ValueError, TypeError, IndexError):
                pass
        return prices

    @property
    def sop_config(self) -> dict:
        cfg = dict(DEFAULT_SOP_CONFIG)
        if self.sop_config_json.strip():
            try:
                overrides = json.loads(self.sop_config_json)
                for k, v in overrides.items():
                    cfg[k] = v
            except ValueError:
                pass
        return cfg


settings = Settings()


def price_for_model(model: str) -> tuple[float, float]:
    """Longest-substring match of model name against the price table."""
    prices = settings.model_prices
    best_key, best_len = "default", -1
    m = (model or "").lower()
    for key in prices:
        if key != "default" and key in m and len(key) > best_len:
            best_key, best_len = key, len(key)
    return prices[best_key]


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = price_for_model(model)
    return (input_tokens / 1000.0) * pin + (output_tokens / 1000.0) * pout


def tier_for_model(model: str) -> str | None:
    """Longest-substring match of model name against the tier table."""
    tiers = settings.sop_config.get("model_tiers", {})
    best_key, best_len = None, -1
    m = (model or "").lower()
    for key in tiers:
        if key in m and len(key) > best_len:
            best_key, best_len = key, len(key)
    return tiers[best_key] if best_key else None


def budget_for_sop(sop: str) -> int | None:
    v = settings.sop_config.get("budgets", {}).get(sop)
    return int(v) if v else None


def step_def_for(sop: str, seq: int, tool: str | None) -> dict | None:
    """Config entry for one observed step: match by tool name first,
    then by 1-based position. None -> show raw telemetry name, no limits."""
    defs = settings.sop_config.get("steps", {}).get(sop) or []
    if tool:
        for d in defs:
            if d.get("tool") == tool:
                return d
    for d in defs:
        if d.get("seq") == seq:
            return d
    return None

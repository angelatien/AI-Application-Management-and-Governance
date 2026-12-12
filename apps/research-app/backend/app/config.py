"""Settings + 模型價格表。價格表慣例(substring longest-key-wins、MODEL_PRICES_JSON
覆寫)刻意與 ../foundry-usage-dashboard/backend/app/config.py 一致,
兩邊估出來的成本才會對得上。"""
import json

from pydantic_settings import BaseSettings

# USD per 1K tokens: (input, output)
DEFAULT_MODEL_PRICES: dict[str, tuple[float, float]] = {
    "gpt-5-nano": (0.00005, 0.0004),
    "gpt-5-mini": (0.00025, 0.002),
    "gpt-5": (0.00125, 0.01),
    "default": (0.0025, 0.01),
}


class Settings(BaseSettings):
    fake_models: bool = False
    foundry_openai_endpoint: str = ""
    deployment_small: str = "gpt-5-nano"
    deployment_medium: str = "gpt-5-mini"
    deployment_advanced: str = "gpt-5"
    # 選填:Foundry 資源的 ARM id。設定後 /api/admin/models 會另外用 ARM 列舉部署
    # (涵蓋非 OpenAI 模型);沒設也會用 FOUNDRY_OPENAI_ENDPOINT 的資料平面列舉。
    foundry_resource_id: str = ""
    # 選填:逗號分隔的部署名,手動補進 canvas 的模型選單(列舉失敗時的備援)
    model_deployments: str = ""
    kb_base_url: str = ""          # 空字串 → fetch_reports 讀本地 seed/data
    model_prices_json: str = ""
    cors_origins: str = "*"
    data_dir: str = "data"
    sops_dir: str = "sops"
    seed_data_dir: str = "seed/data"
    max_queued_runs: int = 3
    max_concurrent_runs: int = 2
    daily_token_budget: int = 2_000_000
    applicationinsights_connection_string: str = ""
    admin_api_key: str = ""

    class Config:
        env_file = ".env"

    @property
    def model_prices(self) -> dict[str, tuple[float, float]]:
        prices = dict(DEFAULT_MODEL_PRICES)
        if self.model_prices_json.strip():
            try:
                for k, v in json.loads(self.model_prices_json).items():
                    prices[k] = (float(v[0]), float(v[1]))
            except (ValueError, TypeError, IndexError):
                pass
        return prices

    @property
    def tier_deployments(self) -> dict[str, str]:
        return {
            "small": self.deployment_small,
            "medium": self.deployment_medium,
            "advanced": self.deployment_advanced,
        }

    def deployment_for_tier(self, tier: str) -> str:
        return self.tier_deployments[tier]

    def resolve_deployment(self, tier: str | None, model: str | None = None) -> str:
        """步驟實際呼叫的部署名:明確指定的 model 優先,否則走 tier 對應。"""
        if model:
            return model
        if tier in self.tier_deployments:
            return self.tier_deployments[tier]
        raise ValueError("步驟未指定模型(tier 或 model)")


settings = Settings()


def price_for_model(model: str) -> tuple[float, float]:
    prices = settings.model_prices
    m = (model or "").lower()
    best_key, best_len = None, -1
    for key in prices:
        if key != "default" and key in m and len(key) > best_len:
            best_key, best_len = key, len(key)
    return prices[best_key] if best_key else prices["default"]


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = price_for_model(model)
    return (input_tokens / 1000.0) * pin + (output_tokens / 1000.0) * pout

"""Application configuration.

All settings come from environment variables (or a local .env file).

EMBEDDING_DIM must match schema.sql's `vector(1536)` column — if you change
the embedding model to one with a different dimension, update both.
"""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://kb:kb@localhost:5432/knowledge_base"

    embedding_provider: str = "openai"  # "openai" | "azure_openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    openai_api_key: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2024-06-01"

    # Fallback policy used only when a category row is missing these values.
    default_ttl_seconds: int = 604800  # 7 days
    default_similarity_threshold: float = 0.86

    # Azure AI Foundry Agent Service — the default scraper. Endpoint looks
    # like "https://<project>.services.ai.azure.com/api/projects/<project>"
    # (Foundry project Overview page -> "Project endpoint").
    foundry_project_endpoint: str = ""
    foundry_agent_name: str = "agent01"  # resolved to an agent id at startup
    foundry_agent_id: str = ""  # optional: skip name lookup if you already have it
    foundry_client_id: str = ""  # optional user-assigned managed identity client id
    foundry_run_poll_interval_seconds: float = 1.0
    foundry_run_timeout_seconds: float = 120.0

    cors_origins: str = "*"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()

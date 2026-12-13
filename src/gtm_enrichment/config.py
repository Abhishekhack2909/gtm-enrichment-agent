"""Application configuration via environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Nebius Token Factory (primary LLM backend)
    nebius_api_key: str = ""
    nebius_base_url: str = "https://api.tokenfactory.nebius.com/v1/"
    nebius_model: str = "Qwen/Qwen2.5-72B-Instruct"

    # Optional OpenAI fallback
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Optional search providers (zero-key DuckDuckGo fallback used if unset)
    tavily_api_key: str = ""
    serper_api_key: str = ""

    # Waterfall & guardrail thresholds
    confidence_threshold: float = 0.75
    http_timeout_seconds: float = 10.0
    cache_ttl_seconds: int = 86400
    cache_db_path: str = ".cache/enrichment_cache.db"

    @property
    def active_llm_provider(self) -> str:
        if self.nebius_api_key:
            return "nebius_token_factory"
        if self.openai_api_key:
            return "openai"
        return "deterministic_only"


@lru_cache
def get_settings() -> Settings:
    return Settings()

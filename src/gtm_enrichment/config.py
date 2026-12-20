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
    nebius_model: str = "Qwen/Qwen3-30B-A3B-Instruct-2507"

    # Optional Groq / Gemini / OpenAI fallbacks (OpenAI-compatible)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-20b"

    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-2.5-flash"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Optional search providers (zero-key DuckDuckGo fallback used if unset)
    tavily_api_key: str = ""
    serper_api_key: str = ""

    # Optional authoritative LinkedIn & email verification sources
    # Priority order: LinkedIn (Coresignal / Bright Data) -> Company Website -> ZeroBounce -> Web/LLM
    coresignal_api_key: str = ""
    coresignal_base_url: str = "https://api.coresignal.com/cdapi/v2"
    brightdata_api_key: str = ""
    brightdata_linkedin_dataset_id: str = "gd_l1vikfnt1wgvvqz95w"
    brightdata_mcp_url: str = "https://mcp.brightdata.com/mcp"
    zerobounce_api_key: str = ""

    # Waterfall & guardrail thresholds
    confidence_threshold: float = 0.75
    http_timeout_seconds: float = 10.0
    cache_ttl_seconds: int = 86400
    cache_db_path: str = ".cache/enrichment_cache.db"

    @property
    def active_llm_provider(self) -> str:
        if self.nebius_api_key:
            return "nebius_token_factory"
        if self.groq_api_key:
            return "groq"
        if self.gemini_api_key:
            return "gemini"
        if self.openai_api_key:
            return "openai"
        return "deterministic_only"


@lru_cache
def get_settings() -> Settings:
    return Settings()

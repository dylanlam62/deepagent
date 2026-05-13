from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "HKT Finance DeepAgent"
    environment: str = "local"
    api_prefix: str = "/api"

    redis_url: str = "redis://localhost:6379/0"
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://localhost:8080",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:8080",
            # Browsers send Origin: http://0.0.0.0:<port> when you open the UI via 0.0.0.0 (not "localhost").
            "http://0.0.0.0:5173",
            "http://0.0.0.0:8080",
        ]
    )

    deepagent_model: str = "openai:gemma-4-31b-n"
    enable_live_agent: bool = True
    openai_api_key: str | None = None
    openai_base_url: str | None = None

    # Optional HTTP backends for Form 8 sourcing (POST JSON `{"query": "..."}` or tool-specific body).
    # Responses must be JSON objects compatible with `app.tools` stub shapes (see tools module docstrings).
    form8_policy_search_url: str | None = None
    form8_erp_lookup_url: str | None = None
    form8_market_search_url: str | None = None

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_nested_delimiter="__",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()

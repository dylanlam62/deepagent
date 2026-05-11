import pytest

from app.config import Settings


@pytest.fixture
def debug_settings() -> Settings:
    """Deterministic Settings for tests — kwargs beat environment variables."""
    return Settings(
        enable_live_agent=False,
        deepagent_model="openai:debug-placeholder",
        redis_url="redis://127.0.0.1:6379/0",
        openai_api_key=None,
        openai_base_url=None,
        cors_origins=["http://localhost:8080"],
    )

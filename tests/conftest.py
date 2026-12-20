"""Ensure offline unit tests never accidentally read live API keys from .env."""

from __future__ import annotations

import pytest

from gtm_enrichment.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _isolate_unit_tests_from_dotenv(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    if request.node.get_closest_marker("live") is not None:
        yield
        return

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for var in (
        "NEBIUS_API_KEY",
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "TAVILY_API_KEY",
        "SERPER_API_KEY",
        "CORESIGNAL_API_KEY",
        "BRIGHTDATA_API_KEY",
        "ZEROBOUNCE_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()

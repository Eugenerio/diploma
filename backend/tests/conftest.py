"""Suite-wide guarantees for the backend tests.

Importing `main` runs `load_dotenv()`, which puts a real `GEMINI_API_KEY` into
`os.environ` whenever the developer has a populated `.env` — so a test that
constructs a real `GeminiLLM` would silently call the provider and spend quota.
Every agent test is supposed to run with no network access and no API key, so
the keys are removed for the whole session and each test's `LLM_FACTORY`
override (or FakeLLM) is what supplies a model.

Tests that need a key present must set it themselves via `monkeypatch.setenv`.
"""

import os

import pytest

_API_KEY_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS")


@pytest.fixture(scope="session", autouse=True)
def _no_provider_credentials():
    saved = {name: os.environ.pop(name, None) for name in _API_KEY_VARS}
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is not None:
                os.environ[name] = value

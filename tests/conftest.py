import pytest

from draft.llm.client import LLMClient, Settings
from main import app


@pytest.fixture(autouse=True)
def offline_api(monkeypatch):
    monkeypatch.delenv("TEST_ACCESS_PASSWORD", raising=False)
    monkeypatch.setitem(app.state._state, "llm", LLMClient(Settings()))

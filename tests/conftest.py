import pytest

from draft import config


@pytest.fixture(autouse=True)
def offline(monkeypatch, request):
    if request.node.name != "test_live":
        monkeypatch.setattr(config, "settings", lambda: {})

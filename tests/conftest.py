import pytest

from tools import hot_story_scout


@pytest.fixture(autouse=True)
def disable_live_hot_story_scout(monkeypatch):
    monkeypatch.setattr(hot_story_scout, "collect", lambda now=None: [])

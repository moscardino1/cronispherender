import json
import os
from unittest.mock import Mock, patch

import pytest

from tools import openrouter_client as provider
from tools.scheduled_posts import _summarize_failure


COPY = {"slides": ["First: A sourced fact.", "Next: The mechanism.", "Last: The consequence."],
        "caption": "A complete sourced explanation. Which constraint matters most?"}


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(provider, "_DAILY_QUOTA_RESET", 0)
    monkeypatch.setenv("GROQ_API_KEY", "test-secret")


def test_daily_quota_uses_groq_with_original_editorial_prompts():
    with patch.object(provider, "_generate_copy_openrouter", side_effect=provider.DailyFreeQuotaExhausted("daily quota")), \
         patch("tools.groq_client.generate_json", return_value=dict(COPY)) as fallback:
        result = provider.generate_copy_openrouter("Topic", "ai", "plain", "Verified source material")
    assert result["_openrouter_model"] == "groq/free"
    assert fallback.call_args.kwargs["system"] == provider.SYSTEM_PROMPT
    assert "Verified source material" in fallback.call_args.kwargs["user"]
    assert "test-secret" not in json.dumps(result)


@pytest.mark.parametrize("bad", [{}, {"slides": ["Placeholder"], "caption": "Text"},
                                {"slides": [1, 2, 3], "caption": "Text"}])
def test_groq_invalid_copy_cannot_become_a_post(bad):
    with patch.object(provider, "_generate_copy_openrouter", side_effect=RuntimeError("unavailable")), \
         patch("tools.groq_client.generate_json", return_value=bad):
        with pytest.raises(RuntimeError, match="unusable carousel"):
            provider.generate_copy_openrouter("Topic", "ai", "plain", "Facts")


def test_stale_or_paid_preference_is_not_requested(monkeypatch):
    monkeypatch.setattr(provider, "_API_KEY", "test")
    monkeypatch.setenv("OPENROUTER_MODEL", "retired-or-paid")
    response = Mock(status_code=200, json=Mock(return_value={"choices": [{"message": {"content": json.dumps(COPY)}}]}))
    with patch.object(provider, "get_available_free_models", return_value=["current:free"]), \
         patch.object(provider, "_filter_rate_limited_models", side_effect=lambda models: models), \
         patch.object(provider.requests, "post", return_value=response) as post:
        provider.generate_copy_openrouter("Topic", "ai", "plain", "Facts")
    assert post.call_args.kwargs["json"]["model"] == "current:free"
    assert post.call_count == 1


def test_failure_summary_preserves_terminal_quota_error():
    assert "DailyFreeQuotaExhausted" in _summarize_failure([
        "Errore 404 con obsolete:free. Provo il prossimo...",
        "DailyFreeQuotaExhausted: OpenRouter daily free quota exhausted (50 requests/day)"])

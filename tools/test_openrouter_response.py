"""Offline regression checks for unusable provider responses."""
import json
from unittest.mock import Mock, patch

from tools import openrouter_client as client
from tools.ollama_client import _validate_and_fix


def test_unusable_responses_try_next_model():
    valid = {"slides": ["A: First fact.", "B: Mechanism.", "C: Signal."],
             "caption": "A complete factual takeaway for readers. Which constraint matters most for this development?"}
    replies = [None, "not JSON", json.dumps(valid)]
    responses = [Mock(status_code=200, json=Mock(return_value={
        "choices": [{"message": {"content": text}}]})) for text in replies]
    with patch.object(client, "_API_KEY", "test"), \
         patch.object(client, "get_available_free_models", return_value=["a", "b", "c"]), \
         patch.object(client, "_filter_rate_limited_models", side_effect=lambda items: items), \
         patch.dict(client.os.environ, {"OPENROUTER_MODEL": ""}), \
         patch.object(client.requests, "post", side_effect=responses):
        result = client.generate_copy_openrouter("topic", "ai", "plain", "facts")
    assert result["_openrouter_model"] == "c"
    assert result["_openrouter_attempted_models"] == ["a", "b", "c"]


def test_failed_providers_do_not_return_publishable_placeholders():
    with patch.object(client, "_API_KEY", "test"), \
         patch.object(client, "get_available_free_models", return_value=[]), \
         patch.dict(client.os.environ, {"OPENROUTER_MODEL": "", "GROQ_API_KEY": ""}), \
         patch.object(client, "_DAILY_QUOTA_RESET", 0):
        try:
            client.generate_copy_openrouter("topic", "ai", "plain", "facts")
        except RuntimeError as error:
            assert "no usable editorial copy" in str(error)
        else:
            raise AssertionError("Provider failure must not become a placeholder post")


def test_caption_is_not_cut_mid_sentence():
    first = "The new product changes how advisors access research."
    result = _validate_and_fix({"slides": ["A", "B", "C"],
        "caption": first + " " + "Long explanation " * 30 + "."}, "topic")
    assert result["caption"] == first


if __name__ == "__main__":
    test_unusable_responses_try_next_model()
    test_failed_providers_do_not_return_publishable_placeholders()
    test_caption_is_not_cut_mid_sentence()
    print("OpenRouter response tests passed")

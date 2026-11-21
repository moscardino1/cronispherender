import json
from unittest.mock import MagicMock, Mock

import pytest

from tools import groq_client as client


def reply(value=None, *, status=200, headers=None, finish="stop"):
    response = MagicMock(status_code=status, headers=headers or {})
    response.__enter__.return_value = response
    raw = json.dumps({"choices": [{"finish_reason": finish,
        "message": {"content": json.dumps(value)}}]}).encode()
    response.iter_content.return_value = iter([raw])
    return response


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")
    monkeypatch.delenv("GROQ_JSON_MODEL", raising=False)


def test_preserves_caller_schema_and_uses_documented_json_parameters(monkeypatch):
    post = Mock(return_value=reply({"supported": True}))
    monkeypatch.setattr(client.requests, "post", post)
    assert client.generate_json(system="Review all facts", user="Verified reports", max_tokens=800) == {"supported": True}
    args = post.call_args.kwargs["json"]
    assert args["messages"][0]["content"].startswith("Review all facts")
    assert args["messages"][1]["content"] == "Verified reports"
    assert args["max_completion_tokens"] == 800
    assert args["response_format"] == {"type": "json_object"}
    assert args["reasoning_effort"] == "low"


def test_truncated_output_falls_back_to_second_free_model(monkeypatch):
    post = Mock(side_effect=[reply({"partial": True}, finish="length"), reply({"ok": True})])
    monkeypatch.setattr(client.requests, "post", post)
    assert client.generate_json(system="JSON", user="Facts") == {"ok": True}
    assert [call.kwargs["json"]["model"] for call in post.call_args_list] == list(client.FREE_MODELS)
    assert post.call_args.kwargs["json"]["reasoning_effort"] == "none"


def test_transient_limit_honors_retry_after_once(monkeypatch):
    limited = reply(status=429, headers={"retry-after": "2", "x-ratelimit-remaining-requests": "20"})
    post = Mock(side_effect=[limited, reply({"ok": True})])
    monkeypatch.setattr(client.requests, "post", post)
    sleep = Mock()
    monkeypatch.setattr(client.time, "sleep", sleep)
    assert client.generate_json(system="JSON", user="Facts") == {"ok": True}
    sleep.assert_called_once_with(2)
    assert post.call_count == 2


def test_exhausted_free_services_fail_without_generated_placeholders(monkeypatch):
    post = Mock(side_effect=[reply(status=429, headers={"x-ratelimit-remaining-requests": "0"}),
                            reply(status=429, headers={"x-ratelimit-remaining-requests": "0"})])
    monkeypatch.setattr(client.requests, "post", post)
    sleep = Mock()
    monkeypatch.setattr(client.time, "sleep", sleep)
    with pytest.raises(RuntimeError, match="Free fallback unavailable"):
        client.generate_json(system="JSON", user="Facts")
    assert post.call_count == 2
    sleep.assert_not_called()


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_credentials_do_not_leak_key_or_retry_other_models(status, monkeypatch):
    post = Mock(return_value=reply(status=status))
    monkeypatch.setattr(client.requests, "post", post)
    with pytest.raises(RuntimeError, match="credentials rejected") as failure:
        client.generate_json(system="JSON", user="Facts")
    assert "private-test-key" not in str(failure.value)
    assert post.call_count == 1


def test_missing_key_or_unapproved_model_never_sends_request(monkeypatch):
    post = Mock()
    monkeypatch.setattr(client.requests, "post", post)
    monkeypatch.delenv("GROQ_API_KEY")
    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        client.generate_json(system="JSON", user="Facts")
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")
    monkeypatch.setenv("GROQ_JSON_MODEL", "unapproved/paid-model")
    with pytest.raises(RuntimeError, match="Free-plan model list"):
        client.generate_json(system="JSON", user="Facts")
    post.assert_not_called()


@pytest.mark.parametrize('status', [429, 502, 503, 504])
def test_temporary_http_without_retry_header_retries_same_model(status, monkeypatch):
    post = Mock(side_effect=[reply(status=status), reply({'ok': True})])
    monkeypatch.setattr(client.requests, 'post', post)
    sleep = Mock()
    monkeypatch.setattr(client.time, 'sleep', sleep)
    assert client.generate_json(system='JSON', user='Facts') == {'ok': True}
    sleep.assert_called_once_with(8)
    assert post.call_args_list[0].kwargs['json']['model'] == post.call_args_list[1].kwargs['json']['model']


def test_persistent_temporary_http_is_bounded_and_never_returns_placeholder(monkeypatch):
    monkeypatch.setattr(client.requests, 'post', post := Mock(side_effect=lambda *a, **kw: reply(status=503)))
    monkeypatch.setattr(client.time, 'sleep', sleep := Mock())
    with pytest.raises(RuntimeError, match='unavailable'):
        client.generate_json(system='JSON', user='Facts')
    assert post.call_count == 4 and sleep.call_count == 2


def test_timeout_retries_once_then_preserves_success(monkeypatch):
    import requests
    monkeypatch.setattr(client.requests, 'post', Mock(side_effect=[requests.Timeout(), reply({'ok': True})]))
    monkeypatch.setattr(client.time, 'sleep', sleep := Mock())
    assert client.generate_json(system='JSON', user='Facts') == {'ok': True}
    sleep.assert_called_once_with(8)

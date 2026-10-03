import json
from unittest.mock import Mock

import pytest
from tools import openrouter_client as client


def response(content, finish="stop"):
    body = json.dumps({"choices": [{"finish_reason": finish, "message": {"content": content}}]}).encode()
    return Mock(status_code=200, iter_content=Mock(return_value=iter([body])))


def setup(monkeypatch):
    monkeypatch.setattr(client, "_API_KEY", "test")
    monkeypatch.setattr(client, "get_available_free_models", lambda: ["fallback"])
    monkeypatch.setattr(client, "_filter_rate_limited_models", lambda models: models)


def test_generic_json_uses_caller_prompts_and_rejects_truncated_output(monkeypatch):
    setup(monkeypatch)
    bad = response('{"partial":', "length")
    good = response('{"supported":true}')
    post = Mock(side_effect=[bad, good])
    monkeypatch.setattr(client.requests, "post", post)
    result = client.generate_json(system="Custom schema", user="Source material", model="preferred")
    assert result == {"supported": True}
    assert post.call_args_list[0].kwargs["json"]["messages"][0]["content"] == "Custom schema"
    assert post.call_args_list[0].kwargs["json"]["model"] == "preferred"
    bad.close.assert_called_once()
    good.close.assert_called_once()


def test_json_read_deadline_closes_response(monkeypatch):
    setup(monkeypatch)
    ticks = iter([0, 1, 151, 152])
    monkeypatch.setattr(client.time, "monotonic", lambda: next(ticks, 1000))
    result = response('{"supported":true}')
    monkeypatch.setattr(client.requests, "post", Mock(return_value=result))
    with pytest.raises(RuntimeError, match="deadline exceeded"):
        client.generate_json(system="JSON", user="Data", model="preferred")
    result.close.assert_called_once()


def test_daily_free_limit_stops_model_fallback_and_reports_reset(monkeypatch):
    setup(monkeypatch)
    limited = Mock(status_code=429, json=Mock(return_value={"error": {"metadata": {
        "limit_source": "openrouter_free_tier_daily", "headers": {
            "X-RateLimit-Limit": "50", "X-RateLimit-Reset": "1791072000000"}}}}))
    post = Mock(return_value=limited)
    monkeypatch.setattr(client.requests, "post", post)
    with pytest.raises(client.DailyFreeQuotaExhausted, match="2026-10-04T00:00:00"):
        client.generate_json(system="JSON", user="Data", model="preferred")
    assert post.call_count == 1
    limited.close.assert_called_once()


def test_provider_rate_limit_can_still_try_another_free_model(monkeypatch):
    setup(monkeypatch)
    limited = Mock(status_code=429, json=Mock(return_value={"error": {"metadata": {
        "provider_name": "Busy provider"}}}))
    post = Mock(side_effect=[limited, response('{"ok":true}')])
    monkeypatch.setattr(client.requests, "post", post)
    monkeypatch.setattr(client, "_remember_rate_limited_model", Mock())
    assert client.generate_json(system="JSON", user="Data", model="preferred") == {"ok": True}
    assert post.call_count == 2

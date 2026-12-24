import json
from unittest.mock import Mock

import pytest
import requests
from tools import openrouter_client as client


def response(content, finish="stop"):
    body = json.dumps({"choices": [{"finish_reason": finish, "message": {"content": content}}]}).encode()
    return Mock(status_code=200, iter_content=Mock(return_value=iter([body])))


def setup(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    monkeypatch.setattr(client, "_DAILY_QUOTA_MESSAGE", "")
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


def test_local_ollama_explicitly_disables_thinking_and_bounds_generation(monkeypatch):
    from langchain_ollama import ChatOllama

    captured = {}

    class FakeOllama:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def invoke(self, messages):
            captured["messages"] = messages
            return Mock(content='{"ready":true}')

    monkeypatch.setenv("CRONISPHERE_LOCAL_OLLAMA_ONLY", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:8b")
    monkeypatch.setattr("langchain_ollama.ChatOllama", FakeOllama)

    assert client._generate_json_ollama(system="Write JSON", user="Facts", max_tokens=6000) == {"ready": True}
    assert captured["reasoning"] is False
    assert captured["keep_alive"] == "30m"
    assert captured["num_ctx"] == 8192
    assert captured["num_predict"] == 2048
    assert captured["temperature"] == 0.3
    assert captured["messages"][-1].content.endswith("/no_think")


def test_local_ollama_reports_safe_json_failure_reason(monkeypatch, capsys):
    class FakeOllama:
        def __init__(self, **kwargs):
            pass

        def invoke(self, messages):
            return Mock(content="I cannot produce the requested object.")

    monkeypatch.setenv("CRONISPHERE_LOCAL_OLLAMA_ONLY", "1")
    monkeypatch.setattr("langchain_ollama.ChatOllama", FakeOllama)

    with pytest.raises(client.ReviewUnavailable) as failure:
        client._generate_json_ollama(system="Write JSON", user="Facts")
    assert failure.value.status == "no_json_object"
    assert "LOCAL_OLLAMA_JSON_FAILURE reason=no_json_object" in capsys.readouterr().out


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


def test_provider_rate_limit_retries_same_free_model_once(monkeypatch):
    monkeypatch.setattr(client.time, "sleep", Mock())
    setup(monkeypatch)
    limited = Mock(status_code=429, json=Mock(return_value={"error": {"metadata": {
        "provider_name": "Busy provider"}}}))
    post = Mock(side_effect=[limited, response('{"ok":true}')])
    monkeypatch.setattr(client.requests, "post", post)
    monkeypatch.setattr(client, "_remember_rate_limited_model", Mock())
    assert client.generate_json(system="JSON", user="Data", model="preferred") == {"ok": True}
    assert post.call_count == 2


def test_daily_quota_switches_services_and_keeps_using_groq_until_reset(monkeypatch):
    setup(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")
    limited = Mock(status_code=429, json=Mock(return_value={"error": {"metadata": {
        "limit_source": "openrouter_free_tier_daily", "headers": {
            "X-RateLimit-Limit": "50", "X-RateLimit-Reset": "4102444800000"}}}}))
    post = Mock(return_value=limited)
    monkeypatch.setattr(client.requests, "post", post)
    from tools import groq_client
    groq = Mock(return_value={"supported": True})
    monkeypatch.setattr(groq_client, "generate_json", groq)
    for _ in range(2):
        assert client.generate_json(system="Review schema", user="Verified reports", max_tokens=700) == {"supported": True}
    assert post.call_count == 1
    assert groq.call_count == 2
    groq.assert_called_with(system="Review schema", user="Verified reports", max_tokens=700)


def test_groq_can_write_when_openrouter_credentials_are_missing(monkeypatch):
    setup(monkeypatch)
    monkeypatch.setattr(client, "_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")
    from tools import groq_client
    monkeypatch.setattr(groq_client, "generate_json", Mock(return_value={"narration": "Checked copy."}))
    assert client.generate_json(system="JSON", user="Facts") == {"narration": "Checked copy."}


def test_explicit_groq_primary_reserves_openrouter_quota(monkeypatch):
    from unittest.mock import patch
    from tools import openrouter_client as client
    monkeypatch.setenv("JSON_PRIMARY_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    with patch("tools.groq_client.generate_json", return_value={"ok": True}) as groq, patch.object(client, "_generate_json_openrouter") as router:
        assert client.generate_json(system="s", user="u") == {"ok": True}
    groq.assert_called_once()
    router.assert_not_called()


def test_groq_primary_failure_uses_free_router_once(monkeypatch):
    from unittest.mock import patch
    from tools import openrouter_client as client
    monkeypatch.setenv("JSON_PRIMARY_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    with patch("tools.groq_client.generate_json", side_effect=RuntimeError("unavailable")) as groq, patch.object(client, "_generate_json_openrouter", return_value={"ok": True}) as router:
        assert client.generate_json(system="s", user="u") == {"ok": True}
    groq.assert_called_once()
    router.assert_called_once()


def test_editorial_rotation_reaches_actual_groq_provider(monkeypatch):
    from tools import groq_client
    from unittest.mock import MagicMock
    setup(monkeypatch)
    monkeypatch.setenv("JSON_PRIMARY_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.delenv("GROQ_JSON_MODEL", raising=False)
    result = MagicMock(status_code=200)
    result.__enter__.return_value = result
    result.iter_content.return_value = [json.dumps({"choices": [{"finish_reason": "stop",
        "message": {"content": '{"sentences":["Repaired."]}'}}]}).encode()]
    post = Mock(return_value=result)
    monkeypatch.setattr(groq_client.requests, "post", post)
    payload = client.generate_json(system="Schema", user="Fix the rejected draft",
        model="qwen/writer:free", exclude_models=("groq/" + groq_client.FREE_MODELS[0],), include_model=True)
    assert post.call_count == 1
    assert post.call_args.kwargs["json"]["model"] == groq_client.FREE_MODELS[1]
    assert payload["_review_model"] == "groq/" + groq_client.FREE_MODELS[1]


def test_router_rotation_excludes_failed_model_and_retains_zero_price(monkeypatch):
    setup(monkeypatch)
    post = Mock(return_value=response('{"ok":true}'))
    monkeypatch.setattr(client.requests, "post", post)
    result = client.generate_json(system="Schema", user="Fix", model="preferred",
        exclude_models=("preferred",), include_model=True)
    assert post.call_count == 1
    payload = post.call_args.kwargs["json"]
    assert payload["model"] == "fallback"
    assert all(price == 0 for price in payload["provider"]["max_price"].values())
    assert result["_review_model"] == "fallback"


@pytest.mark.parametrize('status', [429, 502, 503, 504])
def test_temporary_json_failure_retries_with_backoff_before_model_fallback(monkeypatch, status):
    setup(monkeypatch)
    limited = Mock(status_code=status, headers={}, json=Mock(return_value={'error': {}}))
    post = Mock(side_effect=[limited, response('{"ok":true}')])
    monkeypatch.setattr(client.requests, 'post', post)
    monkeypatch.setattr(client.time, 'sleep', sleep := Mock())
    assert client.generate_json(system='JSON', user='Facts', model='preferred') == {'ok': True}
    assert all(call.kwargs['json']['model'] == 'preferred' for call in post.call_args_list)
    sleep.assert_called_once_with(8)
    limited.close.assert_called_once()


def test_vision_transport_retries_then_rotates_models_with_observability(monkeypatch, capsys):
    setup(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {True: ["first", "second", "third"]})
    monkeypatch.setattr(client, "_check_daily_quota", lambda response: None)
    monkeypatch.setattr(client, "_remember_rate_limited_model", lambda model: None)
    monkeypatch.setattr(client.random, "uniform", lambda *args: .5)
    sleep = Mock()
    monkeypatch.setattr(client.time, "sleep", sleep)
    rate_limit = Mock(status_code=429, headers={"Retry-After": "4"})
    unavailable = Mock(status_code=503, headers={"Retry-After": "60"})
    malformed = response("this is not a JSON verdict")
    from unittest.mock import MagicMock
    wrapped = [MagicMock(__enter__=Mock(return_value=r)) for r in (rate_limit, rate_limit, unavailable, malformed)]
    post = Mock(side_effect=wrapped)
    monkeypatch.setattr(client.requests, "post", post)
    with client.review_request_budget(), pytest.raises(client.ReviewUnavailable, match="first: HTTP 429"):
        client.review_json(system="Review", user="Scene", images=[b"fake image"])
    assert [call.kwargs["json"]["model"] for call in post.call_args_list] == ["first", "first", "second", "third"]
    sleep.assert_called_once_with(4.5)
    log = capsys.readouterr().out
    assert "model=first status=429" in log and "retry_delay_seconds=4.50" in log
    assert "model=second status=503" in log and "model=third status=malformed_response" in log


@pytest.mark.parametrize("endpoint", ["review", "writing"])
@pytest.mark.parametrize("failure", ["429", "timeout"])
def test_actions_provider_errors_exit_without_sleep(monkeypatch, endpoint, failure):
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    response = Mock(status_code=429, headers={"Retry-After": "90"})
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    post = Mock(return_value=response)
    if failure == "timeout":
        post.side_effect = requests.Timeout()
    sleep = Mock()
    monkeypatch.setattr(client.requests, "post", post)
    monkeypatch.setattr(client.time, "sleep", sleep)
    monkeypatch.setattr(client, "_check_daily_quota", lambda _: None)
    deadline = client.time.monotonic() + 60
    with pytest.raises(client.ReviewUnavailable, match="provider unavailable") as result:
        with client.review_request_budget():
            if endpoint == "review":
                client._review_request("key", {"model": "test", "messages": [{"content": []}]}, deadline)
            else:
                client._json_post_with_retry(deadline=deadline)
    assert result.value.provider == "openrouter"
    assert bool(result.value.reset_at) == (failure == "429")
    post.assert_called_once()
    sleep.assert_not_called()


@pytest.mark.parametrize("stage", ["writing", "review"])
@pytest.mark.parametrize("primary,failure", [
    ("groq", "429"), ("openrouter", "429"), ("openrouter", "daily"), ("openrouter", "timeout"),
])
def test_actions_text_routes_cross_provider_on_transient_failure(monkeypatch, capsys, stage, primary, failure):
    from unittest.mock import MagicMock
    from tools import groq_client, review_retry_state

    setup(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("JSON_PRIMARY_PROVIDER", primary)
    monkeypatch.setenv("REVIEW_PRIMARY_PROVIDER", primary)
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    monkeypatch.delenv("GROQ_JSON_MODEL", raising=False)
    monkeypatch.setattr(review_retry_state, "_store", lambda *args: None)
    excluded_model, eligible_groq = groq_client.FREE_MODELS
    router_model = "router-reviewer:free"
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {False: [excluded_model + ":free", router_model]})
    monkeypatch.setattr(client, "get_available_free_models", lambda: [excluded_model + ":free", router_model])
    calls = []
    monkeypatch.setattr(client.time, "sleep", sleep := Mock())

    def post(url, *, json, **kwargs):
        provider = "groq" if url == groq_client.URL else "openrouter"
        model = eligible_groq if provider == "groq" else router_model
        assert json["model"] == model
        if provider == "openrouter":
            assert set(json["provider"]["max_price"].values()) == {0}
        calls.append((provider, model))
        if provider != primary:
            reply = response('{"ok":true}')
            reply.__enter__ = Mock(return_value=reply)
            reply.__exit__ = Mock(return_value=False)
            return reply
        if failure == "timeout":
            raise requests.Timeout()
        reply = MagicMock(status_code=429, headers={"Retry-After": "120"})
        reply.__enter__.return_value = reply
        metadata = {}
        if failure == "daily":
            metadata = {"limit_source": "openrouter_free_tier_daily",
                        "headers": {"X-RateLimit-Reset": str(int((client.time.time() + 3600) * 1000))}}
        reply.json.return_value = {"error": {"metadata": metadata}}
        return reply

    monkeypatch.setattr(client.requests, "post", post)
    fallback = "openrouter" if primary == "groq" else "groq"
    served = router_model if fallback == "openrouter" else "groq/" + eligible_groq
    options = {"include_model": True} if stage == "writing" else {}
    complete = client.generate_json if stage == "writing" else client.review_json
    with client.review_request_budget():
        result = complete(system="JSON", user="Facts", exclude_models=["groq/" + excluded_model + ":free"], **options)
        if stage == "review":
            assert client.remaining_review_requests() == client._REVIEW_REQUEST_LIMIT - 2
    assert result == {"ok": True, "_review_model": served}
    assert [provider for provider, _ in calls] == [primary, fallback]
    sleep.assert_not_called()
    log = capsys.readouterr().out
    assert f"provider={primary} model={calls[0][1]} status={'Timeout' if failure == 'timeout' else 429}" in log
    assert f"PROVIDER_SERVED provider={fallback} model={calls[1][1]}" in log


def test_vision_rate_limit_never_routes_images_to_text_provider(monkeypatch):
    from unittest.mock import MagicMock
    from tools import groq_client, review_retry_state

    setup(monkeypatch)
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(review_retry_state, "_store", lambda *args: None)
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {True: ["vision:free"]})
    monkeypatch.setattr(groq_client, "generate_json", groq := Mock())
    limited = MagicMock(status_code=429, headers={})
    limited.__enter__.return_value = limited
    monkeypatch.setattr(client.requests, "post", post := Mock(return_value=limited))
    with client.review_request_budget(), pytest.raises(client.ReviewUnavailable, match="HTTP 429"):
        client.review_json(system="Review", user="Frame", images=[b"fixture frame"])
    post.assert_called_once()
    groq.assert_not_called()


@pytest.mark.parametrize("outage", [True, False])
def test_fact_review_uses_groq_only_when_openrouter_call_is_unavailable(monkeypatch, outage):
    from unittest.mock import MagicMock

    from tools import evening_script, groq_client, review_retry_state

    setup(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setenv("JSON_PRIMARY_PROVIDER", "openrouter")
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    monkeypatch.delenv("GROQ_JSON_MODEL", raising=False)
    monkeypatch.setattr(review_retry_state, "provider_reset", lambda _: 0)
    monkeypatch.setattr(client.time, "sleep", sleep := Mock())
    draft = {"narration": "One product was announced."}
    sources = [{"edition": "daily_news", "newsroom": "Fixture News", "text": draft["narration"]}]
    verdict = {"supported": outage, "natural_spoken": True, "coherent": True,
               "visuals_relevant": True, "issues": [] if outage else ["Unsupported detail"], "narration_issues": []}
    if outage:
        groq = MagicMock()
        groq.__enter__.return_value = response(json.dumps(verdict))
        post = Mock(side_effect=[Mock(status_code=503, headers={}), groq])
    else:
        post = Mock(return_value=response(json.dumps(verdict)))
    monkeypatch.setattr(client.requests, "post", post)
    assert evening_script.review_script(draft, sources, model="fixture:free") == verdict
    assert post.call_count == (2 if outage else 1)
    router = post.call_args_list[0].kwargs["json"]
    assert set(router["provider"]["max_price"].values()) == {0}
    if outage:
        assert post.call_args.args == (groq_client.URL,)
        fallback = post.call_args.kwargs["json"]
        assert fallback["model"] in groq_client.FREE_MODELS
        assert fallback["messages"][0]["content"].startswith(router["messages"][0]["content"])
        assert fallback["messages"][1] == router["messages"][1]
        assert json.loads(fallback["messages"][1]["content"]) == {"reports": sources, "script": draft}
    sleep.assert_not_called()

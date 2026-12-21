import json
from unittest.mock import Mock

import pytest

from tools import openrouter_client as client
from tools import review_budget,review_retry_state

NOW=1797886200.0
MINUTE=client._OR_MINUTE
DAILY=client._OR_DAILY
PAYLOAD={'model':'sample/demo:free','messages':[{'role':'user','content':'do-not-log-prompt'}]}


def response(status=429,kind=MINUTE,*,headers=None,nested=None,body=None):
    obj=Mock(status_code=status,headers=headers or {})
    if body is None:
        body=json.dumps({'error':{'message':'do-not-log-raw-message','metadata':{
            'limit_source':kind,'headers':nested or {}, 'provider_code':'do-not-log-raw-code'}}}).encode()
    obj.iter_content.return_value=iter([body])
    return obj


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv('ACTIONS_PROVIDER_FAST_FAIL','1')
    monkeypatch.setenv('GROQ_API_KEY','fake-test-key')
    monkeypatch.setattr(client,'_DAILY_QUOTA_RESET',0)
    monkeypatch.setattr(client,'_DAILY_QUOTA_MESSAGE','')
    monkeypatch.setattr(client.time,'time',lambda:NOW)
    monkeypatch.setattr(client.time,'monotonic',lambda:100.0)
    sleep=Mock(); monkeypatch.setattr(client.time,'sleep',sleep)
    monkeypatch.setattr(review_budget,'require_lane_budget',Mock())
    monkeypatch.setattr(review_budget,'record_call',Mock())
    monkeypatch.setattr(review_retry_state,'provider_reset',lambda _:0)
    monkeypatch.setattr(review_retry_state,'remember_provider',Mock())
    return sleep


def calls(monkeypatch, *values):
    contexts=[Mock(__enter__=Mock(return_value=x),__exit__=Mock(return_value=False)) for x in values]
    send=Mock(side_effect=contexts)
    monkeypatch.setattr(client.requests,'post',send)
    return send


def okay():
    return response(status=200,body=b'{"proof": true}')


def test_confirmed_openrouter_minute_retries_same_payload_once_uses_later_hint(monkeypatch,settings,capsys):
    headers={'x-ratelimit-limit':'20','x-ratelimit-remaining':'0','retry-after':'4','Authorization':'do-not-log-header'}
    nested={'X-RateLimit-Reset':str(int((NOW+7)*1000))}
    send=calls(monkeypatch,response(headers=headers,nested=nested),okay())
    with client.review_request_budget():
        assert client._review_request('do-not-log-secret',PAYLOAD,200)==(200,{'proof':True})
        assert client.remaining_review_requests()==client._REVIEW_REQUEST_LIMIT-2
    settings.assert_called_once_with(7.25)
    assert [x.kwargs['json'] for x in send.call_args_list]==[PAYLOAD,PAYLOAD]
    out=capsys.readouterr().out
    assert MINUTE in out and '"remaining": 0' in out and '"limit": 20' in out
    assert 'do-not-log' not in out and 'Authorization' not in out


@pytest.mark.parametrize('kind,headers,deadline',[
    ('upstream_provider_shared_pool',{'Retry-After':'5'},200),
    ('some-secret-unrecognized-upstream',{'Retry-After':'5'},200),
    (MINUTE,{},200),
    (MINUTE,{'Retry-After':'127'},250),
    (MINUTE,{'Retry-After':'10'},115),
    (MINUTE,{'Retry-After':'1','X-RateLimit-Limit':'1000'},200),
    (MINUTE,{'Retry-After':'do-not-log-malformed'},200),
])
def test_unknown_or_ineligible_429_has_no_inline_retry_falls_through(kind,headers,deadline,monkeypatch,settings,capsys):
    send=calls(monkeypatch,response(kind=kind,headers=headers))
    groq=Mock(return_value='fallback result')
    with client.review_request_budget():
        assert client._route_text('openrouter',lambda:client._review_request('key',PAYLOAD,deadline),groq)=='fallback result'
    assert send.call_count==1 and not settings.called
    groq.assert_called_once()
    assert 'some-secret' not in capsys.readouterr().out


def test_daily_cap_no_inline_retry_even_with_short_hint(monkeypatch,settings,capsys):
    send=calls(monkeypatch,response(kind=DAILY,headers={'Retry-After':'3'},
                                  nested={'X-RateLimit-Limit':'1000','X-RateLimit-Reset':str(int((NOW+1300)*1000))}))
    groq=Mock(return_value='still try separate provider')
    with client.review_request_budget():
        assert client._route_text('openrouter',lambda:client._review_request('key',PAYLOAD,200),groq)=='still try separate provider'
    assert send.call_count==1 and not settings.called and client._DAILY_QUOTA_RESET==NOW+1300
    assert DAILY in capsys.readouterr().out


def test_repeated_confirmed_minute_gives_up_to_groq_after_two_total_calls(monkeypatch,settings):
    def next429(): return response(headers={'Retry-After':'1','X-RateLimit-Limit':'20'})
    send=calls(monkeypatch,next429(),next429())
    groq=Mock(return_value='one fallback')
    with client.review_request_budget():
        assert client._route_text('openrouter',lambda:client._review_request('key',PAYLOAD,200),groq)=='one fallback'
    assert send.call_count==2
    settings.assert_called_once_with(1.25)
    groq.assert_called_once()


def test_oversize_body_never_activates_inline_retry(monkeypatch,settings):
    send=calls(monkeypatch,response(headers={'Retry-After':'1','X-RateLimit-Limit':'20'},body=b'x'*40000))
    with client.review_request_budget(),pytest.raises(client.ReviewUnavailable,match='HTTP 429'):
        client._review_request('key',PAYLOAD,200)
    assert send.call_count==1 and not settings.called


def test_only_one_inline_retry_across_models_in_a_logical_step(monkeypatch,settings):
    monkeypatch.setenv('OPENROUTER_API_KEY','fake-test-key')
    monkeypatch.setattr(client,'_CACHED_REVIEW_MODELS',{False:['test/model1:free','test/model2:free']})
    monkeypatch.setattr(client,'_filter_rate_limited_models',lambda m:m)
    def next429(): return response(headers={'Retry-After':'1','X-RateLimit-Limit':'20'})
    malformed_success=response(status=200,body=b'{"choices":[{"finish_reason":"length","message":{"content":""}}]}')
    send=calls(monkeypatch,next429(),malformed_success,next429())
    with client.review_request_budget(),pytest.raises(client.ReviewUnavailable,match='HTTP 429'):
        client._review_json_openrouter(system='test',user='test',max_tokens=20,exclude_models=())
    assert [a.kwargs['json']['model'] for a in send.call_args_list]==['test/model1:free']*2+['test/model2:free']
    settings.assert_called_once_with(1.25)

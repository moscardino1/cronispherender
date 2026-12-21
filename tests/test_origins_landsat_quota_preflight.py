import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from tools import run_origins_archive_receipt as job

KEY='fixture-key-never-used-outside-mock'


def fake_http(monkeypatch, *, status=200, url=job.QUOTA_URL, values=None, raw=None, failure=None):
    sample={'data':{'label':'do-not-print-label','user_id':'do-not-print-user','usage':15,
                    'free_model_daily_requests':values if values is not None else {'used':10,'limit':50,'remaining':40}}}
    response=Mock(status_code=status,url=url)
    response.iter_content.return_value=iter([raw if raw is not None else json.dumps(sample).encode()])
    host=Mock()
    if failure:
        host.get.side_effect=failure
    else:
        host.get.return_value=Mock(__enter__=Mock(return_value=response),__exit__=Mock(return_value=False))
    monkeypatch.setenv('OPENROUTER_API_KEY',KEY)
    monkeypatch.setattr(job.requests,'Session',Mock(return_value=Mock(__enter__=Mock(return_value=host),
                                                                    __exit__=Mock(return_value=False))))
    return host


def test_quota_reports_only_allowlisted_counters_and_exact_runtime_key(monkeypatch,capsys):
    host=fake_http(monkeypatch,values={'used':996,'limit':1000,'remaining':4})
    assert job.quota_preflight()=={'used':996,'limit':1000,'remaining':4}
    assert host.trust_env is False
    host.get.assert_called_once_with(job.QUOTA_URL,headers={'Authorization':'Bearer '+KEY,'Accept':'application/json'},
                                     allow_redirects=False,timeout=(4,6),stream=True)
    assert json.loads(capsys.readouterr().out)=={'event':'quota_preflight_proceed','used':996,'limit':1000,'remaining':4}


@pytest.mark.parametrize('used',[50,51,47,48,49])
def test_zero_or_insufficient_remaining_stops(monkeypatch,capsys,used):
    daily={'used':used,'limit':50,'remaining':max(0,50-used)}
    host=fake_http(monkeypatch,values=daily)
    with pytest.raises(SystemExit,match='insufficient reported daily headroom'):
        job.quota_preflight()
    host.get.assert_called_once()
    assert json.loads(capsys.readouterr().out)=={'event':'quota_preflight_stop',**daily}


@pytest.mark.parametrize('scenario',[
    {'status':401},{'status':429},{'status':302},{'url':'https://example.invalid/redirect'},
    {'values':{'used':'0','limit':1000,'remaining':1000}},
    {'values':{'used':0,'limit':1000,'remaining':500}},
    {'values':{'used':False,'limit':1000,'remaining':1000}},
    {'values':{}},{'raw':b'{not-json-secret-blob'},{'raw':b'x'*65537},
    {'failure':requests.ConnectionError('never forward this raw provider exception')},
])
def test_unavailable_or_inconsistent_counter_fails_closed_and_redacts(monkeypatch,capsys,scenario):
    host=fake_http(monkeypatch,**scenario)
    with pytest.raises(SystemExit,match='stopped before inference'):
        job.quota_preflight()
    host.get.assert_called_once()
    assert capsys.readouterr().out.strip()=='quota_preflight_unavailable'


def test_missing_action_secret_stops_without_get_even_with_other_key(monkeypatch,capsys):
    host=fake_http(monkeypatch)
    monkeypatch.delenv('OPENROUTER_API_KEY')
    monkeypatch.setenv('OPENROUTERKEY','unused-other-key')
    with pytest.raises(SystemExit,match='stopped before inference'):
        job.quota_preflight()
    host.get.assert_not_called()
    assert capsys.readouterr().out.strip()=='quota_preflight_unavailable'


def test_main_validates_branch_before_quota_and_never_reaches_renderer_on_stop(monkeypatch,tmp_path):
    host=fake_http(monkeypatch,values={'used':1000,'limit':1000,'remaining':0})
    args=['run','--date','2026-12-22','--first-origins','2026-12-22','--output',str(tmp_path/'not-created')]
    monkeypatch.setattr(sys,'argv',args)
    must_not=Mock(side_effect=AssertionError('no inference, media or receiver on any stop'))
    monkeypatch.setattr(job.archive,'run',must_not)
    monkeypatch.setattr(job,'roundtrip',must_not)
    monkeypatch.setattr(job,'run_identity',Mock(side_effect=ValueError('invalid branch')))
    with pytest.raises(ValueError,match='invalid branch'):
        job.main()
    host.get.assert_not_called()
    monkeypatch.setattr(job,'run_identity',lambda *args:('fixture',SimpleNamespace(run_id='123456789')))
    with pytest.raises(SystemExit,match='insufficient reported daily headroom'):
        job.main()
    must_not.assert_not_called()
    assert not (tmp_path/'not-created').exists()
    host.get.assert_called_once()


def test_main_passes_preflight_before_first_renderer_call(monkeypatch,tmp_path):
    host=fake_http(monkeypatch)
    args=['run','--date','2026-12-22','--first-origins','2026-12-22','--output',str(tmp_path/'not-created')]
    monkeypatch.setattr(sys,'argv',args)
    monkeypatch.setattr(job,'run_identity',lambda *args:('fixture',SimpleNamespace(run_id='123456789')))
    def stop_at_renderer(*args,**kwargs):
        host.get.assert_called_once()
        assert args[0]=='landsat-1' and kwargs['receipt_run_id']=='123456789'
        raise RuntimeError('fixture stopped at renderer')
    monkeypatch.setattr(job.archive,'run',stop_at_renderer)
    with pytest.raises(RuntimeError,match='fixture stopped at renderer'):
        job.main()

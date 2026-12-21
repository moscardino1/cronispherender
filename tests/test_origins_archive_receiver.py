import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest
from werkzeug.datastructures import MultiDict

from tools import origins_archive_receiver as receipt
from tools import run_origins_archive_receipt as job

NOW = datetime(2026,12,21,20,0,tzinfo=timezone.utc)
SHA = 'a'*40
TOKEN = 'a'*48
TARGET={'assignment':'origins-archive-landsat-1','day':'2026-12-22','first_origins':'2026-12-22',
        'head_sha':SHA,'run_id':'123456789','expires_at':(NOW+timedelta(hours=1)).isoformat()}


def valid_now(replacements=None):
    return json.dumps({**TARGET, 'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=25)).isoformat(),
                       **(replacements or {})})


def test_dated_production_assignment_is_not_a_live_catalog_item():
    from tools.tech_history import load_catalog, all_episodes
    x=receipt.Approval.parse(json.dumps(TARGET),now=NOW)
    item,data,slot=receipt.assignment_plan(x)
    assert item['approval']=='no_post_receipt_only'
    assert slot.key=='2026-12-22-midday' and slot.lane=='origins'
    assert data['episode']['id']=='archive-preview-landsat-1'
    assert x.assignment not in {episode['id'] for episode in all_episodes(load_catalog())}


@pytest.mark.parametrize('changes', [
    {'day':'2026-12-23'}, {'day':'2026-12-21'}, {'day':'20261222'},
    {'assignment':'origins-archive-tiros-1'}, {'head_sha':'main'}, {'run_id':'garbage'},
    {'expires_at':NOW.isoformat()}, {'expires_at':(NOW+timedelta(hours=3)).isoformat()},
    {'publish':True},
])
def test_assignment_approval_refuses_ineligible_dates_wrong_candidate_and_bad_scope(changes):
    with pytest.raises(receipt.ReceiptRejected):
        receipt.Approval.parse(json.dumps({**TARGET,**changes}),now=NOW)


def test_local_stub_model_cannot_issue_receipt():
    quality={'automated_review':{'editorial':{'writer_model':'source-reviewed-catalog',
                                             'verdict':{'_review_model':'local-engineering-stub'}}}}
    script={'headline_claim':{'model':'groq/openai/gpt-oss-120b'}}
    with pytest.raises(receipt.ReceiptRejected,match='Actual independent critic'):
        receipt._require_review_models(script,quality)
    quality['automated_review']['editorial']['verdict']['_review_model']='groq/openai/gpt-oss-120b'
    assert receipt._require_review_models(script,quality)['headline']=='groq/openai/gpt-oss-120b'
    quality['automated_review']['editorial']['writer_model']='groq/openai/gpt-oss-120b'
    with pytest.raises(receipt.ReceiptRejected): receipt._require_review_models(script,quality)


@pytest.fixture
def client(monkeypatch):
    from app import app
    app.testing=True
    monkeypatch.delenv(receipt.KEY_ENV,raising=False)
    monkeypatch.delenv(receipt.APPROVAL_ENV,raising=False)
    return app.test_client()


def request_args(**changes):
    return {'publish':'false','date':TARGET['day'],'run_id':TARGET['run_id'],'head_sha':TARGET['head_sha'],**changes}


def headers(**changes):
    return {'X-Origins-Local-Receiver-Key':TOKEN,**changes}


def enable(monkeypatch):
    monkeypatch.setenv(receipt.KEY_ENV,TOKEN)
    monkeypatch.setenv(receipt.APPROVAL_ENV,valid_now())


def test_receiver_is_dark_by_default_and_rejects_non_loopback_or_forwarded(client,monkeypatch):
    assert client.post(receipt.PATH,query_string=request_args(),headers=headers()).status_code==404
    enable(monkeypatch)
    assert client.post(receipt.PATH,query_string=request_args(),headers=headers(),
                       environ_overrides={'REMOTE_ADDR':'192.0.2.8'}).status_code==404
    assert client.post(receipt.PATH,query_string=request_args(),headers=headers(**{'X-Forwarded-For':'127.0.0.1'})).status_code==404
    assert client.post(receipt.PATH,query_string=request_args(),headers={'X-Scheduled-Post-Secret':TOKEN}).status_code==404
    assert client.post(receipt.PATH,query_string=request_args(),headers={'X-Origins-Local-Receiver-Key':'ñ'*48}).status_code==404


@pytest.mark.parametrize('changes', [{'publish':'true'}, {'publish':'0'}, {'recover':'true'}, {'queue_id':'x'},
                                     {'date':'2026-12-23'}, {'run_id':'987654321'}, {'head_sha':'b'*40}])
def test_wrong_dispatch_shape_fails_before_touching_upload(client,monkeypatch,changes):
    enable(monkeypatch)
    validator=Mock(side_effect=AssertionError('must not read unapproved request'))
    monkeypatch.setattr(receipt,'_save',validator)
    assert client.post(receipt.PATH,query_string=request_args(**changes),headers=headers()).status_code==400
    validator.assert_not_called()


def test_receiver_rejects_duplicate_queries_parts_and_oversize(client,monkeypatch):
    enable(monkeypatch)
    key=MultiDict(list(request_args().items())+[('publish','false')])
    assert client.post(receipt.PATH,query_string=key,headers=headers()).status_code==400
    assert client.post(receipt.PATH,query_string=request_args(),headers=headers(),
                       environ_overrides={'CONTENT_LENGTH':str(receipt.MAX_REQUEST_BYTES+1)}).status_code==413
    approval=receipt.Approval.parse(valid_now(),now=datetime.now(timezone.utc)); _,data,_=receipt.assignment_plan(approval)
    parts=[(part,(io.BytesIO(b'fixture'),part)) for part in receipt.transport_fields(data)]
    parts.append(('master',(io.BytesIO(b'duplicate'),'master')))
    assert client.post(receipt.PATH,query_string=request_args(),headers=headers(),data=MultiDict(parts)).status_code==400


def test_receiver_routes_only_validation_wipes_temp_and_leaves_worker_and_ledger_alone(client,monkeypatch):
    import app
    from tools.tech_history_state import HistoryLedger
    enable(monkeypatch)
    strict=Mock(side_effect=AssertionError('no production writes'))
    monkeypatch.setattr(app,'_run_tech_history',strict)
    monkeypatch.setattr(HistoryLedger,'write',strict)
    _,data,_=receipt.assignment_plan(receipt.Approval.parse(valid_now(),now=datetime.now(timezone.utc)))
    dirs=[]
    def evaluated(folder, approval, **kwargs):
        dirs.append(folder)
        assert approval.assignment=='origins-archive-landsat-1'
        assert (folder/'archive/master.m4v').read_bytes()==b'fixture'
        return {'preview_only':True,'published':False,'publish_authorized':False,'ledger_changed':False}
    monkeypatch.setattr(receipt,'evaluate',evaluated)
    files={part:(io.BytesIO(b'fixture'),'../not-used') for part in receipt.transport_fields(data)}
    got=client.post(receipt.PATH,query_string=request_args(),headers=headers(),data=files)
    assert got.status_code==200 and got.json['receipt']['published'] is False
    assert len(dirs)==1 and not dirs[0].exists()
    strict.assert_not_called()


def test_workflow_guard_accepts_exact_branch_no_extra_inputs_or_rerun(tmp_path,monkeypatch):
    event=tmp_path/'event.json';event.write_text(json.dumps({'inputs':{'publish':'false','date':TARGET['day']}}))
    branch=receipt.PREVIEW_BRANCH
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':job.REPO,'GITHUB_EVENT_NAME':'workflow_dispatch',
                      'GITHUB_REF_TYPE':'branch','GITHUB_REF_NAME':branch,'GITHUB_RUN_ATTEMPT':'1',
                      'GITHUB_WORKFLOW_REF':f'{job.REPO}/{job.WORKFLOW}@refs/heads/{branch}',
                      'GITHUB_EVENT_PATH':str(event),'GITHUB_SHA':SHA,'GITHUB_RUN_ID':TARGET['run_id']}.items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(job.subprocess,'check_output',lambda *a,**k: SHA+'\n')
    _,scope=job.run_identity(TARGET['day'],TARGET['first_origins'])
    assert scope.run_id==TARGET['run_id']
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    with pytest.raises(ValueError): job.run_identity(TARGET['day'],TARGET['first_origins'])
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','1')
    monkeypatch.setenv('GITHUB_REF_NAME','main')
    with pytest.raises(ValueError): job.run_identity(TARGET['day'],TARGET['first_origins'])

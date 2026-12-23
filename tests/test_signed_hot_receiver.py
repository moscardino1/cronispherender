import base64
from datetime import datetime, timedelta
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tools import evening_publish, manual_reel, one_reel_pilot as first, signed_hot_receiver as receiver
from tools.manual_reel_stage import LIMITS, binding
from tools.publishing_window import TZ

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from app import app
    now = datetime(2026, 12, 23, 12, tzinfo=TZ)
    source = tmp_path / 'library'
    source.mkdir()
    for member in LIMITS:
        (source / member).write_text(member)
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    ref, sha = '0'*32, 'a'*40
    permit = dict(purpose=receiver.policy.PURPOSE, repo_id=receiver.policy.REPOSITORY_ID, account='cronispherenews',
                  consent_ref=ref, sender_sha=sha, preview_sha=sha, preview_run_id='81', sender_run_id='91',
                  date=now.date().isoformat(), slot='hot', not_before=now.isoformat(),
                  expires_at=(now+timedelta(minutes=20)).isoformat(),
                  manifest_sha256=first.manifest_digest(binding(source, now.date().isoformat(), 'hot', '81')))
    payload = receiver.policy._canonical(permit)
    wire = json.dumps(dict(permit=base64.b64encode(payload).decode(), signature=base64.b64encode(key.sign(payload)).decode()))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('RENDER', 'true')
    monkeypatch.setenv('RENDER_GIT_COMMIT', sha)
    monkeypatch.setenv('CRONISPHERE_SIGNED_HOT_CONSENT', ref)
    monkeypatch.setenv('CRONISPHERE_SIGNED_HOT_VERIFY_KEY', pub)
    monkeypatch.setenv('CRONISPHERE_SIGNED_HOT_ONCE', '1')
    monkeypatch.setattr(receiver, 'STORAGE', tmp_path / 'permit')
    monkeypatch.setattr(receiver, 'now', lambda: now)
    monkeypatch.setattr(receiver.policy, 'authorized_action', lambda bearer, *_a, **_kw: bearer == 'fixture-valid')
    def unpack(run, into, scope):
        for file in LIMITS:
            (into / file).write_bytes((source / file).read_bytes())
    restore = Mock(side_effect=unpack)
    monkeypatch.setattr(receiver.first, 'restore_bound_archive', restore)
    monkeypatch.setattr(receiver, 'provenance', lambda *_: dict(repo_id=receiver.policy.REPOSITORY_ID, run_id='81',
             commit=sha, type='ordinary_manual_hot_preview', same_run_archive_confirmed=True))
    def preflight(folder, scope, *, verify_bound):
        verify_bound()
        return 'state-fixture'
    monkeypatch.setattr(receiver.first, 'validate', preflight)
    monkeypatch.setattr(receiver.first, 'FirstSend', Mock())
    reserve = Mock(return_value={'claimed': True})
    monkeypatch.setattr(receiver, 'reserve', reserve)
    monkeypatch.setattr(receiver, 'owns', Mock(return_value=True))
    return app.test_client(), wire, key, payload, reserve, restore


def post(client, stage, **kwargs):
    return client.post(receiver.ROUTE + '/' + stage + '/91/81', **kwargs)


def store(client, wire):
    return post(client, 'permit', data=wire, content_type='application/json')


def test_default_off_has_no_permit_write_archive_read_or_provider(setup, monkeypatch):
    client, wire, _, _, reserve, restore = setup
    monkeypatch.delenv('CRONISPHERE_SIGNED_HOT_ONCE')
    assert all(post(client, path).status_code == 404 for path in ('permit','ready','send','revoke'))
    assert store(client, wire).status_code == 404
    assert client.get(receiver.ROUTE + '/status').json == {'configured_flag': False}
    reserve.assert_not_called()
    restore.assert_not_called()
    assert not receiver.STORAGE.exists()


def test_path_never_reads_bytes_until_permit_and_oidc_and_provider_requires_fence(setup, monkeypatch):
    client, wire, _, _, reserve, restore = setup
    bearer = {'Authorization': 'Bearer fixture-valid'}
    assert post(client, 'send', headers=bearer).status_code == 404
    assert store(client, wire).status_code == 201
    assert store(client, wire).status_code == 409
    assert post(client, 'send').status_code == 404
    restore.assert_not_called()
    assert post(client, 'ready', headers=bearer).json == {'ready': True}
    provider = Mock()
    def fake_publish(folder, day, token, *, slot, manual, signed_hot_before_provider):
        assert slot == 'hot' and manual
        assert token == 'state-fixture'
        reserve.assert_called_once()
        signed_hot_before_provider()
        provider()
        return {'published': True, 'instagram_reel_media_id': '1234'}
    monkeypatch.setattr(evening_publish, 'publish', fake_publish)
    assert post(client, 'send', headers=bearer).status_code == 200
    provider.assert_called_once()


def test_signed_revocation_is_separate_domain_and_closes_gate(setup):
    client, wire, key, payload, reserve, restore = setup
    bearer = {'Authorization': 'Bearer fixture-valid'}
    assert store(client, wire).status_code == 201
    assert post(client, 'revoke', data=key.sign(payload), content_type='application/octet-stream').status_code == 404
    signed = key.sign(b'cronisphere-hot-revoke-v1\x00' + payload)
    assert post(client, 'revoke', data=signed, content_type='application/octet-stream').status_code == 200
    assert post(client, 'ready', headers=bearer).status_code == 404
    assert post(client, 'send', headers=bearer).status_code == 404
    restore.assert_not_called()
    reserve.assert_not_called()


def test_new_workflow_has_two_off_controls_and_no_secret_or_schedules():
    file = (ROOT / '.github/workflows/send-authorized-hot-once.yml').read_text()
    obj = yaml.load(file, Loader=yaml.BaseLoader)
    assert set(obj['on']) == {'workflow_dispatch'} and obj['permissions'] == {}
    job = obj['jobs']['send']
    assert all(term in job['if'] for term in ('CRONISPHERE_SIGNED_HOT_ONCE', 'workflow_dispatch', 'refs/heads/main', 'run_attempt'))
    assert job['environment'] == receiver.policy.ENVIRONMENT and job['permissions'] == {'id-token': 'write'}
    assert 'secrets.' not in file and file.count("request('send'") == 1
    compile(job['steps'][0]['run'].split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0], 'signed-workflow', 'exec')

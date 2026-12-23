import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
import threading
from time import time
from unittest.mock import Mock

import jwt
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import rsa

from tools import evening_publish, manual_reel, one_reel_pilot as pilot, render_reel_preview as preview
from tools.manual_reel_stage import LIMITS, binding, write_archive
from tools.publishing_window import TZ

ROOT = Path(__file__).resolve().parents[1]
DAY = '2026-12-22'
NOW = datetime.fromisoformat(DAY + 'T10:00:00').replace(tzinfo=TZ)
COMMIT = 'a' * 40
ROUTE = f'{pilot.ROUTE}/91/81'
WORKFLOW_REF = f'moscardino1/cronispherender/{pilot.WORKFLOW}@refs/heads/main'


@pytest.fixture
def clock(monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)

    monkeypatch.setattr(pilot, 'datetime', Frozen)
    monkeypatch.setattr(preview, 'datetime', Frozen)


@pytest.fixture
def archive(tmp_path, monkeypatch, clock):
    source = tmp_path / 'source'
    store = tmp_path / 'store'
    source.mkdir()
    store.mkdir()
    for name in LIMITS:
        (source / name).write_bytes(name.encode())
    with (store / '81.zip').open('wb') as package:
        write_archive(package, source, DAY, 'hot', '81')
    manifest = binding(source, DAY, 'hot', '81')
    scope = {'run_id': '81', 'date': DAY, 'slot': 'hot',
             'manifest_sha256': pilot.manifest_digest(manifest), 'expires_at': (NOW + timedelta(minutes=50)).isoformat()}
    monkeypatch.setattr(preview, 'STORAGE', store)
    monkeypatch.setenv('CRONISPHERE_FIRST_REEL_ENABLED', '1')
    monkeypatch.setenv('GITHUB_CONTENT_LOG_REPO', 'owner/repo')
    monkeypatch.setenv('GITHUB_CONTENT_LOG_TOKEN', 'fixture')
    monkeypatch.setattr(pilot.FirstSend, 'read_approval', lambda self: scope)
    return source, scope


@pytest.fixture(scope='module')
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def token(key, monkeypatch):
    monkeypatch.setattr(preview, 'github_keys', lambda: Mock(get_signing_key_from_jwt=lambda _: key.public_key()))
    monkeypatch.setenv('RENDER_GIT_COMMIT', COMMIT)

    def make(**alter):
        now = int(time())
        claims = {'iss': preview.ISSUER, 'aud': pilot.AUDIENCE, 'exp': now + 60, 'iat': now, 'nbf': now,
                  'repository_id': preview.REPOSITORY_ID, 'workflow_ref': WORKFLOW_REF, 'ref': 'refs/heads/main',
                  'event_name': 'workflow_dispatch', 'run_attempt': '1', 'environment': pilot.ENVIRONMENT,
                  'run_id': '91', 'sha': COMMIT}
        return {'Authorization': 'Bearer ' + jwt.encode({**claims, **alter}, key, algorithm='RS256')}

    return make


@pytest.mark.parametrize('alteration', [
    {'aud': preview.AUDIENCE}, {'workflow_ref': preview.WORKFLOW_REF}, {'ref': 'refs/heads/pilot'},
    {'environment': 'cronisphere-reel-preview'}, {'run_attempt': '2'}, {'sha': 'b' * 40},
    {'run_id': '92'}, {'event_name': 'schedule'}, {'repository_id': '1'}, {'exp': 20},
])
def test_pilot_oidc_rejects_wrong_provenance(token, alteration, archive):
    from app import app

    assert app.test_client().post(ROUTE, headers=token(**alteration)).status_code == 403


@pytest.mark.parametrize('change', [None, {'run_id': '82'}, {'slot': 'news'}, {'date': '2026-12-21'},
                                   {'expires_at': '2026-12-22T09:40:00-05:00'},
                                   {'expires_at': '2026-12-22T13:00:00-05:00'},
                                   {'expires_at': '2026-12-22T10:30:00'}, {'manifest_sha256': 'wrong'}])
def test_unarmed_stale_or_wrong_scope_is_closed(archive, monkeypatch, change):
    _, scope = archive
    monkeypatch.setattr(pilot.FirstSend, 'read_approval', lambda self: {**scope, **change} if change else None)
    with pytest.raises(manual_reel.Held, match='not_armed'):
        pilot.approval('81')


def test_archive_exact_bytes_restored_and_checked_again(archive, tmp_path):
    source, scope = archive
    restored = tmp_path / 'restored'
    restored.mkdir()
    assert pilot.restore_preview('81', restored) == scope
    assert all((source / name).read_bytes() == (restored / name).read_bytes() for name in LIMITS)
    cover = restored / 'reel_cover.jpg'
    cover.write_bytes(b'an entirely different cover')
    with pytest.raises(manual_reel.Held, match='differs'):
        pilot.require_exact(restored, '81')
    # Replacing the whole zip with a new internally valid manifest still cannot change approved bytes.
    with (preview.STORAGE / '81.zip').open('wb') as file:
        write_archive(file, restored, DAY, 'hot', '81')
    with pytest.raises(manual_reel.Held, match='differs'):
        pilot.restore_preview('81', tmp_path / 'unused')


def test_durable_acceptance_is_create_only_even_under_two_requests(archive, monkeypatch):
    _, scope = archive
    monkeypatch.setenv('GITHUB_CONTENT_LOG_REPO', 'owner/repo')
    ledger = pilot.FirstSend('fixture')
    writes = []
    lock = threading.Lock()

    def request(method, path, *, allowed, json):
        with lock:
            assert method == 'PUT' and path == pilot.STATE_PATH and 'sha' not in json
            assert json['branch'] == 'cronisphere-history-state'
            writes.append(json)
            return Mock(status_code=201 if len(writes) == 1 else 422)

    def consume(run):
        try:
            return ledger.consume(scope, run, 'job')['state']
        except manual_reel.Held as error:
            return error.reason

    monkeypatch.setattr(ledger, '_request', request)
    with ThreadPoolExecutor(2) as executor:
        assert set(executor.map(consume, ('91', '92'))) == {'accepted_no_retry', 'pilot_already_consumed_or_uncertain'}
    record = json.loads(base64.b64decode(writes[0]['content']))
    assert record['run_id'] == '81' and record['manifest_sha256'] == scope['manifest_sha256']


@pytest.mark.parametrize('reserve_ok', [True, False])
def test_protected_route_handoffs_only_after_durable_reservation(token, archive, tmp_path, monkeypatch, reserve_ok):
    import app

    _, scope = archive
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('MANUAL_REEL_ONLY', '0')
    monkeypatch.setattr(pilot, 'validate', validate := Mock(return_value='scoped-state-token'))
    ledger = Mock()
    if not reserve_ok:
        ledger.consume.side_effect = RuntimeError('amount or status unknown')
    monkeypatch.setattr(pilot.FirstSend, 'consume', ledger.consume)
    start = Mock(side_effect=app.youtube_daily_lock.release)
    thread = Mock(return_value=Mock(start=start))
    monkeypatch.setattr(app.threading, 'Thread', thread)
    monkeypatch.setattr(app, '_update_job_status', Mock())
    assert not app._manual_reels_only()
    result = app.app.test_client().post(ROUTE, headers=token())
    validate.assert_called_once()
    ledger.consume.assert_called_once()
    if reserve_ok:
        assert result.status_code == 202 and result.json['preview_run_id'] == '81'
        assert thread.call_args.kwargs['kwargs'] == {'slot': 'hot', 'manual': True, 'reviewed_pilot': '81'}
        assert ledger.consume.call_args.args[:2] == (scope, '91')
    else:
        assert result.status_code == 503
        thread.assert_not_called()
    assert not app._manual_reels_only()


def test_public_workflow_is_protected_and_has_no_checkout_or_auto_starts():
    file = (ROOT / pilot.WORKFLOW).read_text()
    wf = yaml.load(file, Loader=yaml.BaseLoader)
    assert set(wf['on']) == {'workflow_dispatch'}
    assert wf['permissions'] == {}
    send = wf['jobs']['send']
    assert send['environment'] == pilot.ENVIRONMENT and send['permissions'] == {'id-token': 'write'}
    assert all(term in send['if'] for term in ('workflow_dispatch', 'refs/heads/main', 'run_attempt'))
    assert len(send['steps']) == 1 and 'uses' not in send['steps'][0]
    assert '${{ secrets.' not in file
    compile(send['steps'][0]['run'].split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0], pilot.WORKFLOW, 'exec')


def test_existing_publisher_requires_bound_pilot_when_global_switch_is_off(archive, monkeypatch):
    source, _ = archive
    (source / 'script.json').write_text(json.dumps({'edition': 'daily_news', 'manual_reel': manual_reel.VERSION}))
    monkeypatch.setattr(manual_reel, 'enabled', Mock(return_value=False))
    with pytest.raises(ValueError, match='authorized publication route'):
        evening_publish.publish(source, DAY, 'fixture', manual=True, slot='hot')
    with pytest.raises(manual_reel.Held, match='differs'):
        evening_publish.publish(source, DAY, 'fixture', manual=True, slot='hot', reviewed_pilot='81')


def test_static_enablement_defaults_off_and_approval_is_read_only(archive, monkeypatch):
    _, scope = archive
    monkeypatch.delenv('CRONISPHERE_FIRST_REEL_ENABLED')
    read = Mock(return_value=scope)
    monkeypatch.setattr(pilot.FirstSend, 'read_approval', read)
    with pytest.raises(manual_reel.Held, match='not_armed'):
        pilot.approval('81')
    read.assert_not_called()


def test_locked_preview_is_hard_rejected_even_if_other_format_checks_pass(monkeypatch):
    from tools import scheduled_photo_card, white_spoken, white_story
    from tools.nautico_music import MISSING

    monkeypatch.setattr(scheduled_photo_card, 'planned', lambda _script: True)
    script = {'manual_reel': manual_reel.VERSION, 'presentation': white_story.FORMAT,
              'white_spoken': white_spoken.VERSION, 'white_story_meme_hold': white_story.EXTENDED_MEME_HOLD,
              'edition': 'daily_news', 'sources': [], 'date': DAY, 'locked_preview': True, 'nautico_music': MISSING}
    monkeypatch.setattr(manual_reel, 'has_today_reporting', lambda *_: True)
    monkeypatch.setattr(manual_reel, 'use_after_close', lambda *_: True)
    with pytest.raises(manual_reel.Held, match='locked_preview_is_not_publishable'):
        manual_reel.require_format({'script': script, 'quality': {'nautico_music': MISSING}}, publish=True)


def test_preview_association_is_not_a_publish_receipt(monkeypatch, archive, token):
    from app import app

    monkeypatch.setattr(pilot.FirstSend, 'read_approval', Mock(side_effect=RuntimeError('read unavailable')))
    result = app.test_client().post(ROUTE, headers=token())
    assert result.status_code == 503 and result.json['reason'] == 'pilot_approval_unverifiable'


@pytest.mark.parametrize('blocker', [None, 'legacy', 'wrong-account', 'drawn', 'pacing', 'music'])
def test_pilot_preflight_checks_legacy_state_account_music_and_shared_pacing(archive, monkeypatch, blocker):
    from tools import delivery_queue, instagram_graph, reel_pacing, story_claims, tech_drawn_state

    source, scope = archive
    for k, v in {'IG_GRAPH_ACCESS_TOKEN': 'fixture', 'IG_GRAPH_USER_ID': '123',
                 'RENDER_EXTERNAL_URL': 'https://example.invalid', 'PUBLIC_MEDIA_SECRET': 'fixture'}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(story_claims, 'enabled', lambda lane: lane == 'hot')
    monkeypatch.setattr(evening_publish, 'validate_artifact', Mock(return_value={
        'script': {'rotating_photo_card': True}, 'quality': {'render_run_id': '81'}, 'cover': 'cover'}))
    monkeypatch.setattr(manual_reel, 'require_format', require := Mock())
    monkeypatch.setattr(preview.RenderReels, 'verify_music', decode := Mock(return_value=-2.0))
    monkeypatch.setattr(evening_publish, 'ledger_for', Mock(return_value=Mock(read=Mock(return_value=(
        {'state': 'publishing'} if blocker == 'legacy' else None, None)))))
    monkeypatch.setattr(manual_reel, 'ledger_preflight', Mock(return_value=[]))
    monkeypatch.setattr(tech_drawn_state, 'TechDrawnLedger', Mock(return_value=Mock(read=Mock(return_value=(
        {'state': 'publishing'} if blocker == 'drawn' else None, None)))))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', Mock(return_value=Mock(read=Mock(return_value=(None, None)))))
    monkeypatch.setattr(instagram_graph, '_receipt_request', Mock(return_value={
        'id': '123', 'username': 'different_target' if blocker == 'wrong-account' else 'cronispherenews'}))
    monkeypatch.setattr(manual_reel, 'check_account', account := Mock())
    monkeypatch.setattr(reel_pacing, 'ready_at', clock_check := Mock(
        return_value=NOW + timedelta(minutes=30) if blocker == 'pacing' else None))
    if blocker == 'music':
        decode.side_effect = manual_reel.Held('MUSIC_NOT_APPLIED')
    reasons = {'legacy': 'legacy_hot_intent', 'wrong-account': 'wrong_instagram_account',
               'drawn': 'drawn_delivery_requires', 'pacing': 'minimum_publish_gap', 'music': 'MUSIC_NOT_APPLIED'}
    if blocker:
        with pytest.raises(manual_reel.Held, match=reasons[blocker]):
            pilot.validate(source, scope)
    else:
        assert pilot.validate(source, scope) == 'fixture'
        account.assert_called_once()
        assert clock_check.call_args.kwargs['key'] == f'{DAY}-hot'
        assert 'reserve' not in clock_check.call_args.kwargs
    assert require.call_args.kwargs == {'publish': True}
    decode.assert_called_once()

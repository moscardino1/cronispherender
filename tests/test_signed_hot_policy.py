from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import sqlite3
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tools import one_reel_pilot as old, signed_hot_policy as single
from tools.manual_reel import Held
from tools.manual_reel_stage import LIMITS, binding
from tools.publishing_window import TZ


@pytest.fixture
def case(tmp_path, monkeypatch):
    folder = tmp_path / 'export'
    folder.mkdir()
    for name in LIMITS:
        (folder / name).write_text(name)
    now = datetime(2026, 12, 23, 12, tzinfo=TZ)
    key = Ed25519PrivateKey.generate()
    p = dict(purpose=single.PURPOSE, repo_id=single.REPOSITORY_ID, account=single.ACCOUNT,
             consent_ref='opaque-local-fixture', sender_sha='a'*40, preview_sha='b'*40, preview_run_id='81', sender_run_id='91',
             date=now.date().isoformat(), slot='hot', not_before=now.isoformat(),
             expires_at=(now + timedelta(minutes=20)).isoformat(),
             manifest_sha256=single.manifest_digest(binding(folder, now.date().isoformat(), 'hot', '81')))
    prov = dict(repo_id=single.REPOSITORY_ID, run_id='81', commit='b'*40,
                type='ordinary_manual_hot_preview', same_run_archive_confirmed=True)
    # Enforce that this flow does not accept the protected sender's namespace.
    oidc = Mock(side_effect=lambda token, run, sha, **kw: token == 'host-fixture' and kw == {
        'audience': single.AUDIENCE, 'workflow': single.WORKFLOW, 'environment': single.ENVIRONMENT})
    monkeypatch.setattr(single, 'authorized_action', oidc)
    assert single.AUDIENCE != old.AUDIENCE and single.ENVIRONMENT != old.ENVIRONMENT
    assert not single.WORKFLOW.endswith(f'/{old.WORKFLOW}@refs/heads/main')

    def signed():
        wire = single._canonical(p)
        return wire, key.sign(wire)

    provider_call = Mock(return_value='fake-media-id')

    def provider(folder, permit, claim, before):
        before()
        return provider_call()

    db = tmp_path / 'durable.db'
    with sqlite3.connect(db) as c:
        c.execute('create table claims (id text primary key, action text not null)')

    def create_only(permit, action):
        try:
            with sqlite3.connect(db) as c:
                c.execute('insert into claims values (?,?)', (single.PURPOSE, action))
        except sqlite3.IntegrityError:
            return None
        return single.PURPOSE

    def owns(claim, permit, action):
        with sqlite3.connect(db) as c:
            return c.execute('select action from claims where id = ?', (claim,)).fetchone() == (action,)

    inputs = dict(action_token='host-fixture', action_id='91', preview_run='81', folder=folder,
                  commit='a'*40, consent_ref=p['consent_ref'], permit_source=signed, issuer=key.public_key(),
                  verified_provenance=lambda run: dict(prov), preflight=Mock(), reserve=create_only,
                  owns=owns, publish=provider, now=lambda: now)
    return inputs, p, prov, provider_call, db


@pytest.mark.parametrize('field,val', [('purpose', 'other'), ('repo_id', '1'), ('account', 'other'),
    ('consent_ref', 'other'), ('sender_sha', 'c'*40), ('preview_run_id', '82'), ('sender_run_id', '92'), ('slot', 'news'),
    ('date', '2026-12-24'), ('not_before', '2026-12-23T20:00:00-05:00'),
    ('expires_at', '2026-12-23T21:01:00-05:00'), ('expires_at', '2026-12-23T11:00:00-05:00'),
    ('expires_at', '2026-12-23T15:00:00-05:00'), ('preview_sha', 'c'*40),
    ('manifest_sha256', '0'*64), ('wildcard', '*')])
def test_wrong_signed_scope_never_reserves_or_sends(case, field, val):
    inputs, p, _, provider, _ = case
    p[field] = val
    inputs['reserve'] = Mock()
    with pytest.raises(Held):
        single.attempt(**inputs)
    inputs['reserve'].assert_not_called()
    provider.assert_not_called()


@pytest.mark.parametrize('scenario', ['unsigned', 'bad_signature', 'old_caller', 'locked', 'fixture',
    'non_numeric_action', 'tampered_video', 'tampered_cover', 'expired_during_provider_prep',
    'revoked_during_provider_prep', 'tampered_late', 'claim_not_owned', 'pacing', 'duplicate'])
def test_fail_closed_reaches_no_provider(case, scenario):
    x, p, prov, provider, _ = case
    signed = x['permit_source']
    now = x['now']
    if scenario == 'unsigned': x['permit_source'] = lambda: (b'', b'')
    if scenario == 'bad_signature': x['permit_source'] = lambda: (signed()[0], b'0'*64)
    if scenario == 'old_caller': x['action_token'] = old.AUDIENCE
    if scenario == 'non_numeric_action': x['action_id'] = 'not-run'
    if scenario in ('locked', 'fixture'): prov['type'] = scenario
    if scenario == 'tampered_video': (x['folder'] / 'evening-briefing.mp4').write_text('different bytes')
    if scenario == 'tampered_cover': (x['folder'] / 'reel_cover.jpg').write_text('different bytes')
    if scenario == 'claim_not_owned': x['owns'] = Mock(return_value=False)
    if scenario in ('duplicate', 'pacing'): x['preflight'].side_effect = Held(scenario)
    if scenario == 'expired_during_provider_prep':
        x['now'] = Mock(side_effect=[now(), now(), now() + timedelta(minutes=20)])
    if scenario == 'revoked_during_provider_prep':
        x['permit_source'] = Mock(side_effect=[signed(), signed(), (b'', b'')])
    if scenario == 'tampered_late':
        def tamper(folder, permit, claim, before):
            (folder / 'reel_cover.jpg').write_text('changed after reserve')
            before()
            provider()
        x['publish'] = tamper
    with pytest.raises((Held, ValueError)):
        single.attempt(**x)
    provider.assert_not_called()


def test_real_sqlite_create_only_arbitrates_two_simultaneous_requests(case):
    inputs, p, _, provider, db = case
    def concurrent(action):
        try:
            return single.attempt(**{**inputs, 'action_id': action})
        except Held as err:
            return err.reason
    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(concurrent, ('91', '91'))) == {'fake-media-id', 'single_post_already_taken_or_uncertain'}
    with sqlite3.connect(db) as c:
        assert c.execute('select count(*) from claims').fetchone()[0] == 1
    provider.assert_called_once()


@pytest.mark.parametrize('stage', ['ack_lost', 'provider_response_lost'])
def test_uncertainty_never_reopens_after_restart(case, stage):
    inputs, p, _, provider, _ = case
    first = dict(inputs)
    store = inputs['reserve']
    if stage == 'ack_lost':
        def lost(permit, action):
            assert store(permit, action)
            raise TimeoutError
        first['reserve'] = lost
    else:
        provider.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        single.attempt(**first)
    p['sender_run_id'] = '95'  # Even a new valid permit cannot reset the fixed claim.
    with pytest.raises(Held, match='already_taken'):
        single.attempt(**{**inputs, 'action_id': '95'})
    assert provider.call_count == (0 if stage == 'ack_lost' else 1)

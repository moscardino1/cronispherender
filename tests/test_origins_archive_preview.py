from copy import deepcopy
import json
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from tools import origins_archive_preview as archive


def test_tracked_plan_is_private_and_does_not_assign_calendar_episode():
    from tools.tech_history import all_episodes, load_catalog
    plan = archive.load_plan('tiros-1')
    assert plan['episode']['archive_preview']['published'] is False
    assert plan['asset']['rights']['publication_cleared'] is False
    assert plan['episode']['id'] not in {e['id'] for e in all_episodes(load_catalog())}
    with pytest.raises(ValueError, match='Unknown'):
        archive.load_plan('not-a-pilot')


@pytest.mark.parametrize('issue', ('overlap', 'subject', 'url', 'rights', 'crop'))
def test_invalid_archive_plans_fail_before_network(issue):
    plan = archive.load_plan('tiros-1')
    if issue == 'overlap':
        plan['beats'][1]['in'] = plan['beats'][0]['out'] - 1
    elif issue == 'subject':
        plan['beats'][1]['subject'] = 'TIROS-2'
    elif issue == 'url':
        plan['asset']['url'] += '?wrong=1'
    elif issue == 'rights':
        plan['asset']['rights']['basis'] = ''
    else:
        plan['beats'][2]['crop'] = [600, 0, 240, 180]
    with pytest.raises(ValueError):
        archive._validate(plan)


def test_opt_in_network_and_fresh_output_before_side_effects(tmp_path):
    with pytest.raises(ValueError, match='allow-network'):
        archive.run('tiros-1', tmp_path / 'unused', allow_network=False)
    assert not (tmp_path / 'unused').exists()
    with pytest.raises(FileExistsError):
        archive.run('tiros-1', tmp_path, allow_network=True)


@pytest.mark.parametrize('result', ('redirect', 'mime', 'changed', 'success'))
def test_archive_download_checks_response_and_reuses_its_exact_bytes(tmp_path, monkeypatch, result):
    import hashlib
    import requests
    asset = deepcopy(archive.load_plan('tiros-1')['asset'])
    content = b'known bytes'
    asset.update(bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.status_code = 302 if result == 'redirect' else 200
    response.url = asset['url']
    response.headers = {'Content-Type': 'text/html' if result == 'mime' else 'video/mp4'}
    response.iter_content.return_value = [b'other bytes' if result == 'changed' else content]
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    session.get.return_value = response
    monkeypatch.setattr(requests, 'Session', lambda: session)
    if result != 'success':
        with pytest.raises(ValueError):
            archive._download(asset, tmp_path, allow_network=True)
        assert list(tmp_path.iterdir()) == []
    else:
        assert archive._download(asset, tmp_path, allow_network=True).read_bytes() == content
        assert archive._download(asset, tmp_path, allow_network=False).read_bytes() == content
    session.get.assert_called_once_with(asset['url'], allow_redirects=False, stream=True, timeout=(5, 10))
    assert session.trust_env is False


def test_renderer_rejects_preview_with_live_inputs(tmp_path, monkeypatch):
    from tools.tech_history import render_episode
    plan = archive.load_plan('tiros-1')
    bound = Mock()
    for extra in ({'white': True}, {'token': 'state-token'}):
        with pytest.raises(ValueError, match='live, recovery or reuse'):
            render_episode(plan['episode'], archive.PILOT_DAY, tmp_path, archive_plan=bound, **extra)
    with pytest.raises(ValueError, match='live, recovery or reuse'):
        render_episode(plan['episode'], '2026-01-01', tmp_path, archive_plan=bound)
    monkeypatch.setenv('PUBLISH_HISTORY', 'true')
    with pytest.raises(ValueError, match='live, recovery or reuse'):
        render_episode(plan['episode'], archive.PILOT_DAY, tmp_path, archive_plan=bound)
    with pytest.raises(ValueError, match='isolated preview'):
        render_episode(plan['episode'], archive.PILOT_DAY, tmp_path)
    bound.require_bound.assert_not_called()


def test_preview_preflight_happens_before_model_and_fails_closed(tmp_path, monkeypatch):
    from tools import tech_history
    from tools.openrouter_client import ReviewUnavailable
    calls = []
    bound = Mock()
    bound.episode = archive.load_plan('tiros-1')['episode']
    monkeypatch.setenv('GITHUB_TOKEN', 'not-a-real-token')
    monkeypatch.setenv('SCHEDULED_POST_SECRET', 'not-a-real-secret')
    monkeypatch.setenv('DELIVERY_QUEUE_ID', 'unexpected')

    def prepare(*args, **kwargs):
        import os
        for k in ('GITHUB_TOKEN', 'SCHEDULED_POST_SECRET', 'DELIVERY_QUEUE_ID'):
            assert k not in os.environ
        calls.append('archive')
        return bound

    def render(*args, **kwargs):
        assert kwargs['archive_plan'] is bound
        calls.append('existing Origins')
        tech_history._archive_stage(args[2], 'editorial_preparation')
        raise ReviewUnavailable('test review unavailable')

    monkeypatch.setattr(archive, 'prepare_archive', prepare)
    monkeypatch.setattr(tech_history, 'render_episode', render)
    out = tmp_path / 'private'
    with pytest.raises(ReviewUnavailable):
        archive.run('tiros-1', out, allow_network=True)
    assert calls == ['archive', 'existing Origins']
    report = json.loads((out / 'archive_result.json').read_text())
    assert report['status'] == 'review_unavailable' and report['stage'] == 'editorial_preparation'
    assert report['published'] is False and not (out / 'tech-history.mp4').exists()


def test_production_artifact_rejects_private_even_before_calendar_read(tmp_path, monkeypatch):
    from tools import tech_history
    from tools.prepublish_qa import check_reel, QARejected
    from tools.tech_history_artifact import validate_artifact, FILES
    plan = archive.load_plan('tiros-1')
    script = plan['episode']
    for name, _ in FILES.values():
        (tmp_path / name).write_bytes(b'placeholder')
    (tmp_path / 'script.json').write_text(json.dumps(script))
    (tmp_path / 'video_quality.json').write_text('{}')
    select = Mock(side_effect=AssertionError('production assignment lookup'))
    monkeypatch.setattr(tech_history, 'select_episode', select)
    with pytest.raises(ValueError, match='cannot be promoted'):
        validate_artifact(tmp_path, archive.PILOT_DAY, token='must-not-use')
    with pytest.raises(QARejected, match='production QA'):
        check_reel(tmp_path)
    select.assert_not_called()


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='needs local video tools')
def test_real_trim_is_bound_to_scene_plan_bytes_and_motion(tmp_path):
    from tools.tech_video_review import VisualPlanRejected
    plan = archive.load_plan('tiros-1')
    # Generated motion is a QA fixture. Only this test replaces the tracked asset and beat times.
    path = tmp_path / 'archive'
    path.mkdir()
    master = path / 'master.m4v'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=5',
                    '-c:v', 'libx264', '-threads', '1', str(master)], check=True)
    plan['asset'].update(bytes=master.stat().st_size, sha256=archive._file_hash(master))
    plan['beats'][0].update({'in': .1, 'out': 4.8})
    bound = archive.BoundArchive(tmp_path, master, plan)
    scene = {**bound.episode['scenes'][0], 'start': 0.0, 'end': 3.2}
    kind, trimmed, metadata = bound.select(scene, 0, 3.2)
    assert kind == 'video' and archive._probe(trimmed)[2][0]['codec_type'] == 'video'
    proof = bound.require_source(scene, metadata, 0, verify_pixels=True)
    assert proof['source_out'] == 3.3
    assert proof['trim_sha256'] == archive._file_hash(trimmed)
    assert proof['crop'] == plan['beats'][0]['crop']
    with pytest.raises(ValueError, match='narration needs'):
        bound.select(scene, 0, 8)
    with pytest.raises(ValueError, match='subject'):
        bound.require_source({**scene, 'visual_note': 'another subject'}, metadata, 0)
    with pytest.raises(ValueError, match='no longer matches'):
        bound.require_source({**scene, 'end': 3.4}, metadata, 0)
    with pytest.raises(ValueError, match='tracked episode'):
        bound.require_bound(plan['episode'], tmp_path)
    damaged = deepcopy(metadata)
    damaged['archive_provenance']['plan_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='no longer matches'):
        bound.require_source(scene, damaged, 0)
    with trimmed.open('ab') as writer:
        writer.write(b'tampered')
    with pytest.raises(ValueError, match='no longer matches'):
        bound.require_source(scene, metadata, 0)
    master.unlink()
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=640x360:r=25:d=5',
                    '-c:v', 'libx264', '-threads', '1', str(master)], check=True)
    plan['asset'].update(bytes=master.stat().st_size, sha256=archive._file_hash(master))
    with pytest.raises(VisualPlanRejected, match='no detectable visual change'):
        bound.select(scene, 0, 3.2)


def test_editorial_plan_uses_bound_archival_beats_and_rejects_malformed_review(tmp_path, monkeypatch):
    from tools import tech_video_editor, openrouter_client
    plan = archive.load_plan('tiros-1')
    bound = archive.BoundArchive(tmp_path, tmp_path / 'master', plan)
    calls = []
    def call(*, user, **kwargs):
        input = json.loads(user)
        calls.append(input)
        if 'facts' in input:
            return {'share_reason': plan['episode']['share_reason']}
        return {'_review_model': 'mock-critic', 'supported': 'sure'}
    monkeypatch.setattr(openrouter_client, 'review_json', call)
    with pytest.raises(RuntimeError, match='explicit flags'):
        tech_video_editor.prepare_episode(plan['episode'], tmp_path, archive_beats=bound.editorial_beats())
    assert not (tmp_path / 'editorial_plan.json').exists()
    reviews = [r for r in calls if 'proposed_scenes' in r]
    assert reviews and all(r['fixed_archive_beats'] == bound.editorial_beats() for r in reviews)


def test_brown_cover_crop_binds_photo_and_follow_says_no_frequency(tmp_path):
    from PIL import Image
    from tools.tech_history_branding import render_series_outro, require_series_outro
    from tools.brand import manifest

    plan = archive.load_plan('tiros-1')
    bound = archive.BoundArchive(tmp_path, tmp_path / 'not-used', plan)
    bound.photo.parent.mkdir()
    # Bright stripe represents a printed photo's legend. It is outside the tracked crop.
    source = Image.new('RGB', (800, 600), 'white')
    source.paste((255, 0, 0), (0, 0, 800, 65))
    source.save(bound.photo, quality=96, subsampling=0)
    plan['cover_photo'].update(bytes=bound.photo.stat().st_size, sha256=archive._file_hash(bound.photo))
    cover = tmp_path / 'reel_cover.jpg'
    title = plan['episode']['cover_title']
    relevance = bound.render_cover(title, cover)
    report = manifest(cover)
    assert (report['background'], report['crop_safe'], report['text'][0]['text']) == (archive.BROWN, [0, 240, 1080, 1680], title)
    assert min(low for low, _ in Image.open(bound.follow_photo).getextrema()) >= 245
    bound.require_cover(cover, title, report, relevance)
    with pytest.raises(ValueError, match='no longer binds'):
        bound.require_cover(cover, 'The archive shows the spacecraft.', report, relevance)
    card, outro = render_series_outro(tmp_path, 'Tech Origins', bound.follow_photo, private_archive=True)
    with pytest.raises(ValueError, match='Stale'):
        require_series_outro(outro)
    require_series_outro(outro, private_archive=True)
    texts = [line['text'] for line in manifest(card)['text']]
    assert 'new story every day' not in texts and archive.PREVIEW_TAGLINE in texts
    assert 'follow @cronispherenews' in texts


def _critic_response():
    return {**dict.fromkeys(('supported', 'clear', 'specific_hook', 'concrete_payoff', 'filmable',
                            'adds_non_obvious_detail'), True),
            'issues': [], 'scene_evidence': [{'scene': i, 'fact_indices': [i + 1]} for i in range(3)],
            '_review_model': 'fixture-independent-critic'}


def test_archive_draft_saves_one_call_but_requires_critic_and_separate_headline(tmp_path, monkeypatch, capsys):
    from tools import tech_history, tech_video_editor, openrouter_client
    from tools.openrouter_client import ReviewUnavailable
    plan = archive.load_plan('tiros-1')
    bound = archive.BoundArchive(tmp_path, tmp_path / 'master', plan)
    calls = []

    def review(*, user, **kwargs):
        request = json.loads(user)
        if 'proposed_scenes' in request:
            calls.append('critic')
            assert request['fixed_archive_beats'] == bound.editorial_beats()
            assert request['proposed_why_it_matters'] == plan['episode']['share_reason']
            assert kwargs['exclude_models'] == ['source-reviewed-catalog']
            return _critic_response()
        if 'headline' in request:
            calls.append('headline')
            raise ReviewUnavailable('test headline quota')
        pytest.fail('the optional why-it-matters model call must be skipped, not the mandatory checks')

    monkeypatch.setattr(openrouter_client, 'review_json', review)
    prepared, report = tech_video_editor.prepare_episode(plan['episode'], tmp_path,
        archive_beats=bound.editorial_beats(), archive_stage=lambda stage: tech_history._archive_stage(tmp_path, stage))
    assert report['passed'] and calls == ['critic']
    assert (tmp_path / 'editorial_plan.json').exists()
    assert not (tmp_path / 'headline_evidence.json').exists()
    (tmp_path / 'source_evidence.json').write_text(json.dumps({'publisher': 'NASA', 'url': plan['episode']['source']['url'], 'text': 'fixture NASA evidence'}))
    monkeypatch.setattr(tech_history, 'synthesize_episode', Mock(side_effect=AssertionError('TTS before headline approval')))
    with pytest.raises(ReviewUnavailable, match='test headline quota'):
        tech_history._render_episode(prepared, archive.PILOT_DAY, tmp_path, report, archive_plan=bound)
    assert calls == ['critic', 'headline']
    assert not (tmp_path / 'video_quality.json').exists()
    status = json.loads((tmp_path / 'archive_stage.json').read_text())
    assert status == {'stage': 'headline_evidence', 'published': False}
    emitted = [line for line in capsys.readouterr().out.splitlines() if line.startswith('ARCHIVE_PREVIEW ')]
    assert emitted == [f'ARCHIVE_PREVIEW stage={stage} published=false' for stage in
                       ('editorial_independent_critic', 'editorial_accepted', 'headline_evidence')]


def test_nonarchive_catalog_still_requests_why_then_critic(tmp_path, monkeypatch):
    from tools import tech_video_editor, openrouter_client
    episode = archive.load_plan('tiros-1')['episode']
    episode.pop('archive_preview')
    calls = []

    def review(*, user, **kwargs):
        request = json.loads(user)
        if 'proposed_scenes' in request:
            calls.append('critic')
            return _critic_response()
        assert 'facts' in request
        calls.append('why')
        return {'share_reason': episode['share_reason']}

    monkeypatch.setattr(openrouter_client, 'review_json', review)
    _, report = tech_video_editor.prepare_episode(episode, tmp_path)
    assert calls == ['why', 'critic'] and report['passed']


def test_pilot_seed_why_cannot_skip_normal_caption_validation(tmp_path, monkeypatch):
    from tools import tech_history, tech_video_editor, openrouter_client
    plan = archive.load_plan('tiros-1')
    bound = archive.BoundArchive(tmp_path, tmp_path / 'master', plan)
    stages = []
    monkeypatch.setattr(tech_history, 'build_caption', Mock(side_effect=ValueError('Why-it-matters repeats an earlier sentence')))
    monkeypatch.setattr(openrouter_client, 'review_json', Mock(side_effect=openrouter_client.ReviewUnavailable('repair unavailable')))
    with pytest.raises(openrouter_client.ReviewUnavailable, match='repair unavailable'):
        tech_video_editor.prepare_episode(plan['episode'], tmp_path,
            archive_beats=bound.editorial_beats(), archive_stage=stages.append)
    assert stages == ['editorial_why_repair']
    assert not (tmp_path / 'editorial_plan.json').exists()

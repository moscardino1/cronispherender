import pytest

from tools.tech_video_review import require_frame_verdict, VisualPlanRejected
from tools.test_tech_video_pipeline import frame_verdict


@pytest.mark.parametrize('area,passed', [(0.031, True), (0.029, False)])
def test_subject_area_threshold_has_hard_floor(area, passed):
    verdict = frame_verdict()
    for evidence in verdict['evidence']:
        evidence['subject_box'] = [0, 0, 0.1, area / 0.1]
    if passed:
        require_frame_verdict(verdict, [1, 4, 7], 0, stage='source')
    else:
        with pytest.raises(VisualPlanRejected, match='small background'):
            require_frame_verdict(verdict, [1, 4, 7], 0, stage='source')


@pytest.mark.parametrize('length,total,expected', [(11, 110, False), (30, 110, True)])
def test_copied_run_thresholds(length, total, expected):
    from tools.evening_script import copied_run_diagnostics, classify_copied_runs
    from tools.tech_video_editor import policy
    source = [f'copy{i}' for i in range(length)]
    spoken = source + [f'original{i}' for i in range(total-length)]
    windows = {tuple(source[i:i+10]) for i in range(len(source)-9)}
    result = copied_run_diagnostics(spoken, windows)
    rules = policy()
    blocks = result['covered_fraction'] >= rules['copied_run_block_fraction'] or result['longest_run'] >= rules['copied_run_block_tokens']
    assert blocks is expected
    assert classify_copied_runs(result, rules)[0] == ('issue' if expected else 'warning')
    assert result['longest_run'] == length


def test_disjoint_copied_runs_can_block_on_coverage_alone():
    from tools.evening_script import copied_run_diagnostics
    source = [f'copy{i}' for i in range(20)] + ['separator'] + [f'copy{i}' for i in range(20, 40)]
    spoken = source[:20] + [f'original{i}' for i in range(60)] + source[-20:]
    windows = {tuple(source[i:i+10]) for i in range(len(source)-9)}
    result = copied_run_diagnostics(spoken, windows)
    assert result['covered_fraction'] == .4 and result['longest_run'] == 20


def test_longest_copied_run_requires_one_contiguous_source_span():
    from tools.evening_script import copied_run_diagnostics
    spoken = [f'word{i}' for i in range(25)]
    source = []
    for i in range(16):
        source.extend(spoken[i:i+10] + ['separator'])
    windows = {tuple(source[i:i+10]) for i in range(len(source)-9)}
    result = copied_run_diagnostics(spoken, windows, source)
    assert result['covered_fraction'] == 1 and result['longest_run'] == 10


@pytest.mark.parametrize('change,is_near', [
    ({'score': 3}, True), ({'score': 2}, False),
    ({'score': 3, 'contradiction': True}, False),
    ({'score': 3, 'subject_visible': False}, False),
    ({'score': 3, 'synthetic_or_still': True}, False),
])
def test_near_miss_requires_every_non_score_floor(tmp_path, change, is_near):
    from unittest.mock import patch
    from tools.tech_video_review import review_frames, NegativeFrameVerdict
    from tools.test_tech_video_pipeline import sample_frames
    verdict = {**frame_verdict(), 'coordinate_space': 'normalized_1', **change}
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    scene = {'narration': 'A camera is visible.', 'headline': 'A camera',
             'visual_contract': {'must_show': 'camera'}, 'visual_queries': [['camera', ['camera']]]}
    with patch('tools.reel_credits.decoded_frame', side_effect=sample_frames()), \
         patch('tools.openrouter_client.review_json', return_value={'scenes': [verdict], '_review_model': 'fixture/free'}):
        with pytest.raises(NegativeFrameVerdict) as exc:
            review_frames(video, scene, 0, [1, 4, 7], tmp_path, stage='source')
    assert (exc.value.report is not None) is is_near


def test_near_miss_with_two_percent_subject_is_not_accepted(tmp_path):
    from unittest.mock import patch
    from tools.tech_video_review import review_frames, NegativeFrameVerdict
    from tools.test_tech_video_pipeline import sample_frames
    verdict = {**frame_verdict(), 'coordinate_space': 'normalized_1', 'score': 3}
    for item in verdict['evidence']:
        item['subject_box'] = [0, 0, .1, .2]
    video = tmp_path / 'clip.mp4'; video.write_bytes(b'fixture')
    scene = {'narration': 'A camera.', 'headline': 'A camera', 'visual_contract': {'must_show': 'camera'}}
    with patch('tools.reel_credits.decoded_frame', side_effect=sample_frames()), \
         patch('tools.openrouter_client.review_json', return_value={'scenes': [verdict], '_review_model': 'fixture/free'}):
        with pytest.raises(NegativeFrameVerdict) as exc:
            review_frames(video, scene, 0, [1, 4, 7], tmp_path, stage='source')
    assert exc.value.report is None


@pytest.mark.parametrize('normal_after', [False, True])
def test_visual_selector_uses_near_miss_only_when_no_normal_candidate(tmp_path, monkeypatch, normal_after):
    from tools import tech_video_review, youtube_daily
    from tools.youtube_daily import DailyStory
    from tools.tech_video_editor import digest
    scene = {'narration': 'A camera is visible.', 'headline': 'A camera',
             'visual_contract': {'must_show': 'camera'}, 'visual_queries': [['camera close up', ['camera']]]}
    story = DailyStory('tech_history', 'camera', '', [], '2026-11-30', visual_queries=scene['visual_queries'])
    def candidate(i):
        return {'provider': 'pexels', 'remote_id': str(i), 'source_url': f'https://example.org/{i}',
                'video_url': f'https://example.org/{i}.mp4', 'title': 'camera close up',
                'author': 'Author', 'license': 'Pexels', 'license_url': 'https://www.pexels.com/license/'}
    candidates = [candidate(1)] + ([candidate(2)] if normal_after else [])
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: candidates)
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(url.encode()))
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 12)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    def review(path, scene, index, times, folder, **kwargs):
        verdict = {**frame_verdict(times), 'score': 3 if path.read_bytes().endswith(b'1.mp4') else 4}
        report = {'verdict': verdict, 'scene': 0, 'scene_sha256': digest(scene), 'media_sha256': tech_video_review.file_digest(path)}
        if verdict['score'] == 3:
            raise tech_video_review.NegativeFrameVerdict('near', report=report)
        return report
    monkeypatch.setattr(tech_video_review, 'review_frames', review)
    _, _, meta = tech_video_review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    assert ('below_bar' in meta) is not normal_after
    assert meta['stock_remote_id'] == ('2' if normal_after else '1')


def test_near_miss_resumes_from_checkpoint_after_search_outage(tmp_path, monkeypatch):
    import requests
    from tools import tech_video_review, youtube_daily
    from tools.openrouter_client import ReviewUnavailable
    from tools.youtube_daily import DailyStory
    from tools.tech_video_editor import digest, policy_digest
    scene = {'narration': 'A camera is visible.', 'headline': 'A camera',
             'visual_contract': {'must_show': 'camera'}, 'visual_queries': [['camera close up', ['camera']]]}
    story = DailyStory('tech_history', 'camera', '', [], '2026-11-30', visual_queries=scene['visual_queries'])
    candidate = {'provider': 'pexels', 'remote_id': '1', 'source_url': 'https://example.org/1',
                 'video_url': 'https://example.org/1.mp4', 'title': 'camera close up',
                 'author': 'Author', 'license': 'Pexels', 'license_url': 'https://www.pexels.com/license/'}
    calls = []
    def search(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1: return [candidate]
        if len(calls) == 2: raise requests.ConnectionError('offline')
        return []
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', search)
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(url.encode()))
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 12)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    def review(path, scene, index, times, folder, **kwargs):
        times = [round(t, 3) for t in times]
        report = {'verdict': {**frame_verdict(times), 'score': 3}, 'scene': index,
                  'scene_sha256': digest(scene), 'policy_sha256': policy_digest(), 'stage': 'source',
                  'media_sha256': tech_video_review.file_digest(path), 'model': 'fixture/free',
                  'frames': [{'at_seconds': t, 'frame_sha256': 'x' * 64} for t in times]}
        raise tech_video_review.NegativeFrameVerdict('near', report=report)
    monkeypatch.setattr(tech_video_review, 'review_frames', review)
    with pytest.raises(ReviewUnavailable):
        tech_video_review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    for video in (tmp_path / 'visual_review').rglob('*.mp4'):
        video.unlink()  # Checkpoints do not retain these trial videos.
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [])
    _, video, meta = tech_video_review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    assert video.exists() and meta['below_bar']['observed'] == 3


def test_below_bar_report_records_four_event_types_and_clean_result(tmp_path, monkeypatch):
    import json
    from tools import below_bar_report as audit
    audit._ENTRIES.clear()
    folder = tmp_path / 'episode'
    folder.mkdir()
    source_text = ' '.join('shared' + str(i) for i in range(11))
    narration = source_text + ' ' + ' '.join('new' + str(i) for i in range(30))
    script = {'sources': [{'id': 's0', 'text': source_text, 'url': 'https://source.example'}],
              'scenes': [{'narration': narration, 'evidence': [{'source_id': 's0'}]}]}
    (folder / 'script.json').write_text(json.dumps(script))
    quality = {'scene_visuals': [{'stock_url': 'https://example.org/clip',
        'visual_review': {'verdict': {'evidence': [{'subject_box': [0, 0, .1, .4]}]}},
        'below_bar': {'required': 4, 'observed': 3, 'reviewer_reason': 'small but visible'}}]}
    (folder / 'video_quality.json').write_text(json.dumps(quality))
    (folder / 'visual_diagnostics').mkdir()
    (folder / 'visual_diagnostics/visual_subject_warnings.json').write_text(json.dumps(
        [{'scene': 1, 'check': 'generic_visual_subject', 'subject': 'computer'}]))
    summary = tmp_path / 'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    audit.collect(folder, 'tech_files', '2026-11-30')
    output = audit.write_report(folder, outcome='published')
    checks = {e['check'] for e in json.loads(output.read_text())}
    assert checks == {'min_subject_area_vs_old_0.06', 'below_bar_footage_score', 'copied_runs_advisory', 'generic_visual_subject'}
    assert 'Shipped below bar' in summary.read_text()
    audit._ENTRIES.clear()
    clean = tmp_path / 'clean'
    assert json.loads(audit.write_report(clean).read_text()) == []


def test_below_bar_report_failure_is_nonblocking(tmp_path, monkeypatch):
    from tools import below_bar_report as audit
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(audit, 'write_report', lambda *a, **k: (_ for _ in ()).throw(OSError('disk full')))
    assert audit.write_outcome_report('tech_files', '2026-11-30', 'published') is None


def test_other_below_bar_events_survive_reverting_copied_run_policy(tmp_path, monkeypatch):
    import json
    from tools import below_bar_report as audit
    from tools import tech_video_editor
    audit._ENTRIES.clear()
    folder = tmp_path / 'episode'; folder.mkdir()
    (folder / 'visual_diagnostics').mkdir()
    (folder / 'visual_diagnostics/visual_subject_warnings.json').write_text(json.dumps(
        [{'scene': 1, 'check': 'generic_visual_subject', 'subject': 'computer'}]))
    rules = dict(tech_video_editor.policy())
    rules.pop('copied_run_block_fraction'); rules.pop('copied_run_block_tokens')
    monkeypatch.setattr(tech_video_editor, 'policy', lambda: rules)
    audit.collect(folder, 'origins', '2026-11-30')
    assert any(x['check'] == 'generic_visual_subject' for x in audit._ENTRIES)


def test_score_three_provenance_and_finished_review_remain_bound():
    from copy import deepcopy
    import json
    from pathlib import Path
    from unittest.mock import patch
    from tools.tech_video_query_plan import provenance, validate_provenance
    from tools.tech_video_review import source_review_bar
    fixture = json.loads((Path(__file__).parent / 'fixtures/origins_45536930115/video_provenance.json').read_text())
    scene = fixture['scenes'][0]
    timed = {**scene, **fixture['timing'][0]}
    meta = deepcopy(fixture['records'][0])
    meta['visual_review']['verdict']['score'] = 3
    meta['below_bar'] = {'scene': 0, 'check': 'min_visual_score', 'required': 4, 'observed': 3,
                         'candidate_url': meta['stock_url'], 'reviewer_reason': 'visible'}
    meta['query_provenance'] = provenance(timed, 0, meta['stock_query'], meta['visual_review'])
    with patch('tools.tech_video_editor.policy_digest', return_value=meta['visual_review']['policy_sha256']):
        assert validate_provenance(meta, scene, 0)
        bad = deepcopy(meta); bad['below_bar']['candidate_url'] = 'https://example.invalid/other'
        assert not validate_provenance(bad, scene, 0)
        bad = deepcopy(meta); bad['visual_review']['verdict']['score'] = 2
        assert not validate_provenance(bad, scene, 0)
    verdict = frame_verdict()
    verdict['score'] = 3
    require_frame_verdict(verdict, [1, 4, 7], 0, stage='finished', bar=source_review_bar(meta, 0))
    verdict['synthetic_or_still'] = True
    with pytest.raises(VisualPlanRejected):
        require_frame_verdict(verdict, [1, 4, 7], 0, stage='finished', bar=3)


def test_known_wrong_wifi_router_remains_rejected():
    from tools.tech_video_review import known_subject_mismatch
    scene = {'visual_contract': {'must_show': 'A wireless router'}}
    assert known_subject_mismatch(scene, {'provider': 'pexels', 'remote_id': '7140937'})


@pytest.mark.parametrize('defect', ['missing_license', 'short_clip'])
def test_near_miss_never_bypasses_license_or_duration(tmp_path, monkeypatch, defect):
    from tools import tech_video_review, youtube_daily
    from tools.youtube_daily import DailyStory
    scene = {'narration': 'A camera is visible.', 'headline': 'A camera',
             'visual_contract': {'must_show': 'camera'}, 'visual_queries': [['camera close up', ['camera']]]}
    story = DailyStory('tech_history', 'camera', '', [], '2026-11-30', visual_queries=scene['visual_queries'])
    candidate = {'provider': 'pexels', 'remote_id': '1', 'source_url': 'https://example.org/1',
                 'video_url': 'https://example.org/1.mp4', 'title': 'camera close up',
                 'author': 'Author', 'license': 'Pexels', 'license_url': 'https://www.pexels.com/license/'}
    if defect == 'missing_license': candidate['license_url'] = ''
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(b'fixture'))
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 2)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    called = []
    monkeypatch.setattr(tech_video_review, 'review_frames', lambda *a, **k: called.append(True))
    with pytest.raises(VisualPlanRejected, match='no visually relevant licensed clip'):
        tech_video_review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    assert not called

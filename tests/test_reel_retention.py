from pathlib import Path
import shutil
import subprocess

import pytest
from PIL import Image

from tools import brand
from tools.post_contract import require_distinct_why
from tools.reel_credits import apply_end_card, require_final_frame
from tools.reel_opening import require_title
from tools.reel_runtime import require_reel_runtime
from tools.video_briefing import verify_media
from tools.tech_video_review import sample_sheet


def test_why_rejects_duplicate_and_accepts_distinct_line():
    from tools.post_contract import require_unique_content
    fact = 'The camera records an image on instant film.'
    with pytest.raises(ValueError, match='repeats'):
        require_distinct_why(fact, fact)
    with pytest.raises(ValueError, match='repeats'):
        require_distinct_why('Names hit snags. The logo still merges his H and B runes.',
                             'The Bluetooth logo still displays the H and B runes on every device.')
    require_distinct_why(fact, 'It made pictures available without a lab.')
    with pytest.raises(ValueError, match='duplicate content'):
        require_unique_content(['A fact.', 'A different fact.', 'A FACT!'])


LANES = ('Tech Origins', 'Tech Files', 'Daily Brief', 'After the Close', 'Tech Scandals')


@pytest.mark.parametrize('lane', LANES)
def test_lane_has_no_arbitrary_duration_cutoff(lane):
    for seconds in (29, 41, 61, 81, 120):
        require_reel_runtime(seconds, seconds - 6, series=lane)
    with pytest.raises(ValueError, match='positive, and consistent'):
        require_reel_runtime(10, 11, series=lane)


@pytest.mark.parametrize('lane', LANES)
def test_encoded_opening_and_last_frame_without_changing_cover(tmp_path, lane):
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        pytest.skip('ffmpeg/ffprobe required')
    photo = tmp_path / 'photo.jpg'
    Image.new('RGB', (1200, 900), '#708aab').save(photo)
    title = 'A transistor can switch electric signals.'
    cover = brand.render_cover(photo, title, tmp_path / 'reel_cover.jpg', lane=lane, placement='top')
    before = brand.sha(cover)
    video = tmp_path / 'body.mp4'
    subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
        'testsrc2=size=1080x1920:rate=15', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100',
        '-t', '4', '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', '-c:a', 'aac', '-shortest', str(video)], check=True)
    with pytest.raises(ValueError, match='title strip'):
        require_title(video, title, tmp_path, ffmpeg)
    report = apply_end_card(video, tmp_path, ['Source: test\nhttps://example.org'], ffmpeg, ffprobe,
                            series=lane, background_photo=photo, opening_cover=cover)
    assert brand.sha(cover) == before
    assert report['opening_cover']['narration_starts_at'] == 0
    require_title(video, title, tmp_path, ffmpeg)
    sample_sheet(video, [0, .25, .5], tmp_path / 'motion.jpg')
    volume = subprocess.run([ffmpeg, '-hide_banner', '-i', str(video), '-t', '0.5', '-vn',
        '-af', 'volumedetect', '-f', 'null', '-'], capture_output=True, text=True, check=True).stderr
    assert 'max_volume: -inf' not in volume
    require_final_frame(video, report, ffmpeg)
    assert verify_media(video, ffmpeg, ffprobe, end_card=report)['duration'] > 0


def test_origins_regenerates_duplicated_reason_before_editorial_review(tmp_path):
    from unittest.mock import patch
    from tools.wikipedia_origins import START, seed_for
    from tools.tech_video_editor import prepare_episode
    original, _ = seed_for(START)
    texts = ['A transistor can switch or amplify electrical signals. It is a building block of modern electronics.',
             'A transistor is made from semiconductor material. It usually has at least three terminals that connect it to a circuit.',
             'A voltage or current applied to one pair of terminals controls the current through another pair. This lets the transistor switch or amplify a signal.']
    scenes = [{'headline': 'How a transistor works', 'narration': text,
        'visual_queries': [[f'transistor {suffix}', ['transistor']] for suffix in ('close up', 'circuit board', 'electronic component')],
        'visual_note': 'A transistor on a circuit board illustrates the component.',
        'visual_contract': {'must_show': 'A visible transistor on a circuit board', 'context': 'illustrative', 'reject': ['unrelated objects']}}
        for text in texts]
    verdict = {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
        'filmable': True, 'adds_non_obvious_detail': True, 'issues': [], '_review_model': 'critic/free',
        'scene_evidence': [{'scene': i, 'quotes': [original['fact_notes'][:60]]} for i in range(3)]}
    draft = {'scenes': scenes, 'share_reason': texts[-1], '_review_model': 'writer/free'}
    replacement = {'share_reason': 'Transistors are fundamental components in modern electronics.', '_review_model': 'writer/free'}
    with patch('tools.openrouter_client.review_json', side_effect=[draft, replacement, verdict]) as model:
        episode, review = prepare_episode(original, tmp_path)
    assert episode['share_reason'] == replacement['share_reason']
    assert review['passed'] and model.call_count == 3
    assert 'proposed_why_it_matters' in model.call_args.kwargs['user']


def test_origins_why_cannot_add_an_unsupported_universal():
    from tools.wikipedia_origins import START, seed_for
    from tools.tech_video_editor import require_supported_reason
    original, _ = seed_for(START)
    with pytest.raises(ValueError, match="unsupported qualifier"):
        require_supported_reason('Every device contains this component.', original)


def test_positive_footage_verdict_cannot_contradict_its_frame_observation():
    from tools.tech_video_review import VisualPlanRejected, require_consistent_observations
    scene = {'visual_queries': [['Volkswagen driving', ['volkswagen', 'golf']]]}
    verdict = {'subject_visible': True, 'evidence': [{'observation': 'A yellow taxi passes; no Volkswagen appears in this frame.'}]}
    with pytest.raises(VisualPlanRejected, match='subject is absent'):
        require_consistent_observations(scene, verdict)
    verdict['evidence'][0]['observation'] = 'A Volkswagen passes with no pedestrians nearby.'
    require_consistent_observations(scene, verdict)


def test_origins_repairs_an_unverified_hook_before_media_work(tmp_path):
    from unittest.mock import patch
    from tools.tech_history import HeadlineEvidenceError, render_episode
    from tools.wikipedia_origins import seed_for, START
    episode, _ = seed_for(START)
    with patch('tools.tech_video_editor.prepare_episode', side_effect=[(episode, {}), (episode, {})]) as prepare, \
         patch('tools.tech_history._render_episode', side_effect=[HeadlineEvidenceError('unsupported'), {'video': 'ok'}]):
        result = render_episode(episode, START.isoformat(), tmp_path)
    assert result['video'] == 'ok'
    assert prepare.call_count == 2
    assert 'directly supported' in prepare.call_args.kwargs['correction']


def test_factual_cover_title_can_differ_from_source_checked_spoken_hook():
    from tools.tech_history_branding import cover_contract
    episode = {'series': 'Tech Origins', 'cover_title_version': 'fact_title_v1', 'cover_title': 'Seven companies created the USB standard.',
               'scenes': [{'narration': 'A mess of incompatible connectors slowed everyday computing.'}]}
    assert cover_contract(episode)['title'] == 'Seven companies created the USB standard.'
    episode['cover_title'] = 'USB unified computer connections in 1996.'
    assert cover_contract(episode)['title'].endswith('in 1996.')


def test_leading_silence_trim_keeps_word_boundaries_synced(tmp_path):
    import wave
    from tools.narration_pacing import trim_opening
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg required')
    original = tmp_path / 'voice.wav'
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i',
        'sine=frequency=440:sample_rate=24000:duration=1', '-af', 'adelay=1000:all=1',
        '-c:a', 'pcm_s16le', str(original)], check=True)
    trimmed, words = trim_opening(original, [{'text': 'hello', 'start': 1.0, 'end': 1.4}], ffmpeg)
    assert words[0]['start'] == pytest.approx(.1, abs=.005)
    assert words[0]['end'] == pytest.approx(.5, abs=.005)
    with wave.open(str(trimmed), 'rb') as audio:
        assert audio.getnframes() / audio.getframerate() == pytest.approx(1.1, abs=.02)

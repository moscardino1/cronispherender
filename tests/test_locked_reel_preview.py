from hashlib import sha256
import json
import shutil
import struct
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools import evening_script, locked_reel_preview as lock, manual_reel, nautico_music

FIELDS = {'evidence', 'headline', 'narration', 'role', 'visual_query', 'visual_subject_plan'}
DRAFT = {'title': 'Fixture', 'caption': 'Fixture', 'cover_query': 'Rocket', 'question': 'Why?',
         'scenes': [dict.fromkeys(FIELDS, 'fixture') for _ in range(4)]}


def test_only_exact_same_day_reporting_before_using_secret():
    kwargs = {'day': lock.DAY, 'urls': sorted(lock.REPORTS)}
    assert lock.draft_from_secret(json.dumps(DRAFT), **kwargs) == DRAFT
    with pytest.raises(manual_reel.Held, match='locked_preview_reporting_mismatch'):
        lock.draft_from_secret(json.dumps(DRAFT), day=lock.DAY, urls=['https://invalid.test', kwargs['urls'][0]])
    with pytest.raises(manual_reel.Held, match='locked_preview_reporting_mismatch'):
        lock.draft_from_secret(json.dumps(DRAFT), day='2026-12-21', urls=kwargs['urls'])
    with pytest.raises(manual_reel.Held, match='locked_preview_draft_invalid'):
        lock.draft_from_secret(json.dumps(dict(DRAFT, url='https://invalid.test')), **kwargs)
    with pytest.raises(manual_reel.Held, match='locked_preview_draft_unavailable'):
        lock.draft_from_secret('', **kwargs)


def test_editorial_rewrite_or_rejection_never_becomes_locked_preview(monkeypatch):
    from tools import evening_render, white_opening_preflight

    sources = [{'url': url} for url in lock.REPORTS]
    def oops(draft, *_, **__):
        draft['scenes'][0]['narration'] = 'changed'
        return draft
    monkeypatch.setattr(evening_script, 'validate_draft', oops)
    review = Mock()
    monkeypatch.setattr(evening_script, 'review_script', review)
    with pytest.raises(manual_reel.Held, match='locked_preview_draft_invalid'):
        lock.prepare(DRAFT, sources, lock.DAY)
    assert DRAFT['scenes'][0]['narration'] == 'fixture'
    review.assert_not_called()
    monkeypatch.setattr(evening_script, 'validate_draft', lambda draft, *_, **__: draft)
    monkeypatch.setattr(evening_render, 'build_caption', lambda _: None)
    monkeypatch.setattr(white_opening_preflight, 'require_white_opening', lambda _: None)
    review.return_value = {'supported': False, 'issues': ['fixture false claim']}
    with pytest.raises(manual_reel.Held, match='locked_preview_fact_review_rejected'):
        lock.prepare(DRAFT, sources, lock.DAY)
    review.assert_called_once()


@pytest.mark.parametrize('status,payload,match', [(302, b'', 'response'), (200, b'bad', 'bytes changed'),
                                                  (200, b'too long', 'oversized')])
def test_media_requires_exact_bytes_and_no_redirect(monkeypatch, tmp_path, status, payload, match):
    from unittest.mock import MagicMock

    request = MagicMock()
    request.return_value.__enter__.return_value = SimpleNamespace(status_code=status, iter_content=lambda _: [payload])
    monkeypatch.setattr(lock.requests, 'get', request)
    with pytest.raises(ValueError, match=match):
        lock.download_media(lock.MEDIA, 3, sha256(b'yes').hexdigest(), tmp_path/'candidate')
    assert request.call_args.kwargs['allow_redirects'] is False
    assert all(len(value[2]) == 64 for value in lock.VIDEO.values())
    assert len(lock.PHOTO_DIGEST) == 64


def test_locked_reel_cannot_enter_publish_contract(monkeypatch):
    from tools import scheduled_photo_card, white_spoken, white_story

    monkeypatch.setattr(scheduled_photo_card, 'planned', lambda _: True)
    script = {'manual_reel': manual_reel.VERSION, 'presentation': white_story.FORMAT,
              'white_spoken': white_spoken.VERSION, 'white_story_meme_hold': white_story.EXTENDED_MEME_HOLD,
              'locked_preview': lock.PROFILE, 'edition': 'tech_files', 'nautico_music': nautico_music.MISSING}
    with pytest.raises(manual_reel.Held, match='locked_preview_is_not_publishable'):
        manual_reel.require_format({'script': script, 'quality': {'nautico_music': nautico_music.MISSING}}, publish=True)


def test_limiter_preserves_pcm_length_and_timestamps():
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('requires FFmpeg')
    signal = struct.pack('<1000f', *([0.] * 500 + [.1] + [0.] * 499))
    result = subprocess.check_output([ffmpeg, '-v', 'error', '-f', 'f32le', '-ar', '48000', '-ac', '1',
                                     '-i', 'pipe:0', '-af', nautico_music.limiter_filters(ffmpeg),
                                     '-f', 'f32le', 'pipe:1'], input=signal)
    assert result == signal

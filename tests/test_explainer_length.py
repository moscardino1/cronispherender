"""Length boundaries without requesting speech or publishing anything."""
import json
from unittest.mock import patch

import pytest

from tools import reel_runtime, tech_history, tech_video_editor


def test_origins_budget_and_default_budgets():
    assert reel_runtime.WORD_BUDGETS['origins'] == {'min': 90, 'target': 145, 'max': 200}
    assert (reel_runtime.TARGET_WORDS, reel_runtime.MAX_WORDS) == (125, 180)
    for count in (90, 145, 200):
        tech_video_editor.require_word_range('word ' * count, (90, 200))
    for count in (45, 89, 201):
        with pytest.raises(ValueError, match='90–200'):
            tech_video_editor.require_word_range('word ' * count, (90, 200))


def test_audio_audit_reports_every_episode_before_failing(tmp_path):
    lengths = [39, 40, 60, 90, 91]
    episodes = [{'id': str(i), 'scenes': [{'narration': 'A complete sentence.'}]} for i in range(len(lengths))]
    with patch.object(tech_history, 'load_catalog', return_value={'episodes': episodes}), \
         patch.object(tech_history, 'synthesize_episode', return_value=('audio', [])), \
         patch('tools.youtube_daily._media_duration', side_effect=lengths), \
         patch('tools.video_briefing.align_scenes'), patch('tools.video_briefing.assert_audible'):
        with pytest.raises(RuntimeError, match='length edits'):
            tech_history.check_queue_audio(tmp_path)
    results = json.loads((tmp_path / 'audio_quality.json').read_text())
    assert [r['duration'] for r in results] == lengths
    assert [r['passed'] for r in results] == [False, True, True, True, False]

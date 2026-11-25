"""Replay the visual plans that blocked DNS on run 45526264695."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest

from tools.tech_history import load_catalog, select_episode
from tools.tech_video_editor import repair_footage_queries, reviewed_facts, validate_scenes


def test_dns_archived_visual_plans_are_repaired_without_rewriting_speech():
    source, _ = select_episode(date(2026, 11, 20), load_catalog())
    folder = Path(__file__).parent / 'fixtures' / 'origins_45526264695'
    paths = sorted(folder.glob('editorial_draft_*.json'))
    assert len(paths) == 3
    for path in paths:
        scenes = json.loads(path.read_text())['scenes']
        before = deepcopy(scenes)
        with pytest.raises(ValueError, match='computer screen'):
            validate_scenes(scenes, reviewed_facts(source), generated_plan=True)
        repair_footage_queries(scenes, source['fact_notes'])
        validate_scenes(scenes, reviewed_facts(source), generated_plan=True)
        assert [s['narration'] for s in scenes] == [s['narration'] for s in before]
        assert all(s['visual_queries'][0][1] == ['web browser'] for s in scenes)
        assert all('no readable text' in s['visual_contract']['must_show'] for s in scenes)

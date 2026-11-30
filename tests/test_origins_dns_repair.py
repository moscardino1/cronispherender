"""Replay the visual plans that blocked DNS on run 45526264695."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path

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
        warnings = []
        validate_scenes(scenes, reviewed_facts(source), generated_plan=True, warnings=warnings)
        assert {'scene': 1, 'check': 'generic_visual_subject', 'subject': 'computer screen'} in warnings
        repair_footage_queries(scenes, source['fact_notes'])
        validate_scenes(scenes, reviewed_facts(source), generated_plan=True)
        assert [s['narration'] for s in scenes] == [s['narration'] for s in before]
        assert all(s['visual_queries'][0][1] == ['web browser'] for s in scenes)
        assert all('no readable text' in s['visual_contract']['must_show'] for s in scenes)


def test_mobile_phone_scene_can_use_subject_in_reviewed_episode_facts():
    source, _ = select_episode(date(2026, 11, 22), load_catalog())
    path = Path(__file__).parent / 'fixtures/origins_45536640603/editorial_draft_1.json'
    scenes = json.loads(path.read_text())['scenes']
    assert 'mobile phone' not in scenes[1]['narration'].lower()
    validate_scenes(scenes, reviewed_facts(source), generated_plan=True)

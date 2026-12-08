"""Scene-local visual repairs do not alter approved narration or weaken validation."""
from copy import deepcopy
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.evening_script import repair_visual_metadata, repair_visual_plans, validate_new_visual_queries
from tools.tech_video_editor import repair_wikipedia_scene, validate_scenes
from tools.visual_subject_plan import VisualPlanError, allowed_visual_words


def test_evening_reprompts_invalid_device_without_mutating_scene(tmp_path):
    draft = {'scenes': [{'narration': 'Server racks contain servers for network storage.',
                         'visual_query': 'Android 12 smartphone'}]}
    original = deepcopy(draft)
    answers = iter(['Android 12 smartphone', 'Android 12 smartphone', 'server racks'])
    requests = []
    def writer(**kwargs):
        assert draft == original
        requests.append(json.loads(kwargs['user']))
        return {'visual_query': next(answers)}
    counts = {}
    with patch('tools.openrouter_client.generate_json', side_effect=writer):
        repair_visual_plans(draft, 'free:free', tmp_path, 1, counts)
    assert counts == {1: 1} and draft['scenes'][0]['visual_query'] == 'server racks'
    assert 'physical device is absent' in requests[1]['subject_defect']['reason']
    assert len(list((tmp_path / 'visual_diagnostics').rglob('*.json'))) == 3
    validate_new_visual_queries(draft)


def test_evening_fallback_uses_literal_words_and_still_validates(tmp_path):
    draft = {'scenes': [{'narration': 'Server racks contain servers for network storage.',
                         'visual_query': 'Android 12 smartphone'}]}
    with patch('tools.openrouter_client.generate_json', return_value={'visual_query': 'Android 12 smartphone'}):
        repair_visual_plans(draft, 'free:free', tmp_path, 0, {})
    validate_new_visual_queries(draft)
    assert 2 <= len(draft['scenes'][0]['visual_query'].split()) <= 3
    assert all(word in draft['scenes'][0]['narration'].lower() for word in draft['scenes'][0]['visual_query'].split())


def test_evening_fallback_does_not_invent_subject(tmp_path):
    narration = 'They were only there and then.'
    assert not allowed_visual_words(narration)
    draft = {'scenes': [{'narration': narration, 'visual_query': 'Android 12 smartphone'}]}
    error = VisualPlanError(1, 'Android 12 smartphone', ('smartphone',), 'scene narration', 'physical device is absent')
    with patch('tools.openrouter_client.generate_json', return_value={'visual_query': 'Android 12 smartphone'}):
        with pytest.raises(VisualPlanError):
            repair_visual_metadata(draft, error, 'free:free', tmp_path, 0)
    assert draft['scenes'][0]['visual_query'] == 'Android 12 smartphone'


def wikipedia_scene(anchor, narration):
    return {'headline': 'A visible subject', 'narration': narration,
            'visual_queries': [[f'{anchor} {variant}', [anchor]] for variant in ('close up', 'in use', 'real world')],
            'visual_note': f'Illustrative footage of {anchor}.',
            'visual_contract': {'must_show': f'A prominent recognizable {anchor}.', 'context': 'illustrative',
                                'reject': ['unrelated objects', 'synthetic or animated footage', 'still photographs']}}


def bad_wikipedia_plan():
    scenes = [wikipedia_scene('smartphone', 'Server equipment routes signals for a network.'),
              wikipedia_scene('camera', 'A camera records a physical image.'),
              wikipedia_scene('router', 'A router passes packets between networks.')]
    original = {'fact_notes': 'A server routes signals. A camera records images. A router passes packets.', 'scenes': deepcopy(scenes)}
    try:
        validate_scenes(scenes, original['fact_notes'], generated_plan=True, word_range=(1, 300))
    except VisualPlanError as exc:
        return scenes, original, exc
    raise AssertionError('Expected unsupported specific subject')


def metadata(scene):
    return {key: deepcopy(scene[key]) for key in ('visual_queries', 'visual_note', 'visual_contract')}


def test_generic_subject_is_recorded_but_unsupported_specific_subject_blocks():
    scenes = [wikipedia_scene('computer', 'A computer processes information.'),
              wikipedia_scene('camera', 'A camera records a physical image.'),
              wikipedia_scene('router', 'A router passes packets between networks.')]
    warnings = []
    validate_scenes(scenes, '', generated_plan=True, word_range=(1, 300), warnings=warnings)
    assert warnings == [{'scene': 1, 'check': 'generic_visual_subject', 'subject': 'computer'}]
    scenes[0] = wikipedia_scene('smartphone', 'A computer processes information.')
    with pytest.raises(VisualPlanError, match='choose a specific subject supported'):
        validate_scenes(scenes, '', generated_plan=True, word_range=(1, 300))


def test_wikipedia_repair_validates_copies_before_committing(tmp_path):
    scenes, original, defect = bad_wikipedia_plan()
    before = deepcopy(scenes)
    responses = iter([metadata(wikipedia_scene('tablet', scenes[0]['narration'])),
                      metadata(wikipedia_scene('server', scenes[0]['narration']))])
    calls = []
    def reviewer(**kwargs):
        assert scenes == before
        calls.append(json.loads(kwargs['user']))
        return next(responses)
    repair_wikipedia_scene(scenes, original, defect, tmp_path, 0, (1, 300), reviewer)
    assert len(calls) == 2 and calls[1]['subject_defect']['rejected_subject'] == 'tablet'
    assert scenes[0]['visual_queries'][0][1] == ['server']
    assert [x['narration'] for x in scenes] == [x['narration'] for x in before]
    validate_scenes(scenes, original['fact_notes'], generated_plan=True, word_range=(1, 300))


def test_wikipedia_fallback_uses_narration_anchor_after_three_failures(tmp_path):
    scenes, original, defect = bad_wikipedia_plan()
    bad = metadata(wikipedia_scene('tablet', scenes[0]['narration']))
    repair_wikipedia_scene(scenes, original, defect, tmp_path, 0, (1, 300), lambda **kwargs: deepcopy(bad))
    assert scenes[0]['visual_queries'][0][1] == ['server']
    validate_scenes(scenes, original['fact_notes'], generated_plan=True, word_range=(1, 300))


def test_wikipedia_fallback_avoids_another_scenes_primary_search(tmp_path):
    scenes, original, defect = bad_wikipedia_plan()
    scenes[1] = wikipedia_scene('server', 'A server and camera record signals.')
    scenes[1]['visual_queries'][0][0] = ' server close up '
    bad = metadata(wikipedia_scene('tablet', scenes[0]['narration']))
    repair_wikipedia_scene(scenes, original, defect, tmp_path, 0, (1, 300), lambda **kwargs: deepcopy(bad))
    assert scenes[0]['visual_queries'][0][0] != 'server close up'
    validate_scenes(scenes, original['fact_notes'], generated_plan=True, word_range=(1, 300))


def test_prepare_episode_continues_after_bounded_wikipedia_repair(tmp_path):
    from tools.tech_video_editor import prepare_episode
    from tools.wikipedia_origins import START, seed_for
    original, _ = seed_for(START)
    passages = [
        'A transistor does more than switch electrical signals. It is a fundamental building block of modern electronics, used to control signals and power in an electronic circuit.',
        'A transistor is made from semiconductor material. It usually has at least three terminals that connect it to a circuit. These terminals provide the connections through which the electrical signals and power flow.',
        'A voltage or current applied to one pair of terminals controls the current through another pair. This control lets the transistor switch or amplify a signal in an electronic circuit, using its semiconductor material.',
    ]
    scenes = [wikipedia_scene(anchor, narration) for anchor, narration in zip(('smartphone', 'semiconductor', 'circuit'), passages)]
    draft = {'scenes': scenes, '_review_model': 'writer/free'}
    bad = metadata(wikipedia_scene('tablet', passages[0]))
    good = metadata(wikipedia_scene('transistor', passages[0]))
    verdict = {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
               'filmable': True, 'adds_non_obvious_detail': True, 'issues': [], '_review_model': 'reviewer/free',
               'scene_evidence': [{'scene': i, 'fact_indices': [1]} for i in range(3)]}
    with patch('tools.openrouter_client.review_json', side_effect=[draft, bad, good, verdict]) as reviewer:
        episode, report = prepare_episode(original, tmp_path)
    assert reviewer.call_count == 4 and report['attempt'] == 1
    assert [scene['narration'] for scene in episode['scenes']] == passages
    assert episode['scenes'][0]['visual_queries'][0][1] == ['transistor']
    assert len(list((tmp_path / 'visual_diagnostics').rglob('visual_repair_1_1_2.json'))) == 1


def test_archived_calendar_checkpoint_when_available(tmp_path):
    path = os.getenv('CRONISPHERE_CALENDAR_DRAFT')
    if not path or not Path(path).is_file():
        pytest.skip('Checkpoint artifact 15221202859 unavailable or expired')
    draft = json.loads(Path(path).read_text())
    scene = draft['scenes'][3]
    before = scene['narration']
    error = VisualPlanError(4, scene.get('visual_query', ''), (), 'scene narration', 'visual query must contain 2–6 words')
    with patch('tools.openrouter_client.generate_json', side_effect=[{'visual_query': 'calendar'}, {'visual_query': 'calendar close up'}]):
        repair_visual_metadata(draft, error, 'free:free', tmp_path, 0)
    assert scene['narration'] == before
    validate_new_visual_queries(draft)

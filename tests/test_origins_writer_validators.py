from copy import deepcopy
import json
from unittest.mock import Mock, patch

import pytest

from tools.tech_video_editor import (complete_visual_contract, prepare_episode,
                                     require_prepared_episode, validate_scenes)
from tools.visual_subject_plan import VisualPlanError
from tools.wikipedia_origins import START, seed_for


def scene(anchor, narration=None):
    return {'headline': 'A visible subject', 'narration': narration or f'A {anchor} performs a useful task.',
            'visual_note': f'A real {anchor}.',
            'visual_queries': [[f'{anchor} {suffix}', [anchor]] for suffix in ('close up', 'in use', 'real world')],
            'visual_contract': {'must_show': f'A prominent recognizable {anchor}.', 'context': 'illustrative',
                                'reject': ['unrelated objects']}}


def scenes():
    return [scene('camera'), scene('transistor'), scene('circuit')]


@pytest.mark.parametrize('contract', [None, 'bad', {'context': 'documentary', 'must_show': 'A visible camera', 'reject': ['bad']},
    {'context': 'illustrative', 'must_show': '', 'reject': ['bad']},
    {'context': 'illustrative', 'must_show': 'short', 'reject': ['bad']},
    {'context': 'illustrative', 'must_show': 'A visible camera', 'reject': []},
    {'context': 'illustrative', 'must_show': 'A visible camera'}])
def test_malformed_contract_is_derived(contract):
    data = scenes()
    data[0]['visual_contract'] = contract
    assert complete_visual_contract(data) == [{'scene': 1, 'anchor': 'camera'}]
    assert data[0]['visual_contract']['must_show'] == 'A prominent recognizable camera.'
    validate_scenes(data, generated_plan=True, word_range=(1, 300))


def test_valid_contract_unchanged_and_valid_rejections_preserved():
    data = scenes()
    original = deepcopy(data)
    assert complete_visual_contract(data) == [] and data == original
    data[0]['visual_contract'] = {'context': 'documentary', 'must_show': 'A camera appears', 'reject': ['private location']}
    complete_visual_contract(data)
    assert data[0]['visual_contract']['reject'] == ['private location', 'unrelated objects', 'synthetic or animated footage', 'still photographs']


def test_sorted_anchor_and_no_shared_anchor():
    data = scenes()
    for query in data[0]['visual_queries']:
        query[1] = ['camera', 'lens']
    data[0]['visual_contract'] = None
    assert complete_visual_contract(data)[0]['anchor'] == 'camera'
    data = scenes()
    data[0]['visual_contract'] = None
    data[0]['visual_queries'][1][1] = ['lens']
    before = deepcopy(data)
    assert complete_visual_contract(data) == [] and data == before
    with pytest.raises(ValueError):
        validate_scenes(data, generated_plan=True, word_range=(1, 300))


@pytest.mark.parametrize('placeholder', ['insert camera here', 'show a specific subject', 'at least two camera angles'])
def test_existing_placeholder_and_montage_remain_rejected(placeholder):
    data = scenes()
    data[0]['visual_contract']['must_show'] = placeholder
    before = deepcopy(data)
    assert complete_visual_contract(data) == [] and data == before
    with pytest.raises(ValueError, match='placeholder|montage'):
        validate_scenes(data, generated_plan=True, word_range=(1, 300))


def test_soft_concrete_subject_warns_only_after_opt_in():
    data = scenes()
    data[0] = scene('router', 'A camera records a visible image.')
    with pytest.raises(VisualPlanError):
        validate_scenes(data, generated_plan=True, word_range=(1, 300))
    warnings = []
    validate_scenes(data, generated_plan=True, word_range=(1, 300), soft_subject=True, warnings=warnings)
    assert warnings == [{'scene': 1, 'check': 'unsupported_visual_subject', 'subject': 'router', 'tokens': ['router']}]
    warnings.clear()
    validate_scenes(data, generated_plan=False, word_range=(1, 300), soft_subject=True, warnings=warnings)
    assert warnings == []


@pytest.mark.parametrize('anchor', ['technology', 'computer'])
def test_soft_generic_subject_without_concrete_tokens_warns(anchor):
    data = scenes()
    data[0] = scene(anchor, 'A camera records a visible image.')
    warnings = []
    validate_scenes(data, generated_plan=True, word_range=(1, 300), soft_subject=True, warnings=warnings)
    assert warnings == [{'scene': 1, 'check': 'generic_visual_subject', 'subject': anchor}]


@pytest.mark.parametrize('anchor', ['data', 'text', 'router computer'])
def test_soft_generic_subject_with_concrete_tokens_still_raises(anchor):
    data = scenes()
    data[0] = scene(anchor, 'A camera records a visible image.')
    with pytest.raises(VisualPlanError):
        validate_scenes(data, generated_plan=True, word_range=(1, 300), soft_subject=True)


def writer_example(anchor='router'):
    original, _ = seed_for(START)
    paragraphs = [
        'A transistor does more than switch electrical signals. It is a fundamental building block of modern electronics, used to control signals and power in an electronic circuit.',
        'A transistor is made from semiconductor material. It usually has at least three terminals that connect it to a circuit. These terminals provide the connections through which the electrical signals and power flow.',
        'A voltage or current applied to one pair of terminals controls the current through another pair. This control lets the transistor switch or amplify a signal in an electronic circuit, using its semiconductor material.',
    ]
    draft = {'scenes': [scene(subject, text) for subject, text in zip((anchor, 'semiconductor', 'circuit'), paragraphs)],
             '_review_model': 'writer/free'}
    verdict = {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
        'filmable': True, 'adds_non_obvious_detail': True, 'issues': [], '_review_model': 'critic/free',
        'scene_evidence': [{'scene': i, 'fact_indices': [1]} for i in range(3)]}
    return original, draft, verdict


def test_prepare_warns_after_failed_repair_and_checkpoint_revalidates(tmp_path):
    original, draft, verdict = writer_example()
    defect = VisualPlanError(1, 'router', ('router',), 'scene narration', 'unsupported')
    with patch('tools.openrouter_client.review_json', side_effect=[draft, verdict]) as model, \
         patch('tools.tech_video_editor.repair_wikipedia_scene', side_effect=defect) as repair:
        episode, report = prepare_episode(original, tmp_path)
    assert model.call_count == 2 and repair.call_count == 1 and report['attempt'] == 1
    warnings = json.loads((tmp_path / 'visual_diagnostics/visual_subject_warnings.json').read_text())
    assert warnings[0]['check'] == 'unsupported_visual_subject' and warnings[0]['subject'] == 'router'
    require_prepared_episode(original, episode, report)
    assert report['visual_subject_repair_used'] is True
    with pytest.raises(VisualPlanError):
        require_prepared_episode(original, episode, {k: v for k, v in report.items() if k != 'visual_subject_repair_used'})


def test_prepare_fails_when_soft_validation_is_still_invalid(tmp_path):
    original, draft, verdict = writer_example()
    defect = VisualPlanError(1, 'router', ('router',), 'scene narration', 'unsupported')
    from tools import tech_video_editor as editor
    real = editor.validate_scenes
    def validating(*args, **kwargs):
        if kwargs.get('soft_subject'):
            raise defect
        return real(*args, **kwargs)
    with patch('tools.openrouter_client.review_json', return_value=draft), \
         patch('tools.tech_video_editor.repair_wikipedia_scene', side_effect=defect), \
         patch('tools.tech_video_editor.validate_scenes', side_effect=validating):
        with pytest.raises(RuntimeError, match='Scene visual metadata could not be repaired'):
            prepare_episode(original, tmp_path)


def test_prepare_derives_contract_without_second_draft(tmp_path):
    original, draft, verdict = writer_example('transistor')
    draft['scenes'][0]['visual_contract'] = None
    with patch('tools.openrouter_client.review_json', side_effect=[draft, verdict]) as model:
        episode, report = prepare_episode(original, tmp_path)
    assert model.call_count == 2 and report['attempt'] == 1
    assert episode['scenes'][0]['visual_contract']['must_show'] == 'A prominent recognizable transistor.'
    assert list((tmp_path / 'visual_diagnostics').rglob('contract_derived.json'))


def test_prepare_derives_string_contract_even_with_generic_anchor(tmp_path):
    original, draft, verdict = writer_example('computer')
    draft['scenes'][0]['visual_contract'] = 'malformed contract'
    with patch('tools.openrouter_client.review_json', side_effect=[draft, verdict]):
        episode, report = prepare_episode(original, tmp_path)
    assert report['attempt'] == 1
    assert episode['scenes'][0]['visual_contract']['must_show'] == 'A prominent recognizable computer.'

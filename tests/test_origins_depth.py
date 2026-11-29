from copy import deepcopy
import json
from unittest.mock import patch

import pytest

from tools.tech_video_editor import DepthMaterialMissing, InvalidEditorialReview, depth_detail_target, prepare_episode, require_depth_material, require_editor_verdict
from tools.wikipedia_origins import START, load_pool, seed_for


def episode(facts):
    return {'id': 'fixture', 'title': 'Technology', 'series': 'Tech Origins', 'fact_notes': facts,
            'scenes': [{'narration': facts} for _ in range(3)]}


@pytest.mark.parametrize('facts', [
    'The process takes 15 seconds to complete.',
    'The first prototype was built in 1978.',
    'It was designed by Alexander Graham Bell for telephone experiments.',
    'The device was built by Kodak for photography experiments.',
    'It uses less power because the smaller circuit reduces heat.',
])
def test_possible_depth_material_categories(facts):
    require_depth_material(episode(facts))


def test_shallow_source_warns_records_diagnostic_and_continues_to_editor(tmp_path, capsys):
    source = episode('A device is a tool. People can use this device for ordinary tasks.')
    source['source'] = {'url': 'https://example.org/source'}
    with patch('tools.openrouter_client.review_json', side_effect=RuntimeError('editor reached')) as reviewer:
        with pytest.raises(RuntimeError, match='editor reached'):
            prepare_episode(source, tmp_path)
    reviewer.assert_called_once()
    diagnostic = json.loads((tmp_path / 'editorial_depth_material.json').read_text())
    assert diagnostic['needs_deeper_source']
    assert diagnostic['missing_categories'] == ['number', 'date', 'named_entity', 'causal_tradeoff', 'mechanism']
    assert '::warning::' in capsys.readouterr().out


def test_full_locked_snapshot_is_checked_without_changing_writer_facts(tmp_path):
    source = episode('An ordinary device is a tool.')
    source['source_snapshot'] = {'text': 'An ordinary device is a tool. It converts a signal into a form a receiver can use.'}
    source['source'] = {'url': 'https://example.org/source'}
    result = require_depth_material(source)
    assert result['source'] == 'source_snapshot.text'
    assert result['categories']['mechanism'] is True
    assert result['missing_categories'] == ['number', 'date', 'named_entity', 'causal_tradeoff']
    assert source['fact_notes'] == 'An ordinary device is a tool.'
    with patch('tools.openrouter_client.review_json', side_effect=RuntimeError('editor reached')) as writer:
        with pytest.raises(RuntimeError, match='editor reached'):
            prepare_episode(source, tmp_path)
    request = json.loads(writer.call_args.kwargs['user'])
    assert 'It converts a signal' not in request['reviewed_facts']
    assert json.loads((tmp_path / 'editorial_depth_material.json').read_text())['source'] == 'source_snapshot.text'


@pytest.mark.parametrize('facts,category', [
    ('The output is 40 GHz.', 'number'),
    ('The signal spans 12 MHz.', 'number'),
    ('The beam measures 550 nm.', 'number'),
    ('The noise is 40 dB.', 'number'),
    ('The source emits 1000 lumens.', 'number'),
    ('The cable is 30 kilometres long.', 'number'),
    ('This design appeared in the early 1960s.', 'date'),
    ('It was invented for a familiar purpose.', 'date'),
    ('The process converts one form into another.', 'mechanism'),
    ('The two designs differ, whereas the second is simpler.', 'mechanism'),
    ('It works by rotating an internal part.', 'mechanism'),
])
def test_additional_depth_cues(facts, category):
    result = require_depth_material(episode(facts))
    assert result['categories'][category] is True


def test_shallow_seed_is_logged_without_reassigning_or_mutating_pool(tmp_path, capsys):
    story = deepcopy(load_pool()[0])
    story['summary'] = ('A device is a physical tool that people use for ordinary tasks and common activities. '
                        'The device has a general purpose and is a familiar example of a useful tool.')
    path = tmp_path / 'pool.json'; path.write_text(json.dumps({'stories': [story]}))
    before = path.read_bytes()
    selected, _ = seed_for(START, path=path)
    assert selected['id'] == story['id'] and 'needs_deeper_source' not in selected
    assert 'needs_deeper_source' in capsys.readouterr().out
    assert path.read_bytes() == before


def test_depth_verdict_is_required_and_shallow_verdict_rejects():
    source = episode('The process takes 15 seconds to complete.')
    verdict = {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
               'filmable': True, 'issues': [], '_review_model': 'reviewer/free',
               'scene_evidence': [{'scene': i, 'fact_indices': [1]} for i in range(3)]}
    with pytest.raises(InvalidEditorialReview, match='explicit flags'):
        require_editor_verdict(verdict, source)
    verdict['adds_non_obvious_detail'] = True
    require_editor_verdict(verdict, source)
    verdict.update(adds_non_obvious_detail=False, issues=[{'scene': 0, 'field': 'narration',
        'quote': source['fact_notes'], 'defect': 'This merely repeats the shallow definition.'}])
    with pytest.raises(ValueError, match='Editorial review rejected'):
        require_editor_verdict(verdict, source)


def test_depth_target_scales_with_estimated_length():
    assert depth_detail_target(59.9) == 1
    assert depth_detail_target(60) == 2
    assert depth_detail_target(65) == 2

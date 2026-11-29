"""Replay source-reviewed footage metadata from the failed mobile-phone run."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.tech_history_branding import require_video_sequence
from tools.tech_video_query_plan import provenance, query_plan, validate_provenance


@pytest.fixture
def archived():
    path = Path(__file__).parent / 'fixtures/origins_45536930115/video_provenance.json'
    return json.loads(path.read_text())


@pytest.mark.parametrize('anchors,expected', [
    (['airpods pro', 'pro'], 'airpods pro'),
    (['gift card', 'card'], 'gift card'),
])
def test_broadening_uses_the_most_specific_common_subject(anchors, expected):
    plans = [[query, list(anchors)] for query in ('first shot', 'second shot', 'third shot')]
    extra = [q for q, _, broad in query_plan(plans) if broad]
    assert extra == [f'{expected} close up', f'{expected} in use', f'{expected} real world']
    reversed_plans = [[q, list(reversed(a))] for q, a in plans]
    assert query_plan(reversed_plans)[3:] == query_plan(plans)[3:]


def test_single_query_broadens_full_phrase_and_keeps_original_review_anchors():
    plan = [('DDR5 memory modules', ('ddr', 'memory', 'modules'))]
    expanded = query_plan(plan)
    assert expanded[1:] == [(f'DDR5 memory modules {suffix}', plan[0][1], True)
                            for suffix in ('close up', 'in use', 'real world')]
    assert [q for q, _, _ in query_plan([(plan[0][0], tuple(reversed(plan[0][1])))])] == [q for q, _, _ in expanded]
    # Old "modules close up" checkpoint provenance is no longer valid; search again.
    scene = {'visual_queries': plan, 'narration': 'DDR5 memory modules.'}
    assert not validate_provenance({'stock_query': 'modules close up',
                                    'query_provenance': {'version': 1, 'timing': {}},
                                    'visual_review': {}}, scene, 0)


def test_broadening_respects_word_limit_and_single_word_primary():
    phrase = ' '.join(f'word{i}' for i in range(11))
    assert query_plan([(phrase, ('word',))]) == [(phrase, ('word',), False)]
    assert query_plan([('laptop', ('laptop',))])[1:] == [
        (f'laptop {suffix}', ('laptop',), True) for suffix in ('close up', 'in use', 'real world')]


def test_broadening_requires_shared_subject_and_deduplicates_existing_queries():
    no_common = [['one shot', ['first']], ['two shot', ['second']], ['three shot', ['third']]]
    assert len(query_plan(no_common)) == 3
    plans = [['gift card close up', ['gift card', 'card']], ['gift card display', ['card', 'gift card']]]
    assert [q for q, _, broad in query_plan(plans) if broad] == ['gift card in use', 'gift card real world']
    tied = [['first shot', ['beta card', 'alfa card']], ['second shot', ['alfa card', 'beta card']]]
    assert query_plan(tied)[2][0] == 'alfa card close up'


def test_old_single_word_broadened_checkpoint_is_rejected():
    # Old checkpoint approvals for the shorter query must trigger fresh search,
    # not be silently rebound to a different subject or accepted as provenance.
    scene = {'visual_queries': [['airpods view', ['airpods pro', 'pro']],
                                 ['airpods case', ['pro', 'airpods pro']]], 'narration': 'AirPods Pro.'}
    with pytest.raises(ValueError, match='outside the approved'):
        provenance(scene, 0, 'pro close up', {'scene': 0})
    assert not validate_provenance({'stock_query': 'pro close up',
                                    'query_provenance': {'version': 1, 'timing': {}},
                                    'visual_review': {}}, scene, 0)


def test_original_query_accepted_without_new_provenance(archived):
    scenes = archived['scenes']
    records = archived['records'][1:]
    for index, record in enumerate(records):
        record['scene'] = index
    require_video_sequence({'scene_visuals': records}, scenes[1:])


def test_broadened_query_requires_matching_reviewed_scene_and_subject(archived):
    scenes, records = archived['scenes'], archived['records']
    with pytest.raises(ValueError, match='reviewed video'):
        require_video_sequence({'scene_visuals': records}, scenes)
    reviewed = records[0]['visual_review']
    timed_scene = {**scenes[0], **archived['timing'][0]}
    records[0]['query_provenance'] = provenance(timed_scene, 0, records[0]['stock_query'], reviewed)
    with patch('tools.tech_video_editor.policy_digest', return_value=reviewed['policy_sha256']):
        require_video_sequence({'scene_visuals': records}, scenes)
        for field, value in [('stock_query', 'airplane close up')]:
            bad = deepcopy(records)
            bad[0][field] = value
            with pytest.raises(ValueError):
                require_video_sequence({'scene_visuals': bad}, scenes)
        bad = deepcopy(records)
        bad[0]['query_provenance']['anchors'] = ['airplane']
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
        changed = deepcopy(scenes)
        changed[0]['narration'] += ' Changed.'
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': records}, changed)
        bad = deepcopy(records)
        bad[0]['visual_review']['scene_sha256'] = 'stale'
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
        bad = deepcopy(records)
        bad[0]['visual_review']['media_sha256'] = 'changed-media'
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
        bad = deepcopy(records)
        bad[0]['visual_review']['verdict']['subject_visible'] = False
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)

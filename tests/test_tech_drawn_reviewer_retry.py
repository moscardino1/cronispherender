from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from tests.test_tech_drawn_concept import inputs, source
from tools.tech_drawn_concept import author_concept


def test_rejected_plan_gets_one_writer_retry_and_keeps_only_bounded_diagnostics(inputs, monkeypatch, capsys):
    topic, sources, plan, approved = inputs
    sources[0] = source(sources[0]['url'], sources[0]['text'] + ' PRIVATE_TEST_SOURCE_MARKER')
    monkeypatch.setenv('TEST_PRIVATE_KEY', 'PRIVATE_TEST_ENV_MARKER')
    revised = {**plan, 'title': 'How key changes scramble messages.'}
    issues = ['\n   ' + 'A' * 400] + ['Issue'] * 8
    rejected = {**approved, 'supported': False, 'issues': issues}
    writer = Mock(side_effect=[{**plan, '_review_model': 'first:free'}, {**revised, '_model': 'second:free'}])
    reviewer = Mock(side_effect=[rejected, approved])

    result = author_concept(topic, sources, writer=writer, reviewer=reviewer)

    assert result['plan'] == revised
    assert result['model'] == 'second:free'
    assert result['writer_retry'] == {'attempted': True, 'failed_flags': ['supported'], 'issue_count': 9}
    assert writer.call_count == reviewer.call_count == 2
    payload = json.loads(writer.call_args.kwargs['user'])
    assert payload['previous_plan'] == plan
    assert payload['failed_flags'] == ['supported']
    assert payload['review_issues'] == ['A' * 300] + ['Issue'] * 7
    assert reviewer.call_args.kwargs['exclude_models'] == ['second:free', 'second']
    assert json.loads(reviewer.call_args.kwargs['user'])['plan'] == revised
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == ('Reviewer verdict: model=reviewer:free supported=false answers_question=true '
                        'illustration_relevant=true title_supported=true issues=9 attempt=0')
    assert lines[1] == 'Reviewer issue 1: ' + 'A' * 300
    assert len(lines) == 9
    assert 'PRIVATE_TEST_' not in '\n'.join(lines)


def test_two_review_rejections_stop_after_one_writer_retry(inputs, capsys):
    topic, sources, plan, approved = inputs
    writer = Mock(return_value={**plan, '_model': 'writer:free'})
    reviewer = Mock(return_value={**approved, 'title_supported': False})
    with pytest.raises(ValueError, match='^Source-support review rejected the authored episode after one writer retry$'):
        author_concept(topic, sources, writer=writer, reviewer=reviewer)
    assert writer.call_count == reviewer.call_count == 2
    assert capsys.readouterr().out.count('Reviewer verdict:') == 2


@pytest.mark.parametrize(('outcome', 'message'), [
    ('same_model', 'Independent reviewer identity missing or matches the writer'),
    ('invalid_plan', 'Authored plan title or question is invalid'),
    ('missing_model', 'Writer model identity unavailable; cannot require independent review'),
])
def test_review_retry_revalidates_the_plan_and_writer_identity(inputs, outcome, message):
    topic, sources, plan, approved = inputs
    revised = {**plan, '_model': 'second:free'}
    if outcome == 'invalid_plan':
        revised['title'] = ''
    if outcome == 'missing_model':
        revised.pop('_model')
    writer = Mock(side_effect=[{**plan, '_model': 'first:free'}, revised])
    reviewer = Mock(side_effect=[{**approved, 'issues': ['Fix the title.']},
                                 {**approved, '_review_model': 'groq/second'}])
    with pytest.raises(ValueError, match=message):
        author_concept(topic, sources, writer=writer, reviewer=reviewer)
    assert writer.call_count == 2
    assert reviewer.call_count == (2 if outcome == 'same_model' else 1)


@pytest.mark.parametrize(('verdict', 'diagnostic'), [
    ([], 'Reviewer verdict: not an object (list)'),
    ({'issues': [], 'supported': 'false'}, 'supported=missing answers_question=missing'),
])
def test_malformed_verdict_gets_diagnostics_without_writer_retry(inputs, capsys, verdict, diagnostic):
    topic, sources, plan, _ = inputs
    writer = Mock(return_value={**plan, '_model': 'writer:free'})
    reviewer = Mock(return_value=verdict)
    with pytest.raises(ValueError, match='^Source-support review rejected the authored episode$'):
        author_concept(topic, sources, writer=writer, reviewer=reviewer)
    writer.assert_called_once()
    reviewer.assert_called_once()
    assert diagnostic in capsys.readouterr().out


def test_scoped_hook_and_source_passage_repairs_keep_separate_budgets(inputs):
    topic, sources, plan, approved = inputs
    initial = deepcopy(plan)
    opening = plan['scenes'][0]['narration']
    initial['scenes'][0]['narration'] = opening.replace('?', '.')
    missing_support = deepcopy(approved)
    missing_support['scene_support'].pop()
    rejected = {**approved, 'supported': False}
    writer = Mock(side_effect=[{**initial, '_model': 'original:free'},
                               {'narration': opening, '_model': 'hook:free'},
                               {**plan, '_model': 'revised:free'}])
    reviewer = Mock(side_effect=[missing_support, rejected, missing_support, approved])

    result = author_concept(topic, sources, writer=writer, reviewer=reviewer)

    assert writer.call_count == 3 and reviewer.call_count == 4
    requests = [json.loads(call.kwargs['user']) for call in reviewer.call_args_list]
    assert 'correction' not in requests[0]
    assert requests[1]['correction'] == [{'scene': 6, 'reason': 'bad_shape'}]
    assert not {'correction', 'instruction'} & requests[2].keys()
    assert requests[3]['correction'] == requests[1]['correction']
    assert reviewer.call_args.kwargs['exclude_models'] == ['original:free', 'original', 'revised:free', 'revised']
    assert result['review_verdicts']['repair']['failed_scenes'] == [6]
    assert result['writer_retry']['failed_flags'] == ['supported']

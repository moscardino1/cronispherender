from copy import deepcopy
from datetime import date
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from tools.tech_video_editor import InvalidEditorialReview, numbered_fact_sentences, require_editor_verdict


@pytest.fixture
def source():
    return {'title': 'Gyroscope', 'series': 'Tech Origins',
            'fact_notes': 'A gyroscope (from Greek γῦρος, meaning circle) measures orientation. It uses a rotating wheel.',
            'scenes': [{'narration': 'Its spinning wheel resists changes in orientation.'},
                       {'narration': 'The axis can point in a fixed direction.'},
                       {'narration': 'This property can help navigation.'}]}


def approval():
    return {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
            'filmable': True, 'adds_non_obvious_detail': True, '_review_model': 'reviewer/free', 'issues': [],
            'scene_evidence': [{'scene': 0, 'fact_indices': [1, 2]},
                               {'scene': 1, 'fact_indices': [3]}, {'scene': 2, 'fact_indices': [4]}]}


def test_sentence_list_keeps_parenthetical_and_approves_indices(source):
    sentences = numbered_fact_sentences(source)
    assert sentences[0] == 'A gyroscope (from Greek γῦρος, meaning circle) measures orientation.'
    assert sentences[1] == 'It uses a rotating wheel.'
    assert len(sentences) == 5
    require_editor_verdict(approval(), source)
    old = approval(); old['scene_evidence'][0] = {'scene': 0, 'quotes': [sentences[0]]}
    with pytest.raises(InvalidEditorialReview, match='numbered fact sentences'):
        require_editor_verdict(old, source)


@pytest.mark.parametrize('indices', [[], ['1'], [0], [6], [True], None])
def test_bad_evidence_indices_fail(source, indices):
    verdict = approval(); verdict['scene_evidence'][0]['fact_indices'] = indices
    with pytest.raises(InvalidEditorialReview, match='numbered fact sentences'):
        require_editor_verdict(verdict, source)


def test_missing_scene_fails(source):
    verdict = approval(); verdict['scene_evidence'].pop()
    with pytest.raises(InvalidEditorialReview, match='every scene'):
        require_editor_verdict(verdict, source)


def test_unlisted_issue_field_remains_invalid(source):
    verdict = approval()
    verdict.update(filmable=False, issues=[{'scene': 0, 'field': 'visual_queries',
        'quote': 'an unsupported search phrase', 'defect': 'The proposed search is not suitable.'}])
    with pytest.raises(InvalidEditorialReview, match='absent'):
        require_editor_verdict(verdict, source)


def test_archived_gyroscope_approval_migrates_to_fact_indices():
    from tools.tech_history import load_catalog, select_episode
    original, _ = select_episode(date(2026, 11, 27), load_catalog())
    assert original['id'] == 'wikipedia-44125'
    path = Path(__file__).parent / 'fixtures/origins_46093906343_verdict_1.json'
    archived = json.loads(path.read_text())
    assert '...' in archived['scene_evidence'][0]['quotes'][0]
    archived['adds_non_obvious_detail'] = True  # Only a stubbed new reviewer can supply the new flag.
    with pytest.raises(InvalidEditorialReview, match='numbered fact sentences'):
        require_editor_verdict(archived, original)
    indexed = deepcopy(archived)
    indexed['scene_evidence'] = [{'scene': 0, 'fact_indices': [1, 2]},
                                 {'scene': 1, 'fact_indices': [3]},
                                 {'scene': 2, 'fact_indices': [4]}]
    require_editor_verdict(indexed, original)


def test_stale_render_policy_never_reaches_publication():
    from tools import run_tech_history_job as runner
    from tools.tech_history import catalog_sha256
    from tools.tech_history_artifact import ARTIFACT_VERSION
    stale = {'artifact_upload': ARTIFACT_VERSION, 'past_episode_recovery': 1,
             'catalog_sha256': catalog_sha256(), 'video_policy_sha256': 'stale-policy'}
    with patch.object(runner.requests, 'get', return_value=Mock(status_code=200, json=Mock(return_value=stale))), \
         patch.object(runner.time, 'sleep'):
        with pytest.raises(RuntimeError, match='no publication attempted'):
            runner.wait_for_deployment('https://example.org', {}, recovery=True)


@pytest.mark.parametrize('field,text,kwargs', [
    ('proposed_why_it_matters', 'This changes how devices navigate.', {'share_reason': 'This changes how devices navigate.'}),
    ('proposed_cover_title', 'The gyroscope changed navigation.', {'cover_title': 'The gyroscope changed navigation.'}),
])
def test_title_and_caption_issues_are_actionable_only_with_exact_quote(source, field, text, kwargs):
    verdict = approval(); verdict.update(supported=False, issues=[{'scene': 0, 'field': field,
        'quote': text, 'defect': 'This specific assertion is not in the source.'}])
    with pytest.raises(ValueError, match='Editorial review rejected') as exc:
        require_editor_verdict(verdict, source, **kwargs)
    assert not isinstance(exc.value, InvalidEditorialReview)
    bad = deepcopy(verdict); bad['issues'][0]['quote'] = 'This quotation does not actually appear.'
    with pytest.raises(InvalidEditorialReview, match='absent'):
        require_editor_verdict(bad, source, **kwargs)

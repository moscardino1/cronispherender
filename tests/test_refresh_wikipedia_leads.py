from copy import deepcopy
from unittest.mock import Mock

import pytest

from scripts.refresh_wikipedia_leads import compatible_expansion, fetch_pinned_lead, refresh


def test_fetch_uses_exact_pinned_revision_and_lead_section():
    session = Mock()
    session.get.return_value.json.return_value = {'parse': {'revid': 123, 'text':
        '<div><p>A source sentence. Another source sentence.</p><p>A longer detail.</p></div>'}}
    lead = fetch_pinned_lead(session, 123)
    assert lead == 'A source sentence. Another source sentence. A longer detail.'
    params = session.get.call_args.kwargs['params']
    assert params['action'] == 'parse' and params['oldid'] == 123 and params['section'] == 0
    session.get.return_value.json.return_value['parse']['revid'] = 124
    with pytest.raises(ValueError, match='requested revision'):
        fetch_pinned_lead(session, 123)


def test_only_superset_summary_updates_and_preserves_source():
    story = {'id': 'fixture', 'summary': 'A source sentence. Another source sentence.',
             'source': {'revision_id': 123, 'license_url': 'https://example.org/license'}}
    assert compatible_expansion(story, story['summary'] + ' A further detail.')
    assert not compatible_expansion(story, 'A source sentence. Some rewritten detail.')
    data = {'stories': [story]}; original = deepcopy(data)
    session = Mock()
    session.get.return_value.json.return_value = {'parse': {'revid': 123, 'text':
        '<p>A source sentence. Another source sentence. A further detail.</p>'}}
    result, changed, skipped = refresh(data, session, sleep=lambda _: None)
    assert changed == ['fixture'] and not skipped
    assert result['stories'][0]['source'] == original['stories'][0]['source']
    assert data == original

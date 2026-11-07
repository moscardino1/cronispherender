import json
from unittest.mock import Mock

import pytest
import requests

from tools import wikipedia_tech_stories as collector


def response_for(params):
    pages, redirects = [], []
    for title in params['titles'].split('|'):
        number = int(title.split()[-1])
        if number == 0:
            continue  # A missing page.
        if number == 1:
            redirects.append({'from': title, 'to': 'Topic 2'})
            continue  # Duplicate canonical page in same batch.
        pages.append({'title': title, 'pageid': number, 'pageprops': {'disambiguation': ''} if number == 3 else {},
                      'revisions': [{'revid': 1000 + number, 'timestamp': '2026-01-01T00:00:00Z'}],
                      'extract': ('This technology is an important practical invention with a clear history. '
                                  'Engineers developed the system to help people solve a real technical problem.')})
    return {'query': {'pages': pages, 'redirects': redirects}}


def response(data=None, status=200, headers=None):
    value = Mock(status_code=status, headers=headers or {})
    value.json.return_value = data
    value.raise_for_status = Mock()
    return value


def config(n=230):
    return {'groups': [{'category': 'Hardware', 'titles': [f'Topic {i}' for i in range(0, n, 2)]},
                       {'category': 'Software', 'titles': [f'Topic {i}' for i in range(1, n, 2)]}]}


def test_collects_200_unique_attributed_stories_and_skips_bad_pages(tmp_path):
    session = Mock()
    session.get.side_effect = lambda url, params, timeout: response(response_for(params))
    target = tmp_path / 'stories.json'
    result = collector.collect(config(), 200, target, session, sleep=lambda seconds: None)
    assert len(result['stories']) == 200
    assert len({story['id'] for story in result['stories']}) == 200
    assert {x['category'] for x in result['stories']} == {'Hardware', 'Software'}
    assert all(x['summary_kind'] == 'wikipedia_lead_excerpt' and x['summary'] for x in result['stories'])
    assert all(x['source']['permanent_url'].startswith('https://en.wikipedia.org/w/index.php?oldid=')
               and x['source']['license_url'] == collector.LICENSE_URL for x in result['stories'])
    assert any(x['reason'] == 'disambiguation or list' for x in result['rejected'])
    assert json.loads(target.read_text())['stories'] == result['stories']
    assert not target.with_name(target.name + '.partial').exists()
    assert all(len(call.kwargs['params']['titles'].split('|')) <= 20 for call in session.get.call_args_list)


def test_retry_is_bounded_and_honors_wikipedia_backoff():
    session = Mock()
    session.get.side_effect = [response(status=503, headers={'Retry-After': '3'}), response({'query': {'pages': []}})]
    sleeps = []
    assert collector.fetch_batch(session, [{'topic': 'Transistor'}], sleep=sleeps.append) == {'pages': []}
    assert sleeps == [3] and session.get.call_count == 2
    session.get.reset_mock()
    session.get.side_effect = [response(status=429, headers={'Retry-After': '120'})]
    with pytest.raises(RuntimeError, match='retry later with --resume'):
        collector.fetch_batch(session, [{'topic': 'Transistor'}], sleep=sleeps.append)
    assert session.get.call_count == 1 and sleeps == [3]
    session.get.side_effect = requests.Timeout('unavailable')
    session.get.reset_mock()
    with pytest.raises(RuntimeError, match='bounded retries'):
        collector.fetch_batch(session, [{'topic': 'Transistor'}], sleep=lambda seconds: None)
    assert session.get.call_count == 4


def test_resume_preserves_completed_batches_and_never_overwrites_good_output(tmp_path):
    target = tmp_path / 'stories.json'
    target.write_text('{"existing": true}')
    session = Mock()
    session.get.side_effect = [response(response_for({'titles': '|'.join(f'Topic {i}' for i in range(20))})),
                               requests.Timeout('offline'), requests.Timeout('offline'),
                               requests.Timeout('offline'), requests.Timeout('offline')]
    with pytest.raises(RuntimeError, match='bounded retries'):
        collector.collect(config(80), 25, target, session, sleep=lambda seconds: None)
    assert json.loads(target.read_text()) == {'existing': True}
    partial = target.with_name(target.name + '.partial')
    saved = json.loads(partial.read_text())
    assert saved['next_offset'] == 20 and len(saved['stories']) > 0
    session.get.side_effect = lambda url, params, timeout: response(response_for(params))
    result = collector.collect(config(80), 25, target, session, resume=True, sleep=lambda seconds: None)
    assert len(result['stories']) == 25
    assert session.get.call_args_list[-1].kwargs['params']['titles'].startswith('Topic 20|')
    assert not partial.exists()


def test_completed_partial_is_promoted_after_interruption(tmp_path):
    target = tmp_path / 'stories.json'
    session = Mock()
    session.get.side_effect = lambda url, params, timeout: response(response_for(params))
    result = collector.collect(config(40), 5, target, session, sleep=lambda seconds: None)
    target.rename(target.with_name(target.name + '.partial'))
    session.get.reset_mock()
    assert collector.collect(config(40), 5, target, session, resume=True)['stories'] == result['stories']
    session.get.assert_not_called()


def test_checked_in_pool_contains_200_unique_attributed_real_page_revisions():
    data = json.loads(collector.OUTPUT.read_text())
    assert data['requested'] == len(data['stories']) == 200
    assert len({story['id'] for story in data['stories']}) == 200
    assert len({story['source']['url'] for story in data['stories']}) == 200
    assert len({story['category'] for story in data['stories']}) >= 10
    for story in data['stories']:
        source = story['source']
        assert source['url'].startswith('https://en.wikipedia.org/wiki/')
        assert source['permanent_url'].endswith(str(source['revision_id']))
        assert source['license_url'] == collector.LICENSE_URL and source['attribution']
        assert source['revision_timestamp'] and len(story['summary'].split()) >= 20

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from html import escape
import json
from unittest.mock import Mock
from urllib.parse import urlparse

import pytest

from tools import daily_news_sources as news, evening_sources

NOW = datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc)
DAY = '2026-12-02'


def feeds():
    return json.loads(news.CONFIG.read_text())['feeds']


def source(newsroom='Wired', host='www.wired.com', author='Reporter', text=None):
    return {'title': 'Anthropic encryption AI research', 'url': f'https://{host}/story', 'newsroom': newsroom,
            'publisher': newsroom, 'author': author, 'published_at': (NOW - timedelta(hours=2)).isoformat(),
            'edition': 'daily_news', 'text': text if text is not None else 'AI encryption research. ' * 60}


def test_feed_config_hosts_and_news_only_scope():
    configured = feeds()
    assert len({f['newsroom'] for f in configured}) == len(configured)
    for feed in configured:
        assert urlparse(feed['url']).scheme == 'https' and feed['host'] in evening_sources.HOSTS
    assert {f['newsroom'] for f in configured if f.get('editions') == ['daily_news']} == {'Wired', 'The Guardian'}
    assert all('editions' not in f for f in configured if f['newsroom'] not in {'Wired', 'The Guardian'})


def test_attributed_full_wired_report_passes_but_author_and_body_remain_required():
    item = source()
    assert news.validate_report(item, DAY, now=NOW) == item
    for bad in (source(author=''), source(text='AI short')):
        with pytest.raises(ValueError, match='attributed full-text'):
            news.validate_report(bad, DAY, now=NOW)


def test_guardian_ars_pair_still_needs_independent_headline_subject():
    ars = source('Ars Technica', 'arstechnica.com')
    guardian = source('The Guardian', 'www.theguardian.com')
    ars['title'] = "Anthropic encryption paper details post-quantum research"
    guardian['title'] = "Anthropic announced AI had cracked encryption: what the research means"
    assert {s['newsroom'] for s in news.select_reports([ars, guardian])} == {'Ars Technica', 'The Guardian'}
    with pytest.raises(RuntimeError, match='two independent current full-text'):
        news.select_reports([ars])


def rss(entries):
    items = []
    for item in entries:
        items.append('<item><title>{}</title><link>{}</link><pubDate>{}</pubDate><dc:creator>{}</dc:creator></item>'.format(
            escape(item['title']), escape(item['url']), format_datetime(item['published']), escape(item.get('author', ''))))
    return ('<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<channel><title>Feed</title>' + ''.join(items) + '</channel></rss>').encode()


def fake_sources(monkeypatch, entries_by_host):
    calls = []
    def read(url):
        calls.append(url)
        feed = next((f for f in feeds() if f['url'] == url), None)
        if feed:
            return rss(entries_by_host.get(feed['host'], []))
        return ('<article><p>' + 'AI encryption research. ' * 60 + '</p></article>').encode()
    monkeypatch.setattr(news, 'read_public', read)
    return calls


def entry(host, ident='story', age=2, author='Reporter', title='Anthropic encryption AI research'):
    return {'title': title, 'url': f'https://{host}/{ident}', 'published': NOW - timedelta(hours=age), 'author': author}


@pytest.mark.parametrize('edition', ['tech_files', 'tech_backup', 'daily_news'])
def test_feed_collection_respects_edition_and_reaches_pair(monkeypatch, edition):
    records = {'arstechnica.com': [entry('arstechnica.com')], 'www.theverge.com': [entry('www.theverge.com')],
               'www.wired.com': [entry('www.wired.com')], 'www.theguardian.com': [entry('www.theguardian.com')]}
    calls = fake_sources(monkeypatch, records)
    selector = Mock(wraps=news.select_reports)
    monkeypatch.setattr(news, 'select_reports', selector)
    selected = news.collect_fresh_reports(DAY, edition, now=NOW)
    assert len(selected) == 2
    requested = set(calls)
    new_feeds = {f['url'] for f in feeds() if f['newsroom'] in {'Wired', 'The Guardian'}}
    assert bool(requested & new_feeds) is (edition == 'daily_news')
    if edition == 'daily_news':
        assert new_feeds <= requested
        assert 'Wired' in {item['newsroom'] for item in selector.call_args.args[0]}


def test_read_public_host_allowlist(monkeypatch):
    response = Mock(is_redirect=False, iter_content=Mock(return_value=[b'public']))
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    request = Mock(return_value=response)
    monkeypatch.setattr(evening_sources.requests, 'get', request)
    for host in ('www.wired.com', 'www.theguardian.com'):
        assert evening_sources.read_public(f'https://{host}/story') == b'public'
    with pytest.raises(ValueError, match='Unapproved source URL'):
        evening_sources.read_public('https://www.bbc.com/story')
    assert request.call_count == 2

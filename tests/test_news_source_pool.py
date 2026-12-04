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
    assert {f['newsroom'] for f in configured if f.get('editions') == ['daily_news']} == {'Wired', 'The Guardian', 'CNBC'}
    assert all('editions' not in f for f in configured if f['newsroom'] not in {'Wired', 'The Guardian', 'CNBC'})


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


def collected(monkeypatch, entries_by_host, *, day=DAY, now=NOW, edition='daily_news'):
    fake_sources(monkeypatch, entries_by_host)
    captured = []
    monkeypatch.setattr(news, 'select_reports', lambda candidates, **kwargs: captured.extend(candidates) or candidates)
    news.collect_fresh_reports(day, edition, now=now)
    return captured


def test_weekday_old_news_requires_three_owners_and_sets_flag(monkeypatch):
    hosts = ['arstechnica.com', 'www.theverge.com', 'www.wired.com']
    records = {host: [entry(host, age=30)] for host in hosts}
    items = collected(monkeypatch, records)
    assert len(items) == 3 and all(item.get('breaking_window') is True for item in items)
    assert news.validate_report(items[0], DAY, now=NOW) == items[0]


def test_weekday_old_news_with_two_owners_is_dropped(monkeypatch):
    hosts = ['arstechnica.com', 'www.theverge.com']
    assert collected(monkeypatch, {host: [entry(host, age=30)] for host in hosts}) == []


def test_fifty_hour_old_news_is_dropped_even_with_five_owners(monkeypatch):
    hosts = ['arstechnica.com', 'www.theverge.com', 'www.wired.com', 'www.theguardian.com', 'www.zdnet.com']
    assert collected(monkeypatch, {host: [entry(host, age=50)] for host in hosts}) == []


def test_duplicate_engadget_owner_counts_only_once(monkeypatch):
    records = {'arstechnica.com': [entry('arstechnica.com', age=30)],
               'www.engadget.com': [entry('www.engadget.com', 'first', age=30), entry('www.engadget.com', 'second', age=30)]}
    assert collected(monkeypatch, records) == []


def test_young_and_weekend_news_remain_unflagged(monkeypatch):
    hosts = ['arstechnica.com', 'www.theverge.com']
    young = collected(monkeypatch, {host: [entry(host, age=24)] for host in hosts})
    assert len(young) == 2 and all('breaking_window' not in item for item in young)
    weekend = datetime(2026, 12, 6, 16, tzinfo=timezone.utc)
    records = {host: [{**entry(host, age=30), 'published': weekend - timedelta(hours=30)}] for host in hosts}
    older = collected(monkeypatch, records, day='2026-12-06', now=weekend)
    assert len(older) == 2 and all('breaking_window' not in item for item in older)


def test_breaking_flag_only_changes_weekday_news_window():
    old = {**source(), 'published_at': (NOW - timedelta(hours=30)).isoformat()}
    with pytest.raises(ValueError, match='stale'):
        news.validate_report(old, DAY, now=NOW)
    assert news.validate_report({**old, 'breaking_window': True}, DAY, now=NOW)
    tech = {**old, 'edition': 'tech_files', 'breaking_window': True}
    assert news.validate_report(tech, DAY, now=NOW)  # Existing 48-hour Tech Files window.
    too_old = {**tech, 'published_at': (NOW - timedelta(hours=50)).isoformat()}
    with pytest.raises(ValueError, match='stale'):
        news.validate_report(too_old, DAY, now=NOW)


def test_shared_window_behavior_across_news_and_explainer_editions(monkeypatch):
    hosts = ['arstechnica.com', 'www.theverge.com', 'www.wired.com']
    three = collected(monkeypatch, {host: [entry(host, age=30)] for host in hosts})
    assert len(three) == 3 and all(item.get('breaking_window') is True for item in three)
    two = collected(monkeypatch, {host: [entry(host, age=30)] for host in hosts[:2]})
    assert two == []
    recent = collected(monkeypatch, {host: [entry(host, age=23)] for host in hosts[:2]})
    assert len(recent) == 2 and all('breaking_window' not in item for item in recent)

    for edition in ('tech_files', 'tech_backup'):
        records = {host: [entry(host, age=40)] for host in hosts}
        calls = fake_sources(monkeypatch, records)
        captured = []
        monkeypatch.setattr(news, 'select_reports', lambda candidates, **kwargs: captured.extend(candidates) or candidates)
        news.collect_fresh_reports(DAY, edition, now=NOW)
        assert len(captured) == 2 and all('breaking_window' not in item for item in captured)
        assert not any('wired.com' in url or 'theguardian.com' in url for url in calls)

    weekend = datetime(2026, 12, 6, 16, tzinfo=timezone.utc)
    records = {host: [{**entry(host), 'published': weekend - timedelta(hours=40)}] for host in hosts[:2]}
    items = collected(monkeypatch, records, day='2026-12-06', now=weekend)
    assert len(items) == 2 and all('breaking_window' not in item for item in items)

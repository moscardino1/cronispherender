from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from html import escape
import json
from unittest.mock import MagicMock, Mock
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


def test_daily_news_topic_filter_keeps_gaming_but_rejects_sports_only_games():
    configured = feeds()
    assert news.TOPICS.search("Nintendo announces a new video game")
    assert news.TOPICS.search("Gaming hardware gets a new GPU")
    assert not news.TOPICS.search("How to watch the 2026 NFL Christmas games")
    news_only = {'Wired', 'The Guardian', 'CNBC', 'The Block', 'Decrypt', 'Cointelegraph'}
    assert {f['newsroom'] for f in configured if f.get('editions') == ['daily_news']} == news_only
    assert all('editions' not in f for f in configured if f['newsroom'] not in news_only)


def test_crypto_feed_config_is_daily_news_only_and_excludes_coindesk():
    expected = {
        'The Block': ('https://www.theblock.co/rss.xml', 'www.theblock.co'),
        'Decrypt': ('https://decrypt.co/feed', 'decrypt.co'),
        'Cointelegraph': ('https://cointelegraph.com/rss', 'cointelegraph.com'),
    }
    configured = {feed['newsroom']: feed for feed in feeds()}
    for newsroom, (url, host) in expected.items():
        assert configured[newsroom] == {'url': url, 'newsroom': newsroom, 'host': host,
                                        'editions': ['daily_news']}
        assert news.APPROVED_HOSTS()[host] == newsroom
    assert 'CoinDesk' not in configured
    assert 'www.coindesk.com' not in news.APPROVED_HOSTS()
    assert news.SINGLE_SOURCE_HOSTS == {'www.cnbc.com'}


def test_crypto_hosts_can_be_fetched_but_coindesk_cannot(monkeypatch):
    response = MagicMock(is_redirect=False)
    response.__enter__.return_value = response
    response.iter_content.return_value = [b'<article>fixture</article>']
    request = Mock(return_value=response)
    monkeypatch.setattr(evening_sources.requests, 'get', request)
    for host in ('www.theblock.co', 'decrypt.co', 'cointelegraph.com'):
        url = f'https://{host}/article'
        assert evening_sources.read_public(url) == b'<article>fixture</article>'
        assert request.call_args.args == (url,)
    request.reset_mock()
    with pytest.raises(ValueError, match='Unapproved source URL'):
        evening_sources.read_public('https://www.coindesk.com/article')
    request.assert_not_called()


@pytest.mark.parametrize('selector', ['story-body', 'post-content', 'ct-prose'])
def test_crypto_article_body_selectors_require_full_paragraphs(selector):
    body = 'A sourced account of an Ethereum exchange update. ' * 25
    full = f'<div class="{selector}"><p>{body}</p></div>'.encode()
    assert evening_sources.article_body(full) == body.strip()
    teaser = f'<div class="{selector}"><p>Short teaser.</p></div>'.encode()
    with pytest.raises(ValueError, match='No complete article body'):
        evening_sources.article_body(teaser)


def test_crypto_time_datetime_fallback_requires_timezone():
    page = ('<meta property="article:published_time" content="2026-12-30T20:56:52">'
            '<script type="application/ld+json">'
            '{"@type":"NewsArticle","datePublished":"2026-12-30T20:56:52"}</script>'
            '<time datetime="2026-12-30T20:56:52Z">Dec 30</time>')
    assert news.article_published_at(page.encode()) == '2026-12-30T20:56:52+00:00'
    with pytest.raises(ValueError, match='timezone-aware'):
        news.article_published_at(page.replace('20:56:52Z', '20:56:52').encode())


def test_crypto_byline_prefix_strips_newsroom_only():
    assert news.article_author(b'<meta name="author" content="Decrypt / Jose Antonio Lanz">') == 'Jose Antonio Lanz'
    assert news.article_author(b'<meta name="author" content="Alice / Bob">') == 'Alice / Bob'
    assert news.article_author(b'<article><p>No byline</p></article>') == ''


def test_crypto_topic_vocabulary_matches_new_headlines():
    for word in ('ethereum', 'ether', 'solana', 'xrp', 'stablecoin', 'defi', 'token', 'blockchain', 'exchange'):
        assert news.TOPICS.search(f'{word} protocol announces an update')


def test_buying_guide_feed_entry_is_skipped_before_article_fetch(monkeypatch, capsys):
    guide = entry('www.wired.com', ident='best-vacuum-for-pet-hair', title='Best vacuum for pet hair')
    report = entry('arstechnica.com', title='Apple launches a new AI device')
    calls = fake_sources(monkeypatch, {'www.wired.com': [guide], 'arstechnica.com': [report]})
    selected = news.collect_fresh_reports(DAY, 'daily_news', now=NOW, heat=[], allow_single_source=True)
    assert selected[0]['url'] == report['url']
    assert guide['url'] not in calls
    assert 'Buying guide: skipping product roundup: Best vacuum for pet hair' in capsys.readouterr().out


def test_buying_guide_filter_keeps_non_roundup_news():
    assert not news.buying_guide_entry('Apple launches a phone with new privacy controls',
                                      'https://www.wired.com/story/apple-phone')
    assert news.buying_guide_entry('We tested the best smartphones for travel',
                                   'https://www.wired.com/gallery/phones')


def test_buying_guide_filter_preserves_real_news_edge_cases():
    for title in ('Hands-on review: Apple launches a new phone',
                  'Prime Day deal: a security flaw forces a laptop recall',
                  'Black Friday deal changes phone prices',
                  'Buying guide publisher faces a lawsuit after data breach',
                  'Gift guide site reports a major outage'):
        assert not news.buying_guide_entry(title, 'https://www.wired.com/gallery/phones')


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


def test_automatic_news_can_select_one_validated_report_and_deduplicate_retellings():
    first = news.validate_report(source(), DAY, now=NOW)
    retelling = {**first, "url": "https://www.wired.com/another-story", "title": first["title"]}
    selected = news.select_reports([first, retelling], allow_single_source=True)
    assert len(selected) == 1
    assert selected[0]["automatic_single_source"] is True
    assert "single_source" not in selected[0] and "forced" not in selected[0]
    assert selected[0]["newsroom"] == "Wired"
    with pytest.raises(RuntimeError, match="two independent current full-text"):
        news.select_reports([first])


def test_dec24_development_shuffle_is_injectable_and_deduplicates_pairs():
    reports = []
    for index, title in enumerate(("Anthropic encryption research details a new security design",
                                   "Apple satellite messaging reaches more iPhone users")):
        for newsroom, host in (("Wired", "www.wired.com"), ("Ars Technica", "arstechnica.com")):
            item = source(newsroom, host)
            item.update(title=title, url=f"https://{host}/story-{index}")
            reports.append(news.validate_report(item, DAY, now=NOW))

    class Reverse:
        def shuffle(self, values):
            values.reverse()

    ranked = news.select_reports(reports, now=NOW, allow_single_source=True)
    shuffled = news.select_reports(reports, now=NOW, allow_single_source=True,
                                   randomize_developments=True, rng=Reverse())
    assert ranked[0]["title"] != shuffled[0]["title"]
    assert shuffled == news.select_reports(reports, now=NOW, allow_single_source=True,
                                           randomize_developments=True, rng=Reverse())


def test_single_source_does_not_use_a_breaking_window_report():
    item = {**news.validate_report(source(), DAY, now=NOW), "breaking_window": True}
    with pytest.raises(news.NoEligibleSourcePair, match="single-report development"):
        news.select_reports([item], allow_single_source=True)


@pytest.mark.parametrize(("day", "expected"), [("2026-12-24", True), ("2026-12-25", False)])
def test_automatic_shuffle_override_expires_after_dec24(monkeypatch, day, expected):
    at = datetime.fromisoformat(day + "T16:00:00+00:00")
    records = {host: [{**entry(host), "published": at - timedelta(hours=2)}]
               for host in ("arstechnica.com", "www.theverge.com", "www.wired.com")}
    fake_sources(monkeypatch, records)
    selector = Mock(return_value=[])
    monkeypatch.setattr(news, "select_reports", selector)
    news.collect_fresh_reports(day, "daily_news", now=at, heat=[], allow_single_source=True)
    assert selector.call_args.kwargs["randomize_developments"] is expected


def rss(entries):
    items = []
    for item in entries:
        sponsored = f"<metadata_sponsored>{escape(item['sponsored'])}</metadata_sponsored>" if item.get("sponsored") else ""
        items.append('<item><title>{}</title><link>{}</link><pubDate>{}</pubDate><dc:creator>{}</dc:creator>{}</item>'.format(
            escape(item['title']), escape(item['url']), format_datetime(item['published']),
            escape(item.get('author', '')), sponsored))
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


def test_automatic_daily_news_collection_accepts_one_fresh_full_report(monkeypatch):
    records = {"arstechnica.com": [entry("arstechnica.com")]}
    fake_sources(monkeypatch, records)
    selected = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[], allow_single_source=True)
    assert len(selected) == 1
    assert selected[0]["automatic_single_source"] is True
    assert selected[0]["edition"] == "daily_news"
    assert selected[0]["author"] and len(selected[0]["text"]) >= 800


def test_fresh_hot_prefers_today_then_uses_attributed_yesterday_report(monkeypatch):
    from tools import manual_reel

    yesterday = entry("arstechnica.com", age=30)
    today = entry("www.theverge.com", age=2, title="Google unveils an AI security update")
    validator = lambda pair: manual_reel.has_today_reporting(pair, DAY)
    fallback = lambda pair: manual_reel.previous_day_reporting(pair, DAY)
    fake_sources(monkeypatch, {"arstechnica.com": [yesterday], "www.theverge.com": [today]})
    current = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[], allow_single_source=True,
                                         pair_validator=validator, fallback_pair_validator=fallback)
    assert current[0]["title"] == today["title"]
    fake_sources(monkeypatch, {"arstechnica.com": [yesterday]})
    selected = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[], allow_single_source=True,
                                          pair_validator=validator, fallback_pair_validator=fallback)
    assert selected[0]["title"] == yesterday["title"]
    assert manual_reel.previous_day_reporting(selected, DAY)
    assert evening_sources.validate_source(selected[0], DAY, now=NOW, allow_previous_day=True)
    with pytest.raises(ValueError, match="stale"):
        evening_sources.validate_source(selected[0], DAY, now=NOW)
    fake_sources(monkeypatch, {"arstechnica.com": [entry("arstechnica.com", age=49)]})
    with pytest.raises(news.NoEligibleSourcePair):
        news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[], allow_single_source=True,
                                   pair_validator=validator, fallback_pair_validator=fallback)


@pytest.mark.parametrize("age,sponsored,short_body", [(30, None, False), (2, "true", False), (2, None, True)])
def test_automatic_single_source_collection_rejects_stale_sponsored_or_incomplete_reports(
        monkeypatch, age, sponsored, short_body):
    item = entry("arstechnica.com", age=age)
    if sponsored:
        item["sponsored"] = sponsored
    fake_sources(monkeypatch, {"arstechnica.com": [item]})
    if short_body:
        read = news.read_public
        monkeypatch.setattr(news, "read_public", lambda url: b"<article><p>AI encryption research.</p></article>"
                            if url != feeds()[0]["url"] and url.endswith("/story") else read(url))
    with pytest.raises(news.NoEligibleSourcePair):
        news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[], allow_single_source=True)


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


def airport_pair_reports(now):
    # The two lead headlines share "security", but only the Denver pilot
    # corroborates the event in the scanner report.
    airport = {**source("Engadget", "www.engadget.com"), "title": "What shows up on TSA airport security body scanners?",
               "text": ("The TSA expanded its scanner pilot at Denver. The technology helps screen travelers. "
                        "The checkpoint uses imaging to flag an area for a second screening. ") * 10}
    security = {**source(), "title": "AI Security Risks Have Created a Closing Window of Peril",
                "text": ("A new investigation considers general AI security risks and privacy. "
                         "The researchers describe organizational safeguards for technology. ") * 10}
    corroboration = {**source("Ars Technica", "arstechnica.com"),
                     "title": "TSA expands scanner pilot at Denver with updated technology",
                     "text": ("Denver's pilot uses TSA scanners to screen travelers. "
                              "The new devices are part of a checkpoint equipment trial. ") * 10}
    return [{**report, "published_at": (now - timedelta(hours=age)).isoformat()}
            for report, age in zip((airport, security, corroboration), (1, 2, 19))]


def mock_airport_feeds(monkeypatch, reports):
    configured = {feed["url"]: feed["host"] for feed in feeds()}
    articles = {report["url"]: report for report in reports}
    fetched = []

    def read(url):
        if url in configured:
            return rss([{"title": report["title"], "url": report["url"], "author": report["author"],
                         "published": datetime.fromisoformat(report["published_at"])}
                        for report in reports if urlparse(report["url"]).hostname == configured[url]])
        fetched.append(url)
        return ("<article><p>" + escape(articles[url]["text"]) + "</p></article>").encode()

    monkeypatch.setattr(news, "read_public", read)
    monkeypatch.setattr(news.hot_story_scout, "collect", lambda **kwargs: [])
    return fetched


def test_optional_pair_validator_filters_before_ranking_without_more_fetches(monkeypatch):
    from tools.hot_white_canary import corroborated_pair

    reports = airport_pair_reports(NOW)
    fetched = mock_airport_feeds(monkeypatch, reports)
    ordinary = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[])
    assert {report["newsroom"] for report in ordinary} == {"Engadget", "Wired"}
    assert not corroborated_pair(ordinary, day=DAY, now=NOW)
    original_fetches = list(fetched)
    fetched.clear()
    eligible = []

    def validate(pair):
        assert [report["id"] for report in pair] == ["s0", "s1"]
        if corroborated_pair(pair, day=DAY, now=NOW):
            eligible.append(pair)
            return True
        return False

    selected = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[], pair_validator=validate)
    assert {report["newsroom"] for report in selected} == {"Engadget", "Ars Technica"}
    assert eligible == [selected]  # Same lead order and IDs as the winner.
    assert fetched == original_fetches


def test_pair_filter_preserves_provider_and_parsing_failures():
    from tools.hot_white_canary import corroborated_pair

    with pytest.raises(RuntimeError, match="ReadTimeout") as error:
        news.select_reports([], now=NOW, diagnostics=["Wired: ReadTimeout"], pair_validator=lambda pair: False)
    assert not isinstance(error.value, news.NoEligibleSourcePair)
    candidate = airport_pair_reports(NOW)
    candidate[0]["published_at"] = "invalid"
    with pytest.raises(ValueError, match="Invalid isoformat"):
        news.select_reports(candidate, now=NOW,
                            pair_validator=lambda pair: corroborated_pair(pair, day=DAY, now=NOW))


def test_cooldown_fresh_pairs_only_include_eligible_reports(monkeypatch):
    from tools.hot_white_canary import corroborated_pair

    reports = airport_pair_reports(NOW)
    monkeypatch.setattr(news.entity_cooldown, "entity_cooled",
                        lambda source, history, now: (source["newsroom"] == "Ars Technica", "recent coverage"))
    selected = news.select_reports(reports, now=NOW,
                                   pair_validator=lambda pair: corroborated_pair(pair, day=DAY, now=NOW))
    # The fresh but unrelated pair cannot prevent the existing cooldown
    # fallback when only the cooled report independently corroborates the lead.
    assert [report["newsroom"] for report in selected] == ["Engadget", "Ars Technica"]

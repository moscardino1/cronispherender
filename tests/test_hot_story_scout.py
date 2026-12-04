from datetime import timedelta
from email.utils import format_datetime
from html import escape
import json
from threading import Event
from unittest.mock import MagicMock, Mock

import pytest
import requests

from tests.test_news_pair_ranking import article, capture_scores
from tests.test_news_source_pool import DAY, NOW, entry, fake_sources, rss, source
from tools import daily_news_sources as news, evening_sources, hot_story_scout as scout
from tools.hot_story_scout import collect


def techmeme_feed():
    original = "https://www.theblock.co/news/story"
    permalink = '<A HREF="https://www.techmeme.com/permalink">discuss</A>'
    body = f'<A HREF="{original}">source</A>{permalink}<B><A HREF="{original}">Bitcoin selloff tests loan</A></B>'
    fallback = '<A HREF="https://example.test/fallback">source</A>'
    entries = [
        ("Different RSS headline (Reporter/Outlet)", body, 1),
        ("Headline without bold (Reporter/Outlet)", fallback, 24),
        ("Stale", body, 25),
        ("Future", body, -1),
        ("Only a permalink", permalink, 1),
    ]
    items = [
        f"<item><title>{title}</title><pubDate>{format_datetime(NOW - timedelta(hours=age))}</pubDate>"
        f"<description>{escape(summary)}</description></item>"
        for title, summary, age in entries
    ]
    return ("<rss version='2.0'><channel>" + "".join(items) + "</channel></rss>").encode()


def hn_payload():
    good = {"title": "Bitcoin selloff tests loan", "url": "https://example.test/story", "points": 150,
            "created_at": (NOW - timedelta(hours=24)).isoformat().replace("+00:00", "Z")}
    return json.dumps({"hits": [
        good, {**good, "points": 149}, {**good, "url": "https://news.ycombinator.com/item?id=1"},
        {**good, "url": "http://example.test/story"}, {**good, "title": ""}, {**good, "url": None},
        {**good, "created_at": (NOW - timedelta(hours=25)).isoformat()},
        {**good, "created_at": (NOW + timedelta(minutes=1)).isoformat()},
    ]}).encode()


def test_techmeme_uses_original_article_and_fresh_headline():
    assert scout.techmeme_items(techmeme_feed(), NOW) == [
        {"source": "techmeme", "title": "Bitcoin selloff tests loan", "url": "https://www.theblock.co/news/story"},
        {"source": "techmeme", "title": "Headline without bold", "url": "https://example.test/fallback"},
    ]


def test_hacker_news_filters_points_date_and_original_https_url():
    assert scout.hn_items(hn_payload(), NOW) == [
        {"source": "hackernews", "title": "Bitcoin selloff tests loan", "url": "https://example.test/story", "points": 150},
    ]


@pytest.mark.parametrize("url", [
    "http://www.techmeme.com/feed.xml", "https://example.test/feed",
    "https://user@www.techmeme.com/feed", "https://@www.techmeme.com/feed", "https://www.techmeme.com:444/feed",
])
def test_fetch_rejects_unapproved_urls(monkeypatch, url):
    get = Mock()
    monkeypatch.setattr(scout.requests, "get", get)
    with pytest.raises(ValueError, match="Unapproved"):
        scout.fetch(url)
    get.assert_not_called()


@pytest.mark.parametrize("status,chunks,error", [
    (302, [], "HTTP 200"), (404, [], "HTTP 200"), (200, [b"a" * scout.MAX_BYTES, b"b"], "download limit"),
    (200, [b"headline"], None),
])
def test_fetch_checks_status_and_stream_limit(monkeypatch, status, chunks, error):
    response = MagicMock(status_code=status)
    response.__enter__.return_value = response
    response.iter_content.return_value = iter(chunks)
    get = Mock(return_value=response)
    monkeypatch.setattr(scout.requests, "get", get)
    if error:
        with pytest.raises(ValueError, match=error):
            scout.fetch(scout.TECHMEME_URL)
    else:
        assert scout.fetch(scout.TECHMEME_URL) == b"headline"
    get.assert_called_once_with(scout.TECHMEME_URL, headers=evening_sources.HEADERS, timeout=(5, 15),
                                stream=True, allow_redirects=False)


def test_collect_isolates_failures_and_can_be_disabled(monkeypatch, capsys):
    monkeypatch.delenv("HOT_STORY_SCOUT", raising=False)
    fetch = Mock(side_effect=[requests.ConnectionError(), hn_payload()])
    monkeypatch.setattr(scout, "fetch", fetch)
    assert collect(now=NOW) == scout.hn_items(hn_payload(), NOW)
    log = capsys.readouterr().out
    assert "::warning::Hot-story scout: Techmeme unavailable (ConnectionError)" in log
    assert "Hot-story scout: 0 Techmeme, 1 Hacker News items" in log
    fetch.side_effect = requests.ConnectionError
    assert collect(now=NOW) == []
    assert "Hacker News unavailable" in capsys.readouterr().out
    monkeypatch.setenv("HOT_STORY_SCOUT", "OFF")
    fetch.reset_mock()
    assert collect(now=NOW) == []
    fetch.assert_not_called()


def test_heat_matches_canonical_url_or_three_words_and_caps_per_source():
    candidate = {"url": "https://www.Example.test/Case/?utm=1#fragment", "title": "Bitcoin selloff tests loan"}
    assert scout.normalize_url(candidate["url"]) == "example.test/Case"
    exact = {"source": "techmeme", "title": "Unrelated headline", "url": "https://example.test/Case"}
    three = {"source": "hackernews", "title": "Bitcoin selloff tests crypto", "url": "https://other.test/story"}
    two = {**three, "title": "Bitcoin selloff accelerates"}
    assert scout.heat_points(candidate, [exact, exact]) == 30
    assert scout.heat_points(candidate, [three]) == 20
    assert scout.heat_points(candidate, [two]) == scout.heat_points(candidate, []) == 0
    assert scout.heat_points(candidate, [exact, three]) == 50


def test_heat_changes_rank_only_between_eligible_pairs(monkeypatch):
    recent = [article("Falcon telescope stellar discovery", host, host, hours=2) for host in ("A", "B")]
    hot = [article("Harbor battery charging breakthrough", host, host, hours=10) for host in ("C", "D")]
    signal = [{"source": "techmeme", "title": hot[0]["title"], "url": "https://scout.test/story"}]
    reports = recent + hot
    pick = lambda **kwargs: [item["url"] for item in news.select_reports(reports, now=NOW, **kwargs)]
    assert pick() == pick(heat=()) == [item["url"] for item in recent]
    assert pick(heat=signal) == [item["url"] for item in hot]
    base = capture_scores(monkeypatch, reports)
    assert capture_scores(monkeypatch, reports, heat=()) == base
    boosted = capture_scores(monkeypatch, reports, heat=signal)
    assert boosted[frozenset(item["url"] for item in hot)] - base[frozenset(item["url"] for item in hot)] == 60
    with pytest.raises(RuntimeError, match="unrelated stories"):
        news.select_reports([recent[0], hot[0]], now=NOW, heat=signal)
    with pytest.raises(RuntimeError, match="two independent"):
        news.select_reports([hot[0], {**hot[1], "newsroom": hot[0]["newsroom"]}], now=NOW, heat=signal)


def paired_entries():
    return {host: [entry(host)] for host in ("arstechnica.com", "www.theverge.com")}


@pytest.mark.parametrize("injected", [False, True])
def test_collect_fresh_reports_passes_heat_only_to_ranking(monkeypatch, injected):
    fake_sources(monkeypatch, paired_entries())
    signal = [{"source": "techmeme", "title": "Anthropic encryption research exclusive scout headline",
               "url": "https://scout.test/private-to-ranking"}]
    baseline = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=())
    selector = Mock(wraps=news.select_reports)
    collector = Mock(return_value=signal)
    monkeypatch.setattr(news, "select_reports", selector)
    monkeypatch.setattr(scout, "collect", collector)
    monkeypatch.setattr(news, "Thread", lambda *, target, daemon: Mock(start=target))
    with_heat = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=signal if injected else None)
    if injected:
        collector.assert_not_called()
    else:
        collector.assert_called_once_with(now=NOW)
    assert selector.call_args.kwargs["heat"] == signal
    assert with_heat == baseline
    assert signal[0]["title"] not in json.dumps(with_heat) and signal[0]["url"] not in json.dumps(with_heat)


def test_news_ranking_never_waits_for_scout(monkeypatch):
    fake_sources(monkeypatch, paired_entries())
    read = news.read_public
    started, release, finished = Event(), Event(), Event()

    def slow_scout(now=None):
        started.set()
        release.wait(2)
        finished.set()
        return []

    def read_with_scout_started(url):
        assert started.wait(2)
        return read(url)

    monkeypatch.setattr(scout, "collect", slow_scout)
    monkeypatch.setattr(news, "read_public", read_with_scout_started)
    try:
        assert len(news.collect_fresh_reports(DAY, "daily_news", now=NOW)) == 2
        assert not finished.is_set()
    finally:
        release.set()
        assert finished.wait(2)


@pytest.mark.parametrize("edition", ["tech_files", "tech_backup"])
def test_other_editions_skip_scout_and_ignore_explicit_heat(monkeypatch, edition):
    calls = fake_sources(monkeypatch, paired_entries())
    collector = Mock(side_effect=AssertionError("Scout is News-only"))
    selector = Mock(wraps=news.select_reports)
    monkeypatch.setattr(scout, "collect", collector)
    monkeypatch.setattr(news, "select_reports", selector)
    assert len(news.collect_fresh_reports(DAY, edition, now=NOW)) == 2
    news.collect_fresh_reports(DAY, edition, now=NOW, heat=[{"source": "techmeme"}])
    assert selector.call_args.kwargs["heat"] == []
    collector.assert_not_called()
    assert not any("cnbc.com" in url for url in calls)


def cnbc_article(author_markup=""):
    return (author_markup + '<div class="ArticleBody-articleBody"><div><p>'
            + "AI encryption research. " * 60 + "</p></div></div>").encode()


def test_cnbc_full_body_and_attribution():
    meta = '<meta name="author" content=" "><meta name="author" content="Alice &amp; Bob">'
    ld = ('<script type="application/ld+json">broken</script>'
          '<script type="application/ld+json">{"@graph":[{"@type":"NewsArticle",'
          '"author":[{"name":"<b>Reporter A</b>"},{"name":"Reporter B"}]}]}</script>')
    body = evening_sources.article_body(cnbc_article())
    assert len(body) >= 800
    assert news.article_author(cnbc_article(meta + ld)) == "Alice & Bob"
    assert news.article_author(cnbc_article(ld)) == "Reporter A, Reporter B"
    assert news.article_author(cnbc_article()) == ""
    item = source("CNBC", "www.cnbc.com", "Reporter", text=body)
    assert news.validate_report(item, DAY, now=NOW) == item


def test_cnbc_collection_requires_page_author_and_skips_sponsored(monkeypatch):
    host = "www.cnbc.com"
    feed_url = "https://www.cnbc.com/id/100003114/device/rss/rss.html"
    entries = paired_entries()
    del entries["www.theverge.com"]
    calls = fake_sources(monkeypatch, entries)
    read_base = news.read_public
    cnbc_feed = rss([entry(host, slug, author="") for slug in ("attributed", "missing", "sponsored")])
    cnbc_feed = cnbc_feed.replace(b"<channel>", b'<channel xmlns:metadata="http://www.cnbc.com/metadata/">')
    cnbc_feed = cnbc_feed.replace(b"</item>", b"<metadata:sponsored>false</metadata:sponsored></item>", 2)
    end = cnbc_feed.rfind(b"</item>")
    cnbc_feed = cnbc_feed[:end] + b"<metadata:sponsored>true</metadata:sponsored>" + cnbc_feed[end:]

    def read(url):
        if host not in url:
            return read_base(url)
        calls.append(url)
        if url == feed_url:
            return cnbc_feed
        if url.endswith("/missing"):
            return cnbc_article()
        return cnbc_article('<meta name="author" content="Page Reporter">')

    monkeypatch.setattr(news, "read_public", read)
    selector = Mock(wraps=news.select_reports)
    monkeypatch.setattr(news, "select_reports", selector)
    result = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[])
    cnbc = next(item for item in result if item["newsroom"] == "CNBC")
    assert cnbc["author"] == "Page Reporter"
    assert cnbc["url"].endswith("/attributed")
    assert f"https://{host}/missing" in calls
    assert f"https://{host}/sponsored" not in calls
    assert {item["url"] for item in selector.call_args.args[0] if item["newsroom"] == "CNBC"} == {cnbc["url"]}

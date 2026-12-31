from datetime import timedelta
from html import escape
import json
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
import requests
import yaml

from tests.test_news_source_pool import DAY, NOW, entry, fake_sources
from tools import daily_news_sources as news, delivery_queue, evening_publish, evening_sources, one_button_hot as hot
from tools import hot_story_scout, reel_checkpoint, reel_editorial_retry, reel_pacing, white_story
from tools import run_evening_briefing_job as job

URLS = [
    "https://www.cnbc.com/bitcoin-loan",
    "https://www.theguardian.com/bitcoin-loan",
    "https://www.wired.com/battery-design",
    "https://arstechnica.com/battery-design",
    "https://www.theverge.com/battery-design",
]
HEADLINE = "Bitcoin selloff puts pressure on corporate loan"


@pytest.mark.parametrize("count", [2, 3, 4])
def test_parse_source_urls_normalizes_only_for_deduplication(count):
    first = "https://WWW.CNBC.COM:443/bitcoin-loan/?edition=us#headline"
    duplicate = URLS[0] + "?edition=us"
    raw = f"  {first},\n {duplicate}  " + " \t ".join(URLS[1:count])
    assert news.parse_source_urls(raw) == [first, *URLS[1:count]]
    different_query = URLS[0] + "?edition=uk"
    assert news.parse_source_urls(f"{first} {different_query}") == [first, different_query]


@pytest.mark.parametrize("count", [1, 5])
def test_parse_source_urls_requires_two_to_four_unique_articles(count):
    with pytest.raises(ValueError, match="needs 2 to 4"):
        news.parse_source_urls(",".join(URLS[:count]))


@pytest.mark.parametrize("invalid,host", [
    ("http://www.cnbc.com/a", "www.cnbc.com"), ("https://example.test/a", "example.test"),
    ("https://user@www.cnbc.com/a", "www.cnbc.com"), ("https://@www.cnbc.com/a", "www.cnbc.com"),
    ("https://www.cnbc.com:444/a", "www.cnbc.com"), ("https://www.cnbc.com:wrong/a", "www.cnbc.com"),
])
def test_parse_source_urls_reports_invalid_hosts(invalid, host):
    with pytest.raises(ValueError) as error:
        news.parse_source_urls(f"{URLS[1]} {invalid}")
    assert host in str(error.value)
    if host == "example.test":
        assert "approved: " in str(error.value) and "www.cnbc.com" in str(error.value)


def page(*, title=HEADLINE, author="A. Reporter", published=None, short=False):
    meta = f'<meta property="article:published_time" content="{escape(published)}">' if published else ""
    text = "Bitcoin and technology coverage with detailed reporting. " * (1 if short else 20)
    return (f'<meta property="og:title" content="{escape(title)}"><meta name="author" content="{escape(author)}">'
            f'{meta}<article><p>{text}</p></article>').encode()


@pytest.mark.parametrize("metadata", [
    '<meta property="article:published_time" content="2026-12-02T14:00:00Z">',
    '<meta name="article:published_time" content="2026-12-02T14:00:00+00:00">',
    '<meta itemprop="datePublished" content="2026-12-02T14:00:00Z">',
    '<script type="application/ld+json">bad</script><script type="application/ld+json">'
    '{"@graph":[{"@type":"NewsArticle","datePublished":"2026-12-02T14:00:00Z"}]}</script>',
])
def test_reads_publication_metadata_and_title_fallback(metadata):
    raw = (metadata + "<title>Bitcoin &amp; finance</title>").encode()
    assert news.article_published_at(raw) == "2026-12-02T14:00:00+00:00"
    assert news.article_title(raw) == "Bitcoin & finance"
    assert news.article_title(b'<meta property="og:title" content="Preferred"><title>Other</title>') == "Preferred"
    with pytest.raises(ValueError, match="no title"):
        news.article_title(b"<html></html>")


def fake_pages(monkeypatch, pages):
    read = Mock(side_effect=lambda url, *, same_host: pages[url])
    monkeypatch.setattr(news, "read_public", read)
    return read


def test_collect_explicit_reports_has_the_same_source_schema_as_collected_news(monkeypatch):
    fake_sources(monkeypatch, {host: [entry(host)] for host in ("arstechnica.com", "www.theverge.com")})
    automatic = news.collect_fresh_reports(DAY, "daily_news", now=NOW, heat=[])
    published = (NOW - timedelta(hours=2)).isoformat()
    read = fake_pages(monkeypatch, {url: page(published=published) for url in URLS[:2]})
    explicit = news.collect_explicit_reports(URLS[:2], DAY, now=NOW)
    assert [s["id"] for s in explicit] == ["s0", "s1"]
    assert {s["publisher"] for s in explicit} == {"CNBC", "The Guardian"}
    assert all(s.keys() == automatic[0].keys() | {"forced"} and s["edition"] == "daily_news"
               and s["forced"] is True for s in explicit)
    assert all("breaking_window" not in s for s in explicit)
    assert all(call.kwargs == {"same_host": True} for call in read.call_args_list)


@pytest.mark.parametrize("updates,reason", [
    ({"author": ""}, "attributed full-text"),
    ({"published": ""}, "timezone-aware"),
    ({"published": "2026-12-02T14:00:00"}, "timezone-aware"),
    ({"published": "yesterday"}, "timezone-aware"),
    ({"published": (NOW - timedelta(hours=49)).isoformat()}, "stale"),
    ({"published": (NOW + timedelta(minutes=1)).isoformat()}, "future"),
    ({"short": True}, "complete article body"),
])
def test_every_selected_url_must_pass_source_validation(monkeypatch, updates, reason):
    published = (NOW - timedelta(hours=2)).isoformat()
    bad = page(**{"published": published, **updates})
    fake_pages(monkeypatch, {URLS[0]: page(published=published), URLS[1]: bad, URLS[2]: page(published=published)})
    with pytest.raises(ValueError, match=reason) as error:
        news.collect_explicit_reports(URLS[:3], DAY, now=NOW)
    assert URLS[1] in str(error.value)


def test_rejects_article_fetch_failure_with_url(monkeypatch):
    monkeypatch.setattr(news, "read_public", Mock(side_effect=requests.ConnectionError("offline")))
    with pytest.raises(ValueError, match="offline") as error:
        news.collect_explicit_reports(URLS[:2], DAY, now=NOW)
    assert URLS[0] in str(error.value)


@pytest.mark.parametrize("target,allowed", [
    ("/canonical", True), (URLS[1], False), ("https://www.kiplinger.com/article", False),
])
def test_explicit_fetch_locks_redirects_to_the_same_newsroom(monkeypatch, target, allowed):
    redirect = MagicMock(is_redirect=True, headers={"Location": target})
    redirect.__enter__.return_value = redirect
    article = MagicMock(is_redirect=False, iter_content=Mock(return_value=[b"full"]))
    article.__enter__.return_value = article
    get = Mock(side_effect=[redirect, article])
    monkeypatch.setattr(evening_sources.requests, "get", get)
    if allowed:
        assert evening_sources.read_public(URLS[0], same_host=True) == b"full"
        assert get.call_args.args == ("https://www.cnbc.com/canonical",)
    else:
        with pytest.raises(ValueError, match="approved newsroom host"):
            evening_sources.read_public(URLS[0], same_host=True)
        get.assert_called_once()


@pytest.mark.parametrize("second,title,options,reason", [
    ("https://www.cnbc.com/other", HEADLINE, {}, "two independent"),
    (URLS[1], "Wearable sensors monitor blood oxygen", {}, "concrete headline subject"),
    (URLS[1], HEADLINE, {"recent_stories": [{"title": HEADLINE}]}, "two independent"),
    (URLS[1], HEADLINE, {"excluded_urls": [URLS[1]]}, "two independent"),
])
def test_forced_selection_still_applies_pair_and_repetition_rules(monkeypatch, second, title, options, reason):
    published = (NOW - timedelta(hours=2)).isoformat()
    fake_pages(monkeypatch, {URLS[0]: page(published=published), second: page(title=title, published=published)})
    with pytest.raises(RuntimeError, match=reason):
        news.collect_explicit_reports([URLS[0], second], DAY, now=NOW, **options)


@pytest.mark.parametrize("single_source,urls", [(False, URLS[:2]), (True, URLS[:1])])
def test_fresh_hot_forced_urls_publish_only_the_chosen_story(monkeypatch, single_source, urls):
    monkeypatch.setattr(hot, "filmable_story_subject", Mock(return_value=True))
    published = (NOW - timedelta(hours=2)).isoformat()
    fake_pages(monkeypatch, {url: page(published=published) for url in urls})
    monkeypatch.setattr(hot, "now", lambda: NOW)
    monkeypatch.setenv("CRONISPHERE_FORCED_STORY_URLS", "\n".join(urls))
    monkeypatch.setenv("CRONISPHERE_FORCED_SINGLE_SOURCE", str(single_source).lower())
    automatic = Mock(side_effect=AssertionError("forced run cannot select automatically"))
    monkeypatch.setattr(news, "collect_fresh_reports", automatic)
    built = []
    monkeypatch.setattr(hot, "build", lambda folder, sources, context, kit:
                        built.append((sources, context, kit)))
    worker = Mock(fresh_hot=True)
    worker.info.return_value = {"date": DAY, "known": [], "previous": []}
    worker.music.return_value = b"kit"
    receipt = {"instagram_reel_permalink": "https://www.instagram.com/reel/fixture/"}
    worker.deliver.return_value = receipt

    assert hot.run(worker) == receipt
    assert len(built) == 1
    assert [source["url"] for source in built[0][0]] == urls
    assert built[0][1]["forced_urls"] == urls
    assert all(source.get("single_source") is True for source in built[0][0]) is single_source
    worker.deliver.assert_called_once()
    automatic.assert_not_called()


@pytest.mark.parametrize("kind,expected", [
    ("unapproved", "Unapproved newsroom host"),
    ("duplicate", "two independent"),
    ("stale", "stale"),
])
def test_fresh_hot_bad_forced_story_holds_without_automatic_fallback(monkeypatch, kind, expected):
    from tools import manual_reel

    published = (NOW - timedelta(hours=49 if kind == "stale" else 2)).isoformat()
    fake_pages(monkeypatch, {url: page(published=published) for url in URLS[:2]})
    monkeypatch.setattr(hot, "now", lambda: NOW)
    monkeypatch.setenv("CRONISPHERE_FORCED_STORY_URLS", "\n".join(URLS[:2]))
    monkeypatch.setenv("CRONISPHERE_FORCED_SINGLE_SOURCE", "false")
    automatic = Mock(side_effect=AssertionError("forced run cannot select automatically"))
    monkeypatch.setattr(news, "collect_fresh_reports", automatic)
    builder = Mock()
    monkeypatch.setattr(hot, "build", builder)
    worker = Mock(fresh_hot=True)
    worker.info.return_value = {"date": DAY, "known": [],
                                "previous": [{"title": HEADLINE}] if kind == "duplicate" else []}
    if kind == "unapproved":
        monkeypatch.setenv("CRONISPHERE_FORCED_STORY_URLS", URLS[0] + "\nhttps://example.test/story")
    with pytest.raises(manual_reel.Held, match=expected):
        hot.run(worker)
    builder.assert_not_called()
    worker.deliver.assert_not_called()
    automatic.assert_not_called()


def test_fresh_hot_empty_forced_urls_keeps_automatic_selection(monkeypatch):
    monkeypatch.setattr(hot, "filmable_story_subject", Mock(return_value=True))
    monkeypatch.setenv("CRONISPHERE_FORCED_STORY_URLS", "")
    monkeypatch.setenv("CRONISPHERE_FORCED_SINGLE_SOURCE", "false")
    automatic = Mock(return_value=[{"title": "A router launch", "url": URLS[0]}])
    explicit = Mock(side_effect=AssertionError("empty input must not force a story"))
    monkeypatch.setattr(news, "collect_fresh_reports", automatic)
    monkeypatch.setattr(news, "collect_explicit_reports", explicit)
    monkeypatch.setattr(hot, "build", Mock())
    worker = Mock(fresh_hot=True)
    worker.info.return_value = {"date": DAY, "known": [], "previous": []}
    worker.deliver.return_value = {"instagram_reel_permalink": "https://www.instagram.com/reel/fixture/"}
    assert hot.run(worker) == worker.deliver.return_value
    automatic.assert_called_once()
    explicit.assert_not_called()


def test_fresh_hot_workflow_exposes_forced_story_inputs():
    workflow = yaml.load((news.ROOT / ".github/workflows/fresh-hot-reel.yml").read_text(), Loader=yaml.BaseLoader)
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["source_urls"] == {
        "description": "2 to 4 article URLs from approved newsrooms, one per line or comma separated. Empty means automatic selection.",
        "type": "string", "default": ""}
    assert inputs["single_source"] == {
        "description": "CNBC only, 1 to 3 URLs", "type": "boolean", "default": "false"}
    step = workflow["jobs"]["hot"]["steps"][-1]
    assert step["env"]["CRONISPHERE_FORCED_STORY_URLS"] == "${{ inputs.source_urls }}"
    assert step["env"]["CRONISPHERE_FORCED_SINGLE_SOURCE"] == "${{ inputs.single_source }}"


@pytest.mark.parametrize("count", [3, 4])
def test_three_or_four_articles_validate_then_choose_pair_without_scout(monkeypatch, count):
    published = (NOW - timedelta(hours=2)).isoformat()
    titles = [HEADLINE, HEADLINE, "Robot camera maps warehouse aisles", "Wearable sensors monitor oxygen"]
    pages = {url: page(title=title, published=published) for url, title in zip(URLS[:count], titles)}
    read = fake_pages(monkeypatch, pages)
    collect = Mock(side_effect=AssertionError("No scout for explicit reports"))
    monkeypatch.setattr(hot_story_scout, "collect", collect)
    assert [s["url"] for s in news.collect_explicit_reports(URLS[:count], DAY, now=NOW)] == URLS[:2]
    assert read.call_count == count
    collect.assert_not_called()


@pytest.mark.parametrize("hour,minute", [(9, 0), (12, 30), (15, 59)])
def test_forced_date_guard_uses_publishing_window_start(hour, minute):
    now = NOW.astimezone(evening_sources.TZ).replace(hour=hour, minute=minute)
    evening_publish.publication_guard(DAY, now=now, edition="daily_news", forced=True)
    with pytest.raises(ValueError, match="completed Eastern session"):
        evening_publish.publication_guard(DAY, now=now, edition="daily_news")
    with pytest.raises(ValueError, match="completed Eastern session"):
        evening_publish.publication_guard("2026-12-01", now=now, edition="daily_news", forced=True)


def test_forced_guard_refuses_before_window_and_keeps_tech_slot_times():
    early = NOW.astimezone(evening_sources.TZ).replace(hour=8, minute=59)
    with pytest.raises(ValueError, match="completed Eastern session"):
        evening_publish.publication_guard(DAY, now=early, edition="daily_news", forced=True)
    for edition in ("tech_files", "tech_backup"):
        with pytest.raises(ValueError, match="completed Eastern session"):
            evening_publish.publication_guard(DAY, now=early.replace(hour=9, minute=0), edition=edition, forced=True)


@pytest.mark.parametrize("ledger,queue", [
    ({"state": "published"}, None), ({"state": "publishing"}, None), ({"state": "deferred"}, None),
    (None, {"state": "queued"}), (None, {"state": "expired"}), (None, {"state": "published"}), ({}, None),
])
def test_preflight_refuses_any_existing_record(ledger, queue):
    job.forced_news_preflight(DAY, None, None)
    with pytest.raises(ValueError, match="would collide"):
        job.forced_news_preflight(DAY, ledger, queue)


def save_preview(folder, urls, *, presentation=white_story.FORMAT):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "script.json").write_text(json.dumps({"presentation": presentation,
        "sources": [{"url": url} for url in urls]}))


def test_reuse_matches_reviewed_script_sources_without_sources_json(tmp_path):
    save_preview(tmp_path, [URLS[0] + "/#fragment", URLS[1]])
    job.forced_urls_match(tmp_path, URLS[:3])
    with pytest.raises(ValueError, match="do not match"):
        job.forced_urls_match(tmp_path, [URLS[0], URLS[2]])
    save_preview(tmp_path, [])
    with pytest.raises(ValueError, match="do not match"):
        job.forced_urls_match(tmp_path, URLS[:2])


def test_reuse_rejects_sources_with_automatic_breaking_window(tmp_path):
    (tmp_path / "script.json").write_text(json.dumps({"sources": [
        {"url": URLS[0], "breaking_window": True}, {"url": URLS[1]},
    ]}))
    with pytest.raises(ValueError, match="do not match"):
        job.forced_urls_match(tmp_path, URLS[:2])


@pytest.fixture
def runner(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("DELIVERY_QUEUE_ID", "EDITORIAL_DATE", "NEWS_SOURCE_URLS", "NEWS_SINGLE_SOURCE", "NEWS_REPLACE_QUEUED",
                 "REPLAY_EVENING", "EVENING_PILOT", "REEL_SLOT",
                 "REPLAY_SOURCE_RUN", "REUSE_EVENING_ARTIFACT", "UPLOAD_YOUTUBE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"CRONISPHERE_PUBLIC_URL": "https://publisher.test", "SCHEDULED_POST_SECRET": "test",
                        "GITHUB_TOKEN": "test", "GITHUB_EVENT_NAME": "workflow_dispatch", "REEL_EDITION": "daily_news",
                        "PUBLISH_EVENING": "false"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(job, "datetime", Mock(now=Mock(return_value=NOW.astimezone(evening_sources.TZ))))
    mocked = {}

    def stub(name, module, attr=None, **kwargs):
        mocked[name] = Mock(**kwargs)
        monkeypatch.setattr(module, attr or name, mocked[name])

    stub("request", delivery_queue, return_value=None)
    stub("queue", delivery_queue, "DeliveryQueue", return_value=Mock(read=Mock(return_value=(None, None))))
    stub("ledger", evening_publish, "ledger_for", return_value=Mock(read=Mock(return_value=(None, None))))
    stub("recent_story_context", job, return_value=[])
    stub("published_peer_context", job, return_value=("", ()))
    stub("resume_script", job, return_value=None)
    stub("resume_reports", job, return_value=None)
    stub("restore", reel_checkpoint)
    stub("restore_run", reel_checkpoint)
    report = {"newsroom": "Newsroom", "title": HEADLINE, "published_at": NOW.isoformat()}
    stub("collect_fresh_reports", news, return_value=[{**report, "url": URLS[1]}])
    stub("collect_explicit_reports", news, return_value=[{**report, "url": URLS[0]}])
    stub("write_story", reel_editorial_retry, return_value={"date": DAY})
    stub("prepare_white_story_opening", job, side_effect=lambda script, *args, **kwargs: (script, None))
    stub("render_with_visual_recovery", job)
    stub("validate_artifact", job)
    stub("publication_guard", job)
    stub("defer", delivery_queue, return_value={"queued": True})
    stub("reserve_forced", reel_pacing, return_value={"previous": None, "reservation": {"key": DAY + "-news"}})
    stub("wait_for_deployment", job)
    stub("upload_artifact", job, return_value={"published": False})
    return mocked


@pytest.mark.parametrize("name,value", [
    ("DELIVERY_QUEUE_ID", DAY + "-news"), ("REPLAY_EVENING", "true"), ("EVENING_PILOT", "true"),
    ("REEL_EDITION", "tech_files"), ("REEL_EDITION", "tech_backup"), ("GITHUB_EVENT_NAME", "schedule"),
    ("PUBLISH_EVENING", "true"),
])
def test_main_rejects_incompatible_inputs_before_any_collaborator(runner, monkeypatch, name, value):
    monkeypatch.setenv("NEWS_SOURCE_URLS", ",".join(URLS[:2]))
    monkeypatch.setenv(name, value)
    error = "previewed first" if name == "PUBLISH_EVENING" else "cannot be combined"
    with pytest.raises(ValueError, match=error):
        job.main()
    for mock in runner.values():
        mock.assert_not_called()


@pytest.mark.parametrize("forced,source_run", [(True, ""), (True, "123"), (False, ""), (False, "123")])
def test_main_explicit_selection_bypasses_all_checkpoint_sources(runner, monkeypatch, forced, source_run):
    monkeypatch.setenv("NEWS_SOURCE_URLS", "\n".join(URLS[:2]) if forced else "")
    monkeypatch.setenv("REPLAY_SOURCE_RUN", source_run)
    if forced:
        monkeypatch.setenv("REEL_EDITION", "after_close")
    assert job.main() == {"published": False}
    if forced:
        runner["ledger"].assert_called_once_with("daily_news", "test")
        runner["queue"].return_value.read.assert_called_once_with(DAY + "-news")
        runner["collect_explicit_reports"].assert_called_once_with(URLS[:2], DAY, previous_reel="",
                                                                   excluded_urls=set(), recent_stories=[], single_source=False)
        for name in ("resume_script", "resume_reports", "restore", "restore_run", "collect_fresh_reports"):
            runner[name].assert_not_called()
        rendered = runner["render_with_visual_recovery"].call_args.args[0]
        assert rendered["presentation"] == white_story.FORMAT
        assert rendered["delivery_queue_id"] == DAY + "-news"
        opening = runner["prepare_white_story_opening"]
        opening.assert_called_once()
        assert opening.call_args.kwargs["queued"] is False
        assert opening.call_args.kwargs["allow_files_reselection"] is False
        assert runner["upload_artifact"].call_args.args[1]["X-White-Story"] == white_story.FORMAT
        assert runner["upload_artifact"].call_args.args[2]["publish"] == "false"
    else:
        runner["prepare_white_story_opening"].assert_not_called()
        assert "presentation" not in runner["render_with_visual_recovery"].call_args.args[0]
        runner["collect_fresh_reports"].assert_called_once()
        runner["resume_script"].assert_called_once()
        runner["resume_reports"].assert_called_once()
        runner["restore_run" if source_run else "restore"].assert_called_once()
        runner["collect_explicit_reports"].assert_not_called()
    runner["validate_artifact"].assert_called_once()
    runner["defer"].assert_not_called()


@pytest.mark.parametrize("collision", [None, "ledger", "queue", "mismatched_preview", "legacy_preview"])
def test_main_reuses_exact_preview_and_enqueues_only_after_validation(runner, monkeypatch, collision):
    monkeypatch.setenv("NEWS_SOURCE_URLS", ",".join(URLS[:2]))
    monkeypatch.setenv("REUSE_EVENING_ARTIFACT", "true")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    folder = Path("output/evening_briefing")
    save_preview(folder, URLS[1:3] if collision == "mismatched_preview" else URLS[:2],
                 presentation=None if collision == "legacy_preview" else white_story.FORMAT)
    original = (folder / "script.json").read_bytes()
    if collision in {"ledger", "queue"}:
        runner[collision].return_value.read.return_value = ({"state": "published"}, None)
    if collision:
        error = {"mismatched_preview": "do not match", "legacy_preview": "requires a White Meme preview"}
        with pytest.raises(ValueError, match=error.get(collision, "would collide")):
            job.main()
        runner["validate_artifact"].assert_not_called()
        runner["wait_for_deployment"].assert_not_called()
        runner["defer"].assert_not_called()
    else:
        def assert_validation_precedes_enqueue(*args, **kwargs):
            runner["validate_artifact"].assert_called_once_with(folder, DAY, pilot=False, edition="daily_news",
                                                               replay=False, queued=None)
            return {"queued": True}

        runner["defer"].side_effect = assert_validation_precedes_enqueue
        assert job.main() == {"queued": True}
        assert runner["defer"].call_args.args[:3] == (folder, "news", DAY)
        assert runner["defer"].call_args.kwargs["enqueue"] is True
        assert runner["publication_guard"].call_args.kwargs["forced"] is True
    assert (folder / "script.json").read_bytes() == original
    for name in ("restore", "restore_run", "collect_explicit_reports", "collect_fresh_reports",
                 "write_story", "prepare_white_story_opening", "render_with_visual_recovery", "upload_artifact"):
        runner[name].assert_not_called()


def test_forced_news_does_not_fall_back_to_legacy_if_white_opening_fails(runner, monkeypatch):
    monkeypatch.setenv("NEWS_SOURCE_URLS", ",".join(URLS[:2]))
    runner["prepare_white_story_opening"].side_effect = ValueError("White opening unavailable")
    with pytest.raises(ValueError, match="White opening unavailable"):
        job.main()
    runner["render_with_visual_recovery"].assert_not_called()
    runner["upload_artifact"].assert_not_called()
    runner["defer"].assert_not_called()


def test_workflow_exposes_forced_urls_and_keeps_schedule_and_concurrency():
    path = news.ROOT / ".github/workflows/daily-youtube-summary.yml"
    workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert workflow["on"]["workflow_dispatch"]["inputs"]["source_urls"]["type"] == "string"
    assert workflow["on"]["schedule"] == [{"cron": "30 17 * * *", "timezone": "America/Toronto"}]
    reel = workflow["jobs"]["evening-reel"]
    assert reel["concurrency"] == {"group": "cronisphere-news-reel", "cancel-in-progress": "false"}
    step = next(step for step in reel["steps"] if step.get("name") == "Source, write, render and publish")
    assert step["env"]["NEWS_SOURCE_URLS"] == "${{ inputs.source_urls }}"


def test_forced_sources_alone_get_48_hours_and_topics_exception(monkeypatch):
    published = (NOW - timedelta(hours=40)).isoformat()
    body = ("<meta property='og:title' content='City rehearses winter parade'>"
            "<meta name='author' content='A Reporter'>"
            f"<meta property='article:published_time' content='{published}'>"
            "<article><p>" + "Festival volunteers rehearsed the parade. " * 30 + "</p></article>").encode()
    fake_pages(monkeypatch, dict.fromkeys(URLS[:2], body))
    for item in news.collect_explicit_reports(URLS[:2], DAY, now=NOW):
        assert item["forced"] is True and "breaking_window" not in item
        with pytest.raises(ValueError, match="stale"):
            news.validate_report({**item, "forced": False}, DAY, now=NOW)
        with pytest.raises(ValueError, match="attributed full-text"):
            news.validate_report({**item, "forced": False, "published_at": NOW.isoformat()}, DAY, now=NOW)
        for change in ({"author": ""}, {"text": "Short"}, {"url": "https://unapproved.example/story"},
                       {"publisher": "Another outlet"}, {"published_at": (NOW + timedelta(seconds=1)).isoformat()}):
            with pytest.raises(ValueError):
                news.validate_report({**item, **change}, DAY, now=NOW)
        with pytest.raises(ValueError, match="today"):
            news.validate_report(item, "2026-12-01", now=NOW)


def test_marked_forced_preview_cannot_publish_through_normal_reuse(runner, monkeypatch):
    monkeypatch.setenv("REUSE_EVENING_ARTIFACT", "true")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    runner["validate_artifact"].return_value = {"script": {"sources": [{"url": URLS[0], "forced": True}]}}
    with pytest.raises(ValueError, match="forced preview must be published with source_urls"):
        job.main()
    runner["defer"].assert_not_called()
    runner["reserve_forced"].assert_not_called()

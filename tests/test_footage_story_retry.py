from copy import deepcopy
from datetime import datetime
import json
from unittest.mock import Mock

import pytest

from tests.test_dated_price_writer import market_reports
from tests.test_single_source_forced import cnbc
from tools import daily_news_sources as news, evening_publish
from tools import run_evening_briefing_job as worker
from tools.footage_diagnostics import CONCRETE_QUERY_RULE, format_failure, log_failure, warn_abstract_queries
from tools.reel_checkpoint import pack, unpack
from tools.reel_editorial_retry import record_rejected_story, rejected_stories
from tools.tech_video_editor import digest
from tools.tech_video_review import VisualPlanRejected

DAY = "2026-12-08"
NOW = datetime.fromisoformat(DAY + "T19:00:00-05:00")
NO_CLIP = "Scene 1: no visually relevant licensed clip within the search budget"


def reports(edition="daily_news", topic="nano-banana"):
    return [{"edition": edition, "id": f"s{i}", "url": f"https://example.test/{topic}/{i}",
             "title": f"{topic} {i}", "newsroom": owner, "published_at": NOW.isoformat(),
             "text": f"Article about {topic}."} for i, owner in enumerate(("Ars Technica", "TechCrunch"))]


def draft(sources, query="single element"):
    return {"date": DAY, "edition": sources[0]["edition"], "version": worker.VERSION,
            "sources": sources, "title": sources[0]["title"], "narration": "The report.",
            "scenes": [{"visual_query": query}], "fact_review": dict.fromkeys(
                ("supported", "natural_spoken", "coherent", "visuals_relevant"), True)}


@pytest.fixture
def runner(monkeypatch, tmp_path):
    from tools import delivery_queue, evening_sources, reel_checkpoint

    for name in ("REEL_SLOT", "REEL_EDITION", "REUSE_EVENING_ARTIFACT", "NEWS_SINGLE_SOURCE",
                 "NEWS_REPLACE_QUEUED", "NEWS_SOURCE_URLS", "DELIVERY_QUEUE_ID", "REPLAY_EVENING",
                 "REPLAY_SOURCE_RUN", "UPLOAD_YOUTUBE", "PUBLISH_EVENING", "EVENING_PILOT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"EDITORIAL_DATE": DAY, "REEL_EDITION": "daily_news",
                        "CRONISPHERE_PUBLIC_URL": "https://publisher.example", "SCHEDULED_POST_SECRET": "fake",
                        "GITHUB_TOKEN": "fake", "GITHUB_EVENT_NAME": "workflow_dispatch"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker, "datetime", Mock(now=Mock(return_value=NOW)))
    monkeypatch.setattr(worker, "recent_story_context", Mock(return_value=[]))
    monkeypatch.setattr(worker, "published_peer_context", Mock(return_value=("", [])))
    monkeypatch.setattr(evening_sources, "validate_source", Mock())
    monkeypatch.setattr("tools.evening_script.validate_draft", lambda script, *args: script)
    ledger = Mock(read=Mock(return_value=(None, None)), recent_assets=Mock(return_value=[]))
    monkeypatch.setattr(evening_publish, "ledger_for", Mock(return_value=ledger))
    monkeypatch.setattr(delivery_queue, "DeliveryQueue", Mock(return_value=ledger))
    monkeypatch.setattr(delivery_queue, "request", Mock(return_value=None))
    monkeypatch.setattr(reel_checkpoint, "restore", Mock())
    monkeypatch.setattr(news, "collect_fresh_reports", Mock())
    render = Mock(side_effect=VisualPlanRejected(NO_CLIP))
    writer = Mock(side_effect=lambda sources, *args, **kwargs: draft(sources))
    monkeypatch.setattr(worker, "render", render)
    monkeypatch.setattr(worker, "build_script", writer)
    monkeypatch.setattr(worker.requests, "post", Mock(side_effect=AssertionError("No network")))
    return render, writer


def retain(tmp_path, sources):
    edition = sources[0]["edition"]
    folder = tmp_path / "output" / (edition if edition.startswith("tech_") else "evening_briefing")
    folder.mkdir(parents=True)
    worker.dump(folder / "script.json", draft(sources))
    worker.dump(folder / "sources.json", sources)
    worker.dump(folder / "visual_revision.json",
                {"date": DAY, "state": "revised", "sources_sha256": digest(sources)})
    return folder


@pytest.mark.parametrize("edition,slot", [("tech_files", "news"), ("daily_news", "hot"),
                                             ("daily_news", "news"), ("tech_backup", "news")])
def test_exhausted_story_is_recorded_for_each_supported_edition(runner, tmp_path, monkeypatch, edition, slot):
    monkeypatch.setenv("REEL_SLOT", slot)
    monkeypatch.setenv("REEL_EDITION", edition)
    sources = reports(edition)
    folder = retain(tmp_path, sources)
    with pytest.raises(VisualPlanRejected, match="within the search budget"):
        worker.main()
    assert rejected_stories(folder, DAY) == [{"reason": "visual: " + NO_CLIP,
                                              "urls": [item["url"] for item in sources]}]
    renderer, writer = runner
    renderer.assert_called_once()
    writer.assert_not_called()
    news.collect_fresh_reports.assert_not_called()


@pytest.mark.parametrize("mode", ["queued", "replay", "forced"])
def test_pinned_stories_are_not_visually_rejected(runner, tmp_path, monkeypatch, mode):
    from tools import delivery_queue

    sources = reports()
    folder = retain(tmp_path, sources)
    script = draft(sources)
    if mode == "forced":
        monkeypatch.setenv("NEWS_SOURCE_URLS", " ".join(item["url"] for item in sources))
        monkeypatch.setattr(news, "parse_source_urls", Mock(return_value=[item["url"] for item in sources]))
        monkeypatch.setattr(news, "collect_explicit_reports", Mock(return_value=sources))
    elif mode == "replay":
        script["replay"] = True
        worker.dump(folder / "script.json", script)
        monkeypatch.setenv("REPLAY_EVENING", "true")
        monkeypatch.setattr("tools.reel_replay.validate_replay_source", Mock())
    else:
        queued = {"id": DAY + "-news", "slot": "news", "date": DAY, "script": script}
        delivery_queue.request.return_value = queued
        monkeypatch.setattr(evening_publish, "validate_queued_source", Mock())
    with pytest.raises(VisualPlanRejected):
        worker.main()
    assert rejected_stories(folder, DAY) == []


def test_checkpoint_switches_to_new_reporting_with_its_own_revision(runner, tmp_path, monkeypatch):
    old, new = reports(), reports(topic="handheld-console")
    folder = retain(tmp_path, old)
    record_rejected_story(folder, DAY, old, "visual: " + NO_CLIP)
    archive = tmp_path / "checkpoint.zip"
    assert pack(folder, archive, "fixture")
    backup = tmp_path / "previous-run"
    folder.rename(backup)
    monkeypatch.setattr("tools.reel_checkpoint.restore", lambda kind, day, dest, **options: unpack(archive.read_bytes(), dest, "fixture"))
    news.collect_fresh_reports.return_value = new
    renderer, writer = runner
    with pytest.raises(VisualPlanRejected):
        worker.main()
    assert news.collect_fresh_reports.call_args.kwargs["excluded_urls"] == {item["url"] for item in old}
    assert [call.args[0] for call in writer.call_args_list] == [new, new]
    assert renderer.call_count == 2 and all(call.args[0]["sources"] == new for call in renderer.call_args_list)
    marker = json.loads((folder / "visual_revision.json").read_text())
    assert marker["state"] == "revised" and marker["sources_sha256"] == digest(new)


@pytest.mark.parametrize("reasons, expected", [
    (["visual: first", "visual: second"], "Footage unavailable for 2 stories today; slot left unpublished"),
    (["visual: first", "editorial", "editorial", "editorial"], "Rejected 4 stories today; slot left unpublished"),
])
def test_caps_stop_before_source_selection(runner, tmp_path, reasons, expected):
    sources = reports()
    folder = retain(tmp_path, sources)
    for index, reason in enumerate(reasons):
        record_rejected_story(folder, DAY, sources if not index else reports(topic=str(index)), reason)
    with pytest.raises(RuntimeError, match=expected):
        worker.main()
    news.collect_fresh_reports.assert_not_called()
    for collaborator in runner:
        collaborator.assert_not_called()


def diagnostic_rows():
    return ([{"query": "tablet screen", "broadened": False, "returned": 12, "eligible": 1,
              "too_short": 6, "providers": ["pexels"]}],
            [{"provider": "pexels", "query": "tablet screen", "accepted": False,
              "failure_type": "VisualPlanRejected", "reason": "A coin is shown instead of the tablet.",
              "source_url": "https://example.test/video?secret=opaque"}])


def test_revision_reads_failed_scene_queries_and_reasons(runner, tmp_path):
    renderer, writer = runner
    searches, attempts = diagnostic_rows()
    scene = tmp_path / "visual_review" / "scene_1"
    scene.mkdir(parents=True)
    worker.dump(scene / "searches.json", searches)
    worker.dump(scene / "attempts.json", attempts)
    renderer.side_effect = [VisualPlanRejected(NO_CLIP), {"passed": True}]
    assert worker.render_with_visual_recovery(draft(reports()), tmp_path) == {"passed": True}
    instruction = writer.call_args.kwargs["correction"]
    assert CONCRETE_QUERY_RULE in instruction and "new concrete physical-noun queries" in instruction
    assert all(token in instruction for token in ("tablet screen", '"returned": 12', '"eligible": 1',
                                                  "A coin is shown instead of the tablet."))


def test_diagnostics_are_bounded_redacted_and_written_to_summary(tmp_path, monkeypatch, capsys):
    searches, attempts = diagnostic_rows()
    attempts[0]["reason"] += " Bearer fake-pexels-key " + "x" * 350
    monkeypatch.setenv("PEXELS_API_KEY", "fake-pexels-key")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    original = deepcopy((searches, attempts))
    kwargs = {"search_errors": ["Timeout"], "limited_providers": ["pexels"], "skipped_for_limit": 2}
    block = format_failure(1, searches, attempts, **kwargs)
    assert len(block.splitlines()) == 5 and block.endswith("::endgroup::")
    assert all(text in block for text in ("returned=12", "provider=pexels", "search_errors=Timeout", "skipped_for_limit=2"))
    assert "fake-pexels-key" not in block and "opaque" not in block
    assert (searches, attempts) == original
    assert len(format_failure(1, searches * 100, attempts * 100)) <= 6000
    log_failure(1, searches, attempts, **kwargs)
    assert block in capsys.readouterr().out
    assert "Footage diagnostics scene 1" in (tmp_path / "summary").read_text()


def test_abstract_query_is_advisory_and_selection_logs_both_pools(capsys):
    warnings = []
    warn_abstract_queries([{"visual_query": "synthid watermark identified"},
                           {"visual_query": "person tapping tablet screen"}], warnings)
    assert [warning["query"] for warning in warnings] == ["synthid watermark identified"]
    assert "Abstract visual query: synthid watermark identified" in capsys.readouterr().out
    from tests.test_entity_cooldown import NOW as selection_now, candidates, receipt

    pair = news.select_reports(candidates(), recent_stories=[receipt()], now=selection_now)
    assert all("mower" in source["title"] for source in pair)
    line, = [line for line in capsys.readouterr().out.splitlines() if line.startswith("Selection:")]
    assert "mower" in line.split(" | ")[0]
    assert "NVIDIA" in line and "(cooled=yes)" in line and "(cooled=no)" in line


def test_packaging_prompt_and_warnings_are_persisted(tmp_path, monkeypatch, market_reports):
    from tests.test_dated_price_writer import configure_writer
    from tests.test_single_source_forced import DAY as STORY_DAY, story_inputs
    from tools import evening_script

    narration, metadata = story_inputs(market_reports)
    verdict = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True), "issues": []}
    writer = configure_writer(monkeypatch, [narration, metadata, verdict])
    monkeypatch.setattr("tools.footage_diagnostics.warn_abstract_queries",
                        lambda scenes, warnings: warn_abstract_queries([{"visual_query": "single element"}], warnings))
    evening_script.build_script(market_reports, STORY_DAY, tmp_path)
    assert CONCRETE_QUERY_RULE in writer.call_args_list[1].kwargs["system"]
    warnings = json.loads((tmp_path / "packaging_warnings.json").read_text())
    assert any(w["check"] == "abstract_visual_query" and w["query"] == "single element" for w in warnings)

"""Regressions from failed runs and published-footage audits, Oct 31–Nov 1."""
from datetime import datetime
import json
import os
from unittest.mock import Mock, patch

import pytest

from tools.evening_script import EditorialRejected, source_digit_spelling


def test_failed_doordash_quantity_is_normalized_without_changing_value():
    sentence = "That is a tiny share compared with nearly one billion orders in last quarter."
    assert source_digit_spelling(sentence, "DoorDash processed nearly 1 billion orders.") == sentence.replace("one", "1")
    for unrelated in ("1 million orders", "11 billion orders", "1.5 billion orders", "0.1 billion orders"):
        assert source_digit_spelling(sentence, unrelated) == sentence
    compound = "The company processed twenty one billion orders."
    assert source_digit_spelling(compound, "It processed 1 billion orders.") == compound


def test_queued_record_breaking_story_is_not_mistaken_for_breaking_news():
    from tools.evening_script import has_immediate_time_wording
    assert not has_immediate_time_wording("A record-breaking hack linked to North Korea.")
    assert not has_immediate_time_wording("A record‑breaking hack.")
    for text in ("Breaking news: a hack.", "It happened today.", "The company just announced a change."):
        assert has_immediate_time_wording(text)


def test_queued_record_breaking_story_resumes_exact_approved_narration(tmp_path):
    from tools.evening_script import VERSION
    from tools.run_evening_briefing_job import restore_queue_script, resume_script
    sources = [{"id": "s0", "url": "https://example.org/original"}]
    script = {"date": "2026-10-30", "edition": "tech_backup", "version": VERSION, "sources": sources,
              "title": "A record-breaking hack occurred.", "narration": "A record-breaking hack occurred.",
              "fact_review": {"supported": True, "natural_spoken": True, "coherent": True,
                              "visuals_relevant": True, "issues": [], "narration_issues": []}}
    queued = {"id": "2026-10-30-origins", "date": script["date"], "script": script}
    restore_queue_script(tmp_path, queued)
    with patch("tools.reel_replay.validate_replay_source"), patch("tools.evening_script.validate_draft", return_value=script):
        resumed = resume_script(tmp_path, script["date"], "tech_backup", replay=True, original_sources=sources)
    assert resumed["narration"] == script["narration"]
    assert resumed["replay"] is True
    assert resumed["delivery_queue_id"] == queued["id"]


def test_unrelated_agent_stories_are_not_paired_as_one_development():
    from tools.daily_news_sources import select_reports
    reports = [
        {"title": "Basically no one is using AI agents for their DoorDash orders", "newsroom": "Ars Technica", "url": "https://example.org/a", "text": "Agents place orders."},
        {"title": "Zest’s new AI agent finds restaurants and books reservations over text", "newsroom": "TechCrunch", "url": "https://example.org/b", "text": "Agents book reservations."},
    ]
    with pytest.raises(RuntimeError, match="unrelated"):
        select_reports(reports)
    corroboration = {**reports[1], "title": "DoorDash sees little demand for automated orders", "url": "https://example.org/c"}
    assert {s["url"] for s in select_reports([*reports, corroboration])} == {reports[0]["url"], corroboration["url"]}
    with pytest.raises(RuntimeError, match="unrelated"):
        select_reports([*reports, corroboration], excluded_urls=[corroboration["url"]])


def test_failed_gaming_pair_is_rejected_but_shared_named_product_is_valid():
    from tools.daily_news_sources import select_reports
    reports = [
        {"title": "New Zelda and GTA represent a games industry that no longer exists", "newsroom": "The Verge", "url": "https://example.org/a", "text": "The games industry is changing."},
        {"title": "Anthropic updates Claude to stop it from recreating existing video games", "newsroom": "Engadget", "url": "https://example.org/b", "text": "Claude has new restrictions."},
    ]
    with pytest.raises(RuntimeError, match="unrelated"):
        select_reports(reports)
    matching = {**reports[0], "title": "Claude changes rules on reproducing games", "url": "https://example.org/c"}
    assert {s["url"] for s in select_reports([*reports, matching])} == {reports[1]["url"], matching["url"]}


@pytest.mark.parametrize("failure,replay,remember", [(EditorialRejected("bad facts"), False, True),
    (EditorialRejected("bad facts"), True, False), (RuntimeError("provider timeout"), False, False)])
def test_retries_remember_only_exhausted_live_content(tmp_path, failure, replay, remember):
    from tools.reel_editorial_retry import rejected_urls, write_story
    writer = Mock(side_effect=failure)
    sources = [{"edition": "tech_files", "url": "https://example.org/a"}]
    with pytest.raises(type(failure)):
        write_story(writer, sources, "2026-11-01", tmp_path, replay=replay)
    writer.assert_called_once()  # No new model loop in the same runner.
    assert rejected_urls(tmp_path, "2026-11-01") == ({sources[0]["url"]} if remember else set())
    assert not rejected_urls(tmp_path, "2026-11-02")
    if remember:
        from tools.reel_checkpoint import pack, unpack
        archive = tmp_path / "checkpoint.zip"
        pack(tmp_path, archive, "fixture")
        unpack(archive.read_bytes(), tmp_path / "restored", "fixture")
        assert rejected_urls(tmp_path / "restored", "2026-11-01") == {sources[0]["url"]}


@pytest.mark.parametrize("existing_intent", [False, True])
def test_exhausted_origins_recovery_preserves_intent_or_reports_missing_history(tmp_path, monkeypatch, existing_intent):
    from tools import run_tech_history_job as runner
    from tools.tech_history import CatalogExhausted
    monkeypatch.chdir(tmp_path)
    for key, value in {"CRONISPHERE_PUBLIC_URL": "https://publisher.example", "SCHEDULED_POST_SECRET": "fixture",
                       "GITHUB_TOKEN": "fixture", "PUBLISH_HISTORY": "true", "RECOVER_HISTORY": "true",
                       "EDITORIAL_DATE": "2026-10-31", "GITHUB_EVENT_NAME": "workflow_dispatch"}.items():
        monkeypatch.setenv(key, value)
    ledger = Mock(read=Mock(return_value=({"state": "publishing"} if existing_intent else None, None)))
    with patch.object(runner, "datetime", Mock(now=Mock(return_value=datetime(2026, 11, 1, 1, 30)))), \
         patch("tools.delivery_queue.request", return_value=None), \
         patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch("tools.reel_checkpoint.restore"), \
         patch("tools.tech_history.select_episode", side_effect=CatalogExhausted("exhausted")) as select, \
         patch.object(runner, "run_tech_backup") as backup, \
         patch.object(runner, "wait_for_deployment"), \
         patch.object(runner, "wait_for_publication") as receipt, \
         patch.object(runner.requests, "post", return_value=Mock(status_code=202, json=Mock(return_value={"job_id": "original"}))) as post:
        if existing_intent:
            runner.main()
        else:
            with pytest.raises(CatalogExhausted):
                runner.main()
    if existing_intent:
        select.assert_not_called()
        backup.assert_not_called()
        receipt.assert_called_once()
        assert post.call_args.kwargs["json"]["recovery"] is True
    else:
        backup.assert_not_called()
        post.assert_not_called()


def test_backup_passes_archived_mode_and_restores_environment(monkeypatch):
    from tools.run_tech_history_job import run_tech_backup
    monkeypatch.setenv("REPLAY_EVENING", "false")
    def check():
        assert os.environ["REPLAY_EVENING"] == "true"
        assert os.environ["REEL_EDITION"] == "tech_backup"
    with patch("tools.run_evening_briefing_job.main", side_effect=check):
        run_tech_backup("2026-10-31", True, replay=True)
    assert os.environ["REPLAY_EVENING"] == "false"


def test_creative_assignment_is_stable_balanced_bounded_and_excludes_replays():
    from tools.reel_creative import assignment
    for edition in ("tech_files", "tech_backup", "daily_news", "after_close"):
        variants = [assignment(f"2026-11-{day:02}", edition)["variant"] for day in range(2, 16)]
        assert variants.count("control") == variants.count("concrete_opening") == 7
    assert assignment("2026-11-02", "daily_news") == assignment("2026-11-02", "daily_news")
    assert assignment("2026-11-02", "daily_news", replay=True) is None
    assert assignment("2026-11-16", "daily_news") is None
    assert assignment("2026-11-01", "daily_news") is None


def test_wrong_published_visuals_no_longer_satisfy_search_plans():
    from tools.evening_render import query_plan
    from tools.reel_visuals import representative
    login = query_plan("computer processor", "Reddit is testing new login requirements.")
    assert all(representative("Website browser with a login screen", anchors) for _, anchors in login)
    assert not any(representative("CPU installation on a motherboard", anchors) for _, anchors in login)
    world = query_plan("gaming monitor", "Google Genie 3 generates interactive worlds.")
    assert all(representative("Game development in a game engine editor", anchors) for _, anchors in world)
    assert not any(representative("Mario Kart video game on a gaming monitor", anchors) for _, anchors in world)

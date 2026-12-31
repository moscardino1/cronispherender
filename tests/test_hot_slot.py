from datetime import datetime, time, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from tests.test_forced_news_sources import DAY, NOW, URLS, runner, save_preview
from tests.test_reel_pacing import clock
from tests.test_reel_queue_drain import CONFIG, State, drain, episode
from tools import delivery_queue, evening_publish, reel_checkpoint, reel_pacing, tech_history_state
from tools import run_evening_briefing_job as job
from tools.daily_news_sources import repeated_story
from tools.publishing_window import TZ, slot_for, slot_time
from tools.reel_delivery_policy import stale_news
from tools.evening_script import repair_narration_limits, spoken_opening_warning, copied_words_by_source, copy_tokens
from tools.video_briefing import numbers

ROOT = Path(__file__).resolve().parents[1]
NOW_ET = NOW.astimezone(TZ)
HOT = f"{DAY}-hot"
NEWS = f"{DAY}-news"


def _limit_sources_and_claims():
    copied = " ".join(f"reportedword{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(30))
    opening = ("Company A said its 1 new chip reached developers this week, while engineers "
               "at the company described the design, the testing process, the release schedule, "
               "the software support, and the customers waiting for access.")
    claims = [
        {"text": opening, "evidence": [{"source_id": "a", "evidence_id": "a1"}]},
        {"text": "It costs 2 dollars to test.", "evidence": [{"source_id": "a", "evidence_id": "a2"}]},
        {"text": "Engineers used 3 sites.", "evidence": [{"source_id": "a", "evidence_id": "a3"}]},
        {"text": "The trial had 4 stages.", "evidence": [{"source_id": "b", "evidence_id": "b1"}]},
        {"text": f"Partners expected 5 units, {copied}, and prepared a launch.",
         "evidence": [{"source_id": "b", "evidence_id": "b2"}]},
    ]
    sources = [
        {"id": "a", "newsroom": "Alpha", "text": "A chip release with 1 launch, 2 dollars in testing, and 3 sites."},
        {"id": "b", "newsroom": "Beta", "text": f"The trial had 4 stages. Partners expected 5 units, {copied}, and prepared a launch."},
    ]
    return sources, claims


def test_hot_limit_repair_splits_opening_at_clause_without_losing_facts():
    sources, claims = _limit_sources_and_claims()
    text, edited = repair_narration_limits(" ".join(c["text"] for c in claims[:1]), sources, claims=claims[:1])
    assert not spoken_opening_warning(edited[0]["text"])
    assert len(edited) == 2
    assert edited[0]["evidence"] == edited[1]["evidence"]
    assert numbers(text) == numbers(claims[0]["text"])


def test_hot_limit_repair_trims_secondary_figures_with_claims():
    sources, claims = _limit_sources_and_claims()
    claims[-1]["text"] = "Partners expected 5 units."
    text, edited = repair_narration_limits(" ".join(c["text"] for c in claims), sources, claims=claims)
    assert len(numbers(text)) <= 4
    assert "1" in numbers(text) and "5" in numbers(text)
    assert len(edited) >= 4


def test_hot_limit_repair_deletes_redundant_copied_clause_without_model():
    sources, claims = _limit_sources_and_claims()
    claim = claims[-1]
    text, _ = repair_narration_limits(claim["text"], sources, claims=[claim])
    assert text != claim["text"]
    assert all(count <= 25 for _, count in copied_words_by_source(copy_tokens(text), sources))
    assert "5" in numbers(text)


def test_hot_limit_repair_combines_three_edits_and_never_invents_number(capsys):
    sources, claims = _limit_sources_and_claims()
    original = " ".join(c["text"] for c in claims)
    text, edited = repair_narration_limits(original, sources, claims=claims)
    assert not spoken_opening_warning(edited[0]["text"])
    assert len(numbers(text)) <= 4
    assert all(count <= 25 for _, count in copied_words_by_source(copy_tokens(text), sources))
    assert numbers(text) <= numbers(" ".join(s["text"] for s in sources))
    assert "before_words=" in capsys.readouterr().out


def test_schedule_and_workflow_add_hot_with_no_existing_time_changes():
    slots = CONFIG["slots"]
    assert len({slot["id"] for slot in slots}) == len(slots)
    assert {slot["id"]: slot["time"] for slot in slots if not slot.get("weekly")} == {
        "tech_files": "09:15", "hot": "11:30", "origins": "13:30", "news": "17:30",
    }
    assert next(slot for slot in slots if slot.get("weekly"))["time"] == "20:30"
    assert slot_time("hot") == time(11, 30)
    assert reel_pacing.gap() == timedelta(minutes=120)
    hot = next(slot for slot in slots if slot["id"] == "hot")
    assert (hot["workflow"], hot["ledger"], hot["checkpoint_kind"], hot["publish_input"]) == (
        "daily-hot-news.yml", "hot-news", "hot", "publish")
    workflow = yaml.load((ROOT / ".github/workflows" / hot["workflow"]).read_text(), Loader=yaml.BaseLoader)
    assert workflow["name"] == "Hot News" and "[preview]" in workflow["run-name"] and "[publish]" in workflow["run-name"]
    assert workflow["on"]["schedule"] == [{"cron": "30 11 * * *", "timezone": "America/Toronto"}]
    steps = workflow["jobs"]["evening-reel"]["steps"]
    env = next(step["env"] for step in steps if step.get("name") == "Source, write, render and publish")
    assert env["REEL_SLOT"] == "hot" and env["REEL_EDITION"] == "daily_news"
    assert env["HOT_WHITE_TRIAL_DATE"] == "${{ vars.HOT_WHITE_TRIAL_DATE }}"
    assert env["HOT_WHITE_REVIEW_INPUT"] == "${{ inputs.white_review_input }}"
    assert workflow["on"]["workflow_dispatch"]["inputs"]["white_review_input"]["default"] == "false"
    assert env["NEWS_STORY_CLAIMS"] == "${{ vars.NEWS_STORY_CLAIMS }}"
    brief = yaml.load((ROOT / ".github/workflows/daily-youtube-summary.yml").read_text(), Loader=yaml.BaseLoader)
    brief_env = next(step["env"] for step in brief["jobs"]["evening-reel"]["steps"]
                     if step.get("name") == "Source, write, render and publish")
    assert brief_env["NEWS_STORY_CLAIMS"] == env["NEWS_STORY_CLAIMS"]
    assert "HOT_WHITE_TRIAL_DATE" not in brief_env
    assert workflow["jobs"]["evening-reel"]["concurrency"] == brief["jobs"]["evening-reel"]["concurrency"]
    assert next(step["with"]["name"] for step in steps if step.get("uses") == "actions/download-artifact@v4").startswith("hot-news-")
    assert reel_checkpoint.key("hot", DAY).startswith(f"reel-work-hot-{DAY}-")
    assert "- Hot News" in (ROOT / ".github/workflows/retry-runner-failures.yml").read_text()


def test_slot_and_ledger_mapping_are_separate(monkeypatch):
    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "test/repo")
    assert [slot_for(edition) for edition in ("tech_files", "tech_backup", "after_close", "daily_news")] == [
        "tech_files", "origins", "news", "news"]
    assert slot_for("daily_news", "hot") == "hot"
    assert evening_publish.ledger_for("daily_news", "token", slot="hot")._path(DAY) == f"/contents/hot-news/{DAY}.json"
    assert evening_publish.ledger_for("daily_news", "token")._path(DAY) == f"/contents/evening-briefing/{DAY}.json"
    assert delivery_queue.DeliveryQueue._path(HOT) == f"/contents/reel-delivery-queue/{HOT}.json"
    with pytest.raises(ValueError, match="Invalid slot"):
        slot_for("tech_files", "hot")


@pytest.mark.parametrize("slot,peer_slot", [("news", "hot"), ("hot", "news")])
def test_both_news_slots_exclude_the_other_today_and_over_seven_days(monkeypatch, slot, peer_slot):
    record = {"state": "published", "title": "Nvidia CEO discusses Chinese spying allegations",
              "narration": "Reports describe an investigation.", "editorial_sources": [URLS[0]]}
    seen = []

    def ledger_for(edition, token, *, slot="news"):
        def read(day):
            seen.append((edition, slot, day))
            if edition == "daily_news" and slot == peer_slot:
                return record, "sha"
            return None, None
        return Mock(read=read)

    monkeypatch.setattr(evening_publish, "ledger_for", ledger_for)
    narration, urls = job.published_peer_context("token", DAY, "daily_news", slot=slot)
    assert narration == record["narration"] and urls == [URLS[0]]
    recent = job.recent_story_context("token", DAY, "daily_news", slot=slot)
    assert ("daily_news", slot, DAY) not in seen
    assert ("daily_news", peer_slot, "2026-11-25") in seen
    assert repeated_story({"url": URLS[1], "title": "Jensen Huang responds to China espionage allegations"}, recent)


@pytest.mark.parametrize("slot", ["hot", "news"])
def test_forced_approval_uses_slot_ledger_queue_and_reservation(runner, monkeypatch, slot):
    monkeypatch.setenv("REEL_SLOT", slot)
    monkeypatch.setenv("NEWS_SOURCE_URLS", ",".join(URLS[:2]))
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("REUSE_EVENING_ARTIFACT", "true")
    own_ledger = runner["ledger"].return_value
    other_ledger = Mock(read=Mock(return_value=({"state": "published"}, "peer-sha")))
    runner["ledger"].side_effect = lambda edition, token, **kwargs: (
        own_ledger if kwargs.get("slot", "news") == slot else other_ledger)
    from tools.white_story import FORMAT
    save_preview(Path("output/evening_briefing"), URLS[:2], presentation=None if slot == "hot" else FORMAT)
    assert job.main() == {"queued": True}
    assert runner["ledger"].call_args.kwargs == ({"slot": "hot"} if slot == "hot" else {})
    runner["queue"].return_value.read.assert_called_once_with(f"{DAY}-{slot}")
    assert runner["reserve_forced"].call_args.args == ("test", f"{DAY}-{slot}")
    assert runner["defer"].call_args.args[1:3] == (slot, DAY)
    other_ledger.read.assert_not_called()


def test_hot_uses_scout_enabled_daily_news_and_skips_occupied_hot_queue(runner, monkeypatch):
    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setenv("REEL_EDITION", "after_close")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    job.datetime.now.return_value = NOW_ET.replace(hour=11, minute=30)
    assert job.main() == {"published": False}
    assert runner["collect_fresh_reports"].call_args.args == (DAY, "daily_news")
    assert runner["restore"].call_args.args[0] == "hot"
    script = json.loads(Path("output/evening_briefing/script.json").read_text())
    assert script["slot"] == "hot"
    runner["collect_fresh_reports"].reset_mock()
    runner["queue"].return_value.read.return_value = (episode(DAY, "hot"), "sha")
    assert job.main()["reason"] == "already_queued"
    runner["collect_fresh_reports"].assert_not_called()


def test_hot_automatic_recovery_due_budget_and_expiry():
    config = {**CONFIG, "slots": [slot for slot in CONFIG["slots"] if slot["id"] == "hot"]}
    state = State([])
    now = NOW_ET.replace(hour=11, minute=30)
    assert drain.recover(state, now - timedelta(seconds=1), config)[0]["status"] == "not_due"
    assert drain.recover(state, now + timedelta(days=1), config, editorial_day=DAY)[0]["status"] == "stale_news_not_regenerated"
    assert state.sent == []
    assert drain.recover(state, now, config)[0]["status"] == "recovery_dispatched"
    assert state.sent == [{"publish": "true"}]
    queued = episode(DAY, "hot")
    assert drain.recover(State([queued]), now, config)[0]["status"] == "queued_for_window"
    assert stale_news(queued, now + timedelta(days=1, hours=1))
    run = {"id": 1, "conclusion": "failure", "head_branch": "main", "status": "completed",
           "created_at": now.isoformat(), "updated_at": now.isoformat()}
    assert CONFIG["max_attempts_per_slot_per_day"] == 3
    api = Mock(request=Mock(side_effect=lambda path, **kwargs: {"workflow_runs": [run] * 3} if path.endswith("/runs") else None))
    assert drain.recover(api, now + timedelta(hours=1), config)[0]["status"] == "attempt_budget_reached"


def test_hot_replacement_is_bound_to_its_slot_and_expiry(monkeypatch, tmp_path):
    hot = {**episode(DAY, "hot"), "script": {"title": "Automatic Hot"}}
    job.forced_news_preflight(DAY, None, hot, replace=True, now=NOW_ET, slot="hot")
    with pytest.raises(ValueError, match="not today's News"):
        job.forced_news_preflight(DAY, None, hot, replace=True, now=NOW_ET)
    with pytest.raises(ValueError, match="stale"):
        job.forced_news_preflight(DAY, None, hot, replace=True, now=NOW_ET + timedelta(days=2), slot="hot")
    with pytest.raises(ValueError, match="would collide"):
        job.forced_news_preflight(DAY, {"state": "published"}, hot, slot="hot", replace=True, now=NOW_ET)
    queue = Mock(read=Mock(return_value=(hot, "old-sha")))
    monkeypatch.setattr(delivery_queue, "DeliveryQueue", Mock(return_value=queue))
    monkeypatch.setattr(reel_pacing, "ready_at", Mock(return_value=None))
    (tmp_path / "script.json").write_text('{"slot":"hot","title":"Reviewed Hot"}')
    outcome = delivery_queue.defer(tmp_path, "hot", DAY, "token", replace=True, now=NOW_ET)
    assert outcome["replaced"] is True
    assert queue.write.call_args.args[0]["id"] == HOT and queue.write.call_args.args[1] == "old-sha"


def test_hot_confirmation_spaces_origins_and_forced_reservation_reaches_hot_watchdog(clock):
    actual = NOW_ET.replace(hour=11, minute=35)
    assert reel_pacing.ready_at("token", key=HOT, now=actual, reserve=True) is None
    reel_pacing.confirm("token", HOT, "media", now=actual)
    assert reel_pacing.ready_at("token", key=f"{DAY}-origins", now=actual.replace(hour=13, minute=30)) == actual + timedelta(minutes=120)

    reservation = reel_pacing.reserve_forced("token", HOT, now=actual)["reservation"]
    hot = {**episode(DAY, "hot"), "pacing_override": {"at": actual.isoformat()}}
    state = State([hot, episode(DAY, "origins")])
    state.records["/contents/reel-pacing/current.json"] = reservation
    assert drain.recover_due(state, actual, CONFIG)[0]["status"] == "queued_episode_dispatched"
    assert state.sent == [{"publish": "true", "queue_id": HOT}]


def test_render_passes_hot_slot_to_preview_and_reconcile(monkeypatch, tmp_path):
    import app as server

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(server, "_scheduled_authorized", lambda token: True)
    monkeypatch.setattr(evening_publish, "save_upload", Mock())
    validate = Mock(return_value={"quality": {"passed": True}})
    monkeypatch.setattr(evening_publish, "validate_artifact", validate)
    reconcile = Mock(return_value={"published": True})
    monkeypatch.setattr(evening_publish, "reconcile", reconcile)
    with server.app.test_client() as client:
        assert "hot" in client.get("/api/evening-briefing-capabilities").json["slots"]
        response = client.post(f"/api/evening-briefing-artifact?date={DAY}&edition=daily_news&slot=hot",
                               data={"file": (BytesIO(b"fixture"), "fixture")})
        assert response.status_code == 200 and validate.call_args.kwargs["slot"] == "hot"
        assert client.post(f"/api/evening-briefing-reconcile?date={DAY}&edition=daily_news&slot=hot").status_code == 200
        assert reconcile.call_args.kwargs["slot"] == "hot"


def test_reconcile_uses_exact_caption_to_distinguish_same_date_news(monkeypatch):
    marker = f"[Daily Brief: {DAY}]"
    hot_caption, news_caption = f"Hot story\n{marker}", f"Evening story\n{marker}"
    digest = sha256(hot_caption.encode()).hexdigest()
    ledger = Mock(read=Mock(return_value=({"state": "publishing", "marker": marker, "caption_digest": digest}, "sha")))
    monkeypatch.setattr(evening_publish, "HotLedger", Mock(return_value=ledger))
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "test")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "test")
    response = Mock(status_code=200, json=Mock(return_value={"data": [
        {"id": "evening-media", "caption": news_caption}, {"id": "hot-media", "caption": hot_caption}]}))
    monkeypatch.setattr(tech_history_state.requests, "get", Mock(return_value=response))
    assert evening_publish.reconcile(DAY, "token", edition="daily_news", slot="hot")["instagram_reel_media_id"] == "hot-media"
    assert ledger.write.call_args.args[1] == "sha"


def test_hot_deployment_gate_waits_for_slot_aware_render(monkeypatch):
    capabilities = {"artifact_upload": evening_publish.ARTIFACT_VERSION, "script_version": job.VERSION,
                    "publisher_busy": False}
    old = Mock(status_code=200, json=Mock(return_value=capabilities))
    new = Mock(status_code=200, json=Mock(return_value={**capabilities, "slots": ["news", "hot"]}))
    get = Mock(side_effect=[old, new])
    monkeypatch.setattr(job.requests, "get", get)
    monkeypatch.setattr(job.time, "sleep", Mock())
    job.wait_for_deployment("https://publisher.test", {}, slot="hot")
    assert get.call_count == 2


@pytest.mark.parametrize("already_covered", [False, True])
def test_render_publisher_keeps_hot_receipt_and_blocks_a_peer_duplicate(monkeypatch, tmp_path, already_covered):
    report = {"url": URLS[0], "title": "Bitcoin and loan rates"}
    script = {"slot": "hot", "edition": "daily_news", "title": report["title"], "narration": "Details.",
              "sources": [report], "delivery_queue_id": HOT}
    (tmp_path / "script.json").write_text(json.dumps(script))
    own = Mock(read=Mock(return_value=(None, None)), write=Mock(return_value="sha"))
    peer_record = {"state": "published", "editorial_sources": [report["url"]]} if already_covered else None
    peer = Mock(read=Mock(return_value=(peer_record, "peer-sha")))
    monkeypatch.setattr(evening_publish, "HotLedger", Mock(return_value=own))
    monkeypatch.setattr(evening_publish, "EveningLedger", Mock(return_value=peer))
    monkeypatch.setattr(evening_publish, "publication_guard", Mock())
    monkeypatch.setattr(evening_publish, "validate_artifact", Mock(return_value={
        "script": script, "video": "video", "cover": "cover", "caption": "Caption", "quality": {"sha256": "video-digest"}}))
    monkeypatch.setattr(delivery_queue, "request", Mock(return_value={**episode(DAY, "hot"), "script": script}))
    defer = Mock(return_value=None)
    monkeypatch.setattr(delivery_queue, "defer", defer)
    acknowledge = Mock()
    monkeypatch.setattr(delivery_queue, "acknowledge", acknowledge)
    confirm = Mock()
    monkeypatch.setattr(reel_pacing, "confirm", confirm)
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "fixture")
    post = Mock(return_value={"instagram_reel_media_id": "hot-media"})
    monkeypatch.setattr("tools.instagram_graph.publish_reel", post)
    if already_covered:
        with pytest.raises(ValueError, match="already covered"):
            evening_publish.publish(tmp_path, DAY, "token", slot="hot")
        post.assert_not_called()
        defer.assert_not_called()
    else:
        assert evening_publish.publish(tmp_path, DAY, "token", slot="hot")["instagram_reel_media_id"] == "hot-media"
        confirm.assert_called_once_with("token", HOT, "hot-media")
        acknowledge.assert_called_once_with("token", HOT, "hot-media")
        assert own.write.call_args.args[0]["caption_digest"] == sha256(b"Caption").hexdigest()
        peer.write.assert_not_called()


@pytest.mark.parametrize("overrides,expects_white", [
    ({}, True),
    ({"SCHEDULED_WHITE_STORY": "0"}, False),
    ({"GITHUB_ACTOR": "operator"}, False),
    ({"GITHUB_REF": "refs/heads/preview/hot"}, False),
    ({"EDITORIAL_DATE": DAY}, False),
    ({"REPLAY_SOURCE_RUN": "not-a-run"}, False),
    ({"REEL_SLOT": "news"}, False),
    ({"EVENING_PILOT": "true"}, False),
])
def test_hot_watchdog_format_selection_preserves_explicit_overrides(runner, monkeypatch, overrides, expects_white):
    from tools import reel_cover_colors, white_story

    env = {"REEL_SLOT": "hot", "GITHUB_EVENT_NAME": "workflow_dispatch",
           "GITHUB_ACTOR": "github-actions[bot]", "GITHUB_REF": "refs/heads/main",
           "PUBLISH_EVENING": "true", "REPLAY_SOURCE_RUN": "50873689228", "SCHEDULED_WHITE_STORY": "1"}
    for name, value in {**env, **overrides}.items():
        monkeypatch.setenv(name, value)
    plan = Mock(return_value={"fixture": "cover plan"})
    monkeypatch.setattr(reel_cover_colors, "plan", plan)
    runner["resume_script"].return_value = {"date": DAY, "edition": "daily_news", "slot": env["REEL_SLOT"],
                                             "title": "Reviewed", "narration": "Approved words.", "sources": []}
    runner["validate_artifact"].return_value = {"script": {"sources": []}}
    # A finished legacy checkpoint must not be reused on the fixed White path.
    folder = Path("output/evening_briefing")
    folder.mkdir(parents=True)
    (folder / "video_quality.json").write_text("{}")
    assert job.main() == {"queued": True}
    runner["restore_run"].assert_called_once()
    runner["write_story"].assert_not_called()
    runner["upload_artifact"].assert_not_called()
    if expects_white:
        runner["render_with_visual_recovery"].assert_called_once()
        script = runner["render_with_visual_recovery"].call_args.args[0]
        assert script["presentation"] == white_story.FORMAT
        assert script["white_story_meme_hold"] == white_story.EXTENDED_MEME_HOLD
        assert script["rotating_photo_card"] == {"fixture": "cover plan"}
        assert script["narration"] == "Approved words."
        plan.assert_called_once_with("test", DAY + "-hot")
        runner["prepare_white_story_opening"].assert_called_once()
        runner["validate_artifact"].assert_called_once()  # only after rendering again
    else:
        plan.assert_not_called()
        runner["prepare_white_story_opening"].assert_not_called()
        runner["render_with_visual_recovery"].assert_not_called()


def test_hot_watchdog_white_failure_cannot_fall_through_to_legacy(runner, monkeypatch):
    from tools.white_opening_preflight import OpeningVisualUnfilmable

    for name, value in {"REEL_SLOT": "hot", "GITHUB_ACTOR": "github-actions[bot]",
                        "GITHUB_REF": "refs/heads/main", "PUBLISH_EVENING": "true",
                        "REPLAY_SOURCE_RUN": "50873689228", "SCHEDULED_WHITE_STORY": "1"}.items():
        monkeypatch.setenv(name, value)
    runner["prepare_white_story_opening"].side_effect = OpeningVisualUnfilmable
    with pytest.raises(OpeningVisualUnfilmable):
        job.main()
    runner["render_with_visual_recovery"].assert_not_called()
    runner["defer"].assert_not_called()
    runner["upload_artifact"].assert_not_called()


def test_watchdog_same_day_hot_supplies_source_without_replay_or_date():
    config = {**CONFIG, "slots": [slot for slot in CONFIG["slots"] if slot["id"] == "hot"]}
    now = NOW_ET.replace(hour=17, minute=8)
    failed_at = (now - timedelta(hours=3)).isoformat()
    failed = {"id": 50873689228, "conclusion": "failure", "head_branch": "main", "status": "completed",
              "event": "workflow_dispatch", "created_at": failed_at, "updated_at": failed_at}
    state = State([])
    request = state.request
    state.request = lambda path, **kwargs: ({"workflow_runs": [failed]} if path.endswith("/runs")
                                            else request(path, **kwargs))
    assert drain.recover(state, now, config)[0]["status"] == "recovery_dispatched"
    assert state.sent == [{"publish": "true", "source_run_id": str(failed["id"])}]


def test_hot_watchdog_retains_existing_legacy_queue_format(runner, monkeypatch):
    from tools import reel_cover_colors

    script = {"delivery_queue_id": HOT, "date": DAY, "slot": "hot", "edition": "daily_news",
              "title": "Reviewed", "narration": "Approved words.", "sources": []}
    queued = {**episode(DAY, "hot"), "script": script, "source_run_id": "50910888588"}
    for name, value in {"REEL_SLOT": "hot", "GITHUB_ACTOR": "github-actions[bot]",
                        "GITHUB_REF": "refs/heads/main", "PUBLISH_EVENING": "true",
                        "DELIVERY_QUEUE_ID": HOT, "SCHEDULED_WHITE_STORY": "1"}.items():
        monkeypatch.setenv(name, value)
    plan = Mock()
    monkeypatch.setattr(reel_cover_colors, "plan", plan)
    runner["request"].return_value = queued
    runner["resume_script"].return_value = dict(script)
    runner["validate_artifact"].return_value = {"script": script}
    retain = Mock()
    monkeypatch.setattr(delivery_queue, "retain_validated_export", retain)
    assert job.main() == {"queued": True}
    retain.assert_called_once()
    rendered = runner["render_with_visual_recovery"].call_args.args[0]
    assert "presentation" not in rendered and rendered["narration"] == script["narration"]
    assert "rotating_photo_card" not in rendered
    assert queued["script"] == script and "presentation" not in queued["script"]
    plan.assert_not_called()
    runner["prepare_white_story_opening"].assert_not_called()

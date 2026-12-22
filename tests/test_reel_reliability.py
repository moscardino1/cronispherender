import base64
from copy import deepcopy
from datetime import datetime
import importlib.util
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import zipfile

import pytest

from tools.reel_checkpoint import pack, unpack, key
from tools.reel_speech import load, save
from tools.reel_formats import edition_for
from tools.evening_publish import TechFilesLedger, TechBackupLedger, EveningLedger, publication_guard
from tools.tech_history_state import HistoryLedger
from tools.daily_news_sources import validate_report
from tools.test_evening_briefing import reports, draft, artifact

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("delivery_recovery", ROOT / ".github/scripts/dispatch_due_reels.py")
delivery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery)
NOW = datetime.fromisoformat("2026-10-18T20:00:00+00:00")


def test_long_independent_clauses_are_split_without_changing_facts_or_evidence():
    from tools.evening_script import split_long_clauses, copy_tokens
    text = ("Because only one TPU can operate at a time, continuous workloads aren’t possible yet; "
            "the next satellites planned for 2027 will have more power and optical links to run multiple chips together.")
    evidence = [{"source_id": "s1", "evidence_id": "9"}, {"source_id": "s1", "evidence_id": "16"}]
    original = {"sentences": [{"text": text, "evidence": evidence}]}
    repaired = split_long_clauses(original)
    assert len(repaired["sentences"]) == 2
    assert all(len(s["text"].split()) <= 28 and s["evidence"] == evidence for s in repaired["sentences"])
    assert copy_tokens(" ".join(s["text"] for s in repaired["sentences"])) == copy_tokens(text)
    assert original["sentences"][0]["text"] == text
    quoted = {"sentences": [{"text": '"' + text + '"', "evidence": evidence}]}
    assert split_long_clauses(quoted) == quoted


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
def test_missing_checkpoint_footage_only_reuses_approval_for_identical_bytes(tmp_path, changed, legacy):
    import hashlib
    from tools.tech_video_review import restore_reviewed_clip
    video = tmp_path / "clip_00.mp4"
    approved = b"original reviewed video bytes"
    meta = {"stock_provider": "pexels", "stock_remote_id": "6775049", "stock_url": "https://pexels.com/video/6775049/",
            "stock_query": "Google headquarters"}
    if not legacy:
        meta["stock_video_url"] = "https://videos.pexels.com/approved.mp4"
    candidate = {"provider": "pexels", "remote_id": "6775049", "source_url": meta["stock_url"],
                 "video_url": "https://videos.pexels.com/approved.mp4"}
    def download(url, destination):
        destination.write_bytes(b"changed footage" if changed else approved)
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=[candidate]) as search, \
         patch("tools.youtube_daily._download_stock_video", side_effect=download), \
         patch("tools.tech_video_review.review_frames") as review:
        assert restore_reviewed_clip(video, meta, {"media_sha256": hashlib.sha256(approved).hexdigest()}) is not changed
    assert video.exists() is not changed
    assert not video.with_suffix(".restore.mp4").exists()
    assert search.call_count == int(legacy)
    review.assert_not_called()


def test_data_centers_alone_do_not_join_unrelated_ram_and_satellite_stories():
    from tools.daily_news_sources import select_reports
    with pytest.raises(RuntimeError, match="unrelated stories"):
        select_reports([source(title="Sam Altman says RAM belongs in a data center, not on your desk", newsroom="The Verge"),
                        source(title="Google's first data center satellite is online and writing poetry", newsroom="TechCrunch")])


def test_feed_matching_finds_corroboration_below_latest_articles_without_more_fetches(tmp_path, monkeypatch):
    import tools.daily_news_sources as collector
    feeds = [{"newsroom": f"Newsroom {i}", "host": f"news{i}.example", "url": f"https://news{i}.example/feed"} for i in range(2)]
    config_path = tmp_path / "feeds.json"
    config_path.write_text(json.dumps({"feeds": feeds, "max_articles_per_feed": 1}))
    monkeypatch.setattr(collector, "CONFIG", config_path)
    titles = [["Laptop battery endurance review"] * 5 + ["Binance hackers steal billions in crypto theft"],
              ["Robot camera installation guide"] * 5 + ["Binance suspends crypto withdrawals after hacker theft"]]
    entries = [SimpleNamespace(entries=[{"title": title, "link": f"https://news{i}.example/story{j}",
               "author": "Reporter", "published": "2026-10-18T12:00:00+00:00"} for j, title in enumerate(group)])
               for i, group in enumerate(titles)]
    with patch.object(collector, "read_public", return_value="Original technology reporting about a crypto security breach. " * 30) as fetch, \
         patch.object(collector.feedparser, "parse", side_effect=entries), \
         patch.object(collector, "article_body", side_effect=lambda html: html):
        reports = collector.collect_fresh_reports("2026-10-18", "tech_files", now=NOW)
    assert {r["url"] for r in reports} == {f"https://news{i}.example/story5" for i in range(2)}
    assert fetch.call_count == 4  # Two feeds, one full article per feed.


def source(**changes):
    return {"edition": "daily_news", "newsroom": "Ars Technica", "publisher": "Ars Technica",
            "author": "Reporter", "title": "AI chip security explained", "url": "https://arstechnica.com/security/story/",
            "published_at": "2026-10-17T22:00:00+00:00", "text": "Reporting on AI chip security and its implications. " * 30, **changes}


def test_weekend_sources_are_current_attributed_and_full_text():
    assert validate_report(source(), "2026-10-18", now=NOW)
    for change in [{"author": ""}, {"text": "A headline and excerpt"}, {"url": "https://unknown.example/story"},
                   {"published_at": "2026-10-18T21:00:00+00:00"}, {"published_at": "2026-10-15T20:00:00+00:00"}]:
        with pytest.raises(ValueError):
            validate_report(source(**change), "2026-10-18", now=NOW)


def test_weekday_news_window_does_not_expand_to_weekend_window():
    monday = datetime.fromisoformat("2026-10-19T20:00:00+00:00")
    with pytest.raises(ValueError, match="stale"):
        validate_report(source(), "2026-10-19", now=monday)
    assert validate_report(source(edition="tech_files"), "2026-10-19", now=monday)


def test_later_reel_prefers_a_coherent_pair_not_already_used_in_morning(tmp_path, monkeypatch):
    import tools.daily_news_sources as collector
    feeds = [{"newsroom": f"Newsroom {i}", "host": f"news{i}.example", "url": f"https://news{i}.example/feed"} for i in range(4)]
    config_path = tmp_path / "feeds.json"
    config_path.write_text(json.dumps({"feeds": feeds, "max_articles_per_feed": 1}))
    monkeypatch.setattr(collector, "CONFIG", config_path)
    titles = ["New semiconductor chip processor", "AI semiconductor chip production", "SSD storage capacity increases", "New hard drive storage capacity"]
    urls = [f"https://news{i}.example/story" for i in range(4)]
    entries = [SimpleNamespace(entries=[{"title": title, "link": url, "author": "Reporter", "published": "2026-10-18T12:00:00+00:00"}])
               for title, url in zip(titles, urls)]
    text = {url: (title + ". More original reporting describes this technology. ") * 25 for title, url in zip(titles, urls)}
    with patch.object(collector, "read_public", side_effect=lambda url: text.get(url, "feed")), \
         patch.object(collector.feedparser, "parse", side_effect=entries), \
         patch.object(collector, "article_body", side_effect=lambda html: html):
        reports = collector.collect_fresh_reports("2026-10-18", "daily_news", now=NOW,
                    previous_reel="The semiconductor chip processor explained.", excluded_urls=urls[:2])
    assert {report["url"] for report in reports} == set(urls[2:])


def test_all_three_slots_have_separate_publication_records_and_fallback_is_not_a_fourth():
    day = "2026-10-18"
    assert len({HistoryLedger._path(day), TechFilesLedger._path(day), EveningLedger._path(day)}) == 3
    assert TechBackupLedger._path(day) == HistoryLedger._path(day)
    with pytest.raises(ValueError):
        edition_for([source(), source(edition="tech_files")])


def test_morning_explainer_and_weekend_news_have_valid_time_guards():
    publication_guard("2026-10-18", edition="tech_files", now=datetime.fromisoformat("2026-10-18T12:15:00-04:00"))
    publication_guard("2026-10-18", edition="daily_news", now=NOW)
    with pytest.raises(ValueError):
        publication_guard("2026-10-18", edition="tech_files", now=datetime.fromisoformat("2026-10-18T09:14:59-04:00"))
    with pytest.raises(ValueError):
        publication_guard("2026-10-18", edition="tech_backup", now=datetime.fromisoformat("2026-10-18T13:29:59-04:00"))


def test_receiver_rejects_artifact_for_another_slot(artifact):
    from tools.evening_publish import validate_artifact
    with pytest.raises(ValueError, match="another daily reel slot"):
        validate_artifact(artifact, "2026-09-29", pilot=True, edition="tech_files")


def test_resume_uses_only_the_same_approved_script(draft, reports, tmp_path):
    from tools.evening_script import validate_draft
    from tools.run_evening_briefing_job import resume_script
    script = validate_draft(draft, reports, "2026-09-29")
    script["fact_review"] = {k: True for k in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script))
    assert resume_script(tmp_path, "2026-09-29", "after_close")["narration"] == script["narration"]
    assert resume_script(tmp_path, "2026-09-30", "after_close") is None
    assert resume_script(tmp_path, "2026-09-29", "tech_files") is None
    script["fact_review"]["supported"] = False
    path.write_text(json.dumps(script))
    assert resume_script(tmp_path, "2026-09-29", "after_close") is None


def test_packaging_retry_reuses_fresh_original_reports_and_rejects_wrong_slot_or_used_story(reports, tmp_path):
    from tools.run_evening_briefing_job import resume_reports
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(reports))
    assert resume_reports(tmp_path, "2026-09-29", "after_close") == reports
    assert resume_reports(tmp_path, "2026-09-30", "after_close") is None
    assert resume_reports(tmp_path, "2026-09-29", "tech_files") is None
    assert resume_reports(tmp_path, "2026-09-29", "after_close", excluded_urls=[reports[0]["url"]]) is None
    path.write_text('{"partial":true}')
    assert resume_reports(tmp_path, "2026-09-29", "after_close") is None


def test_exact_speech_cache_survives_retry_but_rejects_changed_words_voice_or_audio(tmp_path):
    audio = tmp_path / "narration.wav"
    audio.write_bytes(b"verified audio")
    words = [{"text": "Hello", "start": .1, "end": .4}]
    save(tmp_path, "Hello", "Andrew", audio, words)
    assert load(tmp_path, "Hello", "Andrew") == (audio, words)
    assert load(tmp_path, "Different words", "Andrew") is None
    assert load(tmp_path, "Hello", "Different voice") is None
    audio.write_bytes(b"partial replacement")
    assert load(tmp_path, "Hello", "Andrew") is None


def test_checkpoint_restores_stages_and_excludes_secrets_and_candidate_downloads(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "script.json").write_text('{"approved":true}')
    (folder / ".env").write_text("secret fixture")
    (folder / "visual_review").mkdir()
    (folder / "visual_review/candidate.mp4").write_bytes(b"unapproved candidate")
    (folder / "stock").mkdir()
    (folder / "stock/clip_00.mp4").write_bytes(b"accepted video")
    archive = tmp_path / "checkpoint.zip"
    assert pack(folder, archive, "fixture")
    restored = tmp_path / "restored"
    unpack(archive.read_bytes(), restored, "fixture")
    assert (restored / "script.json").read_text() == '{"approved":true}'
    assert (restored / "stock/clip_00.mp4").read_bytes() == b"accepted video"
    assert not (restored / ".env").exists()
    assert not (restored / "visual_review/candidate.mp4").exists()
    with pytest.raises(ValueError, match="fingerprint"):
        unpack(archive.read_bytes(), restored, "another-version")


@pytest.mark.parametrize("name", ["../escape.json", "/tmp/escape.json", "stock/../../.env"])
def test_checkpoint_never_extracts_paths_outside_its_working_directory(tmp_path, name):
    payload = BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr(name, b"x")
        archive.writestr("checkpoint.json", json.dumps({"key": "fixture", "files": {name: {"bytes": 1, "sha256": "wrong"}}}))
    with pytest.raises(ValueError, match="Unsafe"):
        unpack(payload.getvalue(), tmp_path / "restored", "fixture")
    assert not (tmp_path / "escape.json").exists()


def test_checkpoint_fingerprints_are_isolated_by_day_and_slot():
    assert len({key("news", "2026-10-18"), key("tech_files", "2026-10-18"), key("news", "2026-10-19")}) == 3


def config():
    c = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    c["slots"] = [slot for slot in c["slots"] if slot["id"] == "origins"]
    return c


def api_for(runs=(), record=None, backups=()):
    api = Mock()
    def request(path, **kwargs):
        if "/contents/" in path:
            return {"content": base64.b64encode(json.dumps(record).encode()).decode()} if record else None
        if path.endswith("/runs"):
            return {"workflow_runs": list(backups if "backup" in path else runs)}
        if path.endswith("/dispatches"):
            return {}
        raise AssertionError(path)
    api.request.side_effect = request
    return api


def run(**changes):
    return {"head_branch": "main", "status": "completed", "conclusion": "failure",
            "created_at": "2026-10-18T19:31:00Z", "updated_at": "2026-10-18T19:32:00Z", **changes}


def test_green_skip_does_not_count_as_confirmed_delivery():
    api = api_for([run(conclusion="success")])
    now = datetime.fromisoformat("2026-10-18T21:00:00+00:00")
    statuses = delivery.recover(api, now, config())
    assert statuses[0]["status"] == "recovery_dispatched"
    assert any(call.kwargs.get("method") == "POST" for call in api.request.call_args_list)


def test_published_slot_is_never_dispatched_again():
    api = api_for(record={"date": "2026-10-18", "state": "published", "instagram_reel_media_id": "42"})
    assert delivery.recover(api, NOW, config())[0]["status"] == "published"
    assert not any(call.kwargs.get("method") == "POST" for call in api.request.call_args_list)


def test_third_history_attempt_resumes_the_worker_that_knows_why_production_failed():
    api = api_for([run(id=41), run(id=42, created_at="2026-10-18T20:00:00Z", updated_at="2026-10-18T20:02:00Z")])
    now = datetime.fromisoformat("2026-10-18T22:00:00+00:00")
    status = delivery.recover(api, now, config())[0]
    assert status["workflow"] == "daily-tech-history.yml" and status["attempt"] == 3
    assert status["source_run_id"] == "42"


@pytest.mark.parametrize("runs,backups,status", [
    ([run(status="queued")], [], "already_running"),
    ([run(updated_at="2026-10-18T19:50:00Z")], [], "cooldown"),
    ([run(), run(), run()], [], "attempt_budget_reached"),
])
def test_recovery_respects_active_jobs_cooldown_and_daily_budget(runs, backups, status):
    api = api_for(runs, backups=backups)
    assert delivery.recover(api, NOW, config())[0]["status"] == status
    assert not any(call.kwargs.get("method") == "POST" for call in api.request.call_args_list)


def test_completed_previews_do_not_consume_attempts_or_supply_replay_source():
    previews = [run(id=i, display_title="[preview] Tech Origins") for i in range(1, 4)]
    api = api_for(previews)
    status = delivery.recover(api, NOW, config())[0]
    assert status["status"] == "recovery_dispatched"
    assert status["attempt"] == 1
    assert status["source_run_id"] is None


def test_running_preview_still_prevents_concurrent_lane_dispatch():
    api = api_for([run(status="in_progress", display_title="[preview] Tech Origins")])
    assert delivery.recover(api, NOW, config())[0]["status"] == "already_running"


def test_sixteen_ten_recovery_can_retry_the_fifteen_twenty_eight_failure():
    c = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    c["slots"] = c["slots"][:1]
    api = api_for([run(created_at="2026-10-21T19:25:00Z", updated_at="2026-10-21T19:28:00Z")])
    status = delivery.recover(api, datetime.fromisoformat("2026-10-21T20:10:00+00:00"), c)[0]
    assert status["status"] == "recovery_dispatched"
    assert status["attempt"] == 2


def test_schedule_has_four_daily_slots_and_no_48_times_daily_watchdog():
    c = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    assert [s["id"] for s in c["slots"] if not s.get("weekly")] == ["tech_files", "hot", "origins", "news"]
    news = (ROOT / ".github/workflows/daily-youtube-summary.yml").read_text()
    assert 'cron: "30 17 * * *"' in news
    watchdog = (ROOT / ".github/workflows/retry-runner-failures.yml").read_text()
    assert "11,41 * * * *" not in watchdog
    assert "dispatch_due_reels.py" in watchdog


def test_text_review_uses_existing_free_groq_with_actual_model_and_exclusions(monkeypatch):
    from tools.openrouter_client import review_json, review_request_budget
    monkeypatch.setenv("REVIEW_PRIMARY_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fixture-key")
    with patch("tools.groq_client.generate_json", return_value={"supported": True, "_review_model": "groq/qwen/qwen3.8-27b"}) as groq, \
         patch("tools.openrouter_client.requests.get") as discovery:
        with review_request_budget():
            result = review_json(system="Review", user="Evidence", exclude_models=["groq/openai/gpt-oss-120b"])
    assert result["_review_model"] == "groq/qwen/qwen3.8-27b"
    assert groq.call_args.kwargs["exclude_models"] == ["groq/openai/gpt-oss-120b"]
    assert groq.call_args.kwargs["include_model"] is True
    discovery.assert_not_called()


def test_grounded_sentences_bind_real_source_ids_before_packaging(reports):
    from tools.evening_script import grounded_narration
    candidate = {"sentences": [
        {"text": text, "evidence": [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]}
        for i, text in enumerate(["Bond yields weighed on stocks.", "Oil prices fell during the session.",
                                  "Markets faced borrowing pressure.", "Investors followed the close."])]}
    narration, claims = grounded_narration(candidate, reports)
    assert narration.startswith("Bond yields")
    assert claims[1]["evidence"][0]["quote"] in reports[1]["text"]
    candidate["sentences"][0]["evidence"][0]["source_id"] = "invented-source"
    with pytest.raises(ValueError, match="supplied"):
        grounded_narration(candidate, reports)


def test_software_security_plan_cannot_silently_turn_into_chip_footage():
    from tools.evening_render import query_plan
    from tools.evening_script import validate_new_visual_queries
    plan = query_plan("electronic chip close up", "An AI agent accessed websites with private credentials.")
    assert plan[0][0] == "website browser computer"
    with pytest.raises(ValueError, match="must name a subject"):
        validate_new_visual_queries({"title": "An AI agent accessed private websites", "scenes": [{"visual_query": "electronic chip close up",
            "narration": "An AI agent accessed websites with private credentials.", "headline": "Private website access"}]})
    assert query_plan("computer processor", "The processor handles data.")[0][0] == "computer processor"


def test_interactive_world_story_searches_real_creative_workflow_instead_of_hardware():
    from tools.evening_render import query_plan
    context = "Google released Genie 4. This AI model builds interactive scenes from text prompts."
    for query, narration in [
        ("computer processor", context),
        ("data center servers", "Users can type prompts to change the environment."),
        ("RAM memory modules", "Visual details can lose consistency as the simulation extends."),
        ("smartphone screen", "The tool is available to a limited group of testers."),
    ]:
        plan = query_plan(query, narration, context=context)
        assert plan[0][0] == "game development computer screen"
        assert query_plan(plan[0][0], narration, context=context) == plan
    assert query_plan("computer processor", "A processor handles the data.", context=context)[0][0] == "computer processor"


def test_wrong_physical_objects_cannot_pass_a_software_or_financial_scene_even_with_positive_review():
    from tools.tech_video_review import known_subject_mismatch
    from tools.evening_render import query_plan
    world = {"visual_contract": {"must_show": "A game development computer screen"}}
    printer = {"stock_title": "Modern 3d printing workshop with equipment"}
    assert known_subject_mismatch(world, printer)
    assert known_subject_mismatch(world, {"visual_review": {"verdict": {"score": 5, "evidence": [
        {"observation": "A 3D printer sits next to a tiny laptop."}]}}})
    assert not known_subject_mismatch(world, {"title": "Video game on a computer monitor"})
    assert not known_subject_mismatch({"visual_contract": {"must_show": "A 3D printer"}}, printer)
    query = query_plan("computer processor", "Anthropic filed its S-1 IPO prospectus.")[0][0]
    assert query == "reading financial report"
    assert known_subject_mismatch({"visual_contract": {"must_show": query}}, {"stock_title": "CPU close up"})


def test_weak_stock_title_can_reach_the_frame_gate_but_never_bypass_it(tmp_path):
    from tools.tech_video_review import select_reviewed_clip, VisualPlanRejected
    from tools.youtube_daily import DailyStory
    candidate = {"provider": "pexels", "remote_id": "42", "title": "A person at home",
                 "source_url": "https://www.pexels.com/video/42/", "video_url": "https://videos.pexels.com/42.mp4",
                 "author": "Camera operator", "license": "Pexels License", "license_url": "https://www.pexels.com/license/"}
    story = DailyStory("tech_history", "e-reader", "An e-reader.", [], "2026-10-18",
                       visual_queries=[("ebook reader", ("ebook",))])
    def download(url, target):
        target.write_bytes(b"candidate")
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=[candidate]), \
         patch("tools.youtube_daily._download_stock_video", side_effect=download), \
         patch("tools.youtube_daily._media_duration", return_value=20), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()), \
         patch("tools.tech_video_review.review_frames", side_effect=VisualPlanRejected("Wrong object")) as review:
        with pytest.raises(VisualPlanRejected):
            select_reviewed_clip(story, {"headline": "An e-reader", "visual_queries": story.visual_queries}, tmp_path, tmp_path / "stock", 0, 8, set())
    review.assert_called_once()


def test_each_scene_retries_new_candidates_instead_of_repeating_rejected_ones(tmp_path):
    from tools.tech_video_review import select_reviewed_clip, VisualPlanRejected
    from tools.youtube_daily import DailyStory
    base = {"provider": "pexels", "title": "USB cable connector", "author": "Camera operator",
            "license": "Pexels License", "license_url": "https://www.pexels.com/license/"}
    first = {**base, "remote_id": "1", "source_url": "https://www.pexels.com/video/1/", "video_url": "https://videos.pexels.com/1.mp4"}
    second = {**base, "remote_id": "2", "source_url": "https://www.pexels.com/video/2/", "video_url": "https://videos.pexels.com/2.mp4"}
    third = {**base, "remote_id": "3", "source_url": "https://www.pexels.com/video/3/", "video_url": "https://videos.pexels.com/3.mp4"}
    story = DailyStory("tech_history", "USB cable", "A USB cable.", [], "2026-10-19", visual_queries=[("USB cable", ("usb",))])
    scene = {"headline": "A USB cable", "visual_queries": story.visual_queries}
    from tools.tech_video_editor import digest
    def download(url, target):
        target.write_bytes(b"fixture video")
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=[first, second, third]) as search, \
         patch("tools.youtube_daily._download_stock_video", side_effect=download) as downloaded, \
         patch("tools.youtube_daily._media_duration", return_value=10), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()), \
         patch("tools.youtube_daily._record_stock_video_use"), \
         patch("tools.tech_video_review.review_frames", side_effect=[VisualPlanRejected("Wrong object"),
               VisualPlanRejected("Wrong object"), {"verdict": {"score": 4}, "scene": 0,
                   "scene_sha256": digest(scene), "media_sha256": "fixture"}]):
        _, _, meta = select_reviewed_clip(story, scene, tmp_path, tmp_path / "stock", 0, 6, set())
    assert meta["stock_remote_id"] == "3"
    assert search.call_count == 2
    assert [call.args[0] for call in downloaded.call_args_list] == [c["video_url"] for c in (first, second, third)]


def test_short_clip_covers_the_visible_scene_after_three_second_opening(tmp_path):
    import shutil
    import subprocess
    from PIL import ImageChops, ImageStat
    from tools.youtube_daily import _render_daily_stock_segment, _media_duration
    from tools.video_briefing import write_captions
    from tools.reel_credits import decoded_frame
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg required for actual timing verification")
    clip, audio = tmp_path / "six-seconds.mp4", tmp_path / "nine-seconds.wav"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)], check=True, capture_output=True)
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=9", str(audio)], check=True, capture_output=True)
    captions, output = tmp_path / "captions.ass", tmp_path / "scene.mp4"
    write_captions([{"text": "USB", "start": 0, "end": 9}], captions, post_style=True, story_layout=True)
    _render_daily_stock_segment(ffmpeg=ffmpeg, clip=clip, audio=audio, subtitles=captions, destination=output,
        duration=9, label="TEST", headline="A visible moving subject", date_label="", story_layout=True, hidden_lead_in=3)
    assert 8.9 <= _media_duration(output, ffprobe) <= 9.1
    # The final visible seconds must still move; appending frozen padding would
    # have the right duration but fail this check.
    difference = ImageChops.difference(decoded_frame(output, ffmpeg, 6.5), decoded_frame(output, ffmpeg, 8.5))
    assert sum(ImageStat.Stat(difference).mean) / 3 > .5


def test_independent_reports_of_one_event_outrank_unrelated_ai_vocabulary():
    from tools.daily_news_sources import select_reports
    candidates = [
        source(title="Anthropic gives outside AI watchdog employee-like access", newsroom="Ars Technica",
               text="AI models security access incident teams testing tools risks. " * 30),
        source(title="Hackers hit AI coding tool OpenCode", newsroom="TechCrunch",
               text="AI models security access incident teams testing tools risks. " * 30),
        source(title="Apple teases MacBook Pro event next week", newsroom="The Verge",
               text="The company announced a forthcoming launch for its computers. " * 30),
        source(title="Apple set to hold another product event", newsroom="Engadget",
               text="An invitation names the date of the next hardware presentation. " * 30),
    ]
    assert {s["newsroom"] for s in select_reports(candidates)} == {"The Verge", "Engadget"}


def test_problem_is_not_corroboration_for_coreweave_debt_and_robot_vacuums():
    from tools.daily_news_sources import select_reports
    candidates = [
        source(title="CoreWeave’s debt is becoming the whole AI industry’s problem", newsroom="The Verge"),
        source(title="Robot vacuums have a major privacy problem you should be aware of", newsroom="Engadget"),
    ]
    with pytest.raises(RuntimeError, match="refusing to combine unrelated stories"):
        select_reports(candidates)
    candidates += [
        source(title="Apple teases MacBook Pro event next week", newsroom="Ars Technica", url="https://apple-a.example/story"),
        source(title="Apple set to hold another product event", newsroom="TechCrunch", url="https://apple-b.example/story"),
    ]
    pair = select_reports(candidates)
    assert {s["newsroom"] for s in pair} == {"Ars Technica", "TechCrunch"}
    # Rejected or already-used sources must not re-enter just because they
    # are the only plausible pair. Keep the honest no-source failure.
    with pytest.raises(RuntimeError, match="refusing to combine unrelated stories"):
        select_reports(candidates, excluded_urls=[s["url"] for s in candidates[2:]])


@pytest.mark.parametrize("prefix", ["The", "New"])
def test_common_short_title_words_cannot_join_unrelated_sources(prefix):
    from tools.daily_news_sources import select_reports
    with pytest.raises(RuntimeError, match="refusing to combine unrelated stories"):
        select_reports([source(title=f"{prefix} CoreWeave debt problem", newsroom="The Verge"),
                        source(title=f"{prefix} robot vacuum privacy issue", newsroom="Engadget")])


def test_your_is_not_a_shared_subject_and_hacker_plural_forms_match():
    from tools.daily_news_sources import select_reports
    candidates = [
        source(title="A plug tracks your car without selling your data", newsroom="The Verge",
               text="New technology devices users report tests software product privacy tracking. " * 30),
        source(title="Disney found a way to buy Character.AI without buying its lawsuits", newsroom="Engadget",
               text="New technology devices users report tests software product privacy tracking. " * 30),
        source(title="A hacker broke into websites with AI agents", newsroom="Ars Technica",
               text="Security researchers investigated software attacks against several sites. " * 30),
        source(title="Hackers hit AI coding tool accounts", newsroom="TechCrunch",
               text="A breach exposed access credentials to criminals. " * 30),
    ]
    assert {s["newsroom"] for s in select_reports(candidates)} == {"Ars Technica", "TechCrunch"}


def test_software_findings_keep_story_context_instead_of_stock_exchange():
    from tools.evening_render import query_plan
    context = "Defensive AI agents stopped during a breach. Safety filters blocked malicious code analysis."
    with pytest.raises(ValueError, match="specific visible subject"):
        query_plan("stock exchange", "METR can publish findings without approval.", context=context)
    with pytest.raises(ValueError, match="specific visible subject"):
        query_plan("electronic chip", "Safety filters blocked the models from analyzing malicious code.")
    assert query_plan("computer processor", "The processor handles data.", context=context)[0][0] == "computer processor"
    assert query_plan("cryptocurrency phone", "The agent accessed a cryptocurrency wallet.", context=context)[0][0] == "cryptocurrency smartphone"


@pytest.mark.parametrize("subject", ["laptop", "computer", "keyboard", "smartphone", "router"])
def test_single_physical_subject_becomes_a_valid_search_without_an_llm_retry(subject):
    from tools.evening_render import query_plan
    assert 2 <= len(query_plan(subject)[0][0].split()) <= 6


def test_usb_catalog_reserves_its_supported_hot_plug_detail_for_the_ending():
    from tools.tech_history import load_catalog
    from tools.tech_video_editor import validate_scenes
    episode = next(e for e in load_catalog()["episodes"] if e["id"] == "usb-many-connectors")
    validate_scenes(episode["scenes"], episode["fact_notes"])
    assert "kept running" in episode["scenes"][2]["narration"]
    assert "while" not in episode["scenes"][1]["narration"]


@pytest.mark.parametrize("shorten", [False, True])
def test_clear_short_tech_script_uses_audio_duration_instead_of_a_word_floor(draft, reports, shorten):
    from tools.evening_script import validate_draft
    for report in reports:
        report["edition"] = "tech_files"
    # A 58-word script still undergoes the same evidence, editorial and actual
    # Measured audio and full-export checks. This is a length tolerance, not an approval.
    passages = [
        "Borrowing costs rose as cheaper oil offered investors some relief across the stock market.",
        "Investors watched bond yields because they affect borrowing costs for companies across the wider economy.",
        "Cheaper oil offered relief, but borrowing costs remained a concern for investors during the session.",
        "The next report could show whether borrowing costs change as investors assess the market.",
    ]
    for scene, passage in zip(draft["scenes"], passages):
        scene["narration"] = passage
    if shorten:
        draft["scenes"][2]["narration"] = "Cheaper oil offered relief, but borrowing costs still worried investors."
    script = validate_draft(draft, reports, "2026-09-29")
    assert len(script["narration"].split()) == (53 if shorten else 58)


def test_short_narration_is_not_rejected_for_its_duration(artifact):
    from tools.evening_publish import validate_artifact
    with patch("tools.video_briefing.verify_media", return_value={"duration": 25.5, "narration_duration": 19.5}):
        assert validate_artifact(artifact, "2026-09-29", pilot=True)["video"]


@pytest.mark.parametrize("total,narration,passes", [(30, 24, True), (39.8, 33.8, True), (40.1, 34.1, True), (50, 44, True), (100, 94, True), (40, 41, False)])
def test_upload_checks_measured_long_reel_including_the_ending(artifact, total, narration, passes):
    from tools.evening_publish import validate_artifact
    # The sender's quality duration is 30s. The receiver must use its measurement.
    with patch("tools.video_briefing.verify_media", return_value={"duration": total, "narration_duration": narration}):
        if passes:
            assert validate_artifact(artifact, "2026-09-29", pilot=True)["video"]
        else:
            with pytest.raises(ValueError, match="finite, positive, and consistent"):
                validate_artifact(artifact, "2026-09-29", pilot=True)


def test_short_grounded_writer_reaches_review_without_a_word_padding_retry(draft, reports, tmp_path, monkeypatch):
    from tools.evening_script import build_script
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "fixture/writer:free")
    for report in reports:
        report["edition"] = "tech_files"
    passages = [
        "Borrowing costs rose as cheaper oil offered investors some relief across the stock market.",
        "Investors watched bond yields because they affect borrowing costs for companies across the wider economy.",
        "Cheaper oil offered relief, but borrowing costs still worried investors.",
        "The next report could show whether borrowing costs change as investors assess the market.",
    ]
    writer = {"sentences": [{"text": text, "evidence": [{"source_id": f"s{i % 2}", "evidence_id": "0"}]}
                            for i, text in enumerate(passages)]}
    review = {k: True for k in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review.update(issues=[], narration_issues=[])
    with patch("tools.openrouter_client.generate_json", side_effect=[writer, draft, review]) as model:
        script = build_script(reports, "2026-09-29", tmp_path)
    assert len(script["narration"].split()) == 53
    assert model.call_count == 3
    assert script["fact_review"] == review


def test_receiver_cannot_accept_stills_as_narrated_scenes(artifact):
    from tools.evening_publish import validate_artifact
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality["scene_visuals"][0]["kind"] = "photo"
    path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="moving video"):
        validate_artifact(artifact, "2026-09-29", pilot=True)


def test_unfilmable_origins_checkpoint_retains_only_the_fallback_decision(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "production_failure.json").write_text('{"fallback":"tech_backup"}')
    (folder / "script.json").write_text('{"unfilmable":true}')
    archive = tmp_path / "checkpoint.zip"
    assert pack(folder, archive, "fixture")
    restored = tmp_path / "restored"
    unpack(archive.read_bytes(), restored, "fixture")
    assert (restored / "production_failure.json").exists()
    assert not (restored / "script.json").exists()


def test_afternoon_fallback_uses_its_slot_and_restores_worker_environment(monkeypatch):
    import os
    from tools.run_tech_history_job import run_tech_backup
    monkeypatch.setenv("REEL_EDITION", "after_close")
    monkeypatch.delenv("PUBLISH_EVENING", raising=False)
    def explainer():
        assert os.environ["REEL_EDITION"] == "tech_backup"
        assert os.environ["PUBLISH_EVENING"] == "true"
        assert os.environ["EDITORIAL_DATE"] == "2026-10-18"
        raise RuntimeError("fixture failure")
    with patch("tools.run_evening_briefing_job.main", side_effect=explainer):
        with pytest.raises(RuntimeError, match="fixture failure"):
            run_tech_backup("2026-10-18", True)
    assert os.environ["REEL_EDITION"] == "after_close"
    assert "PUBLISH_EVENING" not in os.environ


def test_known_wired_switch_is_not_reused_as_a_wireless_router():
    from tools.tech_video_review import known_subject_mismatch
    candidate = {"stock_provider": "pexels", "stock_remote_id": "7140937"}
    assert known_subject_mismatch({"visual_contract": {"must_show": "A recognizable Wi-Fi router"}}, candidate)
    assert not known_subject_mismatch({"visual_contract": {"must_show": "A wired network switch"}}, candidate)
    assert not known_subject_mismatch({"visual_contract": {"must_show": "A wireless router"}},
                                     {"provider": "pexels", "remote_id": "another-clip"})


def test_source_credits_keep_actual_report_date_instead_of_reel_date():
    from tools.evening_render import source_credits
    assert source_credits([source()])[0].startswith("Ars Technica / 2026-10-17\n")


@pytest.mark.parametrize("published", [True, False])
def test_shared_publisher_status_cannot_hide_a_confirmed_post_or_allow_a_duplicate(tmp_path, published):
    from tools.run_evening_briefing_job import wait_for_publication
    ledger = Mock()
    ledger.read.return_value = ({"state": "published", "instagram_reel_media_id": "42"} if published
                               else {"state": "publishing"}, "sha")
    response = Mock()
    response.json.return_value = {"job_id": "another-edition", "state": "running"}
    with patch("tools.run_evening_briefing_job.requests.get", return_value=response), \
         patch("tools.run_evening_briefing_job.time.sleep"):
        if published:
            assert wait_for_publication("https://publisher.example", {}, "our-job", ledger, "2026-10-18", tmp_path)["instagram_reel_media_id"] == "42"
            assert json.loads((tmp_path / "publication.json").read_text())["state"] == "published"
        else:
            with pytest.raises(RuntimeError, match="never republish blindly"):
                wait_for_publication("https://publisher.example", {}, "our-job", ledger, "2026-10-18", tmp_path)
            assert not (tmp_path / "publication.json").exists()


def test_real_failure_completion_resumes_its_checkpoint_instead_of_disappearing_in_cooldown():
    c = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    c["slots"] = c["slots"][:1]
    failed = run(id=40010851361, created_at="2026-10-23T19:22:05Z", updated_at="2026-10-23T19:25:30Z")
    now = datetime.fromisoformat("2026-10-23T19:25:40+00:00")
    assert delivery.recover(api_for([failed]), now, c)[0]["status"] == "cooldown"
    api = api_for([failed])
    status = delivery.recover(api, now, c, trigger_id=failed["id"])[0]
    assert status["status"] == "recovery_dispatched"
    sent = next(call.kwargs["body"] for call in api.request.call_args_list if call.kwargs.get("method") == "POST")
    assert sent["inputs"] == {"publish": "true", "source_run_id": "40010851361"}
    # A duplicate/old notification cannot interrupt a newer run or reopen a delivered slot.
    active = api_for([failed, run(id=40015239068, status="in_progress")])
    assert delivery.recover(active, now, c, trigger_id=failed["id"])[0]["status"] == "already_running"
    done = api_for(record={"date": "2026-10-23", "state": "published", "instagram_reel_media_id": "17962702902251499"})
    assert delivery.recover(done, now, c, trigger_id=failed["id"])[0]["status"] == "published"
    assert not any(call.kwargs.get("method") == "POST" for call in done.request.call_args_list)
    assert delivery.recover(api_for([failed]), now, c, trigger_id=123)[0]["status"] == "cooldown"
    retried = run(id=40015239068, created_at="2026-10-23T19:25:35Z", updated_at="2026-10-23T19:25:39Z")
    assert delivery.recover(api_for([failed, retried]), now, c, trigger_id=retried["id"])[0]["status"] == "cooldown"


@pytest.mark.parametrize("kind", ["origins", "news", "tech_files", "tech_backup"])
def test_selected_failure_restores_only_checksummed_stages_for_the_same_slot_and_day(tmp_path, monkeypatch, kind):
    from unittest.mock import MagicMock
    from tools.reel_checkpoint import restore_run
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    folder = tmp_path / "partial"
    folder.mkdir()
    (folder / "script.json").write_text('{"date":"2026-10-23","approved":true}')
    (folder / "narration.wav").write_bytes(b"saved audio bytes")
    (folder / "stock").mkdir()
    (folder / "stock/clip_00.mp4").write_bytes(b"accepted clip bytes")
    old_name = f"reel-work-{kind}-2026-10-23-" + "0" * 16
    archive = tmp_path / "checkpoint.zip"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    pack(folder, archive, old_name)
    wrapper = BytesIO()
    with zipfile.ZipFile(wrapper, "w") as outer:
        outer.writestr("checkpoint.zip", archive.read_bytes())
    listing = Mock(json=Mock(return_value={"artifacts": [
        {"id": 77, "name": old_name, "expired": False},
        {"id": 88, "name": old_name.replace("2026-10-23", "2026-10-22"), "expired": False}]}))
    download = MagicMock()
    download.__enter__.return_value = download
    download.iter_content.return_value = [wrapper.getvalue()]
    producer = Mock(json=lambda: {"id": 123, "event": "schedule", "display_title": "[publish] Reel"})
    with patch("tools.reel_checkpoint.requests.get", side_effect=[listing, producer, download]):
        assert restore_run(kind, "2026-10-23", tmp_path / "resumed", 123)
    for name in ["script.json", "narration.wav", "stock/clip_00.mp4"]:
        assert (tmp_path / "resumed" / name).read_bytes() == (folder / name).read_bytes()
    empty = Mock(json=Mock(return_value={"artifacts": []}))
    with patch("tools.reel_checkpoint.requests.get", return_value=empty):
        assert not restore_run(kind, "2026-10-23", tmp_path / "cold", 123)
    assert not (tmp_path / "cold").exists()


@pytest.mark.parametrize("temporary", ["speech", "review", "rejected_story", "legacy_failure"])
def test_origins_keeps_completed_stages_and_never_substitutes_news(tmp_path, monkeypatch, temporary):
    from tools import run_tech_history_job as runner
    from tools.openrouter_client import ReviewUnavailable
    from tools.video_briefing import SpeechUnavailable
    from tools.tech_video_review import VisualPlanRejected
    errors = {"speech": SpeechUnavailable("Speech temporarily unavailable"),
              "review": ReviewUnavailable("Review temporarily unavailable"),
              "rejected_story": VisualPlanRejected("No suitable footage for this story"),
              "legacy_failure": VisualPlanRejected("No suitable footage for this story")}
    monkeypatch.chdir(tmp_path)
    for name, value in {"CRONISPHERE_PUBLIC_URL": "https://example.com", "SCHEDULED_POST_SECRET": "fake",
                        "GITHUB_TOKEN": "fake", "PUBLISH_HISTORY": "true", "RECOVER_HISTORY": "false",
                        "EDITORIAL_DATE": "2026-10-23", "PEXELS_API_KEY": "fake"}.items():
        monkeypatch.setenv(name, value)
    for name in ["RESTORE_REEL_RUN", "REUSE_HISTORY_ARTIFACT", "GITHUB_EVENT_NAME"]:
        monkeypatch.delenv(name, raising=False)
    def failed_render(episode, day, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "narration.wav").write_bytes(b"completed recording")
        raise errors[temporary]
    def restore_checkpoint(kind, day, folder, *, publish_intent):
        assert publish_intent
        if temporary == "legacy_failure":
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "production_failure.json").write_text('{"fallback":"tech_backup"}')
        return True
    with patch.object(runner, "datetime", Mock(now=Mock(return_value=datetime.fromisoformat("2026-10-23T17:00:00-04:00")))), \
         patch("tools.tech_history_state.HistoryLedger", return_value=Mock(read=Mock(return_value=(None, None)))), \
         patch("tools.reel_checkpoint.restore", side_effect=restore_checkpoint), \
         patch("tools.tech_video_queue.restore_ready", return_value=False), \
         patch.object(runner, "wait_for_deployment"), \
         patch("tools.tech_history.render_episode", side_effect=failed_render), \
         patch.object(runner, "run_tech_backup") as fallback, \
         patch.object(runner.requests, "post") as publish:
        with pytest.raises(type(errors[temporary])):
            runner.main()
        fallback.assert_not_called()
        publish.assert_not_called()
    saved = tmp_path / "output/tech_history/2026-10-23"
    assert (saved / "narration.wav").read_bytes() == b"completed recording"
    assert not (saved / "production_failure.json").exists()


def test_provider_code_update_does_not_invalidate_an_unchanged_recording(tmp_path, monkeypatch):
    audio = tmp_path / "narration.wav"
    audio.write_bytes(b"verified saved recording")
    words = [{"text": "Hello", "start": .1, "end": .4}]
    save(tmp_path, "Hello", "Andrew/+0%/+0Hz", audio, words)
    original_read = Path.read_bytes
    def changed_provider_code(path):
        return b"new transport retry implementation" if path.name == "video_briefing.py" else original_read(path)
    monkeypatch.setattr(Path, "read_bytes", changed_provider_code)
    assert load(tmp_path, "Hello", "Andrew/+0%/+0Hz") == (audio, words)
    assert load(tmp_path, "Hello", "Another voice/+0%/+0Hz") is None
    audio.write_bytes(b"damaged saved recording")
    assert load(tmp_path, "Hello", "Andrew/+0%/+0Hz") is None


def test_work_saved_after_midnight_keeps_its_original_editorial_date(tmp_path):
    from tools.reel_checkpoint import checkpoint_target
    files = tmp_path / "files"
    files.mkdir()
    (files / "script.json").write_text('{"date":"2026-10-23"}')
    assert checkpoint_target("tech_files", files, "2026-10-24") == ("2026-10-23", files)
    (files / "script.json").unlink()
    (files / "sources.json").write_text(json.dumps([{"retrieved_at":"2026-10-24T00:30:00+00:00"}]))
    assert checkpoint_target("news", files, "2026-10-24") == ("2026-10-23", files)
    origins = tmp_path / "origins"
    (origins / "2026-10-23").mkdir(parents=True)
    assert checkpoint_target("origins", origins, "2026-10-24") == ("2026-10-23", origins / "2026-10-23")


def test_delayed_last_watchdog_expires_news_but_resumes_yesterdays_evergreen():
    c = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    c["slots"] = [slot for slot in c["slots"] if slot["id"] == "news"]
    failed = [run(id=40149238908, created_at="2026-10-25T01:05:14Z", updated_at="2026-10-25T01:11:03Z"),
              run(id=40149636119, created_at="2026-10-25T01:11:14Z", updated_at="2026-10-25T01:13:00Z")]
    now = datetime.fromisoformat("2026-10-25T04:31:24+00:00")
    api = api_for(failed)
    status = delivery.recover(api, now, c, editorial_day="2026-10-24")[0]
    assert status["status"] == "stale_news_not_regenerated"
    assert not any(call.kwargs.get("method") == "POST" for call in api.request.call_args_list)
    c["slots"] = [json.loads((ROOT / "editorial/reel_schedule.json").read_text())["slots"][0]]
    api = api_for(failed)
    status = delivery.recover(api, now, c, editorial_day="2026-10-24")[0]
    assert status["date"] == "2026-10-24" and status["attempt"] == 3
    dispatched = next(call.kwargs["body"]["inputs"] for call in api.request.call_args_list
                      if call.kwargs.get("method") == "POST")
    assert dispatched == {"publish": "true", "source_run_id": "40149636119", "date": "2026-10-24", "replay": "true"}
    stale_schedule = run(id=40162420220, event="schedule", conclusion="success",
                         created_at="2026-10-25T04:35:10Z", updated_at="2026-10-25T04:35:50Z")
    assert delivery.recover(api_for(failed + [stale_schedule]), datetime.fromisoformat("2026-10-25T05:00:00+00:00"),
                            c, editorial_day="2026-10-24")[0]["attempt"] == 3
    for runs, record, expected in [([], None, "no_failed_run_to_resume"),
                                  (failed, {"date": "2026-10-24", "state": "published"}, "published")]:
        blocked = api_for(runs, record=record)
        assert delivery.recover(blocked, now, c, editorial_day="2026-10-24")[0]["status"] == expected
        assert not any(call.kwargs.get("method") == "POST" for call in blocked.request.call_args_list)
    assert delivery.recover(api, datetime.fromisoformat("2026-10-25T14:00:00+00:00"), c,
                            editorial_day="2026-10-24")[0]["status"] == "recovery_dispatched"


def test_shared_brand_does_not_join_macbook_rumour_and_airtag_battery_guide():
    from tools.daily_news_sources import select_reports
    candidates = [source(title="I hope Apple’s touchscreen MacBook takes some lessons from this Lenovo laptop", newsroom="The Verge"),
                  source(title="How to extend the battery life of your Apple AirTags", newsroom="Engadget")]
    with pytest.raises(RuntimeError, match="refusing to combine unrelated stories"):
        select_reports(candidates)
    candidates.append(source(title="Apple touchscreen MacBook rumours raise questions about stylus support", newsroom="ZDNET"))
    assert {s["newsroom"] for s in select_reports(candidates)} == {"The Verge", "ZDNET"}


def test_posted_quarter_cannot_be_reused_as_a_coin_cell_even_if_vision_approved_it():
    from tools.tech_video_review import known_subject_mismatch
    scene = {"visual_contract": {"must_show": "A CR2032 button battery or lithium coin battery"}}
    # Inspected after publication: 19428465 shows a US quarter with a portrait
    # and mint date; its free-model verdict incorrectly called it a battery.
    coin = {"stock_provider": "pexels", "stock_remote_id": "19428465",
            "stock_title": "a coin on a table with a wooden surface 19428465"}
    assert known_subject_mismatch(scene, coin)
    assert known_subject_mismatch(scene, {"title": "A coin on a wooden table"})
    assert not known_subject_mismatch(scene, {"title": "Close up of a CR2032 coin cell battery"})
    assert not known_subject_mismatch({"visual_contract": {"must_show": "US dollar coins"}}, coin)


def test_short_clips_do_not_consume_the_long_stylus_scenes_candidate_budget(tmp_path):
    from tools.tech_video_review import select_reviewed_clip, VisualPlanRejected
    from tools.youtube_daily import DailyStory
    story = DailyStory("evening_briefing", "Stylus", "The pen works on the tablet.", [], "2026-10-24",
                       visual_queries=[("laptop stylus", ("stylus",))])
    scene = {"headline": "Stylus", "visual_queries": story.visual_queries}
    from tools.tech_video_editor import digest
    candidates = [{"provider": "pexels", "remote_id": str(i), "source_url": f"https://www.pexels.com/video/{i}/",
                   "video_url": f"https://videos.pexels.com/{i}.mp4", "title": "Using a stylus tablet",
                   "license": "Pexels License", "license_url": "https://www.pexels.com/license/", "author": "Operator",
                   "duration": seconds} for i, seconds in enumerate([10, 8, 12, 15])]
    def download(url, target):
        target.write_bytes(url.encode())
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=candidates), \
         patch("tools.youtube_daily._download_stock_video", side_effect=download) as downloaded, \
         patch("tools.youtube_daily._media_duration", return_value=15), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()), \
         patch("tools.youtube_daily._record_stock_video_use"), \
         patch("tools.tech_video_review.review_frames", return_value={"verdict": {"score": 4}, "scene": 1,
             "scene_sha256": digest(scene), "media_sha256": "fixture"}) as reviewed:
        _, _, meta = select_reviewed_clip(story, scene, tmp_path, tmp_path / "stock", 1, 12.542, set())
    assert meta["stock_remote_id"] == "3"
    downloaded.assert_called_once()
    reviewed.assert_called_once()
    search = json.loads((tmp_path / "visual_review/scene_1/searches.json").read_text())[0]
    assert search["too_short"] == 3 and search["eligible"] == 1


@pytest.mark.parametrize("failure", ["footage", "provider"])
def test_only_real_footage_rejection_gets_one_reviewed_revision(tmp_path, failure):
    from tools import run_evening_briefing_job as runner
    from tools.tech_video_review import VisualPlanRejected
    from tools.openrouter_client import ReviewUnavailable
    script = {"date": "2026-10-24", "sources": [{"id": "s0"}], "scenes": [{"visual_query": "coin cell battery"}]}
    revised = {**script, "scenes": [{"visual_query": "smartphone screen"}]}
    error = VisualPlanRejected("Scene 2: no visually relevant licensed clip") if failure == "footage" else ReviewUnavailable("Temporary outage")
    with patch.object(runner, "render", side_effect=[error, {"passed": True}]) as render, \
         patch.object(runner, "build_script", return_value=revised) as writer:
        if failure == "footage":
            assert runner.render_with_visual_recovery(script, tmp_path) == {"passed": True}
            assert writer.call_args.args[:2] == (script["sources"], script["date"])
            assert render.call_args_list[-1].args[0] == revised
        else:
            with pytest.raises(ReviewUnavailable):
                runner.render_with_visual_recovery(script, tmp_path)
            writer.assert_not_called()
    marker = tmp_path / "visual_revision.json"
    assert marker.exists() == (failure == "footage")
    if failure == "footage":
        with patch.object(runner, "render", side_effect=error), patch.object(runner, "build_script") as writer:
            with pytest.raises(VisualPlanRejected):
                runner.render_with_visual_recovery(revised, tmp_path)
            writer.assert_not_called()


def test_interrupted_editorial_repair_resumes_without_repeating_failed_footage(tmp_path):
    from tools import run_evening_briefing_job as runner
    from tools.tech_video_review import VisualPlanRejected
    script = {"date": "2026-10-24", "sources": [{"id": "s0"}], "scenes": []}
    with patch.object(runner, "render", side_effect=VisualPlanRejected("Scene 2: no footage")), \
         patch.object(runner, "build_script", side_effect=RuntimeError("Writer temporarily unavailable")):
        with pytest.raises(RuntimeError, match="Writer temporarily"):
            runner.render_with_visual_recovery(script, tmp_path)
    assert json.loads((tmp_path / "visual_revision.json").read_text())["state"] == "pending"
    archive = tmp_path / "checkpoint.zip"
    assert pack(tmp_path, archive, "fixture")
    restored = tmp_path / "restored"
    unpack(archive.read_bytes(), restored, "fixture")
    with patch.object(runner, "build_script", return_value=script), \
         patch.object(runner, "render", return_value={"passed": True}) as render:
        assert runner.render_with_visual_recovery(script, restored) == {"passed": True}
        render.assert_called_once()


def test_numerical_edit_preserves_boundary_claims_and_evidence_without_rounding():
    from tools.evening_script import compact_grounded_numbers
    sources = [{"id": "s0", "newsroom": "First"}, {"id": "s1", "newsroom": "Second"}]
    texts = ["The chip now costs $200.", "Earlier versions cost $310 and $420.",
             "The processor handles work on the device.", "The battery lasts 16 hours with the smaller model.",
             "The software can also use a remote server.", "Heavy workloads still require a connection."]
    claims = [{"text": text, "evidence": [{"source_id": "s0" if i < 2 else "s1", "evidence_id": "0"}]}
              for i, text in enumerate(texts)]
    # Force an actual surplus without changing the retained opening or ending.
    claims[1]["text"] = "Older models cost $310, $420, $530 and $640."
    before = deepcopy(claims)
    result = compact_grounded_numbers(claims, sources)
    assert result == [claims[i] for i in [0, 2, 3, 4, 5]]
    assert result[0] == claims[0] and result[-1] == claims[-1]
    assert claims == before
    assert all(item in claims for item in result)


def test_numerical_edit_cannot_remove_only_corroborating_source_or_short_story():
    from tools.evening_script import compact_grounded_numbers
    sources = [{"id": "s0", "newsroom": "First"}, {"id": "s1", "newsroom": "Second"}]
    claims = [{"text": text, "evidence": [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]}
              for i, text in enumerate(["The chip costs $200.", "The old range cost $310, $420, $530 and $640.",
                                       "It processes data locally.", "A connection remains necessary for updates."])]
    assert compact_grounded_numbers(claims, sources) == claims
    claims += [deepcopy(claims[-1])]
    assert compact_grounded_numbers(claims, sources) == claims
    claims[0]["text"] = "The models cost $100, $200, $300, $400 and $500."
    assert compact_grounded_numbers(claims, sources) == claims


def test_numerical_edit_never_orphans_a_reference_to_removed_context():
    from tools.evening_script import compact_grounded_numbers
    sources = [{"id": "s0", "newsroom": "First"}, {"id": "s1", "newsroom": "Second"}]
    texts = ["The company raised $11 billion at a $1.25 trillion valuation.",
             "Spending rose 1.5 percent after a 42 percent jump.",
             "API prices fell 30 percent for one model and 50 percent for another.",
             "Those discounts let users buy more tokens for the same money.",
             "Companies also impose usage budgets.",
             "Spending can stay flat even when usage grows."]
    claims = [{"text": text, "evidence": [{"source_id": "s0" if i == 0 else "s1", "evidence_id": "0"}]}
              for i, text in enumerate(texts)]
    result = compact_grounded_numbers(claims, sources)
    assert result == [claims[i] for i in [0, 1, 4, 5]]
    # If the dependent sentence is the payoff, its premise becomes essential too.
    reordered = [*claims[:2], *claims[4:], *claims[2:4]]
    result = compact_grounded_numbers(reordered, sources)
    assert result[-2:] == claims[2:4]

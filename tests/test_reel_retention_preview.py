import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image
import pytest

from tools import brand_current, reel_retention as retention
from tools.retention_recap import build_recap


@pytest.mark.parametrize(("hook", "reason"), [
    ("A router is a device that routes data.", "definition-first"),
    ("In 1999, Nokia cut prices on phones.", "date-first"),
    ("Bitcoin fell after the court ruled.", "market-move-first"),
    ("Apple introduces a phone with new sensors.", "product-feature-first"),
    ("The company blocked access to data.", "missing named actor"),
])
def test_banned_openings(hook, reason):
    assert reason in retention.hook_findings(hook, hook, 24)


def test_named_actor_conflict_and_stakes_must_be_source_supported():
    hook = "Jensen Huang contradicted Nvidia's lawyer over chip exports."
    assert not retention.hook_findings(hook, f"A transcript says {hook}", 24)
    assert "missing named actor" in retention.hook_findings(hook, "An unsigned summary.", 24)


def test_preview_flags_are_independent_and_fail_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("CRONISPHERE_RETENTION_FLAGS", "hook_v1,length_v1,unknown")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("PUBLISH_EVENING", "false")
    monkeypatch.setenv("PUBLISH_HISTORY", "false")
    assert retention.active_flags("PUBLISH_EVENING", "daily_news") == {"hook_v1", "length_v1"}
    assert retention.active_flags("PUBLISH_EVENING", "tech_files") == {"hook_v1", "length_v1"}
    assert not retention.active_flags("PUBLISH_EVENING", "tech_drawn")
    assert retention.active_flags("PUBLISH_HISTORY") == {"hook_v1"}
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    assert not retention.active_flags("PUBLISH_EVENING", "daily_news")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    assert not retention.active_flags("PUBLISH_HISTORY")
    with pytest.raises(ValueError, match="preview-only"):
        retention.require_publishable(tmp_path, {"retention_preview": {"flags": ["hook_v1"]}})


def test_timing_measures_encoded_frame_zero_and_second_bound_fact(tmp_path):
    first, connective, second = "Nvidia blocked access.", "Details were sparse.", "The regulator barred exports."
    narration = " ".join((first, connective, second))
    words = [{"text": token, "start": start, "end": end} for token, (start, end) in zip(narration.split(), [
        (.1, .5), (.7, 1.4), (2.3, 2.9), (3.5, 3.8), (4, 4.3), (4.5, 5.0),
        (7.9, 8.1), (8.3, 8.7), (8.9, 9.1), (9.2, 9.4),
    ])]
    evidence = lambda index: [{"source_id": 1, "evidence_id": index}]
    claims = [{"text": sentence, "evidence": evidence(index)} for sentence, index in
              [(first, 1), (connective, 1), (second, 2)]]
    assert retention.second_claim(claims) == second
    flags = {"hook_v1", "pace_v1"}
    good = retention.measurements(narration, words, flags, proof=second)
    assert good["hook_end_seconds"] == 2.9
    assert good["second_fact_start_seconds"] == 7.9
    assert not good["warnings"]
    delayed = retention.measurements(narration, words, flags, proof=second, lead_in=.4)
    assert len(delayed["warnings"]) == 2
    assert delayed["hook_end_seconds"] == pytest.approx(3.3)
    words[2]["end"] = 3.2
    long_hook = retention.measurements(narration, words, flags, proof=second)
    assert len(long_hook["warnings"]) == 1
    retention.save_report(tmp_path, long_hook)
    assert json.loads((tmp_path / "retention.json").read_text()) == long_hook


def test_origins_pace_binds_proof_to_exact_narration_and_reviewed_fact():
    scenes = [{"narration": "Marconi changed ship safety. Signals let rescuers hear ships."},
              {"narration": "The receiver decoded messages."}]
    review = {"scene_evidence": [{"scene": 0, "fact_indices": [1, 2]}, {"scene": 1, "fact_indices": [3]}],
              "retention_proof": [{"quote": "Marconi changed ship safety.", "fact_index": 1},
                                  {"quote": "Signals let rescuers hear ships.", "fact_index": 2}]}
    assert retention.origins_second_claim(scenes, review) == "Signals let rescuers hear ships."
    review["retention_proof"][1]["fact_index"] = 3
    assert retention.origins_second_claim(scenes, review) is None


@pytest.mark.parametrize(("initial", "revised", "calls", "selected"), [
    (30, 29, 0, 30), (36, 32, 1, 32), (24, 27, 1, 27), (36, 38, 1, 36),
])
def test_one_measured_news_length_rewrite(tmp_path, monkeypatch, initial, revised, calls, selected):
    from tools import run_evening_briefing_job as job

    script = {"narration": "One complete sentence.", "sources": [], "date": "2026-12-10",
              "retention_preview": {"flags": ["length_v1"]}, "slot": "hot"}
    (tmp_path / "script.json").write_text(json.dumps(script))
    requests = []
    monkeypatch.setattr(job, "render_with_visual_recovery", lambda *args, **kwargs: {
        "duration": initial, "narration_duration": initial - 6,
    })

    def rewrite(sources, day, folder, **kwargs):
        requests.append(kwargs)
        assert kwargs["retention_length_retry"] is True
        return {**script, "narration": "A distinct source-checked draft."}

    def render(candidate, folder, **kwargs):
        assert candidate["slot"] == "hot"
        (folder / "script.json").write_text(json.dumps(candidate))
        return {"duration": revised}

    monkeypatch.setattr(job, "build_script", rewrite)
    monkeypatch.setattr(job, "render", render)
    assert job.render_retention_preview(script, tmp_path)["duration"] == selected
    assert len(requests) == calls
    if calls:
        job.render_retention_preview(script, tmp_path)
        assert len(requests) == 1


def test_follow_copy_passes_existing_filter_and_missing_audio_warns():
    from tools.youtube_daily import DailyStory, _daily_briefing_point

    for cue, narration in retention.FOLLOW_COPY.values():
        assert len(cue.split()) > 1
        assert "@cronispherenews" not in cue
        story = DailyStory("daily_news", "Test headline", f"{narration} Follow now.", [], "2026-12-10")
        assert _daily_briefing_point(story) == narration
    report = retention.measurements("A hook.", [], {"follow_v1"}, follow={"spoken": False})
    assert report["warnings"] == ["Closing follow reason was not spoken"]


def test_encoded_follow_slot_and_opening_reason(tmp_path):
    from tools.reel_credits import apply_end_card
    from tools.video_briefing import verify_media

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg unavailable")
    photo = tmp_path / "topic.jpg"
    Image.new("RGB", (380, 300), "#5691a1").save(photo)
    asset = brand_current.photo_asset(photo, {
        "stock_url": "https://example.com/stock/one", "stock_author": "Fixture Photographer",
        "stock_license": "Pexels", "stock_license_url": "https://www.pexels.com/license/",
    }, 0)
    story = json.loads((Path(__file__).parent / "fixtures/brand_v4/story.json").read_text())
    cue, line = retention.FOLLOW_COPY["daily_news"]
    story["retention_follow_reason"] = cue
    layout = brand_current.plan(story, [asset], catalogue={}, template="combine_collage")
    _, rows = brand_current.cover(layout, tmp_path)
    assert any(row["text"] == cue for row in rows)
    video, audio = tmp_path / "reel.mp4", tmp_path / "follow.wav"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30",
                    "-f", "lavfi", "-i", "sine=frequency=450", "-t", "4", "-c:v", "libx264",
                    "-preset", "ultrafast", "-threads", "1", "-pix_fmt", "yuv420p", str(video)], check=True)
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=660:d=1.2",
                    str(audio)], check=True)
    report = apply_end_card(video, tmp_path, ["Reuters\nhttps://example.com/news"], ffmpeg, ffprobe,
                           series="Daily Brief", background_photo=photo, opening_cover=tmp_path / "cover.jpg",
                           current_layout=layout, retention_flags=("follow_v1", "length_v1"),
                           follow_audio={"path": audio, "text": line, "spoken": True, "duration_seconds": 1.2})
    assert verify_media(video, ffmpeg, ffprobe, end_card=report)["duration"] == pytest.approx(10, abs=.1)
    assert report["retention_follow"]["start_seconds"] == pytest.approx(4, abs=.05)
    sample = subprocess.check_output([ffmpeg, "-v", "error", "-ss", "4.2", "-i", str(video),
                                      "-t", "0.5",
                                      "-vn", "-ac", "1", "-f", "s16le", "-"])
    assert any(sample)


def test_recap_reports_coverage_and_preserves_unknowns_without_inventing_metrics():
    report = build_recap({
        "reels": [
            {"media_id": "a", "views": 100, "captured_at": "2026-12-10T12:00:00-05:00",
             "retention_drop_points": [3], "audience": {"gender": {"men": {"percent": 70},
                                                                  "unknown": {"percent": 30}}}},
            {"media_id": "b", "views": 25, "lane": "hot", "average_watch_seconds": 8.1, "audience": {"gender": {"men": {"percent": 40},
                                                                  "unknown": {"percent": 60}}}},
            {"media_id": "c", "views": 75},
        ],
        "publications": [{"media_id": "a", "duration_seconds": 32, "first_line": "An opening.",
                          "published_at": "2026-12-09T12:00:00-05:00"}],
        "account": {"profile_visits": 7},
    })
    gender = report["audience_rollups"]["gender"]
    assert gender["weighted_reels"] == 2
    assert gender["covered_views"] == 125
    assert report["total_reported_views"] == 200
    assert gender["missing_coverage"] == ["c"]
    assert gender["buckets"]["men"]["weighted_percent"] == 64
    assert gender["buckets"]["unknown"]["weighted_percent"] == 36
    assert "count" not in gender["buckets"]["men"]
    assert report["reels"][0]["days_live"] == 1
    assert report["reels"][0]["drop_point_basis"] == "INFERENCE"
    assert "average_watch_seconds" not in report["reels"][0]
    assert report["reels"][1]["low_confidence_percentages"]
    assert report["account_level"] == {"profile_visits": 7}
    assert report["news_watch_time"] == {"median_seconds": 8.1, "sample_reels": 1,
                                         "exceeds_eight_seconds": True}


def test_story_weight_uses_source_facts_and_excludes_forced():
    report = {"title": "Nvidia cuts chip exports", "text": "Nvidia halted chip supply.", "edition": "daily_news"}
    assert retention.story_weight(report) > 0
    assert retention.story_weight({**report, "forced": True}) == 0
    assert retention.story_weight({**report, "title": "How a computer works"}) < 0

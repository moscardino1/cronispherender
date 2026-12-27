from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
import yaml

from tools import evening_publish, manual_reel as manual, manual_reel_job as job
from tools.manual_reel_stage import FIELDS, binding
from tools.publishing_window import TZ

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-22"
NOW = datetime.fromisoformat(DAY + "T10:00:00").replace(tzinfo=TZ)
LEGACY_WORKFLOWS = {
    "daily-hot-news.yml", "daily-tech-files.yml", "daily-tech-history.yml", "daily-youtube-summary.yml",
    "tech-drawn.yml", "recover-tech-origin-oct11.yml", "retry-runner-failures.yml", "daily-tech-backup.yml",
    "manual-youtube-instagram.yml", "prepare-tech-history.yml",
}


def test_one_button_workflow_preserves_legacy_schedules_during_testing():
    workflows = ROOT / ".github/workflows"
    assert LEGACY_WORKFLOWS <= {p.name for p in workflows.glob("*.yml")}
    assert "schedule" in yaml.load((workflows / "daily-hot-news.yml").read_text(), Loader=yaml.BaseLoader)["on"]
    assert "workflow_run" in yaml.load((workflows / "retry-runner-failures.yml").read_text(), Loader=yaml.BaseLoader)["on"]
    contents = (ROOT / manual.WORKFLOW).read_text()
    workflow = yaml.load(contents, Loader=yaml.BaseLoader)
    assert workflow["name"] == "Cronisphere: Run one Reel"
    assert set(workflow["on"]) == {"workflow_dispatch"}
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"verify_only", "voice_only"}
    assert inputs["voice_only"]["default"] == "false"
    assert inputs["verify_only"]["type"] == "boolean"
    assert inputs["verify_only"]["default"] == "false"
    assert workflow["permissions"] == {"contents": "read", "id-token": "write"}
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    assert len(workflow["jobs"]) == 1
    job = workflow["jobs"]["hot"]
    assert "refs/heads/main" in job["if"]
    assert job["environment"] == "cronisphere-one-button-hot"
    assert job["steps"][-1]["run"] == "python -m tools.one_button_hot"
    assert not {"GITHUB_CONTENT_LOG_TOKEN", "IG_GRAPH_ACCESS_TOKEN", "PUBLIC_MEDIA_SECRET",
                "REVIEWED_REEL_RUN_ID", "SCHEDULED_POST_SECRET"} & job["steps"][-1]["env"].keys()
    assert "upload-artifact" not in contents


@pytest.fixture
def action(monkeypatch):
    repo = "owner/repo"
    for key, value in {
        "CRONISPHERE_REEL_SERIES": "Hot News", "CRONISPHERE_REEL_MODE": "preview",
        "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
        "GITHUB_REPOSITORY": repo, "GITHUB_RUN_ID": "124", "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW_REF": f"{repo}/{manual.WORKFLOW}@refs/heads/main",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(job, "PrivateReels", Mock(return_value=Mock()))
    return monkeypatch


@pytest.mark.parametrize("series,route", manual.SERIES.items())
def test_action_calls_only_the_chosen_lane(action, series, route):
    import os

    action.setenv("CRONISPHERE_REEL_SERIES", series)
    main = Mock(return_value={"preview": "124", "music": "MUSIC_NOT_APPLIED"})
    job.run(main)
    main.assert_called_once()
    assert os.environ["REEL_EDITION"] == route[1]
    assert os.environ["REEL_SLOT"] == ("hot" if route[0] == "hot" else "news")
    assert os.environ["PUBLISH_EVENING"] == "false"


@pytest.mark.parametrize("key,value", [
    ("GITHUB_EVENT_NAME", "schedule"), ("GITHUB_EVENT_NAME", "workflow_run"),
    ("GITHUB_REF", "refs/heads/old"), ("GITHUB_RUN_ATTEMPT", "2"),
    ("GITHUB_WORKFLOW_REF", "owner/repo/.github/workflows/daily-hot-news.yml@refs/heads/main"),
    ("DELIVERY_QUEUE_ID", f"{DAY}-hot"), ("EDITORIAL_DATE", "2026-12-19"),
])
def test_old_call_cannot_start_pipeline(action, key, value):
    action.setenv(key, value)
    main = Mock()
    with pytest.raises(ValueError):
        job.run(main)
    main.assert_not_called()


@pytest.mark.parametrize("edition,slot", [("daily_news", "hot"), ("daily_news", "news"), ("tech_files", "news")])
def test_manual_today_uses_factual_guards_without_old_slot_times(edition, slot):
    morning = NOW.replace(hour=9, minute=1)
    evening_publish.publication_guard(DAY, edition=edition, slot=slot, now=morning, manual=True)
    with pytest.raises(ValueError, match="today"):
        evening_publish.publication_guard("2026-12-21", edition=edition, slot=slot, now=morning, manual=True)


@pytest.mark.parametrize("stamp,expected", [
    ("2026-12-22T15:59:59", False), ("2026-12-22T16:00:00", True), ("2026-12-26T18:00:00", False),
    ("2026-12-25T18:00:00", False), ("2026-12-24T12:59:59", False), ("2026-12-24T13:00:00", True),
])
def test_brief_requires_actual_session_close(stamp, expected):
    now = datetime.fromisoformat(stamp).replace(tzinfo=TZ)
    assert manual.use_after_close(now) is expected


def test_preview_stages_exact_files_without_sender(action, tmp_path):
    from tools import manual_reel_stage

    run = job.ManualRun("preview", "124", "")
    action.setattr(manual, "require_format", Mock())
    action.setattr(job.requests, "post", sender := Mock(side_effect=AssertionError))
    action.setattr(job.requests, "get", Mock(side_effect=AssertionError))
    result = run.complete(tmp_path, {"script": {"nautico_music": "MUSIC_NOT_APPLIED"}}, DAY, "hot", None, "", {}, reuse=False)
    assert result["preview"] == "124"
    run.stage.save.assert_called_once_with(tmp_path, DAY, "hot", "124")
    sender.assert_not_called()

    for name, _ in FIELDS.values():
        (tmp_path / name).write_bytes(name.encode())
    before = binding(tmp_path, DAY, "hot", "124")
    (tmp_path / manual_reel_stage.FIELDS["cover"][0]).write_bytes(b"different cover")
    assert binding(tmp_path, DAY, "hot", "124") != before


def test_exact_resume_submits_original_bytes_once_and_holds_on_timeout(monkeypatch, tmp_path):
    files = {}
    for field, (name, _) in FIELDS.items():
        files[field] = name.encode()
        (tmp_path / name).write_bytes(files[field])

    def timeout(*args, **kwargs):
        assert {field: stream.read() for field, (_, stream) in kwargs["files"].items()} == files
        raise requests.Timeout

    ledger = Mock()
    monkeypatch.setattr(job.requests, "post", send := Mock(side_effect=timeout))
    with pytest.raises(manual.Held, match="reconcile"):
        job.ManualRun.send("https://render.example", {}, ledger, tmp_path, DAY, "daily_news", "hot")
    send.assert_called_once()


def test_actual_receipts_bound_pacing_count_and_cross_lane_dedupe():
    script = {"sources": [{"title": "Storm disables Boston subway power"}]}
    media = [{"id": "a", "timestamp": NOW - timedelta(minutes=30), "caption": "New computer charger"}]
    with pytest.raises(manual.Held, match="minimum_publish_gap") as hold:
        manual.check_account(NOW, script, media=media)
    assert hold.value.not_before == (NOW + timedelta(minutes=90)).isoformat()
    media[0].update(timestamp=NOW - timedelta(hours=5), caption=script["sources"][0]["title"])
    with pytest.raises(manual.Held, match="development_already_published"):
        manual.check_account(NOW, script, media=media)
    media = [{"id": str(id_), "timestamp": NOW - timedelta(hours=4)} for id_ in range(3)]
    with pytest.raises(manual.Held, match="three_Reels_already_confirmed"):
        manual.check_account(NOW, script, media=media)


def test_cutover_receiver_rejects_legacy_and_unapproved_sends(monkeypatch):
    import app

    monkeypatch.setenv("SCHEDULED_POST_SECRET", "fixture")
    monkeypatch.setattr(manual, "PUBLISH_ENABLED", True)
    monkeypatch.setenv("MANUAL_REEL_ONLY", "1")
    monkeypatch.setenv("MANUAL_REEL_RECEIVER_SECRET", "manual-fixture")
    headers = {"X-Scheduled-Post-Secret": "fixture"}
    client = app.app.test_client()
    for endpoint in ("evening-briefing-artifact", "tech-history", "youtube-instagram", "tech-drawn"):
        assert client.post(f"/api/{endpoint}?publish=true", headers=headers).status_code == 410
    assert client.post("/api/evening-briefing-artifact?publish=true",
                       headers={**headers, manual.HEADER: manual.VERSION}).status_code == 403


def test_nautico_test_tones_preserve_every_video_packet_and_end_time(tmp_path, monkeypatch):
    from hashlib import sha256
    from io import BytesIO
    import json
    import shutil
    import subprocess
    from zipfile import ZipFile

    from tools import nautico_music as music

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg is required")
    video, tone = tmp_path / "dry.mp4", tmp_path / "excerpt.wav"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=180x320:rate=30",
                    "-f", "lavfi", "-i", "sine=f=440", "-t", "5.5", "-c:v", "libx264", "-c:a", "aac", video],
                   capture_output=True, check=True)
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=f=880", "-t", "52.2", tone],
                   capture_output=True, check=True)
    track = tone.read_bytes()
    windows = {name: {"start": 0, "end": 52, "sha256": sha256(track).hexdigest()} for name in music.TRACKS}
    assert music.choose(windows, 52, last_track="mgltng")["track"] != "mgltng"
    assert music.choose(windows, 52.1) is None

    def media_timing():
        return json.loads(subprocess.check_output([
            ffprobe, "-v", "error", "-show_packets", "-select_streams", "v:0", "-show_data_hash", "sha256",
            "-show_entries", "packet=pts,dts,duration,data_hash:format=duration", "-of", "json", video], text=True))

    kit = BytesIO()
    with ZipFile(kit, "w") as archive:
        for name in music.TRACKS:
            archive.writestr(f"{name}.wav", track)
        archive.writestr(music.MANIFEST, json.dumps({"version": music.VERSION, "tracks": windows}))
    before = media_timing()
    pick = music.apply(video, 3, ffmpeg, ffprobe, kit=kit.getvalue(), last_track="mgltng")
    after = media_timing()
    assert music.valid_pick(pick) and pick["track"] != "mgltng"
    assert before["packets"] == after["packets"]
    assert float(before["format"]["duration"]) == pytest.approx(float(after["format"]["duration"]), abs=.03)
    levels = subprocess.run([ffmpeg, "-hide_banner", "-i", video, "-vn", "-af", "loudnorm=print_format=json",
                             "-f", "null", "-"], capture_output=True, check=True, text=True).stderr
    stats, _ = json.JSONDecoder().raw_decode(levels[levels.rfind("{"):])
    assert -30 < float(stats["input_tp"]) < -1


def test_nautico_continues_through_silent_ending(tmp_path):
    from hashlib import sha256
    from io import BytesIO
    import json
    import re
    import shutil
    import subprocess
    from zipfile import ZipFile

    from tools import nautico_music as music

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg is required")
    video, tone = tmp_path / "dry.mp4", tmp_path / "excerpt.wav"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=s=180x320:r=30:d=5.5",
                    "-f", "lavfi", "-i", "sine=f=440:d=3.3,apad=whole_dur=5.5", "-t", "5.5",
                    "-c:v", "libx264", "-c:a", "aac", video], capture_output=True, check=True)
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=f=880", "-t", "12", tone],
                   capture_output=True, check=True)
    track = tone.read_bytes()
    windows = {name: {"start": 0, "end": 11.5, "sha256": sha256(track).hexdigest()} for name in music.TRACKS}
    kit = BytesIO()
    with ZipFile(kit, "w") as archive:
        for name in music.TRACKS:
            archive.writestr(f"{name}.wav", track)
        archive.writestr(music.MANIFEST, json.dumps({"version": music.VERSION, "tracks": windows}))
    def band_level(start, frequency, length="0.8"):
        result = subprocess.run([ffmpeg, "-hide_banner", "-ss", str(start), "-i", video, "-t", length,
                                 "-af", f"bandpass=f={frequency}:width_type=h:width=100,volumedetect",
                                 "-f", "null", "-"], capture_output=True, check=True, text=True)
        return float(re.findall(r"mean_volume: (-?[\d.]+) dB", result.stderr)[-1])

    before_voice_bed = band_level(1, 880)
    before_spill = band_level(3.05, 440, "0.2")
    before_tail = music.mean_level(ffmpeg, video, .8, offset=3.5)
    assert music.valid_pick(music.apply(video, 3, ffmpeg, ffprobe, kit=kit.getvalue(),
                                       tail_seconds=2.5, voice_end_seconds=3))
    assert band_level(1, 880) > before_voice_bed + 3
    assert band_level(3.05, 440, "0.2") < before_spill - 20
    assert before_tail < -80
    assert music.mean_level(ffmpeg, video, .8, offset=3.5) > -60


def test_nautico_single_file_uses_one_metadata_bounded_cut(tmp_path):
    import shutil
    import subprocess

    from tools import nautico_music as music

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg is required")
    source = music.single_source()
    config = music.single_manifest()
    assert source.stat().st_size < 16_000_000
    assert len(config["tracks"]) == 12
    assert config["tracks"][0] == {"name": "HIL V", "start": 0, "end": 52}
    assert config["tracks"][-1] == {"name": "Tickets", "start": 611.75, "end": 665.75}
    video = tmp_path / "dry.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=s=180x320:r=30:d=5.5",
                    "-f", "lavfi", "-i", "sine=f=440:d=3.3,apad=whole_dur=5.5", "-t", "5.5",
                    "-c:v", "libx264", "-c:a", "aac", video], capture_output=True, check=True)
    pick = music.apply(video, 3, ffmpeg, ffprobe, kit=source.read_bytes(), tail_seconds=2.5,
                       voice_end_seconds=3, single_file=True)
    assert music.valid_pick(pick) and pick["version"] == music.SINGLE_VERSION
    window = next(row for row in config["tracks"] if row["name"] == pick["track"])
    assert window["start"] <= pick["offset"] and pick["offset"] + 5.5 <= window["end"] + .001
    assert pick["source_sha256"] == config["sha256"]
    assert music.mean_level(ffmpeg, video, .8, offset=3.5) > -70


def test_approved_preview_restores_exact_private_archive(tmp_path, monkeypatch):
    from io import BytesIO
    import json
    from zipfile import ZipFile

    from tools import manual_reel_stage as stage

    original = tmp_path / "original"
    restored = tmp_path / "restored"
    original.mkdir()
    restored.mkdir()
    for field, (name, _) in FIELDS.items():
        (original / name).write_bytes(field.encode())
    manifest = binding(original, DAY, "tech_files", "124")
    pack = BytesIO()
    with ZipFile(pack, "w") as archive:
        for name in manifest["files"]:
            archive.write(original / name, name)
        archive.writestr(stage.MANIFEST, json.dumps(manifest))

    store = object.__new__(stage.PrivateReels)
    monkeypatch.setattr(store, "release", Mock(return_value={"id": 3}))
    monkeypatch.setattr(store, "read", Mock(return_value=[{"id": 4, "name": stage.ASSET, "state": "uploaded"}]))
    monkeypatch.setattr(store, "download", Mock(return_value=pack.getvalue()))
    store.restore(restored, DAY, "tech_files", "124")
    assert binding(restored, DAY, "tech_files", "124") == manifest
    with pytest.raises(ValueError, match="provenance"):
        store.restore(restored, "2026-12-23", "tech_files", "124")


def test_opening_selects_one_other_verified_story_after_exhausted_media(monkeypatch, tmp_path):
    from tools import daily_news_sources, tech_files_footage, white_opening_preflight
    from tools import reel_editorial_retry
    from tools import run_evening_briefing_job as pipeline
    from tools.white_footage import FootageMetadataNoMatch

    initial = {"date": DAY, "title": "Damaged laptop batteries", "narration": "The laptop battery failed.",
               "sources": [{"url": "https://example.com/battery", "title": "Damaged laptop batteries"}],
               "delivery_queue_id": f"{DAY}-tech_files", "presentation": "white_story_v1", "manual_reel": manual.VERSION}
    alternative = [{"url": "https://example.com/fibre", "title": "Fibre-optic connector installation"}]
    second = {**initial, "title": alternative[0]["title"], "sources": alternative}
    monkeypatch.setattr(white_opening_preflight, "prepare_white_opening",
                        Mock(side_effect=[FootageMetadataNoMatch(0), second]))
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect := Mock(return_value=alternative))
    monkeypatch.setattr(reel_editorial_retry, "require_story_retries", Mock())
    monkeypatch.setattr(reel_editorial_retry, "write_story", write := Mock(return_value=second))
    monkeypatch.setattr(tech_files_footage, "preflight", Mock(return_value="reviewed coverage"))
    approved, plan = pipeline.prepare_white_story_opening(initial, tmp_path, slot="tech_files", queued=False,
                                                         allow_files_reselection=True, now=NOW)
    assert approved["sources"] == alternative and plan == "reviewed coverage"
    assert approved["manual_reel"] == manual.VERSION
    collect.assert_called_once()
    write.assert_called_once()


@pytest.mark.parametrize("record", ["lease", "publishing"])
def test_an_unsettled_legacy_or_manual_send_blocks_another_lane(monkeypatch, record):
    from tools import delivery_queue

    def queue(key):
        return ({"state": "queued", "lease_until": NOW.isoformat()}, None) if record == "lease" and key == f"{DAY}-hot" else (None, None)

    def ledger(edition, token, *, slot="news"):
        return Mock(read=lambda day: ({"state": "publishing"}, None)
                    if record == "publishing" and day == DAY and slot == "hot" else (None, None))

    monkeypatch.setattr(evening_publish, "ledger_for", ledger)
    monkeypatch.setattr(delivery_queue, "DeliveryQueue", Mock(return_value=Mock(read=queue)))
    with pytest.raises(manual.Held, match="requires_reconciliation|uncertain_intent"):
        manual.ledger_preflight("state-token", DAY, "tech_files")


def test_voice_only_white_story_can_preview_but_cannot_publish():
    from tools import white_story, white_spoken
    from tools.reel_cover_colors import VERSION as COVER_VERSION

    script = {
        "date": DAY, "edition": "tech_files", "manual_reel": manual.VERSION, "presentation": white_story.FORMAT,
        "white_spoken": white_spoken.VERSION, "white_story_meme_hold": white_story.EXTENDED_MEME_HOLD,
        "rotating_photo_card": {"version": COVER_VERSION, "color": "pink"}, "nautico_music": "MUSIC_NOT_APPLIED",
    }
    artifact = {"script": script, "quality": {"nautico_music": "MUSIC_NOT_APPLIED"}}
    manual.require_format(artifact)
    with pytest.raises(manual.Held, match="MUSIC_NOT_APPLIED"):
        manual.require_format(artifact, publish=True)


def test_fresh_hot_yesterday_export_requires_yesterday_sources():
    from tools import white_story, white_spoken
    from tools.reel_cover_colors import VERSION as COVER_VERSION

    yesterday = (date.fromisoformat(DAY) - timedelta(days=1)).isoformat()
    script = {
        "date": DAY, "edition": "daily_news", "slot": "hot", "one_button_hot": white_story.HOT_MEME,
        "manual_reel": manual.VERSION, "presentation": white_story.FORMAT,
        "white_spoken": white_spoken.VERSION, "white_story_meme_hold": white_story.EXTENDED_MEME_HOLD,
        "rotating_photo_card": {"version": COVER_VERSION, "color": "pink"},
        "nautico_music": "MUSIC_NOT_APPLIED", "narration": "A report describes the update.",
        "fresh_hot_source_window": manual.YESTERDAY_FALLBACK,
        "sources": [{"published_at": yesterday + "T14:00:00-05:00"}],
    }
    artifact = {"script": script, "quality": {"nautico_music": "MUSIC_NOT_APPLIED"}}
    manual.require_format(artifact)
    del script["fresh_hot_source_window"]
    with pytest.raises(manual.Held, match="no_reporting_from_today"):
        manual.require_format(artifact)
    script["fresh_hot_source_window"] = manual.YESTERDAY_FALLBACK
    script["sources"][0]["published_at"] = DAY + "T14:00:00-05:00"
    with pytest.raises(manual.Held, match="fresh_hot_previous_day_sources_unverified"):
        manual.require_format(artifact)


def test_preview_rollout_cannot_enable_new_publishing(action):
    action.setenv("CRONISPHERE_REEL_MODE", "publish")
    action.setenv("MANUAL_REEL_ONLY", "1")
    assert not manual.enabled()
    main = Mock()
    with pytest.raises(ValueError, match="preview-only"):
        job.run(main)
    main.assert_not_called()


def test_render_health_identifies_preview_build(monkeypatch):
    import app

    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_GIT_COMMIT", "fixture-sha")
    assert app.app.test_client().get("/health").json == {
        "ok": True, "commit": "fixture-sha", "manual_reel": "preview_only",
    }

import hashlib
import io
import json
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from tools.prepublish_qa import check_reel
from tools.tech_history import load_catalog, build_caption, run_tech_history
from tools.tech_history_artifact import FILES, save_upload, validate_artifact
from tools.tech_video_review import MissingVideoProvenance, VisualPlanRejected


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    # Fake-media unit fixture: full shared QA is covered by real renders and test_shared_brand.
    monkeypatch.setattr("tools.prepublish_qa.check_reel", lambda *a, **k: {"passed": True})
    from copy import deepcopy
    from tools.tech_video_editor import digest, policy_digest, VERSION
    episode = load_catalog()["episodes"][0]
    original = deepcopy(episode)
    episode["scenes"][1]["narration"] += (" The coffee pot was downstairs, and the camera showed its picture"
                                        " to researchers at their computer screens.")
    episode["scenes"][2]["narration"] += (" The network camera appeared in 1991, before it was later"
                                        " connected to the Web.")
    # The edited caption needs a reviewed consequence distinct from its final paragraph.
    episode["share_reason"] = "The picture let researchers see whether coffee was available from their desks."
    for i, scene in enumerate(episode["scenes"]):
        scene["headline"] = "Checking the coffee pot"
        scene["visual_queries"] = [[f"coffee pot {suffix}", ["coffee"]] for suffix in ("brewing", "pouring", "close up")]
        scene["visual_contract"] = {"must_show": "A visible coffee pot brewing", "reject": ["empty office"], "context": "illustrative"}
    narration = " ".join(s["narration"] for s in episode["scenes"])
    timing = [{"start": i * 7, "end": (i + 1) * 7} for i in range(3)]
    (tmp_path / "script.json").write_text(json.dumps({**episode, "date": "2026-09-28", "narration": narration, "scene_timing": timing}))
    (tmp_path / "tech-history.mp4").write_bytes(b"fake-video")
    Image.new("RGB", (1080, 1920), "white").save(tmp_path / "reel_cover.jpg")
    for name in ("series_end_card.png", "source_end_card.png"):
        Image.new("RGB", (1080, 1920), "white").save(tmp_path / name)
    caption = build_caption(episode, "2026-09-28")
    (tmp_path / "caption.txt").write_text(caption)
    from tools.tech_history_branding import BODY_LAYOUT
    quality = {"body_layout": BODY_LAYOUT, "sha256": hashlib.sha256(b"fake-video").hexdigest(),
        "script_sha256": hashlib.sha256(narration.encode()).hexdigest(),
        "caption_sha256": hashlib.sha256(caption.encode()).hexdigest(),
        "cover_sha256": hashlib.sha256((tmp_path / "reel_cover.jpg").read_bytes()).hexdigest(),
        "source_end_card": {"version": __import__("tools.reel_credits", fromlist=["VERSION"]).VERSION, "font_size": 36,
            "placement": "after_narration", "narration_duration": 21, "start_seconds": 23,
            "duration_seconds": 4, "video_sha256": hashlib.sha256(b"fake-video").hexdigest(),
            "sources": [episode["source"]["url"]], "entries": [episode["source"]["url"]],
            "card_sha256": hashlib.sha256((tmp_path / "source_end_card.png").read_bytes()).hexdigest()}}
    from tools.tech_history_branding import cover_contract, outro_copy, CARD_STYLE, opening_cover_report
    quality["cover_contract"] = cover_contract(episode)
    quality["source_end_card"]["series_card"] = {**outro_copy("Tech Origins"),
        "card_sha256": hashlib.sha256((tmp_path / "series_end_card.png").read_bytes()).hexdigest(),
        "background_sha256": "1" * 64, "start_seconds": 21}
    quality["source_end_card"].update(style=CARD_STYLE, background_sha256="1" * 64,
        opening_cover=opening_cover_report(tmp_path / "reel_cover.jpg"),
        scene_visuals=[{"scene": i, "kind": "video", "stock_url": f"https://www.pexels.com/video/{i}",
            "stock_author": "Camera operator", "stock_license": "Pexels License",
            "stock_license_url": "https://www.pexels.com/license/",
            "stock_query": s["visual_queries"][0][0]} for i, s in enumerate(episode["scenes"])])
    verdict = {"supported": True, "clear": True, "specific_hook": True, "concrete_payoff": True,
        "filmable": True, "adds_non_obvious_detail": True, "issues": [], "_review_model": "fixture/free",
        "scene_evidence": [{"scene": i, "fact_indices": [1]} for i, s in enumerate(original["scenes"])]}
    editorial = {"version": VERSION, "passed": True, "original_sha256": digest(original),
        "episode_sha256": digest(episode), "policy_sha256": policy_digest(), "verdict": verdict}
    records = []
    for i, scene in enumerate(episode["scenes"]):
        stamps = [i * 7 + t for t in (1, 3, 5)]
        records.append({"media_sha256": quality["sha256"], "scene_sha256": digest({**scene, **timing[i]}),
            "policy_sha256": policy_digest(), "model": "fixture/free",
            "frames": [{"at_seconds": t, "frame_sha256": "a" * 64} for t in stamps],
            "verdict": {"scene": i, "score": 4, "subject_visible": True, "contradiction": False,
                "synthetic_or_still": False, "text_readable": True,
                "evidence": [{"at_seconds": t, "observation": "A coffee pot visibly pouring coffee",
                              "subject_box": [.1, .3, .9, .7]} for t in stamps]}})
    quality["automated_review"] = {"passed": True, "editorial": editorial, "final_scenes": records}
    (tmp_path / "video_quality.json").write_text(json.dumps(quality))
    return tmp_path


def test_valid_artifact_is_remeasured_on_receiver(artifact):
    with patch("tools.video_briefing.verify_media", return_value={"passed": True}) as verify:
        result = validate_artifact(artifact, "2026-09-28")
    assert result["quality"]["passed"]
    verify.assert_called_once()


def test_white_origins_reuses_three_reviewed_beats_and_exact_queued_media(artifact, monkeypatch):
    import shutil
    from tools import tech_history, white_story, youtube_daily
    from tools.news_card_render import encoder
    from tools.tech_history_artifact import require_queued_export
    from tools.tech_history_branding import cover_contract

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe required")
    monkeypatch.setattr("tools.prepublish_qa.check_reel", check_reel)
    script = json.loads((artifact / "script.json").read_text())
    day = script["date"]
    episode = {key: value for key, value in script.items() if key not in {"date", "narration", "scene_timing"}}
    quality = json.loads((artifact / "video_quality.json").read_text())
    review = quality["automated_review"]["editorial"]
    headline = cover_contract(episode)["title"]
    (artifact / "source_evidence.json").write_text(json.dumps({"publisher": episode["source"]["name"],
        "url": episode["source"]["url"], "text": headline + " " + episode["fact_notes"]}))
    monkeypatch.setattr("tools.openrouter_client.review_json", lambda **kwargs: {
        "supported": True, "source_index": 0, "passage": headline + " " + episode["fact_notes"],
        "_review_model": "fixture/free",
    })
    tokens = script["narration"].split()
    words = [{"text": word, "start": i * .27, "end": i * .27 + .24} for i, word in enumerate(tokens)]
    audio = artifact / "fixture.wav"
    encoder(ffmpeg, "-f", "lavfi", "-i", "sine=f=440", "-t", str(len(words) * .27 + .15), "-c:a", "pcm_s16le", audio)
    monkeypatch.setattr(tech_history, "synthesize_episode", Mock(return_value=(audio, words)))
    clip = artifact / "stock-fixture.mp4"
    encoder(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=360x640:r=25", "-t", "20", "-c:v", "libx264",
            "-preset", "ultrafast", "-threads", "2", "-pix_fmt", "yuv420p", clip)
    candidates = [{"provider": "pexels", "remote_id": str(i), "title": f"coffee pot brewing {i}", "duration": 20,
                   "source_url": f"https://www.pexels.com/video/coffee-pot-brewing-{i}/",
                   "video_url": f"https://videos.pexels.com/video-files/{i}/{i}.mp4", "author": "Fixture operator",
                   "license": "Pexels License", "license_url": "https://www.pexels.com/license/",
                   "context": "Illustrative footage"} for i in range(101, 104)]
    monkeypatch.setenv("VIDEO_PROVIDERS", "pexels")
    monkeypatch.setenv("PEXELS_API_KEY", "fixture")
    monkeypatch.setenv("YOUTUBE_FFMPEG_THREADS", "2")
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *a, **k: candidates)
    monkeypatch.setattr(youtube_daily, "_download_stock_video", lambda url, path: shutil.copyfile(clip, path))
    monkeypatch.setattr(youtube_daily, "_recent_stock_video_keys", lambda *a: set())
    monkeypatch.setattr(youtube_daily, "_record_stock_video_use", lambda *a: None)
    tech_history._render_episode(episode, day, artifact, review, white=True)
    rendered = validate_artifact(artifact, day)
    saved = json.loads((artifact / "script.json").read_text())
    assert saved["narration"] == script["narration"] and saved["scenes"] == script["scenes"]
    assert saved["white_story_meme"]["art"]
    assert saved["presentation"] == rendered["quality"]["body_layout"] == white_story.FORMAT
    assert rendered["quality"]["source_end_card"]["white_follow"]["series"] == "Tech Origins"
    queued = {"script": saved, "video_sha256": rendered["quality"]["sha256"],
              "cover_sha256": rendered["quality"]["brand"]["cover"]["sha256"]}
    require_queued_export(artifact, queued, rendered["quality"])
    with pytest.raises(ValueError, match="exact approved export"):
        require_queued_export(artifact, {**queued, "video_sha256": "0" * 64}, rendered["quality"])
    with pytest.raises(ValueError, match="exact approved export"):
        require_queued_export(artifact, {**queued, "cover_sha256": "0" * 64}, rendered["quality"])


def test_longer_origins_scene_reviews_pass_the_receiver_timing_gate(artifact):
    from tools.tech_video_editor import digest
    from tools.tech_video_review import require_automated_review
    script = json.loads((artifact / "script.json").read_text())
    quality = json.loads((artifact / "video_quality.json").read_text())
    timing = [{"start": 0, "end": 14}, {"start": 14, "end": 29}, {"start": 29, "end": 44}]
    script["scene_timing"] = timing
    quality["source_end_card"]["narration_duration"] = 44
    for scene, clock, record in zip(script["scenes"], timing, quality["automated_review"]["final_scenes"]):
        stamps = [clock["start"] + (clock["end"] - clock["start"]) * f for f in (.3, .5, .8)]
        record["scene_sha256"] = digest({**scene, **clock})
        for frame, evidence, stamp in zip(record["frames"], record["verdict"]["evidence"], stamps):
            frame["at_seconds"] = evidence["at_seconds"] = stamp
    assert require_automated_review(load_catalog()["episodes"][0], script, quality)["id"] == script["id"]
    # A complete longer story remains acceptable when timing is coherent.
    from tools.reel_runtime import require_reel_runtime
    require_reel_runtime(50, 44, series="Tech Origins")


@pytest.mark.parametrize("filename", ["tech-history.mp4", "reel_cover.jpg", "caption.txt", "series_end_card.png", "source_end_card.png"])
def test_modified_artifact_blocked_before_publishing(artifact, filename):
    with (artifact / filename).open("ab") as f:
        f.write(b"tampered")
    with pytest.raises(ValueError, match="digest"):
        validate_artifact(artifact, "2026-09-28")


def test_wrong_episode_blocked(artifact):
    with pytest.raises(ValueError, match="reviewed episode"):
        validate_artifact(artifact, "2026-09-29")


def test_hashed_teaser_caption_is_rejected(artifact):
    episode = load_catalog()["episodes"][0]
    from tools.tech_history import marker_for
    caption = episode["title"] + "\n" + marker_for("2026-09-28", episode)
    (artifact / "caption.txt").write_text(caption)
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality["caption_sha256"] = hashlib.sha256(caption.encode()).hexdigest()
    path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="complete reviewed story"):
        validate_artifact(artifact, "2026-09-28")


@pytest.mark.parametrize("missing", ["cover_contract", "series_card"])
def test_old_packaging_is_rejected_even_with_valid_video_hashes(artifact, missing):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    if missing == "series_card":
        quality["source_end_card"].pop("series_card")
    else:
        quality.pop("cover_contract")
    path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="packaging|series ending|end card"):
        validate_artifact(artifact, "2026-09-28")


@pytest.mark.parametrize("field,value", [
    ("scene_visuals", []), ("scene_visuals", [{"kind": "photo"}]),
    ("scene_visuals", None), ("scene_visuals", {}),
    ("scene_visuals", [{}, {}]), ("scene_visuals", [{}, None, {}]),
])
def test_missing_video_provenance_is_rejected(artifact, field, value):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality["source_end_card"][field] = value
    path.write_text(json.dumps(quality))
    with pytest.raises(MissingVideoProvenance, match="video.*every.*scene"):
        validate_artifact(artifact, "2026-09-28")


def test_below_bar_marker_still_requires_source_review_binding(artifact):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality["source_end_card"]["scene_visuals"][0]["below_bar"] = {}
    path.write_text(json.dumps(quality))
    with pytest.raises(VisualPlanRejected, match="Invalid below-bar source binding"):
        validate_artifact(artifact, "2026-09-28")


@pytest.mark.parametrize("opening", [None, {"duration_seconds": 2}])
def test_missing_or_incorrect_cover_hold_is_rejected(artifact, opening):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality["source_end_card"]["opening_cover"] = opening
    path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="opening"):
        validate_artifact(artifact, "2026-09-28")


@pytest.mark.parametrize("missing", ["source_end_card", "historical_source"])
def test_clean_caption_requires_a_credited_video(artifact, missing):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    if missing == "source_end_card":
        quality.pop("source_end_card")
    else:
        quality["source_end_card"]["sources"] = ["Another source"]
    path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="[Ee]nd card"):
        validate_artifact(artifact, "2026-09-28")


def test_upload_ignores_client_filenames_and_caps_each_file(tmp_path, monkeypatch):
    uploads = {field: Mock(filename="../../evil", stream=io.BytesIO(b"data")) for field in FILES}
    save_upload(uploads, tmp_path)
    assert set(p.name for p in tmp_path.iterdir()) == {name for name, _ in FILES.values()}
    monkeypatch.setitem(FILES, "video", ("tech-history.mp4", 2))
    uploads["video"].stream = io.BytesIO(b"too big")
    with pytest.raises(ValueError, match="size limit"):
        save_upload(uploads, tmp_path)


def test_incomplete_upload_blocked(tmp_path):
    with pytest.raises(ValueError, match="requires"):
        save_upload({}, tmp_path)


def test_prepared_video_never_triggers_heavy_server_render(artifact):
    with patch("tools.video_briefing.verify_media", return_value={"passed": True}), \
         patch("tools.tech_history.render_episode") as render:
        result = run_tech_history("2026-09-28", prepared_dir=artifact)
    assert not result["published"]
    render.assert_not_called()


def test_authenticated_upload_preview_does_not_start_publisher(artifact, monkeypatch, tmp_path):
    import app
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test-secret")
    client = app.app.test_client()
    assert client.get("/api/tech-history-capabilities").status_code == 404
    assert client.post("/api/tech-history-artifact").status_code == 404
    uploads = {field: (io.BytesIO((artifact / filename).read_bytes()), "../../ignored")
               for field, (filename, _) in FILES.items()}
    with patch("tools.video_briefing.verify_media", return_value={"passed": True}), \
         patch.object(app.threading, "Thread") as thread:
        response = client.post("/api/tech-history-artifact?date=2026-09-28", data=uploads,
                               headers={"X-Scheduled-Post-Secret": "test-secret"})
    assert response.status_code == 200
    assert response.json["published"] is False
    assert not app.youtube_daily_lock.locked()
    thread.assert_not_called()


def test_invalid_upload_releases_lock_and_removes_only_new_request_folder(tmp_path, monkeypatch):
    import app
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test-secret")
    client = app.app.test_client()
    response = client.post("/api/tech-history-artifact?date=2026-09-28", data={"bad": (io.BytesIO(b"x"), "bad")},
                           headers={"X-Scheduled-Post-Secret": "test-secret"})
    assert response.status_code == 400
    assert not app.youtube_daily_lock.locked()
    assert not list((tmp_path / "output/tech_history/2026-09-28").iterdir())


def test_runner_skips_published_episode_before_render_or_upload(monkeypatch):
    from tools import run_tech_history_job as runner
    monkeypatch.setenv("CRONISPHERE_PUBLIC_URL", "https://example.com")
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "fake")
    monkeypatch.setenv("GITHUB_TOKEN", "fake")
    monkeypatch.setenv("PUBLISH_HISTORY", "true")
    monkeypatch.delenv("EDITORIAL_DATE", raising=False)
    from datetime import datetime
    clock = Mock(now=Mock(return_value=datetime(2026, 9, 28, 17, 12)))
    with patch.object(runner, "datetime", clock), \
         patch("tools.tech_history_state.HistoryLedger", return_value=Mock(read=Mock(return_value=({"state": "published"}, "sha")))), \
         patch("tools.tech_history.render_episode") as render, \
         patch.object(runner, "wait_for_deployment") as connect:
        runner.main()
    render.assert_not_called()
    connect.assert_not_called()


@pytest.mark.parametrize("stale", ["catalog", "protocol", "policy"])
def test_runner_waits_for_server_to_accept_the_same_reviewed_visual_catalog(stale):
    from tools import run_tech_history_job as runner
    from tools.tech_history import catalog_sha256
    from tools.tech_history_artifact import ARTIFACT_VERSION
    from tools.tech_video_editor import policy_digest
    current = {"artifact_upload": ARTIFACT_VERSION, "past_episode_recovery": 1,
               "catalog_sha256": catalog_sha256(), "video_policy_sha256": policy_digest()}
    old = {**current, **{"catalog": {"catalog_sha256": "old-catalog"},
                        "protocol": {"artifact_upload": 1}, "policy": {"video_policy_sha256": "old"}}[stale]}
    with patch.object(runner.requests, "get", side_effect=[
        Mock(status_code=200, json=Mock(return_value=old)),
        Mock(status_code=200, json=Mock(return_value=current))]) as get, \
         patch.object(runner.time, "sleep") as sleep:
        runner.wait_for_deployment("https://example.com", {}, recovery=True)
    assert get.call_count == 2
    sleep.assert_called_once_with(20)


def test_capabilities_exposes_the_reviewed_catalog_only_when_authorized(monkeypatch):
    import app
    from tools.tech_history import catalog_sha256
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test-secret")
    client = app.app.test_client()
    assert client.get("/api/tech-history-capabilities").status_code == 404
    response = client.get("/api/tech-history-capabilities", headers={"X-Scheduled-Post-Secret": "test-secret"})
    assert response.status_code == 200
    assert response.json["catalog_sha256"] == catalog_sha256()


def test_runner_reuses_and_validates_reviewed_artifact_without_rendering(artifact, monkeypatch):
    from tools import run_tech_history_job as runner
    import shutil
    monkeypatch.chdir(artifact)
    folder = artifact / "output/tech_history/2026-09-28"
    folder.mkdir(parents=True)
    for filename, _ in FILES.values():
        shutil.copyfile(artifact / filename, folder / filename)
    for key, value in {"CRONISPHERE_PUBLIC_URL": "https://example.com", "SCHEDULED_POST_SECRET": "fake",
                       "GITHUB_TOKEN": "fake", "PEXELS_API_KEY": "fake", "PUBLISH_HISTORY": "false",
                       "EDITORIAL_DATE": "2026-09-28", "REUSE_HISTORY_ARTIFACT": "true"}.items():
        monkeypatch.setenv(key, value)
    with patch.object(runner, "wait_for_deployment"), \
         patch("tools.tech_history.render_episode") as render, \
         patch("tools.video_briefing.verify_media", return_value={"passed": True}) as verify, \
         patch.object(runner.requests, "post", return_value=Mock(status_code=200, json=Mock(return_value={"ok": True}))) as upload:
        runner.main()
    render.assert_not_called()
    verify.assert_called_once()
    assert upload.call_args.kwargs["params"]["publish"] == "false"
    assert upload.call_args.kwargs["params"]["date"] == "2026-09-28"


def test_upload_never_deletes_a_preexisting_folder(tmp_path, monkeypatch):
    import app
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test-secret")
    folder = tmp_path / "output/tech_history/2026-09-28/existing"
    folder.mkdir(parents=True)
    sentinel = folder / "keep.txt"
    sentinel.write_text("existing render")
    with patch("uuid.uuid4", return_value=Mock(hex="existing")):
        response = app.app.test_client().post(
            "/api/tech-history-artifact?date=2026-09-28",
            data={"bad": (io.BytesIO(b"x"), "bad")},
            headers={"X-Scheduled-Post-Secret": "test-secret"},
        )
    assert response.status_code == 400
    assert sentinel.read_text() == "existing render"
    assert not app.youtube_daily_lock.locked()


def test_live_runner_ignores_stale_preview_pin(monkeypatch):
    from tools import run_tech_history_job as runner
    from datetime import datetime
    monkeypatch.setenv("CRONISPHERE_PUBLIC_URL", "https://example.com")
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "fake")
    monkeypatch.setenv("GITHUB_TOKEN", "fake")
    monkeypatch.setenv("PUBLISH_HISTORY", "true")
    monkeypatch.setenv("EDITORIAL_DATE", "2026-10-04")
    ledger = Mock(read=Mock(return_value=({"state": "published"}, "sha")))
    with patch.object(runner, "datetime", Mock(now=Mock(return_value=datetime(2026, 10, 6, 17, 12)))), \
         patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch("tools.tech_history.render_episode") as render:
        runner.main()
    ledger.read.assert_called_once_with("2026-10-06")
    render.assert_not_called()

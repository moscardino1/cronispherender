"""White Files export, dispatch and receipt tests with offline inputs."""
from datetime import datetime, timedelta
from io import BytesIO
import shutil
from types import SimpleNamespace

import pytest

from tests.test_hot_white_canary import DAY, NOW, cleared_fixture, saved_inputs
from tests.test_hot_white_delivery import Response
from tests.test_story_claims import MemoryRecords, forbidden, offline
from tools import delivery_queue, evening_publish, files_white as white, instagram_graph, reel_checkpoint, reel_pacing
from tools import run_evening_briefing_job as job


class Fixed(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def files_input(folder):
    script = saved_inputs(folder, short_headline=False, progress=True)
    script.update(edition="tech_files", slot="news")
    for source in script["sources"]:
        source["edition"] = "tech_files"
    white.dump(folder / "script.json", script)
    cleared_fixture(folder, script)
    return script


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe required")
    root = tmp_path_factory.mktemp("white-files")
    saved = root / "input"
    script = files_input(saved)
    from tools.news_card_plan import reviewed_cards

    reviewed_cards(script, {
        "text": 'Sensor: "Humidity rising."\nDisplay: "I see it."\nBuffer: "I will keep a record."',
        "source_id": script["sources"][0]["id"], "premise": script["scenes"][0]["evidence"][0]["quote"],
    }, {"meme_supported": True, "meme_issues": []})
    assert script["cards"][1]["kind"] == "meme"
    white.dump(saved / "script.json", script)
    cleared = white.read(saved, "cleared_visuals.json")
    cleared["1"] = {"kind": "parody_art", "file": "unavailable.jpg"}
    white.dump(saved / "cleared_visuals.json", cleared)
    (saved / "music.mp3").write_bytes(b"Unreviewed soundtrack must be ignored")
    out = root / "export"
    artifact = white.prepare(root / "input", out, NOW, synthetic=False)
    return out, artifact


@pytest.fixture
def state(monkeypatch):
    queue, ledger = MemoryRecords(), MemoryRecords()
    monkeypatch.setattr(delivery_queue, "DeliveryQueue", lambda _: queue)
    monkeypatch.setattr(evening_publish, "ledger_for", lambda *a, **k: ledger)
    monkeypatch.setattr(delivery_queue, "datetime", Fixed)
    monkeypatch.setattr(evening_publish, "datetime", Fixed)
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setattr(reel_pacing, "ready_at", lambda *a, **k: None)
    monkeypatch.setattr(reel_pacing, "confirm", lambda *a: None)
    for key in ("IG_GRAPH_ACCESS_TOKEN", "IG_GRAPH_USER_ID", "GITHUB_TOKEN", "SCHEDULED_POST_SECRET"):
        monkeypatch.setenv(key, "fake")
    monkeypatch.setenv("CRONISPHERE_PUBLIC_URL", "https://receiver.test")
    monkeypatch.setenv("REEL_EDITION", "tech_files")
    monkeypatch.setenv("TECH_FILES_WHITE", "1")
    monkeypatch.setenv("TECH_FILES_WHITE_RECEIVER", "1")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("GITHUB_RUN_ID", "12345")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setattr("tools.review_retry_state.draft_retry", lambda *args: (None, None))
    return queue, ledger


def lease(queue):
    key = f"{DAY}-tech_files"
    record, sha = queue.read(key)
    queue.write({**record, "dispatches": [NOW.isoformat()],
                 "lease_until": (NOW + timedelta(minutes=50)).isoformat()}, sha)
    return queue.read(key)[0]


@pytest.mark.parametrize("receipt_write_lost", [False, True])
def test_exact_checkpoint_receiver_and_one_receipt(prepared, state, tmp_path, monkeypatch, receipt_write_lost):
    import app

    queue, ledger = state
    out, artifact = prepared
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(app, "_scheduled_authorized", lambda _: True)
    monkeypatch.setattr(app, "_update_job_status", lambda *a, **k: None)
    monkeypatch.setattr(job, "wait_for_publication", lambda *a, **k: ledger.read(DAY)[0])
    monkeypatch.setattr(job, "wait_for_deployment", lambda *a, **k: None)
    client = app.app.test_client()
    capability = client.get("/api/evening-briefing-capabilities?slot=tech_files").json
    white.require_capability(capability)
    for slot in ("news", "hot"):
        assert "tech_files_white_format" not in client.get(f"/api/evening-briefing-capabilities?slot={slot}").json
    monkeypatch.setattr(job.requests, "get", lambda *a, **k: Response(capability))
    monkeypatch.setattr(reel_checkpoint, "restore", lambda *a, **k: None)
    monkeypatch.setattr(white, "prepare_checkpoint", forbidden)
    monkeypatch.setattr(job, "resume_script", forbidden)
    monkeypatch.setattr(job, "render_with_visual_recovery", forbidden)

    saved = tmp_path / "output/tech_files"
    shutil.copytree(out, saved)
    with monkeypatch.context() as old_receiver:
        capabilities = {key: value for key, value in capability.items() if key != "white_follow_version"}
        old_receiver.setattr(job.requests, "get", lambda *a, **k: Response(capabilities))
        with pytest.raises(ValueError, match="full-screen White follow"):
            job.main()
        assert not queue.data
    assert job.main()["queued"]
    key = f"{DAY}-tech_files"
    record, sha = queue.read(key)
    assert (record["format"], record["binding"], record["source_run_id"]) == (white.FORMAT, artifact["binding"], "12345")
    with pytest.raises(ValueError, match="active delivery lease"):
        delivery_queue.request("fake", key)
    queue.write({**record, "not_before": (NOW + timedelta(minutes=4)).isoformat()}, sha)
    with pytest.raises(ValueError, match="not due"):
        delivery_queue.request("fake", key)
    queue.write(record, queue.read(key)[1])
    lease(queue)

    archive = tmp_path / "checkpoint.zip"
    name = reel_checkpoint.key("tech_files", DAY)
    assert reel_checkpoint.pack(saved, archive, name)
    shutil.rmtree(saved)
    monkeypatch.setenv("DELIVERY_QUEUE_ID", key)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setattr(reel_checkpoint, "restore_run", lambda *a, **k: False)
    with pytest.raises(ValueError, match="checkpoint unavailable"):
        job.main()

    def restore(kind, day, folder, run, *, publish_intent):
        assert (kind, day, run, publish_intent) == ("tech_files", DAY, "12345", True)
        reel_checkpoint.unpack(archive.read_bytes(), folder, name, publish_intent=True, producer=run)
        return True

    monkeypatch.setattr(reel_checkpoint, "restore_run", restore)
    sent = []

    def send(video, caption, folder, *, cover_path, qa, files_send):
        exact = files_send()
        assert qa == "files_white" and exact["binding"] == artifact["binding"]
        assert (exact["video"], exact["caption"], exact["cover"]) == (video, caption, cover_path)
        sent.append("receipt")
        return {"instagram_reel_media_id": "receipt"}

    monkeypatch.setattr(instagram_graph, "publish_reel", send)
    monkeypatch.setattr(app.threading.Thread, "start", lambda thread: thread._target(*thread._args, **thread._kwargs))

    def route(url, *, headers, params, timeout, files=None):
        if url.endswith("-reconcile"):
            response = client.post("/api/evening-briefing-reconcile", query_string=params, headers=headers)
            return SimpleNamespace(status_code=response.status_code, json=response.get_json)
        assert params["slot"] == "tech_files"
        response = client.post("/api/evening-briefing-artifact", query_string=params, headers=headers,
                               data={key: (BytesIO(stream.read()), filename)
                                     for key, (filename, stream) in files.items()})
        response = SimpleNamespace(status_code=response.status_code, json=response.get_json,
                                   text=response.get_data(as_text=True))
        assert response.status_code == 202, response.text
        return response

    monkeypatch.setattr(job.requests, "post", route)
    if receipt_write_lost:
        ledger.fail["published"] = "before"
        assert job.main()["state"] == "publishing"
        assert queue.read(key)[0]["state"] == "queued"
        assert sent == ["receipt"]

        def lookup(marker, *, caption_digest):
            assert marker and caption_digest
            return "receipt"

        monkeypatch.setattr(evening_publish, "find_published", lookup)
    else:
        assert job.main()["instagram_reel_media_id"] == "receipt"
    assert job.main()["instagram_reel_media_id"] == "receipt"
    assert queue.read(key)[0]["state"] == "published"
    assert ledger.read(DAY)[0]["files_binding"] == artifact["binding"]
    assert sent == ["receipt"]


@pytest.mark.parametrize("state_name", ["queued", "published", "expired"])
def test_white_cannot_replace_or_mutate_existing_queue(prepared, state, state_name):
    out, artifact = prepared
    queue, _ = state
    key = f"{DAY}-tech_files"
    legacy = {"id": key, "slot": "tech_files", "date": DAY, "state": state_name,
              "lease_until": (NOW + timedelta(minutes=40)).isoformat()}
    queue.write(legacy)
    with pytest.raises(ValueError, match="cannot replace"):
        delivery_queue.defer(out, "tech_files", DAY, "fake", enqueue=True, files_binding=artifact["binding"])
    assert queue.read(key)[0] == legacy
    with pytest.raises(ValueError, match="retain its original"):
        delivery_queue.retain_validated_export(out, key, "fake")


def test_route_selection_and_preview_fences(monkeypatch):
    monkeypatch.delenv("TECH_FILES_WHITE", raising=False)
    assert not white.selected("tech_files", "tech_files", True, None)
    monkeypatch.setenv("TECH_FILES_WHITE", "1")
    assert white.selected("tech_files", "tech_files", True, None)
    assert not white.selected("tech_files", "tech_files", True, {"state": "queued"})
    assert not white.selected("tech_files", "tech_files", False, None)
    for slot, edition in (("origins", "tech_backup"), ("origins", "origins"),
                          ("news", "daily_news"), ("news", "after_close"),
                          ("hot", "daily_news"), ("tech_drawn", "tech_drawn")):
        assert not white.selected(slot, edition, True, None)
    from tools.news_card_plan import active
    monkeypatch.setenv("NEWS_CARDS", "1")
    assert not active("tech_files")
    with pytest.raises(ValueError, match="does not support"):
        white.require_capability({"tech_files_white_format": "old"})


@pytest.mark.parametrize("missing", ["rights", "footage"])
def test_opening_must_have_cleared_footage(tmp_path, missing):
    folder = tmp_path / "input"
    files_input(folder)
    cleared = folder / "cleared_visuals.json"
    manifest = white.read(folder, cleared.name)
    if missing == "rights":
        manifest["0"]["rights_reviewed"] = False
    else:
        manifest = {}
    white.dump(cleared, manifest)
    with pytest.raises(ValueError, match="cleared moving footage"):
        white.prepare(folder, tmp_path / "out", NOW, synthetic=True)


def test_tampering_preview_and_factual_fallback(prepared, tmp_path):
    out, artifact = prepared
    assert white.read(out, "card_plan.json")[1]["visual"]["kind"] == "sourced_fact_graphic"
    assert artifact["quality"]["audio"] == "audible"
    assert "music.mp3" not in white.read(out, white.MANIFEST)["files"]
    assert artifact["script"]["white_meme"]["attempts"] == 1
    assert artifact["script"]["white_meme"]["shown"] is False
    end = artifact["quality"]["source_end_card"]
    assert end["white_follow"]["series"] == "Tech Files"
    assert end["duration_seconds"] == 2.5 and "outro" not in end
    assert (out / "source_end_card.png").read_bytes() == (out / "series_end_card.png").read_bytes()
    stage = tmp_path / "changed"
    shutil.copytree(out, stage)
    with pytest.raises(ValueError, match="preview marker"):
        white.validate(stage, DAY, now=NOW, preview=True)
    timing = stage / "speech_timing.json"
    timing.write_text(timing.read_text() + "\n")
    with pytest.raises(ValueError, match="digest mismatch"):
        white.validate(stage, DAY, now=NOW)
    with pytest.raises(ValueError, match="guarded receiver"):
        evening_publish.validate_artifact(out, DAY, edition="tech_files")


def test_receiver_refuses_wrong_scope_before_reading_any_files(state, monkeypatch):
    import app

    monkeypatch.setattr(app, "_scheduled_authorized", lambda _: True)
    monkeypatch.setattr(evening_publish, "save_upload", forbidden)
    monkeypatch.setattr(delivery_queue, "request", forbidden)
    client = app.app.test_client()
    params = {"format": white.FORMAT, "slot": "tech_files", "edition": "tech_files", "date": DAY,
              "queue_id": DAY + "-tech_files", "publish": "true"}
    headers = {"X-Content-History-Token": "fake"}
    for changed in ({"slot": "hot"}, {"edition": "daily_news"}, {"date": "2026-12-11"},
                    {"publish": "false"}, {"format": "wrong"}, {"replay": "true"}):
        result = client.post("/api/evening-briefing-artifact", query_string={**params, **changed},
                             data={"video": (BytesIO(b"stub"), "file.mp4")}, headers=headers)
        assert result.status_code == 400
    monkeypatch.delenv("TECH_FILES_WHITE_RECEIVER")
    result = client.post("/api/evening-briefing-artifact", query_string=params,
                         data={"video": (BytesIO(b"stub"), "file.mp4")}, headers=headers)
    assert result.status_code == 400 and "capability disabled" in result.json["error"]

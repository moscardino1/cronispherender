"""Hot staging contract and guarded delivery, using local media and in-memory state."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
import json
from pathlib import Path
import shutil
from threading import Barrier
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
import requests

from tools import delivery_queue, evening_publish, hot_white_canary as hot, hot_white_staging as staging
from tools import instagram_graph, run_evening_briefing_job as job, story_claims as claims
from tests.test_hot_white_canary import cleared_fixture, saved_inputs
from tests.test_story_claims import (DAY, NOW, OTHER, REPORTS, Fixed, MemoryClaims, boundaries, forbidden, offline)


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg required")
    root = tmp_path_factory.mktemp("stage")
    source = root / "source"
    script = saved_inputs(source, progress=True)
    cleared_fixture(source, script)
    hot.dump(source / "sources.json", script["sources"])
    provenance = staging.save_preview(source, script, "123")
    with pytest.MonkeyPatch.context() as env:
        for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
            env.delenv(key, raising=False)
        artifact = hot.prepare(source, root / "candidate", NOW)
    return source, root / "candidate", artifact, provenance


class Response:
    def __init__(self, value=None, payload=b""):
        self.value, self.payload = value, payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.value

    def iter_content(self, size):
        for offset in range(0, len(self.payload), size):
            yield self.payload[offset:offset+size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


@pytest.fixture
def github(prepared, monkeypatch):
    source, _, _, _ = prepared
    archive = BytesIO()
    with ZipFile(archive, "w") as original:
        for name in (*staging.INPUTS, staging.PROVENANCE):
            original.write(source / name, name)
    base = "https://api.github.com/repos/example/test"
    release = {"draft": True, "tag_name": f"hot-white-stage-{DAY}", "id": 5}
    memory = {"release": None, "asset": None, "original": archive.getvalue()}

    def respond(method, url, *, headers, **options):
        assert headers["Authorization"] == "Bearer fake"
        if method == "GET" and url == base:
            return Response({"private": True})
        if method == "GET" and url == base + "/actions/runs/123":
            return Response({"id": 123, "path": staging.WORKFLOW, "event": "workflow_dispatch",
                             "display_title": "[preview] Hot News", "head_branch": "main",
                             "conclusion": "success", "created_at": NOW.isoformat()})
        if method == "GET" and url == base + "/actions/runs/123/artifacts":
            return Response({"artifacts": [{"id": 9, "name": "hot-review-input-123", "expired": False}]})
        if method == "GET" and url == base + "/actions/artifacts/9/zip":
            return Response(payload=memory["original"])
        if method == "GET" and url == base + "/releases":
            return Response([memory["release"]] if memory["release"] else [])
        if method == "POST" and url == base + "/releases":
            assert options["json"]["draft"] is True
            memory["release"] = release
            return Response(release)
        if method == "POST" and url == "https://uploads.github.com/repos/example/test/releases/5/assets":
            assert options["params"] == {"name": staging.ASSET}
            memory["asset"] = options["data"].read()
            return Response()
        if method == "GET" and url == base + "/releases/5/assets":
            return Response([{"id": 4, "name": staging.ASSET, "state": "uploaded"}])
        if method == "GET" and url == base + "/releases/assets/4":
            assert headers["Accept"] == "application/octet-stream"
            return Response(payload=memory["asset"])
        pytest.fail(f"Unexpected mocked GitHub request {method} {url}")

    monkeypatch.setattr(staging.requests, "request", respond)
    return staging.GitHubStaging("example/test", "fake"), memory


def test_draft_asset_round_trip(prepared, github, tmp_path, monkeypatch):
    from tools import reel_checkpoint
    for checkpoint_operation in ("pack", "unpack", "restore", "restore_run"):
        monkeypatch.setattr(reel_checkpoint, checkpoint_operation, forbidden)
    _, folder, artifact, record = prepared
    transport, _ = github
    assert transport.consume(tmp_path / "absent", DAY, NOW) is None
    assert transport.stage(folder, DAY, NOW) == hot.approval_for(folder, artifact, DAY)
    restored = transport.consume(tmp_path / "candidate", DAY, NOW)
    assert restored["manifest"] == artifact["manifest"]
    assert restored["manifest"]["provenance"] == record


@pytest.mark.parametrize("change,error", [
    ("date", "another Toronto date"), ("synthetic", "synthetic"), ("bytes", "digest mismatch"),
    ("provenance", "differs from the original workflow artifact"),
])
def test_transport_refuses_tampering_before_claim(prepared, github, tmp_path, monkeypatch, change, error):
    _, folder, artifact, _ = prepared
    transport, memory = github
    monkeypatch.setattr(claims, "store", forbidden)
    transport.stage(folder, DAY, NOW)
    if change == "provenance":
        altered = BytesIO()
        with ZipFile(BytesIO(memory["original"])) as original, ZipFile(altered, "w") as archive:
            for name in original.namelist():
                archive.writestr(name, original.read(name) if name != staging.PROVENANCE else b"{}")
        memory["original"] = altered.getvalue()
    else:
        altered = BytesIO()
        with ZipFile(BytesIO(memory["asset"])) as original, ZipFile(altered, "w") as archive:
            for name in original.namelist():
                payload = original.read(name)
                if name == "hot-candidate.json" and change != "bytes":
                    record = json.loads(payload)
                    if change == "date":
                        record["day"] = "2026-12-09"
                    else:
                        record["synthetic"] = True
                    payload = json.dumps(record)
                if name == "caption.txt" and change == "bytes":
                    payload += b"change"
                archive.writestr(name, payload)
        memory["asset"] = altered.getvalue()
    with pytest.raises(ValueError, match=error):
        transport.consume(tmp_path / "candidate", DAY, NOW)


def test_hot_slot_exclusion_compares_slot_even_for_unrelated_stories():
    backend = MemoryClaims()
    store = claims.StoryClaims(backend)
    backend.race = (None, Barrier(2))

    def reserve(sources, white):
        try:
            return store.reserve(DAY, "hot", sources, NOW, white=white)
        except claims.ClaimBlocked as exc:
            assert "different owner" in str(exc)
            return None

    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(reserve, REPORTS, False), pool.submit(reserve, OTHER, True)]
        assert len([future for future in results if future.result()]) == 1


def test_legacy_today_receipt_blocks_an_unrelated_white_story():
    backend = MemoryClaims()
    backend.receipts[(DAY, "hot")] = {"state": "published", "instagram_reel_media_id": "123",
                                      "editorial_sources": [OTHER[0]["url"]], "title": OTHER[0]["title"]}
    with pytest.raises(claims.ClaimBlocked, match="different owner"):
        claims.StoryClaims(backend).reserve(DAY, "hot", REPORTS, NOW, white=True)


def test_scheduled_enqueue_watchdog_resume_receiver_send_and_durable_receipt(
        prepared, boundaries, tmp_path, monkeypatch):
    import app

    _, candidate, reviewed, _ = prepared
    backend, queue, ledgers = boundaries
    monkeypatch.chdir(tmp_path)
    for key, value in {"HOT_WHITE_CANARY": "1", "HOT_WHITE_DELIVERY": "1", "GITHUB_TOKEN": "fake",
                       "GITHUB_REPOSITORY": "example/test", "SCHEDULED_POST_SECRET": "fake",
                       "CRONISPHERE_PUBLIC_URL": "https://receiver.test"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(hot, "current_time", lambda: NOW)
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setattr(app, "_scheduled_authorized", lambda _: True)
    monkeypatch.setattr(app, "_update_job_status", lambda *a, **k: None)
    monkeypatch.setattr(staging.GitHubStaging, "consume",
                        lambda self, folder, day, now: (shutil.copytree(candidate, folder), reviewed)[1])
    approval = hot.approval_for(candidate, reviewed, DAY)
    monkeypatch.setenv("HOT_WHITE_SERVER_APPROVAL", json.dumps(approval))
    client = app.app.test_client()
    capability = client.get("/api/evening-briefing-capabilities?slot=hot").json
    hot.require_capability(capability)
    for field in ("hot_white_delivery", "news_story_claims"):
        with pytest.raises(ValueError, match="lacks the Hot white"):
            hot.require_capability({key: value for key, value in capability.items() if key != field})
    monkeypatch.setattr(job.requests, "get", lambda *a, **k: Response(capability))
    monkeypatch.setattr(job, "time", SimpleNamespace(sleep=lambda _: None))
    sent = []

    def send(video, caption, folder, *, cover_path, qa, hot_send):
        assert not sent and qa == "hot_white"
        hot_send()
        sent.append("receipt")
        return {"instagram_reel_media_id": "receipt"}

    monkeypatch.setattr(instagram_graph, "publish_reel", send)
    monkeypatch.delenv("DELIVERY_QUEUE_ID", raising=False)
    slot = lambda event: job._hot_white_job(NOW, event=event, day=DAY, forced=False, reuse=False)
    assert slot("schedule")["queued"]
    key = f"{DAY}-hot"
    record, sha = queue.read(key)
    assert record["hot_approval"] == approval
    with pytest.raises(claims.ClaimBlocked, match="different owner"):
        claims.store("fake").reserve(DAY, "hot", OTHER, NOW)
    queue.write({**record, "dispatches": [NOW.isoformat()],
                 "lease_until": (NOW + timedelta(minutes=30)).isoformat()}, sha)
    monkeypatch.setenv("DELIVERY_QUEUE_ID", key)

    def run_worker(thread):
        thread._target(*thread._args, **thread._kwargs)

    monkeypatch.setattr(app.threading.Thread, "start", run_worker)

    def route(url, *, headers, params, files, timeout):
        assert headers["X-News-Story-Claims"] == claims.CAPABILITY
        assert params["format"] == hot.FORMAT
        response = client.post("/api/evening-briefing-artifact", query_string=params, headers=headers,
                               data={name: (BytesIO(value.read()), filename)
                                     for name, (filename, value) in files.items()})
        result = Response(response.json)
        result.status_code, result.text = response.status_code, response.get_data(as_text=True)
        return result

    params = {"date": DAY, "edition": "daily_news", "slot": "hot", "publish": "true",
              "queue_id": key, "format": hot.FORMAT}
    headers = {"X-News-Story-Claims": claims.CAPABILITY, "X-Content-History-Token": "fake"}
    def direct(params):
        fields = {**hot.files(), **{key: value for key, value in hot.MEDIA.items()
                                   if (candidate / value[0]).is_file()}}
        return client.post("/api/evening-briefing-artifact", query_string=params, headers=headers,
                           data={k: (BytesIO((candidate / name).read_bytes()), name)
                                 for k, (name, _) in fields.items()})

    for config in (None, {**approval, "video_sha256": "changed"}):
        monkeypatch.setenv("HOT_WHITE_SERVER_APPROVAL", json.dumps(config))
        assert direct(params).status_code == 400
    monkeypatch.setenv("HOT_WHITE_SERVER_APPROVAL", json.dumps(approval))
    assert direct({**params, "date": "2026-12-09"}).status_code == 400
    leased, sha = queue.read(key)
    for changed in ({"hot_approval": {**approval, "video_sha256": "changed"}},
                    {"script": {**leased["script"], "title": "Changed title"}}):
        queue.write({**leased, **changed}, sha)
        response = direct(params)
        assert response.status_code == 400 and "differs from the approved export" in response.json["error"]
        _, sha = queue.read(key)
    queue.write(leased, sha)
    assert sent == []

    monkeypatch.setattr(job.requests, "post", route)
    monkeypatch.setattr(job, "wait_for_publication", lambda *a, **k: ledgers["hot"].read(DAY)[0])
    assert slot("workflow_dispatch")["instagram_reel_media_id"] == "receipt"
    assert queue.read(key)[0]["state"] == "published"
    assert backend.document["claims"][record["story_claim"]]["state"] == "published"
    assert slot("workflow_dispatch")["instagram_reel_media_id"] == "receipt"
    assert sent == ["receipt"]


@pytest.mark.parametrize("trial_day", ["", "2026-12-09", "2026-12-11", DAY])
def test_hosted_runner_only_requests_white_on_trial_date(monkeypatch, trial_day):
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setenv("HOT_WHITE_TRIAL_DATE", trial_day)
    monkeypatch.setenv("HOT_WHITE_CANARY", "1")
    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setenv("REEL_EDITION", "daily_news")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("CRONISPHERE_PUBLIC_URL", raising=False)
    called = []
    def selected(now, **kwargs):
        called.append(kwargs["day"])
        return {"selected": True}
    monkeypatch.setattr(job, "_hot_white_job", selected)
    if trial_day == DAY:
        monkeypatch.delenv("HOT_WHITE_CANARY")
        assert job.main() == {"selected": True}
        assert called == [DAY]
    else:
        with pytest.raises(KeyError, match="CRONISPHERE_PUBLIC_URL"):
            job.main()
        assert called == []


def test_scheduled_dated_hot_trial_does_not_substitute_an_ordinary_post(monkeypatch):
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setenv("HOT_WHITE_TRIAL_DATE", DAY)
    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setenv("REEL_EDITION", "daily_news")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("DELIVERY_QUEUE_ID", raising=False)
    monkeypatch.delenv("CRONISPHERE_PUBLIC_URL", raising=False)
    monkeypatch.setattr(job, "_hot_white_job", lambda *a, **k: None)
    assert job.main() == {"date": DAY, "skipped": True, "reason": "no_authorized_white_hot_candidate"}


@pytest.mark.parametrize("incompatible_checkpoint", [False, True])
def test_preview_and_empty_stage_return_without_receiver(tmp_path, boundaries, monkeypatch, incompatible_checkpoint):
    from tools import daily_news_sources, reel_checkpoint

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setattr(claims, "store", forbidden)
    monkeypatch.setattr(job, "upload_artifact", forbidden)
    monkeypatch.setattr(job, "wait_for_deployment", forbidden)
    monkeypatch.setattr(delivery_queue, "defer", forbidden)
    monkeypatch.delenv("DELIVERY_QUEUE_ID", raising=False)
    for key, value in {"HOT_WHITE_CANARY": "1", "GITHUB_TOKEN": "fake", "GITHUB_REPOSITORY": "example/test",
                       "CRONISPHERE_PUBLIC_URL": "https://receiver.test", "SCHEDULED_POST_SECRET": "fake",
                       "REEL_SLOT": "hot", "REEL_EDITION": "daily_news", "GITHUB_RUN_ID": "123",
                       "EDITORIAL_DATE": DAY, "GITHUB_EVENT_NAME": "workflow_dispatch",
                       "PUBLISH_EVENING": "false", "HOT_WHITE_REVIEW_INPUT": "true"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("CRONISPHERE_PUBLIC_URL")
    monkeypatch.delenv("SCHEDULED_POST_SECRET")
    fixture = tmp_path / "saved"
    script = saved_inputs(fixture)
    monkeypatch.setattr(job, "recent_story_context", lambda *a, **k: [])
    monkeypatch.setattr(job, "published_peer_context", lambda *a, **k: ("", []))
    monkeypatch.setattr(reel_checkpoint, "restore", lambda *a, **k: None)
    if incompatible_checkpoint:
        from copy import deepcopy
        cached = deepcopy(script)
        cached["title"] = "Officials debate new sentencing powers."
        for report in cached["sources"]:
            report["url"] += "-old"
        with pytest.raises(ValueError, match="Hot headline (?:metadata differs|differs)"):
            job.check_hot_preview_script(cached, DAY, NOW)
        monkeypatch.setattr(job, "resume_script", lambda *a, **k: cached)

    def select(*args, **options):
        expected_exclusions = {report["url"] for report in cached["sources"]} if incompatible_checkpoint else set()
        assert options["excluded_urls"] == expected_exclusions
        return script["sources"]

    def write(*args, **options):
        assert "opening scene's evidence" in options["correction"]
        return script
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", select)
    monkeypatch.setattr(job, "build_script", write)
    monkeypatch.setattr(boundaries[2]["hot"], "recent_assets", lambda _: [], raising=False)
    def cache(script, folder, ffmpeg):
        for name in ("narration.wav", "narration_cache.json"):
            shutil.copyfile(fixture / name, folder / name)
    monkeypatch.setattr(job, "cache_narration", cache)
    monkeypatch.setattr(job, "render_with_visual_recovery", forbidden)
    monkeypatch.setattr(job, "validate_artifact", forbidden)
    result = job.main()
    assert result["published"] is False and result["preview"]["run_id"] == "123"
    folder = Path("output/evening_briefing")
    assert staging.preview_record(folder, DAY) == result["preview"]
    assert not (folder / "writing/rejected_stories.json").exists()
    monkeypatch.setattr(staging.GitHubStaging, "consume", lambda *a, **k: None)
    assert job._hot_white_job(NOW, event="schedule", day=DAY, forced=False, reuse=False) is None


def test_white_review_input_rejects_publish_before_delivery(monkeypatch):
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setenv("HOT_WHITE_REVIEW_INPUT", "true")
    monkeypatch.setenv("HOT_WHITE_TRIAL_DATE", DAY)
    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setattr(job, "_hot_white_job", forbidden)
    with pytest.raises(ValueError, match="requires an automatic same-day Hot preview"):
        job.main()


@pytest.mark.parametrize("scenario", ["eligible", "retained_invalid", "no_alternative", "ordinary"])
def test_hot_selects_corroborated_pair_only_for_white_preview(tmp_path, boundaries, monkeypatch, capsys, scenario):
    from unittest.mock import Mock

    from tests.test_news_source_pool import airport_pair_reports, mock_airport_feeds
    from tools import daily_news_sources, evening_render, reel_checkpoint, reel_editorial_retry, reel_run_result

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setattr(daily_news_sources, "datetime", Fixed)
    for key in ("DELIVERY_QUEUE_ID", "NEWS_SOURCE_URLS", "NEWS_SINGLE_SOURCE", "NEWS_REPLACE_QUEUED",
                "REPLAY_SOURCE_RUN", "REPLAY_EVENING", "REUSE_EVENING_ARTIFACT", "EVENING_PILOT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {"GITHUB_TOKEN": "test", "GITHUB_REPOSITORY": "example/test", "GITHUB_RUN_ID": "123",
                       "EDITORIAL_DATE": DAY, "REEL_SLOT": "hot", "REEL_EDITION": "daily_news",
                       "GITHUB_EVENT_NAME": "workflow_dispatch", "PUBLISH_EVENING": "false",
                       "HOT_WHITE_REVIEW_INPUT": str(scenario != "ordinary").lower()}.items():
        monkeypatch.setenv(key, value)

    reports = airport_pair_reports(NOW)
    fetched = mock_airport_feeds(monkeypatch, reports[:2] if scenario == "no_alternative" else reports)
    folder = Path("output/evening_briefing")

    def restore(kind, stamp, dest, *, publish_intent):
        assert not publish_intent
        if scenario == "retained_invalid":
            retained = daily_news_sources.select_reports(reports[:2], now=NOW)
            hot.dump(dest / "sources.json", retained)

    monkeypatch.setattr(reel_checkpoint, "restore", restore)
    monkeypatch.setattr(job, "recent_story_context", lambda *args, **kwargs: [])
    monkeypatch.setattr(job, "published_peer_context", lambda *args, **kwargs: ("", ()))
    for module, method in [(claims, "store"), (delivery_queue, "defer"), (staging.GitHubStaging, "stage"),
                           (job, "upload_artifact"), (job, "wait_for_deployment"), (job, "render_with_visual_recovery")]:
        monkeypatch.setattr(module, method, forbidden)

    class AtOrdinaryWriter(Exception):
        pass

    def write(writer, sources, day, folder, **options):
        if scenario == "ordinary":
            raise AtOrdinaryWriter()
        return {"date": day, "sources": sources}

    writer = Mock(side_effect=write)
    narration = Mock()
    save = Mock(return_value={"run_id": "123"})
    monkeypatch.setattr(reel_editorial_retry, "write_story", writer)
    monkeypatch.setattr(job, "cache_narration", narration)
    monkeypatch.setattr(staging, "save_preview", save)
    monkeypatch.setattr(job, "check_hot_preview_script", lambda script, *args: script)
    monkeypatch.setattr(evening_render, "build_caption", lambda script: "caption")

    if scenario == "ordinary":
        with pytest.raises(AtOrdinaryWriter):
            job.main()
    else:
        result = reel_run_result._report(job.main, "hot")
        assert result["published"] is False
    if scenario == "no_alternative":
        assert result["skipped"] and result["reason"] == "no_corroborated_white_hot_pair"
        assert capsys.readouterr().out.count("SKIPPED no_corroborated_white_hot_pair") == 1
        writer.assert_not_called()
        assert not (folder / "sources.json").exists()
    else:
        writer.assert_called_once()
        sources = writer.call_args.args[1]
        assert {source["newsroom"] for source in sources} == (
            {"Engadget", "Wired"} if scenario == "ordinary" else {"Engadget", "Ars Technica"})
        assert [source["id"] for source in sources] == ["s0", "s1"]
        assert set(fetched) == {report["url"] for report in reports}
    if scenario in {"eligible", "retained_invalid"}:
        narration.assert_called_once()
        save.assert_called_once()
    else:
        narration.assert_not_called()
        save.assert_not_called()


@pytest.fixture
def grounded_responses(tmp_path):
    from copy import deepcopy

    from tests.test_hot_white_canary import LINES

    fixture = saved_inputs(tmp_path / "mock-reviewed-input", short_headline=False)
    good = {"sentences": [{"text": line, "evidence": [{"source_id": f"s{i % 2}", "evidence_id": str(i // 2)}]}
                          for i, line in enumerate(LINES)]}
    malformed = deepcopy(good)
    malformed["sentences"][2]["text"] = LINES[2] + " It shows the result."
    packaging = {"title": LINES[0], "why_it_matters": fixture["caption"], "question": fixture["question"],
                 "scenes": [{"headline": scene["headline"], "visual_query": query}
                            for scene, query in zip(fixture["scenes"],
                                ("weather station", "phone app", "humidity sensor", "device storage"))]}
    return fixture["sources"], malformed, good, packaging, fixture["fact_review"]


@pytest.mark.parametrize("failure,calls,match", [
    (None, 4, None),
    ("missing_stop", 4, None),
    ("semicolon_cleanup", 3, None),
    ("repair_shape", 2, "one complete sentence"),
    ("repair_evidence", 2, "supplied source_id/evidence_id"),
    ("repair_figure", 2, "absent from its selected source"),
    ("first_evidence", 1, "supplied source_id/evidence_id"),
    ("first_shape_and_evidence", 1, "supplied source_id/evidence_id"),
    ("first_shape_and_figure", 1, "absent from its selected source"),
    ("first_shape_and_newsroom", 1, "two independent newsrooms"),
    ("first_shape_and_length", 1, "Split this long sentence"),
    ("first_quota", 1, "daily quota"),
    ("review_rejects", 4, "failed review"),
])
def test_private_hot_sentence_shape_repair_is_bounded(
        tmp_path, boundaries, monkeypatch, grounded_responses, failure, calls, match):
    from unittest.mock import Mock

    from tools import daily_news_sources, evening_script, openrouter_client, reel_checkpoint

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(job, "datetime", Fixed)
    for key in ("DELIVERY_QUEUE_ID", "NEWS_SOURCE_URLS", "NEWS_SINGLE_SOURCE", "NEWS_REPLACE_QUEUED",
                "REPLAY_SOURCE_RUN", "REPLAY_EVENING", "REUSE_EVENING_ARTIFACT", "EVENING_PILOT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {"GITHUB_TOKEN": "test", "GITHUB_REPOSITORY": "example/test", "GITHUB_RUN_ID": "123",
                       "EDITORIAL_DATE": DAY, "REEL_SLOT": "hot", "REEL_EDITION": "daily_news",
                       "GITHUB_EVENT_NAME": "workflow_dispatch", "PUBLISH_EVENING": "false",
                       "HOT_WHITE_REVIEW_INPUT": "true", "EVENING_SCRIPT_MODEL": "fixture/writer:free"}.items():
        monkeypatch.setenv(key, value)

    sources, malformed, good, packaging, verdict = grounded_responses
    monkeypatch.setattr(reel_checkpoint, "restore", lambda *args, **kwargs: None)
    monkeypatch.setattr(job, "recent_story_context", lambda *args, **kwargs: [])
    monkeypatch.setattr(job, "published_peer_context", lambda *args, **kwargs: ("", ()))
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", lambda *args, **kwargs: sources)
    for module, method in [(claims, "store"), (delivery_queue, "defer"), (staging.GitHubStaging, "stage"),
                           (job, "upload_artifact"), (job, "wait_for_deployment"), (job, "render_with_visual_recovery"),
                           (openrouter_client, "get_available_free_models")]:
        monkeypatch.setattr(module, method, forbidden)
    narration = Mock()
    save = Mock(return_value={"run_id": "123"})
    monkeypatch.setattr(job, "cache_narration", narration)
    monkeypatch.setattr(staging, "save_preview", save)

    first, second = malformed, good
    if failure == "semicolon_cleanup":
        first = good
        first["sentences"][2]["text"] = (
            "Its dedicated humidity sensor measures changes in indoor moisture as the air around the device changes; "
            "the dedicated sensor built into the casing lets the weather station track humidity inside a room."
        )
        # This candidate is accepted by the original deterministic splitter.
        expected_narration, _ = evening_script.grounded_narration(first, sources)
        assert len(evening_script.split_long_clauses(first)["sentences"]) == 5
        packaging["scenes"][1]["visual_query"] = "humidity sensor"
        packaging["scenes"][2]["visual_query"] = "weather station casing"
    if failure == "missing_stop":
        first["sentences"][2]["text"] = good["sentences"][2]["text"].rstrip(".")
    if failure == "first_evidence":
        first = good
    if failure in {"first_evidence", "first_shape_and_evidence"}:
        first["sentences"][-1]["evidence"][0]["evidence_id"] = "invented"
    elif failure == "first_shape_and_figure":
        first["sentences"][-1]["text"] = "The device stores 909 readings."
    elif failure == "first_shape_and_newsroom":
        for claim in first["sentences"]:
            claim["evidence"][0]["source_id"] = "s0"
    elif failure == "first_shape_and_length":
        first["sentences"][-1]["text"] = "The device stores measurements " + "locally " * 50 + "indoors."
    elif failure == "first_quota":
        first = openrouter_client.DailyFreeQuotaExhausted("daily quota")
    elif failure == "repair_shape":
        second = malformed
    elif failure == "repair_evidence":
        second["sentences"][-1]["evidence"][0]["source_id"] = "invented"
    elif failure == "repair_figure":
        second["sentences"][-1]["text"] = "The device stores 909 readings."
    elif failure == "review_rejects":
        verdict.update(supported=False, issues=["Unsupported spoken claim"], narration_issues=["Unsupported spoken claim"])

    responses = [first, packaging, verdict] if failure == "semicolon_cleanup" else [first, second, packaging, verdict]
    provider = Mock(side_effect=responses[:calls])
    monkeypatch.setattr(openrouter_client, "generate_json", provider)
    if match is None:
        result = job.main()
        assert result == {"ok": True, "published": False, "preview": {"run_id": "123"}}
        narration.assert_called_once()
        save.assert_called_once()
    else:
        error = openrouter_client.DailyFreeQuotaExhausted if failure == "first_quota" else evening_script.EditorialRejected
        with pytest.raises(error, match=match):
            job.main()
        narration.assert_not_called()
        save.assert_not_called()
    assert provider.call_count == calls
    requests = [json.loads(call.kwargs["user"]) for call in provider.call_args_list]
    writes = [payload for payload in requests if "response_schema" in payload]
    assert len(writes) == (1 if failure == "semicolon_cleanup" else min(calls, 2))
    if len(writes) == 2:
        assert writes[0]["reports"] == writes[1]["reports"] == sources
        assert writes[0]["source_evidence"] == writes[1]["source_evidence"]
        assert writes[1]["sentence_shape_items"] == [3]
        assert "Fix only" in writes[1]["revision_instruction"]
        assert provider.call_args_list[0].kwargs["model"] == provider.call_args_list[1].kwargs["model"]
    if failure == "semicolon_cleanup":
        (review,) = [payload for payload in requests if "script" in payload]
        assert " ".join(scene["narration"] for scene in review["script"]["scenes"]) == expected_narration
    elif calls == 4:
        (review,) = [payload for payload in requests if "script" in payload]
        assert review["reports"] == sources
        assert [scene["narration"] for scene in review["script"]["scenes"]] == [
            item["text"] for item in good["sentences"]]
    else:
        assert all("script" not in payload for payload in requests)


@pytest.mark.parametrize("mode", ["hot_default", "hot_candidate", "ordinary"])
def test_sentence_shape_repair_does_not_change_other_writers(
        tmp_path, monkeypatch, grounded_responses, mode):
    from unittest.mock import Mock

    from tools import evening_script, openrouter_client

    sources, malformed, good, packaging, verdict = grounded_responses
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "fixture/writer:free")
    monkeypatch.setenv("HOT_WHITE_CANARY", "1")
    approvals = [malformed, good, packaging, verdict] if mode == "ordinary" else [malformed]
    provider = Mock(side_effect=approvals)
    monkeypatch.setattr(openrouter_client, "generate_json", provider)
    if mode == "ordinary":
        script = evening_script.build_script(sources, DAY, tmp_path / "write")
        assert script["fact_review"] == verdict
        assert provider.call_count == 4
        repair = json.loads(provider.call_args_list[1].kwargs["user"])
        assert "sentence_shape_items" not in repair
        assert "Repair the failed sentences" in repair["revision_instruction"]
    else:
        with pytest.raises(evening_script.EditorialRejected, match="one complete sentence"):
            if mode == "hot_candidate":
                hot.write_candidate(sources, {"hot": [], "news": []}, DAY, tmp_path / "write", now=NOW)
            else:
                evening_script.build_script(sources, DAY, tmp_path / "write", hot_clock=NOW)
        provider.assert_called_once()

    with pytest.raises(evening_script.GroundedSentenceShapeError, match="one complete sentence"):
        evening_script.grounded_narration(malformed, sources)


@pytest.mark.parametrize("mode", ["hot", "private"])
@pytest.mark.parametrize("defect", [None, "rewritten", "invented"])
def test_hot_can_add_one_grounded_sentence(tmp_path, monkeypatch, grounded_responses, mode, defect):
    from copy import deepcopy
    from unittest.mock import Mock

    from tools import evening_script, openrouter_client

    sources, _, complete, packaging, verdict = grounded_responses
    short = {"sentences": deepcopy(complete["sentences"][:3])}
    if defect == "rewritten":
        complete["sentences"][0]["text"] = complete["sentences"][1]["text"]
    elif defect == "invented":
        complete["sentences"][3]["evidence"][0]["evidence_id"] = "invented"
    provider = Mock(side_effect=[short, complete] + ([packaging, verdict] if defect is None else []))
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "fixture/writer:free")
    monkeypatch.setattr(openrouter_client, "generate_json", provider)
    options = {"hot_slot": True} if mode == "hot" else {"hot_clock": NOW, "allow_hot_sentence_shape_repair": True}
    if defect is None:
        script = evening_script.build_script(sources, DAY, tmp_path / "write", **options)
        assert script["narration"] == " ".join(item["text"] for item in complete["sentences"])
        assert provider.call_count == 4  # Initial write, one addition, packaging, independent review.
    else:
        error = "preserve the first three" if defect == "rewritten" else "supplied source_id/evidence_id"
        with pytest.raises(evening_script.EditorialRejected, match=error):
            evening_script.build_script(sources, DAY, tmp_path / "write", **options)
        assert provider.call_count == 2
    initial, repair = [json.loads(call.kwargs["user"]) for call in provider.call_args_list[:2]]
    assert repair["previous_response"] == short
    assert initial["source_evidence"] == repair["source_evidence"]
    assert "Append exactly one" in repair["revision_instruction"]


def test_files_accepts_one_cited_report_and_supported_figures(tmp_path, monkeypatch, grounded_responses):
    from unittest.mock import Mock

    from tools import evening_script, openrouter_client

    sources, _, response, packaging, verdict = grounded_responses
    for source in sources:
        source["edition"] = "tech_files"
    sources[0]["text"] += " The device has ranges of 20, 21, 22, 23 and 24 units for sensor readings."
    for item in response["sentences"]:
        item["evidence"] = [{"source_id": "s0", "evidence_id": "0"}]
    response["sentences"][2]["text"] = "Its humidity sensor has 20, 21, 22, 23 and 24 unit ranges."
    provider = Mock(side_effect=[response, packaging, verdict])
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "fixture/writer:free")
    monkeypatch.setattr(openrouter_client, "generate_json", provider)
    script = evening_script.build_script(sources, DAY, tmp_path / "write")
    assert len(script["sources"]) == 2
    assert {ref["source_id"] for scene in script["scenes"] for ref in scene["evidence"]} == {"s0"}
    assert provider.call_count == 3
    audit = json.loads((tmp_path / "write/narration_quality.json").read_text())
    assert audit[0]["passed"] and audit[0]["numerical_facts"] == 5
    assert any("exceed the preferred" in message for message in audit[0]["warnings"])
    with pytest.raises(ValueError, match="two independent newsrooms"):
        evening_script.grounded_narration(response, sources[:1])

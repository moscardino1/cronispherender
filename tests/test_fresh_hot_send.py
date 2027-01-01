import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
import json
from threading import Barrier, Lock
from unittest.mock import Mock

import pytest

from tools import dec23_unknown_fence as incident, evening_publish, fresh_hot_send as fresh, instagram_graph
from tools import manual_reel, one_button_hot as hot, one_reel_pilot, reel_pacing, story_claims
from tools.publishing_window import TZ, WindowClosedBeforePublish

DAY = "2026-12-25"
NOW = datetime.fromisoformat(DAY + "T12:00:00").replace(tzinfo=TZ)
RUN = "123456"
HEAD = "a" * 40
DIGEST = "e" * 64
LINK = "https://www.instagram.com/reel/fresh-test/"
STORY = {"reports": [], "refs": ["example.com/dutch-glasses"], "title": "Dutch court bans Meta smart glasses",
         "narration": "A Dutch court stopped Meta smart glasses sales"}


@pytest.fixture
def history(monkeypatch):
    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "moscardino1/cronispherender")
    monkeypatch.delenv("CRONISPHERE_FRESH_HOT_REPEATABLE", raising=False)
    monkeypatch.setenv("TECH_HISTORY_STATE_BRANCH", "cronisphere-history-state")
    pilot = {"state": "accepted_no_retry", "route": "fresh-hot-v1", "slot": "hot",
             "date": fresh.LEGACY_DAY, "run_id": "888", "action_run_id": "888",
             "manifest_sha256": "f" * 64, "accepted_at": fresh.LEGACY_DAY + "T14:00:00-05:00"}
    receipt = {"date": fresh.LEGACY_DAY, "state": "published", "one_button_run_id": "888",
               "story_claim": "legacy", "story_artifact": {"video": "123"},
               "instagram_reel_media_id": "321", "instagram_reel_permalink": LINK}
    claim = {"day": fresh.LEGACY_DAY, "slot": "hot", "state": "published", "story": STORY,
             "artifact": receipt["story_artifact"], "media_id": "321"}
    files = {one_reel_pilot.STATE_PATH: pilot, fresh.LEGACY_PATH: receipt,
             story_claims.PATH: {"version": 1, "claims": {"legacy": claim}}}
    lock = Lock()
    writes = []

    def response(data, status=200):
        return Mock(status_code=status, json=Mock(return_value=data))

    def request(method, path, **kwargs):
        if method == "PUT":
            with lock:
                writes.append(path)
                assert "sha" not in kwargs["json"]
                if path in files:
                    return response({}, 409)
                files[path] = json.loads(base64.b64decode(kwargs["json"]["content"]))
                return response({}, 201)
        if path.startswith("/git/ref/heads/"):
            return response({"object": {"sha": HEAD}})
        if path == f"/git/commits/{HEAD}":
            return response({"sha": HEAD, "tree": {"sha": "c" * 40}})
        if path == "/git/trees/" + "c" * 40:
            assert kwargs["params"] == {"recursive": "1"}
            return response({"truncated": False, "tree": [
                {"path": name.removeprefix("/contents/"), "type": "blob"} for name in files]})
        assert kwargs["params"] == {"ref": HEAD}
        if path in files:
            content = json.dumps(files[path]).encode()
            return response({"size": len(content), "sha": "b" * 40, "encoding": "base64",
                             "content": base64.b64encode(content).decode()})
        names = [name.removeprefix(path + "/") for name in files if name.startswith(path + "/")]
        return response([{"name": name, "type": "file"} for name in names] if names else {}, 200 if names else 404)

    monkeypatch.setattr(fresh.DailySend, "_request", lambda self, *a, **kw: request(*a, **kw))
    monkeypatch.setattr(story_claims.GitHubClaims, "_request", lambda self, *a, **kw: request(*a, **kw))
    return files, writes


def test_first_day_reserves_without_modifying_legacy_evidence(history):
    files, writes = history
    legacy = deepcopy(files)
    store = fresh.DailySend("fixture")
    assert fresh.day_for(datetime.fromisoformat("2026-12-26T03:59:00+00:00")) == DAY
    marker = store.reserve(DAY, RUN, DIGEST, NOW)
    store.check(DAY, owned=marker)
    assert files == {**legacy, store.path(DAY): marker}
    assert writes == [store.path(DAY)]
    for other in (RUN, "456789"):
        with pytest.raises(manual_reel.Held, match="day_already_consumed"):
            store.reserve(DAY, other, DIGEST, NOW)
    assert len(writes) == 1
    with pytest.raises(manual_reel.Held, match="day_already_consumed"):
        store.check(fresh.LEGACY_DAY)


def test_signed_send_entry_without_render_switch_uses_one_marker_per_run(history, monkeypatch, tmp_path):
    from flask import Flask

    app = Flask(__name__)
    hot.register(app, Lock(), fresh_hot=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hot, "now", lambda: NOW)
    monkeypatch.setattr(hot, "state_token", lambda: "fixture")
    monkeypatch.setattr(hot.render_reel_preview, "authorized_action", lambda bearer, *_a, **_k: bearer == "known")

    def at_export(_pack, _folder, run, day):
        assert fresh.active_run() == run == RUN
        assert day == DAY
        fresh.RunSend("fixture").reserve(day, run, DIGEST, NOW)
        raise manual_reel.Held("fixture_stops_before_provider")

    monkeypatch.setattr(hot, "unpack_hot_archive", at_export)
    client = app.test_client()
    path = f"{hot.FRESH_ROUTE}/{RUN}/send"
    kwargs = {"data": b"fixed archive fixture", "content_type": "application/zip",
              "headers": {"Authorization": "Bearer known"}}
    assert client.post(path, **kwargs).json["reason"] == "fixture_stops_before_provider"
    assert client.post(path, **kwargs).json["reason"] == "fresh_hot_run_already_consumed"
    assert client.post(f"{hot.FRESH_ROUTE}/888/send", **kwargs).json["reason"] == "fresh_hot_run_already_consumed"


def test_fresh_receipt_get_reads_the_authenticated_run_not_the_day(history, monkeypatch):
    from flask import Flask

    files, _ = history
    files[f"/contents/hot-news/{DAY}.json"] = {
        "date": DAY, "state": "published", "one_button_run_id": "other",
        "instagram_reel_media_id": "other", "instagram_reel_permalink": LINK,
    }
    files[fresh.RunSend.receipt_path(RUN)] = {
        "date": DAY, "state": "published", "one_button_run_id": RUN,
        "instagram_reel_media_id": "301", "instagram_reel_permalink": LINK,
    }
    def read_receipt(self, method, path, **kwargs):
        assert method == "GET" and kwargs["params"]["ref"] == self.branch
        if path not in files:
            return Mock(status_code=404)
        content = base64.b64encode(json.dumps(files[path]).encode()).decode()
        return Mock(status_code=200, json=Mock(return_value={"content": content, "sha": "b" * 40}))

    monkeypatch.setattr(evening_publish.FreshRunLedger, "_request", read_receipt)
    app = Flask(__name__)
    hot.register(app, Lock(), fresh_hot=True)
    monkeypatch.setattr(hot, "now", lambda: NOW)
    monkeypatch.setattr(hot, "state_token", lambda: "fixture")
    monkeypatch.setattr(hot.render_reel_preview, "authorized_action", lambda bearer, *_a, **_k: bearer == "known")
    response = app.test_client().get(f"{hot.FRESH_ROUTE}/{RUN}/receipt",
                                     headers={"Authorization": "Bearer known"})
    assert response.status_code == 200
    assert response.json["instagram_reel_media_id"] == "301"
    files[fresh.RunSend.receipt_path(RUN)] = {
        "date": DAY, "state": "not_published", "one_button_run_id": RUN,
        "qa_reason": "A narrated scene lacks reviewed source attribution"}
    rejected = app.test_client().get(f"{hot.FRESH_ROUTE}/{RUN}/receipt",
                                     headers={"Authorization": "Bearer known"})
    assert rejected.status_code == 409
    assert rejected.json["reason"] == "A narrated scene lacks reviewed source attribution"
    del files[fresh.RunSend.receipt_path(RUN)]
    missing = app.test_client().get(f"{hot.FRESH_ROUTE}/{RUN}/receipt",
                                    headers={"Authorization": "Bearer known"})
    assert missing.json["reason"] == "same_run_receipt_unavailable"


def test_fresh_music_route_serves_the_manifest_pinned_single_file(monkeypatch):
    from flask import Flask
    from tools import nautico_music
    from hashlib import sha256

    app = Flask(__name__)
    hot.register(app, Lock(), fresh_hot=True)
    monkeypatch.setattr(hot.render_reel_preview, "authorized_action", lambda bearer, *_a, **_k: bearer == "known")
    response = app.test_client().get(f"{hot.FRESH_ROUTE}/{RUN}/no-send/music",
                                     headers={"Authorization": "Bearer known"})
    assert response.status_code == 200
    assert sha256(response.data).hexdigest() == nautico_music.single_manifest()["sha256"]
    assert response.headers["Cache-Control"] == "private, no-store"


def test_confirmed_scope_does_not_block_the_next_toronto_day(history):
    files, writes = history
    store = fresh.DailySend("fixture")
    store.reserve(DAY, RUN, DIGEST, NOW)
    files[f"/contents/hot-news/{DAY}.json"] = {
        "date": DAY, "state": "published", "one_button_run_id": RUN,
        "fresh_hot_manifest_sha256": DIGEST, "instagram_reel_media_id": "301",
    }
    tomorrow = NOW + timedelta(days=1)
    tomorrow_day = fresh.day_for(tomorrow)
    second = store.reserve(tomorrow_day, "999", "a" * 64, tomorrow)
    assert second["run_id"] == "999"
    assert writes == [store.path(DAY), store.path(tomorrow_day)]



def test_run_reservation_outside_the_window_still_requires_same_toronto_day(history):
    _, writes = history
    with fresh.run_scope(RUN):
        store = fresh.RunSend("fixture")
        with pytest.raises(manual_reel.Held, match="editorial_day_changed"):
            store.reserve(DAY, RUN, DIGEST, NOW + timedelta(days=1))
        assert not writes
        assert store.reserve(DAY, RUN, DIGEST, NOW.replace(hour=4))["run_id"] == RUN
    assert len(writes) == 1


@pytest.mark.parametrize("missing", [one_reel_pilot.STATE_PATH, fresh.LEGACY_PATH, story_claims.PATH])
def test_missing_legacy_state_cannot_open_a_new_day(history, missing):
    files, writes = history
    files.pop(missing)
    with pytest.raises(manual_reel.Held, match="history_unverified"):
        fresh.DailySend("fixture").reserve(DAY, RUN, DIGEST, NOW)
    assert not writes


def test_absent_scope_with_same_day_claim_and_tampered_marker_hold(history):
    files, writes = history
    store = fresh.DailySend("fixture")
    files[story_claims.PATH]["claims"]["earlier"] = {"day": DAY, "slot": "hot", "state": "reserved", "story": STORY}
    with pytest.raises(manual_reel.Held, match="same_day_claim_exists"):
        store.check(DAY)
    files[story_claims.PATH]["claims"].pop("earlier")
    marker = store.reserve(DAY, RUN, DIGEST, NOW)
    files[store.path(DAY)] = {**marker, "manifest_sha256": "changed"}
    with pytest.raises(manual_reel.Held, match="history_unverified"):
        store.check(DAY)
    with pytest.raises(manual_reel.Held, match="prior_attempt_unresolved"):
        files[store.path(DAY)] = marker
        store.check("2026-12-26")
    assert len(writes) == 1


def test_atomic_reservation_race_and_lost_response(history, monkeypatch):
    files, writes = history
    store = fresh.DailySend("fixture")
    original = store._request
    barrier = Barrier(2)

    def request(method, *args, **kwargs):
        if method == "PUT":
            barrier.wait(timeout=5)
        return original(method, *args, **kwargs)

    monkeypatch.setattr(store, "_request", request)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(store.reserve, DAY, run, DIGEST, NOW) for run in (RUN, "999")]
        outcomes = [task.exception() for task in futures]
    assert sum(outcome is None for outcome in outcomes) == 1
    assert str(next(x for x in outcomes if x)) == "fresh_hot_day_already_consumed"
    assert len(writes) == 2
    files.pop(store.path(DAY))

    def lost(method, *args, **kwargs):
        reply = original(method, *args, **kwargs)
        if method == "PUT":
            raise RuntimeError("lost response")
        return reply

    monkeypatch.setattr(store, "_request", lost)
    with pytest.raises(manual_reel.Held, match="outcome_unknown"):
        store.reserve(DAY, RUN, DIGEST, NOW)
    with pytest.raises(manual_reel.Held, match="day_already_consumed"):
        store.reserve(DAY, RUN, DIGEST, NOW)
    assert len(writes) == 3


def test_ordinary_clock_acquisition_owned_recheck_and_durable_confirmation(monkeypatch):
    old = {"state": "published", "key": "prior-news", "not_before": (NOW + timedelta(minutes=20)).isoformat()}
    clock = Mock()
    clock.read.return_value = old, "blob"
    clock.write.return_value = True
    monkeypatch.setattr(reel_pacing, "PublicationClock", lambda token: clock)
    monkeypatch.setenv("CRONISPHERE_DEC23_UNKNOWN_FENCE", "1")
    candidate = {"script": {"title": "Device manufacturer launches a router"}}
    assert reel_pacing.ready_at("fixture", now=NOW) == NOW + timedelta(minutes=20)
    clock.write.assert_not_called()
    clock.read.return_value = {**old, "not_before": (NOW - timedelta(minutes=1)).isoformat()}, "blob"
    assert reel_pacing.fresh_hot_ready_at("fixture", now=NOW, day=DAY, candidate=candidate,
                                          manifest_sha256=DIGEST) is None
    owner = clock.write.call_args.args[0]
    clock.read.return_value = owner, "reserved-blob"
    reel_pacing.require_reservation("fixture", f"{DAY}-hot", now=NOW, fresh_owner=DIGEST)
    with pytest.raises(RuntimeError, match="no longer owns"):
        reel_pacing.require_reservation("fixture", f"{DAY}-hot", now=NOW, fresh_owner="b" * 64)
    ledger = Mock()
    positive = {"state": "published", "instagram_reel_media_id": "123", "fresh_hot_manifest_sha256": DIGEST}
    ledger.read.return_value = {**positive, "state": "publishing"}, "intent"
    with pytest.raises(RuntimeError, match="durable positive"):
        evening_publish.confirm_fresh_hot_clock(ledger, DAY, "fixture", positive)
    assert clock.write.call_count == 1
    ledger.read.return_value = positive, "receipt"
    evening_publish.confirm_fresh_hot_clock(ledger, DAY, "fixture", positive)
    assert clock.write.call_args.args[0]["instagram_reel_media_id"] == "123"
    assert old["key"] == "prior-news"


@pytest.mark.parametrize("disclosure", [False, True])
def test_guarded_provider_window_still_stops_non_fresh_call(monkeypatch, disclosure):
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "123")
    monkeypatch.setattr("tools.prepublish_qa.check_reel", lambda *_a, **_k: {})
    monkeypatch.setattr(instagram_graph, "_ensure_jpeg", lambda path: path)
    monkeypatch.setattr(instagram_graph, "_public_media_url", lambda *_: "https://example.com/media")
    create = Mock(return_value="container")
    send = Mock()
    monkeypatch.setattr(instagram_graph, "_create_media_container", create)
    monkeypatch.setattr(instagram_graph.requests, "post", send)
    window = Mock(side_effect=WindowClosedBeforePublish("closed"))
    monkeypatch.setattr("tools.publishing_window.require_window", window)
    cover, checkpoint = Mock(), Mock()
    with pytest.raises(WindowClosedBeforePublish):
        instagram_graph.publish_reel("video", "Exact caption", "folder", cover_path="cover",
                                     require_separate_cover=True, verify_cover_send=cover,
                                     exact_caption=True, allow_outside_window=False,
                                     before_provider_send=checkpoint, ai_disclosure=disclosure)
    assert checkpoint.call_count == 2
    assert create.call_args.args[2]["caption"] == "Exact caption"
    assert create.call_args.args[2].get("is_ai_generated") == ("true" if disclosure else None)
    window.assert_called_once()
    send.assert_not_called()


def test_recent_direct_reel_and_old_development_still_block_new_day(history):
    store = fresh.DailySend("fixture")
    store.check(DAY)
    recent = [{"id": "442", "timestamp": NOW - timedelta(minutes=20), "caption": "A directly posted story"}]
    with pytest.raises(manual_reel.Held, match="minimum_publish_gap"):
        manual_reel.check_account(NOW, {"sources": []}, media=recent, enforce_time=True)
    assert hot.overlap([{"title": "Dutch court blocks the sale of Meta glasses",
                         "url": "https://example.com/dutch-glasses?new=link"}], [STORY])


@pytest.mark.parametrize("stop", ["lost_clock", "late_direct_post", "crosses_old_cutoff", "before_old_window", "cap", "duplicate", None])
def test_submit_reserves_before_either_provider_boundary(history, monkeypatch, tmp_path, stop):
    files, writes = history
    at = NOW.replace(hour=4) if stop == "before_old_window" else NOW
    provider = Mock()
    clock = Mock()
    clock_record = {"key": "legacy-news", "state": "published",
                    "not_before": (NOW - timedelta(hours=1)).isoformat()}

    def write_clock(row, sha):
        nonlocal clock_record
        clock_record = row
        return True

    clock.read.side_effect = lambda: (clock_record, "clock-blob")
    clock.write.side_effect = write_clock
    monkeypatch.setattr(reel_pacing, "PublicationClock", lambda token: clock)
    monkeypatch.setattr(hot, "now", lambda: at)
    real_confirm = reel_pacing.confirm
    monkeypatch.setattr(reel_pacing, "confirm", lambda *args, **kwargs: real_confirm(*args, now=at, **kwargs))
    monkeypatch.setattr(hot, "require_enabled", Mock())
    monkeypatch.setattr(hot, "check_binding", Mock())
    monkeypatch.setattr(hot, "account_snapshot", Mock(return_value=([], [])))
    source = {"title": "Router maker adds a new fibre port", "url": "https://example.com/router"}
    if stop == "duplicate":
        source = {"title": "Meta glasses face a sales ban", "url": "https://example.com/dutch-glasses"}
    script = {"title": source["title"], "sources": [source]}
    monkeypatch.setattr(hot, "check_export", Mock(return_value={
        "script": script, "caption": "Exact caption", "quality": {"sha256": "d" * 64}}))
    shared = [STORY]
    monkeypatch.setattr(hot, "shared_stories", lambda *_a, **_k: shared)
    monkeypatch.setattr(one_reel_pilot, "manifest_digest", lambda _: DIGEST)
    recent = []
    monkeypatch.setattr(instagram_graph, "recent_reel_receipts", lambda *_a, **_k: recent.copy())

    def publish(_folder, day, _token, *, manual, slot, one_button_before_provider,
                fresh_hot, fresh_hot_manifest_sha256):
        nonlocal at, clock_record
        assert (day, manual, slot, fresh_hot, fresh_hot_manifest_sha256) == (DAY, True, "hot", True, DIGEST)
        run = fresh.active_run()
        assert run in {RUN, "999"}
        ledger_path = fresh.RunSend.receipt_path(run)
        marker_path = f"/contents/fresh-hot-run-sends/{run}.json"
        assert files[marker_path]["run_id"] == run
        assert clock_record["fresh_hot_manifest_sha256"] == DIGEST
        intent = {"date": DAY, "state": "publishing", "one_button_run_id": run,
                  "fresh_hot_manifest_sha256": DIGEST, "story_claim": run, "story_artifact": {"video": "fresh"}}
        files[ledger_path] = intent
        files[story_claims.PATH]["claims"][run] = {
            "state": "sending", "day": DAY, "slot": "hot", "send_id": "send",
            "story": story_claims.development(script["sources"]), "artifact": intent["story_artifact"]}
        try:
            one_button_before_provider(intent)
        except Exception as exc:
            pytest.fail(f"Unexpected failure at the first provider checkpoint: {exc!r}")
        provider("container")
        if stop == "lost_clock":
            clock_record = {**clock_record, "key": "other-hot"}
        if stop == "late_direct_post":
            recent.append({"id": "91", "timestamp": NOW - timedelta(minutes=10),
                           "caption": "A directly posted story", "media_product_type": "REELS"})
        if stop == "cap":
            recent.extend({"id": str(i), "timestamp": NOW - timedelta(hours=4),
                           "caption": "A separate Reel", "media_product_type": "REELS"}
                          for i in range(3))
        if stop == "crosses_old_cutoff":
            at = NOW.replace(hour=21)
            clock_record["not_before"] = (at + timedelta(minutes=20)).isoformat()
        one_button_before_provider(intent)
        provider("publish")
        result = {**intent, "state": "published", "instagram_reel_media_id": run,
                  "instagram_reel_permalink": LINK}
        files[ledger_path] = result
        ledger = Mock(read=Mock(return_value=(files[ledger_path], "receipt")))
        evening_publish.confirm_fresh_hot_clock(ledger, day, "fixture", result)
        files[story_claims.PATH]["claims"][run].update(state="published", media_id=run)
        shared.append(story_claims.development(script["sources"]))
        return result

    monkeypatch.setattr(evening_publish, "publish", publish)
    monkeypatch.setattr(hot, "receipt", Mock(side_effect=manual_reel.Held("same_run_receipt_unavailable")))
    args = (tmp_path, {}, "fixture", RUN)
    if stop in (None, "late_direct_post", "cap", "crosses_old_cutoff", "before_old_window"):
        assert hot.submit(*args, caller_check=Mock(), fresh_hot=True)["instagram_reel_permalink"] == LINK
        assert [call.args[0] for call in provider.call_args_list] == ["container", "publish"]
        assert clock_record["state"] == "published"
        assert clock_record["not_before"] == (at + timedelta(minutes=120)).isoformat()
        if stop in {"crosses_old_cutoff", "before_old_window"}:
            assert len(writes) == 1
            return
        with pytest.raises(manual_reel.Held, match="run_already_consumed"):
            hot.submit(*args, caller_check=Mock(), fresh_hot=True)
        at = NOW + timedelta(minutes=5)
        other = (tmp_path, {}, "fixture", "999")
        another_source = {"title": "Solar panels launch", "url": "https://sample.net/solar"}
        with pytest.raises(manual_reel.Held, match="development_already_published"):
            hot.submit(*other, caller_check=Mock(), fresh_hot=True)
        script.update(title=another_source["title"], sources=[another_source])
        assert hot.submit(*other, caller_check=Mock(), fresh_hot=True)["instagram_reel_media_id"] == "999"
        assert provider.call_count == 4
        assert len(writes) == 2
    else:
        reasons = {"lost_clock": "send_not_confirmed", "duplicate": "development_already_published"}
        with pytest.raises(manual_reel.Held, match=reasons[stop]):
            hot.submit(*args, caller_check=Mock(), fresh_hot=True)
        assert [call.args[0] for call in provider.call_args_list] == ([] if stop == "duplicate" else ["container"])
        assert clock_record["state"] == ("published" if stop == "duplicate" else "reserved")
        assert len(writes) == (0 if stop == "duplicate" else 1)


def test_verify_only_context_does_not_use_reservations_or_provider(history, monkeypatch, tmp_path):
    _, writes = history
    monkeypatch.delenv("CRONISPHERE_FRESH_HOT_REPEATABLE", raising=False)
    guard = Mock(side_effect=AssertionError("verify-only used live reservation"))
    monkeypatch.setattr(hot, "check_send_entry", guard)
    monkeypatch.setattr(reel_pacing, "fresh_hot_ready_at", guard)
    monkeypatch.setattr(instagram_graph, "publish_reel", guard)
    monkeypatch.setattr(hot, "account_snapshot", Mock(return_value=([], [])))
    monkeypatch.setattr(hot, "music_file", Mock(return_value=tmp_path / "kit"))
    monkeypatch.setattr(hot, "shared_stories", lambda *_a, **_k: [])
    monkeypatch.setattr("tools.run_evening_briefing_job.recent_story_context", lambda *_a, **_k: [])
    monkeypatch.setattr("tools.reel_cover_colors.plan", Mock(return_value={"color": "pink"}))
    assert hot.context("fixture", NOW, fresh_hot=True, verify_only=True)["date"] == DAY
    guard.assert_not_called()
    assert not writes


@pytest.mark.parametrize("send_day", [DAY, fresh.LEGACY_DAY])
def test_runs_can_publish_repeatedly_on_same_day_without_overwriting(history, send_day):
    files, writes = history
    legacy = deepcopy(files)
    # A fresh receipt never consumes the day; each authenticated run has its own fence.
    for index in range(2):
        run = str(100 + index)
        with fresh.run_scope(run):
            store = fresh.RunSend("fixture")
            at = datetime.fromisoformat(send_day + "T12:00:00-05:00").replace(minute=index)
            marker = store.reserve(send_day, run, DIGEST, at)
            path = store.receipt_path(run)
            row = {"date": send_day, "state": "published", "one_button_run_id": run,
                   "fresh_hot_manifest_sha256": DIGEST, "instagram_reel_media_id": str(index + 1)}
            row.update(story_claim=run, story_artifact={"video": run})
            files[story_claims.PATH]["claims"][run] = {
                "day": send_day, "slot": "hot", "state": "published", "story": STORY,
                "artifact": row["story_artifact"], "media_id": row["instagram_reel_media_id"]}
            files[path] = row
            with pytest.raises(manual_reel.Held, match="run_already_consumed"):
                store.reserve(send_day, run, DIGEST, at)
    assert len(writes) == 2
    assert all(files[path] == row for path, row in legacy.items() if path != story_claims.PATH)
    assert files[story_claims.PATH]["claims"]["legacy"] == legacy[story_claims.PATH]["claims"]["legacy"]
    assert len([path for path in files if "fresh-hot-run-receipts/" in path]) == 2


def test_run_that_never_reached_the_provider_admits_a_second_run(history):
    files, writes = history
    with fresh.run_scope(RUN):
        fresh.RunSend("fixture").reserve(DAY, RUN, DIGEST, NOW)
    # A claim still reserved was never authorised for the provider, so the attempt is spent.
    files[story_claims.PATH]["claims"][RUN] = {"day": DAY, "slot": "hot", "state": "reserved", "story": STORY}
    with fresh.run_scope("999"):
        marker = fresh.RunSend("fixture").reserve(DAY, "999", DIGEST, NOW)
    assert marker["run_id"] == "999"
    assert len(writes) == 2


def test_run_still_sending_prevents_a_second_run_even_after_day_changes(history):
    files, writes = history
    with fresh.run_scope(RUN):
        fresh.RunSend("fixture").reserve(DAY, RUN, DIGEST, NOW)
    files[story_claims.PATH]["claims"][RUN] = {
        "day": DAY, "slot": "hot", "state": "sending", "story": STORY,
        "artifact": {"video": RUN}, "send_id": RUN}
    with fresh.run_scope("999"):
        for at in (NOW, NOW + timedelta(days=1)):
            with pytest.raises(manual_reel.Held, match="prior_attempt_unresolved"):
                fresh.RunSend("fixture").reserve(fresh.day_for(at), "999", DIGEST, at)
    assert len(writes) == 1


def test_unreached_attempt_needs_no_sending_or_published_claim():
    marker = {"date": DAY, "slot": "hot", "run_id": RUN}
    assert fresh.unreached_attempt(marker, None, {}) is True
    assert fresh.unreached_attempt(marker, None, {"a": {"day": DAY, "slot": "hot", "state": "reserved"}}) is True
    assert fresh.unreached_attempt(marker, None, {"a": {"day": DAY, "slot": "hot", "state": "sending"}}) is False
    assert fresh.unreached_attempt(marker, None, {"a": {"day": DAY, "slot": "hot", "state": "published"}}) is False
    assert fresh.unreached_attempt(
        marker, None, {"a": {"day": fresh.LEGACY_DAY, "slot": "hot", "state": "sending"}}) is True
    assert fresh.unreached_attempt(marker, {"state": "published"}, {}) is False
    assert fresh.unreached_attempt(None, None, {}) is False


def test_qa_no_send_receipt_frees_only_its_matching_retired_claim(history):
    files, _ = history
    with fresh.run_scope(RUN):
        marker = fresh.RunSend("fixture").reserve(DAY, RUN, DIGEST, NOW)
    receipt = {"date": DAY, "state": "not_published", "one_button_run_id": RUN,
               "fresh_hot_manifest_sha256": DIGEST, "qa_reason": "Scene lacks provenance",
               "story_claim": RUN, "story_artifact": {"video": "checked"}}
    files[fresh.RunSend.receipt_path(RUN)] = receipt
    files[story_claims.PATH]["claims"][RUN] = {
        "day": DAY, "slot": "hot", "state": "retired", "story": STORY,
        "artifact": receipt["story_artifact"], "no_send_reason": receipt["qa_reason"]}
    assert fresh.proven_not_published(marker, receipt, files[story_claims.PATH]["claims"])
    with fresh.run_scope("999"):
        assert fresh.RunSend("fixture").reserve(DAY, "999", DIGEST, NOW)["run_id"] == "999"
    files[story_claims.PATH]["claims"][RUN]["state"] = "sending"
    assert not fresh.proven_not_published(marker, receipt, files[story_claims.PATH]["claims"])


def test_clock_release_requires_readable_history(monkeypatch):
    monkeypatch.delenv("GITHUB_CONTENT_LOG_REPO", raising=False)
    assert fresh.clock_record_unreached("fixture", {"key": f"{DAY}-hot-{RUN}", "state": "reserved"}) is False
    assert fresh.clock_record_unreached("fixture", {"key": "unrelated", "state": "reserved"}) is False


def test_clock_record_releases_only_an_attempt_that_never_sent(history):
    files, _ = history
    key = f"{DAY}-hot-{RUN}"
    with fresh.run_scope(RUN):
        fresh.RunSend("fixture").reserve(DAY, RUN, DIGEST, NOW)
    files[story_claims.PATH]["claims"][RUN] = {"day": DAY, "slot": "hot", "state": "reserved", "story": STORY}
    assert fresh.clock_record_unreached("fixture", {"key": key, "state": "reserved"}) is True
    files[story_claims.PATH]["claims"][RUN].update(state="sending", send_id=RUN, artifact={"video": RUN})
    assert fresh.clock_record_unreached("fixture", {"key": key, "state": "reserved"}) is False
    files[fresh.RunSend.receipt_path(RUN)] = {"date": DAY, "state": "published", "one_button_run_id": RUN}
    files[story_claims.PATH]["claims"][RUN]["state"] = "reserved"
    assert fresh.clock_record_unreached("fixture", {"key": key, "state": "reserved"}) is False


def test_clock_releases_a_proven_qa_no_send_receipt(history):
    files, _ = history
    with fresh.run_scope(RUN):
        fresh.RunSend("fixture").reserve(DAY, RUN, DIGEST, NOW)
    receipt = {"date": DAY, "state": "not_published", "one_button_run_id": RUN,
               "fresh_hot_manifest_sha256": DIGEST, "qa_reason": "QA reason",
               "story_claim": RUN, "story_artifact": {"video": "checked"}}
    files[fresh.RunSend.receipt_path(RUN)] = receipt
    files[story_claims.PATH]["claims"][RUN] = {
        "day": DAY, "slot": "hot", "state": "retired", "story": STORY,
        "artifact": receipt["story_artifact"], "no_send_reason": "QA reason"}
    clock = {"key": f"{DAY}-hot-{RUN}", "state": "reserved"}
    assert fresh.clock_record_unreached("fixture", clock) is True
    files[story_claims.PATH]["claims"][RUN]["state"] = "sending"
    assert fresh.clock_record_unreached("fixture", clock) is False


def test_fresh_account_can_disable_cap_and_time_without_disabling_dedup(monkeypatch):
    media = [{"id": str(index), "timestamp": NOW, "caption": "Some other story"} for index in range(2)]
    with pytest.raises(manual_reel.Held, match="minimum_publish_gap"):
        manual_reel.check_account(NOW, {"sources": []}, media=media)
    manual_reel.check_account(NOW, {"sources": []}, media=media, enforce_time=False)
    manual_reel.check_account(NOW.replace(hour=23), {"sources": []}, media=media, enforce_time=False)
    legacy = {"date": DAY, "instagram_reel_media_id": "legacy"}
    with pytest.raises(manual_reel.Held, match="three_Reels"):
        manual_reel.check_account(NOW, {"sources": []}, media=media, durable=[legacy], enforce_time=False)
    manual_reel.check_account(NOW, {"sources": []}, media=media, durable=[legacy],
                              enforce_time=False, enforce_cap=False)
    monkeypatch.setattr("tools.daily_news_sources.repeated_story", lambda *_: True)
    with pytest.raises(manual_reel.Held, match="development_already_published"):
        manual_reel.check_account(NOW, {"sources": [{}]}, media=media, durable=[legacy],
                                  enforce_time=False, enforce_cap=False)


def test_run_ledger_scope_isolated_and_restored(history):
    with fresh.run_scope(RUN):
        ledger = evening_publish.ledger_for("daily_news", "fixture", slot="hot")
        assert ledger._path(DAY) == fresh.RunSend.receipt_path(RUN)
        assert fresh.episode_key(DAY) == f"{DAY}-hot-{RUN}"
    assert fresh.active_run() is None
    assert ledger._path(DAY) == fresh.RunSend.receipt_path(RUN)
    assert evening_publish.ledger_for("daily_news", "fixture", slot="hot")._path(DAY) == f"/contents/hot-news/{DAY}.json"


def test_signed_clock_skips_gap_but_never_steals_unresolved_send(monkeypatch):
    clock = Mock()
    clock.read.return_value = {"state": "published", "key": "previous",
                              "not_before": (NOW + timedelta(hours=2)).isoformat()}, "sha"
    clock.write.return_value = True
    monkeypatch.setattr(reel_pacing, "PublicationClock", lambda _: clock)
    monkeypatch.setattr(evening_publish, "require_incident_preflight", Mock())
    with fresh.run_scope(RUN):
        assert reel_pacing.fresh_hot_ready_at("fixture", now=NOW, day=DAY, candidate={},
                                             manifest_sha256=DIGEST) is None
        owner = clock.write.call_args.args[0]
        assert owner["key"] == f"{DAY}-hot-{RUN}"
        clock.read.return_value = owner, "sha2"
        clock.write.reset_mock()
        with pytest.raises(RuntimeError, match="reservation already exists"):
            reel_pacing.fresh_hot_ready_at("fixture", now=NOW, day=DAY, candidate={}, manifest_sha256=DIGEST)
    with fresh.run_scope("999"):
        with pytest.raises(RuntimeError, match="outcome is unresolved"):
            reel_pacing.fresh_hot_ready_at("fixture", now=NOW + timedelta(hours=4), day=DAY,
                                          candidate={}, manifest_sha256=DIGEST)
    clock.write.assert_not_called()


def test_run_reservation_lost_response_is_never_replayed(history, monkeypatch):
    _, writes = history
    with fresh.run_scope(RUN):
        store = fresh.RunSend("fixture")
        original = store._request

        def lost(method, *args, **kwargs):
            result = original(method, *args, **kwargs)
            if method == "PUT":
                raise RuntimeError("lost acknowledgement")
            return result

        monkeypatch.setattr(store, "_request", lost)
        with pytest.raises(manual_reel.Held, match="outcome_unknown"):
            store.reserve(DAY, RUN, DIGEST, NOW)
        with pytest.raises(manual_reel.Held, match="run_already_consumed"):
            store.reserve(DAY, RUN, DIGEST, NOW)
    assert len(writes) == 1


def test_concurrent_same_run_has_one_create_winner(history, monkeypatch):
    _, writes = history
    barrier = Barrier(2)
    original = fresh.RunSend._request

    def request(self, method, *args, **kwargs):
        if method == "PUT":
            barrier.wait(timeout=5)
        return original(self, method, *args, **kwargs)

    monkeypatch.setattr(fresh.RunSend, "_request", request)

    def reserve():
        with fresh.run_scope(RUN):
            return fresh.RunSend("fixture").reserve(DAY, RUN, DIGEST, NOW)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [future.exception() for future in [pool.submit(reserve), pool.submit(reserve)]]
    assert sum(item is None for item in outcomes) == 1
    assert str(next(item for item in outcomes if item)) == "fresh_hot_run_already_consumed"
    assert len(writes) == 2


@pytest.mark.parametrize("variant", ["exact", "other", "clock_changed", "intent_changed", "clock_hash_changed"])
def test_only_exact_owner_recognized_incident_clock_can_release(monkeypatch, variant):
    bundle = incident.fixture_bundle()
    record = deepcopy(incident.BINDING["clock"]["record"])
    sha = incident.BINDING["clock"]["git_blob_sha1"]
    if variant == "other":
        record["key"] = "other-news"
    elif variant == "clock_changed":
        record["reserved_at"] = NOW.isoformat()
    elif variant == "clock_hash_changed":
        sha = "0" * 40
    elif variant == "intent_changed":
        bundle["intent"]["git_blob_sha1"] = "0" * 40
    read = Mock(return_value=(None, HEAD, bundle))
    monkeypatch.setattr(incident, "_read_binding", read)
    clock = Mock()
    clock.read.return_value = (record, sha)
    clock.write.return_value = True
    monkeypatch.setattr(reel_pacing, "PublicationClock", lambda _: clock)
    with fresh.run_scope(RUN):
        if variant == "exact":
            assert reel_pacing.fresh_hot_ready_at("fixture", now=NOW, day=DAY, candidate={},
                                                 manifest_sha256=DIGEST) is None
            assert clock.write.call_args.args[0]["key"] == f"{DAY}-hot-{RUN}"
            assert clock.write.call_args.args[1] == sha
            read.assert_called_once()
        else:
            with pytest.raises(RuntimeError, match="outcome is unresolved"):
                reel_pacing.fresh_hot_ready_at("fixture", now=NOW, day=DAY, candidate={}, manifest_sha256=DIGEST)
            clock.write.assert_not_called()


def test_incomplete_run_inventory_cannot_admit_send(history, monkeypatch):
    _, writes = history
    with fresh.run_scope(RUN):
        store = fresh.RunSend("fixture")
        original = store._request

        def request(method, path, **kwargs):
            if path.startswith("/git/trees/"):
                return Mock(json=lambda: {"truncated": True, "tree": []})
            return original(method, path, **kwargs)

        monkeypatch.setattr(store, "_request", request)
        with pytest.raises(manual_reel.Held, match="inventory_incomplete"):
            store.reserve(DAY, RUN, DIGEST, NOW)
    assert not writes


def test_fresh_live_context_accepts_direct_reels_above_pilot_cap(monkeypatch):
    from tools import instagram_graph

    monkeypatch.setenv('IG_GRAPH_USER_ID', '500')
    monkeypatch.setattr(hot, 'require_enabled', Mock())
    monkeypatch.setattr(instagram_graph, '_receipt_request', Mock(return_value={'id': '500', 'username': hot.ACCOUNT}))
    monkeypatch.setattr(evening_publish, 'ledger_for', lambda *a, **k: Mock(read=Mock(return_value=(None, None))))
    monkeypatch.setattr('tools.tech_drawn_state.TechDrawnLedger', lambda *_: Mock(read=Mock(return_value=(None, None))))
    monkeypatch.setattr('tools.delivery_queue.DeliveryQueue', lambda *_: Mock(read=Mock(return_value=(None, None))))
    monkeypatch.setattr(manual_reel, 'ledger_preflight', Mock(return_value=[]))
    monkeypatch.setattr(fresh, 'recent_run_receipts', Mock(return_value=[]))
    media = [{'id': str(i), 'timestamp': NOW, 'media_product_type': 'REELS'} for i in range(5)]
    monkeypatch.setattr(instagram_graph, 'recent_reel_receipts', Mock(return_value=media))
    assert hot.account_snapshot('fixture', NOW, fresh_hot=True) == (media, [])
    with pytest.raises(manual_reel.Held, match='three_Reels_already_confirmed'):
        hot.account_snapshot('fixture', NOW, fresh_hot=False)

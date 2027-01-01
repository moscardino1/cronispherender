"""Deterministic contenders and receiver/queue fixtures. Network is forbidden."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
import io
import json
from threading import Barrier, Lock

import pytest
import requests

from tools import delivery_queue, evening_publish, instagram_graph, reel_pacing, story_claims as claims
from tools.publishing_window import TZ

NOW = datetime(2026, 12, 10, 18, tzinfo=TZ)
DAY = NOW.date().isoformat()
YESTERDAY = (NOW.date() - timedelta(days=1)).isoformat()
REPORTS = [{"title": "Northstar launches a pocket weather station", "url": "https://www.theverge.com/weather"}]
SAME = [{"title": "Northstar pocket weather station gains a screen", "url": "https://arstechnica.com/sensor"}]
OTHER = [{"title": "Nintendo delays its next console", "url": "https://arstechnica.com/console"}]


def forbidden(*args, **kwargs):
    pytest.fail("unexpected provider, durable state or worker call")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.delenv("NEWS_STORY_CLAIMS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(requests.sessions.Session, "request", forbidden)
    monkeypatch.setattr(instagram_graph, "publish_reel", forbidden)
    monkeypatch.setattr(evening_publish, "find_published", forbidden)


class MemoryClaims:
    def __init__(self):
        self.document = None
        self.version = 0
        self.lock = Lock()
        self.race = None
        self.reject_writes = False
        self.failure = None
        self.receipts = {}
        self.queue = {}
        self.conflicts = 0

    def read_claims(self):
        with self.lock:
            return deepcopy(self.document), str(self.version) if self.version else None

    def legacy(self, now):
        return claims.legacy_records(self.receipts, self.queue, now, now.date() - timedelta(days=7))

    def write_claims(self, document, blob):
        if self.race and blob == self.race[0]:
            self.race[1].wait(timeout=5)
        with self.lock:
            if self.failure == "before":
                self.failure = None
                raise RuntimeError("connection lost before write")
            if self.reject_writes or blob != (str(self.version) if self.version else None):
                self.conflicts += 1
                return False
            self.document = deepcopy(document)
            self.version += 1
            if self.failure == "after":
                self.failure = None
                raise RuntimeError("connection lost after write")
            return True


@pytest.mark.parametrize("seed", [False, True])
def test_simultaneous_cross_slot_reservation_and_stale_sha(seed):
    backend = MemoryClaims()
    store = claims.StoryClaims(backend)
    if seed:
        store.reserve(DAY, "news", OTHER, NOW)
    backend.race = (str(backend.version) if seed else None, Barrier(2))

    def get(slot, sources):
        try:
            return store.reserve(DAY, slot, sources, NOW)
        except claims.ClaimBlocked as exc:
            assert "covers this development" in str(exc)
            return None

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(get, "hot", REPORTS), pool.submit(get, "news", SAME)]
        winners = [key for call in futures if (key := call.result())]
    backend.race = None
    assert len(winners) == backend.conflicts == 1
    assert get("hot", [{"title": "Satellite detects storms on Saturn", "url": "https://example.org/saturn"}])


@pytest.mark.parametrize("owner", ["hot", "news"])
def test_legacy_previous_day_carry_and_expired_lease_block_both_ways(owner):
    peer = "hot" if owner == "news" else "news"
    backend = MemoryClaims()
    now = NOW.replace(hour=11)
    backend.queue[YESTERDAY, owner] = {"state": "queued", "slot": owner, "date": YESTERDAY,
        "lease_until": (now - timedelta(minutes=10)).isoformat(), "dispatches": [YESTERDAY],
        "script": {"sources": REPORTS}}
    store = claims.StoryClaims(backend)
    for clock in (now, NOW):
        with pytest.raises(claims.ClaimBlocked, match="covers this development"):
            store.reserve(DAY, peer, SAME, clock)
    assert store.reserve(DAY, peer, OTHER, NOW)
    backend = MemoryClaims()
    backend.receipts[YESTERDAY, owner] = {"state": "publishing"}
    with pytest.raises(claims.ClaimBlocked, match="Uncertain legacy"):
        claims.StoryClaims(backend).reserve(DAY, peer, OTHER, NOW)
    assert backend.document is None


def test_exact_resume_rejection_and_safe_no_send_return():
    backend = MemoryClaims()
    store = claims.StoryClaims(backend)
    key = store.reserve(YESTERDAY, "hot", REPORTS, NOW, replay=True)
    binding = {"script": "a", "video": "b"}
    store.bind(key, YESTERDAY, "hot", REPORTS, binding, NOW, replay=True)
    grace = NOW.replace(hour=11)
    store.bind(key, YESTERDAY, "hot", REPORTS, binding, grace, queued=True)
    with pytest.raises(claims.ClaimBlocked, match="eligible editorial date"):
        store.bind(key, YESTERDAY, "hot", REPORTS, binding, NOW, queued=True)
    for slot, sources, export in [("news", REPORTS, binding), ("hot", OTHER, binding),
                                  ("hot", REPORTS, {**binding, "video": "changed"})]:
        with pytest.raises(claims.ClaimBlocked, match="owner, reporting or artifact"):
            store.bind(key, YESTERDAY, slot, sources, export, grace, queued=True)
    send_id = store.begin_send(key, YESTERDAY, "hot", binding, grace, queued=True)
    with pytest.raises(claims.ClaimBlocked, match="reconcile"):
        store.begin_send(key, YESTERDAY, "hot", binding, grace, queued=True)
    with pytest.raises(claims.ClaimBlocked, match="never sent"):
        store.no_send(key, YESTERDAY, "hot", "another sender", grace)
    store.no_send(key, YESTERDAY, "hot", send_id, grace)
    assert store.check(key, YESTERDAY, "hot")["state"] == "bound"
    rejected = store.reserve(DAY, "news", OTHER, NOW)
    store.reject(rejected, DAY, "news", NOW)
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        store.reserve(DAY, "hot", OTHER, NOW)
    assert store.reserve(DAY, "news", [{"title": "Saturn storm forms overnight", "url": "https://example.org/storm"}], NOW)


def test_fresh_hot_qa_no_send_retires_only_an_armed_claim():
    backend = MemoryClaims()
    store = claims.StoryClaims(backend, fresh_hot=True)
    backend.document = {"version": 1, "claims": {"legacy": {
        "day": YESTERDAY, "slot": "news", "state": "published",
        "story": claims.development(OTHER), "media_id": "123"}}}
    backend.version = 1
    key = store.reserve(DAY, "hot", REPORTS, NOW)
    binding = {"video": "checked-video"}
    store.bind(key, DAY, "hot", REPORTS, binding, NOW)
    with pytest.raises(claims.ClaimBlocked, match="Only a sending"):
        store.retire_unpublished(key, DAY, "hot", NOW, "QA failed")
    store.begin_send(key, DAY, "hot", binding, NOW)
    with pytest.raises(claims.ClaimBlocked, match="Fresh Hot no-send proof"):
        claims.StoryClaims(backend).retire_unpublished(key, DAY, "hot", NOW, "QA failed")
    _, row = store.retire_unpublished(key, DAY, "hot", NOW, "QA failed")
    assert row["state"] == "retired" and row["no_send_reason"] == "QA failed"
    with pytest.raises(claims.ClaimBlocked, match="Only a sending"):
        store.retire_unpublished(key, DAY, "hot", NOW, "QA failed")


def test_claim_ack_loss_and_cas_exhaustion():
    backend = MemoryClaims()
    store = claims.StoryClaims(backend)
    backend.failure = "before"
    with pytest.raises(claims.ClaimBlocked, match="write is uncertain"):
        store.reserve(DAY, "hot", REPORTS, NOW)
    assert backend.document is None
    backend.failure = "after"
    key = store.reserve(DAY, "hot", REPORTS, NOW)
    assert store.reserve(DAY, "hot", REPORTS, NOW) == key
    backend.reject_writes = True
    with pytest.raises(claims.ClaimBlocked, match="attempts exhausted"):
        store.reserve(DAY, "news", OTHER, NOW)
    assert backend.conflicts == claims.CAS_ATTEMPTS


class MemoryRecords:
    def __init__(self):
        self.data = {}
        self.fail = {}

    def read(self, key):
        item, sha = self.data.get(key, (None, None))
        return deepcopy(item), sha

    def write(self, record, sha=None):
        key = record.get("id", record["date"])
        state = record["state"]
        failure = self.fail.pop(state, None)
        if failure == "before":
            raise RuntimeError("failed before " + state)
        current = self.read(key)[1]
        if current != sha:
            raise RuntimeError("History state HTTP 409; publication is blocked")
        sha = (sha or 0) + 1
        self.data[key] = deepcopy(record), sha
        if failure == "after":
            raise RuntimeError("failed after " + state)
        return sha


class Fixed(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def artifact(folder, slot="hot", sources=REPORTS):
    folder.mkdir()
    script = {"slot": slot, "edition": "daily_news", "date": DAY, "sources": sources,
              "title": sources[0]["title"], "narration": "Opening."}
    for _, (name, _) in evening_publish.FILES.items():
        data = script if name == "script.json" else {}
        (folder / name).write_text(json.dumps(data))
    return {"script": script, "video": str(folder / "evening-briefing.mp4"),
            "cover": str(folder / "reel_cover.jpg"), "caption": "Opening.",
            "quality": {"sha256": claims.artifact_binding(folder)["video"]}}


@pytest.fixture
def boundaries(monkeypatch):
    backend = MemoryClaims()
    queue = MemoryRecords()
    ledgers = {slot: MemoryRecords() for slot in ("hot", "news")}
    monkeypatch.setenv("NEWS_STORY_CLAIMS", "1")
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "fake")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "fake")
    monkeypatch.setattr(claims, "store", lambda _: claims.StoryClaims(backend))
    monkeypatch.setattr(claims, "current_time", lambda: NOW)
    monkeypatch.setattr(delivery_queue, "DeliveryQueue", lambda _: queue)
    monkeypatch.setattr(evening_publish, "ledger_for", lambda edition, token, *, slot="news": ledgers[slot])
    monkeypatch.setattr(evening_publish, "datetime", Fixed)
    monkeypatch.setattr(delivery_queue, "datetime", Fixed)
    monkeypatch.setattr(reel_pacing, "ready_at", lambda *a, **k: None)
    monkeypatch.setattr(reel_pacing, "confirm", lambda *a: None)
    return backend, queue, ledgers


def enqueue(folder, reviewed, queue, *, fail=None):
    from tools.evening_render import dump
    # The validated quality sidecar exists before the exact export is bound.
    dump(folder / "video_quality.json", reviewed["quality"])
    key, _ = claims.prepare_artifact("fake", DAY, "hot", folder, reviewed["script"], NOW, allow_enqueue=True)
    if fail:
        queue.fail["queued"] = fail
        with pytest.raises(RuntimeError, match="failed .* queued"):
            delivery_queue.defer(folder, "hot", DAY, "fake", enqueue=True, story_claim=key)
        key, _ = claims.prepare_artifact("fake", DAY, "hot", folder, reviewed["script"], NOW, allow_enqueue=True)
    delivery_queue.defer(folder, "hot", DAY, "fake", enqueue=True, story_claim=key)
    row, sha = queue.read(DAY + "-hot")
    queue.write({**row, "dispatches": [(NOW - timedelta(minutes=1)).isoformat()],
                 "lease_until": (NOW + timedelta(minutes=40)).isoformat()}, sha)
    return key


@pytest.mark.parametrize("fault", [("queued", "before"), ("queued", "after"), ("publishing", "before"),
                                   ("publishing", "after"), ("published", "before"), ("published", "after"),
                                   ("provider", "after"), ("finalize", "before"), ("finalize", "after"),
                                   ("acknowledge", "before"), ("acknowledge", "after")])
def test_real_publish_reconcile_and_queue_boundaries_never_send_twice(boundaries, tmp_path, monkeypatch, fault):
    backend, queue, ledgers = boundaries
    folder, queue_key = tmp_path / "export", DAY + "-hot"
    reviewed = artifact(folder)
    monkeypatch.setattr(evening_publish, "validate_artifact", lambda *a, **k: reviewed)
    key = enqueue(folder, reviewed, queue, fail=fault[1] if fault[0] == "queued" else None)
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        claims.store("fake").reserve(DAY, "news", SAME, NOW)
    sends = []

    def simulated_send(*args, **kwargs):
        assert not sends
        sends.append("media")
        assert claims.store("fake").check(key, DAY, "hot")["state"] == "sending"
        if fault[0] == "finalize":
            backend.failure = fault[1]
        if fault[0] == "provider":
            raise RuntimeError("lost provider acknowledgement")
        return {"instagram_reel_media_id": "media"}

    monkeypatch.setattr(instagram_graph, "publish_reel", simulated_send)
    monkeypatch.setattr(evening_publish, "find_published", lambda marker, *, caption_digest: sends[0] if sends else None)
    ledger = ledgers["hot"]
    if fault[0] in {"publishing", "published"}:
        ledger.fail[fault[0]] = fault[1]
    if fault[0] == "acknowledge":
        queue.fail["published"] = fault[1]
    publish = lambda: evening_publish.publish(folder, DAY, "fake", slot="hot", queue_id=queue_key)
    if fault[0] == "queued" or fault == ("finalize", "after"):
        assert publish()["published"]
    else:
        with pytest.raises(RuntimeError, match="failed|lost|uncertain"):
            publish()
    if fault[0] == "publishing":
        assert not sends
        assert publish()["published"]
    else:
        assert evening_publish.reconcile(DAY, "fake", edition="daily_news", slot="hot")["published"]
    assert publish()["published"]
    assert queue.read(queue_key)[0]["state"] == "published"
    assert sends == ["media"]


def test_expired_attempt_and_changed_artifact_cannot_cross_send_boundary(boundaries, tmp_path, monkeypatch):
    _, queue, _ = boundaries
    folder = tmp_path / "export"
    reviewed = artifact(folder)
    key = enqueue(folder, reviewed, queue)
    monkeypatch.setattr(evening_publish, "validate_artifact", lambda *a, **k: reviewed)
    queue_id = DAY + "-hot"
    row, sha = queue.read(queue_id)
    (folder / "caption.txt").write_text("changed")
    with pytest.raises(claims.ClaimBlocked, match="artifact differs"):
        evening_publish.publish(folder, DAY, "fake", slot="hot", queue_id=queue_id)
    queue.write({**row, "lease_until": (NOW - timedelta(minutes=1)).isoformat()}, sha)
    with pytest.raises(claims.ClaimBlocked, match="live queue lease"):
        evening_publish.publish(folder, DAY, "fake", slot="hot", queue_id=queue_id)
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        claims.store("fake").reserve(DAY, "news", SAME, NOW)
    assert claims.store("fake").check(key, DAY, "hot")["state"] == "bound"


def test_flask_preview_never_contacts_state_and_old_publish_route_cannot_bypass_claim(
        boundaries, tmp_path, monkeypatch):
    import app

    backend, _, _ = boundaries
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(app, "_scheduled_authorized", lambda _: True)
    monkeypatch.setattr(app, "_update_job_status", forbidden)
    monkeypatch.setattr(app.threading.Thread, "start", forbidden)
    monkeypatch.setattr(evening_publish, "publication_guard", lambda *a, **k: None)
    folder = tmp_path / "fixture"
    reviewed = artifact(folder, slot="news", sources=SAME)
    monkeypatch.setattr(evening_publish, "validate_artifact", lambda *a, **k: reviewed)
    client = app.app.test_client()

    def upload(publish):
        return client.post("/api/evening-briefing-artifact", query_string={"date": DAY, "edition": "daily_news",
                           "publish": str(publish).lower()}, headers={"X-Content-History-Token": "fake"},
                           data={key: (io.BytesIO((folder / name).read_bytes()), name)
                                 for key, (name, _) in evening_publish.FILES.items()})

    assert upload(False).json["published"] is False
    assert backend.document is None
    claims.store("fake").reserve(DAY, "hot", REPORTS, NOW)
    response = upload(True)
    assert response.status_code == 400 and "covers this development" in response.json["error"]
    assert client.get("/api/evening-briefing-capabilities").json["news_story_claims"] == claims.CAPABILITY
    monkeypatch.delenv("NEWS_STORY_CLAIMS")
    assert "news_story_claims" not in client.get("/api/evening-briefing-capabilities").json


def test_white_hot_still_blocks_and_other_lanes_never_get_claim_gate(monkeypatch):
    from tools import hot_white_canary

    monkeypatch.setenv("NEWS_STORY_CLAIMS", "1")
    assert not any(claims.enabled(slot) for slot in ("origins", "tech_files", "tech_drawn", "carousel"))
    assert not hot_white_canary.enabled()
    assert not hot_white_canary.delivery_enabled()
    monkeypatch.delenv("NEWS_STORY_CLAIMS")
    with pytest.raises(ValueError, match=hot_white_canary.RESERVATION_BLOCK):
        hot_white_canary.require_delivery()


@pytest.mark.parametrize("status", [409, 422])
def test_contents_protocol_reloads_and_compares_conflict(monkeypatch, status):
    import base64
    from types import SimpleNamespace

    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "test/repo")
    monkeypatch.delenv("TECH_HISTORY_STATE_BRANCH", raising=False)
    monkeypatch.setenv("GITHUB_CONTENT_LOG_BRANCH", "main")
    backend = claims.GitHubClaims("fake")
    other = MemoryClaims()
    claims.StoryClaims(other).reserve(DAY, "hot", REPORTS, NOW)
    winner = json.dumps(other.document).encode()
    requests_seen = []

    def exchange(method, path, *, allowed=(200,), **payload):
        requests_seen.append((method, path, payload))
        if path.startswith("/git/ref/"):
            return SimpleNamespace(status_code=200)
        if method == "GET":
            if len(requests_seen) == 1:
                return SimpleNamespace(status_code=404)
            return SimpleNamespace(status_code=200, json=lambda: {
                "size": len(winner), "sha": "winning-blob", "encoding": "base64",
                "content": base64.b64encode(winner).decode()})
        assert status in allowed
        assert payload["json"]["branch"] == "cronisphere-history-state" and "sha" not in payload["json"]
        return SimpleNamespace(status_code=status)

    monkeypatch.setattr(backend, "_request", exchange)
    monkeypatch.setattr(backend, "legacy", lambda _: {})
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        claims.StoryClaims(backend).reserve(DAY, "news", SAME, NOW)
    assert [method for method, path, _ in requests_seen if path == claims.PATH] == ["GET", "PUT", "GET"]


def test_initialized_but_empty_claim_document_checks_legacy(monkeypatch):
    backend = MemoryClaims()
    backend.document = {"version": 1, "claims": {}}
    backend.version = 1
    backend.receipts[DAY, "hot"] = {
        "state": "publishing", "title": "Northstar launches a pocket weather station",
        "narration": "Northstar launches a pocket weather station.",
        "editorial_sources": ["https://www.theverge.com/weather"],
    }
    current = claims.StoryClaims(backend)
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        current.reserve(DAY, "news", SAME, NOW)
    current.reserve(DAY, "news", OTHER, NOW)
    assert any(row["state"] == "legacy" for row in backend.document["claims"].values())


def test_unknown_storage_and_cas_exhaustion_stop_real_publisher_before_provider(boundaries, tmp_path, monkeypatch):
    backend, _, _ = boundaries
    folder = tmp_path / "fixture"
    reviewed = artifact(folder)
    monkeypatch.setattr(evening_publish, "validate_artifact", lambda *a, **k: reviewed)
    backend.receipts[DAY, "news"] = {"state": "publishing"}
    with pytest.raises(claims.ClaimBlocked, match="Uncertain legacy"):
        evening_publish.publish(folder, DAY, "fake", slot="hot")
    backend.receipts.clear()
    backend.reject_writes = True
    with pytest.raises(claims.ClaimBlocked, match="attempts exhausted"):
        evening_publish.publish(folder, DAY, "fake", slot="hot")
    assert backend.document is None


def test_forced_replacement_claims_first_and_cannot_retire_a_sending_story(boundaries, tmp_path, monkeypatch):
    backend, queue, _ = boundaries
    old, new = tmp_path / "old", tmp_path / "new"
    original, replacement = artifact(old), artifact(new, sources=OTHER)
    first, binding = claims.prepare_artifact("fake", DAY, "hot", old, original["script"], NOW)
    delivery_queue.defer(old, "hot", DAY, "fake", enqueue=True, story_claim=first)
    second, _ = claims.prepare_artifact("fake", DAY, "hot", new, replacement["script"], NOW, replace=True)
    queue.fail["queued"] = "before"
    with pytest.raises(RuntimeError, match="failed before queued"):
        delivery_queue.defer(new, "hot", DAY, "fake", replace=True, story_claim=second)
    assert queue.read(DAY + "-hot")[0]["story_claim"] == first
    assert backend.document["claims"][first]["state"] == "bound"
    delivery_queue.defer(new, "hot", DAY, "fake", replace=True, story_claim=second)
    assert queue.read(DAY + "-hot")[0]["story_claim"] == second
    assert backend.document["claims"][first]["state"] == "retired"
    with pytest.raises(claims.ClaimBlocked, match="reconcile"):
        claims.store("fake").begin_send(first, DAY, "hot", binding, NOW)


def test_runner_claims_before_writer_and_retries_a_different_story(boundaries, tmp_path, monkeypatch):
    from tools import daily_news_sources, reel_checkpoint, run_evening_briefing_job as job
    from tools.evening_script import EditorialRejected

    backend, _, _ = boundaries
    monkeypatch.chdir(tmp_path)
    for name in ("NEWS_SOURCE_URLS", "DELIVERY_QUEUE_ID", "REPLAY_EVENING", "REPLAY_SOURCE_RUN",
                 "NEWS_REPLACE_QUEUED", "NEWS_SINGLE_SOURCE", "REUSE_EVENING_ARTIFACT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"REEL_SLOT": "hot", "REEL_EDITION": "daily_news", "PUBLISH_EVENING": "true",
                        "GITHUB_EVENT_NAME": "schedule", "CRONISPHERE_PUBLIC_URL": "https://example.org",
                        "SCHEDULED_POST_SECRET": "fake", "GITHUB_TOKEN": "fake", "EDITORIAL_DATE": DAY}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(job, "datetime", Fixed)
    monkeypatch.setattr(job, "recent_story_context", lambda *a, **k: [])
    monkeypatch.setattr(job, "published_peer_context", lambda *a, **k: ("", []))
    monkeypatch.setattr(reel_checkpoint, "restore", lambda *a, **k: None)
    monkeypatch.setattr(job, "wait_for_deployment", forbidden)
    first = [{**REPORTS[0], "newsroom": "The Verge", "published_at": NOW.isoformat(), "edition": "daily_news"}]
    second = [{**OTHER[0], "newsroom": "Ars Technica", "published_at": NOW.isoformat(), "edition": "daily_news"}]
    candidates = iter([first, second])
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", lambda *a, **k: next(candidates))

    def writer(sources, *args, **kwargs):
        reserved = [row for row in backend.document["claims"].values() if row["state"] == "reserved"]
        assert len(reserved) == 1 and reserved[0]["sources_sha"] == claims.fingerprint(sources)
        raise EditorialRejected("deliberate offline rejection")

    monkeypatch.setattr(job, "build_script", writer)
    for _ in range(2):
        with pytest.raises(EditorialRejected, match="offline rejection"):
            job.main()
    rows = list(backend.document["claims"].values())
    assert len(rows) == 2 and all(row["state"] == "rejected" for row in rows)


def test_positive_window_closed_proof_recovers_after_lost_deferred_receipt_ack(
        boundaries, tmp_path, monkeypatch):
    from tools.publishing_window import WindowClosedBeforePublish

    _, queue, ledgers = boundaries
    folder = tmp_path / "export"
    reviewed = artifact(folder)
    key = enqueue(folder, reviewed, queue)
    monkeypatch.setattr(evening_publish, "validate_artifact", lambda *a, **k: reviewed)
    ledgers["hot"].fail["deferred"] = "after"

    def blocked_without_send(*args, **kwargs):
        raise WindowClosedBeforePublish("fixture closed before media_publish")

    monkeypatch.setattr(instagram_graph, "publish_reel", blocked_without_send)
    with pytest.raises(RuntimeError, match="failed after deferred"):
        evening_publish.publish(folder, DAY, "fake", slot="hot", queue_id=DAY + "-hot")
    assert claims.store("fake").check(key, DAY, "hot")["state"] == "sending"
    monkeypatch.setattr(instagram_graph, "publish_reel", lambda *a, **k: {"instagram_reel_media_id": "media"})
    assert evening_publish.publish(folder, DAY, "fake", slot="hot", queue_id=DAY + "-hot")["published"]
    assert claims.store("fake").check(key, DAY, "hot")["state"] == "published"


def test_flask_direct_intent_holds_claim_before_starting_worker(boundaries, tmp_path, monkeypatch):
    import app

    backend, _, _ = boundaries
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(app, "_scheduled_authorized", lambda _: True)
    monkeypatch.setattr(app, "_update_job_status", lambda *a, **k: None)
    monkeypatch.setattr(evening_publish, "publication_guard", lambda *a, **k: None)
    folder = tmp_path / "direct"
    reviewed = artifact(folder)
    monkeypatch.setattr(evening_publish, "validate_artifact", lambda *a, **k: reviewed)

    def start(worker):
        row, = backend.document["claims"].values()
        assert row["state"] == "bound" and row["artifact"] == claims.artifact_binding(folder)
        assert worker._target is app._run_evening_briefing
        app.youtube_daily_lock.release()  # The simulated worker never runs.

    monkeypatch.setattr(app.threading.Thread, "start", start)
    response = app.app.test_client().post("/api/evening-briefing-artifact",
        query_string={"date": DAY, "edition": "daily_news", "slot": "hot", "publish": "true"},
        headers={"X-Content-History-Token": "fake"},
        data={key: (io.BytesIO((folder / name).read_bytes()), name)
              for key, (name, _) in evening_publish.FILES.items()})
    assert response.status_code == 202


def test_same_claim_has_one_sender_under_simultaneous_cas():
    backend = MemoryClaims()
    store = claims.StoryClaims(backend)
    export = {"script": "reviewed", "video": "encoded"}
    key = store.reserve(DAY, "hot", REPORTS, NOW)
    store.bind(key, DAY, "hot", REPORTS, export, NOW)
    backend.race = (str(backend.version), Barrier(2))

    def arm():
        try:
            return store.begin_send(key, DAY, "hot", export, NOW)
        except claims.ClaimBlocked as exc:
            assert "already authorized" in str(exc)
            return None

    with ThreadPoolExecutor(2) as pool:
        owners = list(pool.map(lambda _: arm(), range(2)))
    assert len([owner for owner in owners if owner]) == 1
    assert store.check(key, DAY, "hot")["send_id"] in owners


def test_inflight_legacy_inventory_checks_each_news_directory_at_one_revision(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "test/repo")
    monkeypatch.delenv("TECH_HISTORY_STATE_BRANCH", raising=False)
    monkeypatch.setenv("GITHUB_CONTENT_LOG_BRANCH", "main")
    backend = claims.GitHubClaims("fake")
    files = {
        f"/contents/evening-briefing/{DAY}.json": {
            "date": DAY, "state": "published", "instagram_reel_media_id": "receipt",
            "editorial_sources": [OTHER[0]["url"]], "title": OTHER[0]["title"]},
        f"/contents/reel-delivery-queue/{DAY}-hot.json": {
            "id": f"{DAY}-hot", "date": DAY, "slot": "hot", "state": "queued", "script": {"sources": REPORTS}},
    }
    calls = []

    def exchange(method, path, *, allowed=(200,), params=None):
        assert method == "GET"
        calls.append((path, params))
        if path.startswith("/git/ref/"):
            return SimpleNamespace(json=lambda: {"object": {"sha": "one-snapshot"}})
        entries = [{"name": name.rsplit("/", 1)[-1]} for name in files if name.rsplit("/", 1)[0] == path]
        return SimpleNamespace(status_code=200, json=lambda: entries)

    def file_at(path, ref):
        assert ref == "one-snapshot"
        return files[path], "blob"

    monkeypatch.setattr(backend, "_request", exchange)
    monkeypatch.setattr(backend, "_read_blob", file_at)
    imported = list(backend.legacy(NOW).values())
    assert {(row["slot"], row["state"]) for row in imported} == {("news", "published"), ("hot", "legacy")}
    assert {path for path, params in calls if params == {"ref": "one-snapshot"}} == {
        "/contents/evening-briefing", "/contents/hot-news", "/contents/reel-delivery-queue"}


def test_binding_rechecks_the_reviewed_headline_against_peer_claims():
    backend = MemoryClaims()
    store = claims.StoryClaims(backend)
    hot = store.reserve(DAY, "hot", REPORTS, NOW)
    brief = store.reserve(DAY, "news", OTHER, NOW)
    export = {"script": "reviewed", "video": "encoded"}
    store.bind(hot, DAY, "hot", REPORTS, export, NOW,
               reviewed={"title": REPORTS[0]["title"], "narration": "Reviewed opening."})
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        store.bind(brief, DAY, "news", OTHER, export, NOW,
                   reviewed={"title": REPORTS[0]["title"], "narration": "A conflicting development."})


def test_fresh_hot_distinct_white_stories_share_day_but_development_stays_unique():
    backend = MemoryClaims()
    legacy = claims.StoryClaims(backend)
    legacy.reserve(DAY, "news", [{"title": "A distinct seed", "url": "https://example.com/seed"}], NOW)
    fresh = claims.StoryClaims(backend, fresh_hot=True)
    first = fresh.reserve(DAY, "hot", REPORTS, NOW, white=True)
    second = fresh.reserve(DAY, "hot", OTHER, NOW, white=True)
    assert first != second
    with pytest.raises(claims.ClaimBlocked, match="covers this development"):
        fresh.reserve(DAY, "hot", SAME, NOW, white=True)
    with pytest.raises(claims.ClaimBlocked, match="different owner"):
        legacy.reserve(DAY, "hot", [{"title": "A different third story", "url": "https://example.com/third"}], NOW, white=True)

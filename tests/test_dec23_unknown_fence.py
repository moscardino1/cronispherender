from datetime import timedelta
from hashlib import sha256
from datetime import datetime, timezone
import os

import pytest

from tools import dec23_unknown_fence as fence


@pytest.fixture
def private_snapshot():
    path = os.getenv("CRONISPHERE_DEC23_DRY_RUN_JSON")
    if not path:
        pytest.skip("Pass the private byte-faithful dry-run evidence path in CRONISPHERE_DEC23_DRY_RUN_JSON")
    return fence.load_private_dry_run(path)


def test_dec23_fence_is_inactive_without_explicit_switch(monkeypatch):
    monkeypatch.delenv(fence.FLAG, raising=False)
    called = []
    assert fence.require_preflight(loader=lambda _: called.append(True)) is False
    assert called == []


def test_exact_dec23_binding_fences_all_sends_without_reconciling_or_sending():
    bundle = fence.fixture_bundle()
    assert fence.exact_binding(bundle)
    candidate = {
        "script": {"date": "2026-12-23", "edition": "after_close", "slot": "news",
                   "delivery_queue_id": fence.INCIDENT_KEY, "title": fence.BINDING["intent"]["record"]["title"]},
        "marker": fence.BINDING["intent"]["record"]["marker"],
        "caption_digest": fence.BINDING["intent"]["record"]["caption_digest"],
        "video_sha256": fence.BINDING["intent"]["record"]["video_sha256"],
        "cover_sha256": fence.BINDING["intent"]["record"]["rotating_cover"]["cover_sha256"],
    }
    with pytest.raises(fence.FenceBlocked, match="outcome_unknown_never_retry"):
        fence.require_preflight(active=True, bundle=bundle, candidate=candidate)


def test_dec23_development_remains_duplicate_history_for_same_source_replay():
    from tools import story_claims

    old = fence.BINDING["intent"]["record"]
    prior = story_claims.development(urls=old["editorial_sources"], title=old["title"],
                                     narration="Chip stocks recovered on Wednesday after steep losses the day before")
    replay = story_claims.development(urls=[old["editorial_sources"][0]],
                                      title="Chip stocks recover after Tuesday losses",
                                      narration="Chip stocks recover after steep losses")
    unrelated = story_claims.development(urls=["https://www.example.com/new-story"],
                                         title="A different company launches a device", narration="New device launch")
    assert story_claims.same_development(prior, replay)
    assert not story_claims.same_development(prior, unrelated)


@pytest.mark.parametrize("mutate", [
    lambda bundle: bundle.pop("queue"),
    lambda bundle: bundle["intent"].update(git_blob_sha1="0" * 40),
    lambda bundle: bundle["cover"]["record"]["pending"].update(color="white"),
    lambda bundle: bundle["clock"]["record"].update(state="published"),
])
def test_partial_changed_and_concurrent_dec23_state_remains_blocked(mutate):
    bundle = fence.fixture_bundle()
    mutate(bundle)
    assert not fence.exact_binding(bundle)
    with pytest.raises(fence.FenceBlocked, match="binding_or_quiescence_unverified"):
        fence.require_preflight(active=True, bundle=bundle)


def test_active_fence_loads_state_only_when_enabled():
    bundle = fence.fixture_bundle()
    calls = []
    with pytest.raises(fence.FenceBlocked, match="candidate_identity_missing"):
        fence.require_preflight(active="1", loader=lambda token: calls.append(token) or bundle, token="fixture")
    assert calls == ["fixture"]


def test_private_raw_blob_evidence_rehashes_and_preserves_unknown_fields(private_snapshot):
    snapshot = private_snapshot
    assert snapshot["head"] == fence.OBSERVED_HEAD
    assert snapshot["absent_paths"] == set(fence.ABSENT_PATHS)
    for name, raw in snapshot["raw_blobs"].items():
        assert sha256(raw).hexdigest() == fence.BINDING[name]["raw_blob_sha256"]
        assert fence.git_blob_sha1(raw) == fence.BINDING[name]["git_blob_sha1"]
        assert __import__("json").loads(raw) == snapshot["bundle"][name]["record"]
    intent = snapshot["bundle"]["intent"]["record"]
    queue = snapshot["bundle"]["queue"]["record"]
    assert {"narration", "visual_assets"} <= intent.keys()
    assert isinstance(queue["script"], dict)
    assert "instagram_reel_media_id" not in intent and "instagram_reel_permalink" not in intent
    assert "instagram_reel_media_id" not in queue
    assert len(snapshot["bundle"]["cover"]["record"]["published"]) == 2


def test_private_activation_preview_is_read_only_and_selective(private_snapshot):
    plan = fence.activation_preview(private_snapshot)
    assert plan["activation_verdict"] == "blocked"
    assert plan["apply_available"] is False
    assert "provider_quiescence_unproven" in plan["blockers"]
    assert "latest_possible_provider_send_time_unknown" in plan["blockers"]
    assert "control_plane_barrier_not_verified" in plan["blockers"]
    assert plan["possible_publications"] == 1
    assert plan["distinct_candidate_verdict"] == "distinct_candidate_live_hold"
    assert plan["private_build_verdict"] == "private_build_no_send"
    assert {item["path"] for item in plan["changes"]} == {
        "evening-briefing/2026-12-23.json", "reel-delivery-queue/2026-12-23-news.json"}
    before_intent = private_snapshot["bundle"]["intent"]["record"]
    before_queue = private_snapshot["bundle"]["queue"]["record"]
    after = {item["path"]: __import__("json").loads(__import__("base64").b64decode(item["content_base64"]))
             for item in plan["changes"]}
    after_intent = after["evening-briefing/2026-12-23.json"]
    after_queue = after["reel-delivery-queue/2026-12-23-news.json"]
    assert after_intent["script"] if "script" in before_intent else "script" not in after_intent
    assert after_intent["incident_fence"]["retry_policy"] == "never_retry"
    assert after_intent["incident_fence"]["possible_publications"] == 1
    assert after_queue["state"] == "expired"
    assert after_queue["reason"] == "outcome_unknown_never_retry"
    assert after_queue["dispatches"] == before_queue["dispatches"]
    assert after_queue["script"] == before_queue["script"]
    assert {key: value for key, value in after_intent.items() if key != "incident_fence"} == before_intent
    assert {key: value for key, value in after_queue.items()
            if key not in {"incident_fence", "state", "reason"}} == {
                key: value for key, value in before_queue.items() if key not in {"state", "reason"}}
    assert after_intent["rotating_cover"] == before_intent["rotating_cover"]
    assert plan["untouched"]["reel-cover-colors/current.json"]["raw_blob_sha256"] == fence.BINDING["cover"]["raw_blob_sha256"]
    assert plan["untouched"]["reel-pacing/current.json"]["raw_blob_sha256"] == fence.BINDING["clock"]["raw_blob_sha256"]


def test_candidate_verdicts_are_selective_and_keep_normal_gates():
    prior = fence.DEVELOPMENT_MATCHING["legacy_normalized_story"]
    same = {"title": "Chip stocks rebound after Tuesday losses",
            "narration": "Chip stocks recovered after steep losses",
            "sources": [{"url": url} for url in [item["url"] for item in fence.DEVELOPMENT_MATCHING["queue_source_titles"]]]}
    different = {"title": "A different company launches a product", "narration": "A new product enters stores.",
                 "sources": [{"url": "https://www.example.com/new-product"}]}
    assert fence.classify_candidate(same, incident_active=True)["outcome"] == "same_development_blocked"
    assert fence.same_development({"date": "2026-12-23", "edition": "after_close",
        "title": fence.BINDING["intent"]["record"]["title"],
        "editorial_sources": fence.BINDING["intent"]["record"]["editorial_sources"]})
    private = fence.classify_candidate(different, incident_active=True, mode="private")
    assert private["outcome"] == "private_build_no_send" and private["send_allowed"] is False
    unbounded = fence.classify_candidate(different, incident_active=True)
    assert unbounded["outcome"] == "distinct_candidate_live_hold"
    bounded = fence.classify_candidate(different, incident_active=True,
        latest_possible_send_time="2026-12-23T23:30:00+00:00", now=datetime.fromisoformat("2026-12-24T01:30:00+00:00"),
        minimum_gap=timedelta(hours=2), account_posts_today=0, account_posts_rolling=0,
        daily_cap=3, rolling_cap=5)
    assert bounded["outcome"] == "normal_gates"
    cap = fence.classify_candidate(different, incident_active=True,
        latest_possible_send_time="2026-12-23T23:30:00+00:00", now=datetime.fromisoformat("2026-12-24T03:00:00+00:00"),
        minimum_gap=timedelta(hours=2), account_posts_today=2, account_posts_rolling=4,
        daily_cap=3, rolling_cap=5)
    assert cap["outcome"] == "account_cap_spacing_held"


class FakeAtomicHistory:
    test_only = True

    def __init__(self, head, *, lose_response=False):
        self.head_oid = head
        self.lose_response = lose_response
        self.calls = []
        self.transactions = {}
        self.records = {}

    def create_commit_on_branch(self, *, expected_head_oid, files, transaction_id):
        self.calls.append((expected_head_oid, files, transaction_id))
        if expected_head_oid != self.head_oid:
            raise RuntimeError("expectedHeadOid conflict")
        after = {file["path"]: sha256(file["content"]).hexdigest() for file in files}
        # One simulated atomic tree/commit transition after every hash passes.
        self.records.update({file["path"]: file["content"] for file in files})
        self.transactions[transaction_id] = {"transaction_id": transaction_id, "after": after}
        self.head_oid = "new-test-head"
        if self.lose_response:
            raise TimeoutError("simulated lost commit response")
        return {"transaction_id": transaction_id, "head_oid": self.head_oid}

    def read_transaction(self, transaction_id):
        return self.transactions.get(transaction_id)


def _safe_test_plan(snapshot):
    return fence.activation_preview(snapshot,
        quiescence={"provider_quiescence_proven": True,
                    "latest_possible_provider_send_time": "2026-12-23T23:30:00+00:00",
                    "control_plane_barrier_verified": True},
        consumers_compatible=True)


def test_blocked_live_plan_never_calls_atomic_transport(private_snapshot):
    plan = fence.activation_preview(private_snapshot)
    transport = FakeAtomicHistory(private_snapshot["head"])
    with pytest.raises(fence.FenceBlocked, match="dec23_activation_blocked"):
        fence.apply_plan(plan, transport, expected_head_oid=plan["expected_head_oid"],
                         reviewed_plan_sha256=plan["plan_sha256"])
    assert transport.calls == [] and transport.records == {}


def test_fake_atomic_apply_is_one_commit_and_head_race_writes_nothing(private_snapshot):
    plan = _safe_test_plan(private_snapshot)
    assert plan["blockers"] == []
    transport = FakeAtomicHistory("a-different-head")
    with pytest.raises(fence.FenceBlocked, match="requires_repreview"):
        fence.apply_plan(plan, transport, expected_head_oid=plan["expected_head_oid"],
                         reviewed_plan_sha256=plan["plan_sha256"])
    assert len(transport.calls) == 1
    assert transport.records == {}


def test_fake_atomic_apply_lost_response_reconciles_same_transaction_once(private_snapshot):
    plan = _safe_test_plan(private_snapshot)
    transport = FakeAtomicHistory(private_snapshot["head"], lose_response=True)
    result = fence.apply_plan(plan, transport, expected_head_oid=plan["expected_head_oid"],
                              reviewed_plan_sha256=plan["plan_sha256"])
    assert result["state"] == "already_applied"
    assert len(transport.calls) == 1
    assert set(transport.records) == {item["path"] for item in plan["changes"]}
    assert set(transport.transactions[plan["plan_sha256"]]["after"]) == set(transport.records)


def test_fake_atomic_apply_rejects_modified_plan_and_non_test_transport(private_snapshot):
    plan = _safe_test_plan(private_snapshot)
    transport = FakeAtomicHistory(private_snapshot["head"])
    plan["changes"][0]["path"] = "evening-briefing/other.json"
    with pytest.raises(fence.FenceBlocked, match="plan_or_head_mismatch"):
        fence.apply_plan(plan, transport, expected_head_oid=plan["expected_head_oid"],
                         reviewed_plan_sha256=plan["plan_sha256"])
    plan = _safe_test_plan(private_snapshot)
    with pytest.raises(fence.FenceBlocked, match="production_apply_out_of_scope"):
        fence.apply_plan(plan, object(), expected_head_oid=plan["expected_head_oid"],
                         reviewed_plan_sha256=plan["plan_sha256"])


def test_preflight_is_selective_private_no_send_and_live_missing_identity_holds():
    empty = {}
    private = fence.require_preflight(active=True, bundle=fence.fixture_bundle(),
                                      candidate=empty, mode="private")
    assert private["outcome"] == "private_build_no_send"
    assert private["send_allowed"] is False
    with pytest.raises(fence.FenceBlocked, match="candidate_identity_missing"):
        fence.require_preflight(active=True, bundle=fence.fixture_bundle(), candidate=empty)


def test_provider_fence_callback_runs_before_container_and_publish(monkeypatch):
    from types import SimpleNamespace
    from tools import instagram_graph

    calls = []
    monkeypatch.setattr("tools.prepublish_qa.check_reel", lambda *a, **k: {"brand": "legacy"})
    monkeypatch.setattr("tools.brand_current.require_approved_for_publish", lambda value: None)
    monkeypatch.setattr(instagram_graph, "_public_media_url", lambda *a: "https://private.example/video")
    monkeypatch.setattr(instagram_graph, "_create_media_container",
                        lambda *a, **k: calls.append("container") or "ig-container")
    monkeypatch.setattr(instagram_graph, "_publish_request",
                        lambda *a, **k: calls.append("publish") or SimpleNamespace(
                            status_code=200, json=lambda: {"id": "ig-media"}))
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "12345")
    callback = lambda: calls.append("fence")
    result = instagram_graph.publish_reel("video.mp4", "caption", ".",
                                          before_provider_send=callback)
    assert result["instagram_reel_media_id"] == "ig-media"
    assert calls == ["fence", "container", "fence", "publish"]


def test_provider_fence_block_prevents_container_creation(monkeypatch):
    from tools import instagram_graph

    created = []
    monkeypatch.setattr("tools.prepublish_qa.check_reel", lambda *a, **k: {"brand": "legacy"})
    monkeypatch.setattr("tools.brand_current.require_approved_for_publish", lambda value: None)
    monkeypatch.setattr(instagram_graph, "_create_media_container", lambda *a, **k: created.append(True))
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "12345")
    with pytest.raises(fence.FenceBlocked, match="outcome_unknown_never_retry"):
        instagram_graph.publish_reel("video.mp4", "caption", ".",
                                     before_provider_send=lambda: (_ for _ in ()).throw(
                                         fence.FenceBlocked("outcome_unknown_never_retry")))
    assert created == []


def test_dispatch_watchdog_checks_candidate_before_any_queue_write_or_dispatch(monkeypatch):
    import base64
    import importlib.util
    from pathlib import Path
    from tools import dec23_unknown_fence

    script_path = Path(__file__).resolve().parents[1] / ".github/scripts/dispatch_due_reels.py"
    spec = importlib.util.spec_from_file_location("dispatch_due_reels_fence_test", script_path)
    dispatch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dispatch)

    record = {"id": "2026-12-24-news", "slot": "news", "date": "2026-12-24", "state": "queued",
              "not_before": "2026-12-24T10:00:00-05:00", "script": {"title": "New story",
              "narration": "A new story", "sources": [{"url": "https://example.com/new"}]}, "dispatches": []}
    encoded = base64.b64encode(__import__("json").dumps(record).encode()).decode()

    class FakeAPI:
        token = "fixture"

        def __init__(self):
            self.calls = []

        def request(self, path, *, method="GET", body=None, **params):
            self.calls.append((method, path))
            if path == "/contents/reel-delivery-queue":
                return [{"name": "2026-12-24-news.json"}]
            if path == "/contents/reel-delivery-queue/2026-12-24-news.json":
                return {"content": encoded, "sha": "blob"}
            raise AssertionError("Watchdog proceeded past incident fence: " + method + " " + path)

    def block(token=None, **kwargs):
        assert kwargs["candidate"]["script"]["title"] == "New story"
        raise dec23_unknown_fence.FenceBlocked("distinct_candidate_live_hold:provider_send_upper_bound_unknown")

    monkeypatch.setattr(dec23_unknown_fence, "require_preflight", block)
    api = FakeAPI()
    statuses = dispatch.recover_queue(api, datetime.fromisoformat("2026-12-24T12:00:00+00:00"),
                                      {"slots": [{"id": "news", "workflow": "news.yml", "ledger": "evening-briefing",
                                                   "publish_input": "publish"}], "timezone": "America/Toronto",
                                       "max_attempts_per_slot_per_day": 3}, workflow_runs={})
    assert statuses[0]["status"] == "incident_fence_hold"
    assert all(method == "GET" for method, _ in api.calls)


def test_exact_late_receipt_prepares_one_no_meta_merge_and_keeps_cover_binding(monkeypatch):
    caption = "[After the Close: 2026-12-23]\nChip stocks rebounded after Tuesday's steep losses.\nSource: CNBC"
    # The verified caption bytes were not provided. This unit case uses a
    # synthetic digest solely to exercise the pure merge planner.
    monkeypatch.setitem(fence.BINDING["intent"]["record"], "caption_digest",
                        sha256(caption.strip().encode()).hexdigest())
    bundle = fence.fixture_bundle()
    result = fence.prepared_receipt_merge(
        bundle, caption=caption, media_id="ig-media-fixture", permalink="https://www.instagram.com/reel/fixture/",
        published_at="2026-12-23T18:35:00-05:00", spacing=timedelta(hours=2),
        verified_account_username="cronispherenews", verified_account_id="12345",
        configured_account_id="12345")
    assert result == fence.prepared_receipt_merge(
        bundle, caption=caption, media_id="ig-media-fixture", permalink="https://www.instagram.com/reel/fixture/",
        published_at="2026-12-23T18:35:00-05:00", spacing=timedelta(hours=2),
        verified_account_username="cronispherenews", verified_account_id="12345",
        configured_account_id="12345")
    assert result["provider_write"] is False
    assert result["intent"]["state"] == result["queue"]["state"] == "published"
    assert result["intent"]["incident_fence"]["retry_policy"] == "never_retry"
    assert result["queue"]["incident_fence"]["possible_publications"] == 1
    assert result["cover"]["published"][0]["cover_sha256"] == bundle["cover"]["record"]["pending"]["cover_sha256"]
    assert result["clock"]["not_before"] == "2026-12-23T20:35:00-05:00"


def test_late_receipt_rejects_wrong_caption_identity_or_changed_cover_reservation():
    intent = fence.BINDING["intent"]["record"]
    assert not fence.late_receipt_matches(intent, caption="wrong caption", media_id="ig-media-fixture",
        permalink="https://www.instagram.com/reel/fixture/", verified_account_username="cronispherenews",
        verified_account_id="12345", configured_account_id="12345")
    assert not fence.late_receipt_matches(intent, caption="caption", media_id="ig-media-fixture",
        permalink="https://www.instagram.com/reel/fixture/", verified_account_username="someone_else",
        verified_account_id="12345", configured_account_id="12345")
    assert not fence.late_receipt_matches(intent, caption="caption", media_id="ig-media-fixture",
        permalink="https://www.instagram.com/reel/fixture/", verified_account_username="cronispherenews",
        verified_account_id="12345", configured_account_id="12345", matching_receipts=2)
    bundle = fence.fixture_bundle()
    bundle["cover"]["record"]["pending"] = {"key": "another-run", "color": "white",
                                               "cover_sha256": "a" * 64}
    with pytest.raises(fence.FenceBlocked, match="binding_changed"):
        fence.prepared_receipt_merge(bundle, caption="wrong caption", media_id="x",
                                     permalink="https://www.instagram.com/reel/x/",
                                     published_at="2026-12-23T18:35:00-05:00", spacing=timedelta(hours=2),
                                     verified_account_username="cronispherenews",
                                     verified_account_id="12345", configured_account_id="12345")


def test_late_receipt_rejects_changed_pacing_record():
    bundle = fence.fixture_bundle()
    bundle["clock"]["record"]["reserved_at"] = "2026-12-24T01:00:00+00:00"
    with pytest.raises(fence.FenceBlocked, match="binding_changed"):
        fence.prepared_receipt_merge(bundle, caption="caption", media_id="ig-media-fixture",
            permalink="https://www.instagram.com/reel/fixture/", published_at="2026-12-23T18:35:00-05:00",
            spacing=timedelta(hours=2), verified_account_username="cronispherenews",
            verified_account_id="12345", configured_account_id="12345")


def test_read_only_late_receipt_preview_requires_unique_verified_positive_receipt(monkeypatch):
    from datetime import datetime

    caption = "[After the Close: 2026-12-23]\nVerified chip stock caption"
    monkeypatch.setitem(fence.BINDING["intent"]["record"], "caption_digest",
                        sha256(caption.strip().encode()).hexdigest())
    monkeypatch.setenv("IG_GRAPH_USER_ID", "12345")
    snapshot = fence.fixture_bundle()
    snapshot = {"head": fence.OBSERVED_HEAD, "bundle": snapshot,
                "absent_paths": set(fence.ABSENT_PATHS)}
    identity = {"ok": True, "id": "12345", "username": "cronispherenews"}
    receipt = {"id": "ig-media", "caption": caption, "media_product_type": "REELS",
               "permalink": "https://www.instagram.com/reel/fixture/",
               "timestamp": datetime.fromisoformat("2026-12-23T18:35:00-05:00")}
    preview = fence.read_only_late_receipt_preview("unused", snapshot=snapshot,
                                                   account_identity=identity, media_receipts=[receipt])
    assert preview["outcome"] == "positive_receipt_needs_atomic_history_commit"
    assert preview["provider_write"] is False and preview["send_allowed"] is False
    assert preview["instagram_reel_media_id"] == "ig-media"
    assert preview["merge"]["queue"]["dispatches"] == snapshot["bundle"]["queue"]["record"]["dispatches"]
    with pytest.raises(fence.FenceBlocked, match="ambiguous_never_retry"):
        fence.read_only_late_receipt_preview("unused", snapshot=snapshot, account_identity=identity,
                                              media_receipts=[receipt, receipt])

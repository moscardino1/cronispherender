from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import os
import json
from threading import Barrier, Lock
from unittest.mock import Mock

import pytest
import requests

from tools import evening_publish, instagram_graph, manual_reel, one_button_hot as hot, one_reel_pilot, white_story
from tools.manual_reel_stage import LIMITS, binding, write_archive
from tools.publishing_window import TZ
from tools.reel_cadence import FIVE_STAGED, PILOT
from tests.test_render_reel_preview import COMMIT, RUN, signed_token


LINK = "https://www.instagram.com/reel/fixture/"
POSTED = {"instagram_reel_media_id": "701", "instagram_reel_permalink": LINK}


def local(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=TZ)


def arm(monkeypatch, day):
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT", "1")
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT_DAY", day)
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT_START", local(day, "09:45").isoformat())
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT_EXPIRES", local(day, "10:30").isoformat())


def test_fresh_workflow_only_receives_its_own_oidc_token(monkeypatch, signed_token):
    from flask import Flask

    app = Flask(__name__)
    lock = Lock()
    hot.register(app, lock)
    hot.register(app, lock, fresh_hot=True)
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    monkeypatch.setattr(hot, "state_token", lambda: "private")
    context = Mock(return_value={"date": "2026-12-24"})
    monkeypatch.setattr(hot, "context", context)
    client = app.test_client()
    path = f"{hot.FRESH_ROUTE}/{RUN}/context"
    details = {"aud": hot.FRESH_AUDIENCE, "environment": hot.ENVIRONMENT,
               "actor_id": hot.OWNER_ACTOR_ID, "workflow_ref": hot.FRESH_WORKFLOW}
    for invalid in ({"workflow_ref": hot.WORKFLOW}, {"aud": hot.AUDIENCE},
                    {"run_attempt": "2"}, {"actor_id": "123"}):
        token = signed_token(**(details | invalid))
        assert client.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 404
    context.assert_not_called()
    token = signed_token(**details)
    assert client.get(path, headers={"Authorization": f"Bearer {token}"}).json == {"date": "2026-12-24"}
    assert context.call_args.kwargs == {"fresh_hot": True}


def test_fresh_hot_quarantines_only_the_unchanged_dec23_pair(monkeypatch):
    from tools.dec23_unknown_fence import BINDING

    queue = (BINDING["queue"]["record"], BINDING["queue"]["git_blob_sha1"])
    intent = (BINDING["intent"]["record"], BINDING["intent"]["git_blob_sha1"])
    read_queue = Mock(side_effect=lambda key: queue if key == "2026-12-23-news" else (None, None))
    read_intent = Mock(side_effect=lambda day: intent if day == "2026-12-23" else (None, None))
    monkeypatch.setattr("tools.delivery_queue.DeliveryQueue", lambda token: Mock(read=read_queue))
    monkeypatch.setattr(evening_publish, "ledger_for", lambda edition, token, slot:
                        Mock(read=read_intent if (edition, slot) == ("daily_news", "news")
                             else Mock(return_value=(None, None))))
    assert manual_reel.ledger_preflight("fixture", "2026-12-24", "hot", fresh_hot=True) == []
    with pytest.raises(manual_reel.Held, match="legacy_dispatch_requires_reconciliation"):
        manual_reel.ledger_preflight("fixture", "2026-12-24", "hot")
    queue = (queue[0], "changed")
    with pytest.raises(manual_reel.Held, match="legacy_dispatch_requires_reconciliation"):
        manual_reel.ledger_preflight("fixture", "2026-12-24", "hot", fresh_hot=True)


def test_fresh_candidate_keeps_the_old_story_ban(monkeypatch):
    from tools import dec23_unknown_fence as fence

    monkeypatch.setenv(fence.FLAG, "1")
    different = {"script": {"title": "Engineer launches a weather sensor",
                            "narration": "A new pocket weather station measures wind.",
                            "sources": [{"url": "https://example.com/weather"}]}}
    evening_publish.require_incident_preflight("fixture", different, fresh_hot=True)
    previous = {"script": {**fence.DEVELOPMENT_MATCHING["legacy_normalized_story"],
                          "sources": fence.DEVELOPMENT_MATCHING["queue_source_titles"]}}
    with pytest.raises(manual_reel.Held, match="same_development_blocked"):
        evening_publish.require_incident_preflight("fixture", previous, fresh_hot=True)


def test_fresh_hot_rejects_stock_without_its_grounded_subject():
    from tools.white_footage import WHITE_METADATA_METHOD, metadata_decision
    from tests.test_footage_provider_handling import candidate

    scene = {"narration": "The company launched a camera drone.",
             "visual_query": "camera drone close up", "visual_queries": [("drone close up", ("drone",))],
             "metadata_method": WHITE_METADATA_METHOD}
    clip = {**candidate("pexels", 31), "title": "phone close up 31",
            "source_url": "https://www.pexels.com/video/phone-close-up-31/"}
    proof, reason = metadata_decision(scene, clip, method=WHITE_METADATA_METHOD)
    assert reason == "missing_required_subject"
    assert "drone" in proof["required_subjects"] and not proof["matched_terms"]


def test_fresh_hot_rejects_tech_drawn_edition_at_artifact_slot_gate():
    from tools.publishing_window import slot_for

    with pytest.raises(ValueError, match="Invalid slot for this reel edition"):
        slot_for("tech_drawn", "hot")
    assert slot_for("daily_news", "hot") == "hot"


def test_fresh_cover_reserves_new_path_and_copies_only_confirmed_colors(monkeypatch):
    from tools import reel_cover_colors as colors

    old = {"version": colors.VERSION, "active": True,
           "published": [{"key": "confirmed", "color": "black", "cover_sha256": "a" * 64, "media_id": "19"}],
           "pending": {"key": "legacy", "color": "pink", "cover_sha256": "b" * 64}}
    monkeypatch.setattr(colors.ColorHistory, "read", lambda self: (old, "legacy-blob")
                        if type(self) is colors.ColorHistory else (None, None))
    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "moscardino1/cronispherender")
    store = colors.FreshHotColors("fixture")
    request = Mock(return_value=Mock(status_code=201))
    monkeypatch.setattr(store, "_request", request)
    colors.reserve(store, "fresh", "pink", "c" * 64)
    args, kwargs = request.call_args
    assert args == ("PUT", colors.FreshHotColors.path)
    assert "sha" not in kwargs["json"]
    payload = json.loads(__import__("base64").b64decode(kwargs["json"]["content"]))
    assert payload["published"] == old["published"]
    assert payload["pending"]["key"] == "fresh" and old["pending"]["key"] == "legacy"


def test_authenticated_off_switch_and_same_run_archive(monkeypatch, tmp_path, signed_token):
    from flask import Flask

    app = Flask(__name__)
    hot.register(app, Lock())
    client = app.test_client()
    monkeypatch.chdir(tmp_path)
    day = hot.now().date().isoformat()
    monkeypatch.setattr(hot, "now", lambda: local(day, "10:00"))
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    monkeypatch.delenv("CRONISPHERE_ONE_BUTTON_HOT", raising=False)
    state = Mock(return_value="private")
    monkeypatch.setattr(hot, "state_token", state)
    monkeypatch.setattr(hot, "first_marker", Mock(return_value=(None, False)))
    files = {name: (json.dumps({"scene_visuals": []}).encode() if name == "video_quality.json"
                    else ("original " + name).encode()) for name in LIMITS}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    pack = BytesIO()
    write_archive(pack, tmp_path, day, "hot", RUN)

    def assert_exact(folder, manifest, token, run, *, caller_check):
        caller_check()
        assert folder != tmp_path and run == RUN and token == "private"
        assert manifest == binding(folder, day, "hot", RUN)
        assert {name: (folder / name).read_bytes() for name in LIMITS} == files
        checked.append(folder)
        return hot.confirmed(POSTED)

    checked = []
    monkeypatch.setattr(hot, "submit", assert_exact)

    def headers(**changes):
        token = signed_token(**({"aud": hot.AUDIENCE, "environment": hot.ENVIRONMENT, "actor_id": hot.OWNER_ACTOR_ID} | changes))
        return {"Authorization": "Bearer " + token, "Content-Type": "application/zip"}

    url = f"{hot.ROUTE}/{RUN}/send"
    assert client.get(hot.ROUTE + "/status").json == {"enabled": False, "commit": COMMIT}
    for key, wrong in [("run_id", "82"), ("sha", "b" * 40), ("run_attempt", "2"), ("event_name", "schedule"),
                       ("actor_id", "999999")]:
        assert client.post(url, data=pack.getvalue(), headers=headers(**{key: wrong})).status_code == 404
    assert not checked
    reply = client.post(url, data=pack.getvalue(), headers=headers())
    assert reply.json == hot.confirmed(POSTED)
    assert len(checked) == 1 and not checked[0].exists()


def test_render_music_loader_is_private_digest_pinned_and_usable_while_off(monkeypatch, tmp_path):
    from flask import Flask

    kit = b"approved kit bytes"
    digest = sha256(kit).hexdigest()
    path = tmp_path / "render" / hot.KIT_NAME
    monkeypatch.setattr(hot, "EPHEMERAL_KIT", path)
    monkeypatch.setattr(hot, "KIT_BYTES", len(kit))
    monkeypatch.setattr(hot, "KIT_SHA", digest)
    monkeypatch.setenv("DASHBOARD_SECRET", "fixture-dashboard")
    app = Flask(__name__)
    hot.register(app, Lock())
    with app.test_client() as client:
        url = hot.ROUTE + "/approved-music"
        assert client.put(url, data=kit, content_type="application/zip").status_code == 404
        headers = {"X-Dashboard-Secret": "fixture-dashboard"}
        assert client.put(url, data=b"x" * len(kit), content_type="application/zip", headers=headers).status_code == 400
        assert not path.exists()
        stored = client.put(url, data=kit, content_type="application/zip", headers=headers)
        assert stored.json == {"stored": True, "sha256": digest}
        assert hot.music_file().read_bytes() == kit
        assert path.stat().st_mode & 0o077 == 0
        assert client.get(hot.ROUTE + f"/{RUN}/music", headers=headers).status_code == 404


@pytest.fixture
def delivery(monkeypatch, tmp_path):
    day = "2026-12-23"
    monkeypatch.setattr(hot, "now", lambda: local(day, "10:00"))
    arm(monkeypatch, day)
    for name in LIMITS:
        data = json.dumps({"scene_visuals": []}).encode() if name == "video_quality.json" else b"checked"
        (tmp_path / name).write_bytes(data)
    monkeypatch.setattr(hot, "account_snapshot", lambda *args: ([], []))
    monkeypatch.setattr(hot, "shared_stories", lambda *args: [])
    monkeypatch.setattr(hot, "verify_music", Mock())
    monkeypatch.setattr(instagram_graph, "recent_reel_receipts", Mock(return_value=[]))
    monkeypatch.setattr(manual_reel, "check_account", Mock())
    monkeypatch.setattr(manual_reel, "require_format", Mock())
    monkeypatch.setattr(evening_publish, "validate_artifact", Mock(side_effect=lambda *args, **kwargs: {
        "script": {"one_button_hot": white_story.HOT_MEME,
                   "sources": [{"title": "OpenAI gives Skydive Mac desktop control",
                                "url": "https://techcrunch.com/2026/12/23/skydive/"}]},
        "caption": "Checked caption", "cover": str(args[0] / "reel_cover.jpg"),
        "quality": {"render_run_id": args[0].name if args[0].name in {"81", "82"} else RUN,
                    "sha256": "b" * 64, "cover_sha256": "c" * 64},
    }))
    return tmp_path, day


def test_two_simultaneous_contenders_can_cross_provider_fence_only_once(delivery, monkeypatch):
    root, day = delivery
    barrier, state = Barrier(2), Lock()
    provider_sends = []
    existing = None
    marker_requests = []

    # Real create-only marker. Only the backing API and Instagram are fixtures.
    def github(method, path, **kwargs):
        nonlocal existing
        assert path == one_reel_pilot.STATE_PATH
        marker_requests.append(method)
        with state:
            if method == "PUT":
                if existing is not None:
                    return Mock(status_code=422)
                existing = kwargs["json"]["content"]
                return Mock(status_code=201)
            return Mock(status_code=200, json=lambda: {"content": existing})

    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "moscardino1/cronispherender")
    ledger = one_reel_pilot.FirstSend("fixture")
    assert ledger.branch == "cronisphere-history-state"
    monkeypatch.setattr(ledger, "_request", github)
    monkeypatch.setattr(hot, "first_marker", lambda *_: (ledger, False))
    monkeypatch.setattr(hot, "receipt", Mock(side_effect=manual_reel.Held("same_run_receipt_unavailable")))

    def provider(*args, one_button_before_provider, **kwargs):
        barrier.wait(timeout=5)
        one_button_before_provider()
        provider_sends.append(args[0].name)
        return POSTED

    monkeypatch.setattr(evening_publish, "publish", provider)

    def contender(run):
        folder = root / run
        folder.mkdir()
        for name in LIMITS:
            data = json.dumps({"scene_visuals": []}).encode() if name == "video_quality.json" else b"checked"
            (folder / name).write_bytes(data)
        try:
            return hot.submit(folder, binding(folder, day, "hot", run), "fixture", run, caller_check=lambda: None)
        except manual_reel.Held as exc:
            return exc.reason

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(contender, (RUN, "82")))
    assert len(provider_sends) == 1
    assert marker_requests and set(marker_requests) == {"PUT"}
    assert hot.confirmed(POSTED) in outcomes
    assert "send_not_confirmed_reconcile_before_any_new_send" in outcomes


def test_uncertain_send_reconciles_exact_run_without_resend(delivery, monkeypatch):
    root, day = delivery
    ledger = Mock()
    provider = Mock(side_effect=requests.Timeout)
    reconcile = Mock(return_value=hot.confirmed(POSTED))
    monkeypatch.setattr(hot, "first_marker", lambda *_: (ledger, False))
    monkeypatch.setattr(evening_publish, "publish", provider)
    monkeypatch.setattr(hot, "receipt", reconcile)
    manifest = binding(root, day, "hot", RUN)
    assert hot.submit(root, manifest, "fixture", RUN, caller_check=lambda: None)["instagram_reel_permalink"] == LINK
    provider.assert_called_once()
    reconcile.assert_called_once_with("fixture", RUN, day)
    (root / "caption.txt").write_bytes(b"edited")
    with pytest.raises(manual_reel.Held, match="same_run_export_bytes_changed"):
        hot.submit(root, manifest, "fixture", RUN, caller_check=lambda: None)
    provider.assert_called_once()


def test_worker_transport_timeout_only_reads_actual_receipt(delivery):
    folder, day = delivery
    worker = object.__new__(hot.Worker)
    worker.run_id = RUN
    worker.request = Mock(side_effect=requests.Timeout)
    worker.info = Mock(return_value=POSTED)
    assert worker.deliver(folder, day)["instagram_reel_permalink"] == LINK
    assert worker.request.call_args.args == ("POST", "/send")
    worker.request.assert_called_once()
    worker.info.assert_called_once_with("/receipt")


def test_direct_account_story_is_matched_across_headlines_and_urls():
    known = hot.account_stories([{"caption": "OpenAI gives Skydive Mac desktop control\nhttps://techcrunch.com"}])
    candidate = [{"title": "Skydive brings OpenAI computer controls to Mac desktops",
                  "url": "https://www.theverge.com/news/2026/12/23/different-link"}]
    independent = [{"title": "Nvidia unveils a new automotive sensor",
                    "url": "https://www.theverge.com/news/new-sensor"}]
    assert hot.overlap(candidate, known)
    assert not hot.overlap(independent, known)


def test_existing_one_post_marker_fences_hot_before_fresh_story_selection(monkeypatch):
    day = "2026-12-24"
    arm(monkeypatch, day)
    marker = Mock()
    monkeypatch.setattr(hot, "first_marker", Mock(return_value=(marker, True)))
    recent = Mock(return_value=[])
    monkeypatch.setattr("tools.run_evening_briefing_job.recent_story_context", recent)
    with pytest.raises(manual_reel.Held, match="one_post_marker_exists"):
        hot.context("fixture", local(day, "10:00"))
    recent.assert_not_called()


def test_unresolved_dec23_brief_claim_stays_in_hot_duplicate_fence(monkeypatch):
    from unittest.mock import Mock

    old = hot.story_claims.development(
        urls=["https://www.theverge.com/2026/12/23/archive-access"],
        title="Archive access testing expands",
        narration="The archive is testing a new access system.")
    document = {"version": 1, "claims": {"dec23-brief": {
        "day": "2026-12-23", "slot": "news", "state": "legacy", "story": old}}}
    claims = Mock()
    claims.read_claims.return_value = (document, "fixture-sha")
    monkeypatch.setattr(hot.story_claims, "GitHubClaims", lambda token: claims)

    known = hot.shared_stories("fixture", local("2026-12-24", "10:00"))
    candidate = [{"title": "Archive access testing expands", "url": "https://www.theverge.com/2026/12/23/archive-access"}]
    assert known == [old]
    assert hot.overlap(candidate, known)


@pytest.mark.parametrize("applied,flag_on", [(False, False), (False, True), (True, False), (True, True)])
def test_context_scans_terminal_dec23_as_history_and_keeps_it_out_of_story_selection(
        applied, flag_on, monkeypatch, tmp_path):
    path = os.getenv("CRONISPHERE_DEC23_DRY_RUN_JSON")
    if not path:
        pytest.skip("Pass the private Dec 23 dry-run snapshot for this integration check")
    from tools import dec23_unknown_fence as fence

    snapshot = fence.load_private_dry_run(path)
    plan = fence.activation_preview(snapshot,
        apply_checks={"present_inflight_and_replay_clear": True,
                      "control_plane_barrier_verified": True}, consumers_compatible=True)
    owner = {}
    names = {"evening-briefing/2026-12-23.json": "intent",
             "reel-delivery-queue/2026-12-23-news.json": "queue",
             "reel-cover-colors/current.json": "cover", "reel-pacing/current.json": "clock"}
    for change in plan["changes"]:
        owner[names[change["path"]]] = {"git_blob_sha1": change["after_git_blob_sha1"],
            "raw_blob_sha256": change["after_raw_blob_sha256"],
            "record": __import__("json").loads(__import__("base64").b64decode(change["content_base64"]))}
    records = owner if applied else snapshot["bundle"]
    incident_state = fence.OWNER_DISPOSITION if applied else "untouched"
    owner_snapshot = {"bundle": records, "state": incident_state,
                      "incident": records["intent"]["record"].get("incident_fence")}
    if flag_on:
        monkeypatch.setenv(fence.FLAG, "1")
        monkeypatch.setattr(fence, "read_current", lambda _token: owner_snapshot)
    else:
        monkeypatch.delenv(fence.FLAG, raising=False)
        monkeypatch.setattr(fence, "read_current", Mock(side_effect=AssertionError("flag-off history read")))

    class Queue:
        def __init__(self, token):
            pass
        def read(self, key):
            return (records["queue"]["record"], "fixture") if key == fence.INCIDENT_KEY else (None, None)

    class Ledger:
        def __init__(self, record):
            self.record = record
        def read(self, day):
            return (self.record, "fixture") if day == "2026-12-23" else (None, None)

    monkeypatch.setattr("tools.delivery_queue.DeliveryQueue", Queue)
    monkeypatch.setattr("tools.tech_history_state.find_published", lambda *args, **kwargs: None)
    monkeypatch.setattr("tools.evening_publish.ledger_for", lambda edition, token, slot=None:
        Ledger(records["intent"]["record"] if edition == "after_close" else None))
    # Exercise the real ledger scan inside context; other reads are explicit fixtures.
    original_scan = manual_reel.ledger_preflight
    monkeypatch.setattr(hot, "account_snapshot", lambda token, at, preflight_only=False:
        ([], original_scan(token, at.date().isoformat(), "hot", inspect_dispatch=lambda *args: True)))
    monkeypatch.setattr(hot, "first_marker", lambda *_: (None, False))
    monkeypatch.setattr(hot, "music_file", lambda: tmp_path / "kit.zip")
    monkeypatch.setattr("tools.reel_cover_colors.plan", lambda *args: {"color": "pink"})
    monkeypatch.setattr(hot, "shared_stories", lambda *args: [])
    monkeypatch.setattr("tools.run_evening_briefing_job.recent_story_context", lambda *args, **kwargs: [])
    result = hot.context("fixture", local("2026-12-24", "10:00"), verify_only=True)
    old = fence.DEVELOPMENT_MATCHING["legacy_normalized_story"]
    candidate = fence.DEVELOPMENT_MATCHING["queue_source_titles"]
    assert hot.overlap(candidate, result["known"])
    assert result["previous"][0]["title"] == old["title"]


@pytest.mark.parametrize("same_story,flag_on", [(False, True), (False, False), (True, True), (True, False)])
def test_submit_routes_real_candidate_guard_before_marker_and_fake_provider(
        same_story, flag_on, delivery, monkeypatch):
    root, day = delivery
    from tools import dec23_unknown_fence as fence

    owner = fence.fixture_bundle()
    owner_plan = fence.activation_preview({"head": fence.OBSERVED_HEAD, "bundle": owner,
        "absent_paths": set(fence.ABSENT_PATHS)},
        apply_checks={"present_inflight_and_replay_clear": True,
                      "control_plane_barrier_verified": True}, consumers_compatible=True)
    owner_records = {item["path"]: item for item in owner_plan["changes"]}
    owner = {}
    names = {"evening-briefing/2026-12-23.json": "intent",
             "reel-delivery-queue/2026-12-23-news.json": "queue",
             "reel-cover-colors/current.json": "cover", "reel-pacing/current.json": "clock"}
    for path, change in owner_records.items():
        owner[names[path]] = {"git_blob_sha1": change["after_git_blob_sha1"],
            "raw_blob_sha256": change["after_raw_blob_sha256"],
            "record": __import__("json").loads(__import__("base64").b64decode(change["content_base64"]))}
    reads = []
    if flag_on:
        monkeypatch.setenv(fence.FLAG, "1")
        monkeypatch.setattr(fence, "read_current", lambda token: reads.append(token) or {
            "state": fence.OWNER_DISPOSITION, "bundle": owner,
            "incident": owner["intent"]["record"]["incident_fence"]})
    else:
        monkeypatch.delenv(fence.FLAG, raising=False)
        monkeypatch.setattr(fence, "read_current", Mock(side_effect=AssertionError("flag-off history read")))
    class Queue:
        def __init__(self, token):
            pass
        def read(self, key):
            return (owner["queue"]["record"], "fixture") if key == fence.INCIDENT_KEY else (None, None)
    class Ledger:
        def read(self, day):
            return None, None
    monkeypatch.setattr("tools.delivery_queue.DeliveryQueue", Queue)
    monkeypatch.setattr("tools.evening_publish.ledger_for", lambda *args, **kwargs: Ledger())
    original_scan = manual_reel.ledger_preflight
    monkeypatch.setattr(hot, "account_snapshot", lambda token, at, preflight_only=False:
        ([], original_scan(token, at.date().isoformat(), "hot", inspect_dispatch=lambda *args: True)))
    source = fence.DEVELOPMENT_MATCHING["queue_source_titles"] if same_story else [
        {"title": "Company ships a new device", "url": "https://example.com/a-new-device"}]
    title = fence.BINDING["intent"]["record"]["title"] if same_story else "A different company ships a new device"
    narration = fence.DEVELOPMENT_MATCHING["legacy_normalized_story"]["narration"] if same_story else "A new device launches."
    monkeypatch.setattr(evening_publish, "validate_artifact", Mock(return_value={
        "script": {"one_button_hot": white_story.HOT_MEME, "date": day, "edition": "daily_news",
                   "slot": "hot", "title": title, "narration": narration,
                   "sources": source},
        "caption": "Checked caption", "cover": str(root / "cover.jpg"),
        "quality": {"render_run_id": RUN, "sha256": "b" * 64, "cover_sha256": "c" * 64}}))
    marker = Mock()
    monkeypatch.setattr(hot, "first_marker", lambda *_: (marker, False))
    calls = []

    def fake_publish(*args, one_button_before_provider, **kwargs):
        calls.append("provider_checkpoint")
        one_button_before_provider()
        return POSTED

    monkeypatch.setattr(evening_publish, "publish", fake_publish)
    manifest = binding(root, day, "hot", RUN)
    if same_story:
        with pytest.raises(manual_reel.Held, match="same_development_blocked"):
            hot.submit(root, manifest, "fixture", RUN, caller_check=lambda: None)
        assert not calls and marker.consume.call_count == 0
        assert len(reads) == (1 if flag_on else 0)
    else:
        assert hot.submit(root, manifest, "fixture", RUN, caller_check=lambda: None) == hot.confirmed(POSTED)
        assert calls == ["provider_checkpoint"]
        assert marker.consume.call_count == 1
        assert len(reads) == (2 if flag_on else 0)  # Submit plus provider check; none when off.


@pytest.mark.parametrize("suffix", ["+0000", "Z", "+00:00", "-0500"])
def test_instagram_history_reads_graph_offsets_on_render(monkeypatch, suffix):
    from datetime import timedelta

    monkeypatch.setenv("IG_GRAPH_USER_ID", "100")
    at = local("2026-12-23", "09:00")
    reply = {"data": [
        {"id": "11", "timestamp": "2026-12-23T14:00:00" + suffix, "media_product_type": "REELS"},
        {"id": "12", "timestamp": "2026-12-23T14:00:00" + suffix, "media_product_type": "FEED"},
    ]}
    get = Mock(return_value=reply)
    monkeypatch.setattr(instagram_graph, "_receipt_request", get)
    rows = instagram_graph.recent_reel_receipts(at - timedelta(hours=1), include_feed=True)
    assert [row["id"] for row in rows] == ["11", "12"]
    assert str(rows[0]["timestamp"].utcoffset()) == ("-1 day, 19:00:00" if suffix == "-0500" else "0:00:00")
    assert [row["id"] for row in hot.reel_receipts(rows)] == ["11"]


def test_legacy_dispatch_checks_exact_caption_and_keeps_missing_story_quarantined(monkeypatch):
    media_id = None
    lookup = Mock(return_value=media_id)
    monkeypatch.setattr("tools.tech_history_state.find_published", lookup)
    record = {"state": "publishing", "marker": "[After the Close: 2026-12-23]", "caption_digest": "a" * 64}
    assert hot.inspect_legacy_dispatch(record, "2026-12-23", "news") is True
    lookup.assert_called_once_with(record["marker"], caption_digest=record["caption_digest"])
    assert record["state"] == "publishing"


def test_legacy_dispatch_with_matching_post_keeps_preflight_blocked(monkeypatch):
    monkeypatch.setattr("tools.tech_history_state.find_published", Mock(return_value="123"))
    record = {"state": "publishing", "marker": "[After the Close: 2026-12-23]", "caption_digest": "a" * 64}
    with pytest.raises(manual_reel.Held, match="^legacy_instagram_receipt_matched_2026-12-23-news$"):
        hot.inspect_legacy_dispatch(record, "2026-12-23", "news")


def test_instagram_history_reports_safe_read_failure(monkeypatch):
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "unit-token")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "100")
    response = Mock(ok=False, status_code=400)
    response.json.return_value = {"error": {"code": 190, "message": "private upstream diagnostic"}}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    with pytest.raises(manual_reel.Held, match="^instagram_media_history_token_rejected$"):
        with hot.read_check("instagram_media_history"):
            instagram_graph.recent_reel_receipts(local("2026-12-23", "09:00"), include_feed=True)


def test_run_skips_shared_duplicate_and_tries_one_alternative(monkeypatch):
    from tools import daily_news_sources
    from tools.white_footage import FootageMetadataNoMatch

    day = "2026-12-23"
    reports = [
        [{"title": title, "url": f"https://{host}/news/{index}", "published_at": day + "T12:00:00+00:00"}
         for host in ("techcrunch.com", "arstechnica.com")]
        for index, title in enumerate([
            "Intel sells the Falcon chip division", "Nvidia shows automotive radar", "Apple unveils photonic sensors",
        ])
    ]
    policy = {"date": day, "previous": [], "known": [hot.story_claims.development(reports[0])]}
    worker = Mock()
    worker.info.return_value = policy
    worker.deliver.return_value = POSTED

    collection_exclusions = []

    def collect(*args, pair_validator, excluded_urls, **kwargs):
        collection_exclusions.append(set(excluded_urls))
        return next(pair for pair in reports if pair_validator(pair))

    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect)
    builder = Mock(side_effect=[FootageMetadataNoMatch(0), None])
    monkeypatch.setattr(hot, "build", builder)
    assert hot.run(worker) == POSTED
    assert [call.args[1] for call in builder.call_args_list] == reports[1:]
    assert collection_exclusions == [set(), {source["url"] for source in reports[1]}]
    worker.deliver.assert_called_once()


def test_hot_can_build_a_fourth_story_after_three_quality_holds(monkeypatch):
    from tools import daily_news_sources
    from tools.evening_script import EditorialRejected
    from tools.white_footage import FootageMetadataNoMatch

    day = "2026-12-24"
    sources = [[{"title": title, "url": f"https://example.com/{index}",
                 "published_at": f"{day}T12:00:00+00:00"}]
               for index, title in enumerate(("Intel sells division", "Sony launches camera",
                                               "Apple updates glasses", "DJI introduces drone"))]
    collect = Mock(side_effect=sources)
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect)
    monkeypatch.setattr(hot, "build", Mock(side_effect=[
        FootageMetadataNoMatch(0), EditorialRejected("quotation limit"),
        EditorialRejected("missing lead evidence"), None]))
    complete = Mock(return_value=POSTED)
    assert hot.build_hot_candidate({"date": day, "known": [], "previous": []}, b"kit", complete) == POSTED
    assert collect.call_args.kwargs["excluded_urls"] == tuple(row[0]["url"] for row in sources[:3])
    assert collect.call_args.kwargs["prefer_corroborated"]
    complete.assert_called_once()


def test_stale_report_skips_to_next_candidate_and_builds(monkeypatch, capsys):
    from tools import daily_news_sources
    from tools.daily_news_sources import IneligibleReport

    day = "2027-01-01"
    candidates = [[{"title": title, "url": f"https://example.com/{index}"}]
                  for index, title in enumerate(("Stale chip launch", "Current chip launch"))]
    collect = Mock(side_effect=candidates)
    build = Mock(side_effect=[IneligibleReport("Current report is stale or from the future"), None])
    complete = Mock(return_value=POSTED)
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect)
    monkeypatch.setattr(hot, "build", build)

    assert hot.build_hot_candidate({"date": day, "known": [], "previous": []}, b"kit", complete,
                                   attempts=2) == POSTED
    assert [call.args[1] for call in build.call_args_list] == candidates
    assert collect.call_args.kwargs["excluded_urls"] == (candidates[0][0]["url"],)
    assert "IneligibleReport detail=Current report is stale or from the future" in capsys.readouterr().out
    complete.assert_called_once()


def test_all_stale_candidates_hold_after_attempt_budget(monkeypatch):
    from tools import daily_news_sources, manual_reel
    from tools.daily_news_sources import IneligibleReport

    candidates = [[{"title": title, "url": f"https://example.com/{index}"}]
                  for index, title in enumerate(("First stale chip", "Second stale chip"))]
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", Mock(side_effect=candidates))
    build = Mock(side_effect=IneligibleReport("Current report is stale or from the future"))
    monkeypatch.setattr(hot, "build", build)
    with pytest.raises(manual_reel.Held, match="no_checked_story_after_quality_checks"):
        hot.build_hot_candidate({"date": "2027-01-01", "known": [], "previous": []}, b"kit", Mock(), attempts=2)
    assert build.call_count == 2


def test_unfilmable_source_precheck_skips_without_spending_quality_attempt(monkeypatch, capsys):
    from tools import daily_news_sources

    day = '2026-12-31'
    unfilmable = [{'title': 'Regulation adjusts terms', 'text': 'Regulation adjusts terms. ' * 50,
                   'url': 'https://www.wired.com/abstract'}]
    filmable = [{'title': 'DJI launches a drone', 'text': 'DJI launches a drone. ' * 50,
                 'url': 'https://www.theverge.com/drone'}]
    collect = Mock(side_effect=[unfilmable, filmable])
    builder = Mock()
    complete = Mock(return_value=POSTED)
    monkeypatch.setattr(daily_news_sources, 'collect_fresh_reports', collect)
    monkeypatch.setattr(hot, 'build', builder)

    assert hot.build_hot_candidate({'date': day, 'known': [], 'previous': []}, b'kit', complete,
                                   attempts=1) == POSTED
    builder.assert_called_once()
    assert builder.call_args.args[1] == filmable
    assert collect.call_count == 2
    assert collect.call_args.kwargs['excluded_urls'] == (unfilmable[0]['url'],)
    assert 'Hot candidate 1 skipped: no_filmable_subject' in capsys.readouterr().out


@pytest.mark.parametrize("qualifies", [True, False])
def test_fresh_worker_tries_at_most_four_candidates_and_never_falls_through_after_send(monkeypatch, qualifies):
    from tools import daily_news_sources
    from tools.evening_script import EditorialRejected

    day = "2026-12-24"
    titles = ("Intel sells division", "Sony launches camera", "Apple updates glasses", "DJI introduces drone")
    sources = [[{"title": title, "url": f"https://example.com/{index}"}]
               for index, title in enumerate(titles)]
    collect = Mock(side_effect=sources)
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect)
    worker = Mock(fresh_hot=True)
    worker.info.return_value = {"date": day, "previous": [], "known": []}
    worker.deliver.side_effect = [manual_reel.Held("development_already_published"), POSTED]
    rejects = [EditorialRejected("ordinary quality hold"), EditorialRejected("ordinary quality hold")]
    builder = Mock(side_effect=[None, *rejects, None if qualifies else EditorialRejected("last candidate rejected")])
    monkeypatch.setattr(hot, "build", builder)
    if qualifies:
        assert hot.run(worker) == POSTED
        assert worker.deliver.call_count == 2  # one pre-reservation duplicate and exactly one positive send
    else:
        with pytest.raises(manual_reel.Held, match="no_checked_story_after_quality_checks"):
            hot.run(worker)
        assert worker.deliver.call_count == 1
    assert collect.call_count == builder.call_count == 4
    assert collect.call_args.kwargs["excluded_urls"] == tuple(row[0]["url"] for row in sources[:3])


def test_painting_rotation_keeps_the_same_episode_and_uses_only_cleared_paintings():
    from tools import white_story_meme

    script = {"date": "2026-12-23", "headline_claim": {"text": "Apple unveils photonic sensors"},
              "hot_meme_picker": white_story_meme.HOT_PICKER}
    seen = []
    for _ in range(5):
        script["previous_meme_art"] = seen
        selection = white_story_meme.hot_selection(script, "agent_launch", "PAY THE CURSOR.")
        assert white_story_meme.hot_selection(script, "agent_launch", "PAY THE CURSOR.") == selection
        art, joke = selection
        assert art not in seen and "Apple" in joke
        rights, _, _ = white_story_meme.asset_for(art, white_story.ROOT)
        assert rights["license"] == "public_domain"
        seen.append(art)


def test_fresh_hot_build_marks_yesterday_sources_and_tells_writer_the_date(monkeypatch, tmp_path):
    from tools import evening_render, evening_script, hot_editorial, nautico_music, white_opening_preflight

    day = "2026-12-27"
    reports = [{"published_at": "2026-12-26T12:00:00-05:00", "title": "A new AI chip",
                "url": "https://example.com/chip"}]
    writer = Mock(return_value={"date": day, "edition": "daily_news"})
    render = Mock()
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", hot.FRESH_WORKFLOW)
    monkeypatch.setattr(evening_script, "build_script", writer)
    monkeypatch.setattr(white_opening_preflight, "prepare_white_opening", lambda script, *_a, **_k: script)
    monkeypatch.setattr(evening_render, "render", render)
    monkeypatch.setattr(evening_publish, "validate_artifact", Mock(return_value={"script": {}, "quality": {}}))
    monkeypatch.setattr(manual_reel, "require_format", Mock())
    context = {"date": day, "cover": {"color": "pink"}, "previous_meme_art": [], "last_track": None}
    hot.build(tmp_path, reports, context, b"music")
    script = render.call_args.args[0]
    assert script["fresh_hot_source_window"] == manual_reel.YESTERDAY_FALLBACK
    assert script["fresh_hot_ending"] == hot_editorial.ENDING
    assert script["fresh_hot_music"] == nautico_music.SINGLE_VERSION
    assert "published yesterday" in writer.call_args.kwargs["correction"]


def test_forced_hot_build_records_the_chosen_urls_in_script(monkeypatch, tmp_path):
    from tools import evening_render, evening_script, white_opening_preflight

    urls = ["https://www.cnbc.com/story", "https://www.theguardian.com/story"]
    reports = [{"url": url, "published_at": "2026-12-30T12:00:00-05:00"} for url in urls]
    writer = Mock(return_value={"date": "2026-12-30", "edition": "daily_news"})
    render = Mock()
    monkeypatch.setattr(evening_script, "build_script", writer)
    monkeypatch.setattr(white_opening_preflight, "prepare_white_opening", lambda script, *_a, **_k: script)
    monkeypatch.setattr(evening_render, "render", render)
    monkeypatch.setattr(evening_publish, "validate_artifact", Mock(return_value={"script": {}, "quality": {}}))
    monkeypatch.setattr(manual_reel, "require_format", Mock())
    context = {"date": "2026-12-30", "cover": {"color": "pink"}, "previous_meme_art": [],
               "last_track": None, "forced_urls": urls}
    hot.build(tmp_path, reports, context, b"music")
    script = render.call_args.args[0]
    assert script["fresh_hot_forced"] is True
    assert script["forced_urls"] == urls
    assert "fresh_hot_source_window" not in script


def test_fresh_meme_prefers_visible_story_angle_then_unused_fallback():
    from tools import white_story_meme as meme

    assert set(meme.PAINTING_ROTATION) == set(meme.PAINTING_TAGS)
    script = {"date": "2026-12-26", "headline_claim": {"text": "Meta faces a privacy investigation"},
              "hot_meme_picker": meme.HOT_PICKER}
    art, _ = meme.hot_selection(script, "privacy", "THE WALLS WANT A LOGIN.")
    assert meme.PAINTING_TAGS[art] & meme.ANGLE_TAGS["privacy"]
    script["previous_meme_art"] = [name for name in meme.PAINTING_ROTATION
                                   if meme.PAINTING_TAGS[name] & meme.ANGLE_TAGS["privacy"]]
    fallback, _ = meme.hot_selection(script, "privacy", "THE WALLS WANT A LOGIN.")
    assert fallback not in script["previous_meme_art"]


def test_older_hot_export_keeps_its_unversioned_painting_choice():
    from tools import white_story_meme as meme

    script = {"date": "2026-12-26", "headline_claim": {"text": "Meta faces a privacy investigation"}}
    old = meme.hot_selection(script, "privacy", "THE WALLS WANT A LOGIN.")
    assert old[0] in meme.LEGACY_PAINTING_ROTATION
    tagged = meme.hot_selection({**script, "hot_meme_picker": meme.HOT_PICKER},
                                "privacy", "THE WALLS WANT A LOGIN.")
    assert tagged[0] in meme.PAINTING_ROTATION
    assert meme.hot_selection({**script, "white_story_meme": {"art": tagged[0]}},
                              "privacy", "THE WALLS WANT A LOGIN.") == tagged
    assert meme.hot_selection({**script, "white_story_meme": {"art": old[0]}},
                              "privacy", "THE WALLS WANT A LOGIN.") == old


def test_saved_unversioned_hot_meme_plan_stays_stable_across_picker_versions():
    from tools import white_story_meme as meme

    script = {"date": "2026-12-26", "edition": "daily_news", "slot": "hot",
              "one_button_hot": white_story.HOT_MEME,
              "headline_claim": {"text": "Meta faces a privacy investigation"},
              "scenes": [{"narration": "Meta faces a privacy investigation."}]}
    legacy = white_story.plan_meme(script, 20)
    assert white_story.plan_meme({**script, "white_story_meme": legacy}, 20) == legacy
    tagged = white_story.plan_meme({**script, "hot_meme_picker": meme.HOT_PICKER}, 20)
    assert white_story.plan_meme({**script, "white_story_meme": tagged}, 20) == tagged


def test_fresh_single_music_receipt_uses_frame_rounded_full_reel_window(monkeypatch):
    from tools import hot_editorial, nautico_music

    config = nautico_music.single_manifest()
    pick = {"version": nautico_music.SINGLE_VERSION, "track": "HIL V", "offset": 33.766667,
            "source_sha256": config["sha256"]}
    script = {"one_button_hot": white_story.HOT_MEME, hot_editorial.FIELD: hot_editorial.CURRENT,
              "fresh_hot_ending": hot_editorial.ENDING, "fresh_hot_music": nautico_music.SINGLE_VERSION,
              "nautico_music": pick}
    artifact = {"script": script, "quality": {"source_end_card": {"narration_duration": 12.249}}}
    checked = Mock()
    monkeypatch.setattr(hot.render_reel_preview.RenderReels, "verify_music", checked)
    hot.verify_music(None, artifact)
    checked.assert_called_once_with(None, artifact)
    pick["offset"] = 33.79
    with pytest.raises(manual_reel.Held, match="nautico_pick_differs_from_approved_kit"):
        hot.verify_music(None, artifact)


def test_v3_music_receipt_uses_its_actual_three_point_five_second_tail(monkeypatch):
    from tools import hot_editorial, nautico_music

    config = nautico_music.single_manifest()
    pick = {"version": nautico_music.SINGLE_VERSION, "track": "HIL V", "offset": 36.0,
            "source_sha256": config["sha256"]}
    script = {"one_button_hot": white_story.HOT_MEME, hot_editorial.FIELD: hot_editorial.CURRENT,
              "fresh_hot_ending": hot_editorial.ENDING, "fresh_hot_engine": "v3",
              "fresh_hot_music": nautico_music.SINGLE_VERSION, "nautico_music": pick}
    artifact = {"script": script, "quality": {"source_end_card": {"narration_duration": 12.0}}}
    checked = Mock()
    monkeypatch.setattr(hot.render_reel_preview.RenderReels, "verify_music", checked)
    hot.verify_music(None, artifact)
    checked.assert_called_once_with(None, artifact)
    pick["offset"] = 36.6
    with pytest.raises(manual_reel.Held, match="nautico_pick_differs_from_approved_kit"):
        hot.verify_music(None, artifact)


def test_pilot_and_staged_cadence_at_target_boundaries():
    day = "2026-12-23"
    at = lambda clock: local(day, clock)
    early = at("06:30")
    assert not PILOT.allowed(at("08:59")) and PILOT.allowed(at("09:00"))
    assert PILOT.next_eligible(at("11:29"), [at("09:30")]) == at("11:30")
    assert PILOT.next_eligible(at("16:00"), [at("09:30"), at("11:30"), at("13:30")]) is None
    assert FIVE_STAGED.planned_send(early + FIVE_STAGED.lead, at("06:55"), []) == at("07:00")
    assert FIVE_STAGED.planned_send(at("17:00"), at("16:56"), [at("15:40")]) == at("17:00")
    assert FIVE_STAGED.planned_send(at("17:00"), at("17:10"), [at("15:40")]) == at("17:10")
    assert FIVE_STAGED.planned_send(at("17:00"), at("17:11"), [at("15:40")]) is None
    assert FIVE_STAGED.planned_send(at("20:00"), at("20:05"),
                                   [at("07:00"), at("11:30"), at("13:30"), at("15:40"), at("17:00")]) is None
    assert not PILOT.allowed(at("21:00")) and not FIVE_STAGED.allowed(at("21:00"))


def test_live_hot_grant_expires_without_restricting_publish_hours(monkeypatch):
    day = "2026-12-23"
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT", "1")
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT_DAY", day)
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT_START", local(day, "23:00").isoformat())
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT_EXPIRES", local(day, "23:45").isoformat())
    hot.require_enabled(local(day, "23:01"))
    with pytest.raises(manual_reel.Held, match="grant_expired_or_invalid"):
        hot.require_enabled(local(day, "23:45"))
    with pytest.raises(manual_reel.Held, match="grant_expired_or_invalid"):
        hot.require_enabled(local("2026-12-24", "00:01"))
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_HOT", "0")
    with pytest.raises(manual_reel.Held, match="one_button_hot_off"):
        hot.require_enabled(local(day, "23:01"))


def test_live_oidc_run_authorizes_only_its_active_render_request(monkeypatch):
    from flask import Flask, g

    monkeypatch.delenv("CRONISPHERE_ONE_BUTTON_HOT", raising=False)
    app = Flask(__name__)
    with app.test_request_context("/api/one-button-hot/81/send"):
        g.one_button_hot_run_id = "81"
        hot.require_enabled()
    with app.test_request_context("/api/one-button-hot/82/send"):
        with pytest.raises(manual_reel.Held, match="one_button_hot_off"):
            hot.require_enabled()


def test_no_send_runs_owner_auth_and_read_checks_with_release_off(monkeypatch, signed_token, tmp_path):
    from flask import Flask
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    monkeypatch.delenv("CRONISPHERE_ONE_BUTTON_HOT", raising=False)
    monkeypatch.setattr(hot, "state_token", Mock(return_value="read-scope"))
    marker = Mock()
    monkeypatch.setattr(hot, "first_marker", Mock(return_value=(marker, False)))
    account = Mock(return_value=([], []))
    monkeypatch.setattr(hot, "account_snapshot", account)
    monkeypatch.setenv("NEWS_STORY_CLAIMS", "0")
    monkeypatch.setenv("IG_VIDEO_UPLOAD_MODE", "resumable")
    stories = Mock(return_value=[])
    cover = Mock(return_value={"color": "lavender"})
    monkeypatch.setattr(hot, "shared_stories", stories)
    monkeypatch.setattr("tools.reel_cover_colors.plan", cover)
    monkeypatch.setattr("tools.run_evening_briefing_job.recent_story_context", Mock(return_value=[]))
    send = Mock()
    monkeypatch.setattr(hot, "submit", send)
    kit = b"approved test file"
    path = tmp_path / "kit.zip"
    monkeypatch.setattr(hot, "EPHEMERAL_KIT", path)
    monkeypatch.setattr(hot, "KIT_SHA", sha256(kit).hexdigest())
    monkeypatch.setattr(hot, "KIT_BYTES", len(kit))
    fetch = Mock(return_value=kit)
    monkeypatch.setattr(hot.render_reel_preview.RenderReels, "music_kit", fetch)
    app = Flask(__name__)
    hot.register(app, Lock())
    client, url = app.test_client(), f"{hot.ROUTE}/{RUN}/no-send"
    def headers(actor, audience=hot.CHECK_AUDIENCE):
        return {"Authorization": "Bearer " + signed_token(aud=audience, environment=hot.ENVIRONMENT, actor_id=actor)}
    assert client.get(url, headers=headers("99999")).status_code == 404
    fetch.assert_not_called()
    path.write_bytes(b"wrong")
    monkeypatch.setenv("CRONISPHERE_NAUTICO_KIT_SHA256", sha256(b"wrong").hexdigest())
    assert client.get(url, headers=headers(hot.OWNER_ACTOR_ID)).json["reason"] == "approved_nautico_kit_digest_unverified"
    fetch.assert_not_called()
    path.unlink()
    monkeypatch.setattr(hot, "EPHEMERAL_KIT", tmp_path / "private-cache" / "kit.zip")
    scoped = headers(hot.OWNER_ACTOR_ID)
    policy = client.get(url, headers=scoped).json
    assert policy["account"] == hot.ACCOUNT and policy["commit"] == COMMIT
    assert policy["send_attempted"] is False and policy["cover"] == cover.return_value
    fetch.assert_called_once()
    assert hot.music_file().read_bytes() == kit
    assert hot.music_file().stat().st_mode & 0o077 == 0
    assert client.get(url + "/music", headers=scoped).data == kit
    assert client.post(f"{hot.ROUTE}/{RUN}/send", headers=scoped).status_code == 404
    assert client.get(url, headers=headers(hot.OWNER_ACTOR_ID, hot.AUDIENCE)).status_code == 404
    fetch.assert_called_once()
    account.assert_called_once()
    assert account.call_args.kwargs == {"preflight_only": True}
    stories.assert_called_once()
    cover.assert_called_once()
    assert hot.os.environ["IG_VIDEO_UPLOAD_MODE"] == "resumable"
    assert not hot.story_claims.enabled("hot")
    marker.consume.assert_not_called()
    send.assert_not_called()
    stories.side_effect = RuntimeError("private GitHub diagnostic")
    blocked = client.get(url, headers=headers(hot.OWNER_ACTOR_ID))
    assert blocked.status_code == 409
    assert blocked.json["reason"] == "shared_story_history_unverified"
    assert b"private GitHub diagnostic" not in blocked.data


@pytest.mark.parametrize("opening_photo", [False, True])
def test_verify_archive_checks_exact_run_outside_media_root(monkeypatch, signed_token, tmp_path, opening_photo):
    from flask import Flask

    app = Flask(__name__)
    hot.register(app, Lock())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    sender = Mock()
    monkeypatch.setattr(hot, "submit", sender)
    checked = []
    day = hot.now().date().isoformat()
    for name in LIMITS:
        data = json.dumps({"scene_visuals": []}).encode() if name == "video_quality.json" else name.encode()
        (tmp_path / name).write_bytes(data)
    (tmp_path / "video_quality.json").write_text(json.dumps({"scene_visuals": []}))
    if opening_photo:
        (tmp_path / hot.hot_photo_opener.FILENAME).write_bytes(hot.hot_photo_opener.FILENAME.encode())
    limits = hot.hot_archive_limits(tmp_path)
    pack = BytesIO()
    write_archive(pack, tmp_path, day, "hot", RUN, limits=limits)
    if opening_photo:
        with pytest.raises(ValueError, match="Unexpected preview archive members"):
            hot.render_reel_preview.archive_manifest(pack, RUN)

    def check(folder, artifact_day, run_id):
        assert not folder.is_relative_to(tmp_path / "output") and (artifact_day, run_id) == (day, RUN)
        assert all((folder / name).read_bytes() == (json.dumps({"scene_visuals": []}).encode()
                   if name == "video_quality.json" else name.encode()) for name in limits)
        checked.append(folder)

    monkeypatch.setattr(hot, "check_export", check)
    token = signed_token(aud=hot.CHECK_AUDIENCE, environment=hot.ENVIRONMENT, actor_id=hot.OWNER_ACTOR_ID)
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/zip"}
    url = f"{hot.ROUTE}/{RUN}/no-send/export"
    with app.test_client() as client:
        assert client.post(url, data=b"bad", headers=headers).json["reason"] == "invalid_same_run_archive"
        result = client.post(url, data=pack.getvalue(), headers=headers)
    assert result.json == {"checked": True, "send_attempted": False, "run_id": RUN, "commit": COMMIT,
                           "manifest_sha256": one_reel_pilot.manifest_digest(binding(tmp_path, day, "hot", RUN, limits=limits))}
    assert len(checked) == 1 and not checked[0].exists()
    sender.assert_not_called()


def test_full_verification_builds_once_and_cannot_use_delivery(monkeypatch):
    from tools import daily_news_sources

    day = "2026-12-23"
    worker = Mock()
    worker.info.return_value = {"account": hot.ACCOUNT, "commit": COMMIT, "send_attempted": False,
                                "date": day, "known": [], "previous": []}
    worker.verify_export.return_value = {"checked": True}
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", Mock(return_value=[
        {"title": "Apple unveils photonic sensors", "url": "https://techcrunch.com/news/sensors"}]))
    builder = Mock()
    monkeypatch.setattr(hot, "build", builder)
    assert hot.run(worker, verify_only=True) == {"checked": True}
    worker.info.assert_called_once_with("/no-send")
    worker.music.assert_called_once_with("/no-send/music")
    worker.verify_export.assert_called_once()
    worker.deliver.assert_not_called()
    builder.assert_called_once()


def test_default_music_cache_rejects_wrong_download_and_does_not_fallback_for_explicit_mount(monkeypatch, tmp_path):
    path = tmp_path / "cache" / "kit.zip"
    monkeypatch.setattr(hot, "EPHEMERAL_KIT", path)
    monkeypatch.setattr(hot, "KIT_BYTES", 3)
    monkeypatch.setattr(hot, "KIT_SHA", sha256(b"kit").hexdigest())
    fetch = Mock(return_value=b"bad")
    monkeypatch.setattr(hot.render_reel_preview.RenderReels, "music_kit", fetch)
    with pytest.raises(manual_reel.Held, match="approved_nautico_release_fetch_failed"):
        hot.music_file()
    assert not path.exists()
    assert not list(path.parent.iterdir())
    fetch.assert_called_once()
    monkeypatch.setenv("CRONISPHERE_NAUTICO_KIT_PATH", str(tmp_path / "missing-private-mount.zip"))
    with pytest.raises(manual_reel.Held, match="approved_nautico_kit_unavailable"):
        hot.music_file()
    fetch.assert_called_once()


def test_caller_revocation_before_provider_holds_without_send(delivery, monkeypatch):
    folder, day = delivery
    active = True
    provider = Mock()
    marker = Mock()
    def caller_check():
        if not active:
            raise manual_reel.Held("one_button_hot_caller_unverified")
    def publish(*args, one_button_before_provider, **kwargs):
        nonlocal active
        active = False
        one_button_before_provider()
        return provider()
    monkeypatch.setattr(hot, "first_marker", lambda *_: (marker, False))
    monkeypatch.setattr(hot, "receipt", Mock(side_effect=manual_reel.Held("same_run_receipt_unavailable")))
    monkeypatch.setattr(evening_publish, "publish", publish)
    with pytest.raises(manual_reel.Held, match="reconcile_before_any_new_send"):
        hot.submit(folder, binding(folder, day, "hot", RUN), "fixture", RUN, caller_check=caller_check)
    marker.consume.assert_not_called()
    provider.assert_not_called()


def test_pilot_receipt_keeps_claim_fence_when_legacy_defaults_are_disabled(monkeypatch):
    monkeypatch.setenv("NEWS_STORY_CLAIMS", "0")
    day = "2026-12-23"
    ledger = Mock()
    intent = {"state": "publishing", "one_button_run_id": RUN, "story_claim": "claim", "story_artifact": "binding"}
    ledger.read.return_value = (intent, "sha")
    monkeypatch.setattr(evening_publish, "ledger_for", Mock(return_value=ledger))
    store = Mock()
    store.check.return_value = {"state": "bound"}
    monkeypatch.setattr(hot.story_claims, "store", Mock(return_value=store))
    lookup = Mock()
    monkeypatch.setattr(evening_publish, "find_published", lookup)
    assert evening_publish.reconcile(day, "token", edition="daily_news", slot="hot") is None
    store.check.assert_called_once_with("claim", day, "hot", binding="binding")
    lookup.assert_not_called()
    ledger.write.assert_not_called()


@pytest.mark.parametrize("failure", ["no_key", "both_routes", "budget"])
def test_hot_script_outage_emits_one_private_hold_without_candidate_churn(monkeypatch, tmp_path, failure):
    from tools import daily_news_sources, evening_render, evening_script, openrouter_client
    from tools import review_retry_state, white_opening_preflight

    worker = Mock()
    day = "2026-12-23"
    worker.info.return_value = {"account": hot.ACCOUNT, "commit": COMMIT, "send_attempted": False,
                                "date": day, "known": [], "previous": []}
    monkeypatch.setattr(hot, "Worker", Mock(return_value=worker))
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_RUN_ID", RUN)
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.setenv("CRONISPHERE_ONE_BUTTON_VERIFY_ONLY", "true")
    if failure == "no_key":
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setattr(hot, "now", lambda: local(day, "10:00"))
    monkeypatch.setattr(openrouter_client.time, "time", lambda: local(day, "10:00").timestamp())
    later = local(day, "11:00").timestamp()
    reports = [{"title": "A physical product", "url": "https://techcrunch.com/news/product"}]
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect := Mock(return_value=reports))
    error = {
        "no_key": openrouter_client.ProvidersUnavailable([("openrouter", "HTTP 503", None)]),
        "both_routes": openrouter_client.ProvidersUnavailable([
            ("openrouter", "HTTP 503", None), ("groq", "HTTP 429", later)]),
        "budget": openrouter_client.ReviewBudgetExhausted("private sample error"),
    }[failure]
    monkeypatch.setattr(evening_script, "build_script", writer := Mock(side_effect=error))
    monkeypatch.setattr(white_opening_preflight, "prepare_white_opening", visuals := Mock())
    monkeypatch.setattr(evening_render, "render", render := Mock())
    monkeypatch.setattr(review_retry_state, "record_unavailable", retry := Mock())
    with pytest.raises(SystemExit) as result:
        hot.main()
    assert result.value.code == 2
    expected = {
        "no_key": "HELD hot_script_provider_unavailable openrouter=HTTP_503",
        "both_routes": "HELD hot_script_provider_unavailable openrouter=HTTP_503 groq=HTTP_429"
                       " not_before=2026-12-23T11:00:00-05:00",
        "budget": "HELD hot_script_review_budget_exhausted",
    }
    assert summary.read_text().strip() == expected[failure]
    collect.assert_called_once()
    writer.assert_called_once()
    for unused in (visuals, render, worker.verify_export, worker.deliver, retry):
        unused.assert_not_called()


def test_fresh_worker_receipt_lag_never_reposts(delivery, monkeypatch):
    folder, day = delivery
    worker = object.__new__(hot.Worker)
    worker.run_id = RUN
    worker.fresh_hot = True
    worker.request = Mock(side_effect=requests.Timeout)
    worker.info = Mock(side_effect=[manual_reel.Held('same_run_receipt_unavailable'),
                                    manual_reel.Held('instagram_permalink_unconfirmed'), POSTED])
    ticks = [0]
    monkeypatch.setattr('time.monotonic', lambda: ticks[0])
    monkeypatch.setattr('time.sleep', lambda seconds: ticks.__setitem__(0, ticks[0] + seconds))
    assert worker.deliver(folder, day)['instagram_reel_permalink'] == LINK
    worker.request.assert_called_once()
    assert worker.info.call_count == 3
    assert ticks[0] == 30


def test_fresh_worker_receipt_timeout_is_450_seconds_and_never_reposts(delivery, monkeypatch):
    folder, day = delivery
    worker = object.__new__(hot.Worker)
    worker.run_id = RUN
    worker.fresh_hot = True
    worker.request = Mock(side_effect=requests.Timeout)
    worker.info = Mock(side_effect=manual_reel.Held('same_run_receipt_unavailable'))
    ticks = [0]
    monkeypatch.setattr('time.monotonic', lambda: ticks[0])
    monkeypatch.setattr('time.sleep', lambda seconds: ticks.__setitem__(0, ticks[0] + seconds))
    with pytest.raises(manual_reel.Held, match='send_not_confirmed_reconcile_before_any_new_send'):
        worker.deliver(folder, day)
    worker.request.assert_called_once()
    assert ticks[0] == 450
    assert worker.info.call_count == 31


def test_fresh_worker_does_not_poll_on_definitive_hold(delivery):
    folder, day = delivery
    worker = object.__new__(hot.Worker)
    worker.run_id = RUN
    worker.fresh_hot = True
    response = Mock(ok=False, json=lambda: {'reason': 'development_already_published'})
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    worker.request = Mock(return_value=response)
    worker.info = Mock()
    with pytest.raises(manual_reel.Held, match='development_already_published'):
        worker.deliver(folder, day)
    worker.request.assert_called_once()
    worker.info.assert_not_called()


def test_fresh_worker_qa_rejection_names_reason_without_receipt_poll(delivery):
    folder, day = delivery
    worker = object.__new__(hot.Worker)
    worker.run_id = RUN
    worker.fresh_hot = True
    reason = "A narrated scene lacks reviewed source attribution"
    response = Mock(ok=False, json=lambda: {"reason": reason})
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    worker.request = Mock(return_value=response)
    worker.info = Mock()
    with pytest.raises(manual_reel.Held, match=reason):
        worker.deliver(folder, day)
    worker.request.assert_called_once()
    worker.info.assert_not_called()


def test_qa_no_send_writes_receipt_then_retires_claim(monkeypatch):
    from tools import story_claims

    events = []
    ledger = Mock(write=Mock(side_effect=lambda row, sha: events.append(("receipt", row, sha))))
    claim_store = Mock(retire_unpublished=Mock(side_effect=lambda *args: events.append(("claim", args))))
    monkeypatch.setattr(story_claims, "store", lambda token, *, fresh_hot: claim_store)
    intent = {"date": "2027-01-01", "state": "publishing", "fresh_hot_delivery": True,
              "story_claim": "claim-key"}
    evening_publish.retire_fresh_hot_qa_rejection(
        ledger, "old-sha", intent, "token", "claim-key", "2027-01-01", "hot", "QA reason")
    assert events[0][0] == "receipt"
    assert events[0][1]["state"] == "not_published"
    assert events[0][1]["qa_reason"] == "QA reason"
    assert events[1][0] == "claim"
    assert events[1][1][:3] == ("claim-key", "2027-01-01", "hot")


def test_qa_rejection_cannot_create_meta_container(monkeypatch):
    from tools import prepublish_qa

    reason = "A narrated scene lacks reviewed source attribution"
    monkeypatch.setattr(prepublish_qa, "check_reel", Mock(side_effect=prepublish_qa.QARejected(reason)))
    create = Mock()
    monkeypatch.setattr(instagram_graph, "_create_media_container", create)
    with pytest.raises(prepublish_qa.QARejected, match=reason):
        instagram_graph.publish_reel("video", "caption", "folder", cover_path="cover")
    create.assert_not_called()

"""Inactive-by-default fence for the unresolved 2026-12-23 News send.

The binding is a fixture copied from the verified history snapshot. This
module only reads history when explicitly enabled and never sends to Meta.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta
from hashlib import sha1, sha256
import json
import os
import re

from tools.tech_history_state import HistoryLedger

INCIDENT_KEY = "2026-12-23-news"
BRANCH = "cronisphere-history-state"
OBSERVED_HEAD = "072468a1295a01e3c50768c986f47598d82fab71"
FIXTURE_ONLY = True
INTENDED_STATE = "outcome_unknown_never_retry"
ABSENT_PATHS = ("manual-reel-pilot/first-send.json", "news-story-claims/v1.json")
DEVELOPMENT_MATCHING = {
    "legacy_normalized_story": {
        "reports": [],
        "refs": [
            "kiplinger.com/investing/stocks/stocks-post-healthy-gains-as-risk-appetite-returns-stock-market-today",
            "wptf.com/2026/12/23/the-closing-bell-us-stocks-rise-in-their-last-full-day-of-trading-for-the-week",
        ],
        "title": "Chip stocks rebound after Tuesday's steep losses.",
        "narration": "Chip stocks recovered on Wednesday after steep losses the day before",
    },
    "queue_source_titles": [
        {"url": "https://www.wptf.com/2026/12/23/the-closing-bell-us-stocks-rise-in-their-last-full-day-of-trading-for-the-week/",
         "title": "THE CLOSING BELL: US stocks rise in their last full day of trading for the week"},
        {"url": "https://www.kiplinger.com/investing/stocks/stocks-post-healthy-gains-as-risk-appetite-returns-stock-market-today",
         "title": "Stocks Post Healthy Gains as Risk Appetite Returns: Stock Market Today"},
    ],
}
LIMITATIONS = (
    "Artifact bytes, the old exact Meta container ID, terminal no-send evidence, and a defensible latest possible provider send time were not recovered.",
    "A negative caption lookup or expired lease is not proof of no send.",
)
FLAG = "CRONISPHERE_DEC23_UNKNOWN_FENCE"

BINDING = {
    "intent": {
        "path": "/contents/evening-briefing/2026-12-23.json",
        "git_blob_sha1": "f795e9ae446dc43c70c9110d1d6e01da8d7c8904",
        "raw_blob_sha256": "7518cb85368eee55dee11eb75617dae38105ab140d78035d5f87b8dc069ca680",
        "record": {
            "date": "2026-12-23", "edition": "after_close", "state": "publishing",
            "marker": "[After the Close: 2026-12-23]",
            "title": "Chip stocks rebound after Tuesday's steep losses.",
            "editorial_sources": [
                "https://www.wptf.com/2026/12/23/the-closing-bell-us-stocks-rise-in-their-last-full-day-of-trading-for-the-week/",
                "https://www.kiplinger.com/investing/stocks/stocks-post-healthy-gains-as-risk-appetite-returns-stock-market-today",
            ],
            "created_at": "2026-12-23T18:32:03.398584-05:00",
            "video_sha256": "d060f2b408dc95028208930cd8ea9dee1e696dfb68f5f0967f78bfdef79c5289",
            "caption_digest": "58ff6f94601ac9f7cd90cecb09ad08bf4f8f40c9aac52aa7ea6356707902f24d",
            "rotating_cover": {"key": INCIDENT_KEY, "color": "black",
                               "cover_sha256": "16684575fca6d6e308beae35beaf8ec8219201150a9fad9a0839c4a562fdf222"},
            "instagram_reel_media_id": None, "instagram_reel_permalink": None,
        },
    },
    "queue": {
        "path": "/contents/reel-delivery-queue/2026-12-23-news.json",
        "git_blob_sha1": "c112767636a2375f35e026e0589626fd64be6270",
        "raw_blob_sha256": "e59f2729f5e46ca882f7a473365e3512b55d910dedcfbf3cb78a6fabbc1e72cd",
        "record": {
            "id": INCIDENT_KEY, "slot": "news", "date": "2026-12-23", "state": "queued",
            "reason": "ready_for_delivery", "not_before": "2026-12-23T17:55:59.454003-05:00",
            "created_at": "2026-12-23T17:55:59.454003-05:00",
            "gated_at": "2026-12-23T22:55:43.818361+00:00", "source_run_id": "51457394298",
            "dispatches": ["2026-12-23T23:23:23.079140+00:00"],
            "lease_until": "2026-12-24T00:13:23.079140+00:00", "instagram_reel_media_id": None,
        },
    },
    "cover": {
        "path": "/contents/reel-cover-colors/current.json",
        "git_blob_sha1": "34e77872e7db63d791e3666047131ef278eeff6c",
        "raw_blob_sha256": "b9e4c5ea99d87320332ff3435eb78154d9b5ba3cdcbb71b85087d5acfc25dbbd",
        "record": {"version": "photo-card-colors-v1", "active": True,
                    "pending": {"key": INCIDENT_KEY, "color": "black",
                                "cover_sha256": "16684575fca6d6e308beae35beaf8ec8219201150a9fad9a0839c4a562fdf222"}},
    },
    "clock": {
        "path": "/contents/reel-pacing/current.json",
        "git_blob_sha1": "dacf765b0cce3e184f4abd7a862e7ec2d05e97e3",
        "raw_blob_sha256": "d7f4b86dd13b9f90eedfa21735ad306754142f41bd7f405634b0c6602e4ef259",
        "record": {"key": INCIDENT_KEY, "state": "reserved",
                    "reserved_at": "2026-12-23T18:32:01.874164-05:00",
                    "not_before": "2026-12-23T20:52:01.874164-05:00"},
    },
}


class FenceBlocked(RuntimeError):
    """The unresolved incident cannot safely authorize another send."""


def enabled(value=None):
    if value is None:
        value = os.getenv(FLAG, "")
    return value is True or value == "1"


def fixture_bundle():
    """Return a fresh test bundle, never a mutable alias to the constants."""
    return {name: {"git_blob_sha1": item["git_blob_sha1"],
                   "raw_blob_sha256": item["raw_blob_sha256"],
                   "record": json.loads(json.dumps(item["record"]))}
            for name, item in BINDING.items()}


def git_blob_sha1(raw):
    return sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def exact_binding(bundle):
    if not isinstance(bundle, dict) or set(bundle) != set(BINDING):
        return False
    for name, expected in BINDING.items():
        current = bundle.get(name)
        if not isinstance(current, dict) or set(current) != {"git_blob_sha1", "raw_blob_sha256", "record"}:
            return False
        if current.get("git_blob_sha1") != expected["git_blob_sha1"]:
            return False
        if current.get("raw_blob_sha256") != expected["raw_blob_sha256"]:
            return False
        if current.get("record") != expected["record"]:
            return False
    return True


def read_current(token):
    """Read and hash all four exact files from the non-deployed history branch."""
    ledger = HistoryLedger(token)
    if ledger.branch != BRANCH:
        raise FenceBlocked("dec23_history_branch_unverified")
    ref_path = f"/git/ref/heads/{BRANCH}"
    head_before = ledger._request("GET", ref_path).json().get("object", {}).get("sha")
    if not isinstance(head_before, str):
        raise FenceBlocked("dec23_history_head_unverified")
    result = {}
    for name, expected in BINDING.items():
        response = ledger._request("GET", expected["path"], allowed=(200, 404), params={"ref": BRANCH})
        if response.status_code != 200:
            raise FenceBlocked("dec23_history_binding_incomplete")
        payload = response.json()
        try:
            raw = base64.b64decode(payload["content"])
            record = json.loads(raw)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            raise FenceBlocked("dec23_history_binding_unreadable") from None
        result[name] = {"git_blob_sha1": payload.get("sha"),
                        "raw_blob_sha256": sha256(raw).hexdigest(), "record": record}
        if git_blob_sha1(raw) != payload.get("sha"):
            raise FenceBlocked("dec23_history_blob_identity_mismatch")
    head_after = ledger._request("GET", ref_path).json().get("object", {}).get("sha")
    if head_after != head_before:
        raise FenceBlocked("dec23_history_changed_during_read")
    return result


def require_preflight(token=None, *, active=None, bundle=None, loader=None):
    """Fail closed before a send whenever the explicit fence is active.

    The supplied snapshot has no terminal send evidence or defensible last
    possible-send time. Therefore even a distinct story must wait; treating a
    negative lookup, lease expiry, or clock expiry as clearance is forbidden.
    """
    if not enabled(active):
        return False
    if bundle is None:
        if loader is None:
            bundle = read_current(token or "")
        else:
            bundle = loader(token)
    if not exact_binding(bundle):
        raise FenceBlocked("dec23_outcome_unknown_binding_or_quiescence_unverified")
    raise FenceBlocked("dec23_outcome_unknown_never_retry")


def late_receipt_matches(intent, *, caption, media_id, permalink):
    """Validate a positive exact late receipt without issuing a provider write."""
    expected = BINDING["intent"]["record"]
    if (not isinstance(intent, dict) or intent.get("date") != expected["date"]
            or intent.get("marker") != expected["marker"]
            or intent.get("caption_digest") != expected["caption_digest"]
            or intent.get("video_sha256") != expected["video_sha256"]
            or not isinstance(caption, str) or expected["marker"] not in caption
            or sha256(caption.strip().encode()).hexdigest() != expected["caption_digest"]
            or not isinstance(media_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", media_id)
            or not isinstance(permalink, str)
            or not re.fullmatch(r"https://www\.instagram\.com/(?:cronispherenews/)?(?:p|reel)/[A-Za-z0-9_-]+/?", permalink)):
        return False
    return True


def prepared_receipt_merge(bundle, *, caption, media_id, permalink, published_at, spacing):
    """Prepare an idempotent four-record merge; callers must use CAS and never Meta publish."""
    if not exact_binding(bundle):
        raise FenceBlocked("dec23_late_receipt_binding_changed")
    intent = bundle["intent"]["record"]
    if not late_receipt_matches(intent, caption=caption, media_id=media_id, permalink=permalink):
        raise FenceBlocked("dec23_late_receipt_not_exact")
    when = datetime.fromisoformat(published_at)
    if when.tzinfo is None:
        raise FenceBlocked("dec23_late_receipt_time_unverified")
    clock = {"key": INCIDENT_KEY, "state": "published", "published_at": when.isoformat(),
             "instagram_reel_media_id": media_id, "not_before": (when + spacing).isoformat()}
    cover_record = bundle["cover"]["record"]
    pending = cover_record.get("pending")
    expected_cover = intent["rotating_cover"]
    if pending != expected_cover:
        raise FenceBlocked("dec23_cover_reservation_changed_do_not_overwrite")
    return {
        "intent": {**intent, "state": "published", "instagram_reel_media_id": media_id,
                   "instagram_reel_permalink": permalink, "published_at": when.isoformat()},
        "queue": {**bundle["queue"]["record"], "state": "published",
                  "instagram_reel_media_id": media_id, "delivered_at": when.isoformat()},
        "cover": {**cover_record, "pending": None,
                  "published": [{**pending, "media_id": media_id}, *cover_record.get("published", [])][:12]},
        "clock": clock,
        "provider_write": False,
    }

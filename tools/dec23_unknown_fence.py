"""Inactive-by-default fence for the unresolved 2026-12-23 News send.

The binding is a fixture copied from the verified history snapshot. This
module only reads history when explicitly enabled and never sends to Meta.
"""
from __future__ import annotations

import base64
from copy import deepcopy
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
OWNER_DISPOSITION = "owner_reconciled_no_send"
OWNER_DECISION = {
    "id": "phonemsg-01MAMQ0G5T0B1THX3AVMVN5TTJ",
    "decided_at": "2026-12-24T14:03:55-05:00",
    "disposition": OWNER_DISPOSITION,
}
OWNER_EVIDENCE = {
    "source_run_ids": ["51457394298", "51462797365"],
    "failed_delivery_job": "https://github.com/moscardino1/cronispherender/actions/runs/51462893285/job/159032439465",
    "artifact_ids": ["17717508265", "17718816180"],
    "raw_caption_sha256": "58ff6f94601ac9f7cd90cecb09ad08bf4f8f40c9aac52aa7ea6356707902f24d",
    "trimmed_caption_sha256": "58ff6f94601ac9f7cd90cecb09ad08bf4f8f40c9aac52aa7ea6356707902f24d",
    "video_sha256": "d060f2b408dc95028208930cd8ea9dee1e696dfb68f5f0967f78bfdef79c5289",
    "cover_jpeg_sha256": "16684575fca6d6e308beae35beaf8ec8219201150a9fad9a0839c4a562fdf222",
    "account_audit": {
        "handle": "cronispherenews", "observed_at": "2026-12-24T13:58:00-05:00",
        "result": "no_exact_caption_match_visible", "provider_outcome": "unverified",
        "latest_possible_provider_send_time": None,
        "observed_reel": "https://www.instagram.com/cronispherenews/reel/DhT0-zqOb6N/",
        "observed_reel_caption_sha256": "e5e9dcfd7d996c2619b1da4e390082b44842aef2fd08092b64f7eef1d17036bd",
        "observed_reel_published_at": "2026-12-23T18:39:27-05:00",
        "scope_limit": "visible account audit only; not proof of provider request or removed media",
    },
}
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
OUTCOMES = frozenset({"normal_gates", "exact_incident_blocked", "same_development_blocked",
                      "distinct_candidate_live_hold", "account_cap_spacing_held",
                      "state_unavailable", "private_build_no_send"})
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
        },
        "absent_fields": ("instagram_reel_media_id", "instagram_reel_permalink"),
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
            "lease_until": "2026-12-24T00:13:23.079140+00:00",
        },
        "absent_fields": ("instagram_reel_media_id",),
    },
    "cover": {
        "path": "/contents/reel-cover-colors/current.json",
        "git_blob_sha1": "34e77872e7db63d791e3666047131ef278eeff6c",
        "raw_blob_sha256": "b9e4c5ea99d87320332ff3435eb78154d9b5ba3cdcbb71b85087d5acfc25dbbd",
        "record": {"version": "photo-card-colors-v1", "active": True,
                    "pending": {"key": INCIDENT_KEY, "color": "black",
                                "cover_sha256": "16684575fca6d6e308beae35beaf8ec8219201150a9fad9a0839c4a562fdf222"}},
        "published_count": 2,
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
    """Create a small synthetic unit fixture; private integration uses real bytes."""
    result = {name: {"git_blob_sha1": item["git_blob_sha1"],
                     "raw_blob_sha256": item["raw_blob_sha256"],
                     "record": json.loads(json.dumps(item["record"]))}
              for name, item in BINDING.items()}
    result["queue"]["record"]["script"] = {
        "title": BINDING["intent"]["record"]["title"], "date": "2026-12-23", "edition": "after_close",
        "sources": [{"url": url} for url in BINDING["intent"]["record"]["editorial_sources"]],
    }
    result["cover"]["record"]["published"] = [{"fixture": 1}, {"fixture": 2}]
    return result


def git_blob_sha1(raw):
    return sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def load_private_dry_run(path):
    """Reconstruct byte-faithful history inputs from the supplied private dry-run.

    The attachment carries each parsed raw JSON value and both original blob
    hashes. The known writers' serializers reproduce those hashes exactly;
    callers still verify both identities before using any record.
    """
    document = json.loads(open(path, encoding="utf-8").read())
    if document.get("history_branch") != BRANCH or document.get("history_before") != OBSERVED_HEAD:
        raise FenceBlocked("dec23_private_evidence_snapshot_mismatch")
    entries = document.get("history_records")
    expected_paths = {item["path"].removeprefix("/contents/") for item in BINDING.values()}
    if not isinstance(entries, dict) or set(entries) != expected_paths:
        raise FenceBlocked("dec23_private_evidence_paths_incomplete")
    bundle, raw_blobs = {}, {}
    for name, binding in BINDING.items():
        path_key = binding["path"].removeprefix("/contents/")
        entry = entries.get(path_key)
        if not isinstance(entry, dict):
            raise FenceBlocked("dec23_private_evidence_path_changed")
        record = entry.get("history_before_raw_JSON")
        if not isinstance(record, dict):
            raise FenceBlocked("dec23_private_evidence_record_missing")
        indent = 2 if name == "intent" else None
        raw = json.dumps(record, indent=indent).encode()
        actual_sha = sha256(raw).hexdigest()
        actual_git_sha = git_blob_sha1(raw)
        if (actual_sha != binding["raw_blob_sha256"] or actual_sha != entry.get("raw_blob_sha256")
                or actual_git_sha != binding["git_blob_sha1"] or actual_git_sha != entry.get("git_blob_sha1")):
            raise FenceBlocked("dec23_private_evidence_blob_digest_mismatch")
        bundle[name] = {"git_blob_sha1": actual_git_sha, "raw_blob_sha256": actual_sha,
                        "record": record}
        raw_blobs[name] = raw
    absent = set(document.get("absent_before_and_after", ()))
    expected_absent = {"manual-reel-pilot/first-send.json", "news-story-claims/v1.json"}
    if absent != expected_absent:
        raise FenceBlocked("dec23_private_evidence_absence_not_verified")
    if not exact_binding(bundle):
        raise FenceBlocked("dec23_private_evidence_parsed_fields_mismatch")
    return {"document": document, "head": document["history_before"], "bundle": bundle,
            "raw_blobs": raw_blobs, "absent_paths": absent}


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
        record = current.get("record")
        if not isinstance(record, dict):
            return False
        for field, value in expected["record"].items():
            if record.get(field) != value:
                return False
        if any(field in record for field in expected.get("absent_fields", ())):
            return False
        if name == "queue":
            script = record.get("script")
            intent = bundle["intent"]["record"]
            if (not isinstance(script, dict) or script.get("title") != intent["title"]
                    or script.get("date") != intent["date"] or script.get("edition") != intent["edition"]
                    or script.get("sources") is None
                    or [source.get("url") for source in script.get("sources", [])]
                    != intent["editorial_sources"]):
                return False
        if name == "cover":
            if not isinstance(record.get("published"), list) or len(record["published"]) != expected["published_count"]:
                return False
        if name == "clock" and record.get("key") != INCIDENT_KEY:
            return False
    return True


def owner_clock_record():
    from tools.reel_pacing import gap

    posted = datetime.fromisoformat(OWNER_EVIDENCE["account_audit"]["observed_reel_published_at"])
    return {"key": "verified-external:DhT0-zqOb6N", "state": "published",
            "published_at": posted.isoformat(), "not_before": (posted + gap()).isoformat(),
            "external_post_permalink": OWNER_EVIDENCE["account_audit"]["observed_reel"]}


def owner_reconciled_bundle(bundle):
    if not isinstance(bundle, dict) or set(bundle) != set(BINDING):
        return False
    intent = bundle.get("intent", {}).get("record")
    queue = bundle.get("queue", {}).get("record")
    cover = bundle.get("cover", {}).get("record")
    clock = bundle.get("clock", {}).get("record")
    if not all(isinstance(item, dict) for item in (intent, queue, cover, clock)):
        return False
    incident = intent.get("incident_fence")
    queue_incident = queue.get("incident_fence")
    if (not isinstance(incident, dict) or incident.get("key") != INCIDENT_KEY
            or incident.get("disposition") != OWNER_DISPOSITION or incident.get("never_retry") is not True
            or incident.get("provider_outcome") != "unverified"
            or incident.get("latest_possible_provider_send_time") is not None
            or not isinstance(queue_incident, dict) or queue_incident.get("key") != INCIDENT_KEY
            or queue_incident.get("disposition") != OWNER_DISPOSITION or queue_incident.get("never_retry") is not True
            or intent.get("state") != OWNER_DISPOSITION or queue.get("state") != OWNER_DISPOSITION
            or queue.get("reason") != OWNER_DISPOSITION):
        return False
    for name, expected in BINDING.items():
        if bundle[name].get("git_blob_sha1") is None or bundle[name].get("raw_blob_sha256") is None:
            return False
        record = bundle[name]["record"]
        for field, value in expected["record"].items():
            if name == "intent" and field == "state":
                continue
            if name == "queue" and field in {"state", "reason"}:
                continue
            if name == "cover" and field == "pending":
                continue
            if name == "clock":
                continue
            if record.get(field) != value:
                return False
        if any(field in record for field in expected.get("absent_fields", ())):
            return False
    lineage = incident.get("lineage")
    if (not isinstance(lineage, dict) or lineage.get("source_run_id") != BINDING["queue"]["record"]["source_run_id"]
            or lineage.get("dispatches") != BINDING["queue"]["record"]["dispatches"]
            or lineage.get("lease_until") != BINDING["queue"]["record"]["lease_until"]):
        return False
    original_blobs = incident.get("evidence", {}).get("original_blobs", {})
    if any(original_blobs.get(name) != {"git_blob_sha1": item["git_blob_sha1"],
                                        "raw_blob_sha256": item["raw_blob_sha256"]}
           for name, item in BINDING.items()):
        return False
    if incident.get("evidence", {}).get("owner_supplied") != OWNER_EVIDENCE:
        return False
    released_cover_sha = incident.get("evidence", {}).get("released_cover_published_sha256")
    if (cover.get("pending") is not None
            or sha256(json.dumps(cover.get("published"), sort_keys=True,
                                 separators=(",", ":")).encode()).hexdigest() != released_cover_sha):
        return False
    if clock != owner_clock_record():
        return False
    return incident.get("owner_decision") == OWNER_DECISION


def late_confirmed_bundle(bundle):
    if not isinstance(bundle, dict) or set(bundle) != set(BINDING):
        return False
    intent = bundle.get("intent", {}).get("record")
    queue = bundle.get("queue", {}).get("record")
    cover = bundle.get("cover", {}).get("record")
    clock = bundle.get("clock", {}).get("record")
    if not all(isinstance(item, dict) for item in (intent, queue, cover, clock)):
        return False
    incident = intent.get("incident_fence", {})
    media_id = intent.get("instagram_reel_media_id")
    if (intent.get("state") != "published" or queue.get("state") != "published"
            or incident.get("key") != INCIDENT_KEY or incident.get("disposition") != OWNER_DISPOSITION
            or incident.get("outcome") != "late_confirmed" or incident.get("provider_outcome") != "confirmed"
            or incident.get("never_retry") is not True or incident.get("possible_publications") != 1
            or not media_id or queue.get("instagram_reel_media_id") != media_id
            or not intent.get("instagram_reel_permalink") or cover.get("pending") is not None):
        return False
    rows = [item for item in cover.get("published", [])
            if item.get("key") == INCIDENT_KEY and item.get("media_id") == media_id]
    return len(rows) == 1 and bool(incident.get("confirmed_at")) and bool(clock.get("not_before"))


def durable_incident(bundle):
    """Validate the immutable incident audit independently of rolling account files.

    Current cover, clock, marker, and shared-claim records continue changing as
    normal posts happen. They are part of activation/receipt CAS checks, not a
    permanent runtime identity for this incident.
    """
    if not isinstance(bundle, dict) or set(bundle) != set(BINDING):
        return None
    intent_entry, queue_entry = bundle.get("intent"), bundle.get("queue")
    if not isinstance(intent_entry, dict) or not isinstance(queue_entry, dict):
        return None
    intent, queue = intent_entry.get("record"), queue_entry.get("record")
    if not isinstance(intent, dict) or not isinstance(queue, dict):
        return None
    for name, entry in bundle.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("record"), dict):
            return None
        raw = _raw_for(name, entry["record"])
        if (entry.get("git_blob_sha1") != git_blob_sha1(raw)
                or entry.get("raw_blob_sha256") != sha256(raw).hexdigest()):
            return None
    incident = intent.get("incident_fence")
    queue_incident = queue.get("incident_fence")
    if not isinstance(incident, dict) or not isinstance(queue_incident, dict):
        return None
    evidence = incident.get("evidence")
    accounting = incident.get("accounting")
    lineage = incident.get("lineage")
    if not all(isinstance(value, dict) for value in (evidence, accounting, lineage)):
        return None
    if (incident.get("key") != INCIDENT_KEY or incident.get("disposition") != OWNER_DISPOSITION
            or incident.get("never_retry") is not True or incident.get("owner_decision") != OWNER_DECISION
            or evidence.get("owner_supplied") != OWNER_EVIDENCE
            or queue_incident.get("key") != INCIDENT_KEY
            or queue_incident.get("disposition") != OWNER_DISPOSITION
            or queue_incident.get("never_retry") is not True):
        return None
    if (intent.get("date") != BINDING["intent"]["record"]["date"]
            or intent.get("edition") != BINDING["intent"]["record"]["edition"]
            or intent.get("marker") != BINDING["intent"]["record"]["marker"]
            or intent.get("title") != BINDING["intent"]["record"]["title"]
            or intent.get("editorial_sources") != BINDING["intent"]["record"]["editorial_sources"]
            or intent.get("caption_digest") != BINDING["intent"]["record"]["caption_digest"]
            or intent.get("video_sha256") != BINDING["intent"]["record"]["video_sha256"]
            or intent.get("rotating_cover") != BINDING["intent"]["record"]["rotating_cover"]
            or queue.get("id") != INCIDENT_KEY or queue.get("slot") != "news"
            or queue.get("date") != intent["date"] or queue.get("source_run_id") != BINDING["queue"]["record"]["source_run_id"]
            or queue.get("dispatches") != BINDING["queue"]["record"]["dispatches"]
            or queue.get("lease_until") != BINDING["queue"]["record"]["lease_until"]):
        return None
    evidence = incident.get("evidence", {})
    expected_blobs = {name: {"git_blob_sha1": item["git_blob_sha1"],
                             "raw_blob_sha256": item["raw_blob_sha256"]}
                      for name, item in BINDING.items()}
    if evidence.get("original_blobs") != expected_blobs:
        return None
    if (lineage.get("incident_key") != INCIDENT_KEY
            or lineage.get("date") != intent["date"] or lineage.get("edition") != intent["edition"]
            or lineage.get("queue_id") != INCIDENT_KEY or lineage.get("source_run_id") != queue.get("source_run_id")
            or lineage.get("dispatches") != queue.get("dispatches")
            or lineage.get("lease_until") != queue.get("lease_until")
            or lineage.get("marker") != intent["marker"]
            or lineage.get("caption_digest") != intent["caption_digest"]
            or lineage.get("video_sha256") != intent["video_sha256"]
            or lineage.get("cover") != intent["rotating_cover"]
            or lineage.get("sources") != intent["editorial_sources"]
            or lineage.get("development") != DEVELOPMENT_MATCHING["legacy_normalized_story"]):
        return None
    script = queue.get("script")
    if (not isinstance(script, dict) or not isinstance(script.get("sources"), list)
            or script.get("title") != intent["title"]
            or script.get("date") != intent["date"] or script.get("edition") != intent["edition"]
            or [row.get("url") for row in script["sources"] if isinstance(row, dict)]
            != intent["editorial_sources"]):
        return None
    owner_state = (intent.get("state") == OWNER_DISPOSITION and queue.get("state") == OWNER_DISPOSITION
                   and queue.get("reason") == OWNER_DISPOSITION
                   and incident.get("provider_outcome") == "unverified"
                   and incident.get("latest_possible_provider_send_time") is None
                   and incident.get("possible_publications") == 0
                   and accounting.get("incident_cap_debit") == 0
                   and accounting.get("incident_spacing_debit") == 0
                   and queue_incident.get("outcome") is None)
    late_state = (intent.get("state") == "published" and queue.get("state") == "published"
                  and incident.get("outcome") == "late_confirmed"
                  and incident.get("provider_outcome") == "confirmed"
                  and incident.get("never_retry") is True
                  and incident.get("possible_publications") == 1
                  and bool(incident.get("confirmed_at"))
                  and bool(intent.get("instagram_reel_media_id"))
                  and intent.get("instagram_reel_media_id") == queue.get("instagram_reel_media_id")
                  and bool(intent.get("instagram_reel_permalink"))
                  and queue_incident.get("outcome") == "late_confirmed"
                  and queue_incident.get("possible_publications") == 1
                  )
    cover_record = bundle["cover"]["record"]
    clock_record = bundle["clock"]["record"]
    if not isinstance(cover_record.get("published"), list) or not isinstance(clock_record, dict):
        return None
    pending = cover_record.get("pending")
    if owner_state and ((isinstance(pending, dict) and pending.get("key") == INCIDENT_KEY)
                        or any(isinstance(row, dict) and row.get("key") == INCIDENT_KEY
                               for row in cover_record["published"])
                        or clock_record.get("key") == INCIDENT_KEY):
        return None
    if not (owner_state or late_state):
        return None
    return {"state": "late_confirmed" if late_state else OWNER_DISPOSITION,
            "incident": incident}


def _read_binding(token):
    """Read and hash four incident files at one immutable history head."""
    ledger = HistoryLedger(token)
    if ledger.branch != BRANCH:
        raise FenceBlocked("dec23_history_branch_unverified")
    ref_path = f"/git/ref/heads/{BRANCH}"
    head_before = ledger._request("GET", ref_path).json().get("object", {}).get("sha")
    if not isinstance(head_before, str):
        raise FenceBlocked("dec23_history_head_unverified")
    bundle = {}
    for name, expected in BINDING.items():
        response = ledger._request("GET", expected["path"], allowed=(200, 404), params={"ref": head_before})
        if response.status_code != 200:
            raise FenceBlocked("dec23_history_binding_incomplete")
        payload = response.json()
        try:
            raw = base64.b64decode(payload["content"])
            record = json.loads(raw)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            raise FenceBlocked("dec23_history_binding_unreadable") from None
        bundle[name] = {"git_blob_sha1": payload.get("sha"),
                        "raw_blob_sha256": sha256(raw).hexdigest(), "record": record}
        if git_blob_sha1(raw) != payload.get("sha"):
            raise FenceBlocked("dec23_history_blob_identity_mismatch")
    head_after = ledger._request("GET", ref_path).json().get("object", {}).get("sha")
    if head_after != head_before:
        raise FenceBlocked("dec23_history_changed_during_read")
    return ledger, head_before, bundle


def permits_fresh_clock_release(token, record, blob, candidate):
    """Recognize the owner's specific no-send disposition, not provider proof."""
    expected = BINDING["clock"]
    if (blob != expected["git_blob_sha1"] or record != expected["record"]
            or OWNER_DECISION.get("disposition") != OWNER_DISPOSITION
            or exact_attempt(candidate) or same_development(candidate)):
        return False
    _, _, bundle = _read_binding(token)
    return exact_binding(bundle) and bundle["clock"]["record"] == record


def read_current(token):
    """Read the live incident state with its original activation checks."""
    ledger, head_before, bundle = _read_binding(token)
    if exact_binding(bundle):
        state = "untouched"
    else:
        durable = durable_incident(bundle)
        if durable:
            state = durable["state"]
        else:
            raise FenceBlocked("dec23_history_binding_or_parsed_fields_mismatch")
    absent_paths = set()
    if state == "untouched":
        for relative in ABSENT_PATHS:
            response = ledger._request("GET", "/contents/" + relative, allowed=(200, 404), params={"ref": head_before})
            if response.status_code != 404:
                raise FenceBlocked("dec23_absence_marker_or_claims_already_exists")
            absent_paths.add(relative)
    incident = durable_incident(bundle)["incident"] if state != "untouched" else None
    return {"head": head_before, "bundle": bundle, "absent_paths": absent_paths,
            "state": state, "incident": incident}


def require_preflight(token=None, *, active=None, bundle=None, loader=None, candidate=None,
                      mode="live", persisted_incident=None, latest_possible_send_time=None,
                      now=None, minimum_gap=None, account_posts_today=0,
                      account_posts_rolling=0, daily_cap=3, rolling_cap=3):
    """Selective candidate-aware guard. Flag-off/no-record is a true no-op."""
    candidate = candidate if isinstance(candidate, dict) else {}
    # Caller-provided incident metadata is descriptive only. Runtime authority
    # comes from the current history branch whenever the switch is on.
    if not enabled(active):
        if exact_attempt(candidate) or same_development(candidate):
            raise FenceBlocked("same_development_blocked:dec23_owner_reconciled_no_send_never_retry")
        return False
    if bundle is None:
        if loader is None:
            snapshot = read_current(token or "")
        else:
            loaded = loader(token)
            snapshot = loaded if isinstance(loaded, dict) and "bundle" in loaded else {"bundle": loaded}
            if exact_binding(snapshot.get("bundle")):
                snapshot["state"] = "untouched"
            else:
                durable = durable_incident(snapshot.get("bundle"))
                snapshot["state"] = durable["state"] if durable else "invalid"
                snapshot["incident"] = durable["incident"] if durable else None
    else:
        durable = durable_incident(bundle)
        state = "untouched" if exact_binding(bundle) else (durable["state"] if durable else "invalid")
        snapshot = {"bundle": bundle, "state": state,
                    "incident": durable["incident"] if durable else None}
    if snapshot.get("state") == OWNER_DISPOSITION or snapshot.get("state") == "late_confirmed":
        result = classify_candidate(candidate, mode=mode, persisted_incident=snapshot.get("incident"),
                                    latest_possible_send_time=latest_possible_send_time, now=now,
                                    minimum_gap=minimum_gap, account_posts_today=account_posts_today,
                                    account_posts_rolling=account_posts_rolling, daily_cap=daily_cap,
                                    rolling_cap=rolling_cap)
    elif snapshot.get("state") == "untouched":
        result = classify_candidate(candidate, mode=mode, incident_active=True,
                                    latest_possible_send_time=latest_possible_send_time, now=now,
                                    minimum_gap=minimum_gap, account_posts_today=account_posts_today,
                                    account_posts_rolling=account_posts_rolling, daily_cap=daily_cap,
                                    rolling_cap=rolling_cap)
    else:
        result = {"outcome": "state_unavailable", "send_allowed": False,
                  "reason": "dec23_outcome_unknown_binding_or_quiescence_unverified"}
    if result["outcome"] in {"exact_incident_blocked", "same_development_blocked",
                             "distinct_candidate_live_hold", "account_cap_spacing_held", "state_unavailable"}:
        raise FenceBlocked(result["outcome"] + ":" + result["reason"])
    return result


def same_development(candidate):
    """Use the repository's existing normalized News development matcher."""
    from tools import story_claims

    if not isinstance(candidate, dict):
        return False
    script = candidate.get("script") if isinstance(candidate.get("script"), dict) else candidate
    sources = script.get("sources") or [
        {"url": url} for url in (script.get("editorial_sources") or [])
    ]
    urls = [source.get("url") for source in sources if isinstance(source, dict) and source.get("url")]
    prior = DEVELOPMENT_MATCHING["legacy_normalized_story"]
    try:
        existing = story_claims.development(urls=prior["refs_urls"] if "refs_urls" in prior else
            [item["url"] for item in DEVELOPMENT_MATCHING["queue_source_titles"]],
            title=prior["title"], narration=prior["narration"])
        proposed = story_claims.development(urls=urls, title=script.get("title", ""),
                                              narration=script.get("narration", ""))
        return story_claims.same_development(existing, proposed)
    except (KeyError, TypeError, ValueError, story_claims.ClaimBlocked):
        return False


def exact_attempt(candidate):
    """Match the old attempt by durable lineage, never by wording or run ID alone."""
    if not isinstance(candidate, dict):
        return False
    script = candidate.get("script") if isinstance(candidate.get("script"), dict) else candidate
    quality = candidate.get("quality", {}) if isinstance(candidate.get("quality", {}), dict) else {}
    fields = {
        "date": script.get("date"), "edition": script.get("edition"),
        "slot": script.get("slot", "news"), "delivery_queue_id": script.get("delivery_queue_id"),
        "marker": candidate.get("marker"), "caption_digest": candidate.get("caption_digest"),
        "video_sha256": candidate.get("video_sha256") or quality.get("sha256"),
        "cover_sha256": candidate.get("cover_sha256") or quality.get("cover_sha256"),
    }
    expected = {"date": "2026-12-23", "edition": "after_close", "slot": "news",
                "delivery_queue_id": INCIDENT_KEY,
                "marker": BINDING["intent"]["record"]["marker"],
                "caption_digest": BINDING["intent"]["record"]["caption_digest"],
                "video_sha256": BINDING["intent"]["record"]["video_sha256"],
                "cover_sha256": BINDING["intent"]["record"]["rotating_cover"]["cover_sha256"]}
    return fields == expected


def classify_candidate(candidate, *, mode="live", incident_active=False, persisted_incident=None,
                       latest_possible_send_time=None, now=None, minimum_gap=None,
                       account_posts_today=0, account_posts_rolling=0, daily_cap=3, rolling_cap=3):
    """Selective incident verdict; unrelated private work stays read-only eligible."""
    incident_active = bool(incident_active or persisted_incident)
    if not incident_active:
        return {"outcome": "normal_gates", "send_allowed": None, "reason": "incident_fence_off"}
    if persisted_incident and (persisted_incident.get("key") != INCIDENT_KEY
                               or (persisted_incident.get("retry_policy") != "never_retry"
                                   and persisted_incident.get("never_retry") is not True)):
        return {"outcome": "state_unavailable", "send_allowed": False, "reason": "incident_record_mismatch"}
    if exact_attempt(candidate):
        return {"outcome": "exact_incident_blocked", "send_allowed": False, "reason": INTENDED_STATE}
    has_identity = isinstance(candidate, dict) and bool(
        (candidate.get("script") if isinstance(candidate.get("script"), dict) else candidate).get("sources")
        or (candidate.get("script") if isinstance(candidate.get("script"), dict) else candidate).get("title")
        or (candidate.get("script") if isinstance(candidate.get("script"), dict) else candidate).get("narration"))
    if not has_identity and mode in {"private", "verify", "build"}:
        return {"outcome": "private_build_no_send", "send_allowed": False,
                "reason": "private_build_has_no_send_authority"}
    if not has_identity:
        return {"outcome": "state_unavailable", "send_allowed": False,
                "reason": "candidate_identity_missing"}
    if same_development(candidate):
        return {"outcome": "same_development_blocked", "send_allowed": False,
                "reason": "development_already_claimed_by_dec23_incident"}
    if persisted_incident and persisted_incident.get("disposition") == OWNER_DISPOSITION:
        return {"outcome": "normal_gates", "send_allowed": None,
                "reason": "owner_reconciled_no_send_zero_incident_debit",
                "possible_publications": 0, "incident_spacing_debit": 0}
    if mode in {"private", "verify", "build"}:
        return {"outcome": "private_build_no_send", "send_allowed": False,
                "reason": "unrelated_private_build_may_finish_but_cannot_send"}
    if latest_possible_send_time is None:
        return {"outcome": "distinct_candidate_live_hold", "send_allowed": False,
                "reason": "provider_send_upper_bound_unknown", "possible_publications": 1,
                "earliest_eligible_at": None}
    try:
        bound = datetime.fromisoformat(latest_possible_send_time)
        now = now or datetime.now(bound.tzinfo)
        if bound.tzinfo is None or now.tzinfo is None or minimum_gap is None:
            raise ValueError
    except (TypeError, ValueError):
        return {"outcome": "state_unavailable", "send_allowed": False, "reason": "provider_bound_or_clock_invalid"}
    earliest = bound + minimum_gap
    if now < earliest:
        return {"outcome": "account_cap_spacing_held", "send_allowed": False,
                "reason": "minimum_gap_after_possible_publication", "earliest_eligible_at": earliest.isoformat(),
                "possible_publications": 1}
    if account_posts_today + 1 >= daily_cap or account_posts_rolling + 1 >= rolling_cap:
        return {"outcome": "account_cap_spacing_held", "send_allowed": False,
                "reason": "possible_publication_consumes_account_cap", "earliest_eligible_at": earliest.isoformat(),
                "possible_publications": 1}
    return {"outcome": "normal_gates", "send_allowed": None,
            "reason": "incident_bound_elapsed_normal_sender_gates_still_apply",
            "earliest_eligible_at": earliest.isoformat(), "possible_publications": 1}


def _raw_for(name, record):
    return json.dumps(record, indent=2 if name == "intent" else None).encode()


def activation_preview(snapshot, *, apply_checks=None, consumers_compatible=False,
                       compatible_deployed_sha=None):
    """Build a default-blocked owner-disposition plan from the exact raw snapshot."""
    if not isinstance(snapshot, dict) or not exact_binding(snapshot.get("bundle")):
        raise FenceBlocked("dec23_preview_binding_unverified")
    if snapshot.get("absent_paths") != set(ABSENT_PATHS):
        raise FenceBlocked("dec23_preview_marker_or_claims_path_not_absent")
    bundle = snapshot["bundle"]
    intent, queue = bundle["intent"]["record"], bundle["queue"]["record"]
    cover, old_clock = bundle["cover"]["record"], bundle["clock"]["record"]
    if (intent.get("instagram_reel_media_id") or intent.get("instagram_reel_permalink")
            or queue.get("instagram_reel_media_id")):
        raise FenceBlocked("dec23_receipt_requires_positive_reconciliation")
    if cover.get("pending") != intent.get("rotating_cover") or cover["pending"] != BINDING["intent"]["record"]["rotating_cover"]:
        raise FenceBlocked("dec23_exact_cover_reservation_changed_requires_repreview")
    if old_clock != BINDING["clock"]["record"]:
        raise FenceBlocked("dec23_exact_clock_reservation_changed_requires_repreview")
    lineage = {
        "incident_key": INCIDENT_KEY, "date": intent["date"], "edition": intent["edition"],
        "slot": queue["slot"], "queue_id": queue["id"], "source_run_id": queue["source_run_id"],
        "dispatches": list(queue.get("dispatches", [])), "lease_until": queue.get("lease_until"),
        "marker": intent["marker"], "caption_digest": intent["caption_digest"],
        "video_sha256": intent["video_sha256"], "cover": deepcopy(intent["rotating_cover"]),
        "sources": list(intent["editorial_sources"]),
        "development": deepcopy(DEVELOPMENT_MATCHING["legacy_normalized_story"]),
    }
    clock_after = owner_clock_record()
    incident = {
        "version": "publication-incident-v1", "key": INCIDENT_KEY,
        "disposition": OWNER_DISPOSITION, "never_retry": True,
        "provider_outcome": "unverified", "latest_possible_provider_send_time": None,
        "possible_publications": 0, "lineage": lineage, "owner_decision": deepcopy(OWNER_DECISION),
        "evidence": {"original_blobs": {name: {"git_blob_sha1": bundle[name]["git_blob_sha1"],
                                                 "raw_blob_sha256": bundle[name]["raw_blob_sha256"]}
                                            for name in BINDING},
                     "owner_supplied": deepcopy(OWNER_EVIDENCE),
                     "released_cover_published_sha256": sha256(json.dumps(cover["published"], sort_keys=True,
                                                                           separators=(",", ":")).encode()).hexdigest()},
        "accounting": {"incident_cap_debit": 0, "incident_spacing_debit": 0,
                       "normal_spacing_floor": clock_after["not_before"]},
    }
    after_intent = deepcopy(intent)
    after_intent["state"] = OWNER_DISPOSITION
    after_intent["incident_fence"] = incident
    after_queue = deepcopy(queue)
    after_queue["state"] = OWNER_DISPOSITION
    after_queue["reason"] = OWNER_DISPOSITION
    after_queue["incident_fence"] = {"key": INCIDENT_KEY, "disposition": OWNER_DISPOSITION,
                                     "never_retry": True}
    after_cover = deepcopy(cover)
    after_cover["pending"] = None
    change_records = {
        "evening-briefing/2026-12-23.json": ("intent", after_intent),
        "reel-delivery-queue/2026-12-23-news.json": ("queue", after_queue),
        "reel-cover-colors/current.json": ("cover", after_cover),
        "reel-pacing/current.json": ("clock", clock_after),
    }
    changes = []
    for path, (name, record) in change_records.items():
        content = _raw_for(name, record)
        changes.append({"path": path, "before_git_blob_sha1": bundle[name]["git_blob_sha1"],
                        "before_raw_blob_sha256": bundle[name]["raw_blob_sha256"],
                        "after_git_blob_sha1": git_blob_sha1(content),
                        "after_raw_blob_sha256": sha256(content).hexdigest(),
                        "content_base64": base64.b64encode(content).decode()})
    evidence = apply_checks or snapshot.get("document", {}).get("apply_checks", {})
    blockers = []
    if evidence.get("present_inflight_and_replay_clear") is not True:
        blockers.append("present_inflight_or_replay_check_unverified")
    if not consumers_compatible:
        blockers.append("deployed_consumers_not_verified_compatible")
    if evidence.get("control_plane_barrier_verified") is not True:
        blockers.append("control_plane_barrier_not_verified")
    core = {"history_branch": BRANCH, "expected_head_oid": snapshot["head"],
            "incident_key": INCIDENT_KEY, "transition": OWNER_DISPOSITION,
            "changes": changes, "untouched": {}, "absent_paths": sorted(snapshot["absent_paths"]),
            "blockers": blockers, "disposition": OWNER_DISPOSITION,
            "provider_outcome": "unverified", "latest_possible_provider_send_time": None,
            "possible_publications": 0, "incident_cap_debit": 0, "incident_spacing_debit": 0,
            "normal_spacing_floor": clock_after["not_before"]}
    if compatible_deployed_sha is not None:
        if not isinstance(compatible_deployed_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", compatible_deployed_sha):
            raise FenceBlocked("dec23_compatible_deployed_sha_invalid")
        core["compatible_deployed_sha"] = compatible_deployed_sha
    plan_digest = sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {**core, "plan_sha256": plan_digest, "apply_available": not blockers,
            "activation_verdict": "blocked" if blockers else "ready_for_explicit_test_apply",
            "pre_apply_distinct_candidate_verdict": "distinct_candidate_live_hold",
            "post_apply_distinct_candidate_verdict": "normal_gates",
            "private_build_verdict": "private_build_no_send"}


def reviewed_plan_digest(plan):
    excluded = {"plan_sha256", "apply_available", "activation_verdict",
                "distinct_candidate_verdict", "pre_apply_distinct_candidate_verdict",
                "post_apply_distinct_candidate_verdict", "private_build_verdict"}
    core = {key: value for key, value in plan.items() if key not in excluded}
    return sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def apply_plan(plan, transport, *, expected_head_oid, reviewed_plan_sha256):
    """Single-CAS apply entry. Production transport is intentionally unavailable here."""
    if (not isinstance(plan, dict) or plan.get("expected_head_oid") != expected_head_oid
            or reviewed_plan_digest(plan) != reviewed_plan_sha256
            or plan.get("plan_sha256") != reviewed_plan_sha256):
        raise FenceBlocked("dec23_reviewed_plan_or_head_mismatch")
    if plan.get("blockers"):
        raise FenceBlocked("dec23_activation_blocked:" + ",".join(plan["blockers"]))
    if getattr(transport, "test_only", False) is not True:
        raise FenceBlocked("dec23_production_apply_out_of_scope")
    try:
        result = transport.create_commit_on_branch(
            expected_head_oid=expected_head_oid,
            files=[{"path": item["path"], "content": base64.b64decode(item["content_base64"])}
                   for item in plan["changes"]],
            transaction_id=reviewed_plan_sha256)
    except Exception as exc:
        # A lost response is accepted only if the fake/real transport can prove
        # this exact transaction and complete after-state already landed.
        try:
            state = transport.read_transaction(reviewed_plan_sha256)
        except Exception:
            raise FenceBlocked("dec23_atomic_commit_outcome_unverified") from exc
        after = {item["path"]: item["after_raw_blob_sha256"] for item in plan["changes"]}
        if state != {"transaction_id": reviewed_plan_sha256, "after": after}:
            raise FenceBlocked("dec23_atomic_commit_conflict_requires_repreview") from exc
        return {"state": "already_applied", "head_oid": getattr(transport, "head_oid", None),
                "transaction_id": reviewed_plan_sha256}
    if not isinstance(result, dict) or result.get("transaction_id") != reviewed_plan_sha256:
        raise FenceBlocked("dec23_atomic_commit_identity_unverified")
    return {"state": "applied_in_test_transport", **result}


def late_receipt_matches(intent, *, caption, media_id, permalink, verified_account_username,
                         verified_account_id, configured_account_id, matching_receipts=1):
    """Validate a positive exact late receipt without issuing a provider write."""
    expected = BINDING["intent"]["record"]
    if (verified_account_username != "cronispherenews"
            or not isinstance(verified_account_id, str) or not verified_account_id.isdecimal()
            or verified_account_id != configured_account_id or matching_receipts != 1
            or not isinstance(intent, dict) or intent.get("date") != expected["date"]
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


def prepared_receipt_merge(bundle, *, caption, media_id, permalink, published_at, spacing,
                           verified_account_username, verified_account_id, configured_account_id,
                           matching_receipts=1):
    """Prepare an idempotent four-record merge; callers must use CAS and never Meta publish."""
    if late_confirmed_bundle(bundle):
        existing = bundle["intent"]["record"]
        try:
            when = datetime.fromisoformat(published_at)
        except (TypeError, ValueError):
            raise FenceBlocked("dec23_late_receipt_time_unverified") from None
        if (not late_receipt_matches(existing, caption=caption, media_id=media_id, permalink=permalink,
                                     verified_account_username=verified_account_username,
                                     verified_account_id=verified_account_id,
                                     configured_account_id=configured_account_id,
                                     matching_receipts=matching_receipts)
                or existing.get("instagram_reel_media_id") != media_id
                or existing.get("instagram_reel_permalink") != permalink
                or existing.get("published_at") != when.isoformat()):
            raise FenceBlocked("dec23_late_receipt_conflict")
        return {name: deepcopy(bundle[name]["record"]) for name in BINDING} | {"provider_write": False,
                                                                                "idempotent": True}
    owner_applied = owner_reconciled_bundle(bundle)
    if not exact_binding(bundle) and not owner_applied:
        raise FenceBlocked("dec23_late_receipt_binding_changed")
    intent = bundle["intent"]["record"]
    if not late_receipt_matches(intent, caption=caption, media_id=media_id, permalink=permalink,
                                verified_account_username=verified_account_username,
                                verified_account_id=verified_account_id,
                                configured_account_id=configured_account_id,
                                matching_receipts=matching_receipts):
        raise FenceBlocked("dec23_late_receipt_not_exact")
    when = datetime.fromisoformat(published_at)
    if when.tzinfo is None:
        raise FenceBlocked("dec23_late_receipt_time_unverified")
    normal_floor = when + spacing
    cover_record = bundle["cover"]["record"]
    clock_before = bundle["clock"]["record"]
    if owner_applied:
        if clock_before != owner_clock_record():
            raise FenceBlocked("dec23_newer_pacing_owner_do_not_overwrite")
        normal_floor = max(normal_floor, datetime.fromisoformat(clock_before["not_before"]))
    elif clock_before.get("key") != INCIDENT_KEY:
        raise FenceBlocked("dec23_pacing_owner_changed_do_not_overwrite")
    if (not owner_applied and clock_before.get("state") == "reserved" and clock_before.get("reserved_at")
            and datetime.fromisoformat(clock_before["reserved_at"]) > when):
        raise FenceBlocked("dec23_newer_pacing_reservation_do_not_overwrite")
    pending = cover_record.get("pending")
    expected_cover = intent["rotating_cover"]
    if owner_applied:
        if pending is not None:
            raise FenceBlocked("dec23_newer_cover_reservation_do_not_overwrite")
        prior = [row for row in cover_record.get("published", []) if row.get("key") == expected_cover["key"]]
        if prior and prior[0].get("media_id") != media_id:
            raise FenceBlocked("dec23_cover_receipt_conflict")
        pending = expected_cover
    elif pending != expected_cover:
        raise FenceBlocked("dec23_cover_reservation_changed_do_not_overwrite")
    incident = deepcopy(intent.get("incident_fence", {}))
    if owner_applied:
        if incident.get("disposition") != OWNER_DISPOSITION or incident.get("never_retry") is not True:
            raise FenceBlocked("dec23_owner_disposition_missing_during_late_receipt")
        incident.update(outcome="late_confirmed", provider_outcome="confirmed",
                        confirmed_at=when.isoformat(), possible_publications=1,
                        accounting={"incident_cap_debit": 1, "confirmed_publication_at": when.isoformat(),
                                    "incident_spacing_debit": 0})
    clock = {"key": INCIDENT_KEY, "state": "published", "published_at": when.isoformat(),
             "instagram_reel_media_id": media_id, "not_before": normal_floor.isoformat()}
    published = cover_record.get("published", [])
    published = [row for row in published if row.get("key") != expected_cover["key"]]
    return {
        "intent": {**intent, "state": "published", "instagram_reel_media_id": media_id,
                   "instagram_reel_permalink": permalink, "published_at": when.isoformat(),
                   "incident_fence": {**incident, "key": INCIDENT_KEY, "never_retry": True,
                                      "outcome": "late_confirmed", "possible_publications": 1}},
        "queue": {**bundle["queue"]["record"], "state": "published",
                  "instagram_reel_media_id": media_id, "delivered_at": when.isoformat(),
                  "incident_fence": {"key": INCIDENT_KEY, "disposition": OWNER_DISPOSITION,
                                     "outcome": "late_confirmed", "never_retry": True,
                                     "possible_publications": 1}},
        "cover": {**cover_record, "pending": None,
                  "published": [{**pending, "media_id": media_id}, *published][:12]},
        "clock": clock,
        "provider_write": False,
    }


def read_only_late_receipt_preview(token, *, snapshot=None, account_identity=None, media_receipts=None):
    """Read GitHub/Instagram evidence and prepare, but never write, an exact receipt merge."""
    snapshot = snapshot or read_current(token)
    bundle = snapshot.get("bundle")
    if not (exact_binding(bundle) or durable_incident(bundle)):
        raise FenceBlocked("dec23_late_receipt_history_binding_unverified")
    if (exact_binding(bundle) and snapshot.get("absent_paths") != set(ABSENT_PATHS)):
        raise FenceBlocked("dec23_late_receipt_history_binding_unverified")
    intent = bundle["intent"]["record"]
    if account_identity is None or media_receipts is None:
        from tools import instagram_graph

        account_identity = account_identity or instagram_graph.check_graph_credentials()
        if not account_identity.get("ok"):
            raise FenceBlocked("dec23_late_receipt_account_identity_unverified")
        created = datetime.fromisoformat(intent["created_at"])
        media_receipts = media_receipts if media_receipts is not None else instagram_graph.recent_reel_receipts(
            created, include_feed=True)
    if account_identity.get("username") != "cronispherenews":
        raise FenceBlocked("dec23_late_receipt_wrong_account")
    configured_account_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    account_id = account_identity.get("id")
    if not configured_account_id or str(account_id) != configured_account_id:
        raise FenceBlocked("dec23_late_receipt_account_id_mismatch")
    expected = BINDING["intent"]["record"]
    matches = [item for item in media_receipts if isinstance(item, dict)
               and item.get("media_product_type") == "REELS"
               and isinstance(item.get("caption"), str)
               and expected["marker"] in item["caption"]
               and sha256(item["caption"].strip().encode()).hexdigest() == expected["caption_digest"]]
    if len(matches) != 1:
        reason = "dec23_late_receipt_not_found_never_retry" if not matches else "dec23_late_receipt_ambiguous_never_retry"
        raise FenceBlocked(reason)
    receipt = matches[0]
    stamp = receipt.get("timestamp")
    try:
        stamp = stamp if isinstance(stamp, datetime) else datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        raise FenceBlocked("dec23_late_receipt_timestamp_unverified") from None
    if stamp.tzinfo is None:
        raise FenceBlocked("dec23_late_receipt_timestamp_unverified")
    from tools.reel_pacing import gap

    merged = prepared_receipt_merge(
        snapshot["bundle"], caption=receipt["caption"], media_id=str(receipt.get("id", "")),
        permalink=receipt.get("permalink"), published_at=stamp.isoformat(), spacing=gap(),
        verified_account_username=account_identity["username"], verified_account_id=configured_account_id,
        configured_account_id=configured_account_id, matching_receipts=len(matches))
    if merged.get("idempotent") is True:
        return {"outcome": "late_confirmed_already_reconciled", "send_allowed": False,
                "provider_write": False, "instagram_reel_media_id": str(receipt["id"]),
                "instagram_reel_permalink": receipt["permalink"], "published_at": stamp.isoformat()}
    path_names = {"intent": "evening-briefing/2026-12-23.json",
                  "queue": "reel-delivery-queue/2026-12-23-news.json",
                  "cover": "reel-cover-colors/current.json", "clock": "reel-pacing/current.json"}
    changes = []
    for name, path in path_names.items():
        content = _raw_for(name, merged[name])
        before = snapshot["bundle"][name]
        changes.append({"path": path, "before_git_blob_sha1": before["git_blob_sha1"],
                        "before_raw_blob_sha256": before["raw_blob_sha256"],
                        "after_git_blob_sha1": git_blob_sha1(content),
                        "after_raw_blob_sha256": sha256(content).hexdigest(),
                        "content_base64": base64.b64encode(content).decode()})
    core = {"history_branch": BRANCH, "expected_head_oid": snapshot["head"],
            "incident_key": INCIDENT_KEY, "transition": "late_confirmed", "changes": changes,
            "untouched": {}, "absent_paths": sorted(snapshot["absent_paths"]), "blockers": [],
            "possible_publications": 1, "provider_write": False}
    plan_digest = sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    plan = {**core, "plan_sha256": plan_digest, "apply_available": True,
            "activation_verdict": "ready_for_explicit_test_apply"}
    return {"outcome": "positive_receipt_needs_atomic_history_commit", "send_allowed": False,
            "provider_write": False, "expected_head_oid": snapshot["head"],
            "instagram_reel_media_id": str(receipt["id"]),
            "instagram_reel_permalink": receipt["permalink"],
            "published_at": stamp.isoformat(), "merge": merged, "plan": plan}

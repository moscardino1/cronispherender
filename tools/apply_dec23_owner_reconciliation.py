"""One-shot, fail-closed production apply for the reviewed Dec 23 fence plan.

Supported syntax (credentials are read only from the normal environment path):
python -m tools.apply_dec23_owner_reconciliation --reviewed-plan FILE \
  --expected-head-oid OID --reviewed-plan-sha256 DIGEST \
  --expected-deployed-sha SHA --barrier-evidence FILE [--apply]

Without --apply the command performs local validation only. It never creates a
barrier, enables a flag, retries a mutation, or contacts Instagram.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

import requests

from tools import dec23_unknown_fence as fence
from tools.tech_history_state import HistoryLedger

REPOSITORY = "moscardino1/cronispherender"
MAIN_BRANCH = "main"
HISTORY_BRANCH = "cronisphere-history-state"
INCIDENT = "2026-12-23-news"
DISPOSITION = "owner_reconciled_no_send"
EXPECTED_PATHS = (
    "evening-briefing/2026-12-23.json",
    "reel-delivery-queue/2026-12-23-news.json",
    "reel-cover-colors/current.json",
    "reel-pacing/current.json",
)
REQUIRED_BARRIER_SCOPE = frozenset({
    "scheduled", "watchdog", "manual", "replay", "render_send", "render_reconcile",
})
ACTIVE_RUN_STATUSES = frozenset({"queued", "in_progress", "waiting", "pending", "requested"})
# GitHub retains these IDs after their workflow files are removed. They must
# still be paused and drained because prior runs may be replayed.
RETIRED_WORKFLOW_IDS = {
    ".github/workflows/tech-drawn-probe.yml": 433239673,
    ".github/workflows/tech-drawn-runner-test.yml": 433019259,
    ".github/workflows/temporary-render-policy-check.yml": 434658326,
}
RELEVANT_WORKFLOWS = frozenset({
    *RETIRED_WORKFLOW_IDS,
    ".github/workflows/daily-hot-news.yml",
    ".github/workflows/daily-instagram-posts.yml",
    ".github/workflows/daily-tech-backup.yml",
    ".github/workflows/daily-tech-files.yml",
    ".github/workflows/daily-tech-history.yml",
    ".github/workflows/daily-youtube-summary.yml",
    ".github/workflows/editorial-highlight.yml",
    ".github/workflows/ig-caption-fix.yml",
    ".github/workflows/manual-youtube-instagram.yml",
    ".github/workflows/recover-tech-origin-oct11.yml",
    ".github/workflows/retry-runner-failures.yml",
    ".github/workflows/run-one-reel.yml",
    ".github/workflows/send-authorized-hot-once.yml",
    ".github/workflows/send-one-reel-pilot.yml",
    ".github/workflows/tech-drawn.yml",
})
REVIEWED_WORKFLOWS = frozenset({
    *RELEVANT_WORKFLOWS,
    ".github/workflows/brand-contract.yml",
    ".github/workflows/cover-receiver-check.yml",
    ".github/workflows/daily-tech-history.yml",
    ".github/workflows/daily-youtube-summary.yml",
    ".github/workflows/hourly-format-lab.yml",
    ".github/workflows/instagram-insights.yml",
    ".github/workflows/prepare-tech-history.yml",
})
RUN_ONE_WORKFLOW = ".github/workflows/run-one-reel.yml"
RECEIVER_ROUTES = frozenset({
    "/api/one-button-hot", "/api/one-reel-pilot/<action_run_id>/<preview_run_id>",
    "/api/scheduled-post", "/api/evening-briefing-reconcile",
    "/api/tech-history", "/api/tech-drawn", "/api/youtube-daily",
    "/api/youtube-instagram", "/api/editorial-highlight",
})
MAX_PLAN_BYTES = 2_000_000
MAX_BARRIER_BYTES = 64_000
TX_PREFIX = "cronisphere-dec23-owner-reconciliation"


class ApplyBlocked(RuntimeError):
    """Stable, safe-to-display stop reason."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _read_json(path: str | Path, limit: int, code: str) -> dict:
    file = Path(path)
    if file.is_symlink() or not file.is_file() or file.stat().st_size > limit:
        raise ApplyBlocked(code)
    try:
        value = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ApplyBlocked(code) from None
    if not isinstance(value, dict):
        raise ApplyBlocked(code)
    return value


def _contains_secret_key(value) -> bool:
    if isinstance(value, dict):
        return any(re.search(r"(?:token|secret|password|authorization|cookie)", str(key), re.I)
                   or _contains_secret_key(child) for key, child in value.items())
    if isinstance(value, list):
        return any(_contains_secret_key(child) for child in value)
    return False


def _sha(value: str, code: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ApplyBlocked(code)
    return value


def validate_reviewed_plan(plan: dict, *, expected_head_oid: str,
                           reviewed_plan_sha256: str, expected_deployed_sha: str) -> dict:
    """Validate exact immutable scope and every reviewed payload byte."""
    expected_head_oid = _sha(expected_head_oid, "expected_head_oid_invalid")
    expected_deployed_sha = _sha(expected_deployed_sha, "expected_deployed_sha_invalid")
    if not isinstance(reviewed_plan_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", reviewed_plan_sha256):
        raise ApplyBlocked("reviewed_plan_digest_invalid")
    if _contains_secret_key(plan):
        raise ApplyBlocked("reviewed_plan_contains_secret_field")
    if (plan.get("history_branch") != HISTORY_BRANCH or plan.get("incident_key") != INCIDENT
            or plan.get("transition") != DISPOSITION or plan.get("disposition") != DISPOSITION
            or plan.get("expected_head_oid") != expected_head_oid
            or plan.get("compatible_deployed_sha") != expected_deployed_sha
            or plan.get("plan_sha256") != reviewed_plan_sha256
            or fence.reviewed_plan_digest(plan) != reviewed_plan_sha256):
        raise ApplyBlocked("reviewed_plan_binding_mismatch")
    if plan.get("blockers") != [] or plan.get("possible_publications") != 0:
        raise ApplyBlocked("reviewed_plan_not_apply_ready")
    changes = plan.get("changes")
    if not isinstance(changes, list) or len(changes) != len(EXPECTED_PATHS):
        raise ApplyBlocked("reviewed_plan_path_set_invalid")
    paths = [change.get("path") for change in changes if isinstance(change, dict)]
    if (len(paths) != len(changes) or any(not isinstance(path, str) for path in paths)
            or len(paths) != len(set(paths)) or set(paths) != set(EXPECTED_PATHS)):
        raise ApplyBlocked("reviewed_plan_path_set_invalid")
    by_path = {change["path"]: change for change in changes}
    decoded = {}
    for name, binding in fence.BINDING.items():
        path = binding["path"].removeprefix("/contents/")
        item = by_path[path]
        if (item.get("before_git_blob_sha1") != binding["git_blob_sha1"]
                or item.get("before_raw_blob_sha256") != binding["raw_blob_sha256"]
                or not isinstance(item.get("content_base64"), str)):
            raise ApplyBlocked("reviewed_plan_before_hash_mismatch")
        try:
            raw = base64.b64decode(item["content_base64"], validate=True)
            record = json.loads(raw)
        except (ValueError, json.JSONDecodeError):
            raise ApplyBlocked("reviewed_plan_payload_invalid") from None
        if (fence.git_blob_sha1(raw) != item.get("after_git_blob_sha1")
                or sha256(raw).hexdigest() != item.get("after_raw_blob_sha256")):
            raise ApplyBlocked("reviewed_plan_after_hash_mismatch")
        decoded[name] = {"git_blob_sha1": item["after_git_blob_sha1"],
                         "raw_blob_sha256": item["after_raw_blob_sha256"], "record": record}
    if not fence.owner_reconciled_bundle(decoded):
        raise ApplyBlocked("reviewed_plan_owner_transition_invalid")
    intent = decoded["intent"]["record"]
    if (intent.get("instagram_reel_media_id") or intent.get("instagram_reel_permalink")
            or intent.get("incident_fence", {}).get("provider_outcome") != "unverified"
            or intent.get("incident_fence", {}).get("latest_possible_provider_send_time") is not None
            or intent.get("incident_fence", {}).get("accounting", {}).get("incident_cap_debit") != 0
            or intent.get("incident_fence", {}).get("accounting", {}).get("incident_spacing_debit") != 0):
        raise ApplyBlocked("reviewed_plan_receipt_or_accounting_mismatch")
    return {"plan": plan, "decoded": decoded, "by_path": by_path,
            "expected_head_oid": expected_head_oid, "expected_deployed_sha": expected_deployed_sha,
            "reviewed_plan_sha256": reviewed_plan_sha256}


def validate_barrier_document(document: dict, *, expected_head_oid: str,
                              expected_deployed_sha: str, reviewed_plan_sha256: str,
                              service_id: str, public_origin: str,
                              require_fresh_observation: bool = True,
                              now: datetime | None = None) -> dict:
    """Validate the operator lease shape; live sources must still verify it."""
    if _contains_secret_key(document):
        raise ApplyBlocked("barrier_evidence_contains_secret_field")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ApplyBlocked("barrier_clock_invalid")
    scope_raw = document.get("scope")
    if not isinstance(scope_raw, list) or any(not isinstance(item, str) for item in scope_raw):
        raise ApplyBlocked("barrier_evidence_scope_invalid") from None
    scope = set(scope_raw)
    service = document.get("service")
    freeze = document.get("dispatch_freeze")
    deployment = document.get("deployment")
    github = document.get("github_reads")
    receiver = document.get("receiver_status")
    workflow_ids = github.get("workflow_ids") if isinstance(github, dict) else None
    workflow_states = github.get("workflow_states") if isinstance(github, dict) else None
    if (document.get("schema") != "dec23-apply-barrier-v2"
            or document.get("repository") != REPOSITORY
            or document.get("history_ref") != HISTORY_BRANCH
            or document.get("expected_history_head") != expected_head_oid
            or document.get("compatible_deployed_sha") != expected_deployed_sha
            or document.get("reviewed_plan_sha256") != reviewed_plan_sha256
            or not isinstance(service, dict) or service.get("id") != service_id
            or service.get("public_origin") != public_origin
            or not isinstance(deployment, dict) or deployment.get("sha") != expected_deployed_sha
            or deployment.get("service_id") != service_id
            or not isinstance(receiver, dict)
            or receiver.get("state") != "held"
            or receiver.get("ingress_hold_enforced") is not True
            or receiver.get("routes") != sorted(RECEIVER_ROUTES)
            or any(receiver.get(field) != 0 for field in (
                "active_requests", "queued_jobs", "active_workers", "armed_retries",
                "queued_replays", "active_replays", "reconcile_jobs"))
            or not isinstance(github, dict)
            or not isinstance(workflow_ids, dict) or set(workflow_ids) != set(REVIEWED_WORKFLOWS)
            or any(workflow_ids.get(path) != identifier
                   for path, identifier in RETIRED_WORKFLOW_IDS.items())
            or any(not isinstance(value, int) or value <= 0 for value in workflow_ids.values())
            or not isinstance(workflow_states, dict) or set(workflow_states) != set(RELEVANT_WORKFLOWS)
            or any(value != "disabled_manually" for value in workflow_states.values())
            or github.get("run_statuses") != sorted(ACTIVE_RUN_STATUSES)
            or github.get("active_run_count") != 0
            or github.get("run_one_reel_prior_state") not in {"active", "disabled_manually"}
            or not isinstance(freeze, dict) or freeze.get("operator_no_dispatch_asserted") is not True
            or not isinstance(document.get("barrier_id"), str)
            or not re.fullmatch(r"[A-Za-z0-9._:-]{8,120}", document["barrier_id"])
            or len(scope_raw) != len(scope)
            or scope != REQUIRED_BARRIER_SCOPE):
        raise ApplyBlocked("barrier_evidence_binding_mismatch")
    try:
        issued = datetime.fromisoformat(document["issued_at"].replace("Z", "+00:00"))
        expires = datetime.fromisoformat(document["expires_at"].replace("Z", "+00:00"))
        freeze_start = datetime.fromisoformat(freeze["started_at"].replace("Z", "+00:00"))
        freeze_end = datetime.fromisoformat(freeze["expires_at"].replace("Z", "+00:00"))
        deployment_verified = datetime.fromisoformat(deployment["verified_at"].replace("Z", "+00:00"))
        deployment_restart = datetime.fromisoformat(deployment["latest_restart_at"].replace("Z", "+00:00"))
        receiver_observed = datetime.fromisoformat(receiver["observed_at"].replace("Z", "+00:00"))
        receiver_held_until = datetime.fromisoformat(receiver["held_until"].replace("Z", "+00:00"))
        gh_stamps = [datetime.fromisoformat(github[key].replace("Z", "+00:00"))
                     for key in ("inventory_at", "workflow_states_at", "runs_at")]
    except (KeyError, AttributeError, TypeError, ValueError):
        raise ApplyBlocked("barrier_evidence_time_invalid") from None
    if (issued.tzinfo is None or expires.tzinfo is None or freeze_start.tzinfo is None
            or freeze_end.tzinfo is None or deployment_verified.tzinfo is None
            or deployment_restart.tzinfo is None or any(stamp.tzinfo is None for stamp in gh_stamps)
            or receiver_observed.tzinfo is None or receiver_held_until.tzinfo is None
            or issued > now or freeze_start > issued or freeze_end < expires
            or require_fresh_observation and (now - deployment_verified).total_seconds() > 15 * 60
            or require_fresh_observation and (now - deployment_restart).total_seconds() > 15 * 60
            or require_fresh_observation and deployment_verified > now
            or deployment_restart > deployment_verified
            or require_fresh_observation and receiver_observed > now
            or require_fresh_observation and (now - receiver_observed).total_seconds() > 60
            or receiver_held_until < expires
            or require_fresh_observation and any(
                stamp > now or (now - stamp).total_seconds() > 60 for stamp in gh_stamps)
            or expires <= now or (now - issued).total_seconds() > 15 * 60
            or expires <= issued or (expires - issued).total_seconds() > 2 * 60 * 60):
        raise ApplyBlocked("barrier_evidence_stale_or_expired")
    return {"barrier_id": document["barrier_id"], "issued_at": issued,
            "expires_at": expires, "scope": sorted(REQUIRED_BARRIER_SCOPE),
            "freeze_start": freeze_start, "freeze_end": freeze_end,
            "receiver_observed_at": receiver_observed,
            "receiver_held_until": receiver_held_until}


def _compare_reviewed_to_fresh(reviewed: dict, fresh: dict) -> None:
    if (fresh.get("plan_sha256") != reviewed["reviewed_plan_sha256"]
            or fence.reviewed_plan_digest(fresh) != reviewed["reviewed_plan_sha256"]
            or fresh.get("compatible_deployed_sha") != reviewed["expected_deployed_sha"]
            or fresh.get("changes") != reviewed["plan"].get("changes")
            or fresh.get("expected_head_oid") != reviewed["expected_head_oid"]):
        raise ApplyBlocked("fresh_plan_differs_from_reviewed_plan")


def _verify_post_apply_policy(bundle: dict) -> dict:
    intent = bundle["intent"]["record"]
    old = {"script": {"date": "2026-12-23", "edition": "after_close", "slot": "news",
                      "delivery_queue_id": INCIDENT, "title": intent["title"],
                      "narration": intent.get("narration", ""),
                      "sources": [{"url": url} for url in intent["editorial_sources"]]},
           "marker": intent["marker"], "caption_digest": intent["caption_digest"],
           "video_sha256": intent["video_sha256"],
           "cover_sha256": intent["rotating_cover"]["cover_sha256"]}
    same = {"script": {"title": fence.DEVELOPMENT_MATCHING["legacy_normalized_story"]["title"],
                       "narration": fence.DEVELOPMENT_MATCHING["legacy_normalized_story"]["narration"],
                       "sources": [{"url": item["url"]}
                                   for item in fence.DEVELOPMENT_MATCHING["queue_source_titles"]]}}
    unrelated = {"script": {"title": "A different company launches a device",
                            "narration": "A new device launch changes its market.",
                            "sources": [{"title": "A new device launch",
                                         "url": "https://example.com/a-different-device"}]}}
    if fence.classify_candidate(old, persisted_incident=intent["incident_fence"])["outcome"] != "exact_incident_blocked":
        raise ApplyBlocked("post_apply_exact_attempt_policy_failed")
    if fence.classify_candidate(same, persisted_incident=intent["incident_fence"])["outcome"] != "same_development_blocked":
        raise ApplyBlocked("post_apply_same_development_policy_failed")
    distinct = fence.classify_candidate(unrelated, persisted_incident=intent["incident_fence"])
    if distinct.get("outcome") != "normal_gates" or distinct.get("incident_spacing_debit") != 0:
        raise ApplyBlocked("post_apply_distinct_candidate_policy_failed")
    return {"exact": "blocked", "same_development": "blocked", "unrelated": "normal_gates",
            "incident_cap_debit": 0, "incident_spacing_debit": 0}


def _verify_readback(readback: dict, *, expected_head_oid: str, transaction_id: str,
                     reviewed: dict, expected_commit_oid: str | None = None) -> dict:
    expected_after = {path: item["after_git_blob_sha1"] for path, item in reviewed["by_path"].items()}
    expected_paths = set(EXPECTED_PATHS)
    if (not isinstance(readback, dict) or readback.get("head_oid") != readback.get("commit_oid")
            or expected_commit_oid is not None and readback.get("commit_oid") != expected_commit_oid
            or readback.get("parent_oids") != [expected_head_oid]
            or readback.get("transaction_id") != transaction_id
            or readback.get("changed_paths") is None
            or len(readback["changed_paths"]) != len(expected_paths)
            or set(readback["changed_paths"]) != expected_paths
            or readback.get("changed_blob_shas") != expected_after):
        raise ApplyBlocked("commit_readback_mismatch")
    snapshot = readback.get("snapshot")
    if (not isinstance(snapshot, dict) or snapshot.get("head") != readback["head_oid"]
            or snapshot.get("absent_paths") != set(fence.ABSENT_PATHS)
            or not fence.owner_reconciled_bundle(snapshot.get("bundle"))):
        raise ApplyBlocked("commit_after_state_unverified")
    actual = snapshot["bundle"]
    if actual != reviewed["decoded"]:
        raise ApplyBlocked("commit_after_hash_mismatch")
    intent = actual["intent"]["record"]
    queue = actual["queue"]["record"]
    cover = actual["cover"]["record"]
    clock = actual["clock"]["record"]
    cover_evidence = intent.get("incident_fence", {}).get("evidence", {})
    published_digest = sha256(json.dumps(cover.get("published"), sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()
    if (intent.get("instagram_reel_media_id") or intent.get("instagram_reel_permalink")
            or queue.get("instagram_reel_media_id") or queue.get("instagram_reel_permalink")
            or cover.get("pending") is not None
            or cover_evidence.get("released_cover_published_sha256") != published_digest
            or clock != fence.owner_clock_record()
            or intent.get("incident_fence", {}).get("possible_publications") != 0
            or intent.get("incident_fence", {}).get("accounting", {}).get("incident_cap_debit") != 0
            or intent.get("incident_fence", {}).get("accounting", {}).get("incident_spacing_debit") != 0):
        raise ApplyBlocked("commit_owner_invariants_failed")
    return {"commit_sha": readback["commit_oid"], "history_head": readback["head_oid"],
            "transaction_id": transaction_id,
            "hashes": {path: item["after_raw_blob_sha256"] for path, item in reviewed["by_path"].items()},
            "policy": _verify_post_apply_policy(actual)}


def apply_reviewed_plan(plan: dict, barrier_document: dict, *, expected_head_oid: str,
                        reviewed_plan_sha256: str, expected_deployed_sha: str,
                        services, now: datetime | None = None) -> dict:
    """Run one reviewed CAS transaction using an injected live or fake source set."""
    reviewed = validate_reviewed_plan(plan, expected_head_oid=expected_head_oid,
                                      reviewed_plan_sha256=reviewed_plan_sha256,
                                      expected_deployed_sha=expected_deployed_sha)
    barrier = validate_barrier_document(barrier_document, expected_head_oid=expected_head_oid,
                                        expected_deployed_sha=expected_deployed_sha,
                                        reviewed_plan_sha256=reviewed_plan_sha256,
                                        service_id=services.service_id,
                                        public_origin=services.public_url, now=now)
    transaction_id = reviewed_plan_sha256

    # An exact prior transaction is a read-only idempotent result. No fresh
    # barrier is needed to report it, and no mutation is repeated.
    current = services.current_head()
    if current != expected_head_oid:
        try:
            prior = services.readback()
            result = _verify_readback(prior, expected_head_oid=expected_head_oid,
                                      transaction_id=transaction_id, reviewed=reviewed)
        except Exception:
            raise ApplyBlocked("history_head_conflict_or_prior_commit_unverified") from None
        return {"state": "already_applied", **result}

    services.verify_deployment(expected_deployed_sha)
    checks = services.verify_barrier(barrier_document, barrier, expected_head_oid,
                                     expected_deployed_sha, now=now)
    if (not isinstance(checks, dict) or checks.get("present_inflight_and_replay_clear") is not True
            or checks.get("control_plane_barrier_verified") is not True):
        raise ApplyBlocked("barrier_source_verification_incomplete")
    snapshot = services.read_snapshot(expected_head_oid)
    if (snapshot.get("head") != expected_head_oid
            or snapshot.get("absent_paths") != set(fence.ABSENT_PATHS)
            or not fence.exact_binding(snapshot.get("bundle"))):
        raise ApplyBlocked("live_history_binding_or_absence_drift")
    fresh = fence.activation_preview(snapshot, apply_checks=checks, consumers_compatible=True,
                                     compatible_deployed_sha=expected_deployed_sha)
    _compare_reviewed_to_fresh(reviewed, fresh)

    # Repeat all source checks and the ref check immediately before CAS.
    services.verify_deployment(expected_deployed_sha)
    checks2 = services.verify_barrier(barrier_document, barrier, expected_head_oid,
                                      expected_deployed_sha, now=now)
    if checks2 != checks or services.current_head() != expected_head_oid:
        raise ApplyBlocked("barrier_or_history_changed_before_commit")

    expected_commit = None
    try:
        response = services.create_commit(expected_head_oid, reviewed["by_path"], transaction_id)
        expected_commit = response.get("commit_oid") if isinstance(response, dict) else None
        if not isinstance(expected_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
            raise ApplyBlocked("commit_response_unknown")
    except Exception:
        # One readback only; there is never an automatic second mutation.
        try:
            result = _verify_readback(services.readback(), expected_head_oid=expected_head_oid,
                                      transaction_id=transaction_id, reviewed=reviewed)
        except Exception:
            raise ApplyBlocked("commit_outcome_unknown_stop_without_retry") from None
        held = services.verify_barrier(barrier_document, barrier, expected_head_oid,
                                       expected_deployed_sha, now=now)
        if (not isinstance(held, dict) or held.get("control_plane_barrier_verified") is not True
                or held.get("present_inflight_and_replay_clear") is not True):
            raise ApplyBlocked("post_commit_barrier_not_held")
        return {"state": "already_applied", **result}
    try:
        result = _verify_readback(services.readback(), expected_head_oid=expected_head_oid,
                                  transaction_id=transaction_id, reviewed=reviewed,
                                  expected_commit_oid=expected_commit)
    except ApplyBlocked:
        raise
    held = services.verify_barrier(barrier_document, barrier, expected_head_oid,
                                   expected_deployed_sha, now=now)
    if (not isinstance(held, dict) or held.get("control_plane_barrier_verified") is not True
            or held.get("present_inflight_and_replay_clear") is not True):
        raise ApplyBlocked("post_commit_barrier_not_held")
    return {"state": "applied", **result}


class GitHubRenderServices:
    """Production read sources and single GraphQL CAS transport."""

    def __init__(self):
        try:
            self.ledger = HistoryLedger()
        except RuntimeError:
            raise ApplyBlocked("approved_history_credential_or_repo_unconfigured") from None
        configured_repo = os.getenv("GITHUB_CONTENT_LOG_REPO") or os.getenv("GITHUB_REPOSITORY", "")
        if configured_repo != REPOSITORY or self.ledger.branch != HISTORY_BRANCH:
            raise ApplyBlocked("fixed_repository_or_history_ref_mismatch")
        public_url = os.getenv("CRONISPHERE_PUBLIC_URL", "").rstrip("/")
        parts = urlsplit(public_url)
        if parts.scheme != "https" or not parts.hostname or parts.path or parts.query or parts.fragment:
            raise ApplyBlocked("render_public_origin_unconfigured")
        self.public_url = public_url
        self.service_id = os.getenv("CRONISPHERE_RENDER_SERVICE_ID", "")
        if not re.fullmatch(r"srv-[A-Za-z0-9]+", self.service_id):
            raise ApplyBlocked("render_service_id_unconfigured")

    def _gh(self, method, path, **kwargs):
        try:
            return self.ledger._request(method, path, **kwargs)
        except Exception:
            raise ApplyBlocked("github_source_unavailable") from None

    def current_head(self):
        response = self._gh("GET", f"/git/ref/heads/{HISTORY_BRANCH}")
        return response.json().get("object", {}).get("sha")

    def verify_deployment(self, expected_sha):
        main = self._gh("GET", f"/git/ref/heads/{MAIN_BRANCH}").json().get("object", {}).get("sha")
        if main != expected_sha:
            raise ApplyBlocked("live_main_commit_mismatch")

    def verify_barrier(self, document, barrier, expected_head_oid, expected_deployed_sha, *, now=None):
        validate_barrier_document(document, expected_head_oid=expected_head_oid,
                                  expected_deployed_sha=expected_deployed_sha,
                                  reviewed_plan_sha256=document.get("reviewed_plan_sha256", ""),
                                  service_id=self.service_id, public_origin=self.public_url,
                                  require_fresh_observation=False,
                                  now=now or datetime.now(timezone.utc))
        self.verify_deployment(expected_deployed_sha)
        workflow_observation = self._verify_actions_quiet()
        url = self.public_url + "/api/one-button-hot/barrier-status"
        try:
            response = requests.get(url, params={"barrier_id": barrier["barrier_id"]},
                                    timeout=(5, 15), allow_redirects=False,
                                    headers={"Accept": "application/json"})
        except requests.RequestException:
            raise ApplyBlocked("receiver_ingress_hold_unverified") from None
        if response.status_code != 200:
            raise ApplyBlocked("receiver_ingress_hold_unverified")
        try:
            record = response.json()
        except ValueError:
            raise ApplyBlocked("receiver_ingress_hold_unverified") from None
        if not isinstance(record, dict):
            raise ApplyBlocked("receiver_ingress_hold_unverified")
        expected_scope = sorted(REQUIRED_BARRIER_SCOPE)
        held_until = record.get("held_until")
        observed_at = record.get("observed_at")
        try:
            held_until_dt = datetime.fromisoformat(held_until.replace("Z", "+00:00"))
            observed_dt = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            raise ApplyBlocked("receiver_ingress_hold_unverified") from None
        current_time = datetime.now(timezone.utc)
        if (record.get("barrier_id") != barrier["barrier_id"] or record.get("state") != "held"
                or record.get("service_id") != self.service_id
                or record.get("history_ref") != HISTORY_BRANCH
                or record.get("history_head") != expected_head_oid
                or record.get("deployment_sha") != expected_deployed_sha
                or record.get("deployment_verified") is not True
                or record.get("reviewed_plan_sha256") != document.get("reviewed_plan_sha256")
                or record.get("scope") != expected_scope
                or record.get("ingress_hold") is not True
                or record.get("ingress_hold_enforced") is not True
                or record.get("ingress_routes") != sorted(RECEIVER_ROUTES)
                or record.get("outside_schedules_paused") is not True
                or held_until_dt.tzinfo is None or observed_dt.tzinfo is None
                or observed_dt < barrier["receiver_observed_at"]
                or observed_dt > current_time or (current_time - observed_dt).total_seconds() > 60
                or held_until_dt <= current_time or held_until_dt < barrier["expires_at"]
                or held_until_dt < barrier["receiver_held_until"]
                or record.get("active_requests") != 0 or record.get("queued_jobs") != 0
                or record.get("active_workers") != 0 or record.get("armed_retries") != 0
                or record.get("queued_replays") != 0 or record.get("active_replays") != 0
                or record.get("reconcile_jobs") != 0
                or record.get("accepted_jobs") != 0 or record.get("publishing_jobs") != 0):
            raise ApplyBlocked("receiver_ingress_hold_unverified")
        try:
            restart_at = datetime.fromisoformat(record["latest_restart_at"].replace("Z", "+00:00"))
            deployment_verified_at = datetime.fromisoformat(
                record["deployment_verified_at"].replace("Z", "+00:00"))
            evidence_restart = datetime.fromisoformat(
                document["deployment"]["latest_restart_at"].replace("Z", "+00:00"))
            evidence_verified = datetime.fromisoformat(
                document["deployment"]["verified_at"].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError):
            raise ApplyBlocked("receiver_ingress_hold_unverified") from None
        if (restart_at.tzinfo is None or deployment_verified_at.tzinfo is None
                or restart_at != evidence_restart or deployment_verified_at != evidence_verified
                or restart_at > deployment_verified_at):
            raise ApplyBlocked("receiver_ingress_hold_unverified")
        actual_ids = workflow_observation["workflow_ids"]
        actual_states = workflow_observation["workflow_states"]
        if (any(document["github_reads"]["workflow_ids"].get(path) != identifier
                for path, identifier in actual_ids.items())
                or actual_states != document["github_reads"]["workflow_states"]
                or workflow_observation["active_runs"] != document["github_reads"]["active_run_count"]
                or workflow_observation["run_statuses"] != document["github_reads"]["run_statuses"]):
            raise ApplyBlocked("barrier_github_evidence_changed")
        return {"present_inflight_and_replay_clear": True, "control_plane_barrier_verified": True,
                "workflow_observation": workflow_observation}

    def _verify_actions_quiet(self):
        workflows = []
        expected_total = None
        for page in range(1, 21):
            response = self._gh("GET", "/actions/workflows", params={"per_page": 100, "page": page})
            try:
                payload = response.json()
            except ValueError:
                raise ApplyBlocked("relevant_workflow_inventory_unavailable") from None
            if not isinstance(payload, dict):
                raise ApplyBlocked("relevant_workflow_inventory_unavailable")
            batch = payload.get("workflows")
            total = payload.get("total_count")
            if not isinstance(batch, list) or not isinstance(total, int) or total < 0:
                raise ApplyBlocked("relevant_workflow_inventory_unavailable")
            if expected_total is None:
                expected_total = total
            elif expected_total != total:
                raise ApplyBlocked("conflicting_workflow_observation")
            workflows.extend(batch)
            if len(workflows) == expected_total:
                break
            if len(workflows) > expected_total or not batch:
                raise ApplyBlocked("relevant_workflow_inventory_unavailable")
        else:
            raise ApplyBlocked("relevant_workflow_inventory_unavailable")
        if len(workflows) != expected_total:
            raise ApplyBlocked("relevant_workflow_inventory_unavailable")
        by_path = {}
        for workflow in workflows:
            path = workflow.get("path")
            if not isinstance(path, str) or path in by_path:
                raise ApplyBlocked("relevant_workflow_inventory_unavailable")
            by_path[path] = workflow
        workflow_ids = [workflow.get("id") for workflow in workflows]
        if (any(not isinstance(identifier, int) or identifier <= 0 for identifier in workflow_ids)
                or len(workflow_ids) != len(set(workflow_ids))):
            raise ApplyBlocked("relevant_workflow_inventory_unavailable")
        if set(by_path) != set(REVIEWED_WORKFLOWS):
            raise ApplyBlocked("unclassified_or_incomplete_workflow_inventory")
        if any(by_path[path]["id"] != identifier
               for path, identifier in RETIRED_WORKFLOW_IDS.items()):
            raise ApplyBlocked("relevant_workflow_identity_changed")
        relevant = [by_path[path] for path in sorted(RELEVANT_WORKFLOWS)]
        for workflow in relevant:
            try:
                detail = self._gh("GET", f"/actions/workflows/{workflow['id']}").json()
            except ValueError:
                raise ApplyBlocked("relevant_workflow_state_unverified") from None
            if not isinstance(detail, dict):
                raise ApplyBlocked("relevant_workflow_state_unverified")
            if detail.get("id") != workflow.get("id") or detail.get("path") != workflow.get("path"):
                raise ApplyBlocked("relevant_workflow_identity_changed")
            expected_state = "disabled_manually"
            if detail.get("state") != expected_state:
                raise ApplyBlocked("relevant_workflow_pause_not_verified")
        runs_seen = set()
        for workflow in relevant:
            for status in sorted(ACTIVE_RUN_STATUSES):
                expected_runs = None
                runs_received = 0
                for page in range(1, 21):
                    response = self._gh("GET", f"/actions/workflows/{workflow['id']}/runs", params={
                        "status": status,
                        "per_page": 100, "page": page})
                    try:
                        payload = response.json()
                    except ValueError:
                        raise ApplyBlocked("relevant_actions_activity_unverified") from None
                    if not isinstance(payload, dict):
                        raise ApplyBlocked("relevant_actions_activity_unverified")
                    batch = payload.get("workflow_runs")
                    total = payload.get("total_count")
                    if not isinstance(batch, list) or not isinstance(total, int) or total < 0:
                        raise ApplyBlocked("relevant_actions_activity_unverified")
                    if expected_runs is None:
                        expected_runs = total
                    elif expected_runs != total:
                        raise ApplyBlocked("conflicting_actions_observation")
                    for run in batch:
                        if (run.get("workflow_id") != workflow["id"]
                                or run.get("status") != status or not run.get("id")):
                            raise ApplyBlocked("conflicting_actions_observation")
                        runs_seen.add((workflow["id"], run["id"], status))
                    runs_received += len(batch)
                    if runs_received == expected_runs:
                        break
                    if runs_received > expected_runs or not batch:
                        raise ApplyBlocked("relevant_actions_activity_unverified")
                else:
                    raise ApplyBlocked("relevant_actions_activity_unverified")
                if runs_received != expected_runs:
                    raise ApplyBlocked("relevant_actions_activity_unverified")
        if runs_seen:
            raise ApplyBlocked("relevant_workflow_activity_present")
        return {"workflow_ids": {path: by_path[path]["id"] for path in sorted(RELEVANT_WORKFLOWS)},
                "workflow_states": {path: "disabled_manually" for path in sorted(RELEVANT_WORKFLOWS)},
                "run_statuses": sorted(ACTIVE_RUN_STATUSES), "active_runs": 0}

    def read_snapshot(self, expected_head_oid):
        if self.current_head() != expected_head_oid:
            raise ApplyBlocked("history_head_changed")
        bundle = {}
        for name, binding in fence.BINDING.items():
            response = self._gh("GET", binding["path"], params={"ref": expected_head_oid})
            try:
                # GitHub's Contents API wraps Base64 in newline-separated lines.
                encoded = response.json()["content"].replace("\n", "").replace("\r", "")
                raw = base64.b64decode(encoded, validate=True)
                record = json.loads(raw)
            except (AttributeError, ValueError, KeyError, TypeError):
                raise ApplyBlocked("live_history_blob_unreadable") from None
            blob_sha = response.json().get("sha")
            if fence.git_blob_sha1(raw) != blob_sha:
                raise ApplyBlocked("live_history_blob_sha_mismatch")
            bundle[name] = {"git_blob_sha1": blob_sha, "raw_blob_sha256": sha256(raw).hexdigest(),
                            "record": record}
        absent = set()
        for path in fence.ABSENT_PATHS:
            response = self._gh("GET", "/contents/" + path, allowed=(200, 404),
                                params={"ref": expected_head_oid})
            if response.status_code != 404:
                raise ApplyBlocked("live_marker_or_claims_already_exist")
            absent.add(path)
        if self.current_head() != expected_head_oid:
            raise ApplyBlocked("history_head_changed_during_snapshot")
        return {"head": expected_head_oid, "bundle": bundle, "absent_paths": absent}

    def create_commit(self, expected_head_oid, by_path, transaction_id):
        if (not re.fullmatch(r"[0-9a-f]{40}", expected_head_oid)
                or not re.fullmatch(r"[0-9a-f]{64}", transaction_id)
                or not isinstance(by_path, dict) or set(by_path) != set(EXPECTED_PATHS)):
            raise ApplyBlocked("commit_input_scope_invalid")
        additions = []
        for path in EXPECTED_PATHS:
            item = by_path[path]
            encoded = item.get("content_base64")
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError):
                raise ApplyBlocked("commit_input_payload_invalid") from None
            if (fence.git_blob_sha1(raw) != item.get("after_git_blob_sha1")
                    or sha256(raw).hexdigest() != item.get("after_raw_blob_sha256")):
                raise ApplyBlocked("commit_input_payload_hash_mismatch")
            additions.append({"path": path, "contents": encoded})
        marker = f"{TX_PREFIX}:{transaction_id}"
        query = """mutation($input: CreateCommitOnBranchInput!) {
          createCommitOnBranch(input: $input) { commit { oid } }
        }"""
        variables = {"input": {"branch": {"repositoryNameWithOwner": REPOSITORY,
                                            "branchName": HISTORY_BRANCH},
                               "expectedHeadOid": expected_head_oid,
                               "message": {"headline": "Apply reviewed Dec 23 owner reconciliation",
                                           "body": marker},
                               "fileChanges": {"additions": additions}}}
        try:
            response = requests.post("https://api.github.com/graphql", headers=self.ledger.headers,
                                     json={"query": query, "variables": variables}, timeout=(5, 30))
        except requests.RequestException:
            raise ApplyBlocked("commit_response_unknown") from None
        if response.status_code != 200:
            raise ApplyBlocked("commit_response_unknown")
        try:
            payload = response.json()
            oid = payload["data"]["createCommitOnBranch"]["commit"]["oid"]
        except (ValueError, KeyError, TypeError):
            raise ApplyBlocked("commit_response_unknown") from None
        if payload.get("errors") or not re.fullmatch(r"[0-9a-f]{40}", str(oid)):
            raise ApplyBlocked("commit_response_unknown")
        return {"commit_oid": oid}

    def readback(self):
        head = self.current_head()
        commit = self._gh("GET", f"/git/commits/{head}").json()
        parents = [item.get("sha") for item in commit.get("parents", [])]
        parent = parents[0] if parents else "0" * 40
        compare = self._gh("GET", f"/compare/{parent}...{head}").json()
        files = compare.get("files", [])
        snapshot = self.read_snapshot(head)
        changed_paths = [item.get("filename") for item in files]
        changed_blob_shas = {item.get("filename"): item.get("sha") for item in files}
        marker = re.search(rf"{re.escape(TX_PREFIX)}:([0-9a-f]{{64}})", commit.get("message", ""))
        return {"head_oid": head, "commit_oid": head, "parent_oids": parents,
                "transaction_id": marker.group(1) if marker else None,
                "changed_paths": changed_paths, "changed_blob_shas": changed_blob_shas,
                "snapshot": snapshot}


def run_files(reviewed_plan_path: str, barrier_path: str, *, expected_head_oid: str,
              reviewed_plan_sha256: str, expected_deployed_sha: str, apply: bool,
              services=None) -> dict:
    plan = _read_json(reviewed_plan_path, MAX_PLAN_BYTES, "reviewed_plan_file_invalid")
    barrier = _read_json(barrier_path, MAX_BARRIER_BYTES, "barrier_evidence_file_invalid")
    validate_reviewed_plan(plan, expected_head_oid=expected_head_oid,
                           reviewed_plan_sha256=reviewed_plan_sha256,
                           expected_deployed_sha=expected_deployed_sha)
    if not apply:
        return {"state": "not_applied", "reason": "explicit_apply_required",
                "history_ref": HISTORY_BRANCH, "incident": INCIDENT,
                "reviewed_plan_sha256": reviewed_plan_sha256}
    services = services or GitHubRenderServices()
    return apply_reviewed_plan(plan, barrier, expected_head_oid=expected_head_oid,
                               reviewed_plan_sha256=reviewed_plan_sha256,
                               expected_deployed_sha=expected_deployed_sha, services=services)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed-plan", required=True)
    parser.add_argument("--expected-head-oid", required=True)
    parser.add_argument("--reviewed-plan-sha256", required=True)
    parser.add_argument("--expected-deployed-sha", required=True)
    parser.add_argument("--barrier-evidence", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = run_files(args.reviewed_plan, args.barrier_evidence,
                           expected_head_oid=args.expected_head_oid,
                           reviewed_plan_sha256=args.reviewed_plan_sha256,
                           expected_deployed_sha=args.expected_deployed_sha,
                           apply=args.apply)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["state"] in {"not_applied", "applied", "already_applied"} else 2
    except ApplyBlocked as exc:
        print(json.dumps({"state": "blocked", "blocker": exc.code}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

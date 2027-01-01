"""Durable Fresh Hot send authorizations; legacy daily records remain immutable."""
import base64
from datetime import date, datetime
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import json
import os
import re

from tools import manual_reel, one_reel_pilot, story_claims
from tools.publishing_window import TZ

DIRECTORY = "/contents/fresh-hot-sends"
LEGACY_DAY = "2026-12-24"
LEGACY_PATH = f"/contents/hot-news/{LEGACY_DAY}.json"
ROUTE = "fresh-hot-v2"


_RUN = ContextVar("fresh_hot_run", default=None)


def active_run():
    run = _RUN.get()
    if run is None:
        from flask import g, has_request_context
        if has_request_context():
            run = getattr(g, "fresh_hot_run_id", None)
    return run


@contextmanager
def run_scope(run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]+", run_id):
        raise manual_reel.Held("fresh_hot_run_unverified")
    token = _RUN.set(run_id)
    try:
        yield
    finally:
        _RUN.reset(token)


def scoped_submit(function):
    @wraps(function)
    def wrapped(folder, manifest, token, run_id, *, caller_check, fresh_hot=False):
        if not fresh_hot:
            return function(folder, manifest, token, run_id, caller_check=caller_check)
        with run_scope(run_id):
            return function(folder, manifest, token, run_id, caller_check=caller_check, fresh_hot=True)
    return wrapped


def episode_key(day):
    run = active_run()
    return f"{day}-hot-{run}" if run else f"{day}-hot"


def history_tree(store, head):
    commit = store._request("GET", f"/git/commits/{head}").json()
    tree_sha = commit.get("tree", {}).get("sha", "")
    if commit.get("sha") != head or not re.fullmatch(r"[0-9a-f]{40}", tree_sha):
        raise manual_reel.Held("fresh_hot_history_inventory_incomplete")
    tree = store._request("GET", f"/git/trees/{tree_sha}", params={"recursive": "1"}).json()
    if tree.get("truncated") is not False or not isinstance(tree.get("tree"), list):
        raise manual_reel.Held("fresh_hot_history_inventory_incomplete")
    return tree


def day_for(at):
    return at.astimezone(TZ).date().isoformat()


def require_live(at, day=None):
    if day is not None and day != day_for(at):
        raise manual_reel.Held("fresh_hot_editorial_day_changed")


def _date(value):
    return isinstance(value, str) and date.fromisoformat(value).isoformat() == value


class DailySend(story_claims.GitHubClaims):
    @staticmethod
    def path(day):
        if not _date(day):
            raise ValueError("Invalid Fresh Hot editorial date")
        return f"{DIRECTORY}/{day}.json"

    def _required(self, path, head):
        value, blob = self._read_blob(path, head)
        if not isinstance(value, dict) or not blob:
            raise manual_reel.Held("fresh_hot_history_unverified")
        return value

    def _days(self, directory, head, *, optional=False):
        response = self._request("GET", directory, allowed=(200, 404), params={"ref": head})
        if response.status_code == 404 and optional:
            return set()
        rows = response.json()
        if (response.status_code != 200 or not isinstance(rows, list) or len(rows) >= 1000
                or any(row.get("type") != "file" or not isinstance(row.get("name"), str)
                       or not row["name"].endswith(".json") or not _date(row["name"][:-5])
                       for row in rows)):
            raise manual_reel.Held("fresh_hot_history_unverified")
        days = {row["name"][:-5] for row in rows}
        if len(days) != len(rows):
            raise manual_reel.Held("fresh_hot_history_unverified")
        return days

    @staticmethod
    def _valid_marker(row, day):
        try:
            return (row["date"] == day and row["slot"] == "hot" and row["route"] == ROUTE
                    and row["state"] == "accepted_no_retry"
                    and isinstance(row["run_id"], str) and row["run_id"].isdigit()
                    and re.fullmatch(r"[0-9a-f]{64}", row["manifest_sha256"])
                    and (accepted := datetime.fromisoformat(row["accepted_at"])).tzinfo is not None
                    and day_for(accepted) == day)
        except (KeyError, TypeError, ValueError):
            return False

    def check(self, day, *, owned=None, intent=None):
        """Validate history before accepting a missing scope. Recheck an exact owner after reserve."""
        try:
            self._check(day, owned=owned, intent=intent)
        except manual_reel.Held:
            raise
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
            raise manual_reel.Held("fresh_hot_history_unverified") from None

    def _check(self, day, *, owned, intent):
        head = self._request("GET", f"/git/ref/heads/{self.branch}").json()["object"]["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", head):
            raise manual_reel.Held("fresh_hot_history_unverified")
        claims = self._legacy(head)
        if day == LEGACY_DAY:
            raise manual_reel.Held("fresh_hot_day_already_consumed")
        if day < LEGACY_DAY:
            raise manual_reel.Held("fresh_hot_editorial_day_changed")
        scoped_days = self._days(DIRECTORY, head, optional=True)
        hot_days = self._days("/contents/hot-news", head)
        if LEGACY_DAY not in hot_days:
            raise manual_reel.Held("fresh_hot_history_unverified")
        for stamp in sorted(scoped_days | hot_days | {day}):
            if stamp == LEGACY_DAY and stamp not in scoped_days:
                continue
            marker, marker_sha = self._read_blob(self.path(stamp), head)
            row, row_sha = self._read_blob(f"/contents/hot-news/{stamp}.json", head)
            # Directory listings and file reads are bound to the same commit.
            if ((stamp in scoped_days) != bool(marker_sha) or (stamp in hot_days) != bool(row_sha)
                    or marker_sha and not self._valid_marker(marker, stamp)
                    or row_sha and (not isinstance(row, dict) or row.get("date") != stamp
                                    or row.get("state") not in {"deferred", "publishing", "published"})):
                raise manual_reel.Held("fresh_hot_history_unverified")
            if stamp == day:
                if owned is None and (marker_sha or row_sha):
                    raise manual_reel.Held("fresh_hot_day_already_consumed")
                if owned is not None and (marker != owned or row != intent):
                    raise manual_reel.Held("fresh_hot_reservation_or_intent_changed")
            elif stamp > day or row and row.get("state") != "published" or (
                    row and row.get("fresh_hot_manifest_sha256") and not marker) or marker and (
                    not row or not row.get("instagram_reel_media_id")
                    or row.get("one_button_run_id") != marker["run_id"]
                    or row.get("fresh_hot_manifest_sha256") != marker["manifest_sha256"]):
                raise manual_reel.Held("fresh_hot_prior_attempt_unresolved")
            if row and row.get("state") == "published" and not row.get("instagram_reel_media_id"):
                raise manual_reel.Held("fresh_hot_history_unverified")
        own_claim = intent.get("story_claim") if intent is not None else None
        if own_claim is not None:
            claim = claims.get(own_claim)
            if (not claim or claim["day"] != day or claim["slot"] != "hot" or claim["state"] != "sending"
                    or claim.get("artifact") != intent.get("story_artifact")):
                raise manual_reel.Held("fresh_hot_claim_changed")
            story_claims.require_unique_claim(claims, own_claim, claim["story"])
        if any(row["day"] == day and row["slot"] == "hot" and key != own_claim
               for key, row in claims.items()):
            raise manual_reel.Held("fresh_hot_same_day_claim_exists")
        if any(LEGACY_DAY < row["day"] < day and row["slot"] == "hot"
               and row["state"] == "sending" for row in claims.values()):
            raise manual_reel.Held("fresh_hot_prior_attempt_unresolved")

    def _legacy(self, head):
        legacy = self._required(LEGACY_PATH, head)
        pilot = self._required(one_reel_pilot.STATE_PATH, head)
        claims = story_claims.checked_rows(self._required(story_claims.PATH, head))
        legacy_claim = claims.get(legacy.get("story_claim"), {})
        if (pilot.get("state") != "accepted_no_retry" or pilot.get("date") != LEGACY_DAY
                or pilot.get("slot") != "hot" or pilot.get("route") != "fresh-hot-v1"
                or not isinstance(pilot.get("run_id"), str) or not pilot["run_id"].isdigit()
                or pilot.get("run_id") != pilot.get("action_run_id")
                or not re.fullmatch(r"[0-9a-f]{64}", pilot.get("manifest_sha256", ""))
                or (accepted := datetime.fromisoformat(pilot["accepted_at"])).tzinfo is None
                or day_for(accepted) != LEGACY_DAY
                or legacy.get("date") != LEGACY_DAY or legacy.get("state") != "published"
                or legacy.get("one_button_run_id") != pilot["run_id"]
                or not legacy.get("instagram_reel_media_id")
                or legacy_claim.get("day") != LEGACY_DAY or legacy_claim.get("slot") != "hot"
                or legacy_claim.get("state") != "published"
                or legacy_claim.get("media_id") != legacy["instagram_reel_media_id"]
                or not legacy.get("story_artifact") or legacy_claim.get("artifact") != legacy["story_artifact"]):
            raise manual_reel.Held("fresh_hot_legacy_receipt_unverified")
        return claims

    def reserve(self, day, run_id, manifest_sha256, at):
        require_live(at, day)
        self.check(day)
        row = {"date": day, "slot": "hot", "route": ROUTE, "run_id": run_id,
               "manifest_sha256": manifest_sha256, "state": "accepted_no_retry",
               "accepted_at": at.isoformat()}
        if not self._valid_marker(row, day):
            raise manual_reel.Held("fresh_hot_reservation_invalid")
        try:
            response = self._request("PUT", self.path(day), allowed=(201, 409, 422), json={
                "branch": self.branch, "message": f"Reserve Fresh Hot send for {day}",
                "content": base64.b64encode(json.dumps(row).encode()).decode(),
            })
        except (RuntimeError, ValueError):
            raise manual_reel.Held("fresh_hot_reservation_outcome_unknown") from None
        if response.status_code != 201:
            raise manual_reel.Held("fresh_hot_day_already_consumed")
        self.check(day, owned=row)
        return row


def unreached_attempt(marker, receipt, claims):
    """True when a run reserved a send but never reached the provider.

    evening_publish.publish moves a story claim from reserved to sending through
    story_claims.begin_send immediately before instagram_graph.publish_reel. A run
    that reserved its marker and left no receipt, with no claim for that day and
    slot in sending or published, therefore never authorised a provider call.
    """
    if not marker or receipt:
        return False
    day, slot = marker.get("date"), marker.get("slot")
    return not any(row.get("day") == day and row.get("slot") == slot
                   and row.get("state") in {"sending", "published"}
                   for row in (claims or {}).values())


def proven_not_published(marker, receipt, claims):
    """A QA no-send receipt is spent only after its exact claim was retired."""
    if not isinstance(marker, dict) or not isinstance(receipt, dict):
        return False
    key = receipt.get("story_claim")
    claim = (claims or {}).get(key, {})
    return (receipt.get("state") == "not_published" and bool(receipt.get("qa_reason"))
            and receipt.get("date") == marker.get("date")
            and receipt.get("one_button_run_id") == marker.get("run_id")
            and receipt.get("fresh_hot_manifest_sha256") == marker.get("manifest_sha256")
            and claim.get("state") == "retired" and claim.get("day") == receipt.get("date")
            and claim.get("slot") == "hot" and claim.get("artifact") == receipt.get("story_artifact")
            and claim.get("no_send_reason") == receipt.get("qa_reason"))


class RunSend(DailySend):
    """Create once per authenticated run; successful runs do not consume a day."""

    def __init__(self, token):
        super().__init__(token)
        self.run_id = active_run()
        if not self.run_id:
            raise manual_reel.Held("fresh_hot_run_unverified")

    def path(self, day):
        if not _date(day):
            raise ValueError("Invalid Fresh Hot editorial date")
        return f"/contents/fresh-hot-run-sends/{self.run_id}.json"

    @staticmethod
    def receipt_path(run_id):
        if not isinstance(run_id, str) or not run_id.isdigit():
            raise ValueError("Invalid Fresh Hot run")
        return f"/contents/fresh-hot-run-receipts/{run_id}.json"

    def _check(self, day, *, owned, intent):
        head = self._request("GET", f"/git/ref/heads/{self.branch}").json()["object"]["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", head):
            raise manual_reel.Held("fresh_hot_history_unverified")
        claims = self._legacy(head)
        if self._required(one_reel_pilot.STATE_PATH, head)["run_id"] == self.run_id:
            raise manual_reel.Held("fresh_hot_run_already_consumed")
        # A complete pinned tree avoids the Contents API's 1,000-file limit.
        tree = history_tree(self, head)
        paths = {"/contents/" + row["path"] for row in tree["tree"] if row.get("type") == "blob"}
        if len(paths) != sum(row.get("type") == "blob" for row in tree["tree"]):
            raise manual_reel.Held("fresh_hot_history_inventory_incomplete")
        markers = {}
        receipts = {}
        for path in sorted(paths):
            if path.startswith("/contents/fresh-hot-run-sends/"):
                run = path.rsplit("/", 1)[1].removesuffix(".json")
                marker = self._required(path, head)
                if (not run.isdigit() or marker.get("run_id") != run
                        or not self._valid_marker(marker, marker.get("date"))):
                    raise manual_reel.Held("fresh_hot_history_unverified")
                markers[run] = marker
            elif path.startswith("/contents/fresh-hot-run-receipts/"):
                run = path.rsplit("/", 1)[1].removesuffix(".json")
                receipts[run] = self._required(path, head)
            elif path.startswith((DIRECTORY + "/", "/contents/hot-news/")):
                # Earlier daily scopes cannot be discarded to admit another send.
                stamp = path.rsplit("/", 1)[1].removesuffix(".json")
                if not _date(stamp):
                    raise manual_reel.Held("fresh_hot_history_unverified")
                row = self._required(f"/contents/hot-news/{stamp}.json", head)
                if row.get("state") != "published" or not row.get("instagram_reel_media_id"):
                    raise manual_reel.Held("fresh_hot_prior_attempt_unresolved")
                if path.startswith(DIRECTORY + "/"):
                    marker = self._required(path, head)
                    if (not self._valid_marker(marker, stamp) or row.get("one_button_run_id") != marker["run_id"]
                            or row.get("fresh_hot_manifest_sha256") != marker["manifest_sha256"]):
                        raise manual_reel.Held("fresh_hot_history_unverified")
        for run in markers.keys() | receipts.keys() | {self.run_id}:
            marker, row = markers.get(run), receipts.get(run)
            if run == self.run_id:
                if owned is None and (marker is not None or row is not None):
                    raise manual_reel.Held("fresh_hot_run_already_consumed")
                if owned is not None and (marker != owned or row != intent):
                    raise manual_reel.Held("fresh_hot_reservation_or_intent_changed")
            elif unreached_attempt(marker, row, claims):
                # The run reserved its send and then stopped before the provider
                # was authorised. Nothing can have been sent, so it is spent
                # rather than unresolved and must not block the next run.
                continue
            elif proven_not_published(marker, row, claims):
                continue
            elif (not marker or not row or row.get("state") != "published"
                  or not row.get("instagram_reel_media_id") or row.get("one_button_run_id") != run
                  or row.get("date") != marker["date"]
                  or row.get("fresh_hot_manifest_sha256") != marker["manifest_sha256"]):
                raise manual_reel.Held("fresh_hot_prior_attempt_unresolved")
            if run != self.run_id and row:
                claim = claims.get(row.get("story_claim"), {})
                within_claim_history = (date.fromisoformat(day) - date.fromisoformat(row["date"])).days <= story_claims.HISTORY_DAYS
                if (claim or within_claim_history) and (claim.get("state") != "published" or claim.get("media_id") != row["instagram_reel_media_id"]
                        or not row.get("story_artifact") or claim.get("artifact") != row["story_artifact"]
                        or claim.get("day") != row["date"] or claim.get("slot") != "hot"):
                    raise manual_reel.Held("fresh_hot_prior_receipt_claim_unverified")
        own_claim = intent.get("story_claim") if intent else None
        if own_claim:
            claim = claims.get(own_claim, {})
            if (claim.get("state") != "sending" or claim.get("day") != day or claim.get("slot") != "hot"
                    or claim.get("artifact") != intent.get("story_artifact")):
                raise manual_reel.Held("fresh_hot_claim_changed")
            story_claims.require_unique_claim(claims, own_claim, claim["story"])
        if any(key != own_claim and row["state"] == "sending" for key, row in claims.items()):
            raise manual_reel.Held("fresh_hot_prior_attempt_unresolved")

    def reserve(self, day, run_id, manifest_sha256, at):
        if run_id != self.run_id:
            raise manual_reel.Held("fresh_hot_run_unverified")
        try:
            return super().reserve(day, run_id, manifest_sha256, at)
        except manual_reel.Held as exc:
            if exc.reason == "fresh_hot_day_already_consumed":
                raise manual_reel.Held("fresh_hot_run_already_consumed") from None
            raise


def clock_record_unreached(token, record):
    """True when a reserved publication clock belongs to an attempt that never reached the provider.

    The clock reservation is written before the publish intent and the claim moves to
    sending only at the provider checkpoint, so a reserved clock whose run has a marker,
    no receipt and no sending or published claim can be released safely.
    """
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})-hot-(\d+)", str(record.get("key") or ""))
    if record.get("state") != "reserved" or not match or not os.getenv("GITHUB_CONTENT_LOG_REPO"):
        return False
    run = match.group(2)
    try:
        store = story_claims.GitHubClaims(token)
        head = store._request("GET", f"/git/ref/heads/{store.branch}").json()["object"]["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", head):
            return False
        marker, marker_sha = store._read_blob(f"/contents/fresh-hot-run-sends/{run}.json", head)
        if not marker_sha or not isinstance(marker, dict) or marker.get("run_id") != run:
            return False
        receipt, receipt_sha = store._read_blob(RunSend.receipt_path(run), head)
        document, _ = store._read_blob(story_claims.PATH, head)
        claims = story_claims.checked_rows(document) if document else {}
    except Exception:
        return False
    return (DailySend._valid_marker(marker, marker.get("date"))
            and (proven_not_published(marker, receipt, claims) if receipt_sha else
                 unreached_attempt(marker, None, claims)))


def recent_run_receipts(token, day):
    """Read previous successful runs for music, painting and editorial rotation."""
    store = story_claims.GitHubClaims(token)
    head = store._request("GET", f"/git/ref/heads/{store.branch}").json()["object"]["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise manual_reel.Held("fresh_hot_history_unverified")
    tree = history_tree(store, head)
    receipts = []
    for entry in tree["tree"]:
        if entry.get("type") != "blob" or not entry["path"].startswith("fresh-hot-run-receipts/"):
            continue
        row, sha = store._read_blob("/contents/" + entry["path"], head)
        if not sha or not isinstance(row, dict) or not _date(row.get("date")):
            raise manual_reel.Held("fresh_hot_history_unverified")
        if row.get("state") == "published":
            if not row.get("instagram_reel_media_id"):
                raise manual_reel.Held("fresh_hot_history_unverified")
            if 0 <= (date.fromisoformat(day) - date.fromisoformat(row["date"])).days <= 7:
                receipts.append(row)
    return receipts

"""One atomic publication clock for all reel lanes, on the existing state branch."""
import base64
from datetime import datetime, timedelta
import json
from pathlib import Path

from tools.publishing_window import TZ
from tools.tech_history_state import HistoryLedger

CONFIG = Path(__file__).resolve().parents[1] / "editorial/reel_schedule.json"
PATH = "/contents/reel-pacing/current.json"


class PublicationClock(HistoryLedger):
    def read(self):
        response = self._request("GET", PATH, allowed=(200, 404), params={"ref": self.branch})
        if response.status_code == 404:
            return None, None
        file = response.json()
        record = json.loads(base64.b64decode(file["content"]))
        if (record.get("state") not in {"reserved", "published"} or not record.get("key")
                or datetime.fromisoformat(record["not_before"]).tzinfo is None):
            raise ValueError("Invalid shared publication clock; cannot safely space posts")
        return record, file["sha"]

    def write(self, record, sha):
        self._ensure_branch()
        body = {"message": "Space reel publication: " + record["key"], "branch": self.branch,
                "content": base64.b64encode(json.dumps(record).encode()).decode()}
        if sha:
            body["sha"] = sha
        response = self._request("PUT", PATH, allowed=(200, 201, 409, 422), json=body)
        return response.status_code in (200, 201)


def gap():
    return timedelta(minutes=json.loads(CONFIG.read_text())["minimum_publish_gap_minutes"])


def ready_at(token, *, now=None, key=None, reserve=False, candidate=None):
    """Return the next available time, or atomically reserve an available slot.

    A reservation spans the publish attempt plus the gap. A confirmed receipt
    resets it to the configured gap after publication. Unknown outcomes retain
    the reservation; the existing per-episode ledger still reconciles duplicates.
    """
    if reserve:
        from tools.dec23_unknown_fence import require_preflight

        require_preflight(token, candidate=candidate)
    return _ready_at(token, now=now, key=key, reserve=reserve)


def fresh_hot_ready_at(token, *, now, day, candidate, manifest_sha256=None):
    """Use the ordinary CAS with Fresh Hot's incident policy and no post gap."""
    import re
    from tools.evening_publish import require_incident_preflight

    if day != now.astimezone(TZ).date().isoformat() or (manifest_sha256 is not None
            and not re.fullmatch(r"[0-9a-f]{64}", manifest_sha256)):
        raise ValueError("Invalid Fresh Hot publication clock owner")
    require_incident_preflight(token, candidate, fresh_hot=True)
    from tools.fresh_hot_send import episode_key
    return _ready_at(token, now=now, key=episode_key(day), reserve=manifest_sha256 is not None,
                     fresh_owner=manifest_sha256, strict=True, candidate=candidate, honor_published_gap=False)


def _clock_record_unreached(token, record):
    """Ask Fresh Hot whether a reserved clock belongs to an attempt that never sent."""
    from tools.fresh_hot_send import clock_record_unreached

    return clock_record_unreached(token, record)


def _ready_at(token, *, now, key, reserve, fresh_owner=None, strict=False, candidate=None, honor_published_gap=True):
    now = now or datetime.now(TZ)
    clock = PublicationClock(token)
    for _ in range(3):
        record, sha = clock.read()
        if strict and (not record or not sha):
            raise RuntimeError("Shared publication clock unavailable")
        own_reservation = record and record["state"] == "reserved" and record["key"] == key
        if strict and own_reservation:
            raise RuntimeError("Fresh Hot clock reservation already exists")
        unreached = bool(record and strict and record["state"] == "reserved" and not own_reservation
                         and _clock_record_unreached(token, record))
        if strict and record and record["state"] == "reserved" and not unreached:
            from tools.dec23_unknown_fence import permits_fresh_clock_release

            if not permits_fresh_clock_release(token, record, sha, candidate):
                raise RuntimeError("Another publication outcome is unresolved")
        if (record and not own_reservation and (honor_published_gap or record["state"] != "published")
                and datetime.fromisoformat(record["not_before"]) > now and not unreached):
            return datetime.fromisoformat(record["not_before"])
        if not reserve or own_reservation:
            return None
        if not key:
            raise ValueError("A publication reservation needs an episode identity")
        reservation = {"key": key, "state": "reserved", "reserved_at": now.isoformat(),
                       "not_before": (now + gap() + timedelta(minutes=20)).isoformat()}
        if fresh_owner is not None:
            reservation["fresh_hot_manifest_sha256"] = fresh_owner
        if clock.write(reservation, sha):
            return None
        # A competing lane won the compare-and-swap. Re-read its clock and queue.
    raise RuntimeError("Publication clock changed repeatedly; no publication attempted")


def confirm(token, key, media_id, *, now=None, fresh_owner=None):
    now = now or datetime.now(TZ)
    clock = PublicationClock(token)
    record, sha = clock.read()
    if not record or record["key"] != key:
        raise RuntimeError("Published receipt saved, but shared publication reservation changed")
    if fresh_owner is not None:
        if (record.get("fresh_hot_manifest_sha256") != fresh_owner
                or record["state"] not in {"reserved", "published"}):
            raise RuntimeError("Fresh Hot publication clock owner changed")
        if record["state"] == "published":
            if record.get("instagram_reel_media_id") == media_id:
                return
            raise RuntimeError("Fresh Hot publication clock has a different receipt")
    owner = {"fresh_hot_manifest_sha256": fresh_owner} if fresh_owner is not None else {}
    if not clock.write({"key": key, "state": "published", "published_at": now.isoformat(),
                        "instagram_reel_media_id": media_id,
                        "not_before": (now + gap()).isoformat(), **owner}, sha):
        raise RuntimeError("Published receipt saved; retain conservative publication spacing")


def reserve_forced(token, key, *, now=None, candidate=None):
    """Reserve for an approved forced News without inheriting the last post's gap."""
    from tools.dec23_unknown_fence import require_preflight

    require_preflight(token, candidate=candidate)
    now = now or datetime.now(TZ)
    clock = PublicationClock(token)
    for _ in range(2):
        previous, sha = clock.read()
        if previous and previous["state"] == "reserved":
            if previous["key"] == key:
                return {"previous": previous, "reservation": previous}
            if datetime.fromisoformat(previous["reserved_at"]) > now - timedelta(minutes=30):
                raise RuntimeError("Another episode is publishing; forced delivery waits")
        reservation = {"key": key, "state": "reserved", "reserved_at": now.isoformat(),
                       "not_before": (now + gap() + timedelta(minutes=20)).isoformat()}
        if clock.write(reservation, sha):
            return {"previous": previous, "reservation": reservation}
    raise RuntimeError("Publication clock changed repeatedly; forced delivery waits")


def require_reservation(token, key, *, now=None, fresh_owner=None):
    current, _ = PublicationClock(token).read()
    now = now or datetime.now(TZ)
    if (not current or current["state"] != "reserved" or current["key"] != key
            or (fresh_owner is not None and current.get("fresh_hot_manifest_sha256") != fresh_owner)
            or datetime.fromisoformat(current["not_before"]) <= now):
        raise RuntimeError("This Reel no longer owns the publication clock")

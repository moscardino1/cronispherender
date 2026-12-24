"""Durable deferred episodes on the existing, non-deployed history branch.

Only JSON editorial/source data is kept in Git. Media uses the existing bounded
one-day Actions checkpoints; if expired, the same saved episode is rendered again.
Queue entries are acknowledged only after a durable Instagram receipt exists.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import os
import re

from tools import story_claims
from tools.tech_history_state import HistoryLedger
from tools.publishing_window import NEWS_SLOTS, TZ, in_window, next_window
from tools.reel_delivery_policy import DeliveryExpired, stale_news, expired_record


class DeliveryQueue(HistoryLedger):
    @staticmethod
    def _path(key):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-(?:origins|tech_files|news|hot|carousel|tech_drawn)", key):
            raise ValueError("Invalid delivery queue identity")
        return "/contents/reel-delivery-queue/" + key + ".json"

    def read(self, key):
        response = self._request("GET", self._path(key), allowed=(200, 404), params={"ref": self.branch})
        if response.status_code == 404:
            return None, None
        data = response.json()
        record = json.loads(base64.b64decode(data["content"]))
        if record.get("id") != key or record.get("state") not in {
                "queued", "published", "expired", "owner_reconciled_no_send"}:
            raise ValueError("Invalid durable delivery queue record")
        return record, data["sha"]

    def write(self, record, sha=None):
        self._ensure_branch()
        payload = {"message": f"Delivery queue {record['id']}: {record['state']}", "branch": self.branch,
                   "content": base64.b64encode(json.dumps(record, ensure_ascii=False).encode()).decode()}
        if sha:
            payload["sha"] = sha
        response = self._request("PUT", self._path(record["id"]), allowed=(200, 201), json=payload)
        return response.json()["content"]["sha"]


def replaceable_queued_news(record, day, ledger_record, now=None, *, slot="news"):
    now = now or datetime.now(TZ)
    if ledger_record is not None:
        raise ValueError("Today's News has a ledger entry; cannot replace")
    if record is None:
        return
    if record["state"] != "queued":
        raise ValueError("Today's News is already published or expired; cannot replace")
    if slot not in NEWS_SLOTS or record["slot"] != slot or record["date"] != day:
        raise ValueError("Queue record is not today's News")
    if record.get("dispatches"):
        raise ValueError("Today's News was already handed to delivery; cannot replace")
    if record.get("lease_until") and datetime.fromisoformat(record["lease_until"]) > now:
        raise ValueError("Today's News delivery is leased; cannot replace")
    if stale_news(record, now):
        raise ValueError("Today's News queue record is stale")
    if record.get("replaced") or record.get("pacing_override") or any(
            source.get("forced") is True or source.get("single_source") is True
            for source in record.get("script", {}).get("sources", [])):
        raise ValueError("Today's queued News was already forced; cannot replace")


def defer(folder, slot, day, token, *, now=None, reserve=False, enqueue=False, gated_at=None,
          replace=False, pacing_override=None, story_claim=None, hot_approval=None, files_binding=None):
    now = now or datetime.now(TZ)
    key = f"{day}-{slot}"
    from pathlib import Path
    folder = Path(folder)
    from tools.dec23_unknown_fence import enabled as fence_enabled, require_preflight

    script = quality = None
    if fence_enabled():
        script = json.loads((folder / ("content.json" if slot == "carousel" else "script.json")).read_text())
        quality_path = folder / "video_quality.json"
        quality = json.loads(quality_path.read_text()) if quality_path.exists() else {}
        require_preflight(token, candidate={"script": script, "video_sha256": quality.get("sha256"),
                                            "cover_sha256": quality.get("cover_sha256")})
    else:
        require_preflight(token)  # Preserve the inactive path's no-read behavior.
    claimed = story_claims.enabled(slot)
    if hot_approval is not None and (not claimed or slot != "hot" or replace):
        raise story_claims.ClaimBlocked("White approval must use the claimed Hot queue")
    if claimed:
        if stale_news({"slot": slot, "date": day}, now):
            raise DeliveryExpired("stale_news " + key)
        from pathlib import Path
        script_path = Path(folder) / "script.json"
        approved = json.loads(script_path.read_text())
        row = story_claims.store(token).check(story_claim, day, slot, sources=approved["sources"],
                                              binding=story_claims.artifact_binding(folder))
        if row["state"] != "bound":
            raise story_claims.ClaimBlocked("News must bind its artifact before enqueue")
    if files_binding is not None and (slot != "tech_files" or replace):
        raise ValueError("White Files must use the existing Tech Files queue")
    if replace and slot not in NEWS_SLOTS:
        raise ValueError("Only today's queued News can be replaced")
    if replace:
        enqueue = True
        if stale_news({"slot": slot, "date": day}, now):
            raise ValueError("Today's News queue record is stale")
    if stale_news({"slot": slot, "date": day}, now):
        if files_binding is not None:
            raise DeliveryExpired("stale_news " + key)
        queue = DeliveryQueue(token)
        previous, sha = queue.read(key)
        if previous and previous.get("incident_fence"):
            from tools.dec23_unknown_fence import FenceBlocked

            raise FenceBlocked("outcome_unknown_never_retry:queue_replace_requires_atomic_reconciliation")
        if previous and previous["state"] == "published":
            return {"ok": True, "published": True, **previous}
        if not previous or previous["state"] != "expired":
            queue.write(expired_record(previous or {"id": key, "slot": slot, "date": day,
                "state": "queued", "dispatches": []}, now), sha)
        return {"ok": True, "skipped": True, "reason": "stale_news", "queue_id": key}
    if script is None:
        script = json.loads((folder / ("content.json" if slot == "carousel" else "script.json")).read_text())
        quality_path = folder / "video_quality.json"
        quality = json.loads(quality_path.read_text()) if quality_path.exists() else {}
    files_queue = None
    if slot == "tech_files" and (files_binding is not None or reserve):
        from pathlib import Path
        from tools import files_white
        from tools.evening_publish import ledger_for

        files_queue = DeliveryQueue(token).read(key)
        existing, _ = files_queue
        if files_binding is not None:
            folder = Path(folder)
            if (files_white.verify_binding(folder) != files_binding
                    or files_white.read(folder, files_white.MANIFEST)["synthetic"]):
                raise ValueError("White Files cannot queue a changed or preview export")
            if enqueue:
                run_id = os.getenv("GITHUB_RUN_ID", "")
                if existing is not None or ledger_for("tech_files", token).read(day)[0] is not None:
                    raise ValueError("White Files cannot replace an existing queue entry or receipt")
                if not run_id.isdecimal():
                    raise ValueError("White Files requires a durable workflow checkpoint run ID")
            else:
                files_white.verify_queue(existing, day, now, files_binding, files_white.read(folder, "script.json"))
        elif existing and existing.get("format"):
            raise ValueError("White Files queue must retain its original export")
    reason = "outside_publishing_window"
    due = next_window(now)
    if in_window(now):
        from tools.reel_pacing import ready_at
        due = ready_at(token, now=now, key=key, reserve=reserve,
                       candidate={"script": script}) if slot != "carousel" else None
        if due is None and not enqueue:
            return None
        reason = "minimum_publish_gap" if due else "ready_for_delivery"
        due = due or now
        if not in_window(due):
            due = next_window(due)
    run_id = quality.get("render_run_id") or os.getenv("GITHUB_RUN_ID", "")
    queue = DeliveryQueue(token)
    previous, previous_sha = files_queue if files_queue is not None else queue.read(key)
    if previous and previous.get("incident_fence"):
        from tools.dec23_unknown_fence import FenceBlocked

        raise FenceBlocked("outcome_unknown_never_retry:queue_replace_requires_atomic_reconciliation")
    if previous and previous.get("hold") and not previous["hold"].get("released_at"):
        return {"ok": True, "held": True, "queue_id": key, "reason": previous["reason"],
                "not_before": previous["not_before"]}
    if slot == "tech_files" and files_binding is None and previous and previous.get("format"):
        raise ValueError("White Files queue must retain its original export")
    if slot == "origins" and previous:
        from tools.tech_history_artifact import require_queued_export
        require_queued_export(folder, previous, quality)
    if slot == "tech_drawn" and previous:
        from tools.tech_drawn_artifact import require_queued_export
        require_queued_export({"script": script, "quality": quality}, previous)
    if claimed and previous and previous.get("hot_approval") != hot_approval:
        raise story_claims.ClaimBlocked("The Hot queue already has a different format or approval")
    if claimed and previous and not replace and previous.get("story_claim") != story_claim:
        raise story_claims.ClaimBlocked("Existing News queue belongs to a different or legacy claim")
    if previous is not None and pacing_override is not None and not replace:
        raise ValueError("Today's News was queued before the forced story could be saved")
    replaced = None
    if previous and not replace:
        record = previous
        if record["state"] == "queued" and datetime.fromisoformat(record["not_before"]) < due:
            record = {**record, "not_before": due.isoformat(), "reason": reason}
        # A corrected, fully validated export of the SAME approved story must
        # replace its obsolete media checkpoint. Never replace another story,
        # its reporting, or an episode already acknowledged by Instagram.
        original = previous.get("script", {})
        if (not claimed and files_binding is None and not record.get("corrected_export")
                and record["state"] == "queued" and slot != "carousel" and run_id
                and run_id != previous.get("source_run_id")
                and script.get("presentation") == original.get("presentation")
                and script.get("narration") and script["narration"] == original.get("narration")
                and script.get("sources") and script["sources"] == original.get("sources")):
            record = {**record, "script": script, "source_run_id": run_id,
                      "superseded_render_runs": [*previous.get("superseded_render_runs", []), previous.get("source_run_id")][-4:],
                      "updated_at": (now or datetime.now(TZ)).isoformat()}
        if record != previous:
            queue.write(record, previous_sha)
    else:
        if replace:
            replaceable_queued_news(previous, day, None, now, slot=slot)
        record = {"id": key, "slot": slot, "date": day, "state": "queued",
            "reason": reason, "not_before": due.isoformat(),
            "created_at": (now or datetime.now(TZ)).isoformat(), "script": script,
            "gated_at": (gated_at or datetime.now(timezone.utc)).isoformat(),
            "source_run_id": run_id,
            "dispatches": []}
        if slot in {"origins", "tech_drawn"} and script.get("presentation"):
            from tools.white_story import FORMAT
            if script["presentation"] == FORMAT:
                cover_sha = (quality.get("cover_sha256")
                             or quality.get("brand", {}).get("cover", {}).get("sha256"))
                if not quality.get("sha256") or not cover_sha:
                    raise ValueError("White queue needs validated video and cover digests")
                record.update(video_sha256=quality["sha256"], cover_sha256=cover_sha)
        if claimed:
            record["story_claim"] = story_claim
        if files_binding is not None:
            record.update(format=files_white.FORMAT, binding=files_binding, source_run_id=os.environ["GITHUB_RUN_ID"])
        if hot_approval is not None:
            record["hot_approval"] = hot_approval
        if pacing_override is not None:
            record["pacing_override"] = pacing_override
        if previous is not None:
            old_script = previous["script"]
            replaced = {"at": now.isoformat(), "reason": "forced_replace", "story_title": old_script.get("title"),
                        "source_urls": [source.get("url") for source in old_script.get("sources", [])],
                        "source_run_id": previous.get("source_run_id"), "narration": old_script.get("narration")}
            record["replaced"] = replaced
            try:
                queue.write(record, previous_sha)
            except RuntimeError as exc:
                if not str(exc).startswith(("History state HTTP 409", "History state HTTP 422")):
                    raise
                raise RuntimeError("Today's News queue changed while replacing; nothing was replaced") from exc
            if claimed and previous.get("story_claim"):
                try:
                    story_claims.store(token).retire_replaced(previous["story_claim"], day, slot, now)
                except (RuntimeError, OSError):
                    print("::warning::Replaced News queue saved, prior claim retained for review", flush=True)
            print(f"DELIVERY_REPLACED {key} {replaced['story_title']} (run {replaced['source_run_id']})", flush=True)
        else:
            queue.write(record)
    result = {"ok": True, "published": record["state"] == "published", "queued": record["state"] == "queued",
              "queue_id": key, "not_before": record.get("not_before"), "state": record["state"]}
    if replaced is not None:
        result["replaced"] = True
    (folder / "delivery_queue.json").write_text(json.dumps(result, indent=2))
    print("DELIVERY_QUEUED " + json.dumps(result), flush=True)
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as stream:
            stream.write(f"\nEpisode `{key}` retained for {record['not_before']} (Toronto).\n")
            if replaced is not None:
                stream.write(f"Replaced queued automatic News: {replaced['story_title']} (run {replaced['source_run_id']})\n")
    return result


def retain_validated_export(folder, key, token):
    """After QA, retain the latest catch-up export before attempting transport."""
    script = json.loads((folder / "script.json").read_text())
    quality = json.loads((folder / "video_quality.json").read_text())
    from tools.dec23_unknown_fence import require_preflight

    require_preflight(token, candidate={"script": script, "video_sha256": quality.get("sha256"),
                                        "cover_sha256": quality.get("cover_sha256")})
    queue = DeliveryQueue(token)
    previous, sha = queue.read(key)
    if previous and previous.get("incident_fence"):
        from tools.dec23_unknown_fence import FenceBlocked

        raise FenceBlocked("outcome_unknown_never_retry:validated_export_requires_atomic_reconciliation")
    if script.get("files_white_format") or previous and previous.get("format"):
        raise ValueError("White Files queue must retain its original export")
    if not previous or previous.get("state") != "queued":
        return
    if previous.get("story_claim"):
        raise story_claims.ClaimBlocked("Claimed News must retain its original export")
    original = previous["script"]
    if (script.get("delivery_queue_id") != key or script.get("date") != previous["date"]
            or script.get("presentation") != original.get("presentation")
            or script.get("narration") != original.get("narration")
            or script.get("sources") != original.get("sources")):
        raise ValueError("Validated export cannot replace a different queued story")
    run_id = quality.get("render_run_id") or os.getenv("GITHUB_RUN_ID", "")
    if previous.get("corrected_export") or (previous.get("hold") and not previous["hold"].get("released_at")):
        return
    if not run_id or (run_id == previous.get("source_run_id") and script == original):
        return
    record = {**previous, "script": script, "source_run_id": run_id,
              "updated_at": datetime.now(TZ).isoformat()}
    queue.write(record, sha)
    print("DELIVERY_EXPORT_RETAINED " + key + " from run " + str(run_id), flush=True)


def request(token, key=None):
    key = key or os.getenv("DELIVERY_QUEUE_ID", "")
    if not key:
        return None
    queue = DeliveryQueue(token)
    record, sha = queue.read(key)
    if record and record.get("incident_fence"):
        from tools.dec23_unknown_fence import FenceBlocked

        raise FenceBlocked("outcome_unknown_never_retry:queue_delivery_requires_atomic_reconciliation")
    if record:
        from tools.dec23_unknown_fence import require_preflight

        require_preflight(token, candidate={"script": record.get("script", {})},
                          persisted_incident=record.get("incident_fence"))
    claimed = story_claims.enabled(key.rsplit("-", 1)[-1])
    if record and record.get("story_claim") and not claimed:
        raise story_claims.ClaimBlocked("Claimed News delivery is disabled")
    if claimed:
        now = datetime.now(TZ)
        if record and stale_news(record, now):
            raise DeliveryExpired("stale_news " + key)
        story_claims.verify_queue(record, now, sending=True)
        row = story_claims.store(token).check(record["story_claim"], record["date"], record["slot"],
                                              sources=record["script"]["sources"])
        if row["state"] not in {"bound", "sending", "published"}:
            raise story_claims.ClaimBlocked("Deferred News has no bound claim")
        return record
    if record and (record["state"] == "expired" or record["state"] == "queued" and stale_news(record, datetime.now(TZ))):
        if record["state"] != "expired":
            queue.write(expired_record(record, datetime.now(TZ)), sha)
        raise DeliveryExpired("stale_news " + key)
    if not record or record["state"] != "queued":
        raise ValueError("Deferred episode missing or already acknowledged")
    if record.get("hold") and not record["hold"].get("released_at"):
        raise ValueError("Held White Story requires a verified repair checkpoint")
    if datetime.fromisoformat(record["not_before"]) > datetime.now(TZ):
        raise ValueError("Deferred episode is not due yet")
    if record.get("format"):
        from tools.files_white import verify_queue
        verify_queue(record, record["date"], datetime.now(TZ))
    return record


def acknowledge(token, key, media_id):
    if not key or not media_id:
        return
    queue = DeliveryQueue(token)
    record, sha = queue.read(key)
    if record and record.get("incident_fence"):
        from tools.dec23_unknown_fence import FenceBlocked

        raise FenceBlocked("outcome_unknown_never_retry:queue_acknowledgement_requires_atomic_reconciliation")
    if record and story_claims.enabled(record["slot"]):
        from tools.evening_publish import ledger_for
        day, slot = record["date"], record["slot"]
        receipt, _ = ledger_for("daily_news", token, slot=slot).read(day)
        if (not receipt or receipt.get("story_claim") != record.get("story_claim")
                or receipt.get("instagram_reel_media_id") != media_id):
            raise story_claims.ClaimBlocked("News queue acknowledgement requires its exact receipt")
        story_claims.store(token).finalize(day, slot, receipt, datetime.now(TZ))
    if record and record.get("format"):
        from tools.evening_publish import ledger_for
        receipt, _ = ledger_for("tech_files", token).read(record["date"])
        if (not receipt or receipt.get("state") != "published" or receipt.get("files_queue_id") != key
                or receipt.get("files_binding") != record.get("binding")
                or receipt.get("instagram_reel_media_id") != media_id):
            raise ValueError("White Files queue acknowledgement needs its exact durable receipt")
    if record and record["state"] == "queued":
        queue.write({**record, "state": "published", "instagram_reel_media_id": media_id,
                     "delivered_at": datetime.now(TZ).isoformat()}, sha)

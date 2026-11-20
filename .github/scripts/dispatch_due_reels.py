"""Recover missing daily slots from publication state, not green workflow badges."""
import base64
from datetime import date, datetime, time, timedelta, timezone
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.publishing_window import in_window


class GitHub:
    def __init__(self, repo, token):
        self.base = "https://api.github.com/repos/" + repo
        self.token = token

    def request(self, path, *, method="GET", body=None, **params):
        url = self.base + path + ("?" + urlencode(params) if params else "")
        request = Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                          headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                                   "Content-Type": "application/json", "User-Agent": "Cronisphere-delivery-recovery"})
        try:
            with urlopen(request, timeout=25) as response:
                payload = response.read()
                return json.loads(payload) if payload else {}
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise RuntimeError(f"Delivery-state API HTTP {exc.code}") from None


def older_queue_run_ids(api, slot_id, day, runs):
    """Identify saved-episode dispatches so they do not consume today's slot budget.

    Prefer exact retained run IDs. For older failed dispatches, match a stored
    queue dispatch timestamp only when it identifies exactly one workflow run.
    Ambiguous runs remain counted, preserving the retry cap.
    """
    listing = api.request("/contents/reel-delivery-queue", ref="cronisphere-history-state") or []
    if not isinstance(listing, list):
        return set()
    records = []
    for item in listing:
        name = item.get("name", "")
        if not name.endswith("-" + slot_id + ".json") or name[:10] >= day:
            continue
        file = api.request("/contents/reel-delivery-queue/" + name, ref="cronisphere-history-state")
        if file:
            records.append(json.loads(base64.b64decode(file["content"])))
    result = {str(record["source_run_id"]) for record in records if str(record.get("source_run_id", "")).isdigit()}
    for record in records:
        for stamp in record.get("dispatches", []):
            when = datetime.fromisoformat(stamp)
            matches = [str(run.get("id")) for run in runs if run.get("event") == "workflow_dispatch"
                       and str(run.get("id", "")).isdigit()
                       and timedelta(0) <= datetime.fromisoformat(run["created_at"].replace("Z", "+00:00")) - when <= timedelta(minutes=2)]
            if len(matches) == 1:
                result.add(matches[0])
    return result


def recover(api, now, config, *, trigger_id=None, editorial_day=None):
    local = now.astimezone(ZoneInfo(config["timezone"]))
    target = date.fromisoformat(editorial_day) if editorial_day else local.date()
    overnight = target != local.date()
    if overnight and (target != local.date() - timedelta(days=1) or local.hour >= 6):
        raise ValueError("Automatic overnight recovery is limited to the previous day before 06:00")
    day, statuses = target.isoformat(), []
    for slot in config["slots"]:
        earliest = datetime.combine(target, time.fromisoformat(slot["time"]), tzinfo=local.tzinfo)
        status = {"slot": slot["id"], "date": day, "status": "not_due"}
        if local < earliest:
            statuses.append(status)
            continue
        queued = api.request(f"/contents/reel-delivery-queue/{day}-{slot['id']}.json", ref="cronisphere-history-state")
        if queued and json.loads(base64.b64decode(queued["content"])).get("state") == "queued":
            statuses.append({**status, "status": "queued_for_window"})
            continue
        record = api.request(f"/contents/{slot['ledger']}/{day}.json", ref="cronisphere-history-state")
        if record:
            data = json.loads(base64.b64decode(record["content"]))
            if data.get("date") != day or data.get("state") not in {"published", "publishing", "deferred"}:
                raise RuntimeError("Invalid durable publication state; dispatch blocked")
            if data["state"] == "published":
                statuses.append({**status, "status": "published", "media_id": data.get("instagram_reel_media_id")})
                continue
        response = api.request(f"/actions/workflows/{slot['workflow']}/runs", per_page=100,
                               created=">=" + (now - timedelta(days=1)).astimezone(timezone.utc).isoformat())
        if response is None:
            statuses.append({**status, "status": "workflow_not_deployed"})
            continue
        runs = [r for r in response.get("workflow_runs", []) if r.get("head_branch") == "main"]
        if overnight:
            # Normal scheduled workers arriving after midnight skip before
            # generation. They belong to the new clock day and cannot consume
            # yesterday's attempt budget or hide its missing publication.
            runs = [r for r in runs if not (r.get("event") == "schedule" and
                    datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).astimezone(local.tzinfo).date() == local.date())]
        if any(r.get("status") != "completed" for r in runs):
            statuses.append({**status, "status": "already_running"})
            continue
        attempts = [r for r in runs if datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= earliest]
        if attempts:
            older_runs = older_queue_run_ids(api, slot["id"], day, attempts)
            attempts = [r for r in attempts if str(r.get("id", "")) not in older_runs]
        workflow = slot["workflow"]
        if len(attempts) >= config["max_attempts_per_slot_per_day"]:
            statuses.append({**status, "status": "attempt_budget_reached"})
            continue
        if attempts:
            latest_run = max(attempts, key=lambda r: r["updated_at"])
            latest = datetime.fromisoformat(latest_run["updated_at"].replace("Z", "+00:00"))
            completion_retry = (len(attempts) == 1 and trigger_id is not None and str(latest_run.get("id")) == str(trigger_id)
                                and latest_run.get("conclusion") == "failure")
            if not completion_retry and now - latest < timedelta(minutes=config["retry_cooldown_minutes"]):
                statuses.append({**status, "status": "cooldown"})
                continue
        # Re-read publication state immediately before dispatch. The worker
        # performs its own atomic intent check before any Instagram mutation.
        current = api.request(f"/contents/{slot['ledger']}/{day}.json", ref="cronisphere-history-state")
        if current and json.loads(base64.b64decode(current["content"])).get("state") == "published":
            statuses.append({**status, "status": "published"})
            continue
        inputs = {slot["publish_input"]: "true"}
        failed = [r for r in attempts if r.get("conclusion") == "failure" and str(r.get("id", "")).isdigit()]
        if overnight and not failed:
            statuses.append({**status, "status": "no_failed_run_to_resume"})
            continue
        if failed:
            # Restore this slot's verified stages, even after a code fix changes
            # the checkpoint fingerprint. Workers revalidate with current code.
            inputs["source_run_id"] = str(max(failed, key=lambda r: r["updated_at"])["id"])
        if overnight:
            # A delayed watchdog must retain yesterday's slot and reporting,
            # with the original date visibly labelled by existing replay guards.
            inputs.update(date=day)
            inputs["recovery" if slot["id"] == "origins" else "replay"] = "true"
        api.request(f"/actions/workflows/{workflow}/dispatches", method="POST",
                    body={"ref": "main", "inputs": inputs})
        statuses.append({**status, "status": "recovery_dispatched", "workflow": workflow,
                         "attempt": len(attempts) + 1, "source_run_id": inputs.get("source_run_id")})
        break  # Completion triggers the next due slot; one shared publisher.
    return statuses


def daytime_queue_fallback(api, slot, local, config, delivered_slots):
    """A saved episode can fill an overdue, empty lane before night recovery."""
    due = datetime.combine(local.date(), time.fromisoformat(slot["time"]), tzinfo=local.tzinfo)
    if (slot["id"] in delivered_slots
            or local < due + timedelta(minutes=config.get("queue_fallback_grace_minutes", 20))):
        return False
    # A completed current-day post keeps its lane; unknown publication intent
    # also needs reconciliation instead of a different episode.
    current = api.request(f"/contents/{slot['ledger']}/{local.date().isoformat()}.json",
                          ref="cronisphere-history-state")
    if current:
        data = json.loads(base64.b64decode(current["content"]))
        if data.get("state") != "deferred":
            return False
    return True


def recover_queue(api, now, config, *, workflow_runs=None, publish_not_before=None):
    """Oldest due saved episode first; cap attempts, retain every pending item."""
    if not in_window(now):
        return [{"slot": "queue", "date": now.date().isoformat(), "status": "outside_publishing_window"}]
    listing = api.request("/contents/reel-delivery-queue", ref="cronisphere-history-state") or []
    workflow_runs = workflow_runs if workflow_runs is not None else {
        slot["workflow"]: api.request(f"/actions/workflows/{slot['workflow']}/runs", per_page=30)
        for slot in config["slots"]}
    active = any(not response or any(r.get("status") != "completed"
                 for r in response.get("workflow_runs", []) if r.get("head_branch") == "main")
                 for response in workflow_runs.values())
    saved = []
    for item in sorted(listing, key=lambda item: item["name"]):
        if item["name"].endswith(".json"):
            file = api.request("/contents/reel-delivery-queue/" + item["name"], ref="cronisphere-history-state")
            saved.append((item, file, json.loads(base64.b64decode(file["content"]))))
    leased = any(record.get("state") == "queued" and record.get("lease_until")
                 and datetime.fromisoformat(record["lease_until"]) > now
                 for _, _, record in saved)
    statuses, dispatched = [], set()
    local = now.astimezone(ZoneInfo(config["timezone"]))
    delivered_slots = {record["slot"] for _, _, record in saved
                       if record.get("state") == "published" and record.get("delivered_at")
                       and datetime.fromisoformat(record["delivered_at"]).astimezone(local.tzinfo).date() == local.date()}
    for item, file, record in saved:
        if record.get("state") != "queued":
            continue
        slot = next((s for s in config["slots"] if s["id"] == record.get("slot")), None)
        if not slot:
            continue  # Paused carousel entries remain retained.
        status = {"slot": slot["id"], "date": record["date"], "queue_id": record["id"]}
        receipt = api.request(f"/contents/{slot['ledger']}/{record['date']}.json", ref="cronisphere-history-state")
        delivered = json.loads(base64.b64decode(receipt["content"])) if receipt else {}
        if delivered.get("state") == "published" and delivered.get("instagram_reel_media_id"):
            record.update(state="published", instagram_reel_media_id=delivered["instagram_reel_media_id"], delivered_at=now.isoformat())
            delivered_slots.add(slot["id"])
        elif dispatched or leased:
            statuses.append({**status, "status": "queued_waiting"})
            continue
        elif publish_not_before and publish_not_before > now:
            statuses.append({**status, "status": "queued_spacing_wait",
                             "not_before": publish_not_before.isoformat()})
            continue
        elif datetime.fromisoformat(record["not_before"]) > now:
            # A future queue item must not suppress today's otherwise-due
            # slots; an active lease still serializes publisher use above.
            statuses.append({**status, "status": "queued_not_due"})
            continue
        elif (record["date"] < local.date().isoformat()
              and local.time() < time.fromisoformat(config.get("recovery_time", "20:30"))
              and not daytime_queue_fallback(api, slot, local, config, delivered_slots)):
            statuses.append({**status, "status": "queued_for_night_recovery"})
            continue
        else:
            runs = workflow_runs[slot["workflow"]]
            if active:
                statuses.append({**status, "status": "already_running"})
                continue
            day = now.astimezone(ZoneInfo(config["timezone"])).date()
            # Builds/recoveries before the window cannot publish. Do not let them
            # exhaust the delivery budget of an already validated queued reel.
            # Keep the existing cap on actual in-window workflow attempts and
            # on this queue item's own dispatches.
            today_runs = [run for run in runs.get("workflow_runs", [])
                          if run.get("head_branch") == "main"
                          and in_window(datetime.fromisoformat(run["created_at"].replace("Z", "+00:00")))
                          and datetime.fromisoformat(run["created_at"].replace("Z", "+00:00")).astimezone(ZoneInfo(config["timezone"])).date() == day]
            if len(today_runs) >= config["max_attempts_per_slot_per_day"]:
                statuses.append({**status, "status": "queued_daily_budget_retained"})
                continue
            attempts = [stamp for stamp in record.get("dispatches", [])
                        if datetime.fromisoformat(stamp).astimezone(ZoneInfo(config["timezone"])).date() == day]
            if len(attempts) >= config["max_attempts_per_slot_per_day"]:
                statuses.append({**status, "status": "queued_daily_budget_retained"})
                continue
            record["dispatches"] = record.get("dispatches", []) + [now.isoformat()]
            record["lease_until"] = (now + timedelta(minutes=50)).isoformat()
        api.request("/contents/reel-delivery-queue/" + item["name"], method="PUT", body={
            "message": "Delivery queue " + record["id"] + ": " + record["state"], "branch": "cronisphere-history-state",
            "sha": file["sha"], "content": base64.b64encode(json.dumps(record).encode()).decode()})
        if record["state"] == "queued":
            api.request(f"/actions/workflows/{slot['workflow']}/dispatches", method="POST",
                body={"ref": "main", "inputs": {slot["publish_input"]: "true", "queue_id": record["id"]}})
            dispatched.add(slot["id"])
        statuses.append({**status, "status": "queued_episode_dispatched" if record["state"] == "queued" else "published"})
    return statuses


def recover_due(api, now, config, *, trigger_id=None):
    publish_not_before = None
    if in_window(now):
        clock = api.request("/contents/reel-pacing/current.json", ref="cronisphere-history-state")
        if clock:
            record = json.loads(base64.b64decode(clock["content"]))
            if datetime.fromisoformat(record["not_before"]) > now:
                publish_not_before = datetime.fromisoformat(record["not_before"])
    runs = {slot["workflow"]: api.request(f"/actions/workflows/{slot['workflow']}/runs", per_page=30)
            for slot in config["slots"]}
    # Spacing gates delivery of saved episodes, not preparation of missing ones.
    # Workers validate first, then durably queue without contacting Render when
    # publication is not due. Keep serialization and bounded attempt budgets.
    statuses = recover_queue(api, now, config, workflow_runs=runs,
                             publish_not_before=publish_not_before)
    if publish_not_before:
        statuses.append({"slot": "publisher", "status": "spacing_wait",
                         "not_before": publish_not_before.isoformat()})
    # A just-dispatched job may not yet appear in GitHub's list. Its queue lease
    # still prevents another dispatch from replacing the workflow's pending job.
    if any(s["status"] in {"queued_episode_dispatched", "queued_waiting", "already_running"} for s in statuses):
        return statuses
    if any(not response or any(r.get("status") != "completed" for r in response.get("workflow_runs", [])
                              if r.get("head_branch") == "main") for response in runs.values()):
        return statuses + [{"slot": "publisher", "status": "already_running"}]
    local = now.astimezone(ZoneInfo(config["timezone"]))
    if local.hour < 6:
        statuses.extend(recover(api, now, config, trigger_id=trigger_id,
                                editorial_day=(local.date() - timedelta(days=1)).isoformat()))
    if not any(s["status"] == "recovery_dispatched" for s in statuses):
        statuses.extend(recover(api, now, config, trigger_id=trigger_id))
    return statuses


def main():
    config = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    trigger_id = None
    if os.getenv("GITHUB_EVENT_NAME") == "workflow_run":
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        run = event.get("workflow_run", {})
        if run.get("head_branch") == "main" and run.get("conclusion") == "failure":
            trigger_id = run.get("id")
    now = datetime.now(timezone.utc)
    statuses = recover_due(api, now, config, trigger_id=trigger_id)
    for status in statuses:
        print(json.dumps(status))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("| Daily slot | Delivery state |\n|---|---|\n")
            for status in statuses:
                stream.write(f"| {status['slot']} | {status['status']} |\n")


if __name__ == "__main__":
    main()

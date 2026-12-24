"""Recover missing daily slots from publication state, not green workflow badges."""
import base64
from datetime import date, datetime, time, timedelta, timezone
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.publishing_window import NEWS_SLOTS, in_window, next_window
from tools.reel_delivery_policy import (stale_news, expired_record, queue_priority, FOOTAGE_METADATA_HOLD, FOOTAGE_REVIEW_HOLD,
    MAX_WHITE_REPAIR_ATTEMPTS, WHITE_REPAIR_RUNNING)


def deterministic_hold(api, key):
    sha = os.getenv('GITHUB_SHA', '')
    if not sha:
        return False
    entry = api.request(f'/contents/det-failure/{key}.json', ref='cronisphere-history-state')
    if not entry:
        return False
    try:
        record = json.loads(base64.b64decode(entry['content']))
        limits = json.loads((ROOT / 'editorial/review_budget.json').read_text())['deterministic_max_attempts']
        kind = record.get('class')
        return record.get('code_sha') == sha and kind in limits and int(record.get('attempts', 0)) >= limits[kind]
    except (KeyError, TypeError, ValueError):
        return False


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


def verified_replay_source(api, failed, kind, day):
    """Return the newest failed run with a retained checkpoint for this exact slot/day."""
    pattern = re.compile(rf"reel-work-{re.escape(kind)}-{re.escape(day)}-[a-f0-9]{{16}}")
    for run in sorted(failed, key=lambda r: r['updated_at'], reverse=True):
        page = 1
        while True:
            response = api.request(f"/actions/runs/{run['id']}/artifacts", per_page=100, page=page)
            if response is None:
                break
            artifacts = response.get('artifacts', [])
            if any(not a.get('expired', False) and pattern.fullmatch(str(a.get('name', ''))) for a in artifacts):
                return str(run['id'])
            if len(artifacts) < 100:
                break
            page += 1
    return None


def record_missing_checkpoint(api, path, hold, now, cap):
    record = json.loads(base64.b64decode(hold['content'])) if hold else {}
    record['replay_skips'] = int(record.get('replay_skips', 0)) + 1
    record.update(last_skip_reason='checkpoint_missing', updated_at=now.isoformat())
    if record['replay_skips'] >= cap:
        record.update(dropped=True, dropped_at=now.isoformat())
    body = {'message': 'Record missing stale reel checkpoint', 'branch': 'cronisphere-history-state',
            'content': base64.b64encode(json.dumps(record).encode()).decode()}
    if hold:
        body['sha'] = hold['sha']
    api.request(path, method='PUT', body=body)
    return record


def recover(api, now, config, *, trigger_id=None, editorial_day=None, only_review_holds=False,
            fresh_slots=(), skip_slots=()):
    local = now.astimezone(ZoneInfo(config["timezone"]))
    target = date.fromisoformat(editorial_day) if editorial_day else local.date()
    overnight = target != local.date()
    if overnight and target != local.date() - timedelta(days=1):
        raise ValueError("Automatic dated recovery is limited to the previous day")
    day, statuses = target.isoformat(), []
    for slot in config["slots"]:
        if slot["id"] in skip_slots:
            continue
        weekly = slot.get("weekly")
        if weekly and target.weekday() != slot["weekday"]:
            continue
        earliest = datetime.combine(target, time.fromisoformat(slot["time"]), tzinfo=local.tzinfo)
        status = {"slot": slot["id"], "date": day, "status": "not_due"}
        if (slot["id"] in NEWS_SLOTS and overnight
                or slot["id"] == "tech_files" and stale_news(status, now)):
            statuses.append({**status, "status": "stale_news_not_regenerated"})
            continue
        if local < earliest:
            if not weekly:
                statuses.append(status)
            continue
        hold = api.request(f"/contents/review-retry/{day}-{slot['id']}.json", ref="cronisphere-history-state")
        if only_review_holds and (not hold or slot["id"] in NEWS_SLOTS):
            statuses.append({**status, "status": "no_review_retry_hold"})
            continue
        retry = json.loads(base64.b64decode(hold["content"])) if hold else {}
        # A weekly slot still needs the usual approvals. Only a documented
        # provider hold from a scheduled day can wake its existing recovery route.
        weekly_source = retry.get("weekly_source_run") if weekly and retry.get("reason") == "provider_unavailable" else None
        if weekly and not weekly_source:
            continue
        if hold:
            if overnight and retry.get('dropped'):
                statuses.append({**status, 'status': 'stale_slot_dropped'})
                continue
            if only_review_holds and retry.get("reason") == "review_recovered":
                statuses.append({**status, "status": "review_already_recovered"})
                continue
            if retry.get("not_before") and datetime.fromisoformat(retry["not_before"]) > now:
                statuses.append({**status, "status": "review_retry_wait", "not_before": retry["not_before"]})
                continue
        queued = api.request(f"/contents/reel-delivery-queue/{day}-{slot['id']}.json", ref="cronisphere-history-state")
        queue_state = json.loads(base64.b64decode(queued["content"])).get("state") if queued else None
        if queue_state == "expired" and slot["id"] == "tech_files":
            statuses.append({**status, "status": "stale_news_not_regenerated"})
            continue
        if queue_state == "queued":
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
        # Explicitly labelled previews are not publishing attempts or replay
        # sources. Unlabelled older runs remain counted conservatively.
        attempts = [r for r in runs if not str(r.get("display_title", "")).startswith("[preview] ")
                    and datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= earliest]
        if attempts:
            older_runs = older_queue_run_ids(api, slot["id"], day, attempts)
            attempts = [r for r in attempts if str(r.get("id", "")) not in older_runs]
        failed = [r for r in attempts if r.get("conclusion") == "failure" and str(r.get("id", "")).isdigit()]
        stale_source = None
        if overnight and not weekly and failed:
            stale_source = verified_replay_source(api, failed, slot['checkpoint_kind'], day)
            if not stale_source:
                path = f"/contents/review-retry/{day}-{slot['id']}.json"
                saved = record_missing_checkpoint(api, path, hold, now, config.get('max_stale_replay_skips', 3))
                statuses.append({**status, 'status': 'stale_slot_dropped' if saved.get('dropped') else 'stale_checkpoint_missing'})
                continue
        workflow = slot["workflow"]
        daily_attempts = [r for r in attempts if datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).astimezone(local.tzinfo).date() == local.date()] if overnight else attempts
        if len(daily_attempts) >= config["max_attempts_per_slot_per_day"]:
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
        if weekly:
            if not any(str(run["id"]) == weekly_source for run in failed):
                statuses.append({**status, "status": "no_failed_run_to_resume"})
                continue
            inputs.update(date=day, recovery="true", source_run_id=weekly_source)
        elif overnight and not failed:
            statuses.append({**status, "status": "no_failed_run_to_resume"})
            continue
        elif failed and (overnight or slot['id'] in fresh_slots):
            source = stale_source if overnight else verified_replay_source(api, failed, slot['checkpoint_kind'], day)
            if source:
                inputs['source_run_id'] = source
            # A skipped stale replay may otherwise be mistaken for today's run.
            # With no current-day checkpoint, start fresh within existing budgets.
        elif failed:
            # Restore this slot's verified stages, even after a code fix changes
            # the checkpoint fingerprint. Workers revalidate with current code.
            inputs["source_run_id"] = str(max(failed, key=lambda r: r["updated_at"])["id"])
        if overnight and not weekly:
            # A delayed watchdog must retain yesterday's slot and reporting,
            # with the original date visibly labelled by existing replay guards.
            inputs.update(date=day)
            inputs["recovery" if slot["id"] == "origins" else "replay"] = "true"
        if deterministic_hold(api, f"{day}-{slot['id']}"):
            statuses.append({**status, "status": "deterministic_failure_hold"})
            continue
        api.request(f"/actions/workflows/{workflow}/dispatches", method="POST",
                    body={"ref": "main", "inputs": inputs})
        statuses.append({**status, "status": "recovery_dispatched", "workflow": workflow,
                         "attempt": len(attempts) + 1, "source_run_id": inputs.get("source_run_id")})
    return statuses


def recover_queue(api, now, config, *, workflow_runs=None, publish_not_before=None, publish_clock_key=None):
    """Expire old news, then drain current news and oldest evergreen episodes."""
    listing = api.request("/contents/reel-delivery-queue", ref="cronisphere-history-state") or []
    workflow_runs = workflow_runs if workflow_runs is not None else {
        slot["workflow"]: api.request(f"/actions/workflows/{slot['workflow']}/runs", per_page=30)
        for slot in config["slots"] if not slot.get("weekly")}
    active = any(not response or any(r.get("status") != "completed"
                 for r in response.get("workflow_runs", []) if r.get("head_branch") == "main")
                 for response in workflow_runs.values())
    saved = []
    for item in sorted(listing, key=lambda item: item["name"]):
        if item["name"].endswith(".json"):
            file = api.request("/contents/reel-delivery-queue/" + item["name"], ref="cronisphere-history-state")
            saved.append((item, file, json.loads(base64.b64decode(file["content"]))))
    saved.sort(key=lambda entry: queue_priority(entry[2], now))
    daily_ids = {slot['id'] for slot in config['slots'] if not slot.get('weekly')}
    leased = any(record.get('slot') in daily_ids and record.get("state") == "queued" and not stale_news(record, now) and record.get("lease_until")
                 and datetime.fromisoformat(record["lease_until"]) > now
                 for _, _, record in saved)
    statuses, dispatched = [], set()
    for item, file, record in saved:
        if record.get("incident_fence"):
            statuses.append({"slot": record.get("slot"), "date": record.get("date"),
                             "queue_id": record.get("id"), "status": "incident_never_retry_hold"})
            continue
        if record.get("state") != "queued":
            continue
        try:
            from tools.dec23_unknown_fence import require_preflight

            require_preflight(api.token, candidate={"script": record.get("script", {})})
        except Exception as exc:
            from tools.dec23_unknown_fence import FenceBlocked

            if not isinstance(exc, FenceBlocked):
                raise
            statuses.append({"slot": record.get("slot"), "date": record.get("date"),
                             "queue_id": record.get("id"), "status": "incident_fence_hold",
                             "reason": str(exc).split(":", 1)[0]})
            continue
        slot = next((s for s in config["slots"] if s["id"] == record.get("slot")), None)
        if not slot or slot.get('weekly'):
            continue  # Paused carousel entries remain retained.
        status = {"slot": slot["id"], "date": record["date"], "queue_id": record["id"]}
        receipt = api.request(f"/contents/{slot['ledger']}/{record['date']}.json", ref="cronisphere-history-state")
        delivered = json.loads(base64.b64decode(receipt["content"])) if receipt else {}
        if delivered.get("state") == "published" and delivered.get("instagram_reel_media_id"):
            corrected = record.get("corrected_export")
            if corrected and delivered.get("video_sha256") != corrected["binding"]["video"]:
                statuses.append({**status, "status": "queued_publication_uncertain"})
                continue
            if record["slot"] == "tech_files" and record.get("format") and (
                    delivered.get("files_queue_id") != record["id"] or not record.get("binding")
                    or delivered.get("files_binding") != record["binding"]):
                statuses.append({**status, "status": "queued_publication_uncertain"})
                continue
            record.update(state="published", instagram_reel_media_id=delivered["instagram_reel_media_id"], delivered_at=now.isoformat())
        elif stale_news(record, now):
            if delivered.get("state") == "publishing":
                statuses.append({**status, "status": "queued_publication_uncertain"})
                continue
            record = expired_record(record, now)
        elif record.get("hold") and not record["hold"].get("released_at"):
            due = datetime.fromisoformat(record["not_before"])
            statuses.append({**status, "status": "held", "reason": record["reason"],
                             "not_before": record["not_before"]})
            if (record["slot"] != "tech_files" or record.get("script", {}).get("presentation") != "white_story_v1"
                    or record.get("reason") not in {FOOTAGE_METADATA_HOLD, FOOTAGE_REVIEW_HOLD, WHITE_REPAIR_RUNNING}
                    or record.get("repair_retry_exhausted") or not in_window(now) or due > now or active or delivered
                    or record.get("repair_attempts", 0) >= MAX_WHITE_REPAIR_ATTEMPTS
                    or record.get("repair_dispatch_until") and datetime.fromisoformat(record["repair_dispatch_until"]) > now):
                continue
            record["repair_dispatch_until"] = (now + timedelta(minutes=30)).isoformat()
            api.request("/contents/reel-delivery-queue/" + item["name"], method="PUT", body={
                "message": "Lease held White Story for repair only", "branch": "cronisphere-history-state",
                "sha": file["sha"], "content": base64.b64encode(json.dumps(record).encode()).decode()})
            api.request(f"/actions/workflows/{slot['workflow']}/dispatches", method="POST", body={
                "ref": "main", "inputs": {slot["publish_input"]: "true", "date": record["date"], "repair_held_white": "true"}})
            statuses[-1]["status"] = "queued_repair_dispatched"
            return statuses
        elif not in_window(now):
            statuses.append({**status, "status": "outside_publishing_window"})
            continue
        elif dispatched or leased:
            statuses.append({**status, "status": "queued_waiting"})
            continue
        elif publish_not_before and publish_not_before > now and not (
                publish_clock_key and record.get("id") == publish_clock_key and record.get("pacing_override")):
            due = publish_not_before if in_window(publish_not_before) else next_window(publish_not_before)
            if datetime.fromisoformat(record["not_before"]) < due:
                record["not_before"] = due.isoformat()
                api.request("/contents/reel-delivery-queue/" + item["name"], method="PUT", body={
                    "message": "Roll queued delivery to available publication window", "branch": "cronisphere-history-state",
                    "sha": file["sha"], "content": base64.b64encode(json.dumps(record).encode()).decode()})
            statuses.append({**status, "status": "queued_spacing_wait",
                             "not_before": record["not_before"]})
            continue
        elif datetime.fromisoformat(record["not_before"]) > now:
            # A future queue item must not suppress today's otherwise-due
            # slots; an active lease still serializes publisher use above.
            statuses.append({**status, "status": "queued_not_due"})
            continue
        else:
            hold = api.request(f"/contents/review-retry/{record['id']}.json", ref="cronisphere-history-state")
            if hold:
                retry = json.loads(base64.b64decode(hold["content"]))
                if retry.get("not_before") and datetime.fromisoformat(retry["not_before"]) > now:
                    statuses.append({**status, "status": "review_retry_wait", "not_before": retry["not_before"]})
                    continue
            if deterministic_hold(api, record['id']):
                statuses.append({**status, "status": "deterministic_failure_hold"})
                continue
            if active:
                statuses.append({**status, "status": "already_running"})
                continue
            day = now.astimezone(ZoneInfo(config["timezone"])).date()
            # Limit watchdog queue dispatches per lane and day using durable
            # records. Manual and scheduled runs have a separate budget; they
            # must not exhaust the budget for an already queued episode.
            today_dispatches = [stamp for _, _, queued_item in saved
                                if queued_item.get("slot") == slot["id"]
                                for stamp in queued_item.get("dispatches", [])
                                if datetime.fromisoformat(stamp).astimezone(ZoneInfo(config["timezone"])).date() == day]
            if len(today_dispatches) >= config["max_attempts_per_slot_per_day"]:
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
        statuses.append({**status, "status": "queued_episode_dispatched" if record["state"] == "queued" else record["state"]})
    return statuses


def recover_due(api, now, config, *, trigger_id=None):
    publish_not_before = None
    publish_clock_key = None
    if in_window(now):
        clock = api.request("/contents/reel-pacing/current.json", ref="cronisphere-history-state")
        if clock:
            record = json.loads(base64.b64decode(clock["content"]))
            if datetime.fromisoformat(record["not_before"]) > now:
                publish_not_before = datetime.fromisoformat(record["not_before"])
                if record.get("state") == "reserved":
                    publish_clock_key = record.get("key")
    runs = {slot["workflow"]: api.request(f"/actions/workflows/{slot['workflow']}/runs", per_page=30)
            for slot in config["slots"] if not slot.get("weekly")}
    # Spacing gates delivery of saved episodes, not preparation of missing ones.
    # Workers validate first, then durably queue without contacting Render when
    # publication is not due. Keep serialization and bounded attempt budgets.
    statuses = recover_queue(api, now, config, workflow_runs=runs,
                             publish_not_before=publish_not_before, publish_clock_key=publish_clock_key)
    if publish_not_before:
        statuses.append({"slot": "publisher", "status": "spacing_wait",
                         "not_before": publish_not_before.isoformat()})
    # Let an in-flight finished delivery retain its exclusive lease.
    if any(s["status"] in {"queued_episode_dispatched", "queued_repair_dispatched", "queued_waiting",
                           "already_running"} for s in statuses):
        return statuses
    blocked = set()
    local = now.astimezone(ZoneInfo(config["timezone"]))
    prior = recover(api, now, config, trigger_id=trigger_id,
                    editorial_day=(local.date() - timedelta(days=1)).isoformat(),
                    only_review_holds=local.hour >= 6, skip_slots=blocked)
    statuses.extend(prior)
    blocked.update(s["slot"] for s in prior if s["status"] == "recovery_dispatched")
    fresh_slots = {s["slot"] for s in prior if s["status"] in {"stale_checkpoint_missing", "stale_slot_dropped"}}
    statuses.extend(recover(api, now, config, trigger_id=trigger_id,
                            fresh_slots=fresh_slots, skip_slots=blocked))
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
    from tools.review_cache import cleanup
    cleanup(api, now)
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

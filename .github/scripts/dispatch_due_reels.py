"""Recover missing daily slots from publication state, not green workflow badges."""
import base64
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]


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
        record = api.request(f"/contents/{slot['ledger']}/{day}.json", ref="cronisphere-history-state")
        if record:
            data = json.loads(base64.b64decode(record["content"]))
            if data.get("date") != day or data.get("state") not in {"published", "publishing"}:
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
    local = now.astimezone(ZoneInfo(config["timezone"]))
    statuses = []
    if local.hour < 6:
        statuses.extend(recover(api, now, config, trigger_id=trigger_id,
                                editorial_day=(local.date() - timedelta(days=1)).isoformat()))
    statuses.extend(recover(api, now, config, trigger_id=trigger_id))
    for status in statuses:
        print(json.dumps(status))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("| Daily slot | Delivery state |\n|---|---|\n")
            for status in statuses:
                stream.write(f"| {status['slot']} | {status['status']} |\n")


if __name__ == "__main__":
    main()

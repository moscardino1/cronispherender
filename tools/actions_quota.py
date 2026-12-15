"""Project included Linux runner use from a billing snapshot and repository runs."""
from datetime import datetime, timedelta, timezone
import json
from math import ceil
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "editorial/actions_quota.json"


def month_bounds(now):
    start = now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, (start + timedelta(days=32)).replace(day=1)


def runner_minutes(run, since, now):
    if not run.get("run_started_at") or run.get("status") in {"queued", "waiting", "requested", "pending"}:
        return 0
    if run.get("conclusion") in {"skipped", "startup_failure", "action_required"}:
        return 0
    start = datetime.fromisoformat(run["run_started_at"].replace("Z", "+00:00"))
    stop = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00")) if run["status"] == "completed" else now
    return ceil(max(0, (stop - max(start, since)).total_seconds()) / 60)


def project(api, now, policy=None):
    policy = policy or json.loads(POLICY.read_text())
    now = now.astimezone(timezone.utc)
    month, renewal = month_bounds(now)
    snapshot = datetime.fromisoformat(policy["snapshot_at"].replace("Z", "+00:00"))
    since = min(now, max(month, snapshot))
    used = policy["snapshot_used_minutes"] if snapshot >= month else 0
    usage_available = True
    for page in range(1, 11):
        try:
            # Include runs created just before the snapshot that were still
            # running when it was taken. Count only their remaining elapsed time.
            result = api.request("/actions/runs", created=">=" + (since - timedelta(days=1)).isoformat(),
                                 per_page=100, page=page)
            rows = result["workflow_runs"]
            used += sum(runner_minutes(row, since, now) for row in rows)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            usage_available = False
            break
        if len(rows) < 100:
            break
    else:
        usage_available = False
    limit = policy["included_minutes"]
    days = ceil((renewal - now).total_seconds() / 86400)
    remaining = max(0, limit - used)
    protected = days * policy["protected_minutes_per_day"]
    full = protected + days * policy["optional_minutes_per_day"]
    optional = usage_available and remaining >= full and used * 100 < limit * 95
    return {"mode": "four_slots" if optional else "protected_only", "estimated_used_minutes": used,
            "remaining_minutes": remaining, "included_minutes": limit, "renewal": renewal.isoformat(),
            "days_to_renewal": days, "protected_forecast_minutes": protected, "full_forecast_minutes": full,
            "protected_shortfall_minutes": max(0, protected - remaining), "usage_available": usage_available}


def emit(forecast):
    line = "ACTIONS_QUOTA " + json.dumps(forecast, sort_keys=True)
    print(line, flush=True)
    if forecast["estimated_used_minutes"] * 100 >= forecast["included_minutes"] * 95:
        print("::warning title=GitHub Actions included usage at or above 95%::"
              f"Estimated {forecast['remaining_minutes']} Linux minutes remaining over "
              f"{forecast['days_to_renewal']} days. Protected-slot shortfall "
              f"{forecast['protected_shortfall_minutes']} minutes.", flush=True)
    return line

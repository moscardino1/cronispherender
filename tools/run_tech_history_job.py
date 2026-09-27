"""Small GitHub-runner client; Render owns media generation and publication."""
import os
import time

import requests


def main():
    base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
    secret = os.environ["SCHEDULED_POST_SECRET"]
    token = os.environ["GITHUB_TOKEN"]
    if not base.startswith("https://") or not secret or not token:
        raise RuntimeError("Missing/invalid Render URL, scheduled secret or state token")
    headers = {"X-Scheduled-Post-Secret": secret, "X-Content-History-Token": token}
    payload = {"publish": os.getenv("PUBLISH_HISTORY", "false").lower() == "true"}
    if os.getenv("EDITORIAL_DATE"):
        payload["date"] = os.environ["EDITORIAL_DATE"]
    job_id = None
    for attempt in range(6):
        try:
            response = requests.post(base + "/api/tech-history", headers=headers, json=payload, timeout=(10, 45))
        except requests.RequestException:
            # A lost response may mean the job already started. Do not issue
            # another publish request blindly; the next scheduled run has a ledger.
            raise RuntimeError("Trigger response lost. Inspect Render history status before retrying") from None
        if response.status_code == 202:
            job_id = response.json()["job_id"]
            break
        if response.status_code != 409:
            raise RuntimeError(f"History trigger HTTP {response.status_code}: {response.text[:500]}")
        print("Render is busy; waiting for the existing job.", flush=True)
        time.sleep(30)
    if not job_id:
        raise RuntimeError("Render stayed busy; no history job started")
    for _ in range(66):
        time.sleep(30)
        try:
            response = requests.get(base + "/api/tech-history-status",
                                    headers={"X-Scheduled-Post-Secret": secret}, timeout=(10, 45))
        except requests.RequestException:
            continue
        if response.status_code != 200:
            continue
        status = response.json()
        if status.get("job_id") != job_id:
            raise RuntimeError("Render lost/replaced this job's status. Inspect it before retrying")
        print("History job: " + status.get("state", "unknown"), flush=True)
        if status.get("state") == "failed":
            raise RuntimeError(status.get("error") or "History render failed")
        if status.get("state") == "completed":
            result = status.get("result") or {}
            if not result.get("ok"):
                raise RuntimeError("History completed without a successful result")
            print(f"Episode {result.get('episode_id')}; published={result.get('published') or result.get('state') == 'published'}")
            if result.get("warning"):
                print("::warning::" + result["warning"])
            return
    raise RuntimeError("History job timed out; inspect status before retrying")


if __name__ == "__main__":
    main()

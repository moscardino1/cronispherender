"""One truthful outcome line for each production workflow invocation."""
from datetime import datetime
import os

from tools.publishing_window import TZ
from tools.reel_delivery_policy import DeliveryExpired


def report(main, slot):
    day = os.getenv("EDITORIAL_DATE") or datetime.now(TZ).date().isoformat()
    episode = os.getenv("DELIVERY_QUEUE_ID") or f"{day}-{slot}"
    def emit(line):
        print(line, flush=True)
        if path := os.getenv("GITHUB_STEP_SUMMARY"):
            with open(path, "a") as stream:
                stream.write("\n" + line + "\n")
    try:
        result = main() or {}
    except DeliveryExpired as exc:
        emit("SKIPPED " + str(exc))
        return {"skipped": True, "reason": "stale_news"}
    except Exception as exc:
        emit(f"FAILED {episode} {type(exc).__name__}")
        raise
    episode = result.get("queue_id") or (f"{result['date']}-{slot}" if result.get("date") else episode)
    if result.get("skipped"):
        emit(f"SKIPPED {result.get('reason') or result.get('skip_reason') or 'already_handled'} {episode}")
    elif (result.get("published") or result.get("state") == "published") and result.get("instagram_reel_media_id"):
        emit("PUBLISHED " + episode)
    elif result.get("queued"):
        emit("QUEUED " + episode)
    else:
        emit(f"SKIPPED {result.get('reason', 'no_publication')} {episode}")
    return result

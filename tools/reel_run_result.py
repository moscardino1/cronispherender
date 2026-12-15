"""One truthful outcome line for each production workflow invocation."""
from datetime import datetime
import json
import os
import time

from tools.publishing_window import TZ
from tools.reel_delivery_policy import DeliveryExpired


def emit(line):
    if line.split(maxsplit=1)[0] in {"PUBLISHED", "QUEUED", "HELD", "FAILED", "SKIPPED"}:
        if started := os.getenv("CRONISPHERE_RUN_STARTED"):
            duration = max(0, round(time.time() - int(started)))
            workflow = json.dumps(os.getenv("GITHUB_WORKFLOW", "publishing"))
            line += f" workflow={workflow} duration_seconds={duration}"
    print(line, flush=True)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as stream:
            stream.write("\n" + line + "\n")


def report(main, slot):
    from tools.review_budget import flush, start, stop
    tokens = start("news" if slot == "hot" else slot)
    try:
        return _report(main, slot)
    finally:
        try:
            flush()
        finally:
            stop(tokens)


def _report(main, slot):
    queue_id = os.getenv("DELIVERY_QUEUE_ID", "")
    day = os.getenv("EDITORIAL_DATE") or (queue_id[:10] if queue_id else datetime.now(TZ).date().isoformat())
    episode = queue_id or f"{day}-{slot}"
    try:
        result = main() or {}
    except DeliveryExpired as exc:
        emit("SKIPPED " + str(exc))
        from tools.below_bar_report import write_outcome_report
        write_outcome_report(slot, day, 'skipped: stale news')
        return {"skipped": True, "reason": "stale_news"}
    except Exception as exc:
        from tools.openrouter_client import FootageReviewUnavailable, ReviewUnavailable
        held = False
        if isinstance(exc, ReviewUnavailable):
            try:
                from tools.review_retry_state import record_unavailable
                hold = record_unavailable(day, slot, os.getenv("GITHUB_TOKEN"), error=exc)
                if hold and isinstance(exc, FootageReviewUnavailable):
                    held = True
                    due = hold["not_before"] if not hold.get("retry_exhausted") else "none_before_expiry"
                    emit(f"HELD {episode} reason={hold['reason']} next_retry={due}")
            except (RuntimeError, ValueError, OSError) as state_error:
                emit(f"REVIEW_RETRY_STATE_FAILED {episode} {type(state_error).__name__}")
        else:
            try:
                from tools.review_retry_state import clear_deterministic, record_deterministic
                token = os.getenv("GITHUB_TOKEN")
                if getattr(exc, "story_dropped", False):
                    dropped_day = getattr(exc, "story_dropped_day", day)
                    clear_deterministic(dropped_day, slot, token)
                    emit(f"ORIGINS_STORY_DROPPED_RESET {dropped_day}-{slot}")
                else:
                    record_deterministic(day, slot, exc, token)
            except (RuntimeError, ValueError, OSError) as state_error:
                emit(f"DETERMINISTIC_STATE_FAILED {episode} {type(state_error).__name__}")
        if not held:
            stage = "footage_review" if isinstance(exc, FootageReviewUnavailable) else "production"
            emit(f"FAILED {episode} stage={stage} error={type(exc).__name__}")
        if not getattr(exc, "story_dropped", False):
            from tools.below_bar_report import write_outcome_report
            write_outcome_report(slot, day, 'failed before confirmed publication')
        raise
    episode = result.get("queue_id") or (f"{result['date']}-{slot}" if result.get("date") else episode)
    outcome = ('published' if (result.get('published') or result.get('state') == 'published') and result.get('instagram_reel_media_id')
               else 'queued' if result.get('queued') else 'not confirmed published')
    if result.get("queued") or ((result.get("published") or result.get("state") == "published") and result.get("instagram_reel_media_id")):
        try:
            from tools.review_retry_state import clear_unavailable
            clear_unavailable(episode[:10], slot, os.getenv("GITHUB_TOKEN"))
            from tools.review_retry_state import clear_deterministic
            clear_deterministic(episode[:10], slot, os.getenv("GITHUB_TOKEN"))
        except (RuntimeError, ValueError, OSError) as state_error:
            emit(f"REVIEW_RETRY_CLEAR_FAILED {episode} {type(state_error).__name__}")
    if result.get("held"):
        emit(f"HELD {episode} reason={result['reason']} next_retry={result.get('not_before', 'none')}")
    elif result.get("skipped"):
        emit(f"SKIPPED {result.get('reason') or result.get('skip_reason') or 'already_handled'} {episode}")
    elif (result.get("published") or result.get("state") == "published") and result.get("instagram_reel_media_id"):
        emit(f"PUBLISHED {episode} media_id={result['instagram_reel_media_id']}")
    elif result.get("queued"):
        emit(f"QUEUED {episode} not_before={result.get('not_before', 'unknown')}")
    else:
        emit(f"SKIPPED {result.get('reason', 'no_publication')} {episode}")
    from tools.below_bar_report import write_outcome_report
    write_outcome_report(slot, episode[:10], outcome)
    return result

"""Remember exhausted live stories across the existing bounded watchdog retries.

Never turn provider outages into editorial rejections, replace queued/archived
stories, or add another model loop inside a runner invocation.
"""
import json

from tools.evening_script import EditorialRejected


STORY_RETRY_EDITIONS = {"daily_news", "tech_files", "tech_backup"}
MAX_VISUAL_STORY_REJECTIONS = 2
MAX_STORY_REJECTIONS = 4


def rejected_stories(folder, day):
    path = folder / "writing" / "rejected_stories.json"
    if not path.exists():
        return []
    record = json.loads(path.read_text())
    return record["stories"] if record["date"] == day else []


def rejected_urls(folder, day, *, include_visual=True):
    return {url for story in rejected_stories(folder, day)
            if include_visual or not story["reason"].startswith("visual: ") for url in story["urls"]}


def record_rejected_story(folder, day, sources, reason):
    stories = rejected_stories(folder, day)
    urls = sorted({source["url"] for source in sources})
    reason = str(reason)[:2000]
    if (len(stories) < MAX_STORY_REJECTIONS and not any(story["urls"] == urls for story in stories)
            and (not reason.startswith("visual: ") or _visual_count(stories) < MAX_VISUAL_STORY_REJECTIONS)):
        stories.append({"urls": urls, "reason": reason})
    path = folder / "writing" / "rejected_stories.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"date": day, "stories": stories}, indent=2))


def _visual_count(stories):
    return sum(story["reason"].startswith("visual: ") for story in stories)


def require_story_retries(folder, day):
    stories = rejected_stories(folder, day)
    if _visual_count(stories) >= MAX_VISUAL_STORY_REJECTIONS:
        raise RuntimeError(f"Footage unavailable for {MAX_VISUAL_STORY_REJECTIONS} stories today; slot left unpublished")
    if len(stories) >= MAX_STORY_REJECTIONS:
        raise RuntimeError(f"Rejected {MAX_STORY_REJECTIONS} stories today; slot left unpublished")


def write_story(writer, sources, day, folder, *, previous_reel="", replay=False):
    try:
        return writer(sources, day, folder / "writing", previous_reel=previous_reel, replay=replay)
    except EditorialRejected as exc:
        if not replay and all(s.get("edition") in STORY_RETRY_EDITIONS for s in sources):
            record_rejected_story(folder, day, sources, exc)
            print("::warning::Editorial repairs exhausted; checkpoint records rejected sources. "
                  "The next bounded live retry will select different reporting. No publication attempted.", flush=True)
        raise

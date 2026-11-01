"""Remember exhausted live stories across the existing bounded watchdog retries.

Never turn provider outages into editorial rejections, replace queued/archived
stories, or add another model loop inside a runner invocation.
"""
import json

from tools.evening_script import EditorialRejected


def rejected_stories(folder, day):
    path = folder / "writing" / "rejected_stories.json"
    if not path.exists():
        return []
    record = json.loads(path.read_text())
    return record["stories"] if record["date"] == day else []


def rejected_urls(folder, day):
    return {url for story in rejected_stories(folder, day) for url in story["urls"]}


def write_story(writer, sources, day, folder, *, previous_reel="", replay=False):
    try:
        return writer(sources, day, folder / "writing", previous_reel=previous_reel, replay=replay)
    except EditorialRejected as exc:
        if not replay and all(s.get("edition") in {"daily_news", "tech_files", "tech_backup"} for s in sources):
            stories = rejected_stories(folder, day)
            urls = sorted({s["url"] for s in sources})
            if not any(story["urls"] == urls for story in stories):
                stories.append({"urls": urls, "reason": str(exc)[:2000]})
            path = folder / "writing" / "rejected_stories.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"date": day, "stories": stories}, indent=2))
            print("::warning::Editorial repairs exhausted; checkpoint records rejected sources. "
                  "The next bounded live retry will select different reporting. No publication attempted.", flush=True)
        raise

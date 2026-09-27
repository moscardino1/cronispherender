"""Generate an unpublished review video from same-day published history. Never publishes."""
import argparse
import json
import shutil
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv


def main():
    load_dotenv(Path.cwd() / ".env")
    from tools.youtube_daily import DailyStory, build_daily_script, render_daily_short
    from tools.video_briefing import validate_script, finalize_quality
    from tools.reel_hook import render_cover, apply_opening, story_cover_spec
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--script", type=Path)
    parser.add_argument("--script-only", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    stories = []
    for post in json.loads(Path("data/post_history.json").read_text()).get("posts", []):
        stamp = (post.get("publish") or {}).get("published_at")
        if post.get("status") != "published" or not stamp:
            continue
        if datetime.fromisoformat(stamp).astimezone(ZoneInfo("America/New_York")).date().isoformat() != args.date:
            continue
        story = DailyStory(post["slot"], post["topic"], post.get("caption", ""), [], stamp,
                           post.get("slides", []), (post.get("selected_source") or {}).get("source", ""))
        if not args.script_only:
            url = next((i.get("url") for i in post.get("images", []) if str(i.get("url", "")).startswith("https://")), None)
            if url:
                response = requests.get(url, timeout=(5, 30))
                response.raise_for_status()
                path = args.output / f"source_{len(stories)}.jpg"
                path.write_bytes(response.content)
                story.slides = [path]
        stories.append(story)
    print(f"Review sources: {len(stories)} published posts on {args.date}", flush=True)
    script = (validate_script(json.loads(args.script.read_text()), stories)
              if args.script else build_daily_script(stories, args.date))
    if args.script and script.get("fact_review", {}).get("supported") is not True:
        raise ValueError("Reused script has no automated source-consistency review")
    (args.output / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2))
    print(script["narration"], flush=True)
    if args.script_only:
        return
    video = render_daily_short(stories, script, args.output)
    spec = story_cover_spec(script, stories)
    script["reel_cover"] = spec
    cover = render_cover(stories[spec["story_index"]], spec["headline"], args.output / "reel_cover.jpg")
    apply_opening(video, cover, shutil.which("ffmpeg"), spec["opening_seconds"])
    report = finalize_quality(video, script, shutil.which("ffmpeg"), shutil.which("ffprobe"))
    print(json.dumps({"unpublished_video": str(video), "duration": report["duration"], "audio": report["audio"]}), flush=True)


if __name__ == "__main__":
    main()

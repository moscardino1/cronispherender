"""Unpublished free-model/voice preview using actual same-day published posts."""
import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def main():
    from dotenv import load_dotenv
    from tools.reel_script import build_spoken_script, prepare_spoken_audio
    from tools.youtube_daily import DailyStory, _write_daily_video_subtitles
    load_dotenv(Path.cwd() / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    stories = []
    for post in json.loads(Path("data/post_history.json").read_text())["posts"]:
        stamp = (post.get("publish") or {}).get("published_at")
        if post.get("status") != "published" or not stamp:
            continue
        if datetime.fromisoformat(stamp).astimezone(ZoneInfo("America/New_York")).date().isoformat() != args.date:
            continue
        source = post.get("selected_source") or {}
        stories.append(DailyStory(post["slot"], post["topic"], post["caption"], [], stamp,
                        post.get("slides", []), source_label=source.get("source", ""), source_url=source.get("url", "")))
    script = build_spoken_script(stories, args.date, preview_dir=args.output)
    args.output.mkdir(parents=True, exist_ok=True)
    prepared = prepare_spoken_audio(stories, script, args.output, shutil.which("ffmpeg"), shutil.which("ffprobe"))
    duration = sum(seconds for _, seconds, _ in prepared)
    (args.output / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False))
    for i, (text, seconds, words) in enumerate(prepared):
        _write_daily_video_subtitles(args.output / f"captions_{i}.ass", text, seconds, words=words)
    print(json.dumps({"unpublished": True, "duration": duration, "cover": script["title"],
                      "narration": script["narration"], "caption": script["instagram_summary"]}, indent=2))


if __name__ == "__main__":
    main()

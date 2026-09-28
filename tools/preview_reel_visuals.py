"""Render one unpublished photographic video sample without a writing-model call."""
import argparse
import asyncio
import json
import os
import shutil
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


def main():
    load_dotenv(Path.cwd() / ".env")
    os.environ["YOUTUBE_USE_MACOS_SAY"] = "0"
    os.environ["YOUTUBE_TTS_VOICE"] = "en-US-AndrewNeural"
    os.environ["YOUTUBE_TTS_RATE"] = "+4%"
    os.environ["YOUTUBE_TTS_PITCH"] = "+0Hz"
    from tools.youtube_daily import (DailyStory, _prepare_story_footage,
        _media_duration, _write_daily_video_subtitles, _render_daily_stock_segment, _footage_credit)
    from tools.video_briefing import synthesize
    from tools.reel_hook import render_video_cover
    from tools.reel_visuals import visual_credits
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--narration", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    now = datetime.now(ZoneInfo("America/New_York"))
    story = DailyStory("market_open", args.topic, args.narration, [], now.isoformat())
    audio = args.output / "narration.mp3"
    words = asyncio.run(synthesize(args.narration, audio))
    duration = _media_duration(audio, shutil.which("ffprobe")) + 0.25
    subtitles = args.output / "captions.ass"
    _write_daily_video_subtitles(subtitles, args.narration, duration, words=words)
    clip, sources = _prepare_story_footage(story, {"headline": args.topic}, args.output / "stock", 0, duration,
                                          set(), shutil.which("ffmpeg"), shutil.which("ffprobe"))
    (args.output / "video_sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2))
    video = args.output / "visual-preview.mp4"
    _render_daily_stock_segment(ffmpeg=shutil.which("ffmpeg"), clip=clip, audio=audio,
        subtitles=subtitles, destination=video, duration=duration, label="VISUAL REVIEW",
        headline=args.topic, date_label="", source_credit=_footage_credit(sources))
    render_video_cover(story, args.topic, args.output / "reel_cover.jpg")
    (args.output / "credits.txt").write_text("\n\n".join(visual_credits(args.output)))
    print(json.dumps({"unpublished_video": str(video), "duration": duration, "sources": [m["stock_url"] for m in sources]}))


if __name__ == "__main__":
    main()

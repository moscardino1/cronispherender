"""Local format verification, using an already reviewed Origins render.

The three additional lane videos are format fixtures using the same approved
footage/narration to isolate lane packaging. They are not new editorial episodes
and contain no publishable artifact manifest. This command never publishes.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess

from tools import brand
from tools.reel_credits import apply_end_card, verify_final_frame
from tools.tech_history_branding import render_reel_cover, narration_offset
from tools.prepublish_qa import check_reel


def verify(origins, destination):
    origins, destination = Path(origins), Path(destination)
    check_reel(origins)
    quality = json.loads((origins / "video_quality.json").read_text())
    script = json.loads((origins / "script.json").read_text())
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    duration = quality["source_end_card"]["narration_duration"]
    intro = narration_offset(quality["source_end_card"]["opening_cover"])
    rows = []
    for lane in brand.LANES:
        folder = destination / lane.lower().replace(" ", "_")
        folder.mkdir(parents=True, exist_ok=True)
        cover = render_reel_cover(origins / "cover_footage_frame.jpg", script["headline_claim"]["text"],
                                  folder / "reel_cover.jpg", series=lane.title())
        shutil.copyfile(origins / "video_sources.json", folder / "video_sources.json")
        video = folder / "lane-format-check.mp4"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", str(intro), "-i", str(origins / "tech-history.mp4"),
                        "-t", str(duration), "-c:v", "libx264", "-preset", "ultrafast",
                        "-threads", "1", "-c:a", "aac", str(video)], check=True, capture_output=True)
        report = apply_end_card(video, folder, quality["source_end_card"]["sources"], ffmpeg, ffprobe,
            series=lane.title(), background_photo=origins / "cover_footage_frame.jpg", opening_cover=cover)
        measured = verify_final_frame(video, folder / "series_end_card.png", ffmpeg)
        assert measured["passed"]
        assert brand.manifest(folder / "source_end_card.png")["lane"] == lane
        rows.append({"lane": lane, "last_frame_is_series_card": True, "video": str(video),
                     "opening_seconds": report["opening_cover"]["duration_seconds"], "fixture_only": True})
    (destination / "lane-verification.json").write_text(json.dumps(rows, indent=2))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.origins, args.output), indent=2))

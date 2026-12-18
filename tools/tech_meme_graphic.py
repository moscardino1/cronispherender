"""A source-bound motion graphic for a missing body shot. Never stock or evidence."""
from __future__ import annotations

import os
from PIL import Image, ImageDraw

from tools import white_story as style
from tools.news_card_render import encoder
from tools.reel_credits import decoded_frame
from tools.spoken_text import complete_sentences
from tools.tech_video_editor import digest
from tools.video_briefing import normalized

KIND = "narration_graphic_v1"
HEADER = (72, 255, 961, 330)
COPY = (76, 660, 957, 1170)
TRACK = (74, 350, 956, 372)


def eligible(script, index):
    return (script.get("presentation") == style.FORMAT
            and script.get("edition") in {"tech_files", "daily_news", "after_close"}
            and not (script.get("pilot") or script.get("replay") or script.get("brand_v4"))
            and not any(s.get("forced") or s.get("single_source") for s in script["sources"])
            and 0 < index < len(script["scenes"]))


def graphic_record(script, index):
    if not eligible(script, index):
        raise ValueError("Only a Tech Meme body beat can use a narration graphic")
    scene = script["scenes"][index]
    sources = {s["id"]: s for s in script["sources"]}
    publishers = []
    for ref in scene["evidence"]:
        source = sources[ref["source_id"]]
        if len(ref["quote"].split()) < 4 or normalized(ref["quote"]) not in normalized(source["text"]):
            raise ValueError("Unverified graphic evidence")
        if source["newsroom"] not in publishers:
            publishers.append(source["newsroom"])
    if not publishers:
        raise ValueError("Missing graphic attribution")
    return {"kind": KIND, "scene": index, "publishers": publishers,
            "binding": digest([script["date"], script["edition"], scene,
                               script["scene_timing"][index], script["sources"]])}


def checked_graphic(script, index, asset):
    if asset.get("kind") != KIND:
        return False
    if asset != graphic_record(script, index):
        raise ValueError("Changed Tech Meme graphic or attribution")
    return True


def plate(script, index):
    record = graphic_record(script, index)
    colors = (style.YELLOW, style.PINK, style.CREAM)
    color = colors[(index - 1) % len(colors)]
    image = Image.new("RGBA", style.SIZE, style.BLUE)
    draw = ImageDraw.Draw(image)
    for r in range(150, 1500, 76):
        draw.ellipse((950-r, 915-r, 950+r, 915+r), outline="#4860ea", width=5)
    draw.rectangle(TRACK, fill=style.INK)
    style.card(image, f"{index+1:02d} / {len(script['scenes']):02d}   " + " + ".join(record["publishers"]),
               HEADER, background=color, ink=style.INK, size=34)
    # The existing number overlay sits above this copy. The finale covers it
    # with the painting. Use whole reviewed sentences, never a truncated quote.
    text = script["scenes"][index]["narration"]
    sentences = complete_sentences(text)
    style.card(image, sentences[0] if len(sentences) > 1 else text, COPY,
               background=style.INK, ink=style.CREAM, cover=True, size=90)
    return image


def render(script, index, ffmpeg, audio, destination):
    timing = script["scene_timing"][index]
    seconds = timing["end"] - timing["start"]
    path = destination.with_suffix(".graphic.png")
    plate(script, index).save(path)
    # A live waveform of this phrase and a playhead tied to the original audio.
    # Match the licensed segments' frame rate, timebase and audio for concat.
    filters = (
        "[1:a]aformat=channel_layouts=mono,aresample=44000,apad=pad_dur=0.2,"
        "showwaves=s=880x176:mode=cline:r=25:colors=0xff9ed1:scale=sqrt:draw=full[wave];"
        "[0:v][wave]overlay=76:1190[body];"
        "color=c=0xfffa72:s=882x22:r=25[fill];"
        f"[body][fill]overlay=x='74-882+882*t/{seconds:.6f}':y=350:shortest=1,format=yuv420p[v]"
    )
    encoder(ffmpeg, "-loop", 1, "-framerate", 25, "-i", path, "-i", audio,
            "-filter_complex", filters, "-map", "[v]", "-map", "1:a:0", "-t", seconds,
            "-c:v", "libx264", "-preset", os.getenv("YOUTUBE_FFMPEG_PRESET", "ultrafast"),
            "-crf", os.getenv("YOUTUBE_FFMPEG_CRF", "23"), "-threads", os.getenv("YOUTUBE_FFMPEG_THREADS", "1"),
            "-c:a", "aac", "-b:a", "160k", "-ar", 44100, destination)


def verify(video, ffmpeg, script, index):
    timing = script["scene_timing"][index]
    start, end = timing["start"], timing["end"]
    expected = plate(script, index)
    for fraction in (.25, .75):
        instant = start + (end - start) * fraction
        frame = decoded_frame(video, ffmpeg, instant)
        # A short first sentence can end before the three-second masthead.
        # Verify the actual composite wherever it overlaps the source strip.
        header = expected
        if instant < 3:
            header = Image.alpha_composite(expected, style.headline_plate(script["headline_claim"]["text"]))
        style.required_text_pixels(frame, header, HEADER)
        # Confirm the moving progress fill, independently of subtitles.
        for x, filled in ((515, fraction > .5), (850, False)):
            red, green, _ = frame.getpixel((x, 360))
            if (red > 180 and green > 180) != filled:
                raise ValueError("Missing or mistimed Tech Meme graphic")
    visible_start = max(start, 3.0)
    visible_end = min(end, script["white_story_meme"]["start_frame"] / style.white_spoken.FPS)
    if visible_end - visible_start > .4:
        frame = decoded_frame(video, ffmpeg, (visible_start + visible_end) / 2)
        style.required_text_pixels(frame, expected, COPY)

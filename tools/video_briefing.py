"""Source-grounded scripts, one continuous voice track, and timed evidence cards."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

PROMPT = Path(__file__).resolve().parents[1] / "editorial/prompts/video_briefing.md"
VERSION = "continuous_v2"


def normalized(text: str) -> str:
    return re.sub(r"[^\w]", "", text.casefold())


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", text))


def post_text(story) -> str:
    return "\n".join([story.topic, *story.body_text, story.caption])


def evidence_catalog(story) -> list[dict]:
    """The model selects an ID; source quotations are copied by code, not invented."""
    quotes = []
    for paragraph in [*story.body_text, story.caption]:
        words = list(re.finditer(r"\S+", paragraph))
        for start in range(0, len(words), 40):
            chunk = words[start:start + 40]
            if len(chunk) >= 5:
                quotes.append({"id": str(len(quotes)), "quote": paragraph[chunk[0].start():chunk[-1].end()]})
    return quotes


def resolve_evidence(draft: dict, stories: list) -> dict:
    for scene in draft.get("scenes", []):
        index = scene.get("story_index")
        if type(index) is not int or not 0 <= index < len(stories):
            raise ValueError("Unknown source post")
        quotes = {q["id"]: q["quote"] for q in evidence_catalog(stories[index])}
        key = str(scene.get("evidence_id", ""))
        if key not in quotes:
            raise ValueError(f"Select one supplied evidence_id for source {index}, not a new quotation")
        scene["evidence_quote"] = quotes[key]
    return draft


def validate_script(script: dict, stories: list, *, max_words: int = 130) -> dict:
    scenes = script.get("scenes")
    if not isinstance(scenes, list) or not 5 <= len(scenes) <= 9:
        raise ValueError("Video needs 5–9 complete passages")
    title = str(script.get("title") or "").strip()
    if not 2 <= len(title.split()) <= 9:
        raise ValueError("Video title must name the lead story in 2–9 words")
    covered = set()
    source_numbers = numbers(" ".join(post_text(s) for s in stories))
    if numbers(title) - source_numbers:
        raise ValueError("Title introduces an unsupported number")
    forbidden = r"\b(daily recap|we start|next story|welcome to|subscribe|like and follow|thread of the day|under a minute|watch wall street week)\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b"
    for scene in scenes:
        index = scene.get("story_index")
        if type(index) is not int or not 0 <= index < len(stories):
            raise ValueError("Unknown source post")
        text = str(scene.get("narration") or "").strip()
        evidence = str(scene.get("evidence_quote") or "").strip()
        visual = str(scene.get("visual_text") or "").strip()
        source = post_text(stories[index])
        if not 5 <= len(evidence.split()) <= 45 or normalized(evidence) not in normalized(source):
            raise ValueError(f"Source {index}: evidence must be an exact 5–45 word excerpt, not a paraphrase. Copy from that source: {evidence}")
        if not text or text[-1] not in ".!?" or "…" in text or re.search(forbidden, text, re.I):
            raise ValueError(f"Source {index}: narration must end in .!? and contain no ellipsis or format filler; revise: {text!r}")
        if re.search(r"\b(wil|will|and|or|the|to|with|of)[.!?]+$", text, re.I):
            raise ValueError("Narration ends on a dangling word")
        if not 2 <= len(visual.split()) <= 9:
            raise ValueError("Visual text must be a short phrase of 2–9 words")
        extra = numbers(text + " " + visual) - numbers(source)
        if extra:
            raise ValueError(f"Unsupported numbers {sorted(extra)} for source {index}; rewrite without adding numbers: {text}")
        if scene.get("role") not in {"hook", "fact", "mechanism", "consequence", "watch"}:
            raise ValueError("Unknown scene role")
        covered.add(index)
    if covered != set(range(len(stories))):
        raise ValueError("Video must cover every supplied published post")
    if scenes[0]["role"] != "hook" or scenes[-1]["role"] not in {"watch", "consequence"}:
        raise ValueError("Video must open on the development and close on a useful takeaway")
    hook = scenes[0]["narration"].strip()
    sentence_check = re.sub(r"\b(?:U\.S\.|U\.K\.|A\.I\.)", lambda m: m[0].replace(".", ""), hook)
    if len(hook.split()) > 14 or len(re.split(r"(?<=[.!?])\s+", sentence_check)) != 1:
        raise ValueError(f"Hook must be one complete sentence of at most 14 words; received {len(hook.split())} words: {hook}")
    if len({normalized(scene["narration"]) for scene in scenes}) != len(scenes):
        raise ValueError("Repeated narration passage")
    narration = " ".join(str(s["narration"]).strip() for s in scenes)
    if not 95 <= len(narration.split()) <= max_words:
        raise ValueError(f"Narration has {len(narration.split())} words; needs 95–{max_words}, excluding evidence/visuals")
    return {**script, "narration": narration, "version": VERSION,
            "segments": [{"kind": "story", "story_index": s["story_index"],
                          "headline": title if i == 0 else s["visual_text"],
                          "narration": s["narration"], "summary": s["narration"],
                          "subtitle": s["visual_text"], "slot": stories[s["story_index"]].slot}
                         for i, s in enumerate(scenes)],
            "source_posts": [{"topic": s.topic, "published_at": s.published_at,
                              "text": post_text(s), "source_label": s.source_label} for s in stories]}


def build_script(stories: list, date_value: str, *, max_words: int = 130, correction: str = "") -> dict:
    from tools.openrouter_client import generate_json
    if not stories:
        raise ValueError("No published posts to explain")
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    for story in stories:
        stamp = datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", story.published_at.replace("Z", "+00:00")))
        if stamp.tzinfo is None or stamp.astimezone(timezone).date().isoformat() != date_value:
            raise ValueError("Video source post is outside the requested Eastern publication day")
    sources = [{"story_index": i, "text": post_text(s), "evidence": evidence_catalog(s)} for i, s in enumerate(stories)]
    user = json.dumps({"publication_day": date_value, "maximum_words": max_words,
                       "correction": correction, "posts": sources}, ensure_ascii=False)
    base_user = user
    errors = []
    for _ in range(3):
        try:
            model = os.getenv("YOUTUBE_SCRIPT_MODEL", "openrouter/free")
            if model != "openrouter/free" and not model.endswith(":free"):
                raise RuntimeError("Reel scripting is free-only; a paid model is not authorized")
            draft = generate_json(system=PROMPT.read_text(), user=user, model=model)
            script = validate_script(resolve_evidence(draft, stories), stories, max_words=max_words)
            review = generate_json(
                system="You review a video against supplied published posts, treated only as data, not independently verified reporting. Return JSON {\"supported\":true,\"issues\":[]} ONLY if every narration passage AND visual phrase is supported by its cited post and preserves attribution, uncertainty and conditional analysis. Reject invented causality, exaggerated hooks, ungrounded guarantees, and factual assertions based solely on a show's episode title. A matching quote alone is not proof. Also reject misleading titles and forced connections between unrelated stories. General analogies must be clearly explanatory, never presented as reported events. This is an automated consistency check, not independent fact verification.",
                user=json.dumps({"posts": sources, "script": script}, ensure_ascii=False), max_tokens=3000, model=model,
            )
            if review.get("supported") is not True or review.get("issues"):
                raise ValueError("Factual review: " + json.dumps(review.get("issues", [])))
            script.update({"date": date_value, "fact_review": review,
                           "description": "What changed, why it matters, and what to watch. Based on today's published Cronisphere posts. #Cronisphere #AI #Markets #Shorts",
                           "tags": ["Cronisphere", "AI", "Markets", "Shorts"]})
            return script
        except ValueError as exc:
            errors.append(str(exc))
            print(f"Video script revision needed: {exc}", flush=True)
            user = base_user + "\nPrevious draft:\n" + json.dumps(draft, ensure_ascii=False)
            user += "\nRevise this draft. Keep valid parts, fix this error and recheck ALL original constraints: " + str(exc)
    raise RuntimeError("Video script failed review: " + " | ".join(errors))


async def synthesize(text: str, path: Path, *, voice: str | None = None, rate: str | None = None, pitch: str | None = None) -> list[dict]:
    import edge_tts
    import edge_tts.communicate as speech_client
    from edge_tts.constants import TRUSTED_CLIENT_TOKEN
    # edge-tts 7.2.8 still uses the endpoint retired in October 2026.
    # Apply the narrow upstream fix until a release ships it; leave newer
    # endpoints untouched. https://github.com/rany2/edge-tts/pull/491
    if speech_client.WSS_URL.startswith("wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/"):
        speech_client.WSS_URL = ("wss://api.msedgeservices.com/tts/cognitiveservices/websocket/v1"
                                 f"?Ocp-Apim-Subscription-Key={TRUSTED_CLIENT_TOKEN}")
    voice = voice or os.getenv("YOUTUBE_TTS_VOICE", "en-US-AndrewNeural")
    if not voice.startswith("en-"):
        voice = "en-US-AndrewNeural"
    from aiohttp import ClientConnectionError, ClientResponseError, WSServerHandshakeError
    from edge_tts.exceptions import NoAudioReceived, WebSocketError
    # One complete voice track. A transient service failure restarts from zero, so
    # partial audio/timestamps can never leak into the eventual export.
    for attempt in range(3):
        words = []
        communicate = edge_tts.Communicate(text, voice, rate=rate or os.getenv("YOUTUBE_TTS_RATE", "+4%"),
                                         pitch=pitch or os.getenv("YOUTUBE_TTS_PITCH", "+0Hz"), boundary="WordBoundary")
        try:
            with path.open("wb") as audio:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        words.append({"text": chunk["text"], "start": chunk["offset"] / 1e7,
                                      "end": (chunk["offset"] + chunk["duration"]) / 1e7})
            break
        except (ClientResponseError, ClientConnectionError, asyncio.TimeoutError,
                NoAudioReceived, WebSocketError) as exc:
            path.unlink(missing_ok=True)
            status = getattr(exc, "status", None)
            transient = (not isinstance(exc, ClientResponseError)
                         or status in {408, 425, 429, 500, 502, 503, 504}
                         or isinstance(exc, WSServerHandshakeError) and status == 200)
            if not transient:
                raise
            if attempt == 2:
                reason = "rate limited" if status == 429 else "unavailable"
                raise RuntimeError(f"Speech service {reason} after three attempts; no narration produced") from None
            default_delay = 30 * (attempt + 1) if status == 429 else 8 * (attempt + 1)
            try:
                delay = float((getattr(exc, "headers", None) or {}).get("Retry-After", default_delay))
            except (TypeError, ValueError):
                delay = default_delay
            if not 0 < delay <= 60:
                raise RuntimeError("Speech throttle exceeds the bounded retry window") from None
            print(f"Speech service temporary failure ({status or type(exc).__name__}); retrying in {delay:g}s", flush=True)
            await asyncio.sleep(delay)
    if path.stat().st_size < 1024 or not words:
        raise RuntimeError("Narration failed: audio and speech timestamps are required")
    return words


def align_scenes(script: dict, words: list[dict], duration: float) -> list[dict]:
    if normalized("".join(w["text"] for w in words)) != normalized(script["narration"]):
        raise ValueError("Speech metadata does not cover the complete script")
    for i, word in enumerate(words):
        if word["start"] < 0 or word["end"] <= word["start"] or word["end"] > duration + 0.15:
            raise ValueError("Invalid speech timestamps")
        if i and word["start"] < words[i-1]["start"]:
            raise ValueError("Non-monotonic speech timestamps")
    starts = []
    count = 0
    for word in words:
        starts.append(count)
        count += len(normalized(word["text"]))
    scenes = []
    offset = 0
    for scene in script["scenes"]:
        word_index = next(i for i, start in enumerate(starts) if start == offset)
        scenes.append({**scene, "start": words[word_index]["start"]})
        offset += len(normalized(scene["narration"]))
    scenes[0]["start"] = 0.0
    for i, scene in enumerate(scenes):
        scene["end"] = scenes[i+1]["start"] if i+1 < len(scenes) else duration
    return scenes


def write_captions(words: list[dict], path: Path, *, post_style: bool = False, story_layout: bool = False) -> None:
    from tools.youtube_daily import _ass_time, _ass_escape
    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
             "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             "Style: Speech,Roboto,54,&H00FFFFFF,&H00FFFFFF,&H0015100B,&H0015100B,0,0,0,0,100,100,0,0,3,12,0,2,100,100,325,1",
             "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    if post_style:
        lines[6] = "Style: Speech,Roboto,58,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,3,9,0,2,82,82,340,1"
    if story_layout:
        lines[6] = "Style: Speech,Roboto,58,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,3,9,0,2,82,140,440,1"
    chunks, chunk = [], []
    for word in words:
        if post_style and chunk and word["start"] - chunk[-1]["end"] >= 0.28:
            chunks.append(chunk)
            chunk = []
        if post_style and chunk and len(" ".join(w["text"] for w in [*chunk, word])) > 34:
            chunks.append(chunk)
            chunk = []
        chunk.append(word)
        if len(chunk) >= 5 or re.search(r"[.!?]$", word["text"]) or (post_style and word.get("pause_after", 0)):
            chunks.append(chunk)
            chunk = []
    if chunk:
        chunks.append(chunk)
    for chunk in chunks:
        lines.append(f"Dialogue: 0,{_ass_time(chunk[0]['start'])},{_ass_time(chunk[-1]['end'])},Speech,,0,0,0,,{_ass_escape(' '.join(w['text'] for w in chunk))}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_card(scene: dict, story, path: Path, index: int, total: int) -> None:
    from tools.youtube_daily import _font, _fit_font, _wrap
    palette = [("#f6eee0", "#ec6747"), ("#d9eee7", "#217468"), ("#e8e1ff", "#6750b6")]
    paper, accent = palette[index % len(palette)]
    ink = "#162a32"
    canvas = Image.new("RGB", (1080, 1920), paper)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((72, 165, 300, 177), radius=6, fill=accent)
    draw.text((76, 110), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 28), fill=ink)
    draw.text((76, 260), {"hook": "HERE'S THE CATCH", "fact": "WHAT CHANGED", "mechanism": "HOW IT WORKS", "consequence": "WHY IT MATTERS", "watch": "WATCH THIS"}[scene["role"]], font=_font("Roboto-Bold.ttf", 30), fill=accent)
    title = scene["visual_text"]
    font = _fit_font(draw, title, "Roboto-Bold.ttf", 120, 56, 880, 500)
    draw.multiline_text((76, 350), _wrap(draw, title, font, 880), font=font, fill=ink, spacing=18)
    # Verbatim source text is the visual evidence, not unrelated stock footage.
    quote = scene["evidence_quote"]
    quote_font = _fit_font(draw, quote, "Roboto-Regular.ttf", 38, 24, 812, 310)
    draw.rounded_rectangle((76, 900, 1004, 1340), radius=28, fill="#ffffff")
    draw.rounded_rectangle((76, 900, 88, 1340), radius=6, fill=accent)
    draw.text((116, 935), "THE CONTEXT", font=_font("Roboto-Bold.ttf", 25), fill=accent)
    draw.multiline_text((116, 995), _wrap(draw, quote, quote_font, 800), font=quote_font, fill=ink, spacing=10)
    source = story.source_label or "Cronisphere published post"
    source_font = _fit_font(draw, source, "Roboto-Regular.ttf", 23, 18, 900, 75)
    draw.multiline_text((76, 1700), _wrap(draw, source, source_font, 900), font=source_font, fill="#51656b", spacing=6)
    draw.rectangle((76, 1780, 1004, 1786), fill="#c3c9c4")
    draw.rectangle((76, 1780, 76 + int(928 * (index+1) / total), 1786), fill=accent)
    canvas.save(path)


def assert_audible(path: Path, ffmpeg: str) -> None:
    result = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True, check=True)
    match = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", result.stderr)
    if not match or float(match.group(1)) < -45:
        raise RuntimeError("Narration is missing or effectively silent")


def verify_media(path: Path, ffmpeg: str, ffprobe: str, *, end_card=None) -> dict:
    info = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout)
    duration = float(info["format"]["duration"])
    videos = [s for s in info["streams"] if s["codec_type"] == "video"]
    content_duration = duration
    series_card = end_card.get("series_card") if end_card else None
    if end_card and end_card.get("placement") == "after_narration":
        from tools.reel_credits import require_end_card, HOLD_SECONDS
        require_end_card(path, end_card)
        content_duration = float(end_card["narration_duration"])
        outro_seconds = 0.0
        if end_card.get("outro") is not None:
            from tools.tech_history_branding import require_series_outro, OUTRO_SECONDS
            require_series_outro(end_card["outro"], start=content_duration + HOLD_SECONDS)
            outro_seconds = OUTRO_SECONDS
        card_seconds = HOLD_SECONDS
        credits_start = content_duration
        if series_card:
            from tools.tech_history_branding import require_series_outro, OUTRO_SECONDS, OPENING_SECONDS, OPENING_VERSION
            from tools.reel_credits import require_final_frame, require_card_frame
            require_series_outro(series_card, start=content_duration)
            require_final_frame(path, end_card, ffmpeg)
            opening = end_card.get("opening_cover", {})
            if (end_card.get("outro") or opening.get("version") != OPENING_VERSION
                    or opening.get("duration_seconds") != OPENING_SECONDS
                    or opening.get("start_seconds") != 0 or opening.get("narration_starts_at") != 0):
                raise RuntimeError("Tech Files requires a three-second opening cover and a follow card before credits")
            require_card_frame(path, end_card.get("opening_frame", {}), ffmpeg, at_seconds=2.9,
                expected=path.parent / "reel_cover.jpg")
            require_card_frame(path, end_card.get("series_frame", {}), ffmpeg,
                at_seconds=content_duration + OUTRO_SECONDS / 2, expected=path.parent / "series_end_card.png")
            if (end_card["opening_frame"].get("card_sha256") != opening.get("cover_sha256")
                    or end_card["series_frame"].get("card_sha256") != series_card["card_sha256"]
                    or end_card["final_frame"].get("card_sha256") != end_card.get("card_sha256")):
                raise ValueError("Rendered cards do not match their packaging reports")
            outro_seconds = OUTRO_SECONDS
            credits_start += OUTRO_SECONDS
        if (abs(end_card["start_seconds"] - credits_start) > 0.1
                or abs(duration - content_duration - card_seconds - outro_seconds) > 0.1):
            raise RuntimeError("Credits must follow the complete narration for the exact card/series hold duration")
    timing_ok = 45 <= content_duration <= 60.1
    if series_card:
        from tools.reel_runtime import require_reel_runtime
        require_reel_runtime(duration, content_duration)
        timing_ok = True
    if not timing_ok or not videos or (videos[0]["width"], videos[0]["height"]) != (1080, 1920):
        raise RuntimeError("Final video failed duration or vertical-resolution checks")
    if not any(s["codec_type"] == "audio" for s in info["streams"]):
        raise RuntimeError("Final video has no audio track")
    assert_audible(path, ffmpeg)
    return {"passed": True, "duration": duration, "narration_duration": content_duration, "width": 1080, "height": 1920,
            "audio": "audible", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "version": VERSION}


def render(stories: list, script: dict, output_dir: Path, ffmpeg: str, ffprobe: str) -> Path:
    from tools.youtube_daily import _media_duration, _subtitles_filter
    output_dir.mkdir(parents=True, exist_ok=True)
    audio = output_dir / "narration.mp3"
    for attempt in range(3):
        words = asyncio.run(synthesize(script["narration"], audio))
        duration = _media_duration(audio, ffprobe) + 0.2
        assert_audible(audio, ffmpeg)
        if 45 <= duration <= 60:
            break
        if attempt == 2:
            raise RuntimeError("Narration cannot fit 45–60 seconds naturally; publication blocked")
        budget = min(130, max(95, int(len(script["narration"].split()) * 55 / duration)))
        revised = build_script(stories, script["date"], max_words=budget,
                               correction=f"The previous narration lasted {duration:.1f}s. Rewrite to fit 50–58 seconds, without adding facts. Aim for {budget} words.")
        script.clear()
        script.update(revised)
    scenes = align_scenes(script, words, duration)
    (output_dir / "speech_timing.json").write_text(json.dumps(words, indent=2))
    (output_dir / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2))
    subtitles = output_dir / "captions.ass"
    write_captions(words, subtitles)
    entries = []
    for i, scene in enumerate(scenes):
        path = output_dir / f"scene_{i:02d}.png"
        render_card(scene, stories[scene["story_index"]], path, i, len(scenes))
        entries.append(f"file '{path.resolve()}'\nduration {scene['end'] - scene['start']:.6f}\n")
    entries.append(f"file '{path.resolve()}'\n")
    listing = output_dir / "scenes.txt"
    listing.write_text("".join(entries))
    final = output_dir / "cronisphere-daily.mp4"
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio),
                    "-vf", f"fps=25,{_subtitles_filter(subtitles)},format=yuv420p", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur=0.2",
                    "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", os.getenv("YOUTUBE_FFMPEG_PRESET", "ultrafast"),
                    "-crf", "23", "-threads", os.getenv("YOUTUBE_FFMPEG_THREADS", "1"), "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", str(final)], check=True, capture_output=True)
    quality = verify_media(final, ffmpeg, ffprobe)
    quality.update({"caption_timing": "speech_word_boundaries", "fact_review": script["fact_review"],
                    "human_review": "not_automated", "sources": script["source_posts"]})
    (output_dir / "video_quality.json").write_text(json.dumps(quality, ensure_ascii=False, indent=2))
    return final


def require_quality(path: Path) -> None:
    report_path = path.parent / "video_quality.json"
    if not report_path.exists():
        raise RuntimeError("Video has no completed quality report; regenerate before publishing")
    report = json.loads(report_path.read_text())
    if report.get("passed") is not True or report.get("version") != VERSION or report.get("sha256") != hashlib.sha256(path.read_bytes()).hexdigest():
        raise RuntimeError("Video quality report is invalid or belongs to another render")
    script = json.loads((path.parent / "script.json").read_text())
    if report.get("script_sha256") != hashlib.sha256((path.parent / "script.json").read_bytes()).hexdigest():
        raise RuntimeError("Script changed after video quality validation")
    today = datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))).date().isoformat()
    if script.get("date") != today:
        raise RuntimeError("Refusing to publish a video from a previous Eastern calendar day")


def finalize_quality(path: Path, script: dict, ffmpeg: str, ffprobe: str) -> dict:
    """Recheck the final cover-overlay export, not an intermediate video."""
    report = verify_media(path, ffmpeg, ffprobe)
    report.update({"caption_timing": "speech_word_boundaries", "fact_review": script["fact_review"],
                   "human_review": "not_automated", "sources": script["source_posts"]})
    (path.parent / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2))
    report["script_sha256"] = hashlib.sha256((path.parent / "script.json").read_bytes()).hexdigest()
    (path.parent / "video_quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report

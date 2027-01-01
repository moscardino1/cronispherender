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


class SpeechUnavailable(RuntimeError):
    """A temporary provider failure; preserve approved work for another attempt."""


EDGE_TTS_ATTEMPT_TIMEOUT = 60.0
EDGE_TTS_MAX_ATTEMPTS = 3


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
    from tools.brand import REEL_VOICE, reel_voice
    if voice is not None:
        reel_voice(voice)
    # This low-level function never selects a voice from workflow overrides.
    # A reel entry point validates all configured overrides before synthesis.
    voice = REEL_VOICE["id"]
    from aiohttp import ClientConnectionError, ClientResponseError, WSServerHandshakeError
    provider_errors = [getattr(edge_tts.exceptions, name, None) for name in (
        "IncompleteAudio", "NoAudioReceived", "WebSocketError", "ConnectionClosedBeforeAudio")]
    transient_errors = tuple(error for error in (
        ClientResponseError, ClientConnectionError, asyncio.TimeoutError, SpeechUnavailable,
        *provider_errors) if isinstance(error, type) and issubclass(error, BaseException))
    # One complete voice track. A transient service failure restarts from zero, so
    # partial audio/timestamps can never leak into the eventual export.
    for attempt in range(EDGE_TTS_MAX_ATTEMPTS):
        words = []
        async def receive():
            communicate = edge_tts.Communicate(text, voice,
                rate=rate or os.getenv("YOUTUBE_TTS_RATE", REEL_VOICE["rate"]),
                pitch=pitch or os.getenv("YOUTUBE_TTS_PITCH", REEL_VOICE["pitch"]), boundary="WordBoundary")
            with path.open("wb") as audio:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        words.append({"text": chunk["text"], "start": chunk["offset"] / 1e7,
                                      "end": (chunk["offset"] + chunk["duration"]) / 1e7})
        try:
            await asyncio.wait_for(receive(), timeout=EDGE_TTS_ATTEMPT_TIMEOUT)
            if (path.stat().st_size < 1024 or not words
                    or normalized("".join(word["text"] for word in words)) != normalized(text)):
                raise SpeechUnavailable("Speech service returned incomplete audio or word metadata")
            break
        except transient_errors as exc:
            path.unlink(missing_ok=True)
            status = getattr(exc, "status", None)
            transient = (not isinstance(exc, ClientResponseError)
                         or status in {408, 425, 429, 500, 502, 503, 504}
                         or isinstance(exc, WSServerHandshakeError) and status == 200)
            if not transient:
                raise
            if attempt == EDGE_TTS_MAX_ATTEMPTS - 1:
                reason = "rate_limited" if status == 429 else type(exc).__name__
                print(f"HOT_VOICE_UNAVAILABLE reason={reason} attempts={EDGE_TTS_MAX_ATTEMPTS} "
                      f"timeout_seconds={EDGE_TTS_ATTEMPT_TIMEOUT:g}", flush=True)
                raise SpeechUnavailable(f"Speech service unavailable after {EDGE_TTS_MAX_ATTEMPTS} "
                                        "attempts; no narration produced") from None
            default_delay = 30 * (attempt + 1) if status == 429 else 8 * (attempt + 1)
            try:
                delay = float((getattr(exc, "headers", None) or {}).get("Retry-After", default_delay))
            except (TypeError, ValueError):
                delay = default_delay
            if not 0 < delay <= 60:
                raise SpeechUnavailable("Speech throttle exceeds the bounded retry window") from None
            print(f"Speech service temporary failure ({status or type(exc).__name__}); retrying in {delay:g}s", flush=True)
            await asyncio.sleep(delay)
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


def write_captions(words: list[dict], path: Path, *, post_style: bool = False, story_layout: bool = False,
                   brand_version=None, white=False):
    from tools.youtube_daily import _ass_time, _ass_escape
    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
             "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             "Style: Speech,Roboto,54,&H00FFFFFF,&H00FFFFFF,&H0015100B,&H0015100B,0,0,0,0,100,100,0,0,3,12,0,2,100,100,325,1",
             "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    if post_style:
        lines[6] = "Style: Speech,Roboto,58,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,3,9,0,2,82,82,340,1"
    if story_layout:
        from tools.brand import caption_style
        lines[6] = caption_style(brand_version) if brand_version else caption_style()
    from tools.brand import font as brand_font
    from PIL import ImageDraw
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    speech_font = brand_font(58, heavy=True)
    chunks, chunk = [], []
    for word in words:
        if (post_style or white) and chunk and word["start"] - chunk[-1]["end"] >= 0.28:
            chunks.append(chunk)
            chunk = []
        if post_style and chunk and (len(" ".join(w["text"] for w in [*chunk, word])) > 34 or measure.textlength(" ".join(w["text"] for w in [*chunk, word]), font=speech_font) > 858):
            chunks.append(chunk)
            chunk = []
        if story_layout and measure.textlength(word["text"], font=speech_font) > 858:
            raise ValueError("Caption word overflows the measured safe box")
        chunk.append(word)
        if len(chunk) >= 5 or re.search(r"[.!?]$", word["text"]) or (post_style and word.get("pause_after", 0)):
            chunks.append(chunk)
            chunk = []
    if chunk:
        chunks.append(chunk)
    if white:
        return [{"start": chunk[0]["start"], "end": chunk[-1]["end"],
                 "text": " ".join(word["text"] for word in chunk)} for chunk in chunks]
    for chunk in chunks:
        lines.append(f"Dialogue: 0,{_ass_time(chunk[0]['start'])},{_ass_time(chunk[-1]['end'])},Speech,,0,0,0,,{_ass_escape(' '.join(w['text'] for w in chunk))}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_card(scene: dict, story, path: Path, index: int, total: int) -> None:
    raise RuntimeError("The legacy still-card reel template is retired; use the licensed-video renderer")


def assert_audible(path: Path, ffmpeg: str) -> None:
    result = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True, check=True)
    match = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", result.stderr)
    if not match or float(match.group(1)) < -45:
        raise RuntimeError("Narration is missing or effectively silent")


def verify_media(path: Path, ffmpeg: str, ffprobe: str, *, end_card=None, allow_white=False) -> dict:
    info = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout)
    duration = float(info["format"]["duration"])
    videos = [s for s in info["streams"] if s["codec_type"] == "video"]
    content_duration = duration
    intro_seconds = 0.0
    series_card = end_card.get("series_card") if end_card else None
    if end_card and end_card.get("placement") == "after_narration":
        from tools.reel_credits import require_end_card, HOLD_SECONDS
        from tools.brand import CURRENT_THING
        require_end_card(path, end_card, allow_white=allow_white)
        content_duration = float(end_card["narration_duration"])
        if end_card.get("opening_cover"):
            from tools.tech_history_branding import narration_offset
            intro_seconds = narration_offset(end_card["opening_cover"])
        body_end = content_duration + intro_seconds
        outro_seconds = 0.0
        if end_card.get("outro") is not None:
            from tools.tech_history_branding import require_series_outro, OUTRO_SECONDS
            require_series_outro(end_card["outro"], start=body_end + HOLD_SECONDS)
            outro_seconds = OUTRO_SECONDS
        card_seconds = end_card["duration_seconds"] if end_card.get("white_follow") else HOLD_SECONDS
        credits_start = body_end
        if series_card:
            from tools.tech_history_branding import require_series_outro, OUTRO_SECONDS, opening_frame_time
            from tools.reel_credits import require_final_frame, require_card_frame
            require_series_outro(series_card, start=body_end)
            require_final_frame(path, end_card, ffmpeg)
            opening = end_card.get("opening_cover", {})
            if end_card.get("outro"):
                raise RuntimeError("Tech Files requires an opening title and final series card")
            from tools.reel_opening import require_title
            title = end_card.get("opening_title", {})
            if title.get("duration_seconds") != 3.0:
                raise ValueError("Missing three-second opening title overlay")
            current = end_card.get("style") == CURRENT_THING
            if current:
                from tools.brand_current import RECEIPTS_SECONDS
                if title.get("version") != CURRENT_THING:
                    raise ValueError("Missing Current Thing opening motion")
                require_title(path, title.get("text"), path.parent, ffmpeg, motion=title)
                card_seconds = RECEIPTS_SECONDS
            else:
                require_title(path, title.get("text"), path.parent, ffmpeg)
            require_card_frame(path, end_card.get("series_frame", {}), ffmpeg,
                at_seconds=body_end + series_card["duration_seconds"] / 2, expected=path.parent / "series_end_card.png")
            if (end_card["series_frame"].get("card_sha256") != series_card["card_sha256"]
                    or end_card["final_frame"].get("card_sha256") != end_card.get("card_sha256")):
                raise ValueError("Rendered cards do not match their packaging reports")
            if not current:
                outro_seconds = OUTRO_SECONDS
                credits_start += OUTRO_SECONDS
        if (abs(end_card["start_seconds"] - credits_start) > 0.1
                or abs(duration - body_end - card_seconds - outro_seconds) > 0.1):
            raise RuntimeError("Credits must follow the complete narration for the exact card/series hold duration")
    from tools.reel_runtime import require_reel_runtime
    require_reel_runtime(duration, content_duration, opening_seconds=intro_seconds)
    if not videos or (videos[0]["width"], videos[0]["height"]) != (1080, 1920):
        raise RuntimeError("Final video failed vertical-resolution checks")
    if not any(s["codec_type"] == "audio" for s in info["streams"]):
        raise RuntimeError("Final video has no audio track")
    assert_audible(path, ffmpeg)
    return {"passed": True, "duration": duration, "narration_duration": content_duration, "width": 1080, "height": 1920,
            "audio": "audible", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "version": VERSION}


def render(stories: list, script: dict, output_dir: Path, ffmpeg: str, ffprobe: str) -> Path:
    raise RuntimeError("The legacy still-photo reel pipeline is retired; use tools.evening_render")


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

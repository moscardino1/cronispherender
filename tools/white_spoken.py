"""Burn and verify the reviewed narration in the reserved White caption rail."""
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import time
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops, ImageDraw, ImageStat

from tools import brand
from tools.video_briefing import normalized, write_captions

VERSION = "white_spoken_v1"
FPS = 30
VERIFY_TIMEOUT_SECONDS = 90  # The existing upload read budget is 180 seconds.
RAIL = (72, 1496, 896, 1624)
SIZE = (RAIL[2] - RAIL[0], RAIL[3] - RAIL[1])
SAMPLE = (206, 32)
PAPER = "#f8faff"
INK = "#101d30"


def require_capability(capabilities, script=None):
    if (capabilities.get("white_spoken_version") != VERSION
            or script is not None and script.get("white_spoken") != VERSION):
        raise ValueError("White trial requires the matching burned-in caption format")


def transcript(script, words, duration):
    if script.get("white_spoken") != VERSION:
        raise ValueError("Unknown White speech caption format")
    if (not words or normalized("".join(word["text"] for word in words)) != normalized(script["narration"])
            or any(not math.isfinite(word[key]) for word in words for key in ("start", "end"))
            or any(not 0 <= word["start"] < word["end"] <= duration + .04 for word in words)
            or any(a["end"] - b["start"] > 1 / FPS for a, b in zip(words, words[1:]))):
        raise ValueError("White captions must cover the complete reviewed speech with valid timings")
    frames = round(duration * FPS)
    raw = approved_copy(script["narration"], write_captions([word for word in words if normalized(word["text"])], None, white=True))
    cues = []
    for index, cue in enumerate(raw):
        start = math.floor(cue["start"] * FPS + 1e-7)
        next_start = math.floor(raw[index + 1]["start"] * FPS + 1e-7) if index + 1 < len(raw) else frames
        # Keep a phrase through short rests, without covering the next spoken phrase.
        end = min(frames, next_start, max(start + 18, math.ceil(cue["end"] * FPS - 1e-7)))
        if end <= start or end + 1 < math.ceil(cue["end"] * FPS - 1e-7):
            raise ValueError("White caption overlaps or loses a spoken phrase")
        cues.append({"start": start, "end": end, "text": cue["text"]})
    return cues


def approved_copy(narration, raw):
    """Use the transcript's spelling and punctuation, the cache's exact timing."""
    positions = [i for i, char in enumerate(narration) for _ in normalized(char)]
    result = []
    consumed, start = 0, 0
    group_start = raw[0]["start"]
    for index, cue in enumerate(raw):
        consumed += len(normalized(cue["text"]))
        boundary = positions[consumed] if consumed < len(positions) else len(narration)
        if consumed < len(positions):
            gap = narration[positions[consumed - 1] + 1:boundary]
            if not any(char.isspace() for char in gap):
                continue  # Never split a timed abbreviation or numeral.
            boundary = positions[consumed - 1] + 1 + next(j for j, char in enumerate(gap) if char.isspace())
        text = " ".join(narration[start:boundary].split())
        result.append({"start": group_start, "end": cue["end"], "text": text})
        start = boundary
        if index + 1 < len(raw):
            group_start = raw[index + 1]["start"]
    return result


def plate(text=None):
    image = Image.new("RGB", SIZE, INK if text else PAPER)
    if text:
        draw = ImageDraw.Draw(image)
        face = brand.font(46, heavy=True)
        rows = brand.wrap(draw, text, face, SIZE[0] - 44)
        if len(rows) > 2:
            raise ValueError("White speech caption cannot fit two readable lines")
        top = (SIZE[1] - 53 * len(rows)) // 2
        for i, row in enumerate(rows):
            draw.text((SIZE[0] / 2, top + 53 * i), row, font=face, fill="white", anchor="mt")
    return image


def clean_cover_frame(frame):
    """Restore the reserved white rail after sampling the final moving frame."""
    clean = frame.copy()
    clean.paste(plate(), RAIL[:2])
    return clean


def cue_digest(cues):
    return hashlib.sha256(json.dumps(cues, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def intervals(cues, frame_count):
    start = 0
    for cue in cues:
        if cue["start"] > start:
            yield start, cue["start"], None
        yield cue["start"], cue["end"], cue["text"]
        start = cue["end"]
    if start < frame_count:
        yield start, frame_count, None


def burn(video, script, words, duration, ffmpeg, *, plate_renderer=plate, tail_frames=0):
    """Apply frame-quantized speech cues while preserving the body audio."""
    from tools.news_card_render import encoder

    cues = transcript(script, words, duration)
    count = round(duration * FPS) + tail_frames
    revised = video.with_name("white-captioned-body.mp4")
    with TemporaryDirectory(prefix="white-caption-") as folder:
        rail = Path(folder) / "rail.png"
        # Explicit frames keep the caption clock independent of still-image demuxer defaults.
        with rail.open("wb") as stream:
            for start, end, text in intervals(cues, count):
                png = BytesIO()
                plate_renderer(text).save(png, format="PNG")
                packet = png.getvalue()
                for _ in range(end - start):
                    stream.write(packet)
        try:
            encoder(ffmpeg, "-threads", "1", "-reinit_filter:v", "0", "-i", video, "-f", "image2pipe", "-framerate", FPS,
                    "-c:v", "png", "-threads", "1", "-i", rail,
                    "-filter_complex_threads", "1", "-filter_complex",
                    # Synchronize by frame index. Pad the base by one frame so
                    # an early EOF at the audio/concat cut cannot eat the last cue.
                    f"[0:v]fps={FPS},tpad=stop_mode=clone:stop=1,trim=end_frame={count},"
                    f"settb=1/{FPS},setpts=N[body];"
                    f"[1:v]trim=end_frame={count},settb=1/{FPS},setpts=N[captions];"
                    f"[body][captions]overlay={RAIL[0]}:{RAIL[1]}:shortest=1[v]",
                    "-map", "[v]", "-map", "0:a:0", "-frames:v", count, "-r", FPS, "-c:v", "libx264",
                    "-threads", "2", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                    "-c:a", "copy", "-movflags", "+faststart", revised)
        except subprocess.CalledProcessError as exc:
            details = (exc.stderr or b"").decode(errors="replace").strip()
            raise RuntimeError(f"White caption encoding failed: {details[-1200:]}") from exc
    revised.replace(video)


def verify(video, script, words, quality, ffmpeg, *, plate_renderer=plate, transparent_gaps=False, measure=False, mask_transparent=False):
    """Read every decoded body frame in the rail and compare the expected caption pixels."""
    duration = quality["narration_duration"]
    cues = transcript(script, words, duration)
    count = round(duration * FPS)
    x, y = RAIL[:2]
    started = time.monotonic()
    samples = subprocess.run(
        [ffmpeg, "-v", "error", "-threads", "1", "-i", str(video), "-an", "-filter_threads", "1",
         "-vf", f"crop={SIZE[0]}:{SIZE[1]}:{x}:{y},scale={SAMPLE[0]}:{SAMPLE[1]}:flags=area",
         "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-threads", "1", "pipe:1"],
        capture_output=True, check=True, timeout=VERIFY_TIMEOUT_SECONDS).stdout
    decode_seconds = time.monotonic() - started
    stride = SAMPLE[0] * SAMPLE[1] * 3
    if len(samples) != count * stride:
        raise ValueError("White caption QA could not decode the complete body")
    for start, end, text in intervals(cues, count):
        if transparent_gaps and text is None:
            continue  # Clear caption rail leaves the moving picture visible.
        expected_plate = plate_renderer(text)
        expected = expected_plate.convert("RGB").resize(SAMPLE, Image.Resampling.BOX)
        mask = (expected_plate.getchannel("A").resize(SAMPLE, Image.Resampling.BOX)
                .point(lambda alpha: 255 if alpha >= 247 else 0) if mask_transparent else None)
        if mask_transparent and not mask.getbbox():
            raise ValueError("Editorial caption contains no verifiable opaque pixels")
        for index in range(start, end):
            actual = Image.frombytes("RGB", SAMPLE, samples[index * stride:(index + 1) * stride])
            delta = ImageChops.difference(actual, expected)
            if mask is not None:
                delta = Image.composite(delta, Image.new("RGB", SAMPLE), mask)
            tiles = delta.resize((26, 4), Image.Resampling.BOX)
            if (max(ImageStat.Stat(delta, mask).mean) > (5 if text else 3)
                    or any(high > 13 for _, high in tiles.getextrema())):
                raise ValueError(f"Missing, substituted or mistimed burned-in White caption at frame {index}")
    elapsed = time.monotonic() - started
    print(f"WHITE_CAPTION_VERIFY frames={count} decode_seconds={decode_seconds:.2f} "
          f"total_seconds={elapsed:.2f} decode_budget_seconds={VERIFY_TIMEOUT_SECONDS}", flush=True)
    report = {"version": VERSION, "cue_sha256": cue_digest(cues), "cues": len(cues), "frames_checked": count}
    if measure:
        report.update(decode_seconds=round(decode_seconds, 3), elapsed_seconds=round(elapsed, 3),
                      decode_budget_seconds=VERIFY_TIMEOUT_SECONDS)
    return report

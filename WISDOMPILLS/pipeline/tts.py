"""Free neural voiceover via edge-tts (primary) with offline macOS `say` fallback (exact per-scene sync)."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import edge_tts


def _probe_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        text=True,
    ).strip()
    return float(out)


def _norm_tok(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def _align_scenes_to_words(
    scenes: list[dict[str, Any]],
    words: list[dict[str, Any]],
    total_duration: float,
) -> list[dict[str, Any]]:
    """Map every scene to exact [start_sec, end_sec] using edge-tts WordBoundary events."""
    word_idx = 0
    timings: list[dict[str, Any]] = []
    n_words = len(words)

    # Calculate proportional fallback weights in case a boundary stream is sparse
    weights = [max(1, len(sc["narration"].split())) for sc in scenes]
    total_w = sum(weights)
    cursor_fallback = 0.0

    for i, sc in enumerate(scenes):
        tokens = [_norm_tok(w) for w in sc["narration"].split() if _norm_tok(w)]
        target_count = len(tokens)

        if n_words >= len(scenes) and word_idx < n_words:
            start_i = word_idx
            # Advance proportionally with fuzzy anchor matching on last token
            est_end_i = min(n_words - 1, start_i + max(0, target_count - 1))
            if tokens:
                last_tok = tokens[-1]
                best_end = est_end_i
                lo = max(start_i, est_end_i - 3)
                hi = min(n_words - 1, est_end_i + 4)
                for cand in range(lo, hi + 1):
                    if _norm_tok(words[cand]["text"]) == last_tok:
                        best_end = cand
                        break
                end_i = best_end
            else:
                end_i = est_end_i

            # Ensure remaining scenes get at least 1 word
            remaining_scenes = len(scenes) - i - 1
            if n_words - 1 - end_i < remaining_scenes:
                end_i = max(start_i, n_words - 1 - remaining_scenes)

            start_t = words[start_i]["start"] if i > 0 else 0.0
            end_t = (
                words[end_i]["end"]
                if i < len(scenes) - 1
                else total_duration
            )
            scene_words = words[start_i : end_i + 1]
            word_idx = end_i + 1
        else:
            frac = weights[i] / total_w
            start_t = cursor_fallback
            end_t = total_duration if i == len(scenes) - 1 else cursor_fallback + total_duration * frac
            cursor_fallback = end_t
            # Synthesize evenly spaced word timestamps for this scene
            raw_tokens = sc["narration"].split()
            span = max(0.2, end_t - start_t)
            scene_words = []
            for j, tok in enumerate(raw_tokens):
                ws = start_t + (j / max(1, len(raw_tokens))) * span
                we = start_t + ((j + 1) / max(1, len(raw_tokens))) * span
                scene_words.append({"text": tok, "start": round(ws, 3), "end": round(we, 3)})

        timings.append(
            {
                "scene_id": sc["id"],
                "role": sc["role"],
                "start_sec": round(start_t, 3),
                "end_sec": round(max(start_t + 0.5, end_t), 3),
                "duration_sec": round(max(0.5, end_t - start_t), 3),
                "words": scene_words,
            }
        )

    # Guarantee contiguous non-overlapping coverage across [0, total_duration]
    for i in range(len(timings)):
        if i == 0:
            timings[i]["start_sec"] = 0.0
        else:
            timings[i]["start_sec"] = timings[i - 1]["end_sec"]
        if i == len(timings) - 1:
            timings[i]["end_sec"] = round(total_duration, 3)
        timings[i]["duration_sec"] = round(
            max(0.2, timings[i]["end_sec"] - timings[i]["start_sec"]), 3
        )
    return timings


async def _synth_async(
    text: str,
    out_mp3: Path,
    voice: str,
    rate: str,
    pitch: str,
) -> list[dict[str, Any]]:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            communicate = edge_tts.Communicate(
                text=text,
                voice=voice,
                rate=rate,
                pitch=pitch,
                boundary="WordBoundary",
            )
            words: list[dict[str, Any]] = []
            with out_mp3.open("wb") as audio_file:
                async for chunk in communicate.stream():
                    ctype = chunk.get("type")
                    if ctype == "audio":
                        audio_file.write(chunk["data"])
                    elif ctype == "WordBoundary":
                        offset_s = float(chunk["offset"]) / 10_000_000.0
                        dur_s = float(chunk["duration"]) / 10_000_000.0
                        words.append(
                            {
                                "text": str(chunk.get("text", "")),
                                "start": round(offset_s, 3),
                                "end": round(offset_s + max(0.05, dur_s), 3),
                            }
                        )
            if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                return words
            raise RuntimeError("edge-tts wrote empty audio")
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                await asyncio.sleep(1.2 * (attempt + 1))
    raise last_exc or RuntimeError("edge-tts failed after 3 attempts")


def _synth_macos_say_per_scene(
    scenes: list[dict[str, Any]],
    out_mp3: Path,
    mac_voice: str = "Daniel",
    wpm: int = 182,
    pause_sec: float = 0.14,
) -> tuple[float, list[dict[str, Any]], list[dict[str, Any]]]:
    """Offline fallback using macOS built-in `say`, rendered per-scene for exact millisecond sync."""
    with tempfile.TemporaryDirectory(prefix="reel-say-") as tmp:
        tmp_dir = Path(tmp)
        wav_parts: list[Path] = []
        scene_timings: list[dict[str, Any]] = []
        all_words: list[dict[str, Any]] = []
        cursor = 0.0

        # Pre-generate short silence gap between scenes
        gap_wav = tmp_dir / "gap.wav"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono",
                "-t", str(pause_sec),
                str(gap_wav),
            ],
            check=True,
        )

        for idx, sc in enumerate(scenes):
            aiff = tmp_dir / f"s_{idx}.aiff"
            wav = tmp_dir / f"s_{idx}.wav"
            subprocess.run(
                ["say", "-v", mac_voice, "-r", str(wpm), "-o", str(aiff), sc["narration"]],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-i", str(aiff),
                    "-af", "highpass=f=85,lowpass=f=10500,acompressor=threshold=-18dB:ratio=3:attack=10:release=120",
                    "-ar", "44100", "-ac", "1",
                    str(wav),
                ],
                check=True,
            )
            dur = _probe_duration(wav)
            start_t = cursor
            end_t = cursor + dur

            # Character-weighted word timestamps inside the exact scene window
            raw_tokens = sc["narration"].split()
            weights = [max(2.0, float(len(re.sub(r"[^a-zA-Z0-9]", "", w))) + (2.5 if w.endswith((",", ".", "?", "!")) else 0.0)) for w in raw_tokens]
            w_sum = sum(weights) or 1.0
            wc = start_t
            scene_words: list[dict[str, Any]] = []
            for tok, wt in zip(raw_tokens, weights):
                wd = dur * (wt / w_sum)
                ev = {"text": tok, "start": round(wc, 3), "end": round(wc + max(0.06, wd), 3)}
                scene_words.append(ev)
                all_words.append(ev)
                wc += wd

            wav_parts.append(wav)
            scene_end_padded = end_t + (pause_sec if idx < len(scenes) - 1 else 0.0)
            if idx < len(scenes) - 1:
                wav_parts.append(gap_wav)

            scene_timings.append(
                {
                    "scene_id": sc["id"],
                    "role": sc["role"],
                    "start_sec": round(start_t, 3),
                    "end_sec": round(scene_end_padded, 3),
                    "duration_sec": round(scene_end_padded - start_t, 3),
                    "words": scene_words,
                }
            )
            cursor = scene_end_padded

        list_file = tmp_dir / "concat.txt"
        list_file.write_text("\n".join(f"file '{p}'" for p in wav_parts), encoding="utf-8")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "concat", "-safe", "0",
                "-i", str(list_file),
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(out_mp3),
            ],
            check=True,
        )
        total_dur = _probe_duration(out_mp3)
        if scene_timings:
            scene_timings[-1]["end_sec"] = round(total_dur, 3)
            scene_timings[-1]["duration_sec"] = round(
                max(0.2, total_dur - scene_timings[-1]["start_sec"]), 3
            )
        return total_dur, all_words, scene_timings


def synthesize_voiceover(
    scenes: list[dict[str, Any]],
    out_mp3: Path,
    voice: str = "en-US-AndrewMultilingualNeural",
    fallback_voice: str = "en-US-GuyNeural",
    rate: str = "+6%",
    pitch: str = "+0Hz",
) -> dict[str, Any]:
    full_text = " ".join(sc["narration"] for sc in scenes).strip()
    used_voice = voice
    engine = "edge_tts"
    words: list[dict[str, Any]] = []
    fallback_used = False
    fallback_reason = None

    try:
        words = asyncio.run(_synth_async(full_text, out_mp3, voice, rate, pitch))
    except Exception as exc1:
        fallback_used = True
        fallback_reason = f"primary edge-tts failed: {exc1}"
        try:
            used_voice = fallback_voice
            words = asyncio.run(_synth_async(full_text, out_mp3, fallback_voice, rate, pitch))
        except Exception as exc2:
            engine = "macos_say"
            used_voice = "Daniel"
            fallback_reason = f"edge-tts failed ({exc2}); switched to offline macOS say (Daniel)"
            duration, flat_words, scene_timings = _synth_macos_say_per_scene(scenes, out_mp3, mac_voice=used_voice)
            return {
                "engine": engine,
                "voice": used_voice,
                "fallback_used": True,
                "fallback_reason": fallback_reason,
                "rate": "182 wpm",
                "pitch": "+0Hz",
                "duration_sec": round(duration, 3),
                "word_boundary_events": len(flat_words),
                "words": flat_words,
                "scene_timings": scene_timings,
                "audio_file": out_mp3.name,
            }

    duration = _probe_duration(out_mp3)
    scene_timings = _align_scenes_to_words(scenes, words, duration)
    flat_words: list[dict[str, Any]] = []
    for st in scene_timings:
        for w in st["words"]:
            flat_words.append(w)

    return {
        "engine": engine,
        "voice": used_voice,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "rate": rate,
        "pitch": pitch,
        "duration_sec": round(duration, 3),
        "word_boundary_events": len(words),
        "words": flat_words,
        "scene_timings": scene_timings,
        "audio_file": out_mp3.name,
    }

"""Keep source punctuation and add breathing room between spoken words."""
from __future__ import annotations

import re
import subprocess
import wave
from pathlib import Path


def trim_opening(audio, words, ffmpeg):
    """Trim only leading silence, keeping word boundaries synchronized."""
    if not words:
        raise ValueError("Narration has no word timings")
    shift = max(0.0, float(words[0]["start"]) - .1)
    if shift <= .001:
        return audio, words
    destination = Path(audio).with_name(Path(audio).stem + "-immediate.wav")
    subprocess.run([ffmpeg, "-y", "-ss", f"{shift:.6f}", "-i", str(audio), "-c:a", "pcm_s16le", str(destination)],
                   check=True, capture_output=True)
    return destination, [{**word, "start": max(0, word["start"] - shift), "end": word["end"] - shift} for word in words]


def punctuated_words(text: str, words: list[dict], scenes: list[dict]) -> list[dict]:
    from tools.video_briefing import normalized
    if not words or normalized("".join(w["text"] for w in words)) != normalized(text):
        raise ValueError("Speech metadata does not cover the complete script")
    positions = [m.start() for m in re.finditer(r"\w", text)]
    scene_ends, total = set(), 0
    for scene in scenes:
        total += len(normalized(scene["narration"]))
        scene_ends.add(total)
    result, offset, previous_separated = [], 0, True
    for word in words:
        length = len(normalized(word["text"]))
        if not length:
            # Providers also emit standalone punctuation/whitespace markers.
            # Punctuation is restored from the script below, and the complete
            # normalized transcript was checked above. Keep the audio intact;
            # these markers carry no spoken letters or digits to align.
            continue
        end = offset + length
        stop = positions[end] if end < len(positions) else len(text)
        display = text[positions[offset]:stop].strip()
        # A decimal or abbreviation inside a word isn't a sentence boundary.
        separated = end == len(positions) or bool(re.search(r"\s", text[positions[end - 1] + 1:stop]))
        pause = 0.0
        if separated:
            if end in scene_ends:
                pause = 0.48
            elif re.search(r'[.!?][\"\u201d\u2019\)]*$', display):
                pause = 0.32
            elif re.search(r'[,;:\u2014][\"\u201d\u2019\)]*$', display):
                pause = 0.16
        if result and not previous_separated:
            # Providers can split decimals, contractions and hyphenated words.
            # Keep the original spelling as one subtitle/timing unit.
            result[-1].update(text=result[-1]["text"] + display, end=word["end"], pause_after=pause)
        else:
            result.append({**word, "text": display, "pause_after": pause})
        offset = end
        previous_separated = separated
    return result


def apply_syntax_pauses(audio: Path, words: list[dict], destination: Path, ffmpeg: str) -> list[dict]:
    """Extend existing silence, preserving all speech at its original speed.

    Decode once to PCM. Insert zeros in word-boundary gaps, then shift the speech
    timestamps by exactly the inserted samples. Already adequate gaps are kept.
    """
    raw = destination.with_suffix(".source.wav")
    subprocess.run([ffmpeg, "-y", "-i", str(audio), "-ac", "1", "-ar", "24000",
                    "-c:a", "pcm_s16le", str(raw)], check=True, capture_output=True)
    try:
        with wave.open(str(raw), "rb") as source:
            params = source.getparams()
            data = source.readframes(source.getnframes())
        sample_rate, width = params.framerate, params.sampwidth * params.nchannels
        total_frames = len(data) // width
        insertions, cursor, shifted, shift = [], 0, [], 0
        for i, word in enumerate(words):
            end = round(word["end"] * sample_rate)
            next_start = round(words[i + 1]["start"] * sample_rate) if i + 1 < len(words) else total_frames
            if end < 0 or end > total_frames or next_start < end:
                raise ValueError("Invalid or overlapping speech timestamps")
            shifted.append({**word, "start": word["start"] + shift / sample_rate,
                            "end": word["end"] + shift / sample_rate})
            missing = max(0, round(word.get("pause_after", 0) * sample_rate) - (next_start - end))
            if missing:
                # Use the middle of the existing silent gap, away from speech.
                position = (end + next_start) // 2
                insertions.extend([data[cursor * width:position * width], b"\0" * (missing * width)])
                cursor = position
                shift += missing
        insertions.append(data[cursor * width:])
        with wave.open(str(destination), "wb") as target:
            target.setparams(params)
            target.writeframes(b"".join(insertions))
        return shifted
    finally:
        raw.unlink(missing_ok=True)

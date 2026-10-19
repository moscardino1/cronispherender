"""Reuse exact narration and word timing after a downstream media failure."""
import hashlib
import json
from pathlib import Path


def _key(text, voice):
    root = Path(__file__).parent
    return hashlib.sha256((text + "\n" + voice).encode() +
        (root / "narration_pacing.py").read_bytes() + (root / "video_briefing.py").read_bytes()).hexdigest()


def load(folder, text, voice, *, stem="narration"):
    path, audio = folder / f"{stem}_cache.json", folder / f"{stem}.wav"
    try:
        record = json.loads(path.read_text())
        words = record["words"]
        if (audio.is_symlink() or record["key"] != _key(text, voice)
                or record["audio_sha256"] != hashlib.sha256(audio.read_bytes()).hexdigest()
                or not isinstance(words, list) or not words
                or any(not isinstance(w, dict) or not isinstance(w.get("text"), str)
                       or type(w.get("start")) not in (int, float) or type(w.get("end")) not in (int, float)
                       or not 0 <= w["start"] < w["end"] for w in words)):
            return None
        return audio, words
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(folder, text, voice, audio, words, *, stem="narration"):
    record = {"key": _key(text, voice), "audio_sha256": hashlib.sha256(audio.read_bytes()).hexdigest(), "words": words}
    path = folder / f"{stem}_cache.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record))
    temporary.replace(path)

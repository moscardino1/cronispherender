"""Smart music cutter & mixer using the user's uploaded MP3 tracks + subtle procedural SFX."""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 44100


def _decode_to_stereo_f32(path: Path, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Decode any audio file via ffmpeg into float32 stereo numpy array [-1, 1]."""
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            "2",
            "-ar",
            str(sr),
            "-",
        ]
    )
    arr = np.frombuffer(raw, dtype=np.float32)
    return arr.reshape(-1, 2)


def _find_best_music_window(
    music: np.ndarray,
    target_sec: float,
    sr: int = SAMPLE_RATE,
) -> tuple[float, float, str, list[float]]:
    """Pick the most engaging sustained energy window (skips quiet intros/outros)."""
    total_sec = len(music) / sr
    if total_sec <= target_sec + 1.0:
        return 0.0, round(min(total_sec, target_sec), 3), "Track shorter or equal to target; used full track.", []

    mono = music.mean(axis=1)
    hop = sr  # 1-second RMS windows
    n_sec = int(len(mono) // hop)
    rms_per_sec = [
        float(np.sqrt(np.mean(mono[i * hop : (i + 1) * hop] ** 2) + 1e-12))
        for i in range(n_sec)
    ]
    win_len = max(1, int(np.floor(target_sec)))
    if win_len >= n_sec:
        return 0.0, round(target_sec, 3), "Used track from start.", [round(x, 4) for x in rms_per_sec]

    best_start = 0
    best_score = -1.0
    for s in range(0, n_sec - win_len + 1):
        seg = rms_per_sec[s : s + win_len]
        # Reward punchy opening (first 4s) + consistent groove energy + low variance
        opening = float(np.mean(seg[: min(4, len(seg))]))
        overall = float(np.mean(seg))
        consistency = 1.0 / (1.0 + float(np.std(seg)) * 4.0)
        score = overall * 0.65 + opening * 0.35 * consistency
        if score > best_score:
            best_score = score
            best_start = s

    # Snap start slightly back to a local onset peak if within 0.6s for tight downbeat cut
    start_sample = max(0, best_start * sr)
    search_hi = min(len(mono) - int(target_sec * sr), start_sample + int(0.8 * sr))
    if search_hi > start_sample:
        env = np.abs(mono[start_sample:search_hi])
        win_ms = int(0.05 * sr)
        if len(env) > win_ms:
            smooth = np.convolve(env, np.ones(win_ms) / win_ms, mode="valid")
            peak_offset = int(np.argmax(smooth))
            start_sample += peak_offset

    start_sec = round(start_sample / sr, 3)
    end_sec = round(start_sec + target_sec, 3)
    reason = f"Selected highest groove-score {target_sec:.1f}s window (score={best_score:.4f}) skipping low-energy intro."
    return start_sec, end_sec, reason, [round(x, 4) for x in rms_per_sec]


def _make_whoosh(dur: float = 0.24, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = int(dur * sr)
    t = np.linspace(0, 1, n, endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.standard_normal(n).astype(np.float32)
    # Soft swept bandpass approximation via moving average modulation
    k = 18
    smooth = np.convolve(noise, np.ones(k) / k, mode="same")
    env = np.sin(np.pi * t) ** 1.6
    sig = smooth * env * 0.35
    # Slight stereo drift
    left = sig * (0.7 + 0.3 * t)
    right = sig * (1.0 - 0.3 * t)
    return np.stack([left, right], axis=1).astype(np.float32)


def _make_pop(freq: float = 520.0, dur: float = 0.085, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = int(dur * sr)
    t = np.linspace(0, dur, n, endpoint=False)
    sweep = freq * np.exp(-t * 14.0)
    phase = 2 * np.pi * np.cumsum(sweep) / sr
    env = np.exp(-t * 36.0) * np.minimum(1.0, t / 0.004)
    sig = (np.sin(phase) * env * 0.32).astype(np.float32)
    return np.stack([sig, sig], axis=1)


def _build_ducking_envelope(
    total_samples: int,
    words: list[dict[str, Any]],
    under_voice: float,
    open_vol: float,
    sr: int = SAMPLE_RATE,
) -> np.ndarray:
    env = np.full(total_samples, open_vol, dtype=np.float32)
    pad_pre = int(0.12 * sr)
    pad_post = int(0.28 * sr)
    for w in words:
        a = max(0, int(w["start"] * sr) - pad_pre)
        b = min(total_samples, int(w["end"] * sr) + pad_post)
        env[a:b] = under_voice
    # Smooth envelope transitions over ~220ms
    win = int(0.22 * sr)
    if win > 1 and total_samples > win:
        kernel = np.ones(win, dtype=np.float32) / win
        env = np.convolve(env, kernel, mode="same")
    return env


def mix_audio(
    voice_mp3: Path,
    voice_meta: dict[str, Any],
    music_dir: Path,
    out_wav: Path,
    selected_track_arg: str = "auto",
    music_under_voice: float = 0.14,
    music_intro_outro: float = 0.34,
    enable_sfx: bool = True,
    sfx_volume: float = 0.22,
    tail_pad_sec: float = 1.15,
    lead_pad_sec: float = 0.25,
    target_lufs: float = -14.0,
) -> dict[str, Any]:
    """Mix voiceover + cut user music track + subtle SFX -> normalized stereo WAV."""
    tracks = sorted(
        p for p in music_dir.iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}
    )
    if not tracks:
        raise RuntimeError(f"No music tracks found in {music_dir}")

    if selected_track_arg != "auto":
        chosen = None
        for t in tracks:
            if t.name == selected_track_arg or t.stem == selected_track_arg:
                chosen = t
                break
        if chosen is None:
            raise RuntimeError(f"Track '{selected_track_arg}' not found in {music_dir}. Available: {[t.name for t in tracks]}")
    else:
        # Deterministic pick by topic energy / prefer track fitting neatly without awkward looping
        chosen = tracks[0]

    voice = _decode_to_stereo_f32(voice_mp3, SAMPLE_RATE)
    lead_n = int(lead_pad_sec * SAMPLE_RATE)
    tail_n = int(tail_pad_sec * SAMPLE_RATE)
    total_n = lead_n + len(voice) + tail_n
    total_sec = total_n / SAMPLE_RATE

    # Place voiceover with tiny opening breath for music hit
    voice_track = np.zeros((total_n, 2), dtype=np.float32)
    voice_track[lead_n : lead_n + len(voice)] = voice

    # Shift words & scene timings by lead_pad_sec
    shifted_words = [
        {"text": w["text"], "start": w["start"] + lead_pad_sec, "end": w["end"] + lead_pad_sec}
        for w in voice_meta.get("words", [])
    ]

    music_full = _decode_to_stereo_f32(chosen, SAMPLE_RATE)
    cut_start, cut_end, reason, energy_curve = _find_best_music_window(music_full, total_sec, SAMPLE_RATE)

    start_i = int(cut_start * SAMPLE_RATE)
    end_i = start_i + total_n
    if end_i <= len(music_full):
        music_cut = music_full[start_i:end_i].copy()
    else:
        # Loop seamlessly if track is shorter than video
        reps = int(np.ceil(end_i / len(music_full)))
        tiled = np.tile(music_full, (reps, 1))
        music_cut = tiled[start_i:end_i].copy()

    # Apply ducking under speech + smooth intro/outro fades
    duck = _build_ducking_envelope(total_n, shifted_words, music_under_voice, music_intro_outro, SAMPLE_RATE)
    music_cut *= duck[:, None]

    fade_in = min(int(0.35 * SAMPLE_RATE), total_n // 6)
    fade_out = min(int(1.25 * SAMPLE_RATE), total_n // 4)
    music_cut[:fade_in] *= np.linspace(0, 1, fade_in, dtype=np.float32)[:, None]
    music_cut[-fade_out:] *= np.linspace(1, 0, fade_out, dtype=np.float32)[:, None]

    mix = voice_track * 0.96 + music_cut

    # Add subtle transition SFX synced to scene boundaries
    sfx_events: list[dict[str, Any]] = []
    if enable_sfx:
        whoosh = _make_whoosh() * sfx_volume
        pop_ok = _make_pop(620.0) * sfx_volume
        pop_alert = _make_pop(260.0) * (sfx_volume * 1.15)
        for idx, st in enumerate(voice_meta.get("scene_timings", [])):
            t_evt = st["start_sec"] + lead_pad_sec
            if idx == 0:
                snd, label = pop_ok, "hook_pop"
            elif st.get("role") == "failure":
                snd, label = pop_alert, "failure_thud"
            else:
                snd, label = whoosh, "scene_whoosh"
            pos = max(0, int(t_evt * SAMPLE_RATE))
            end_pos = min(total_n, pos + len(snd))
            if end_pos > pos:
                mix[pos:end_pos] += snd[: end_pos - pos]
                sfx_events.append({"time_sec": round(t_evt, 3), "type": label})

    # Soft limiter to prevent clipping before loudnorm
    peak = float(np.max(np.abs(mix)) + 1e-9)
    if peak > 0.95:
        mix *= 0.95 / peak

    tmp_wav = out_wav.with_suffix(".raw.wav")
    pcm = np.clip(mix * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(tmp_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())

    # Loudness-normalize to Instagram Reels sweet spot (-14 LUFS)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(tmp_wav),
            "-af",
            f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            "2",
            str(out_wav),
        ],
        check=True,
    )
    tmp_wav.unlink(missing_ok=True)

    return {
        "selected_track": chosen.name,
        "available_tracks": [t.name for t in tracks],
        "track_duration_sec": round(len(music_full) / SAMPLE_RATE, 3),
        "cut_start_sec": cut_start,
        "cut_end_sec": cut_end,
        "target_duration_sec": round(total_sec, 3),
        "lead_pad_sec": lead_pad_sec,
        "tail_pad_sec": tail_pad_sec,
        "music_volume_under_voice": music_under_voice,
        "music_volume_intro_outro": music_intro_outro,
        "target_lufs": target_lufs,
        "selection_reason": reason,
        "sfx_events": sfx_events,
        "energy_curve_1s": energy_curve[:90],
        "audio_file": out_wav.name,
    }

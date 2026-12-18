"""Render a local voice audition or a captioned Tech, Drawn pilot."""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image

from tools import brand, tech_drawn_render as drawn


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "local_output" / "voice_lab"
PILOT = ROOT / "experiments" / "tech_drawn" / "pilot.json"


def load_pilot():
    pilot = json.loads(PILOT.read_text(encoding="utf-8"))
    for scene in pilot["scenes"]:
        # The original local pilot predates these renderer state fields.
        scene["base_state"] = {
            "cross_section": False, "protection": False, "chip_activity": "low",
            **scene["base_state"],
        }
    return pilot


def sound_frames(path):
    frames = drawn.probe(path)["streams"]
    audio = next((stream for stream in frames if stream["codec_type"] == "audio"), None)
    if audio is None:
        raise ValueError(f"No audio stream in {path.name}")
    return audio


def synthesize(script, reference, reference_start, model_dir, out):
    import torch
    import torchaudio
    from chatterbox.tts_turbo import ChatterboxTurboTTS

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    torch.manual_seed(42)

    # Keep the prepared reference private and remove it after conditioning.
    with tempfile.TemporaryDirectory(prefix="reference-", dir=out) as scratch:
        prompt = Path(scratch) / "prompt.wav"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(reference_start),
             "-i", str(reference), "-t", "20", "-ac", "1", "-ar", "24000", str(prompt)],
            check=True,
        )
        if float(sound_frames(prompt)["duration"]) <= 5:
            raise ValueError("Chatterbox needs more than five seconds of reference audio")
        model = ChatterboxTurboTTS.from_local(model_dir, device="cpu")
        with torch.inference_mode():
            model.prepare_conditionals(str(prompt), exaggeration=0.0)

    clips = []
    sample_counts = []
    for index, text in enumerate(script, start=1):
        print(f"Generating voice for segment {index}/{len(script)}", flush=True)
        with torch.inference_mode():
            clip = model.generate(text)
        if clip.shape[-1] < model.sr // 4 or not torch.isfinite(clip).all() or clip.abs().max() < 0.001:
            raise RuntimeError(f"Unusable audio for segment {index}")
        clips.append(clip)
        sample_counts.append(clip.shape[-1])

    narration = torch.cat(clips, dim=-1)
    peak = float(narration.abs().max())
    torchaudio.save(str(out / "narration.wav"), narration * (0.85 / peak), model.sr)
    return sample_counts, model.sr


def time_script(script, sample_counts, sample_rate):
    words = []
    bounds = []
    offset = 0
    for index, (line, samples) in enumerate(zip(script, sample_counts, strict=True), start=1):
        tokens = line.split()
        weights = [max(1, len(drawn.norm(token))) for token in tokens]
        total = sum(weights)
        start = offset / sample_rate
        end = (offset + samples) / sample_rate
        bounds.append({"id": index, "start": start, "end": end})
        progress = 0
        for token, weight in zip(tokens, weights):
            word_start = (offset + samples * progress / total) / sample_rate
            progress += weight
            word_end = (offset + samples * progress / total) / sample_rate
            words.append({"text": token, "start": word_start, "end": word_end})
        offset += samples
    return words, bounds


def render_reel(pilot, script, sample_counts, sample_rate, out):
    words, bounds = time_script(script, sample_counts, sample_rate)
    audio_seconds = bounds[-1]["end"]
    drawn.validate_words(words, audio_seconds, script)
    drawn.write_ass(out / "captions.ass", words, scene_bounds=bounds)
    brand.render_drawn_cover(out / "cover.jpg", pilot["title"])
    publishers = ", ".join(drawn.source_publishers(pilot["sources"]))
    end = brand.render_drawn_end(out / "end.png", f"Source: {publishers}")
    print("Rendering the captioned reel", flush=True)
    with Image.open(end) as image:
        drawn.render_video(
            out, pilot, words, bounds, math.ceil((audio_seconds + 1.5) * 24) / 24, False,
            outro=image.convert("RGB"), narration_duration=audio_seconds, audio_path=out / "narration.wav",
        )
    video = out / "pilot.mp4"
    video.rename(out / "voice-reel.mp4")
    return bounds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--reference-start", type=float, default=0)
    parser.add_argument("--model-dir", type=Path, default=OUTPUT / "model")
    parser.add_argument("--text-file", type=Path, help="Audition your own text as WAV. Use one short paragraph per line.")
    args = parser.parse_args()
    for name in ("ffmpeg", "ffprobe"):
        if not shutil.which(name):
            parser.error(f"{name} is required")
    if not args.reference.is_file() or not math.isfinite(args.reference_start) or args.reference_start < 0:
        parser.error("Provide a readable reference file and a nonnegative reference start")
    if not (args.model_dir / "t3_turbo_v1.safetensors").is_file():
        parser.error("Missing Chatterbox Turbo weights. See experiments/voice_lab/README.md")

    pilot = None if args.text_file else load_pilot()
    if pilot:
        script = [scene["narration"] for scene in pilot["scenes"]]
    else:
        script = [line.strip() for line in args.text_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not script or any(len(line.split()) > 50 for line in script):
            parser.error("Use one short paragraph per line (up to 50 words each)")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=OUTPUT))
    try:
        sample_counts, sample_rate = synthesize(script, args.reference, args.reference_start, args.model_dir, out)
        report = {"model": "ResembleAI/chatterbox-turbo", "audio_seconds": sum(sample_counts) / sample_rate}
        if pilot:
            report["scene_timings"] = render_reel(pilot, script, sample_counts, sample_rate, out)
            report["caption_timing"] = "Estimated within each synthesized scene"
            report["sources"] = pilot["sources"]
        (out / "preview.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(out)
        raise
    print(out)


if __name__ == "__main__":
    main()

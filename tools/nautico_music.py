"""Final White Story audio mux for a privately approved Nautico v2 kit."""
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import re
import subprocess
from tempfile import TemporaryDirectory

VERSION = "nautico-v2"
TRACKS = ("mgltng", "HIL V", "Resorting")
MISSING = "MUSIC_NOT_APPLIED"
MANIFEST = "nautico.json"
FILES = {MANIFEST: 4096, **{f"{name}.wav": 16_000_000 for name in TRACKS}}


def choose(windows, seconds, last_track=None):
    eligible = [name for name in TRACKS if windows[name]["end"] - windows[name]["start"] >= seconds]
    if not eligible:
        return None
    name = random.choice([name for name in eligible if name != last_track] or eligible)
    window = windows[name]
    remaining_ms = max(0, math.floor((window["end"] - window["start"] - seconds) * 1000))
    offset = window["start"] + random.randrange(remaining_ms + 1) / 1000
    return {"version": VERSION, "track": name, "offset": round(offset, 6), "source_sha256": window["sha256"]}


def valid_pick(pick):
    return (isinstance(pick, dict) and set(pick) == {"version", "track", "offset", "source_sha256"}
            and pick["version"] == VERSION and pick["track"] in TRACKS
            and type(pick["offset"]) in {int, float} and 0 <= pick["offset"] < 86400
            and isinstance(pick["source_sha256"], str) and re.fullmatch("[a-f0-9]{64}", pick["source_sha256"]))


def limiter_filters(ffmpeg):
    base = 'alimiter=limit=0.794328:attack=5:release=50:level=false'
    help_result = subprocess.run([ffmpeg, '-hide_banner', '-h', 'filter=alimiter'],
                                 check=True, capture_output=True, text=True, timeout=10)
    if re.search(r'^\s+latency\s+<boolean>', help_result.stdout, re.M):
        return base + ':latency=true'
    # Jammy's FFmpeg 4.4 has the same limiter but no latency switch. At 48 kHz
    # its five-millisecond buffer delays 239 samples. Flush the tail, then
    # remove exactly that delay and reset timestamps to match the dry voice.
    return ('aresample=48000,apad=pad_len=239,' + base
            + ',atrim=start_sample=239,asetpts=PTS-STARTPTS')


def apply(video, seconds, ffmpeg, ffprobe, *, kit=None, last_track=None, tail_seconds=0):
    """Copy the video stream and preserve the existing dry voice's timing."""
    if kit is None:
        return MISSING
    from tools.hot_white_staging import unpack
    with TemporaryDirectory(prefix="cronisphere-nautico-") as tmp:
        folder = Path(tmp)
        unpack(kit, folder, FILES, set(FILES))
        config = json.loads((folder / MANIFEST).read_text())
        if config.get("version") != VERSION or set(config.get("tracks", {})) != set(TRACKS):
            raise ValueError("Invalid Nautico v2 track list")
        windows = config["tracks"]
        for name, track in windows.items():
            path = folder / f"{name}.wav"
            available = float(subprocess.check_output([ffprobe, "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=duration", "-of", "csv=p=0", path], text=True))
            if (not 0 <= track["start"] < track["end"] <= available
                    or sha256(path.read_bytes()).hexdigest() != track["sha256"]):
                raise ValueError("Nautico excerpt does not match its approved window or digest")
        bed_seconds = seconds + tail_seconds
        pick = choose(windows, bed_seconds, last_track)
        if pick is None:
            return MISSING
        # Measure normalized dry speech and the selected excerpt independently.
        # Fresh Hot carries the same bed through its silent meme and question cards.
        music = folder / (pick["track"] + ".wav")
        dry_level = mean_level(ffmpeg, video, seconds)
        bed_level = mean_level(ffmpeg, music, bed_seconds, offset=pick["offset"])
        if not math.isfinite(dry_level) or not math.isfinite(bed_level):
            return MISSING
        gain = dry_level - bed_level - 18
        output = folder / "mixed.mp4"
        fade = min(.2, bed_seconds / 2)
        filters = (f"[1:a]atrim=duration={bed_seconds:.8f},asetpts=PTS-STARTPTS,volume={gain:.4f}dB,"
                   f"afade=t=out:st={bed_seconds - fade:.8f}:d={fade:.8f}[bed];"
                   "[0:a][bed]amix=inputs=2:duration=first:normalize=0,"
                   f"{limiter_filters(ffmpeg)}[mixed]")
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", video, "-ss", str(pick["offset"]), "-i", music,
                        "-filter_complex", filters, "-map", "0:v:0", "-map", "[mixed]", "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", output],
                       check=True, capture_output=True)
        # Both paths may live on different volumes. Move through the video directory.
        import shutil
        target = video.with_name("white-mixed.mp4")
        shutil.copyfile(output, target)
        target.replace(video)
        return pick


def mean_level(ffmpeg, path, seconds, *, offset=0):
    measurement = subprocess.run([ffmpeg, "-hide_banner", "-ss", str(offset), "-i", path, "-map", "0:a:0",
                                  "-t", str(seconds), "-af", "volumedetect", "-f", "null", "-"],
                                 capture_output=True, check=True, text=True)
    levels = re.findall(r"mean_volume: (-?[\d.]+|-inf) dB", measurement.stderr)
    return float(levels[-1]) if levels else float("-inf")

"""Re-render a local Tech Files artifact using its exact saved voice and clips."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from tools.brand import reel_voice
from tools.evening_render import digest, render_card_mode
from tools.news_card_plan import default_cards, style_name
from tools.news_card_visuals import XIAOMI_COPY
from tools.reel_speech import load

# The supplied Xiaomi bundle is an approved visual comparison, with explicit
# cuts and the exact existing MP3. These hashes do not authorize publication.
REFERENCE_HASHES = {
    "script.json": "92705e87da66b10ab607d81768236fd15cd8a86edddc75f53834abf6dff16de5",
    "speech_timing.json": "62ee36b1d439b9aa626a6042a603a32095319511e14499c81d87fc06da69a51e",
    "narration.mp3": "018acdef6b405d2f4c4f217498e4575577afaab2422c2558af9a4cc0e2086597",
    "still_grid.png": "c7d33c90cdfee52ab8ea555d429f8664f1db8cc18d7bfd1872ee6094d70f0ddb",
    "still_blank.png": "e289078e543a83540a3311af3fca7c9229a1f7c44afb12a7fb5f5653449d3bd3",
    "stock/pexels_4199353_grid_in_hand.mp4": "0dc913ad8c178023a540db095f4d24ead23afd67af30201122a166da8ac44bd3",
    "stock/pexels_6756650_gallery.mp4": "d8e38bf0b6cd3cec0547aa3dce389aea9e49c277507ad69bc6d88e4861efede9",
    "stock/pexels_8165878_blank_screen.mp4": "d9fc8fe5adf1631a9d76c2ee38c5dacaa377116e275045a0fe167f43ab6ae25b",
}


def verified_file(folder, name, expected=None):
    path = folder / name
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
        raise ValueError(f"Missing saved preview input: {name}")
    if expected is not None and digest(path) != expected:
        raise ValueError(f"Visual reference hash mismatch: {name}")
    return path


def _xiaomi_reference(folder, script):
    for name, expected in REFERENCE_HASHES.items():
        verified_file(folder, name, expected)
    script["cards"] = [
        {"kind": card["kind"], "text": text, "sentence_indexes": card["sentence_indexes"]}
        for card, text in zip(script["cards"], XIAOMI_COPY)
    ]
    script["caption"] = ("Xiaomi launched the 18 in China with the 18 Pro’s 200 MP main and telephoto cameras, "
                         "without the Pro models’ rear display. China starting price: 5,499 yuan (about US$825). "
                         "An international launch was not announced in the cited report.")
    return folder / "narration.mp3"


def preview(folder, out, *, style=None):
    folder, out = Path(folder).resolve(), Path(out).absolute()
    if out.suffix.lower() != ".mp4" or out.resolve().is_relative_to(folder):
        raise ValueError("Provide an MP4 output outside the saved input folder")
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg and FFprobe are required")
    path = verified_file(folder, "script.json")
    script = json.loads(path.read_text())
    if script.get("edition") != "tech_files":
        raise ValueError("Only Tech Files supports local news cards")
    script.update(pilot=True, card_style=style_name(style))
    words = json.loads(verified_file(folder, "speech_timing.json").read_text())
    reference = digest(path) == REFERENCE_HASHES["script.json"]
    if reference:
        audio = _xiaomi_reference(folder, script)
        words = [{**word, "text": word["word"]} for word in words]
    else:
        voice = reel_voice()
        key = f"edge/{voice['id']}/{voice['rate']}/{voice['pitch']}/tail0.2"
        saved = load(folder, script["narration"], key)
        if saved is None:
            raise ValueError("Missing or incompatible saved Andrew narration cache")
        audio, cached_words = saved
        from tools.video_briefing import normalized
        if [normalized(w["text"]) for w in words] != [normalized(w["text"]) for w in cached_words]:
            raise ValueError("Saved speech timing is incompatible with the narration cache")
        # The cache stores words before trim_opening. The timing export is
        # written after that deterministic shift.
        shift = max(0, cached_words[0]["start"] - .1)
        if any(abs(w[key] - max(0, saved[key] - shift)) > .004
               for w, saved in zip(words, cached_words) for key in ("start", "end")):
            raise ValueError("Saved speech timestamps do not match the recorded voice")
        if "cards" not in script:
            script["cards"] = default_cards(script["scenes"])
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="news-card-preview-", dir=out.parent) as temporary:
        work = Path(temporary)
        if not reference:
            if shift > .001:
                from tools.news_card_render import encoder
                trimmed = work / "narration.wav"
                encoder(ffmpeg, "-ss", f"{shift:.6f}", "-i", audio, "-c:a", "pcm_s16le", trimmed)
                audio = trimmed
        cuts = [0, 5.4, 11.4, 19.4, 24.0] if reference else None
        quality = render_card_mode(script, audio, words, work, ffmpeg, ffprobe, assets_folder=folder,
                                   cuts=cuts, visual_reference=reference)
        for source, suffix in (("reel_cover.jpg", ".cover.jpg"), ("card_plan.json", ".cards.json"),
                               ("video_quality.json", ".quality.json"), ("prepublish_qa.json", ".qa.json"),
                               ("caption.txt", ".caption.txt"), ("card_assets.json", ".assets.json"),
                               ("script.json", ".script.json")):
            (work / source).replace(out.with_suffix(suffix))
        (work / "evening-briefing.mp4").replace(out)
    return {"mp4": str(out), "cover": str(out.with_suffix(".cover.jpg")), "duration": quality["duration"],
            "visual_reference": reference}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--style", choices=("plain", "white"))
    args = parser.parse_args()
    print(json.dumps(preview(args.folder, args.out, style=args.style)))


if __name__ == "__main__":
    main()

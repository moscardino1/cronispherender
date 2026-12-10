"""Re-render a local Tech Files artifact using its exact saved voice and clips."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from tools.brand import reel_voice
from tools.evening_render import digest, footage_scene_plan, render_card_mode
from tools.news_card_plan import can_review_meme, default_cards, style_name
from tools.reel_speech import load
from tools.tech_video_editor import digest as scene_digest, policy_digest
from tools.tech_video_review import require_frame_verdict, source_review_bar
from tools.video_briefing import align_scenes
from tools.youtube_daily import _media_duration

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
    by_name = {name.split("_")[1]: folder / name for name in REFERENCE_HASHES if name.startswith("stock/")}
    stock = []
    for ident, author, still in (
        ("6756650", "Joshua", None),
        ("8165878", "Pexels contributor (fixture credit)", "still_blank.png"),
        ("8165878", "Pexels contributor (fixture credit)", None),
        ("4199353", "Pexels contributor (fixture credit)", "still_grid.png"),
    ):
        stock.append((by_name[ident], {"stock_provider": "pexels", "stock_remote_id": ident,
                      "stock_url": f"https://www.pexels.com/video/{ident}/", "stock_author": author,
                      "stock_license": "Pexels License", "stock_license_url": "https://www.pexels.com/license/",
                      **({"reference_still": str(folder / still)} if still else {})}))
    script["cards"] = [
        {"kind": card["kind"], "text": card["display_text"], "sentence_indexes": card["sentence_indexes"],
         "still_indexes": stills}
        for card, stills in zip(script["cards"], ([3], [3], [1], [1]))
    ]
    return folder / "narration.mp3", stock


def _reviewed_stock(folder, script, words, duration):
    stock = []
    for index, scene in enumerate(align_scenes(script, words, duration)):
        stem = f"stock/clip_{index:02d}"
        path = verified_file(folder, stem + ".mp4")
        meta = json.loads(verified_file(folder, stem + ".json").read_text())
        meta.pop("reference_still", None)
        report = json.loads(verified_file(folder, stem + ".review.json").read_text())
        _, visual = footage_scene_plan(script, scene, index)
        if (report.get("media_sha256") != digest(path) or report.get("scene_sha256") != scene_digest(visual)
                or report.get("policy_sha256") != policy_digest() or not report.get("frame_models")):
            raise ValueError(f"Saved review is missing or stale for stock scene {index + 1}")
        require_frame_verdict(report["verdict"], [f["at_seconds"] for f in report["frames"]], index,
                              stage="source", bar=source_review_bar({**meta, "visual_review": report}, index))
        stock.append((path, meta))
    return stock


def _safe_cards(script):
    if "cards" not in script:
        script["cards"] = default_cards(script["scenes"])
        return
    memo = script.get("card_meme_review", {})
    proposal = memo.get("proposal")
    for card in script["cards"]:
        if card.get("kind") != "meme":
            continue
        if not (memo.get("supported") is True and isinstance(proposal, dict)
                and proposal.get("text") == card.get("text") and can_review_meme(proposal, script["sources"])):
            # Revert the visual to sourced narration without changing the audio
            # or the sentence-index span.
            from tools.spoken_text import complete_sentences

            card.update(kind="big_number", text=complete_sentences(script["narration"])[card["sentence_indexes"][0]])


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
        audio, stock = _xiaomi_reference(folder, script)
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
        _safe_cards(script)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="news-card-preview-", dir=out.parent) as temporary:
        work = Path(temporary)
        if not reference:
            if shift > .001:
                from tools.news_card_render import encoder
                trimmed = work / "narration.wav"
                encoder(ffmpeg, "-ss", f"{shift:.6f}", "-i", audio, "-c:a", "pcm_s16le", trimmed)
                audio = trimmed
            stock = _reviewed_stock(folder, script, words, _media_duration(audio, ffprobe))
        cuts = [0, 5.4, 11.4, 19.4, 24.0] if reference else None
        quality = render_card_mode(script, audio, words, work, ffmpeg, ffprobe, stock=stock,
                                   cuts=cuts, visual_reference=reference)
        for source, suffix in (("reel_cover.jpg", ".cover.jpg"), ("card_plan.json", ".cards.json"),
                               ("video_quality.json", ".quality.json"), ("prepublish_qa.json", ".qa.json")):
            (work / source).replace(out.with_suffix(suffix))
        (work / "evening-briefing.mp4").replace(out)
    return {"mp4": str(out), "cover": str(out.with_suffix(".cover.jpg")), "duration": quality["duration"],
            "visual_reference": reference}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--style", choices=("plain", "tabloid"))
    args = parser.parse_args()
    print(json.dumps(preview(args.folder, args.out, style=args.style)))


if __name__ == "__main__":
    main()

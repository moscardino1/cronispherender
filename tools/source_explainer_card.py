"""Source-bound Hot cards, for missing media or intentional editorial number beats."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

KIND = "source_explainer_card"
LABEL = "SOURCE EXPLAINER"
MAX_SCENES = 4
MAX_FILE_BYTES = 2_000_000
MAX_TOTAL_BYTES = 8_000_000


def evidence_rows(scene, sources):
    by_id = {source.get("id"): source for source in sources if source.get("id")}
    rows = []
    for ref in scene.get("evidence", []):
        source = by_id.get(ref.get("source_id")) if isinstance(ref, dict) else None
        quote = ref.get("quote", "") if isinstance(ref, dict) else ""
        if source and isinstance(quote, str) and quote and quote in source.get("text", ""):
            rows.append({"source_id": source["id"], "publisher": source["newsroom"], "quote": quote})
    return rows


def prepare(script, scene, index, folder, *, intentional=False):
    from PIL import Image
    from tools import white_story
    from tools.evening_render import digest

    rows = evidence_rows(scene, script.get("sources", []))
    if not rows or not scene.get("narration", "").strip():
        return None
    path = Path(folder) / f"source_explainer_{index}.png"
    image = Image.new("RGBA", white_story.SIZE, "#FBFAF5")
    white_story.card(image, LABEL, (72, 235, 525, 315), background=white_story.BLUE,
                     ink="white", size=43, role="mono")
    white_story.card(image, scene["narration"], (72, 430, 1000, 1340),
                     background="#141414", ink="white", size=72, role="headline")
    publishers = "; ".join(dict.fromkeys(row["publisher"] for row in rows))
    white_story.card(image, "SOURCE: " + publishers, (72, 1695, 1000, 1810),
                     background="white", ink="#141414", size=30, role="mono")
    image.save(path)
    record = {"scene": index, "kind": KIND, "narration": scene["narration"],
              "evidence": rows, "card_sha256": digest(path)}
    reason = "editorial_number" if intentional else "video_and_photo_unavailable"
    print(f"WHITE_EXPLAINER_CARD scene={index} outcome=selected reason={reason}", flush=True)
    return KIND, path, record


def validate(scene, sources, record, index, path=None):
    rows = evidence_rows(scene, sources)
    expected = {"scene": index, "kind": KIND, "narration": scene.get("narration"), "evidence": rows}
    card_sha = record.get("card_sha256", "")
    if (not rows or record.get("scene") != expected["scene"] or record.get("kind") != KIND
            or record.get("narration") != expected["narration"] or record.get("evidence") != rows
            or len(card_sha) != 64 or any(char not in "0123456789abcdef" for char in card_sha)
            or path is not None and (not Path(path).is_file()
                or sha256(Path(path).read_bytes()).hexdigest() != card_sha)):
        raise ValueError("Source explainer card differs from checked narration or exact cited evidence")


def _declared_names(quality):
    if not isinstance(quality, dict):
        raise ValueError("Source card archive quality record is invalid")
    visuals = quality.get("scene_visuals")
    if not isinstance(visuals, list):
        raise ValueError("Source card archive declarations are unavailable")
    names = {}
    for item in visuals:
        if not isinstance(item, dict) or item.get("kind") != KIND:
            continue
        index, card_sha = item.get("scene"), item.get("card_sha256")
        if (type(index) is not int or not 0 <= index < MAX_SCENES or index in names
                or not isinstance(card_sha, str) or len(card_sha) != 64
                or any(char not in "0123456789abcdef" for char in card_sha)):
            raise ValueError("Invalid source card archive declaration")
        names[index] = (f"source_explainer_{index}.png", card_sha)
    return names


def archive_limits_from_quality(quality):
    return {filename: MAX_FILE_BYTES for filename, _ in _declared_names(quality).values()}


def archive_limits(folder):
    folder = Path(folder)
    files = list(folder.glob("source_explainer_*.png"))
    quality_path = folder / "video_quality.json"
    if not quality_path.is_file():
        if files:
            raise ValueError("Undeclared source card sidecar")
        return {}
    quality = json.loads(quality_path.read_text())
    declared = _declared_names(quality)
    expected = {filename for filename, _ in declared.values()}
    if {path.name for path in files} != expected:
        raise ValueError("Source card sidecars differ from checked quality declarations")
    total = 0
    for index, (filename, expected_sha) in declared.items():
        path = folder / filename
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_FILE_BYTES:
            raise ValueError(f"Invalid source card sidecar for scene {index}")
        total += path.stat().st_size
        if sha256(path.read_bytes()).hexdigest() != expected_sha:
            raise ValueError(f"Source card sidecar digest mismatch for scene {index}")
    if total > MAX_TOTAL_BYTES:
        raise ValueError("Source card sidecars exceed their total byte limit")
    return {filename: MAX_FILE_BYTES for filename in sorted(expected)}


def archive_limits_from_zip(pack):
    from tools.manual_reel_stage import LIMITS

    with ZipFile(pack) as archive:
        names = [entry.filename for entry in archive.infolist()]
        if len(names) != len(set(names)) or names.count("video_quality.json") != 1:
            raise ValueError("Source card archive quality record is missing or duplicated")
        quality_entry = archive.getinfo("video_quality.json")
        if (quality_entry.is_dir() or quality_entry.file_size > LIMITS["video_quality.json"]
                or quality_entry.external_attr >> 16 & 0o170000 == 0o120000):
            raise ValueError("Invalid source card archive quality record")
        quality = json.loads(archive.read("video_quality.json"))
    return archive_limits_from_quality(quality)


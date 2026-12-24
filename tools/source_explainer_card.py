"""Source-bound text fallback for Hot scenes after video and photo lookup fail."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

KIND = "source_explainer_card"
LABEL = "SOURCE EXPLAINER"


def evidence_rows(scene, sources):
    by_id = {source.get("id"): source for source in sources if source.get("id")}
    rows = []
    for ref in scene.get("evidence", []):
        source = by_id.get(ref.get("source_id")) if isinstance(ref, dict) else None
        quote = ref.get("quote", "") if isinstance(ref, dict) else ""
        if source and isinstance(quote, str) and quote and quote in source.get("text", ""):
            rows.append({"source_id": source["id"], "publisher": source["newsroom"], "quote": quote})
    return rows


def prepare(script, scene, index, folder):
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
    print(f"WHITE_EXPLAINER_CARD scene={index} outcome=selected reason=video_and_photo_unavailable", flush=True)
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


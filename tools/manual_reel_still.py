"""A labeled, rights-cleared still for a White Story beat without usable footage."""
from math import ceil
from pathlib import Path
from urllib.parse import urlsplit

from tools.evening_render import digest
from tools.reel_visuals import PEXELS_LICENSE, representative, reusable_license

KIND = "credited_still"
LABEL_BOX = (72, 1375, 680, 1448)
ZOOM = ("scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
        "zoompan=z='min(1.12,1+on*0.00045)':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':"
        "d={frames}:s=1080x1920:fps=25,setsar=1")


def evidence_subject_queries(scene):
    """Find a visible photo subject repeated in a spoken beat and its cited evidence."""
    import re
    from tools.white_footage import STOCK_NOUNS, WEAK_STOCK_NOUNS

    narration = str(scene.get("narration", "")).casefold()
    evidence = " ".join(str(ref.get("quote", "")) for ref in scene.get("evidence", [])
                        if isinstance(ref, dict)).casefold()
    candidates = []
    for noun in STOCK_NOUNS - WEAK_STOCK_NOUNS:
        pattern = r"\b" + re.escape(noun) + (r"\b" if noun.endswith("s") else r"(?:s|es)?\b")
        mention = re.search(pattern, narration)
        if mention and re.search(pattern, evidence):
            candidates.append((mention.start(), -len(noun), noun))
    return [(noun, (noun,)) for _, _, noun in sorted(candidates)[:3]]


def select(story, scene, index, folder, used, *, evidence_fallback=False):
    from dataclasses import replace
    from tools.white_footage import concrete_subject_plan, WHITE_METADATA_METHOD

    if not concrete_subject_plan(scene, method=WHITE_METADATA_METHOD):
        if not evidence_fallback or not (queries := evidence_subject_queries(scene)):
            print(f"WHITE_PHOTO_FALLBACK scene={index} outcome=unavailable reason=no_grounded_concrete_subject", flush=True)
            return None
        scene = {**scene, "visual_queries": queries}
        story = replace(story, visual_queries=queries)
        print(f"WHITE_PHOTO_FALLBACK scene={index} outcome=subject_planned query={queries[0][0]} "
              "source=spoken_cited_evidence", flush=True)
    return select_subject_photo(story, scene, index, folder, used)


def select_subject_photo(story, scene, index, folder, used):
    from tools.reel_visuals import ensure_story_photo

    try:
        path, photo = ensure_story_photo(story, folder, exclude_urls=used)
    except RuntimeError:
        return None
    if photo["source_url"] in used:
        return None
    record = {"scene": index, "kind": KIND, "stock_url": photo["source_url"], "stock_author": photo["author"],
              "stock_license": photo["license"], "stock_license_url": photo["license_url"],
              "stock_context": photo["context"], "photo": photo}
    validate(scene, record, index)
    used.add(photo["source_url"])
    return KIND, Path(path), record


def validate(scene, record, index, path=None):
    if not any(query == record.get("photo", {}).get("query")
               for query, _ in scene.get("visual_queries", [])):
        fallback_queries = evidence_subject_queries(scene)
        if fallback_queries:
            scene = {**scene, "visual_queries": fallback_queries}
    photo = record["photo"]
    source, file_url = (urlsplit(photo[key]) for key in ("source_url", "url"))
    pexels = (photo["provider"] == "Pexels" and source.hostname == "www.pexels.com"
              and source.path.startswith("/photo/") and file_url.hostname == "images.pexels.com"
              and photo["license"] == "Pexels License" and photo["license_url"] == PEXELS_LICENSE
              and photo["context"] == "Illustrative photo")
    commons = (photo["provider"] == "Wikimedia Commons" and source.hostname == "commons.wikimedia.org"
               and source.path.startswith("/wiki/File:") and file_url.hostname == "upload.wikimedia.org"
               and reusable_license(photo["license_url"]) and photo["context"] == "Archive photo")
    consistent = all(record[f"stock_{key}"] == photo[value] for key, value in (
        ("url", "source_url"), ("author", "author"), ("license", "license"),
        ("license_url", "license_url"), ("context", "context")))
    if (record.get("kind") != KIND or record.get("scene") != index or not (pexels or commons)
            or source.scheme != "https" or file_url.scheme != "https" or not consistent or not photo["author"]
            or not any(query == photo["query"] and representative(photo["description"], anchors)
                       for query, anchors in scene["visual_queries"])
            or path is not None and digest(path) != photo["sha256"]):
        raise ValueError("Still photo lacks exact subject, provenance or reuse rights")


def label(record):
    from PIL import Image
    from tools import white_story
    text = "ARCHIVE PHOTO" if record["stock_context"] == "Archive photo" else "ILLUSTRATIVE PHOTO"
    if record.get('locked_archive'):
        from tools.locked_reel_preview import PROFILE

        if record['locked_archive'] == PROFILE and record['stock_capture_date'] == '2024-10-13':
            text = '2024 ARCHIVE: BOOSTER'
    image = Image.new("RGBA", white_story.SIZE)
    white_story.card(image, text, LABEL_BOX, background=white_story.YELLOW, ink=white_story.INK, size=37)
    return image


def render(photo, audio, destination, seconds, ffmpeg):
    from tools.news_card_render import encoder

    # Keep a portrait crop and apply a slow, centered zoom to the real still.
    zoom = ZOOM.format(frames=ceil(seconds * 25))
    encoder(ffmpeg, "-i", photo, "-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-vf", zoom,
            "-t", seconds, "-c:v", "libx264", "-preset", "veryfast", "-threads", 2, "-pix_fmt", "yuv420p",
            "-c:a", "aac", destination)

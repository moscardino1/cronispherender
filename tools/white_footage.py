"""Provider-metadata evidence for narrowly scoped White desktop illustrations."""
import re
from urllib.parse import urlsplit

METHOD = "cleared_desktop_metadata_v1"
DEVICES = re.compile(r"\b(?:macbook|imac|macos|desktop|computer|laptop|workstation|monitor|screen)\b", re.I)
USE = re.compile(r"\b(?:us(?:e|es|ing)|working|typing|mouse|keyboard|cursor|navigation|coding|programming|software|agent control)\b", re.I)
REJECT = re.compile(r"\b(?:aircraft|aviation|airplanes?|planes?|parachut\w*|skydive\w*|skydiving|tarmac|parod\w*|meme|cgi|3d|animat\w*|synthetic|generated|screenshot|still|virtual reality)\b", re.I)
SHA = re.compile(r"[0-9a-f]{64}")


def evidence(scene, candidate):
    if scene.get("metadata_subject") != "desktop_workflow":
        return None

    def field(name, stored=None):
        return candidate.get(name) or candidate.get("stock_" + (stored or name)) or ""

    asset_id = str(field("remote_id"))
    source = urlsplit(field("source_url", "url"))
    video = urlsplit(field("video_url"))
    slug = source.path.rstrip("/").rsplit("/", 1)[-1]
    # The approved provider's video URL supplies the title. Search text and
    # caller descriptions can disqualify a clip but cannot establish evidence.
    title = slug.replace("-", " ")
    if (field("provider") != "pexels" or not asset_id.isascii() or not asset_id.isdigit()
            or source.scheme != "https" or source.netloc != "www.pexels.com"
            or not source.path.startswith("/video/") or not slug.endswith("-" + asset_id)
            or video.scheme != "https" or video.netloc not in {"videos.pexels.com", "www.pexels.com"}
            or not video.path.startswith(f"/video-files/{asset_id}/") or not video.path.endswith(".mp4")
            or field("title") != title
            or field("context") != "Illustrative footage" or not field("author")
            or field("license") != "Pexels License" or field("license_url") != "https://www.pexels.com/license/"
            or REJECT.search(title + " " + field("description"))):
        return None
    devices, uses = DEVICES.findall(title), USE.findall(title)
    if not devices or not uses:
        return None
    return {"method": METHOD, "provider": "pexels", "asset_id": asset_id,
            "matched_terms": sorted({word.casefold() for word in devices + uses}), "rejected_terms": []}


def require_evidence(scene, meta, index):
    from tools.tech_video_editor import digest, policy_digest
    from tools.tech_video_query_plan import provenance

    proof = evidence(scene, meta)
    review = meta["visual_review"]
    frames = review["frames"]
    seconds = scene["end"] - scene["start"]
    if (proof is None or review.get("metadata_evidence") != proof or review.get("stage") != "source"
            or review.get("scene") != index or review.get("scene_sha256") != digest(scene)
            or review.get("policy_sha256") != policy_digest() or "verdict" in review or "frame_models" in review
            or meta.get("below_bar") or not SHA.fullmatch(review.get("media_sha256") or "")
            or len(frames) != 3 or not all(SHA.fullmatch(f.get("frame_sha256") or "") for f in frames)
            or [f["at_seconds"] for f in frames] != [round(seconds * f, 3) for f in (.12, .5, .88)]
            or meta.get("query_provenance") != provenance(scene, index, meta["stock_query"], review)):
        raise ValueError("Invalid White desktop footage evidence")
    return {"scene": index, **proof}

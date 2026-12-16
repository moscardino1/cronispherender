"""Deterministic stock metadata checks and artifact evidence validation."""
import json
import re
from urllib.parse import urlsplit

from tools.openrouter_client import ReviewUnavailable
from tools.reel_delivery_policy import FOOTAGE_METADATA_HOLD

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


class FootageMetadataNoMatch(ReviewUnavailable):
    def __init__(self, scene):
        super().__init__(f"Scene {scene}: {FOOTAGE_METADATA_HOLD}")


def require_evidence(scene, meta, index):
    from tools.tech_video_editor import digest, policy_digest
    from tools.tech_video_query_plan import provenance

    review = meta["visual_review"]
    stored = review.get("metadata_evidence", {})
    if not isinstance(stored, dict):
        raise ValueError("Invalid footage metadata evidence")
    if stored.get("method") in METADATA_METHODS:
        proof, reason = metadata_decision(scene, meta, legacy=stored["method"] == LEGACY_METADATA_METHOD)
        if reason != "pass":
            raise ValueError(f"Invalid footage metadata evidence: {reason}")
    else:
        proof = evidence(scene, meta)
    frames = review["frames"]
    seconds = scene["end"] - scene["start"]
    if (proof is None or review.get("metadata_evidence") != proof or review.get("stage") != "source"
            or review.get("scene") != index or review.get("scene_sha256") != digest(scene)
            or review.get("policy_sha256") != policy_digest() or "verdict" in review or "frame_models" in review or "model" in review
            or meta.get("below_bar") or not SHA.fullmatch(review.get("media_sha256") or "")
            or len(frames) != 3 or not all(SHA.fullmatch(f.get("frame_sha256") or "") for f in frames)
            or [f["at_seconds"] for f in frames] != [round(seconds * f, 3) for f in (.12, .5, .88)]
            or meta.get("query_provenance") != provenance(scene, index, meta["stock_query"], review)):
        raise ValueError("Invalid footage metadata evidence")
    return {"scene": index, **proof}


METADATA_METHOD = "cleared_subject_metadata_v3"
LEGACY_METADATA_METHOD = "cleared_subject_metadata_v2"
METADATA_METHODS = {METADATA_METHOD, LEGACY_METADATA_METHOD}
AMBIGUOUS = {"ai", "app", "brand", "card", "device", "equipment", "max", "new", "one", "person",
             "plus", "pro", "screen", "software", "system", "technology", "thing", "use", "video", "work"}
LITERAL_BRANDS = {"alphabet", "amazon", "apple", "chrome", "edge", "meta", "safari", "skydive", "surface", "windows"}
DESKTOP_DEVICE = re.compile(r"\b(?:macbook|imac|macos|desktop|computer|laptop|workstation)\b", re.I)
UNFILMED = re.compile(r"\b(?:cgi|3d animat\w*|synthetic|ai generated|screenshot\w*|still photos?|parod\w*|meme)\b", re.I)


def _field(candidate, key):
    aliases = {"source_url": "url"}
    return str(candidate.get(key) or candidate.get("stock_" + aliases.get(key, key)) or "").strip()


def _words(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _contains(text, term):
    return f" {term} " in f" {text} "


CONCEPTS = (
    (re.compile(r"\b(?:cyber[ -]?security|hackers?|vulnerabilit\w*|penetration test\w*|malware|red[ -]team\w*"
                r"|security (?:tasks?|research|testing))\b", re.I),
     ("hacker computer code", "cybersecurity laptop keyboard", "security analyst computer screen"),
     ("hacker", "code", "computer", "laptop", "keyboard", "screen", "security", "cybersecurity")),
    (re.compile(r"\b(?:(?:ai|frontier|language|gemini|claude|chatgpt|machine learning) models?"
                r"|neural networks?|ai research|ai benchmark\w*)\b", re.I),
     ("computer software code", "AI computer server", "data software laptop"),
     ("computer", "laptop", "server", "data", "software", "code")),
    (re.compile(r"\b(?:chips?|microchips?|semiconductors?|processors?|cpu)\b", re.I),
     ("semiconductor chip", "computer processor circuit", "microchip circuit board"),
     ("chip", "microchip", "semiconductor", "circuit", "processor", "cpu")),
)
ABSTRACT_QUERY = re.compile(r"\b(?:launch\w*|unveil\w*|tasks?|vulnerabilit\w*|discovery"
                           r"|tiers?|benchmarks?|scores?|availability|roadmap|performance)\b", re.I)
ABSTRACT_TERMS = {"access", "availability", "benchmark", "benchmarks", "discovery", "including",
                  "launch", "launched", "launches", "model", "models", "performance", "policy", "release",
                  "research", "roadmap", "score", "scores", "security", "task", "tasks", "tier", "tiers",
                  "vulnerabilities", "vulnerability", "google"}
# These physical subjects can keep a query specific where an abstract cue
# appears alongside a genuinely filmable subject.
VISIBLE_WORDS = {"browser", "camera", "car", "chip", "circuit", "computer", "display", "hacker", "headquarters",
                 "interface", "keyboard", "laptop", "monitor", "mouse", "phone", "processor", "screen", "server",
                 "smartphone", "tablet", "wafer", "gpu", "workstation"}


def concrete_subject_plan(scene):
    plans = [(query, tuple(anchors)) for query, anchors in scene.get("visual_queries", [])]
    # Desktop product names remain grounded in the dedicated device + use rule.
    if scene.get("metadata_subject") == "desktop_workflow":
        return plans

    text = " ".join(query for query, _ in plans)
    has_abstract_query = bool(ABSTRACT_QUERY.search(text + " " + scene.get("visual_query", "")))
    has_visible_query = any(VISIBLE_WORDS.intersection(_words(query).split()) for query, _ in plans)
    for pattern, alternatives, synonyms in CONCEPTS:
        if (pattern.search(text) and (has_abstract_query or not has_visible_query)
                or has_abstract_query and not has_visible_query and pattern.search(scene.get("narration", ""))):
            return [(query, synonyms) for query in alternatives]

    excluded = AMBIGUOUS | LITERAL_BRANDS | ABSTRACT_TERMS
    compiled = []
    for query, anchors in plans:
        terms = tuple(dict.fromkeys(term for anchor in anchors if (term := _words(anchor))
                                   and any(word not in excluded and word.isalpha() for word in term.split())))
        if terms and (not ABSTRACT_QUERY.search(query) or VISIBLE_WORDS.intersection(_words(query).split())):
            compiled.append((query, terms))
    return compiled


def require_concrete_subject_plan(scene, index):
    plans = concrete_subject_plan(scene)
    if not plans:
        from tools.tech_video_review import VisualPlanRejected

        print("FOOTAGE_METADATA " + json.dumps({"scene": index, "required_subjects": [], "accepted": False,
                                                 "reason": "no_concrete_subject"}), flush=True)
        raise VisualPlanRejected(f"Scene {index}: no concrete stock subject in the approved plan")
    return plans


def _required_subjects(plans, *, legacy=False):
    groups = [{_words(anchor) for anchor in anchors} for _, anchors in plans]
    if not groups:
        return set()
    subjects = set.intersection(*groups) or set().union(*groups)
    if legacy:
        subjects = {term for term in subjects if term not in AMBIGUOUS | LITERAL_BRANDS
                    and any(ch.isalpha() for ch in term)}
    specific = {subject for subject in subjects if " " in subject}
    return {term for term in subjects if term in specific or not any(_contains(s, term) for s in specific)}


def _cleared_title(candidate):
    from tools.reel_visuals import reusable_license
    from urllib.parse import unquote

    provider = _field(candidate, "provider")
    asset = _field(candidate, "remote_id")
    source, video = (urlsplit(_field(candidate, key)) for key in ("source_url", "video_url"))
    label, license_url = (_field(candidate, key) for key in ("license", "license_url"))
    if not (asset.isascii() and asset.isdigit() and _field(candidate, "author") and label
            and source.scheme == video.scheme == "https"):
        return ""
    slug = unquote(source.path.rstrip("/").rsplit("/", 1)[-1])
    if (provider == "pexels" and source.netloc == "www.pexels.com" and source.path.startswith("/video/")
            and slug.endswith("-" + asset) and video.netloc in {"videos.pexels.com", "www.pexels.com"}
            and video.path.startswith(f"/video-files/{asset}/") and video.path.endswith(".mp4")
            and label == "Pexels License" and license_url == "https://www.pexels.com/license/"):
        return slug.replace("-", " ") if _words(_field(candidate, "title")) == _words(slug) else ""
    if (provider == "pixabay" and source.netloc in {"pixabay.com", "www.pixabay.com"}
            and slug.endswith("-" + asset) and source.path.startswith("/videos/")
            and video.netloc == "cdn.pixabay.com" and video.path.startswith("/video/") and video.path.endswith(".mp4")
            and label == "Pixabay Content License" and license_url == "https://pixabay.com/service/license-summary/"):
        return slug.replace("-", " ")
    if (provider == "Wikimedia Commons" and source.netloc == "commons.wikimedia.org"
            and source.path.startswith("/wiki/File:") and video.netloc == "upload.wikimedia.org"
            and video.path.startswith("/wikipedia/commons/") and reusable_license(license_url)):
        filename = slug.removeprefix("File:")
        if (filename in unquote(video.path).split("/")[:-1]
                and _words(_field(candidate, "title")) == _words(filename)):
            return filename
    return ""


def metadata_decision(scene, candidate, *, legacy=False):
    """Return evidence from provider fields. Search text never counts as evidence."""
    from tools.reel_visuals import safe_footage_description
    from tools.tech_video_review import known_subject_mismatch

    provider = _field(candidate, "provider")
    desktop = scene.get("metadata_subject") == "desktop_workflow"
    plans = scene["visual_queries"] if legacy else concrete_subject_plan(scene)
    subjects = _required_subjects(plans, legacy=legacy)
    contract = scene.get("visual_contract", {})
    excluded = {_words(term) for term in contract.get("reject", []) if isinstance(term, str)}
    excluded.discard("")
    negatives = REJECT if desktop else UNFILMED
    checked = {"synthetic_or_still", "known_subject_mismatch", "unsafe_stock"}
    if desktop:
        checked.update({"aviation", "aircraft", "airplane", "plane", "parachute", "skydive", "skydiving", "tarmac"})
    checked = sorted(checked | excluded)
    proof = {"method": LEGACY_METADATA_METHOD if legacy else METADATA_METHOD,
             "provider": provider, "asset_id": _field(candidate, "remote_id"),
             "matched_terms": [], "rejected_terms_checked": checked, "rejected_terms": []}
    if not legacy:
        proof["required_subjects"] = sorted(subjects)
    try:
        title = _cleared_title(candidate)
    except ValueError:
        title = ""
    if not title:
        return proof, "uncleared_source_or_missing_title"
    tags = _field(candidate, "title") if provider == "pixabay" else ""
    text = _words(" ".join((title, tags, _field(candidate, "description"))))
    proof["rejected_terms"] = sorted({m.casefold() for m in negatives.findall(text)}
                                      | {term for term in excluded if _contains(text, term)})
    if known_subject_mismatch(scene, candidate):
        proof["rejected_terms"].append("known_subject_mismatch")
    if not safe_footage_description(text):
        proof["rejected_terms"].append("unsafe_stock")
    if proof["rejected_terms"]:
        return proof, "conflicting_metadata"
    visible = _words(title + " " + tags)
    if desktop:
        devices, uses = DEVICES.findall(visible), USE.findall(visible)
        if not DESKTOP_DEVICE.search(visible) or not uses:
            return proof, "missing_desktop_subject_or_workflow"
        matches = set(devices + uses)
    else:
        matches = {term for term in subjects if _contains(visible, term)}
        if not matches:
            return proof, "missing_required_subject"
    proof["matched_terms"] = sorted(matches)
    negated = {term for term in matches if re.search(
        r"\b(?:no|without) " + re.escape(term) + r"\b|\b" + re.escape(term)
        + r" (?:is )?(?:not visible|absent|not shown)\b", text)}
    if negated:
        proof["rejected_terms"].extend(sorted(negated))
        return proof, "conflicting_metadata"
    return proof, "pass"

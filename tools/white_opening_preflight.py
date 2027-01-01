"""Offline, scene-local preflight for the scheduled White Story opener."""
from dataclasses import asdict
import json
import os
import re
from uuid import uuid4

from tools.tech_video_editor import digest
from tools.visual_subject_plan import SubjectPlan
from tools.white_footage import (CONCEPTS, INDUSTRIES, DESKTOP_NOUNS, SHORT_VIDEO_CONTEXT, SHORT_VIDEO_SUBJECT, USE, _contains,
    WEAK_STOCK_NOUNS, WHITE_METADATA_METHOD, FootageMetadataNoMatch, _required_subjects, _words,
    concrete_subject_plan, grounded_category_queries)

SCROLL_QUERY = "smartphone scrolling short videos"
SCROLL_RELATIONSHIP = "illustrative short video scrolling"
SCROLL_ACTIVITY = re.compile(r"\b(?:scroll\w*|swip\w*|feed|auto ?play\w*)\b")
VISUAL_FIELDS = {"visual_query", "visual_subject_plan"}
REASON = "opening_visual_unfilmable"


class OpeningVisualUnfilmable(FootageMetadataNoMatch):
    def __init__(self):
        super().__init__(0, reason=REASON)


def opening_reference(script, scene):
    sources = {source["id"]: source["text"] for source in script.get("sources", [])}
    return " ".join(ref["quote"] for ref in scene.get("evidence", [])
                    if ref.get("quote") and ref["quote"] in sources.get(ref.get("source_id"), ""))


def scroll_subject_plan(script, scene):
    reference = opening_reference(script, scene)
    if any(SHORT_VIDEO_CONTEXT.search(text) and SCROLL_ACTIVITY.search(text) and re.search(r"\bvideos?\b", text)
           for text in map(_words, (scene["narration"], reference))):
        return asdict(SubjectPlan(SCROLL_QUERY, scene["narration"], SCROLL_RELATIONSHIP, reference))
    return None


def valid_white_opening(script):
    from tools.evening_render import (DESKTOP_WORKFLOW, GenericSoftwareStockQuery, UnfilmableStockQuery,
                                      footage_scene_plan)

    if not script.get("scenes"):
        return False
    scene = script["scenes"][0]
    try:
        _, visual = footage_scene_plan(script, scene, 0, metadata_method=WHITE_METADATA_METHOD)
    except (UnfilmableStockQuery, GenericSoftwareStockQuery):
        return False
    compiled = concrete_subject_plan(visual, method=WHITE_METADATA_METHOD)
    if not compiled:
        return False
    subject_plan = scene.get("visual_subject_plan") or {}
    if subject_plan.get("relationship") == "grounded category":
        noun = _words(subject_plan.get("subject", ""))
        reference = opening_reference(script, scene)
        query = scene.get("visual_query", "")
        return bool(noun and _contains(_words(scene["narration"]), noun)
                    and _contains(_words(reference), noun)
                    and any(pattern.search(noun) and query in alternatives
                            for pattern, alternatives, _ in (*CONCEPTS, *INDUSTRIES)))
    if visual.get("metadata_subject") == SHORT_VIDEO_SUBJECT:
        return any(SHORT_VIDEO_CONTEXT.search(_words(query)) for query, _ in compiled)
    reference = scene["narration"] + " " + opening_reference(script, scene)
    if visual.get("metadata_subject") == "desktop_workflow":
        return bool(DESKTOP_WORKFLOW.search(reference))
    scope = _words(reference)
    generic = WEAK_STOCK_NOUNS | set(DESKTOP_NOUNS) | {"smartphone", "phone", "mobile"}
    subjects = _required_subjects(compiled)
    grounded = {term for term in subjects
                if re.search(r"\b" + re.escape(term) + r"(?:s|es)?\b", scope)}
    if grounded - generic:
        return True
    # A computer needs a locally supported activity that the stock policy
    # already checks. A bare phone has no equivalent proof outside this map.
    activities = {term.casefold() for term in USE.findall(reference)} - {"use", "uses", "using"}
    return bool(grounded & set(DESKTOP_NOUNS) and subjects <= WEAK_STOCK_NOUNS
                and any(_contains(_words(query), cue) for query, _ in compiled for cue in activities))


def require_white_opening(script):
    if not valid_white_opening(script):
        raise OpeningVisualUnfilmable()


def evidence_opening_candidates(script, scene):
    """Yield literal subjects, then one evidence-bound stock category."""
    from tools.manual_reel_still import evidence_subject_queries

    reference = opening_reference(script, scene)
    cited_scene = {**scene, "evidence": [{"quote": reference}]}
    for noun, _ in evidence_subject_queries(cited_scene):
        query = noun if len(noun.split()) >= 2 else f"{noun} close up"
        yield {"visual_query": query, "visual_subject_plan": asdict(
            SubjectPlan(noun, scene["narration"], "literal", reference))}
    for noun, query in grounded_category_queries(scene, reference):
        yield {"visual_query": query, "visual_subject_plan": asdict(
            SubjectPlan(noun, scene["narration"], "grounded category", reference))}


def evidence_opening(script, scene, *, before_try=None):
    """Find a valid physical alternative without repeating persisted queries."""
    for updated in evidence_opening_candidates(script, scene):
        if before_try is not None and not before_try(updated["visual_query"]):
            continue
        candidate = {**script, "scenes": [{**scene, **updated}, *script["scenes"][1:]]}
        if valid_white_opening(candidate):
            return updated
    return None


def prepare_white_opening(script, folder, *, slot, queued=False):
    """Try at most three distinct persisted visual queries for this story and slot."""
    if valid_white_opening(script):
        return script
    if queued or not script.get("scenes"):
        raise OpeningVisualUnfilmable()
    scene = script["scenes"][0]
    opening = {key: scene[key] for key in VISUAL_FIELDS if key in scene}
    story = digest([slot, script["date"], script["title"], script["narration"], script["sources"],
                    {key: value for key, value in scene.items() if key not in VISUAL_FIELDS}])
    fingerprint = digest(opening)
    marker = folder / "visual_diagnostics" / f"white-opening-{story}.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        with marker.open("x", encoding="utf-8") as stream:
            json.dump({"fingerprint": fingerprint, "state": "attempted", "version": 2,
                       "attempted_queries": []}, stream)
    except FileExistsError:
        try:
            saved = json.loads(marker.read_text())
        except (OSError, ValueError):
            raise OpeningVisualUnfilmable() from None
        if not isinstance(saved, dict) or saved.get("fingerprint") != fingerprint:
            raise OpeningVisualUnfilmable()
        if saved.get("state") == "replanned":
            if not isinstance(saved.get("opening"), dict) or set(saved["opening"]) != VISUAL_FIELDS:
                raise OpeningVisualUnfilmable()
            candidate = {**script, "scenes": [{**scene, **saved["opening"]}, *script["scenes"][1:]]}
            require_white_opening(candidate)
            return candidate
        if (saved.get("state") != "attempted" or saved.get("version") != 2
                or not isinstance(saved.get("attempted_queries"), list)):
            raise OpeningVisualUnfilmable()
    else:
        saved = {"fingerprint": fingerprint, "state": "attempted", "version": 2,
                 "attempted_queries": []}

    def record_query(query):
        attempted = saved["attempted_queries"]
        if query in attempted or len(attempted) >= 3:
            return False
        attempted.append(query)
        temporary = marker.with_suffix(f".{uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(saved))
            temporary.replace(marker)
        finally:
            temporary.unlink(missing_ok=True)
        return True

    if not script.get("one_button_hot") and saved["attempted_queries"]:
        raise OpeningVisualUnfilmable()
    subject = scroll_subject_plan(script, scene)
    if subject is None and not script.get("one_button_hot"):
        record_query(SCROLL_QUERY)
    updated = {"visual_query": SCROLL_QUERY, "visual_subject_plan": subject} if subject else None
    if updated and (not record_query(updated["visual_query"]) or not valid_white_opening(
            {**script, "scenes": [{**scene, **updated}, *script["scenes"][1:]]})):
        updated = None
    if updated is None and script.get("one_button_hot"):
        updated = evidence_opening(script, scene, before_try=record_query)
    if updated is None:
        raise OpeningVisualUnfilmable()
    candidate = {**script, "scenes": [{**scene, **updated}, *script["scenes"][1:]]}
    require_white_opening(candidate)
    temporary = marker.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps({**saved, "state": "replanned", "opening": updated}))
        temporary.replace(marker)
    finally:
        temporary.unlink(missing_ok=True)
    return candidate


def prepare_fresh_hot_opening(script, folder):
    """Allow a sourced vector/photo opener only for the opt-in Fresh Hot engine."""
    try:
        return prepare_white_opening(script, folder, slot="hot")
    except OpeningVisualUnfilmable:
        if (os.getenv("FRESH_HOT_ENGINE") != "v3" or script.get("one_button_hot") != "white_meme_hot_v1"
                or script.get("slot") != "hot"):
            raise
        script["fresh_hot_v3_opening_fallback"] = True
        print("::warning::Fresh Hot v3 opening_visual_unfilmable; using sourced vector/photo breaking_hero",
              flush=True)
        return script

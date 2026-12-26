"""One continuous voice track, fresh licensed shots and a separate photo cover."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_credits(sources):
    from tools.evening_sources import TZ
    return [f"{source['newsroom']} / {datetime.fromisoformat(source['published_at']).astimezone(TZ).date().isoformat()}\n{source['url']}"
            for source in sources]


GENERIC_VISUAL_WORDS = {"building", "room", "photo", "photograph", "portrait", "close", "people", "real",
    "fab", "plant", "factory", "facility", "headquarters", "typing", "computer", "laptop",
    "keyboard", "screen", "office", "person", "hands", "technology", "using", "on", "desk"}


class UnfilmableStockQuery(ValueError):
    pass


class GenericSoftwareStockQuery(ValueError):
    pass


def concrete_query_tokens(query):
    return tuple(w.lower() for w in re.findall(r"[A-Za-z]{3,}", str(query))
                 if w.lower() not in GENERIC_VISUAL_WORDS)


def approved_scene_queries(scene, narration):
    plan = scene.get('visual_subject_plan') or {}
    if (plan.get('relationship') == 'illustrative messaging interface'
            and plan.get('subject') == scene.get('visual_query') == 'messaging interface'):
        anchors = ('messaging interface', 'messaging app', 'chat interface')
        return [(query, anchors) for query in ('messaging interface', 'messaging app interface', 'chat interface')]
    return query_plan(scene['visual_query'], scene['narration'], context=narration)


DESKTOP_WORKFLOW = re.compile(
    r"\b(?:macos|osworld|computer[\s‐-—-]+control|desktop (?:app|feature|agent|client)|live (?:screen|desktop) feed)\b",
    re.I,
)
VISIBLE_DESKTOP_SUBJECT = re.compile(
    r"\b(?:macbook|imac|laptop|computer|keyboard|mouse|monitor|workstation|browser|screen|cursor)\b", re.I
)


def desktop_feature_needs_subject(query, narration):
    if not DESKTOP_WORKFLOW.search(narration):
        return False
    if re.search(r"\bskydive\b", query, re.I):
        return True
    if VISIBLE_DESKTOP_SUBJECT.search(query):
        return False
    return bool(re.search(r"\b(?:feature|agent|tool|ai|gpt|app|software|model|platform|users?)\b", query, re.I)
                or (len(query.split()) == 1 and query[:1].isupper()))


def query_plan(query, narration="", *, context=""):
    lower = query.lower()
    if desktop_feature_needs_subject(query, narration + " " + context):
        # Names like Skydive refer to software. Anchor the search on the visible
        # computer workflow rather than footage of the unrelated literal name.
        anchors = ("macbook", "mac", "computer", "desktop", "laptop", "screen", "monitor", "cursor")
        return [(q, anchors) for q in ("MacBook laptop screen in use", "Mac desktop computer mouse cursor",
                                      "Mac computer app navigation")]
    if re.search(r"\b(?:emoji|emojis|emoticons?)\b", lower):
        # Keep the visible subject even when the wider story mentions software;
        # generic typing footage does not show an emoji. Frame review still
        # requires real moving footage and rejects animated-only stock.
        anchors = ("emoji", "emojis", "emoticon")
        return [(q, anchors) for q in
                ("emoji phone screen", "emoji keyboard phone", "typing emoji smartphone")]
    if re.search(r"\b(?:coin[ -]?cell|button[ -]?(?:cell|battery)|cr2032)\b", lower):
        anchors = ("coin cell", "button cell", "button battery", "cr2032")
        return [(q, anchors) for q in ("CR2032 battery", "button battery", "lithium coin battery")]
    if re.search(r"\b(?:stylus|drawing tablet|graphics? tablet|digital pen)\b", lower):
        anchors = ("stylus", "drawing tablet", "graphic tablet", "graphics tablet", "digital pen")
        return [(q, anchors) for q in ("drawing tablet pen", "stylus tablet", "digital artist stylus")]
    if re.search(r"\b(?:IPO|prospectus|public[ -]benefit|shareholders?|board (?:directors|composition)|voting power)\b", narration, re.I):
        return [(q, ("financial report", "financial documents", "business report", "paperwork")) for q in
                ("reading financial report", "financial documents desk", "business report paperwork")]
    if re.search(r"\b(?:crypto(?:currency)?|bitcoin|wallet|recovery phrase)\b", narration, re.I):
        return [(q, ("cryptocurrency", "crypto", "bitcoin", "wallet")) for q in
                ("cryptocurrency smartphone", "bitcoin phone", "crypto wallet")]
    if re.search(r"\b(?:android auto|apple carplay|car infotainment|car touchscreen|dashboard screen)\b", lower, re.I):
        return [(q, ("infotainment", "dashboard", "touchscreen", "car screen")) for q in
                ("car infotainment screen", "car touchscreen", "dashboard display")]
    if (re.search(r"\b(?:car|vehicle|robotaxi|robotaxis)\b", lower)
            and re.search(r"\b(?:lights?|lamps?|headlights?|taillights?|indicators?)\b", lower)):
        # A proposed lamp/color is not yet a filmable deployed product. Show
        # the actual lighting hardware discussed, never imply stock proves
        # that a cyan autonomous-driving signal already exists.
        return [(q, ("headlight", "headlights", "indicator", "taillight", "tail light", "car light")) for q in
                ("car headlight close up", "car indicator light", "vehicle tail light")]
    if re.search(r"\b(?:autonomous|self[ -]driving|driverless|robotaxis?|waymo|pony\.ai)\b", lower):
        return [(q, ("autonomous", "self driving", "driverless", "robotaxi", "lidar")) for q in
                ("self driving car", "autonomous vehicle", "robotaxi")]
    if (re.search(r"\b(?:car|vehicle)\b", lower)
            and re.search(r"\b(?:interior|driver seat|steering wheel)\b", lower)):
        return [(q, ("driver", "steering wheel", "car interior", "car seat")) for q in
                ("car driver seat", "car interior steering wheel", "driver behind steering wheel")]
    software = r"\b(?:agents?|permissions?|credentials?|passwords?|login|log[ -]?in|sign[ -]?in|reddit|config(?:uration)?|cybersecurity|software|websites?|breach|malicious code|safety filters?|AI models?|AI research|coding tools?)\b"
    worlds = r"\b(?:world models?|interactive (?:worlds?|scenes?)|Genie\s*\d|3[ -]?D environments?)\b"
    physical = r"\b(?:chips?|processors?|manufactur\w*|memory|storage|ssd|hard drive|robots?|routers?|cables?|banknotes?|stock exchange|oil)\b"
    scene_cue = bool(re.search(software, narration, re.I) or re.search(worlds, narration, re.I)
                     or re.search(physical, narration, re.I))
    software_context = narration if scene_cue else narration + " " + context
    query_matches_scene = any(re.search(r"\b" + re.escape(anchor) + r"\b", narration, re.I)
                              for anchor in concrete_query_tokens(query))
    if (not query_matches_scene
            and (re.search(software, software_context, re.I) or re.search(worlds, software_context, re.I))
            and not re.search(physical, narration, re.I)):
        if re.search(worlds, software_context, re.I):
            # Film the actual creative workflow on a real computer. Neither
            # server racks nor anonymous typing explains an interactive world.
            # The frame reviewer still rejects rendered-only/animated stock
            # and anything presented as the named product's actual output.
            if re.search(r"\b(?:music|audio|dialogue)\b", narration, re.I) and not re.search(r"\b(?:worlds?|scenes?|visuals)\b", narration, re.I):
                return [(q, ("audio", "music", "editing", "computer")) for q in
                        ("audio editing computer", "music production computer", "audio workstation")]
            return [(q, ("game development", "game engine", "3d modeling", "3d modelling", "level editor")) for q in
                    ("game development computer screen", "3d modeling computer screen", "game engine editor")]
        if re.search(r"\b(?:login|log[ -]?in|sign[ -]?in|passwords?|credentials?|reddit)\b", software_context, re.I):
            return [(q, ("browser", "website", "login", "password")) for q in
                    ("website browser computer", "login computer screen", "password laptop screen")]
        # Later sentences can refer only to "findings" or "approval". Keep
        # their software context instead of trusting an invented stock query.
        raise GenericSoftwareStockQuery("Generic software scene needs a specific visible subject query")
    if re.search(r"\b(?:smartphone|phone|mobile)\b", lower):
        if re.search(r"\b(?:email|mail)\b", lower):
            return [(q, ("email", "mail", "smartphone", "phone")) for q in
                    ("smartphone email", "email phone screen", "phone email application")]
        return [(q, ("smartphone", "phone", "mobile")) for q in
                ("smartphone screen", "using smartphone", "phone touchscreen")]
    if (re.search(r"\b(?:cpu|processors?)\b", lower) or
            (re.search(r"\b(?:servers?|data[ -]?centers?)\b", lower)
             and re.search(r"\b(?:compute|computing capacity|processing)\b", narration, re.I))):
        # Explain the mechanism with its hardware, instead of requiring a
        # second distinct server-room clip for an adjacent capacity sentence.
        return [(q, ("processor", "cpu", "microchip", "chip")) for q in
                ("computer processor", "CPU close up", "processor motherboard")]
    if "wafer" in lower and re.search(r"\bnvidia\b", narration, re.I):
        # The writer may request factory footage although the sentence is
        # about Nvidia's chips/shares. Its identifiable products explain that
        # subject without inventing access to a semiconductor production line.
        return query_plan("Nvidia graphics card")
    if re.search(r"\b(?:micron|cxmt|hynix)\b", lower):
        # The story concerns their memory business. Show the physical product,
        # never pretend generic stock depicts a named company's private lab.
        return [("computer RAM memory modules", ("ram", "memory")),
                ("memory chip close up", ("memory", "chip")),
                ("semiconductor wafer", ("semiconductor", "wafer"))]
    if re.search(r"\bnvidia\b", lower):
        # Headquarters footage is scarce. Nvidia's identifiable products are
        # relevant illustrative b-roll, with their own provenance and captions.
        # Stock titles often omit the manufacturer. Let a graphics-card shot
        # reach the actual frame review; an office/computer case still fails.
        anchors = ("nvidia", "geforce", "rtx", "graphics card", "gpu")
        return list(dict.fromkeys((q, anchors) for q in
            (query, "Nvidia graphics card", "Nvidia GPU")))
    dollars = ("US dollar banknotes", ("us dollar", "u.s. dollar", "american dollar",
        "dollar bill", "dollar bills", "dollar banknote", "dollar banknotes"))
    if "federal reserve" in lower or "fedwatch" in lower:
        # A generated query may describe a data chart. Source real monetary
        # policy subjects instead; never substitute an invented financial chart.
        return [("Federal Reserve building", ("federal reserve", "eccles")),
                ("Federal Reserve seal", ("federal reserve",)), dollars]
    if "treasury" in lower:
        return [("US Treasury building", ("treasury",)), dollars]
    if "wafer" in lower:
        # A detailed production action can have no search results. Keep the
        # physical subject while trying short synonyms, never unrelated chips
        # or a stock chart merely because the story concerns semiconductors.
        anchors = ("semiconductor wafer", "silicon wafer", "silicon wafers", "semiconductor wafers")
        return list(dict.fromkeys((q, anchors) for q in
            (query, "semiconductor wafer", "silicon wafer")))
    # Resolve business/facility names to the physical subject. The old generic
    # token fallback treated "fab" and "plant" as sufficient subject matches,
    # then demanded footage inside a named company's private factory.
    families = [
        (r"\b(?:tsmc|taiwan semiconductor|semiconductors?|microchips?|chips?|processors?)\b",
         ("electronic chip close up", "computer processor", "semiconductor chip"),
         ("chip", "microchip", "processor", "cpu", "semiconductor")),
        (r"\b(?:coreweave|servers?|data[ -]?centers?|cloud computing)\b",
         ("data center servers", "server racks", "server room"),
         ("server", "servers", "data center", "datacenter")),
        (r"\b(?:wall street|stocks?|stock exchange|trading floor|nyse|nasdaq)\b",
         ("stock exchange", "stock market trading", "New York Stock Exchange"),
         ("stock exchange", "stock market", "trading floor", "nyse", "nasdaq")),
        (r"\boil\b", ("oil refinery", "oil tanker", "oil pump"),
         ("oil", "tanker", "refinery")),
    ]
    for pattern, alternatives, anchors in families:
        if re.search(pattern, lower):
            return [(q, anchors) for q in alternatives]
    single_subjects = {"laptop": "laptop screen", "computer": "computer keyboard",
                       "keyboard": "keyboard typing", "smartphone": "smartphone screen",
                       "phone": "smartphone screen", "router": "Wi-Fi router"}
    if lower.strip() in single_subjects:
        physical = single_subjects[lower.strip()]
        return [(physical, (lower.strip(),))]
    anchors = concrete_query_tokens(query)
    if not anchors:
        raise UnfilmableStockQuery("Visual query has no concrete subject")
    return [(query, anchors)]


def footage_scene_plan(script, scene, index, *, include_industry=True, metadata_method=None):
    from tools.youtube_daily import DailyStory
    from tools.white_footage import SHORT_VIDEO_SUBJECT, WHITE_METADATA_METHOD

    scroll = False
    if index == 0 and metadata_method == WHITE_METADATA_METHOD and scene.get("visual_subject_plan"):
        from tools.white_opening_preflight import SCROLL_QUERY, SCROLL_RELATIONSHIP, scroll_subject_plan

        scroll = (scene["visual_query"] == SCROLL_QUERY
                  and scene["visual_subject_plan"].get("relationship") == SCROLL_RELATIONSHIP
                  and scene["visual_subject_plan"] == scroll_subject_plan(script, scene))
    try:
        queries = ([(SCROLL_QUERY, ("phone", "smartphone"))] if scroll
                   else approved_scene_queries(scene, script["narration"]))
    except UnfilmableStockQuery:
        if metadata_method != WHITE_METADATA_METHOD:
            raise
        queries = []
    story = DailyStory("evening_briefing", f"{script['title']} / {index}", scene["narration"], [], script['date'],
                       visual_queries=queries)
    visual_scene = {**scene, "visual_queries": story.visual_queries, "visual_contract": {
        "context": "illustrative", "must_show": "A prominent recognizable illustrative subject from these alternatives: " +
            "; ".join(query for query, _ in story.visual_queries) +
            ". This illustrates the physical context; narration and captions explain the invisible software or financial mechanism. "
            "Do not require a named company logo, private facility, AI reasoning, a real breach, key recovery or today's actual event.",
        "reject": ["unrelated stock", "generated or animated scenes", "still photographs"]}}
    if metadata_method == WHITE_METADATA_METHOD and script.get("locked_preview"):
        from tools.locked_reel_preview import PROFILE, active

        if not active(script):
            raise ValueError("Invalid private opening profile")
        visual_scene["locked_preview"] = PROFILE
        visual_scene["locked_archive_scene"] = index
    if include_industry and (industry := script.get("industry") or script.get("category")):
        visual_scene["stock_industry"] = industry
    if metadata_method:
        visual_scene["metadata_method"] = metadata_method
    query = scene["visual_query"]
    desktop = (desktop_feature_needs_subject(query, script["narration"])
               or (DESKTOP_WORKFLOW.search(script["narration"]) and VISIBLE_DESKTOP_SUBJECT.search(query)))
    if scroll:
        visual_scene["metadata_subject"] = SHORT_VIDEO_SUBJECT
        visual_scene["visual_contract"]["must_show"] = (
            "A smartphone showing short-video scrolling or a video feed. Illustrative only. "
            "Never present the stock as the actual product, regulator or event.")
    elif desktop:
        visual_scene["metadata_subject"] = "desktop_workflow"
        visual_scene['visual_contract']['must_show'] = (
            'A real Mac or desktop computer prominently showing a computer workflow. '
            'This illustrates desktop software; never show planes, parachutes or skydiving. '
            'No real brand logo, readable text or exact software interface is required.')
    elif scene.get('visual_subject_plan'):
        plan = scene['visual_subject_plan']
        visual_scene['visual_contract']['must_show'] = (
            'A recognizable ' + plan['subject'] + '. Illustrative only: ' + plan['relationship'] +
            '; do not imply this is an actual venue, private conversation or specific event. '
            'No readable text or exact interface is required.')
    return story, visual_scene


def footage_cuts(script):
    """Keep the reviewed editorial beats; a shortened shot list only changes footage spans."""
    from tools.white_footage import WHITE_METADATA_METHOD, concrete_subject_plan
    from tools.white_story import FORMAT

    repair = script.get("white_shot_repair")
    scenes = script["scenes"]
    if "scene_timing" in script:
        scenes = [{**scene, **timing} for scene, timing in zip(scenes, script["scene_timing"], strict=True)]
    if repair is None:
        return [(i, scene, None) for i, scene in enumerate(scenes)]
    if (script.get("presentation") != FORMAT or "scene_timing" not in script or not isinstance(repair, dict)
            or set(repair) != {"failed", "anchor"}):
        raise ValueError("Invalid White footage merge")
    failed, anchor = repair["failed"], repair["anchor"]
    if (any(type(i) is not int or not 0 <= i < len(scenes) for i in (failed, anchor))
            or abs(failed - anchor) != 1):
        raise ValueError("White footage merge must use an adjacent beat")
    covered = scenes[failed]
    _, covered_plan = footage_scene_plan(script, covered, failed, metadata_method=WHITE_METADATA_METHOD)
    if not concrete_subject_plan(covered_plan, method=WHITE_METADATA_METHOD):
        # A beat without a visual plan can borrow only a distinctive phrase
        # actually spoken in that beat and already approved in the neighbor.
        _, neighbor_plan = footage_scene_plan(script, scenes[anchor], anchor, metadata_method=WHITE_METADATA_METHOD)
        from tools.white_footage import _contains, _words
        terms = {term for _, nouns in concrete_subject_plan(neighbor_plan, method=WHITE_METADATA_METHOD)
                 for term in nouns if " " in term and _contains(_words(covered["narration"]), term)}
        if not terms:
            raise ValueError("Adjacent footage cannot establish a subject for the unfilmable beat")
        covered = {**covered, "visual_query": sorted(terms)[0], "visual_subject_plan": None}
    first, last = sorted((failed, anchor))
    span = {**scenes[anchor], "start": scenes[first]["start"], "end": scenes[last]["end"]}
    return [(i, span if i == anchor else scene, covered if i == anchor else None)
            for i, scene in enumerate(scenes) if i != failed]


def cut_scene_plan(script, index, scene, covered, *, include_industry=True, metadata_method=None):
    story, plan = footage_scene_plan(script, scene, index, include_industry=include_industry,
                                     metadata_method=metadata_method)
    if covered is not None:
        _, plan["covered_beat"] = footage_scene_plan(script, covered, script["white_shot_repair"]["failed"],
                                                     metadata_method=metadata_method)
    return story, plan


def hold_white_cut(path, fingerprint, index, reason, cause):
    from tools.white_footage import FootageMetadataNoMatch
    path.parent.mkdir(parents=True, exist_ok=True)
    cleared = getattr(cause, "cleared", {})
    dump(path, {"fingerprint": fingerprint, "scene": index, "reason": reason,
                **({"cleared": cleared} if cleared else {})})
    failure = FootageMetadataNoMatch(index, reason=reason)
    failure.cleared = cleared
    raise failure from cause


def white_merge_plan(script, failed, clips):
    from tools.white_footage import WHITE_METADATA_METHOD, concrete_subject_plan, metadata_decision

    for anchor in (failed - 1, failed + 1):
        if not 0 <= anchor < len(script["scenes"]):
            continue
        repair = {"failed": failed, "anchor": anchor}
        proposal = {**script, "white_shot_repair": repair}
        try:
            _, span, covered = next(cut for cut in footage_cuts(proposal) if cut[0] == anchor)
        except ValueError:
            continue
        story, plan = cut_scene_plan(proposal, anchor, span, covered, metadata_method=WHITE_METADATA_METHOD)
        if anchor in clips and metadata_decision(plan, clips[anchor][2])[1] == "pass":
            return repair, span, story, plan
        anchor_terms = {word for _, terms in concrete_subject_plan(plan, method=WHITE_METADATA_METHOD) for word in terms}
        other_terms = {word for _, terms in concrete_subject_plan(plan["covered_beat"], method=WHITE_METADATA_METHOD)
                       for word in terms}
        if anchor_terms & other_terms:
            return repair, span, story, plan
    return None


def cache_narration(script, folder, ffmpeg):
    from tools import brand
    from tools.narration_pacing import punctuated_words, apply_syntax_pauses
    from tools.video_briefing import synthesize

    source_audio = folder / "narration.mp3"
    audio = folder / "narration.wav"
    from tools.reel_speech import load, save
    import os
    voice = brand.reel_voice()
    provider = os.getenv("REEL_VOICE_PROVIDER", "edge").lower()
    if provider != "edge":
        raise ValueError("Unsupported free voice provider")
    voice_key = f"{provider}/{voice['id']}/{voice['rate']}/{voice['pitch']}/tail0.2"
    cached = load(folder, script["narration"], voice_key)
    if cached:
        audio, words = cached
    else:
        words = asyncio.run(synthesize(script["narration"], source_audio, voice=voice["id"], rate=voice["rate"], pitch=voice["pitch"]))
        words = punctuated_words(script["narration"], words, script["scenes"])
        words[-1]["pause_after"] = .2
        words = apply_syntax_pauses(source_audio, words, audio, ffmpeg)
        save(folder, script["narration"], voice_key, audio, words)
    return audio, words


def select_white_footage(script, scenes, folder, used_clips, *, record_usage=True, opening_still=None):
    import os
    from tools.footage_probe import probe_all
    from tools.openrouter_client import FootageReviewUnavailable, ReviewUnavailable
    from tools.tech_video_editor import digest as plan_digest, policy_digest
    from tools.tech_video_review import select_reviewed_clip
    from tools.youtube_daily import _stock_video_memory_key
    from tools.white_footage import FootageMetadataNoMatch, WHITE_METADATA_METHOD

    stock = folder / "stock"
    stock.mkdir(exist_ok=True)
    script.pop("white_shot_repair", None)
    plans = [footage_scene_plan(script, scene, i, metadata_method=WHITE_METADATA_METHOD)
             for i, scene in enumerate(scenes)]
    no_cut = folder / "visual_diagnostics" / "white_no_cut.json"
    from tools import hot_editorial, source_explainer_card
    intentional = hot_editorial.required_card_indices(script) if hot_editorial.active(script) else set()
    fingerprint_parts = [script["date"], script["narration"], [p[1] for p in plans], policy_digest()]
    if hot_editorial.active(script):
        fingerprint_parts.append([script[hot_editorial.FIELD], sorted(intentional)])
    fingerprint = plan_digest(fingerprint_parts)
    if no_cut.is_file():
        saved_hold = json.loads(no_cut.read_text())
        if saved_hold.get("fingerprint") == fingerprint:
            failure = FootageMetadataNoMatch(saved_hold["scene"], reason=saved_hold["reason"])
            failure.cleared = saved_hold.get("cleared", {})
            raise failure
    probe_opts = {"skip_scenes": intentional} if intentional else {}
    try:
        probe_all([p[0] for p in plans], [p[1] for p in plans], folder,
                  used=used_clips, queued=bool(os.getenv("DELIVERY_QUEUE_ID")), **probe_opts)
    except ReviewUnavailable as exc:
        if not isinstance(exc, FootageMetadataNoMatch):
            raise FootageReviewUnavailable.from_error(exc) from exc
        raise
    clips = {}
    stills = set()
    options = {} if record_usage else {"record_usage": False}
    for i, scene in enumerate(scenes):
        if i in intentional:
            card = source_explainer_card.prepare(script, scene, i, folder, intentional=True)
            if card is None:
                raise FootageMetadataNoMatch(i, reason="editorial_slide_requires_exact_source_evidence")
            clips[i] = card
            continue
        if i == 0 and opening_still is not None:
            clips[i] = opening_still
            stills.add(opening_still[2]["stock_url"])
            continue
        if "white_shot_repair" in script and i in script["white_shot_repair"].values():
            continue
        if script.get("locked_preview") and i == 2:
            from tools.locked_reel_preview import prepare_still

            clips[i] = prepare_still(plans[i][1], stock)
            continue
        try:
            clips[i] = select_reviewed_clip(*plans[i], folder, stock, i,
                                            scene["end"] - scene["start"], used_clips, **options)
        except FootageMetadataNoMatch as exc:
            if (i == 0 and script.get("one_button_hot") and not stills
                    and "white_shot_repair" not in script):
                from tools.hot_photo_opener import prepare
                from tools.white_opening_preflight import OpeningVisualUnfilmable

                try:
                    clips[i] = prepare(script, folder)
                except OpeningVisualUnfilmable:
                    pass
                else:
                    stills.add(clips[i][2]["stock_url"])
                    continue
            if script.get("manual_reel") and ("white_shot_repair" not in script or script.get("one_button_hot")):
                from tools.manual_reel_still import select

                if still := select(*plans[i], i, folder, stills, evidence_fallback=bool(script.get("one_button_hot"))):
                    clips[i] = still
                    print(f"WHITE_PHOTO_FALLBACK scene={i} reason=no_compliant_video", flush=True)
                    continue
            if script.get("one_button_hot"):
                from tools.source_explainer_card import prepare

                if card := prepare(script, scene, i, folder):
                    clips[i] = card
                    continue
            if not record_usage:
                exc.cleared = {j: clip[2].get("stock_query") or clip[2].get("stock_url", "credited_still")
                               for j, clip in clips.items()}
            if "white_shot_repair" in script or stills:
                hold_white_cut(no_cut, fingerprint, i, "no_compliant_white_cut", exc)
            merge = white_merge_plan(script, i, clips)
            if merge is None:
                hold_white_cut(no_cut, fingerprint, i, "no_compatible_white_beat", exc)
            repair, span, story, plan = merge
            script["white_shot_repair"] = repair
            anchor = repair["anchor"]
            if anchor in clips:
                used_clips.discard(_stock_video_memory_key(clips[anchor][2]))
            try:
                clips[anchor] = select_reviewed_clip(story, plan, folder, stock, anchor,
                                                     span["end"] - span["start"], used_clips, **options)
            except FootageMetadataNoMatch as unmerged:
                unmerged.cleared = getattr(exc, "cleared", {})
                hold_white_cut(no_cut, fingerprint, i, "no_compliant_white_cut", unmerged)
            except ReviewUnavailable as unavailable:
                raise FootageReviewUnavailable.from_error(unavailable) from unavailable
            print(f"WHITE_FOOTAGE_MERGE scene={i} anchor={anchor} narration=unchanged", flush=True)
        except ReviewUnavailable as exc:
            raise FootageReviewUnavailable.from_error(exc) from exc
    return clips


def render(script, folder, *, pilot=False, recent_assets=(), local_cards=False, white_footage_plan=None,
           music_kit=None, last_track=None, opening_still=None):
    from tools.reel_formats import series_for
    from tools import brand, brand_current as current
    series = series_for(script)
    from tools import hot_editorial, white_spoken, white_story
    white = script.get("presentation") == white_story.FORMAT
    hot_meme = script.get("one_button_hot") == white_story.HOT_MEME
    if hot_editorial.active(script) and (not white or white_footage_plan is not None):
        raise ValueError("Editorial layout requires the live White scene-selection path")
    if opening_still is not None:
        from tools.hot_photo_opener import FILENAME, plan
        from tools.manual_reel_still import validate

        if not (white and hot_meme and white_footage_plan is None and opening_still[1] == folder / FILENAME):
            raise ValueError("Unexpected Hot opening photo")
        validate(plan(script)[1], opening_still[2], 0, path=opening_still[1])
    if white:
        from tools.white_opening_preflight import require_white_opening

        if opening_still is None:
            require_white_opening(script)
        if white_footage_plan is not None:
            white_footage_plan.require_script(script)
    use_current = not white and current.requested("PUBLISH_EVENING")
    from tools.youtube_daily import DailyStory, _media_duration, _render_daily_stock_segment
    from tools.video_briefing import align_scenes, write_captions, verify_media
    from tools.tech_history_branding import render_reel_cover, BODY_LAYOUT
    from tools.tech_video_review import select_reviewed_clip, subject_bounds
    from tools.reel_credits import apply_end_card
    from tools.narration_pacing import trim_opening
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required")
    folder.mkdir(parents=True, exist_ok=True)
    audio, words = cache_narration(script, folder, ffmpeg)
    audio, words = trim_opening(audio, words, ffmpeg)
    duration = _media_duration(audio, ffprobe)
    print(f"Measured narration: {duration:.2f}s / {len(script['narration'].split())} words", flush=True)
    if not math.isfinite(duration) or not 0 < duration:
        raise ValueError("Narration has no measurable duration")
    script["pilot"] = pilot
    script["speech_start_seconds"] = words[0]["start"]
    day = script["date"]
    if local_cards:
        from tools.news_card_plan import active, style_name
        if active(script.get("edition"), pilot=pilot):
            return render_card_mode({**script, "card_style": style_name()}, audio, words, folder, ffmpeg, ffprobe)
    from tools.post_contract import news_headline, require_headline
    script["headline_claim"] = require_headline(news_headline(script))
    scenes = align_scenes(script, words, duration)
    script["scene_timing"] = [{"start": scene["start"], "end": scene["end"]} for scene in scenes]
    if white:
        script["white_spoken"] = white_spoken.VERSION
        script["white_story_meme"] = white_story.plan_meme(script, duration, words=words)
    dump(folder / "speech_timing.json", words)
    dump(folder / "script.json", script)
    cover_photo = folder / "cover_footage_frame.jpg"
    from tools.youtube_daily import _stock_video_memory_key
    used_clips = {_stock_video_memory_key(m) for m in recent_assets}
    sources, parts, scene_assets, photos = [], [], [], []
    stock = folder / "stock"
    stock.mkdir(exist_ok=True)
    plans = [footage_scene_plan(script, scene, i) for i, scene in enumerate(scenes)]
    from tools.footage_probe import probe_all
    from tools.openrouter_client import FootageReviewUnavailable, ReviewUnavailable
    from tools.white_footage import FootageMetadataNoMatch, WHITE_METADATA_METHOD
    if white and white_footage_plan is not None:
        options = {"record_usage": False} if script.get("manual_reel") else {}
        clips = white_footage_plan.bind(script, folder, used_clips, **options)
    elif white:
        options = {"record_usage": False} if script.get("manual_reel") else {}
        if opening_still is not None:
            options["opening_still"] = opening_still
        clips = select_white_footage(script, scenes, folder, used_clips, **options)
    else:
        probe_all([p[0] for p in plans], [p[1] for p in plans], folder,
                  used=used_clips, queued=bool(script.get("delivery_queue_id")))
    if hot_meme and hot_editorial.v2(script) and clips[0][0] == "video":
        from tools.tech_video_review import extract_reviewed_cover
        _, media, proof = clips[0]
        cover_relevance = extract_reviewed_cover(media, proof["visual_review"], cover_photo)
        script.pop("hot_cover_photo", None)
    elif hot_meme:
        from tools.hot_photo_opener import plan as opener_photo_plan
        from tools.manual_reel_still import KIND, select as select_photo, select_subject_photo
        used_photo_urls = {clip[2]["stock_url"] for clip in clips.values()
                           if clip[0] == KIND and clip[2].get("stock_url")}

        if clips[0][0] == KIND:
            selected_photo = select_subject_photo(*opener_photo_plan(script), 0, folder, used_photo_urls)
            if selected_photo and selected_photo[2]["photo"]["sha256"] == clips[0][2]["photo"]["sha256"]:
                selected_photo = None
        else:
            opening_story, opening_scene = footage_scene_plan(script, scenes[0], 0, metadata_method=WHITE_METADATA_METHOD)
            selected_photo = select_photo(opening_story, opening_scene, 0, folder, used_photo_urls)
        if selected_photo is None:
            raise FootageMetadataNoMatch(0, reason="no_licensed_subject_cover_photo")
        _, actual_photo, proof = selected_photo
        shutil.copyfile(actual_photo, cover_photo)
        script["hot_cover_photo"] = proof
        cover_relevance = {"photo_sha256": digest(cover_photo), "reviewed": True}
    seen_media = set()
    seen_still_urls = set()
    for position, (i, scene, _) in enumerate(footage_cuts(script)):
        seconds = scene["end"] - scene["start"]
        segment_audio = folder / f"voice_{i}.wav"
        subprocess.run([ffmpeg, "-y", "-i", str(audio), "-ss", str(scene["start"]), "-t", str(seconds),
                        "-c:a", "pcm_s16le", str(segment_audio)], check=True, capture_output=True)
        captions = folder / f"captions_{i}.ass"
        scene_words = [{**w, "start": w["start"]-scene["start"], "end": w["end"]-scene["start"]}
                       for w in words if scene["start"] <= w["start"] < scene["end"]]
        caption_options = {"brand_version": brand.CURRENT_THING} if use_current else {}
        if not white:
            write_captions(scene_words, captions, post_style=True, story_layout=True, **caption_options)
        story, visual_scene = plans[i]
        destination = folder / f"scene_{i}.mp4"
        kwargs = dict(ffmpeg=ffmpeg, audio=segment_audio, subtitles=None if white else captions, destination=destination,
                      duration=seconds, label="", headline="", date_label="", story_layout=True)
        # The first footage begins immediately; every spoken second is visible.
        hidden = 0.0
        visible_seconds = seconds
        if visible_seconds <= 0:
            raise RuntimeError("Narrated scene needs visible moving footage")
        try:
            kind, media, meta = clips[i] if white else select_reviewed_clip(
                story, visual_scene, folder, stock, i, visible_seconds, used_clips)
        except ReviewUnavailable as exc:
            if white and not isinstance(exc, FootageMetadataNoMatch):
                raise FootageReviewUnavailable.from_error(exc) from exc
            raise
        from tools import manual_reel_still
        if hot_meme:
            if kind == "video":
                media_hash = meta.get("visual_review", {}).get("media_sha256")
                if not media_hash or media_hash in seen_media:
                    raise FootageMetadataNoMatch(i, reason="white_meme_requires_distinct_video_or_subject_photo")
                seen_media.add(media_hash)
            elif kind == manual_reel_still.KIND:
                manual_reel_still.validate(visual_scene, meta, i, path=media)
                photo_url = meta.get("stock_url")
                if not photo_url or photo_url in seen_still_urls:
                    raise FootageMetadataNoMatch(i, reason="white_meme_requires_distinct_subject_photo")
                seen_still_urls.add(photo_url)
            elif kind == "source_explainer_card":
                from tools.source_explainer_card import validate

                validate(visual_scene, script.get("sources", []), meta, i, path=media)
            else:
                raise FootageMetadataNoMatch(i, reason="white_meme_requires_video_photo_or_source_card")
        if kind != "video":
            if kind == "source_explainer_card":
                from tools.manual_reel_still import render as render_still

                scene_assets.append(meta)
                render_still(media, segment_audio, destination, seconds, ffmpeg)
                parts.append(destination)
                continue
            if not script.get("manual_reel") or kind != manual_reel_still.KIND:
                raise RuntimeError("A narrated scene requires real licensed footage or an explicitly credited still")
            scene_assets.append(meta)
            sources.append(meta)
            manual_reel_still.render(media, segment_audio, destination, seconds, ffmpeg)
            if position == 0 and not hot_meme:
                shutil.copyfile(media, cover_photo)
                cover_relevance = {"photo_sha256": digest(cover_photo), "reviewed": True}
            parts.append(destination)
            continue
        sources.append(meta)
        scene_assets.append({"scene": i, "kind": kind, **meta})
        if use_current:
            photo, relevance = current.with_photo(folder, media, meta, i)
            photos.append(photo)
            if i == 0:
                cover_relevance = relevance
        elif position == 0 and not hot_meme:
            from tools.tech_video_review import extract_reviewed_cover
            cover_relevance = extract_reviewed_cover(media, meta["visual_review"], cover_photo)
        if hot_editorial.active(script):
            kwargs["editorial_layout"] = True
            if hot_editorial.v2(script):
                kwargs["editorial_grid_layout"] = True
        _render_daily_stock_segment(clip=media, source_credit="",
                                    subject_box=subject_bounds(meta), hidden_lead_in=hidden, **kwargs)
        parts.append(destination)
    if hot_meme:
        card_count = sum(meta.get("kind") == "source_explainer_card" for meta in scene_assets)
        print(f"WHITE_EXPLAINER_CARD_COUNT count={card_count} scenes={len(scene_assets)}", flush=True)
    dating = {"original_day": day} if script.get("replay") else {}
    cover = folder / "reel_cover.jpg"
    options = {}
    if use_current:
        story_id = current.digest(sorted(s["url"] for s in script["sources"]))
        story = current.make_story(story_id, "Hot News" if script.get("slot") == "hot" else series, day,
                                   script["headline_claim"]["text"], [s["newsroom"] for s in script["sources"]],
                                   script["narration"])
        layout = current.plan(story, photos)
        current.validate_layout(layout, visuals=scene_assets, photo_proof=cover_relevance)
        script["brand_v4"] = layout
        options["current_layout"] = layout
    else:
        script.pop("brand_v4", None)
        if not white:
            cover = render_reel_cover(cover_photo, script["headline_claim"]["text"], cover, series=series, **dating)
    dump(folder / "video_sources.json", sources)
    listing = folder / "scenes.txt"
    if "'" in str(folder.resolve()):
        raise ValueError("Output path cannot contain apostrophes")
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    video = folder / "evening-briefing.mp4"
    # Copying concatenated H.264 packets preserves small timestamp gaps across
    # video and photo segments. The Hot path later burns a frame-locked caption
    # rail; normalize that body to CFR 30 before the overlay pass.
    body_video = (["-vf", "fps=30", "-r", "30", "-c:v", "libx264", "-preset", "veryfast",
                   "-threads", "2", "-pix_fmt", "yuv420p"] if hot_meme else ["-c:v", "copy"])
    demuxer_opts = ["-reinit_filter:v", "0"] if hot_meme and hot_editorial.active(script) else []
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", *demuxer_opts, "-i", str(listing), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0", *body_video, "-c:a", "aac", "-b:a", "160k",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-t", str(duration), "-movflags", "+faststart", str(video)],
        check=True, capture_output=True)
    if white:
        end_card = white_story.finish(video, folder, script, cover_photo, words, duration, ffmpeg,
                                      footage=scene_assets)
        if script.get("manual_reel"):
            from tools.nautico_music import MISSING, SINGLE_VERSION, apply

            tail = (hot_editorial.ENDING_SECONDS * 2 if hot_editorial.new_ending(script) else 0)
            script["nautico_music"] = apply(video, duration, ffmpeg, ffprobe, kit=music_kit,
                                            last_track=last_track, tail_seconds=tail,
                                            voice_end_seconds=round(duration * white_spoken.FPS) / white_spoken.FPS
                                            if tail else None,
                                            single_file=script.get("fresh_hot_music") == SINGLE_VERSION)
            if script["nautico_music"] == MISSING:
                print(MISSING, flush=True)
            end_card["video_sha256"] = digest(video)
    else:
        end_card = apply_end_card(video, folder,
            source_credits(script["sources"]), ffmpeg, ffprobe,
            series=series, background_photo=cover_photo, opening_cover=cover, **options)
    script["visual_credits"] = end_card.get("caption_credits", [])
    # Recovery is operational metadata, not the audience-facing hook. Version
    # this in the saved script so already approved exports still validate.
    script["caption_style"] = "story_first_v1"
    dump(folder / "script.json", script)
    caption = build_caption(script)
    (folder / "caption.txt").write_text(caption, encoding="utf-8")
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end_card, allow_white=white)
    quality.update(version=script["version"], script_sha256=digest(folder / "script.json"),
        cover_sha256=digest(cover), caption_sha256=digest(folder / "caption.txt"),
        source_end_card=end_card, fact_review=script["fact_review"],
        caption_timing="speech_word_boundaries", narration_pacing="syntax_pauses_v1", human_video_review="not_automated",
        body_layout=white_story.FORMAT if white else BODY_LAYOUT, cover_date=day if script.get("replay") else None,
        visual_assets=sources, scene_visuals=scene_assets)
    quality["render_run_id"] = os.getenv("GITHUB_RUN_ID", "")
    if script.get("manual_reel"):
        quality["nautico_music"] = script["nautico_music"]
    if white:
        quality["white_words"] = words
        quality["brand"] = {"cover": {"sha256": digest(cover),
            "photo": {"sha256": digest(cover_photo)}}, "cover_relevance": cover_relevance}
        if script.get("rotating_photo_card") is not None:
            quality["brand"]["cover"]["photo_card"] = script["rotating_photo_card"]
    else:
        quality["brand"] = {"caption_tokens": brand.current_tokens() if use_current else brand.tokens(),
            "cover": brand.manifest(cover), "end": brand.manifest(folder / "source_end_card.png"),
            "cover_relevance": cover_relevance}
    dump(folder / "video_quality.json", quality)
    from tools.prepublish_qa import check_reel
    check_reel(folder)
    return quality


def build_caption(script):
    from tools.post_contract import caption, omits_caption_why
    from tools.reel_formats import marker_for
    from tools.brand import first_sentence
    hook = first_sentence(script["scenes"][0]["narration"])
    if script.get("brand_v4"):
        from tools.brand_current import caption as current_caption
        claim = script["headline_claim"]
        return current_caption(script["brand_v4"], claim["text"], script.get("why_it_matters") or script["caption"],
                               attributed_to=[ref["publisher"] for ref in claim["evidence"]],
                               credits=script.get("visual_credits", []),
                               marker=marker_for(script["date"], script["edition"]))
    facts = [scene["narration"] for scene in script["scenes"]]
    from tools.white_story import FORMAT
    if script.get("presentation") == FORMAT:
        title = script["headline_claim"]["text"]
        # Preserve the whole spoken lead when it adds detail to the headline.
        if title != hook and re.findall(r"\w+", title.casefold()) == re.findall(r"\w+", hook.casefold()):
            facts[0] = facts[0][len(hook):].strip()
        hook = title
    if script.get("pilot"):
        hook = f"PILOT — {script['date']}\n" + hook
    elif script.get("replay") and script.get("caption_style") != "story_first_v1":
        hook = f"CATCH-UP — {script['date']}\n" + hook
    edition = script.get("edition", "after_close")
    slot = script.get("slot", "news") if script.get("manual_reel") else "news"
    result = caption(hook, facts,
        script.get("why_it_matters") or script["caption"], script["question"],
        [source["newsroom"] for source in script["sources"]],
        marker=marker_for(script["date"], edition, slot=slot), credits=script.get("visual_credits", []),
        omit_why=omits_caption_why(script, edition))
    if script.get("one_button_hot"):
        from tools.instagram_tags import prepare_instagram_caption
        return prepare_instagram_caption(result)
    return result


def render_card_mode(script, audio, words, folder, ffmpeg, ffprobe, *, assets_folder=None,
                     cuts=None, visual_reference=False):
    """Package approved local visuals with the exact saved narration."""
    from tools import brand
    from tools.news_card_plan import validate_cards
    from tools.prepublish_qa import check_reel
    from tools.reel_credits import apply_end_card
    from tools.video_briefing import verify_media

    if (script.get("edition") != "tech_files" or not script.get("pilot")
            or os.getenv("GITHUB_ACTIONS") or os.getenv("GITHUB_EVENT_NAME")
            or os.getenv("PUBLISH_EVENING", "").lower() == "true"):
        raise ValueError("Card rendering is available only in a local Tech Files preview")
    brand.reel_voice()
    script = {**script, "cards": validate_cards(script, visual_reference=visual_reference)}
    video, cover, timings, visuals, frame = render_white_card_body(
        script, audio, words, folder, ffmpeg, ffprobe, assets_folder=assets_folder, cuts=cuts,
        visual_reference=visual_reference)
    assets = [visual["asset"] for visual in visuals if "asset" in visual]
    dump(folder / "card_assets.json", assets)
    credits = list(dict.fromkeys(asset["credit"] for asset in assets))
    sources = list(dict.fromkeys(item["newsroom"] for item in script["sources"]))
    caption = "\n\n".join(filter(None, [script.get("caption") or script["title"],
                                            "Source: " + ", ".join(sources) + "\n" + script["sources"][0]["url"],
                                            *credits]))
    (folder / "caption.txt").write_text(caption + "\n", encoding="utf-8")
    end_card = None
    if not visual_reference:
        end_card = apply_end_card(video, folder, source_credits(script["sources"]), ffmpeg, ffprobe,
                                  background_photo=cover)
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end_card)
    quality.update(card_preview_only=True, visual_reference=visual_reference, card_cover_time=frame,
                   card_timing=timings, cover_sha256=digest(cover), speech_sha256=digest(audio),
                   source_end_card=end_card, timing_basis="approved reference cuts" if cuts is not None else "speech word boundaries")
    script["card_preview_only"] = True
    script["speech_start_seconds"] = words[0]["start"]
    dump(folder / "script.json", script)
    dump(folder / "speech_timing.json", words)
    quality.update(script_sha256=digest(folder / "script.json"), plan_sha256=digest(folder / "card_plan.json"),
                   assets_sha256=digest(folder / "card_assets.json"), caption_sha256=digest(folder / "caption.txt"))
    dump(folder / "video_quality.json", quality)
    check_reel(folder, quality=quality, script=script, local_cards=True)
    return quality


def render_white_card_body(script, audio, words, folder, ffmpeg, ffprobe, *, assets_folder=None, cuts=None,
                           visual_reference=False, transport_assets=False, hot_claim=None,
                           require_story_opening=False, asset_prefix="hot"):
    from tools.news_card_plan import card_boundaries
    from tools.news_card_render import encoder, render_card_segments
    from tools.news_card_visuals import ROOT as VISUAL_ROOT, asset_file, library_backdrop, resolve_visuals
    from tools.reel_credits import decoded_frame
    from tools.video_briefing import align_scenes
    from tools.youtube_daily import _media_duration

    folder.mkdir(parents=True, exist_ok=True)
    duration = _media_duration(audio, ffprobe)
    align_scenes(script, words, duration)
    if hot_claim is not None and visual_reference:
        raise ValueError("Hot cannot use a visual reference")
    if cuts is not None and not visual_reference:
        raise ValueError("Only the verified visual reference has explicit cuts")
    boundaries = cuts if cuts is not None else card_boundaries(script, words, duration)
    if (len(boundaries) != len(script["cards"]) + 1 or boundaries[0] != 0
            or any(not left < right for left, right in zip(boundaries, boundaries[1:]))):
        raise ValueError("Invalid card timeline")
    timings = [{"start": start, "end": end} for start, end in zip(boundaries, boundaries[1:])]
    white = bool(script.get("white_spoken"))
    if white:
        from tools.white_story_edit import parody_time
        from tools.news_card_plan import default_cards
        for index, (card, timing) in enumerate(zip(script["cards"], timings)):
            if card["kind"] == "meme" and parody_time(timing["start"], timing["end"]) is None:
                script["cards"][index] = default_cards(script["scenes"])[index]
                script["white_meme"]["reason"] = "parody_beat_too_short"
    assets_folder = Path(assets_folder or folder)
    visuals = resolve_visuals(script, assets_folder, reference=visual_reference)
    if white:
        from tools.news_card_render import hot_parody_plates
        from tools.news_card_visuals import fact_rows
        from tools.white_story_edit import finish_meme

        for index, visual in enumerate(visuals):
            if visual["kind"] != "parody_art":
                continue
            input_dir = VISUAL_ROOT if visual["asset"].get("library_id") else assets_folder
            try:
                hot_parody_plates(script, script["cards"][index], visual, input_dir)
            except (OSError, ValueError, KeyError):
                card = default_cards(script["scenes"])[index]
                script["cards"][index] = card
                visuals[index] = {"kind": "sourced_fact_graphic", "facts": fact_rows(script, card, index, False)}
                script["white_meme"]["reason"] = "parody_does_not_fit"
        finish_meme(script, visuals)
    if require_story_opening and visuals[0]["kind"] != "cleared_subject_footage":
        raise ValueError("White opening requires cleared moving footage of the reviewed story")
    for index, visual in enumerate(visuals):
        if "asset" not in visual:
            continue
        asset = visual["asset"]
        source = (asset_file(VISUAL_ROOT, library_backdrop(script)) if asset.get("library_id")
                  else asset_file(assets_folder, asset))
        if transport_assets:
            visual["asset"] = {**visual["asset"], "file": f"{asset_prefix}-asset-{index}"}
        target = folder / visual["asset"]["file"]
        if source.resolve() != target.resolve():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    parts = render_card_segments(script, timings, words, visuals, folder, ffmpeg, ffprobe, hot_claim=hot_claim)
    listing = folder / "news-cards-concat.txt"
    listing.write_text("".join(f"file '{part.name}'\n" for part in parts))
    video, cover = folder / "evening-briefing.mp4", folder / "reel_cover.jpg"
    encoder(ffmpeg, "-f", "concat", "-safe", "1", "-i", listing, "-i", audio, "-map", "0:v:0",
            "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-af", "apad",
            "-t", boundaries[-1], "-movflags", "+faststart", video)
    frame = min(1.2, timings[0]["end"] / 2)
    decoded_frame(video, ffmpeg, frame).save(cover, "JPEG", quality=96)
    if white:
        from tools.white_spoken import burn
        burn(video, script, words, duration, ffmpeg)
    return video, cover, timings, visuals, frame

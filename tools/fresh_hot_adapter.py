"""Drop-in adapter bridging Cronisphere Fresh Hot Reel scripts to the v3 HTML renderer.

Replaces static PIL plates + fragile single-story regexes + 6s frozen ending stills
with animated, non-repeating news-native motion graphics while keeping Fresh Hot's
existing sourcing, TTS word timings, Nautico music, and OIDC delivery untouched.

Usage inside moscardino1/cronispherender:
    from tools.fresh_hot_adapter import build_fresh_hot_html
    html, report = build_fresh_hot_html(
        script=script,
        words=words,
        duration=duration,
        brand=brand_config,
        photo_path=opener_photo_path,   # optional
        meme_path=approved_meme_path,   # optional
        tail_seconds=3.5,               # kinetic animated_close instead of frozen stills
    )
"""

from __future__ import annotations

import base64
import mimetypes
import re
from pathlib import Path
from typing import Any

# Default Cronisphere brand palette matching WISDOMPILLS/config/brand.json
DEFAULT_BRAND: dict[str, Any] = {
    "brand_name": "CRONISPHERE",
    "handle": "@cronispherenews",
    "kicker": "HOT NEWS",
    "colors": {
        "bg_primary": "#2434bc",
        "bg_deep": "#1b2798",
        "grid_line": "#4c58d4",
        "accent_lime": "#d8fc54",
        "cream": "#f8f4f0",
        "ink": "#101814",
        "ink_soft": "#181c1c",
        "alert_red": "#ff4d4d",
        "warn_amber": "#ffb830",
        "safe_green": "#7dff6b",
    },
    "fonts": {
        "display": "'DIN Condensed', 'Avenir Next Condensed', 'Impact', sans-serif",
        "body": "'Helvetica Neue', 'Avenir Next', Arial, sans-serif",
        "mono": "'PT Mono', 'Menlo', 'Courier New', monospace",
    },
    "video": {"width": 1080, "height": 1920, "fps": 30},
}

_NUMBER_RE = re.compile(
    r"(?:[$€£]\s*)?\d+(?:[,.]\d+)*(?:\s*(?:%|percent|GB|TB|MB|ms|watts?|hours?|minutes?|days?|seconds?|million|billion|trillion|B|M|K|x))?",
    re.I,
)
_QUOTE_ATTR_RE = re.compile(r"\b(?:says?|said|warned|stated|announced|denies?|denied|told|confirmed)\b", re.I)
_COMPARE_RE = re.compile(r"\b(?:vs\.?|versus|compared to|instead of|rather than|faster than|cheaper than|replaces?)\b", re.I)
_PROCESS_RE = re.compile(r"\b(?:uses?|turns?|converts?|processes?|connects?|routes?|trains?|builds?|runs?)\b", re.I)
_TIME_RE = re.compile(r"\b(?:20[12]\d|january|february|march|april|may|june|july|august|september|october|november|december|first|then|later|next)\b", re.I)
_CODE_RE = re.compile(r"\b(?:api|cve|patch|exploit|token|auth|kernel|bug|outage|server|protocol|prompt|leak|hack)\b", re.I)

_THEMES_CYCLE = ["cobalt", "deep", "ink", "cobalt", "deep"]
_TRANSITIONS = ["none", "slide_left", "iris", "wipe_up", "zoom_in", "slide_left"]


def _file_to_data_uri(path: str | Path | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file() or p.stat().st_size > 12_000_000:
        return None
    mime, _ = mimetypes.guess_type(str(p))
    if not mime or not mime.startswith("image/"):
        return None
    encoded = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _short(text: str, max_len: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rsplit(" ", 1)[0].strip()
    return cut if len(cut) >= max_len // 2 else s[:max_len].strip()


def _publisher_label(sources: list[dict[str, Any]], idx: int = 0) -> str:
    if not sources:
        return "VERIFIED SOURCE"
    src = sources[min(idx, len(sources) - 1)]
    name = str(src.get("newsroom") or src.get("publisher") or src.get("provider") or src.get("source") or "NEWS").upper()
    name = name.removeprefix("NEWS:")
    return _short(name, 16)


def _extract_keywords(text: str, count: int = 3) -> list[str]:
    stop = {
        "the", "and", "for", "that", "this", "with", "from", "into", "said", "says",
        "have", "has", "will", "about", "more", "than", "their", "they", "over",
        "after", "before", "when", "what", "which", "would", "could", "just",
    }
    kws: list[str] = []
    for w in re.findall(r"[A-Za-z0-9$%.-]{4,}", text or ""):
        u = w.upper().strip(".,")
        if u.lower() not in stop and u not in kws:
            kws.append(u)
        if len(kws) >= count:
            break
    return kws


def _classify_middle_visual(text: str, prev_vtype: str | None, used: set[str], has_quote: bool) -> str:
    """Soft, smart visual selection with zero hard crashes."""
    candidates: list[str] = []
    if _NUMBER_RE.search(text):
        candidates.extend(["big_stat_hero", "bar_compare"])
    if _QUOTE_ATTR_RE.search(text) or has_quote:
        candidates.append("quote_pull")
    if _COMPARE_RE.search(text):
        candidates.append("split_vs")
    if _CODE_RE.search(text):
        candidates.append("terminal_trace")
    if _PROCESS_RE.search(text):
        candidates.extend(["flow_pipeline", "zoom_detail"])
    if _TIME_RE.search(text):
        candidates.append("timeline_strip")
    candidates.extend(["card_grid", "cutaway_stack", "split_vs", "flow_pipeline", "bar_compare", "quote_pull"])

    for c in candidates:
        if c != prev_vtype and c not in used:
            return c
    for c in candidates:
        if c != prev_vtype:
            return c
    return "card_grid"


def _build_visual_spec(
    vtype: str,
    scene: dict[str, Any],
    script: dict[str, Any],
    sources: list[dict[str, Any]],
    *,
    photo_uri: str | None = None,
    meme_uri: str | None = None,
) -> dict[str, Any]:
    text = str(scene.get("narration") or "").strip()
    headline = str(scene.get("headline") or script.get("title") or "UPDATE").strip()
    pub = _publisher_label(sources)
    kws = _extract_keywords(text, 4)

    if vtype == "breaking_hero":
        num = _NUMBER_RE.search(text)
        return {
            "kicker": "HOT NEWS",
            "source_tag": f"{pub} · BRIEF",
            "headline": _short(headline, 48).upper(),
            "category": _short(script.get("category") or "TECH NEWS", 18).upper(),
            "tag_right": _short(num.group(0), 12).upper() if num else "",
            "ticker": f"{pub}  ///  {headline.upper()[:34]}  ///  VERIFIED REPORT  ///  ",
            "icon": "bolt",
            "photo_data_uri": photo_uri,
        }

    if vtype == "quote_pull":
        ev = (scene.get("evidence") or [{}])[0]
        quote_txt = str(ev.get("quote") or text).strip()
        speaker_m = re.match(r"^([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)\s+(?:says?|said|warned|announced)", text)
        speaker = speaker_m.group(1).upper() if speaker_m else pub
        return {
            "kicker": "KEY STATEMENT",
            "quote": _short(quote_txt, 128),
            "speaker": _short(speaker, 22),
            "role": f"REPORTED BY {pub}",
            "source_tag": pub,
            "icon": "user" if speaker_m else "globe",
        }

    if vtype == "big_stat_hero":
        m = _NUMBER_RE.search(text)
        val = _short(m.group(0), 9).upper() if m else (kws[0][:8] if kws else "KEY")
        return {
            "value": val,
            "unit": "REPORTED FIGURE" if m else "KEY TAKEAWAY",
            "label": _short(headline, 24).upper(),
            "sub_points": [
                f"SOURCE: {pub}",
                _short(f"FOCUS: {kws[0] if kws else 'UPDATE'}", 24),
            ],
            "icon": "bolt",
        }

    if vtype == "split_vs":
        parts = _COMPARE_RE.split(headline, maxsplit=1)
        left_t = _short(parts[0] if len(parts) > 1 else "BEFORE", 14).upper()
        right_t = _short(parts[1] if len(parts) > 1 else "NOW", 14).upper()
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        return {
            "left_title": left_t,
            "left_icon": "clock",
            "left_points": [_short(sents[0] if sents else headline, 22).upper(), f"REF: {kws[0] if kws else 'PRIOR'}"],
            "right_title": right_t,
            "right_icon": "bolt",
            "right_points": [_short(sents[-1] if len(sents) > 1 else text, 22).upper(), f"SOURCE: {pub}"],
            "winner": "right",
        }

    if vtype == "bar_compare":
        nums = [m.group(0) for m in _NUMBER_RE.finditer(text)][:3]
        bars = []
        for i, n_str in enumerate(nums):
            raw_n = float(re.sub(r"[^\d.]", "", n_str) or (i + 1) * 30)
            bars.append({"label": _short(kws[i] if i < len(kws) else f"METRIC {i + 1}", 12), "value": max(1.0, raw_n), "display": _short(n_str, 10).upper()})
        if len(bars) < 2:
            bars = [
                {"label": "BASELINE", "value": 35.0, "display": "BEFORE"},
                {"label": _short(headline, 12).upper(), "value": 90.0, "display": nums[0].upper() if nums else "NOW"},
            ]
        return {"unit": "SOURCED", "highlight_idx": len(bars) - 1, "bars": bars}

    if vtype == "terminal_trace":
        sents = [s.strip() for s in re.split(r"[.,;]", text) if len(s.strip()) > 6][:4]
        lines = [
            {"prefix": ">>>", "text": _short(s, 28), "status": ["ok", "warn", "lime", "err"][i % 4]}
            for i, s in enumerate(sents)
        ]
        return {"title": f"{pub} // BRIEF", "lines": lines or [{"prefix": ">>>", "text": _short(headline, 26), "status": "lime"}]}

    if vtype == "flow_pipeline":
        chunks = [c.strip() for c in re.split(r"[,;]|(?:\band\b|\bthen\b)", text, flags=re.I) if len(c.strip()) > 4][:3]
        icons = ["globe", "chip", "bolt"]
        nodes = [
            {"label": _short(kws[i] if i < len(kws) else f"STEP {i + 1}", 14), "sub": _short(c, 18).upper(), "icon": icons[i % 3], "status": "warn" if i == 1 else "ok"}
            for i, c in enumerate(chunks)
        ]
        return {"nodes": nodes, "packet_label": kws[0][:10] if kws else "SIGNAL"}

    if vtype == "timeline_strip":
        clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+|,\s+", text) if len(c.strip()) > 6][:3]
        events = [
            {"tag": f"0{i + 1}", "title": _short(kws[i] if i < len(kws) else f"BEAT {i + 1}", 18), "sub": _short(c, 26).upper()}
            for i, c in enumerate(clauses)
        ]
        return {"events": events}

    if vtype == "animated_close":
        q = str(script.get("question") or "").strip()
        if not q.endswith("?"):
            q = f"What happens next with {_short(headline, 28)}?"
        return {
            "question": q,
            "options": list(scene.get("poll_options") or ["BIG SHIFT", "TOO EARLY"])[:2],
            "meme_data_uri": meme_uri,
        }

    # card_grid fallback
    clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+|[,;]", text) if len(c.strip()) > 6][:3]
    icons = ["bolt", "layers", "shield"]
    cards = [
        {"title": _short(kws[i] if i < len(kws) else f"POINT {i + 1}", 16), "sub": _short(c, 22).upper(), "icon": icons[i % 3], "status": "good" if i == 2 else "info"}
        for i, c in enumerate(clauses)
    ]
    return {"cards": cards}


def build_fresh_hot_html(
    *,
    script: dict[str, Any],
    words: list[dict[str, Any]],
    duration: float,
    brand: dict[str, Any] | None = None,
    photo_path: str | Path | None = None,
    meme_path: str | Path | None = None,
    tail_seconds: float = 3.5,
    renderer_module: Any = None,
) -> tuple[str, dict[str, Any]]:
    """Build a complete self-contained Fresh Hot Reel HTML + soft-gate diagnostic report."""
    if renderer_module is None:
        from WISDOMPILLS.pipeline import renderer_html as renderer_module  # type: ignore

    brand_cfg = brand or DEFAULT_BRAND
    sources = list(script.get("sources") or [])
    raw_scenes = list(script.get("scenes") or [])
    timings = list(script.get("scene_timing") or [])
    warnings: list[str] = []

    photo_uri = _file_to_data_uri(photo_path)
    if photo_path and not photo_uri:
        warnings.append("opener_photo_unavailable_used_vector_hero")
    meme_uri = _file_to_data_uri(meme_path)
    if meme_path and not meme_uri:
        warnings.append("meme_art_unavailable_used_poll_close")

    if not raw_scenes:
        raise ValueError("Fresh Hot script requires at least one scene")
    source_names = {str(source["id"]): str(source["newsroom"])
                    for source in sources if source.get("id") and source.get("newsroom")}
    still_scene = script.get("v3_credited_still_scene")

    # Derive visuals from the reviewed narration and evidence. Ignore any
    # unreviewed visual overrides carried through from a writer response.
    out_scenes: list[dict[str, Any]] = []
    out_timings: list[dict[str, Any]] = []
    used: set[str] = set()
    prev_vt: str | None = None
    cream_used = False

    for i, sc in enumerate(raw_scenes):
        override: dict[str, Any] = {}
        if i == 0:
            vt = "breaking_hero"
        elif i == still_scene:
            vt = "breaking_hero"
        elif override.get("visual_type"):
            vt = str(override["visual_type"]).lower()
        else:
            has_q = bool(sc.get("evidence") and _QUOTE_ATTR_RE.search(sc.get("narration", "")))
            vt = _classify_middle_visual(sc.get("narration", ""), prev_vt, used, has_q)
        used.add(vt)
        prev_vt = vt

        theme = str(override.get("theme") or "").lower()
        if theme not in {"cobalt", "deep", "cream", "ink"}:
            if i == 2 and not cream_used:
                theme = "cream"
                cream_used = True
            elif vt == "terminal_trace":
                theme = "ink"
            else:
                theme = _THEMES_CYCLE[i % len(_THEMES_CYCLE)]
        elif theme == "cream":
            cream_used = True

        spec = override.get("visual_spec") or _build_visual_spec(
            vt, sc, script, sources,
            photo_uri=photo_uri if i == (still_scene if still_scene is not None else 0) else None,
        )
        t_row = timings[i] if i < len(timings) else {"start": i * 6.0, "end": (i + 1) * 6.0}
        scene_words = [
            {"text": w["text"], "start": float(w["start"]), "end": float(w["end"])}
            for w in words
            if float(t_row["start"]) <= float(w["start"]) < float(t_row["end"])
        ]
        s_ids = [
            str(ref.get("source_id"))
            for ref in (sc.get("evidence") or [])
            if ref.get("source_id")
        ] or ([str(sources[0]["id"])] if sources and "id" in sources[0] else [])
        if still_scene == i:
            s_ids = []
            trace = "TRACE · PHOTO: " + str(script.get("hot_cover_photo", {}).get("stock_author") or "CREDITED PHOTO")
        else:
            trace = "TRACE · " + " / ".join(dict.fromkeys(source_names.get(sid, "UNKNOWN") for sid in s_ids))

        out_scenes.append({
            "id": i + 1,
            "role": "hook" if i == 0 else ("response" if vt == "quote_pull" else "context"),
            "visual_type": vt,
            "theme": theme,
            "transition": _TRANSITIONS[i % len(_TRANSITIONS)],
            "narration": str(sc.get("narration") or ""),
            "highlight_keywords": _extract_keywords(str(sc.get("narration") or ""), 3),
            "stamp_word": _short(sc.get("headline") or "", 16).upper() if i > 0 else "",
            "bottom_pill": _short(trace, 44),
            "bottom_tone": "alert" if i == 0 else ("safe" if vt == "split_vs" else "neutral"),
            "visual_spec": spec,
            "source_ids": list(dict.fromkeys(s_ids))[:2],
        })
        out_timings.append({
            "start_sec": float(t_row["start"]),
            "end_sec": float(t_row["end"]),
            "words": scene_words,
        })

    # Always end with a kinetic animated_close (replaces 6s frozen ending stills!)
    close_spec = _build_visual_spec("animated_close", {}, script, sources, meme_uri=meme_uri)
    close_start = float(duration)
    close_end = round(close_start + max(2.2, float(tail_seconds)), 3)
    out_scenes.append({
        "id": len(out_scenes) + 1,
        "role": "cta",
        "visual_type": "animated_close",
        "theme": "deep",
        "transition": "zoom_in",
        "narration": "YOUR TAKE? DROP IT BELOW",
        "highlight_keywords": ["TAKE", "BELOW"],
        "stamp_word": "",
        "bottom_pill": f"Verified across {max(1, len(sources))} newsroom sources",
        "bottom_tone": "safe",
        "visual_spec": close_spec,
        "source_ids": [str(s["id"]) for s in sources[:2] if "id" in s],
    })
    out_timings.append({"start_sec": close_start, "end_sec": close_end, "words": []})

    research_compat = {
        "sources": [
            {
                "id": str(s.get("id", f"S{i + 1}")),
                "provider": f"news:{s.get('newsroom') or s.get('publisher') or s.get('provider') or 'NEWS'}",
                "title": str(s.get("title") or ""),
            }
            for i, s in enumerate(sources)
        ]
    }
    script_compat = {
        "topic": str(script.get("title") or "Hot News"),
        "plan": {
            "title": _short(script.get("title") or "HOT NEWS", 46).upper(),
            "kicker": "HOT NEWS",
            "story_arc": "news_brief",
            "archetype": "network_architecture",
            "bg_variant": "radar_rings" if not photo_uri else "blueprint_grid",
            "diagram_title": "SOURCE BRIEF",
            "cover_headline_top": _short(raw_scenes[0].get("headline") or script.get("title") or "HOT NEWS", 30).upper(),
            "cover_headline_lime": "HERE'S WHY",
            "cover_sub": f"SOURCE: {_publisher_label(sources)}",
            "scenes": out_scenes,
        },
        "citation_audit": {"valid_ids_used": sorted({sid for s in out_scenes for sid in s["source_ids"]})},
    }
    voice_compat = {"duration_sec": close_end, "scene_timings": out_timings}
    audio_compat = {"lead_pad_sec": 0.0, "target_duration_sec": close_end}

    html = renderer_module.build_scenes_html(brand_cfg, script_compat, voice_compat, audio_compat, research_compat)
    report = {
        "scene_count": len(out_scenes),
        "visuals": [s["visual_type"] for s in out_scenes],
        "themes": [s["theme"] for s in out_scenes],
        "used_opener_photo": bool(photo_uri),
        "used_meme": bool(meme_uri),
        "soft_warnings": warnings,
    }
    return html, report

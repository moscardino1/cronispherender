"""Structured Tech & AI Reel script + multi-layout visual storyboard generator.

Upgrades over v1:
- 5 narrative archetypes (not just failure/fix every video)
- 9 distinct visual scene layouts with strict anti-repetition rules
- Topic-specific visual_spec payloads so every scene illustrates what is actually spoken
- Background variants + high-contrast editorial color-flip pacing (100% Cronisphere brand)
- Backward-compatible return schema for make_reel.py and tools/wisdom_pills.py
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .llm import call_llm

STORY_ARCS: dict[str, list[str]] = {
    "breakdown": ["hook", "build", "mechanism", "failure", "fix", "cta"],
    "comparison": ["hook", "side_a", "side_b", "tradeoff", "winner", "cta"],
    "timeline": ["hook", "origin", "shift", "peak", "impact", "cta"],
    "step_flow": ["hook", "input", "process", "bottleneck", "output", "cta"],
    "scale": ["hook", "baseline", "growth", "limit", "solution", "cta"],
}

VISUAL_TYPES = [
    "big_stat_hero",
    "cutaway_stack",
    "zoom_detail",
    "flow_pipeline",
    "split_vs",
    "bar_compare",
    "timeline_strip",
    "terminal_trace",
    "card_grid",
]

ALLOWED_ICONS = {
    "chip", "lock", "key", "shield", "globe", "server", "db",
    "brain", "bolt", "clock", "warning", "user", "code", "layers",
}

ALLOWED_THEMES = {"cobalt", "deep", "cream", "ink"}
ALLOWED_BG_VARIANTS = ["blueprint_grid", "drafting_dots", "radar_rings", "diag_hatch"]
ALLOWED_TRANSITIONS = ["slide_left", "zoom_in", "wipe_up", "iris"]

ARC_DEFAULT_VISUALS: dict[str, list[str]] = {
    "breakdown": ["big_stat_hero", "cutaway_stack", "zoom_detail", "terminal_trace", "card_grid", "split_vs"],
    "comparison": ["big_stat_hero", "cutaway_stack", "flow_pipeline", "split_vs", "bar_compare", "card_grid"],
    "timeline": ["big_stat_hero", "timeline_strip", "cutaway_stack", "zoom_detail", "bar_compare", "card_grid"],
    "step_flow": ["big_stat_hero", "flow_pipeline", "zoom_detail", "terminal_trace", "cutaway_stack", "card_grid"],
    "scale": ["big_stat_hero", "bar_compare", "flow_pipeline", "zoom_detail", "split_vs", "card_grid"],
}

ROLE_PREFERRED_VISUAL: dict[str, list[str]] = {
    "hook": ["big_stat_hero", "cutaway_stack", "split_vs"],
    "build": ["cutaway_stack", "flow_pipeline", "card_grid"],
    "mechanism": ["zoom_detail", "flow_pipeline", "terminal_trace"],
    "failure": ["terminal_trace", "cutaway_stack", "card_grid"],
    "fix": ["card_grid", "split_vs", "cutaway_stack"],
    "side_a": ["cutaway_stack", "card_grid", "terminal_trace"],
    "side_b": ["flow_pipeline", "zoom_detail", "bar_compare"],
    "tradeoff": ["split_vs", "bar_compare", "card_grid"],
    "winner": ["bar_compare", "split_vs", "big_stat_hero"],
    "origin": ["timeline_strip", "cutaway_stack"],
    "shift": ["flow_pipeline", "zoom_detail", "timeline_strip"],
    "peak": ["big_stat_hero", "bar_compare", "zoom_detail"],
    "impact": ["card_grid", "split_vs", "bar_compare"],
    "input": ["flow_pipeline", "terminal_trace"],
    "process": ["zoom_detail", "cutaway_stack", "flow_pipeline"],
    "bottleneck": ["bar_compare", "terminal_trace", "zoom_detail"],
    "output": ["card_grid", "split_vs", "big_stat_hero"],
    "baseline": ["bar_compare", "big_stat_hero", "cutaway_stack"],
    "growth": ["timeline_strip", "bar_compare", "flow_pipeline"],
    "limit": ["zoom_detail", "terminal_trace", "bar_compare"],
    "solution": ["split_vs", "cutaway_stack", "card_grid"],
    "cta": ["card_grid", "split_vs", "big_stat_hero"],
}

SYSTEM_PROMPT = """You are the head technical writer and motion-graphics director for Cronisphere, a crisp viral Tech & AI Instagram Reels channel.

Your #1 goal is VISUAL VARIETY AND REAL EXPLANATION — every scene must visually TEACH the exact concept being spoken, never repeat the same layout twice in a row.

Rules:
1. Punchy, crystal-clear English narration (ELI12 — smart, zero fluff, hook in sentence 1).
2. Total narration MUST be 110 to 138 words across 6 scenes (42–54 seconds spoken). Each scene: 18–23 words.
3. Technical accuracy is critical: NEVER invent fake key sizes, CVEs, benchmarks, or stats. For bar_compare or big_stat_hero, only use numbers grounded in SOURCES (or qualitative relative scale labels clearly marked).
4. Every single scene MUST include "source_ids" referencing ONLY IDs from SOURCES.
5. Choose the BEST "story_arc" for the topic (do NOT default to breakdown unless it's genuinely a mechanism/failure/fix topic):
   - "breakdown": how a system/hack breaks and gets fixed
   - "comparison": A vs B, old vs new, myth vs reality
   - "timeline": how a tech evolved or how an incident unfolded
   - "step_flow": journey of data/request/signal through a pipeline
   - "scale": why a number, growth curve, or physical limit matters
6. Use AT LEAST 5 DIFFERENT "visual_type" values across the 6 scenes. NEVER put the same visual_type on two consecutive scenes!
7. Populate concise, topic-specific "visual_spec" fields for every scene (real names like "KV CACHE", "OAUTH TOKEN", "SYN/ACK", NEVER generic "NODE A" or "B1").
8. Use "theme": "cream" on EXACTLY 1 high-impact scene (never scene 1) and "ink" on 1–2 technical/alert scenes for editorial contrast. Rest: "cobalt" or "deep".
9. Never repeat a closing clause across scenes.
10. Return ONLY valid JSON matching the requested schema."""


def _build_user_prompt(topic: str, research: dict[str, Any]) -> str:
    sources = research.get("sources", [])
    source_lines = []
    for s in sources:
        source_lines.append(
            f"- [{s['id']}] ({s['provider']}, {s.get('published_at','')}) {s['title']}\n"
            f"  Snippet: {s['snippet']}\n"
            f"  URL: {s['url']}"
        )
    sources_block = "\n".join(source_lines) if source_lines else "- [NONE] No external sources fetched."

    return f"""TOPIC: {topic}

SOURCES (cite ONLY these IDs):
{sources_block}

Choose:
- "story_arc": one of "breakdown", "comparison", "timeline", "step_flow", "scale"
- "archetype": one of "crypto_vault", "neural_stack", "network_architecture", "system_cutaway"
- "bg_variant": one of "blueprint_grid", "drafting_dots", "radar_rings", "diag_hatch"

Available "visual_type" values and their exact "visual_spec" shape:
1. "big_stat_hero": {{"value": "4-7 chars", "unit": "short", "label": "short", "sub_points": ["SHORT A", "SHORT B"], "icon": "<icon>"}}
2. "cutaway_stack": {{"layers": [{{"label": "BOTTOM", "sub": "detail", "icon": "<icon>"}}, {{"label": "MIDDLE", "sub": "detail", "icon": "<icon>"}}, {{"label": "TOP", "sub": "detail", "icon": "<icon>"}}], "active_idx": 1, "effect": "none|leak|attack|shield", "badge_label": "short"}}
3. "zoom_detail": {{"title": "SHORT TITLE", "formula": "4-16 chars", "caption": "short", "wave_mode": "sine|bars|matrix|pulse", "badge": "none|check|cross", "icon": "<icon>"}}
4. "flow_pipeline": {{"nodes": [{{"label": "STEP 1", "sub": "short", "icon": "<icon>", "status": "ok|warn|hot"}}], "packet_label": "short"}} (3 or 4 nodes)
5. "split_vs": {{"left_title": "SHORT", "left_icon": "<icon>", "left_points": ["short 1", "short 2"], "right_title": "SHORT", "right_icon": "<icon>", "right_points": ["short 1", "short 2"], "winner": "left|right|none"}}
6. "bar_compare": {{"unit": "short", "highlight_idx": 1, "bars": [{{"label": "SHORT", "value": 80, "display": "80%"}}, {{"label": "SHORT", "value": 20, "display": "20%"}}]}} (2-4 bars, real numbers only or relative 1-100 scale with display like "LOW/HIGH")
7. "timeline_strip": {{"events": [{{"tag": "2017", "title": "SHORT", "sub": "short detail"}}]}} (3-4 events)
8. "terminal_trace": {{"title": "SHORT // LOG", "lines": [{{"prefix": ">>>", "text": "short line", "status": "ok|err|warn|lime"}}]}} (4 lines max)
9. "card_grid": {{"cards": [{{"title": "SHORT", "sub": "short", "icon": "<icon>", "status": "good|bad|info"}}]}} (3-4 cards)

Valid <icon> names: chip, lock, key, shield, globe, server, db, brain, bolt, clock, warning, user, code, layers.

Return strictly this JSON object (no markdown, no placeholder text):
{{
  "title": "<uppercase title, up to 6 words>",
  "kicker": "<2 uppercase words>",
  "story_arc": "<breakdown|comparison|timeline|step_flow|scale>",
  "archetype": "<crypto_vault|neural_stack|network_architecture|system_cutaway>",
  "bg_variant": "<blueprint_grid|drafting_dots|radar_rings|diag_hatch>",
  "diagram_title": "<short uppercase label>",
  "layers": [
    {{"id": "L1", "label": "<bottom layer>", "sub": "<tiny tech subtitle>"}},
    {{"id": "L2", "label": "<middle layer>", "sub": "<tiny tech subtitle>"}},
    {{"id": "L3", "label": "<top layer>", "sub": "<tiny tech subtitle>"}}
  ],
  "cover_headline": "<one grammatical uppercase headline, at most 6 words>",
  "cover_sub": "<short uppercase sub-tag>",
  "caption": "<2 punchy paragraphs + question CTA grounded in sources>",
  "hashtags": ["#tech", "#ai", "#explained", "#engineering", "#cronisphere"],
  "scenes": [
    {{
      "id": 1,
      "role": "<role matching story_arc>",
      "visual_type": "<one of the 9 visual_type values>",
      "theme": "<cobalt|deep|cream|ink>",
      "transition": "<slide_left|zoom_in|wipe_up|iris>",
      "narration": "<18-23 spoken words>",
      "focus_layer": "L3",
      "highlight_keywords": ["<WORD1>", "<WORD2>"],
      "metric_pill": "<short stat or spec>",
      "stamp_word": "<1-2 punchy uppercase words>",
      "bottom_pill": "<4-7 word takeaway>",
      "bottom_tone": "neutral|alert|safe",
      "magnifier": {{"show": false, "title": "", "code": "", "badge": "none"}},
      "arrows": {{"show": false, "mode": "none", "label": ""}},
      "visual_spec": {{}},
      "source_ids": ["S1"]
    }}
  ]
}}

Critical constraints:
- Exactly 6 scenes matching the chosen story_arc roles in order.
- At least 5 distinct visual_type values across the 6 scenes; NEVER repeat adjacent visual_type.
- Put "theme": "cream" on exactly 1 scene (prefer scene 3, 4, or 5) and "ink" on 1-2 scenes.
- Keep TOTAL narration strictly under 138 words.
- Every scene must cite at least one valid source ID from SOURCES."""


def _smart_trim(text: str, max_len: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = re.sub(r"\$?\s*(\d+(?:\.\d+)?)\s*billion(?:\s+us)?\s+dollars?", r"$\1B", s, flags=re.I)
    s = re.sub(r"\$?\s*(\d+(?:\.\d+)?)\s*million(?:\s+us)?\s+dollars?", r"$\1M", s, flags=re.I)
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rsplit(" ", 1)[0].strip()
    return cut if len(cut) >= max_len // 2 else s[:max_len].strip()


def _clean_icon(val: Any, fallback: str = "chip") -> str:
    s = str(val or "").strip().lower()
    return s if s in ALLOWED_ICONS else fallback


def _default_icon_for_archetype(archetype: str) -> str:
    return {
        "crypto_vault": "lock",
        "neural_stack": "brain",
        "network_architecture": "globe",
        "system_cutaway": "chip",
    }.get(archetype, "chip")


def _parse_numeric(raw: Any, fallback: float = 50.0) -> float:
    if isinstance(raw, (int, float)):
        return float(max(0.0, raw))
    m = re.search(r"(\d+(?:\.\d+)?)", str(raw or "").replace(",", ""))
    return float(m.group(1)) if m else fallback


def _extract_short_words(narration: str, count: int = 3) -> list[str]:
    stop = {
        "the", "and", "for", "that", "this", "with", "from", "into", "your", "they",
        "when", "what", "how", "why", "who", "are", "was", "were", "have", "has",
        "had", "not", "but", "you", "can", "will", "all", "its", "their", "just",
        "about", "more", "than", "then", "every", "single", "only", "still", "over",
    }
    words = []
    for w in re.findall(r"[A-Za-z0-9$-]+", narration or ""):
        lw = w.lower()
        if len(lw) >= 4 and lw not in stop and w.upper() not in words:
            words.append(w.upper())
        if len(words) >= count:
            break
    return words or ["SIGNAL", "CORE", "OUTPUT"][:count]


def _pick_bg_variant(topic: str, candidate: Any) -> str:
    c = str(candidate or "").strip().lower()
    if c in ALLOWED_BG_VARIANTS:
        return c
    h = int(hashlib.md5(topic.encode("utf-8")).hexdigest(), 16)
    return ALLOWED_BG_VARIANTS[h % len(ALLOWED_BG_VARIANTS)]


def _sanitize_visual_spec(
    visual_type: str,
    spec: Any,
    sc: dict[str, Any],
    plan_layers: list[dict[str, Any]],
    archetype: str,
) -> dict[str, Any]:
    raw = spec if isinstance(spec, dict) else {}
    base_icon = _default_icon_for_archetype(archetype)
    narr_words = _extract_short_words(sc.get("narration", ""), 4)
    metric = sc.get("metric_pill") or ""
    stamp = sc.get("stamp_word") or narr_words[0]
    bottom = sc.get("bottom_pill") or ""

    if visual_type == "big_stat_hero":
        val = _smart_trim(raw.get("value") or (metric.split()[0] if metric else stamp), 9).upper()
        unit = _smart_trim(raw.get("unit") or (" ".join(metric.split()[1:]) if len(metric.split()) > 1 else ""), 16).upper()
        label = _smart_trim(raw.get("label") or stamp, 26).upper()
        sub_pts = [
            _smart_trim(x, 26).upper()
            for x in (raw.get("sub_points") or [])
            if str(x).strip()
        ][:2]
        if not sub_pts:
            sub_pts = [
                _smart_trim(bottom, 26).upper() if bottom else f"KEY: {narr_words[0]}",
                f"FOCUS: {plan_layers[min(2, len(plan_layers)-1)]['label']}" if plan_layers else "SYSTEM IMPACT",
            ]
        return {
            "value": val,
            "unit": unit,
            "label": label,
            "sub_points": sub_pts,
            "icon": _clean_icon(raw.get("icon"), base_icon),
        }

    if visual_type == "cutaway_stack":
        raw_layers = raw.get("layers") if isinstance(raw.get("layers"), list) else []
        icons_default = ["db", "chip", base_icon]
        layers_out = []
        for idx in range(3):
            src_l = raw_layers[idx] if idx < len(raw_layers) and isinstance(raw_layers[idx], dict) else (
                plan_layers[idx] if idx < len(plan_layers) else {}
            )
            layers_out.append({
                "label": _smart_trim(src_l.get("label") or f"LAYER {idx + 1}", 18).upper(),
                "sub": _smart_trim(src_l.get("sub") or "", 24).upper(),
                "icon": _clean_icon(src_l.get("icon"), icons_default[idx]),
            })
        eff = str(raw.get("effect") or "").lower()
        if eff not in {"none", "leak", "attack", "shield"}:
            amode = (sc.get("arrows") or {}).get("mode", "none")
            if "leak" in amode:
                eff = "leak"
            elif "attack" in amode:
                eff = "attack"
            elif "shield" in amode or "flow" in amode:
                eff = "shield"
            else:
                eff = "none"
        active_idx = raw.get("active_idx", {"L1": 0, "L2": 1, "L3": 2}.get(sc.get("focus_layer", "L2"), 1))
        try:
            active_idx = max(0, min(2, int(active_idx)))
        except Exception:
            active_idx = 1
        return {
            "layers": layers_out,
            "active_idx": active_idx,
            "effect": eff,
            "badge_label": _smart_trim(raw.get("badge_label") or (sc.get("arrows") or {}).get("label") or "", 22).upper(),
        }

    if visual_type == "zoom_detail":
        mag = sc.get("magnifier") or {}
        wave_mode = str(raw.get("wave_mode") or "sine").lower()
        if wave_mode not in {"sine", "bars", "matrix", "pulse"}:
            wave_mode = "matrix" if archetype == "neural_stack" else "sine"
        badge = str(raw.get("badge") or mag.get("badge") or "none").lower()
        if badge not in {"none", "check", "cross"}:
            badge = "cross" if sc.get("bottom_tone") == "alert" else ("check" if sc.get("bottom_tone") == "safe" else "none")
        return {
            "title": _smart_trim(raw.get("title") or mag.get("title") or stamp, 22).upper(),
            "formula": _smart_trim(raw.get("formula") or mag.get("code") or narr_words[0], 18),
            "caption": _smart_trim(raw.get("caption") or metric or bottom, 28).upper(),
            "wave_mode": wave_mode,
            "badge": badge,
            "icon": _clean_icon(raw.get("icon"), base_icon),
        }

    if visual_type == "flow_pipeline":
        raw_nodes = raw.get("nodes") if isinstance(raw.get("nodes"), list) else []
        nodes_out = []
        statuses = {"ok", "warn", "hot"}
        default_icons = ["user", base_icon, "server", "shield"]
        for i, n in enumerate(raw_nodes[:4]):
            if not isinstance(n, dict):
                continue
            st = str(n.get("status") or "ok").lower()
            nodes_out.append({
                "label": _smart_trim(n.get("label") or f"STEP {i + 1}", 14).upper(),
                "sub": _smart_trim(n.get("sub") or "", 18).upper(),
                "icon": _clean_icon(n.get("icon"), default_icons[i % len(default_icons)]),
                "status": st if st in statuses else "ok",
            })
        if len(nodes_out) < 3:
            nodes_out = [
                {"label": _smart_trim(plan_layers[0]["label"], 14).upper(), "sub": "INPUT", "icon": "user", "status": "ok"},
                {"label": _smart_trim(plan_layers[1]["label"], 14).upper(), "sub": "PROCESS", "icon": base_icon, "status": "warn" if sc.get("bottom_tone") == "alert" else "ok"},
                {"label": _smart_trim(plan_layers[2]["label"], 14).upper(), "sub": "RESULT", "icon": "shield" if sc.get("bottom_tone") == "safe" else "bolt", "status": "hot" if sc.get("bottom_tone") == "alert" else "ok"},
            ]
        return {
            "nodes": nodes_out,
            "packet_label": _smart_trim(raw.get("packet_label") or narr_words[0], 12).upper(),
        }

    if visual_type == "split_vs":
        lp = [_smart_trim(x, 22).upper() for x in (raw.get("left_points") or []) if str(x).strip()][:3]
        rp = [_smart_trim(x, 22).upper() for x in (raw.get("right_points") or []) if str(x).strip()][:3]
        if not lp:
            lp = [_smart_trim(narr_words[0], 22), "LEGACY PATH"]
        if not rp:
            rp = [_smart_trim(bottom or narr_words[-1], 22).upper(), "NEW APPROACH"]
        winner = str(raw.get("winner") or "right").lower()
        if winner not in {"left", "right", "none"}:
            winner = "right"
        return {
            "left_title": _smart_trim(raw.get("left_title") or "BEFORE", 14).upper(),
            "left_icon": _clean_icon(raw.get("left_icon"), "clock"),
            "left_points": lp,
            "right_title": _smart_trim(raw.get("right_title") or "AFTER", 14).upper(),
            "right_icon": _clean_icon(raw.get("right_icon"), "bolt"),
            "right_points": rp,
            "winner": winner,
        }

    if visual_type == "bar_compare":
        raw_bars = raw.get("bars") if isinstance(raw.get("bars"), list) else []
        bars_out = []
        for b in raw_bars[:4]:
            if not isinstance(b, dict):
                continue
            val = _parse_numeric(b.get("value"), 50.0)
            disp = _smart_trim(b.get("display") or str(int(val) if val.is_integer() else round(val, 1)), 12).upper()
            bars_out.append({
                "label": _smart_trim(b.get("label") or "ITEM", 14).upper(),
                "value": max(1.0, val),
                "display": disp,
            })
        if len(bars_out) < 2:
            bars_out = [
                {"label": _smart_trim(plan_layers[0]["label"], 12).upper(), "value": 35.0, "display": "LOW"},
                {"label": _smart_trim(plan_layers[1]["label"], 12).upper(), "value": 68.0, "display": "MED"},
                {"label": _smart_trim(plan_layers[2]["label"], 12).upper(), "value": 95.0, "display": "HIGH"},
            ]
        hi = raw.get("highlight_idx", len(bars_out) - 1)
        try:
            hi = max(0, min(len(bars_out) - 1, int(hi)))
        except Exception:
            hi = len(bars_out) - 1
        return {
            "unit": _smart_trim(raw.get("unit") or "", 10).upper(),
            "highlight_idx": hi,
            "bars": bars_out,
        }

    if visual_type == "timeline_strip":
        raw_ev = raw.get("events") if isinstance(raw.get("events"), list) else []
        events_out = []
        for i, ev in enumerate(raw_ev[:4]):
            if not isinstance(ev, dict):
                continue
            events_out.append({
                "tag": _smart_trim(ev.get("tag") or f"0{i + 1}", 10).upper(),
                "title": _smart_trim(ev.get("title") or "MILESTONE", 20).upper(),
                "sub": _smart_trim(ev.get("sub") or "", 28).upper(),
            })
        if len(events_out) < 3:
            events_out = [
                {"tag": "01", "title": _smart_trim(plan_layers[0]["label"], 20).upper(), "sub": "START POINT"},
                {"tag": "02", "title": _smart_trim(plan_layers[1]["label"], 20).upper(), "sub": "TURNING POINT"},
                {"tag": "03", "title": _smart_trim(plan_layers[2]["label"], 20).upper(), "sub": _smart_trim(stamp, 24).upper()},
            ]
        return {"events": events_out}

    if visual_type == "terminal_trace":
        raw_lines = raw.get("lines") if isinstance(raw.get("lines"), list) else []
        lines_out = []
        allowed_st = {"ok", "err", "warn", "lime"}
        for ln in raw_lines[:5]:
            if not isinstance(ln, dict):
                continue
            st = str(ln.get("status") or "ok").lower()
            lines_out.append({
                "prefix": _smart_trim(ln.get("prefix") or ">>>", 4),
                "text": _smart_trim(ln.get("text") or "", 30),
                "status": st if st in allowed_st else "ok",
            })
        if len(lines_out) < 2:
            is_alert = sc.get("bottom_tone") == "alert"
            lines_out = [
                {"prefix": ">>>", "text": f"INIT {narr_words[0].lower()}", "status": "ok"},
                {"prefix": "...", "text": f"CHECK {plan_layers[1]['label'].lower()}", "status": "warn"},
                {"prefix": "!!!" if is_alert else "==>", "text": _smart_trim(stamp, 26), "status": "err" if is_alert else "lime"},
            ]
        return {
            "title": _smart_trim(raw.get("title") or "SYSTEM // TRACE", 24).upper(),
            "lines": lines_out,
        }

    # card_grid default
    raw_cards = raw.get("cards") if isinstance(raw.get("cards"), list) else []
    cards_out = []
    icon_cycle = [base_icon, "shield", "bolt", "layers"]
    for i, c in enumerate(raw_cards[:4]):
        if not isinstance(c, dict):
            continue
        st = str(c.get("status") or "info").lower()
        cards_out.append({
            "title": _smart_trim(c.get("title") or f"KEY {i + 1}", 16).upper(),
            "sub": _smart_trim(c.get("sub") or "", 24).upper(),
            "icon": _clean_icon(c.get("icon"), icon_cycle[i % len(icon_cycle)]),
            "status": st if st in {"good", "bad", "info"} else "info",
        })
    if len(cards_out) < 2:
        cards_out = [
            {"title": _smart_trim(plan_layers[0]["label"], 16).upper(), "sub": _smart_trim(plan_layers[0]["sub"] or "CORE", 22).upper(), "icon": "layers", "status": "info"},
            {"title": _smart_trim(plan_layers[1]["label"], 16).upper(), "sub": _smart_trim(plan_layers[1]["sub"] or "LOGIC", 22).upper(), "icon": base_icon, "status": "info"},
            {"title": _smart_trim(stamp, 16).upper(), "sub": _smart_trim(bottom or "TAKEAWAY", 22).upper(), "icon": "shield" if sc.get("bottom_tone") == "safe" else "warning", "status": "good" if sc.get("bottom_tone") == "safe" else "bad"},
        ]
    return {"cards": cards_out}


def _choose_non_repeating_visual(
    candidate: str,
    prev_visual: str | None,
    used_visuals: list[str],
    role: str,
    story_arc: str,
    idx: int,
) -> str:
    if candidate in VISUAL_TYPES and candidate != prev_visual and candidate not in used_visuals:
        return candidate
    pool = (
        ROLE_PREFERRED_VISUAL.get(role, [])
        + [ARC_DEFAULT_VISUALS.get(story_arc, VISUAL_TYPES)[idx % 6]]
        + VISUAL_TYPES
    )
    # Prefer a visual not used yet in this reel, and never equal to prev_visual
    for v in pool:
        if v != prev_visual and v not in used_visuals:
            return v
    for v in pool:
        if v != prev_visual:
            return v
    return VISUAL_TYPES[idx % len(VISUAL_TYPES)]


_REPAIR_STOPWORDS = {
    "about", "after", "again", "also", "before", "because", "between", "could", "every",
    "from", "have", "into", "more", "their", "there", "these", "those", "through",
    "under", "using", "where", "which", "while", "would",
}


def _content_words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", text.casefold())
            if len(word) >= 5 and word not in _REPAIR_STOPWORDS}


def _uncited_source_terms(sources: list[dict[str, Any]], topic: str) -> dict[str, set[str]]:
    topic_words = _content_words(topic)
    per_source = {str(source.get("id", "")): _content_words(
        f"{source.get('title', '')} {source.get('snippet', '')}") - topic_words for source in sources}
    counts = {word: sum(word in words for words in per_source.values())
              for words in per_source.values() for word in words}
    return {sid: {word for word in words if counts[word] == 1}
            for sid, words in per_source.items()}


def _repair_narration(scenes: list[dict[str, Any]], sources: list[dict[str, Any]], topic: str) -> list[dict[str, Any]]:
    source_terms = _uncited_source_terms(sources, topic)
    for index, scene in enumerate(scenes, 1):
        cited = scene.get("source_ids") or []
        if isinstance(cited, str):
            cited = [cited]
        unsupported = set().union(*(terms for sid, terms in source_terms.items() if sid not in cited))
        narration = re.sub(r"\s+", " ", str(scene.get("narration", ""))).strip()
        kept = []
        for sentence in re.split(r"(?<=[.!?])\s+", narration):
            if _content_words(sentence) & unsupported:
                print(f"SCRIPT_REPAIR scene={scene.get('id', index)} removed={sentence!r} reason=uncited_source", flush=True)
            else:
                kept.append(sentence)
        scene["narration"] = " ".join(kept).strip()

    # The same closing phrase in multiple narrations is an LLM artifact, not a fact.
    while True:
        endings = [re.findall(r"[\w'-]+", str(scene.get("narration", "")).casefold()) for scene in scenes]
        candidates: dict[tuple[str, ...], int] = {}
        for words in endings:
            for length in range(3, len(words) + 1):
                suffix = tuple(words[-length:])
                candidates[suffix] = candidates.get(suffix, 0) + 1
        repeated = [suffix for suffix, count in candidates.items() if count >= 2]
        if not repeated:
            break
        suffix = max(repeated, key=lambda item: (len(item), item))
        for index, (scene, words) in enumerate(zip(scenes, endings), 1):
            if tuple(words[-len(suffix):]) != suffix:
                continue
            text = str(scene["narration"])
            matches = list(re.finditer(r"[\w'-]+", text))
            cut = matches[-len(suffix)].start()
            removed = text[cut:].strip().rstrip(".!? ")
            prefix = text[:cut].rstrip(" ,;:—-.!?")
            scene["narration"] = prefix + "." if prefix else ""
            print(f"SCRIPT_REPAIR scene={scene.get('id', index)} removed={removed!r} reason=repeated_ending", flush=True)

    retained = []
    cursor = 0.0
    for index, scene in enumerate(scenes, 1):
        words = len(str(scene.get("narration", "")).split())
        if words < 10:
            print(f"SCRIPT_REPAIR scene={scene.get('id', index)} removed=scene reason=under_10_words", flush=True)
            continue
        if "start_sec" in scene and "end_sec" in scene:
            duration = max(0.0, float(scene["end_sec"]) - float(scene["start_sec"]))
            scene["start_sec"], scene["end_sec"] = round(cursor, 3), round(cursor + duration, 3)
            cursor += duration
        retained.append(scene)
    if not retained:
        raise ValueError("No sufficiently cited Wisdom Pills narration remains")
    return retained


def _sanitize_plan(plan: dict[str, Any], valid_source_ids: set[str], topic: str,
                   sources: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    audit: dict[str, Any] = {
        "total_scenes": 0,
        "cited_scenes": 0,
        "valid_ids_used": [],
        "invalid_ids_removed": [],
        "uncited_scenes": [],
        "unique_visuals": 0,
        "story_arc": "",
    }
    valid_used: set[str] = set()
    invalid_removed: set[str] = set()

    scenes = plan.get("scenes") or []
    if not isinstance(scenes, list) or len(scenes) == 0:
        raise ValueError("LLM returned no scenes.")
    scenes = _repair_narration(scenes, sources or [], topic)

    allowed_archetypes = {"crypto_vault", "neural_stack", "network_architecture", "system_cutaway"}
    if plan.get("archetype") not in allowed_archetypes:
        plan["archetype"] = "system_cutaway"

    story_arc = str(plan.get("story_arc") or "").strip().lower()
    if story_arc not in STORY_ARCS:
        story_arc = "breakdown"
    plan["story_arc"] = story_arc
    plan["bg_variant"] = _pick_bg_variant(topic, plan.get("bg_variant"))

    layers = plan.get("layers") or []
    if not isinstance(layers, list) or len(layers) < 3:
        plan["layers"] = [
            {"id": "L1", "label": "FOUNDATION", "sub": "BASE PROTOCOL"},
            {"id": "L2", "label": "ENGINE LAYER", "sub": "CORE LOGIC"},
            {"id": "L3", "label": "EXPOSED EDGE", "sub": "INTERFACE"},
        ]
    else:
        for i, lyr in enumerate(layers[:3], 1):
            lyr["id"] = f"L{i}"
            lyr["label"] = _smart_trim(lyr.get("label", f"LAYER {i}"), 20).upper()
            lyr["sub"] = _smart_trim(lyr.get("sub", ""), 24).upper()
        plan["layers"] = layers[:3]

    arc_roles = STORY_ARCS[story_arc]
    prev_visual: str | None = None
    used_visuals: list[str] = []
    cream_used = False

    for i, sc in enumerate(scenes):
        sc["id"] = i + 1
        expected_role = arc_roles[min(i, len(arc_roles) - 1)]
        role = str(sc.get("role") or "").strip().lower()
        sc["role"] = role if role in ROLE_PREFERRED_VISUAL else expected_role

        if sc.get("focus_layer") not in {"L1", "L2", "L3"}:
            sc["focus_layer"] = ["L3", "L1", "L2", "L3", "L2", "L3"][min(i, 5)]
        if sc.get("bottom_tone") not in {"neutral", "alert", "safe"}:
            sc["bottom_tone"] = (
                "alert" if sc["role"] in {"hook", "failure", "bottleneck", "limit"}
                else ("safe" if sc["role"] in {"fix", "cta", "winner", "solution", "output"} else "neutral")
            )

        sc["narration"] = re.sub(r"\s+", " ", str(sc.get("narration", ""))).strip()
        sc["metric_pill"] = _smart_trim(sc.get("metric_pill", ""), 18).upper()
        sc["stamp_word"] = _smart_trim(sc.get("stamp_word", ""), 16).upper()
        sc["bottom_pill"] = _smart_trim(sc.get("bottom_pill", ""), 44)
        sc["highlight_keywords"] = [
            re.sub(r"[^a-zA-Z0-9$%-]", "", str(w)).upper()
            for w in (sc.get("highlight_keywords") or [])
            if str(w).strip()
        ][:4]

        mag = sc.get("magnifier") if isinstance(sc.get("magnifier"), dict) else {}
        sc["magnifier"] = {
            "show": bool(mag.get("show", sc["role"] in {"mechanism", "process", "limit"})),
            "title": str(mag.get("title", ""))[:18].upper(),
            "code": str(mag.get("code", ""))[:18],
            "badge": mag.get("badge") if mag.get("badge") in {"none", "check", "cross"} else "none",
        }

        arr = sc.get("arrows") if isinstance(sc.get("arrows"), dict) else {}
        mode = arr.get("mode", "none")
        if mode not in {"none", "flow_lime", "leak_red", "attack_red", "shield_lime"}:
            mode = "leak_red" if sc["role"] in {"failure", "bottleneck"} else ("shield_lime" if sc["role"] in {"fix", "solution"} else "none")
        sc["arrows"] = {
            "show": bool(arr.get("show", mode != "none")),
            "mode": mode,
            "label": str(arr.get("label", ""))[:22].upper(),
        }

        # Enforce distinct non-repeating visual_type per scene
        raw_vtype = str(sc.get("visual_type") or "").strip().lower()
        chosen_vtype = _choose_non_repeating_visual(raw_vtype, prev_visual, used_visuals, sc["role"], story_arc, i)
        sc["visual_type"] = chosen_vtype
        prev_visual = chosen_vtype
        used_visuals.append(chosen_vtype)

        # Theme pacing: keep cobalt/deep anchor, max 1 cream flip (never scene 1), ink for terminal/failure contrast
        raw_theme = str(sc.get("theme") or "").strip().lower()
        if raw_theme not in ALLOWED_THEMES:
            if chosen_vtype == "terminal_trace":
                raw_theme = "ink"
            elif i == 3 and not cream_used:
                raw_theme = "cream"
            elif i % 2 == 1:
                raw_theme = "deep"
            else:
                raw_theme = "cobalt"
        if raw_theme == "cream":
            if i == 0 or cream_used:
                raw_theme = "cobalt" if i % 2 == 0 else "deep"
            else:
                cream_used = True
        sc["theme"] = raw_theme

        # Rotate scene transitions deterministically
        raw_tr = str(sc.get("transition") or "").strip().lower()
        if i == 0:
            sc["transition"] = "none"
        elif raw_tr in ALLOWED_TRANSITIONS:
            sc["transition"] = raw_tr
        else:
            sc["transition"] = "iris" if chosen_vtype == "zoom_detail" else ALLOWED_TRANSITIONS[i % len(ALLOWED_TRANSITIONS)]

        # Sanitize structured visual_spec with topic-aware fallbacks
        sc["visual_spec"] = _sanitize_visual_spec(chosen_vtype, sc.get("visual_spec"), sc, plan["layers"], plan["archetype"])

        raw_ids = sc.get("source_ids") or []
        if isinstance(raw_ids, str):
            raw_ids = [raw_ids]
        clean_ids: list[str] = []
        for cid in raw_ids:
            cid_str = str(cid).strip().upper()
            if cid_str in valid_source_ids:
                if cid_str not in clean_ids:
                    clean_ids.append(cid_str)
                valid_used.add(cid_str)
            elif cid_str:
                invalid_removed.add(cid_str)
        sc["source_ids"] = clean_ids
        if clean_ids:
            audit["cited_scenes"] += 1
        else:
            audit["uncited_scenes"].append(sc["id"])

    # Guarantee at least one cream editorial pop scene if length >= 5
    if not cream_used and len(scenes) >= 5:
        pick = next((idx for idx in (3, 2, 4) if scenes[idx]["visual_type"] != "terminal_trace"), 3)
        scenes[pick]["theme"] = "cream"

    audit["total_scenes"] = len(scenes)
    audit["valid_ids_used"] = sorted(valid_used)
    audit["invalid_ids_removed"] = sorted(invalid_removed)
    audit["unique_visuals"] = len(set(used_visuals))
    audit["story_arc"] = story_arc

    plan["title"] = _smart_trim(plan.get("title") or topic, 48).upper()
    plan["kicker"] = _smart_trim(plan.get("kicker") or "THE BREAKDOWN", 20).upper()
    plan["diagram_title"] = _smart_trim(plan.get("diagram_title") or "SYSTEM BLUEPRINT", 26).upper()
    if plan.get("cover_headline"):
        headline = re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan["cover_headline"]), flags=re.I)
        plan["cover_headline"] = " ".join(headline.split()[:6]).upper()
    else:
        plan["cover_headline_top"] = _smart_trim(
            re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan.get("cover_headline_top") or plan["title"]), flags=re.I), 32
        ).upper()
        plan["cover_headline_lime"] = _smart_trim(
            re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan.get("cover_headline_lime") or "HOW IT WORKS"), flags=re.I), 32
        ).upper()
    plan["cover_sub"] = _smart_trim(
        re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan.get("cover_sub") or topic.upper()), flags=re.I), 36
    ).upper()
    plan["scenes"] = scenes
    return plan, audit


def generate_script(
    topic: str,
    research: dict[str, Any],
    provider: str = "ollama",
    model: str | None = None,
    ollama_url: str = "http://127.0.0.1:11434",
) -> dict[str, Any]:
    prompt = _build_user_prompt(topic, research)
    valid_ids = {s["id"] for s in research.get("sources", []) if "id" in s}

    last_err: Exception | None = None
    llm_res: dict[str, Any] = {}
    parsed: dict[str, Any] = {}

    for attempt in range(3):
        extra = ""
        if attempt == 1:
            extra = "\n\nIMPORTANT: Return STRICT valid JSON only. Keep TOTAL narration UNDER 135 words (max 22 words per scene). Use 5-6 different visual_type values."
        elif attempt == 2:
            extra = "\n\nCRITICAL: Previous output was invalid or too long. Write 16-20 words per scene ONLY. Strict valid JSON with visual_spec on every scene."
        res = call_llm(
            prompt=prompt + extra,
            system_prompt=SYSTEM_PROMPT,
            provider=provider,
            model=model,
            ollama_url=ollama_url,
            temperature=0.35 if attempt == 0 else 0.15,
        )
        llm_res = res
        try:
            cand = json.loads(res["clean_json_text"])
            scenes = cand.get("scenes") or []
            wc = sum(len(str(sc.get("narration", "")).split()) for sc in scenes)
            parsed = cand
            if 50 <= wc <= 152 or attempt == 2:
                break
        except Exception as exc:
            last_err = exc
    else:
        raise RuntimeError(f"Failed to parse valid JSON from {provider}: {last_err}")

    plan, audit = _sanitize_plan(parsed, valid_ids, topic, research.get("sources", []))
    full_narration = " ".join(sc["narration"] for sc in plan["scenes"]).strip()

    return {
        "topic": topic,
        "llm_provider": llm_res.get("provider"),
        "llm_model": llm_res.get("model"),
        "usage": llm_res.get("usage", {}),
        "prompt": prompt,
        "raw_response": llm_res.get("raw_response", ""),
        "full_narration": full_narration,
        "word_count": len(full_narration.split()),
        "citation_audit": audit,
        "plan": plan,
    }

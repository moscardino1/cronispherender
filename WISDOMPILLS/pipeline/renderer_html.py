"""Builds self-contained 1080x1920 05_scenes.html — Cronisphere Multi-Layout Visual Engine (v2).

Upgrades over v1:
- 9 distinct animated scene engines (no static diagram pinned across all 6 beats)
- 14 crisp inline geometric SVG domain icons
- Smooth deterministic scene transitions (slide_left, zoom_in, wipe_up, iris)
- 4 Cronisphere-safe background variants (blueprint_grid, drafting_dots, radar_rings, diag_hatch)
- Per-scene editorial theme flipping (cobalt, deep, cream, ink)
- 100% backward compatible with v1 02_script.json files (auto-upgrades scenes on the fly)
- Preserves exact capture.mjs contract: __TOTAL_DURATION__, __setTime(t), __setCoverMode(bool)
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

_VISUAL_TYPES = [
    "big_stat_hero",
    "cutaway_stack",
    "zoom_detail",
    "flow_pipeline",
    "split_vs",
    "bar_compare",
    "timeline_strip",
    "terminal_trace",
    "card_grid",
    "breaking_hero",
    "quote_pull",
    "animated_close",
]
_BG_VARIANTS = ["blueprint_grid", "drafting_dots", "radar_rings", "diag_hatch"]
_ROLE_TO_VTYPE = {
    "hook": "big_stat_hero",
    "build": "cutaway_stack",
    "mechanism": "zoom_detail",
    "failure": "terminal_trace",
    "fix": "card_grid",
    "cta": "split_vs",
    "side_a": "cutaway_stack",
    "side_b": "flow_pipeline",
    "tradeoff": "split_vs",
    "winner": "bar_compare",
    "origin": "timeline_strip",
    "shift": "flow_pipeline",
    "peak": "big_stat_hero",
    "impact": "card_grid",
    "input": "flow_pipeline",
    "process": "zoom_detail",
    "bottleneck": "bar_compare",
    "output": "card_grid",
    "baseline": "bar_compare",
    "growth": "timeline_strip",
    "limit": "zoom_detail",
    "solution": "split_vs",
}


def _auto_upgrade_scene(sc: dict[str, Any], idx: int, layers: list[dict[str, Any]], archetype: str, prev_vtype: str | None) -> dict[str, Any]:
    """Ensures legacy v1 02_script.json files still render with full v2 multi-layout variety."""
    out = dict(sc)
    base_icon = {"crypto_vault": "lock", "neural_stack": "brain", "network_architecture": "globe"}.get(archetype, "chip")
    role = str(out.get("role", "build")).lower()

    vtype = str(out.get("visual_type") or "").lower()
    if vtype not in _VISUAL_TYPES or vtype == prev_vtype:
        cand = _ROLE_TO_VTYPE.get(role, _VISUAL_TYPES[idx % len(_VISUAL_TYPES)])
        if cand == prev_vtype:
            cand = _VISUAL_TYPES[(idx + 2) % len(_VISUAL_TYPES)]
        vtype = cand
    out["visual_type"] = vtype

    theme = str(out.get("theme") or "").lower()
    if theme not in {"cobalt", "deep", "cream", "ink"}:
        if vtype == "terminal_trace":
            theme = "ink"
        elif idx == 3:
            theme = "cream"
        elif idx % 2 == 1:
            theme = "deep"
        else:
            theme = "cobalt"
    out["theme"] = theme

    tr = str(out.get("transition") or "").lower()
    if idx == 0:
        out["transition"] = "none"
    elif tr not in {"slide_left", "zoom_in", "wipe_up", "iris"}:
        out["transition"] = "iris" if vtype == "zoom_detail" else ["slide_left", "zoom_in", "wipe_up", "iris"][idx % 4]

    if not isinstance(out.get("visual_spec"), dict) or not out["visual_spec"]:
        mag = out.get("magnifier") or {}
        arr = out.get("arrows") or {}
        metric = str(out.get("metric_pill") or "").strip()
        stamp = str(out.get("stamp_word") or "SIGNAL").strip()
        bottom = str(out.get("bottom_pill") or "").strip()
        words = [w.upper() for w in re.findall(r"[A-Za-z0-9$-]{4,}", str(out.get("narration") or ""))[:4]] or ["INPUT", "CORE", "CHECK", "RESULT"]
        ly = layers if len(layers) >= 3 else [
            {"label": "FOUNDATION", "sub": "BASE LAYER"},
            {"label": "CORE ENGINE", "sub": "LOGIC"},
            {"label": "INTERFACE", "sub": "EXPOSED EDGE"},
        ]
        if vtype == "big_stat_hero":
            parts = metric.split()
            out["visual_spec"] = {
                "value": (parts[0] if parts else stamp)[:9].upper(),
                "unit": (" ".join(parts[1:]) if len(parts) > 1 else "")[:16].upper(),
                "label": stamp[:24].upper(),
                "sub_points": [bottom[:26].upper() or f"KEY: {words[0]}", f"CORE: {ly[1]['label'][:18].upper()}"],
                "icon": base_icon,
            }
        elif vtype == "cutaway_stack":
            mode = str(arr.get("mode", "none"))
            eff = "leak" if "leak" in mode else ("attack" if "attack" in mode else ("shield" if ("shield" in mode or "flow" in mode) else "none"))
            out["visual_spec"] = {
                "layers": [
                    {"label": ly[0]["label"][:18].upper(), "sub": ly[0].get("sub", "")[:24].upper(), "icon": "db"},
                    {"label": ly[1]["label"][:18].upper(), "sub": ly[1].get("sub", "")[:24].upper(), "icon": "chip"},
                    {"label": ly[2]["label"][:18].upper(), "sub": ly[2].get("sub", "")[:24].upper(), "icon": base_icon},
                ],
                "active_idx": {"L1": 0, "L2": 1, "L3": 2}.get(out.get("focus_layer", "L2"), 1),
                "effect": eff,
                "badge_label": str(arr.get("label") or "")[:22].upper(),
            }
        elif vtype == "zoom_detail":
            out["visual_spec"] = {
                "title": str(mag.get("title") or stamp)[:22].upper(),
                "formula": str(mag.get("code") or words[0])[:18],
                "caption": str(metric or bottom)[:28].upper(),
                "wave_mode": "matrix" if archetype == "neural_stack" else "sine",
                "badge": mag.get("badge") if mag.get("badge") in {"check", "cross"} else "none",
                "icon": base_icon,
            }
        elif vtype == "terminal_trace":
            alert = out.get("bottom_tone") == "alert"
            out["visual_spec"] = {
                "title": "SYSTEM // TRACE",
                "lines": [
                    {"prefix": ">>>", "text": f"CALL {ly[2]['label'].lower()}", "status": "ok"},
                    {"prefix": "...", "text": f"INSPECT {ly[1]['label'].lower()}", "status": "warn"},
                    {"prefix": "!!!" if alert else "==>", "text": stamp[:24], "status": "err" if alert else "lime"},
                    {"prefix": "LOG", "text": bottom[:26] or "DONE", "status": "err" if alert else "ok"},
                ],
            }
        elif vtype == "split_vs":
            out["visual_spec"] = {
                "left_title": "OLD RISK",
                "left_icon": "warning",
                "left_points": [ly[2]["label"][:20].upper(), words[0][:20]],
                "right_title": "SMART FIX",
                "right_icon": "shield",
                "right_points": [bottom[:20].upper() or "HARDENED", ly[0]["label"][:20].upper()],
                "winner": "right",
            }
        elif vtype == "flow_pipeline":
            out["visual_spec"] = {
                "nodes": [
                    {"label": ly[0]["label"][:14].upper(), "sub": "STEP 1", "icon": "user", "status": "ok"},
                    {"label": ly[1]["label"][:14].upper(), "sub": "STEP 2", "icon": base_icon, "status": "warn"},
                    {"label": ly[2]["label"][:14].upper(), "sub": "STEP 3", "icon": "shield", "status": "ok"},
                ],
                "packet_label": words[0][:10],
            }
        elif vtype == "bar_compare":
            out["visual_spec"] = {
                "unit": "",
                "highlight_idx": 2,
                "bars": [
                    {"label": ly[0]["label"][:12].upper(), "value": 34, "display": "LOW"},
                    {"label": ly[1]["label"][:12].upper(), "value": 64, "display": "MID"},
                    {"label": ly[2]["label"][:12].upper(), "value": 96, "display": "HIGH"},
                ],
            }
        elif vtype == "timeline_strip":
            out["visual_spec"] = {
                "events": [
                    {"tag": "01", "title": ly[0]["label"][:18].upper(), "sub": ly[0].get("sub", "BASE")[:24].upper()},
                    {"tag": "02", "title": ly[1]["label"][:18].upper(), "sub": ly[1].get("sub", "SHIFT")[:24].upper()},
                    {"tag": "03", "title": stamp[:18].upper(), "sub": bottom[:24].upper()},
                ],
            }
        else:
            out["visual_spec"] = {
                "cards": [
                    {"title": ly[0]["label"][:16].upper(), "sub": ly[0].get("sub", "LAYER")[:22].upper(), "icon": "layers", "status": "info"},
                    {"title": ly[1]["label"][:16].upper(), "sub": ly[1].get("sub", "CORE")[:22].upper(), "icon": base_icon, "status": "info"},
                    {"title": stamp[:16].upper(), "sub": bottom[:22].upper() or "TAKEAWAY", "icon": "shield" if out.get("bottom_tone") == "safe" else "warning", "status": "good" if out.get("bottom_tone") == "safe" else "bad"},
                ],
            }
    return out


def _cover_rows(plan: dict[str, Any]) -> tuple[str, str]:
    headline = str(plan.get("cover_headline") or "").strip()
    if not headline:
        return str(plan.get("cover_headline_top", plan["title"])), str(plan.get("cover_headline_lime", "HOW IT WORKS"))
    words = headline.split()[:6]
    if len(words) < 2:
        return headline.upper(), ""
    middle = len(" ".join(words)) / 2
    split = min(range(1, len(words)), key=lambda index: (abs(len(" ".join(words[:index])) - middle), index))
    return " ".join(words[:split]).upper(), " ".join(words[split:]).upper()


def build_scenes_html(
    brand: dict[str, Any],
    script_data: dict[str, Any],
    voice_meta: dict[str, Any],
    audio_meta: dict[str, Any],
    research: dict[str, Any],
) -> str:
    plan = script_data["plan"]
    lead = float(audio_meta.get("lead_pad_sec", 0.25))
    total_dur = float(audio_meta.get("target_duration_sec", voice_meta["duration_sec"] + 1.4))

    source_map = {}
    source_titles = {}
    for s in research.get("sources", []):
        prov = str(s.get("provider", "source")).upper()
        if prov.startswith("NEWS:"):
            prov = prov.split(":", 1)[1][:14]
        elif prov == "HACKER_NEWS":
            prov = "HN"
        source_map[s["id"]] = prov
        source_titles[s["id"]] = str(s.get("title", "")).strip().upper()

    layers = plan.get("layers", [])
    archetype = plan.get("archetype", "system_cutaway")
    bg_variant = str(plan.get("bg_variant") or "").lower()
    if bg_variant not in _BG_VARIANTS:
        h = int(hashlib.md5(str(plan.get("title", "cronisphere")).encode("utf-8")).hexdigest(), 16)
        bg_variant = _BG_VARIANTS[h % len(_BG_VARIANTS)]

    scenes_payload = []
    timings = voice_meta.get("scene_timings", [])
    prev_vtype: str | None = None
    for i, raw_sc in enumerate(plan["scenes"]):
        sc = _auto_upgrade_scene(raw_sc, i, layers, archetype, prev_vtype)
        prev_vtype = sc["visual_type"]
        tm = timings[i] if i < len(timings) else {
            "start_sec": i * 6.0,
            "end_sec": (i + 1) * 6.0,
            "words": [],
        }
        start_s = round(tm["start_sec"] + lead, 3)
        end_s = round(total_dur if i == len(plan["scenes"]) - 1 else tm["end_sec"] + lead, 3)
        words_shifted = [
            {
                "text": w["text"],
                "start": round(w["start"] + lead, 3),
                "end": round(w["end"] + lead, 3),
            }
            for w in tm.get("words", [])
        ]
        cites = [f"{cid} · {source_map.get(cid, 'SRC')}" for cid in sc.get("source_ids", [])]
        scenes_payload.append({
            **sc,
            "start": start_s,
            "end": end_s,
            "words": words_shifted,
            "cite_label": "  |  ".join(cites[:2]) if cites else "FUNDAMENTALS",
        })

    cover_top, cover_lime = _cover_rows(plan)
    first_source = scenes_payload[0]["source_ids"][0] if scenes_payload and scenes_payload[0].get("source_ids") else None
    payload = {
        "brand": brand,
        "title": plan["title"],
        "kicker": plan.get("kicker", brand.get("kicker", "THE BREAKDOWN")),
        "story_arc": plan.get("story_arc", "breakdown"),
        "archetype": archetype,
        "bg_variant": bg_variant,
        "diagram_title": plan.get("diagram_title", "SYSTEM BLUEPRINT"),
        "layers": layers,
        "cover": {
            "top": cover_top,
            "lime": cover_lime,
            "sub": plan.get("cover_sub", script_data["topic"].upper()),
            "source": f"SOURCE: {source_map.get(first_source, 'NEWS & WIKI')} - {source_titles.get(first_source, 'UNTITLED')}"
            if first_source
            else "SOURCES: WIKIPEDIA & NEWS",
        },
        "total_duration": round(total_dur, 3),
        "scenes": scenes_payload,
    }

    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    colors = brand["colors"]
    fonts = brand["fonts"]

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=1080, height=1920, initial-scale=1">
<title>{plan['title']} — Cronisphere Reel</title>
<style>
  :root {{
    --bg: {colors['bg_primary']};
    --bg-deep: {colors['bg_deep']};
    --grid: {colors['grid_line']};
    --lime: {colors['accent_lime']};
    --cream: {colors['cream']};
    --ink: {colors['ink']};
    --ink-soft: {colors['ink_soft']};
    --red: {colors['alert_red']};
    --amber: {colors['warn_amber']};
    --font-display: {fonts['display']};
    --font-body: {fonts['body']};
    --font-mono: {fonts['mono']};

    /* Active scene theme variables (updated deterministically per frame) */
    --sc-bg-a: #2c3fd8;
    --sc-bg-b: var(--bg);
    --sc-bg-c: var(--bg-deep);
    --sc-text: var(--cream);
    --sc-muted: rgba(248,244,240,0.68);
    --sc-line: rgba(76,88,212,0.40);
    --sc-chip-bg: var(--ink);
    --sc-chip-fg: var(--lime);
    --sc-accent: var(--lime);
    --sc-border: rgba(248,244,240,0.22);
    --sc-watermark: rgba(248,244,240,0.34);
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1080px;
    height: 1920px;
    overflow: hidden;
    background: var(--bg);
    font-family: var(--font-body);
    -webkit-font-smoothing: antialiased;
  }}
  #stage {{
    position: relative;
    width: 1080px;
    height: 1920px;
    overflow: hidden;
    background: radial-gradient(circle at 50% 42%, var(--sc-bg-a) 0%, var(--sc-bg-b) 56%, var(--sc-bg-c) 100%);
  }}

  /* Theme presets applied via class on #stage */
  #stage.theme-cobalt {{
    --sc-bg-a: #2d42df; --sc-bg-b: #2434bc; --sc-bg-c: #182387;
    --sc-text: #f8f4f0; --sc-muted: rgba(248,244,240,0.68);
    --sc-line: rgba(115,132,255,0.34); --sc-border: rgba(248,244,240,0.20);
    --sc-chip-bg: #101814; --sc-chip-fg: #d8fc54; --sc-accent: #d8fc54;
    --sc-watermark: rgba(248,244,240,0.34);
  }}
  #stage.theme-deep {{
    --sc-bg-a: #1a288a; --sc-bg-b: #111b66; --sc-bg-c: #0b1140;
    --sc-text: #f8f4f0; --sc-muted: rgba(248,244,240,0.65);
    --sc-line: rgba(216,252,84,0.16); --sc-border: rgba(216,252,84,0.26);
    --sc-chip-bg: #d8fc54; --sc-chip-fg: #101814; --sc-accent: #d8fc54;
    --sc-watermark: rgba(248,244,240,0.30);
  }}
  #stage.theme-cream {{
    --sc-bg-a: #fffdfb; --sc-bg-b: #f8f4f0; --sc-bg-c: #eae2d8;
    --sc-text: #101814; --sc-muted: rgba(16,24,20,0.62);
    --sc-line: rgba(36,52,188,0.16); --sc-border: rgba(16,24,20,0.22);
    --sc-chip-bg: #101814; --sc-chip-fg: #d8fc54; --sc-accent: #2434bc;
    --sc-watermark: rgba(16,24,20,0.34);
  }}
  #stage.theme-ink {{
    --sc-bg-a: #1c2822; --sc-bg-b: #101814; --sc-bg-c: #080c0a;
    --sc-text: #f8f4f0; --sc-muted: rgba(248,244,240,0.60);
    --sc-line: rgba(216,252,84,0.13); --sc-border: rgba(216,252,84,0.28);
    --sc-chip-bg: #d8fc54; --sc-chip-fg: #101814; --sc-accent: #d8fc54;
    --sc-watermark: rgba(248,244,240,0.28);
  }}

  /* 4 Cronisphere-safe background texture variants */
  #bg-pattern {{
    position: absolute;
    inset: 374px 0 266px 0;
    border-top: 2px solid var(--sc-border);
    border-bottom: 2px solid var(--sc-border);
    pointer-events: none;
  }}
  #bg-pattern.bg-blueprint_grid {{
    background-image:
      linear-gradient(var(--sc-line) 2px, transparent 2px),
      linear-gradient(90deg, var(--sc-line) 2px, transparent 2px),
      linear-gradient(var(--sc-border) 1px, transparent 1px),
      linear-gradient(90deg, var(--sc-border) 1px, transparent 1px);
    background-size: 96px 96px, 96px 96px, 24px 24px, 24px 24px;
    opacity: 0.72;
  }}
  #bg-pattern.bg-drafting_dots {{
    background-image:
      radial-gradient(var(--sc-line) 3px, transparent 3px),
      radial-gradient(var(--sc-border) 1.5px, transparent 1.5px);
    background-size: 56px 56px, 28px 28px;
    background-position: 0 0, 28px 28px;
    opacity: 0.9;
  }}
  #bg-pattern.bg-radar_rings {{
    background-image:
      repeating-radial-gradient(circle at 50% 50%, transparent 0, transparent 78px, var(--sc-line) 79px, var(--sc-line) 81px);
    opacity: 0.68;
  }}
  #bg-pattern.bg-diag_hatch {{
    background-image:
      repeating-linear-gradient(-45deg, transparent 0, transparent 36px, var(--sc-line) 36px, var(--sc-line) 38px),
      linear-gradient(90deg, var(--sc-border) 1px, transparent 1px);
    background-size: auto, 120px 120px;
    opacity: 0.56;
  }}

  #bg-chrome {{
    position: absolute;
    inset: 0;
    width: 1080px;
    height: 1920px;
    pointer-events: none;
  }}

  /* Header Bar */
  #header {{
    position: absolute;
    top: 84px;
    left: 60px;
    right: 60px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    z-index: 25;
  }}
  .header-left {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  .brand-chip {{
    background: var(--lime);
    color: var(--ink);
    font-family: var(--font-display);
    font-size: 38px;
    font-weight: 900;
    letter-spacing: 0.03em;
    padding: 8px 16px 4px;
    line-height: 0.95;
    border: 3px solid var(--ink);
  }}
  .kicker-chip {{
    background: var(--ink);
    color: var(--cream);
    font-family: var(--font-mono);
    font-size: 21px;
    font-weight: 700;
    letter-spacing: 0.08em;
    padding: 10px 14px;
    line-height: 1;
  }}
  .header-right {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .mode-chip {{
    background: var(--sc-accent);
    color: var(--ink);
    font-family: var(--font-mono);
    font-size: 19px;
    font-weight: 900;
    padding: 8px 12px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }}
  #stage.theme-cream .mode-chip {{ color: #f8f4f0; }}
  .step-chip {{
    background: rgba(16,24,20,0.86);
    color: var(--lime);
    border: 2px solid var(--grid);
    font-family: var(--font-mono);
    font-size: 22px;
    font-weight: 700;
    padding: 8px 13px;
    letter-spacing: 0.06em;
  }}

  /* Progressive Word Captions */
  #caption-box {{
    position: absolute;
    top: 174px;
    left: 60px;
    right: 60px;
    height: 184px;
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    z-index: 25;
  }}
  #caption-line {{
    font-family: var(--font-body);
    font-size: 54px;
    line-height: 1.22;
    font-weight: 700;
    color: var(--sc-text);
    letter-spacing: -0.012em;
    max-width: 960px;
  }}
  #caption-line .w {{
    display: inline-block;
    padding: 2px 8px;
    margin: 2px 3px;
    border-radius: 4px;
  }}
  #caption-line .w.kw {{
    font-weight: 900;
    color: var(--lime);
  }}
  #stage.theme-cream #caption-line .w.kw {{
    color: var(--bg);
    text-decoration: underline;
    text-decoration-thickness: 5px;
    text-underline-offset: 6px;
  }}
  #caption-line .w.active {{
    background: var(--lime);
    color: var(--ink) !important;
    font-weight: 900;
    transform: scale(1.06);
    box-shadow: 0 4px 0 rgba(16,24,20,0.45);
    text-decoration: none !important;
  }}

  /* Main Hero Scene Viewport (strictly isolated so zero overlap with captions or bottom pill) */
  #hero-viewport {{
    position: absolute;
    left: 0;
    top: 382px;
    width: 1080px;
    height: 970px;
    overflow: hidden;
    z-index: 12;
  }}
  #hero-stage {{
    position: absolute;
    inset: 0;
    width: 1080px;
    height: 970px;
    transform-origin: 50% 50%;
  }}
  #hero-svg {{
    width: 1080px;
    height: 970px;
    display: block;
    overflow: visible;
  }}

  /* Punch Stamp below hero stage (never covers SVG diagrams!) */
  #stamp-wrap {{
    position: absolute;
    left: 0;
    right: 0;
    top: 1368px;
    height: 112px;
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 26;
    pointer-events: none;
  }}
  #stamp-word {{
    background: var(--lime);
    color: var(--ink);
    border: 6px solid var(--ink);
    font-family: var(--font-display);
    font-size: 74px;
    font-weight: 900;
    letter-spacing: 0.04em;
    padding: 8px 34px 4px;
    line-height: 0.92;
    box-shadow: 10px 10px 0 var(--ink);
    white-space: nowrap;
  }}

  /* Bottom Summary Pill + Provenance */
  #bottom-zone {{
    position: absolute;
    left: 56px;
    right: 56px;
    bottom: 204px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 14px;
    z-index: 25;
  }}
  #bottom-pill {{
    background: var(--ink);
    color: var(--lime);
    font-family: var(--font-mono);
    font-size: 29px;
    font-weight: 700;
    padding: 15px 28px;
    border-radius: 10px;
    border: 2px solid rgba(216,252,84,0.32);
    letter-spacing: 0.01em;
    text-align: center;
    box-shadow: 0 10px 26px rgba(16,24,20,0.40);
    max-width: 960px;
  }}
  #source-pill {{
    background: rgba(16,24,20,0.82);
    color: var(--cream);
    font-family: var(--font-mono);
    font-size: 19px;
    letter-spacing: 0.08em;
    padding: 7px 16px;
    text-transform: uppercase;
  }}

  /* Footer watermark */
  #footer {{
    position: absolute;
    bottom: 118px;
    left: 0;
    right: 0;
    text-align: center;
    font-family: var(--font-mono);
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 0.16em;
    color: var(--sc-watermark);
    z-index: 20;
  }}

  /* Segmented 6-beat Progress Bar */
  #progress-wrap {{
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 14px;
    background: rgba(16,24,20,0.48);
    z-index: 30;
  }}
  #progress-fill {{
    height: 100%;
    width: 0%;
    background: var(--lime);
  }}
  #progress-ticks {{
    position: absolute;
    inset: 0;
    display: flex;
    pointer-events: none;
  }}
  #progress-ticks div {{
    flex: 1;
    border-right: 4px solid rgba(16,24,20,0.8);
  }}
  #progress-ticks div:last-child {{ border-right: none; }}

  /* Cover Poster Overlay (IG 4:5 & 9:16 crop-safe inside y:430..1490) */
  #cover-overlay {{
    position: absolute;
    inset: 0;
    background: var(--bg);
    z-index: 100;
    display: none;
    padding: 452px 64px 452px;
  }}
  #cover-overlay.on {{ display: block; }}
  .cov-header {{ display: flex; align-items: center; gap: 16px; margin-bottom: 44px; }}
  .cov-brand {{
    background: var(--lime); color: var(--ink);
    font-family: var(--font-display); font-size: 46px; font-weight: 900;
    padding: 9px 20px 5px; line-height: 0.92;
  }}
  .cov-kicker {{
    background: var(--ink); color: var(--cream);
    font-family: var(--font-mono); font-size: 26px; font-weight: 700;
    padding: 12px 18px; letter-spacing: 0.08em;
  }}
  .cov-hl-cream {{
    display: inline-block; background: var(--cream); color: var(--ink);
    font-family: var(--font-display); font-size: 98px; font-weight: 900;
    line-height: 0.9; padding: 11px 22px 4px; margin-bottom: 10px;
    text-transform: uppercase; letter-spacing: 0.01em;
  }}
  .cov-hl-lime {{
    display: inline-block; background: var(--lime); color: var(--ink);
    font-family: var(--font-display); font-size: 102px; font-weight: 900;
    line-height: 0.9; padding: 11px 22px 4px; margin-bottom: 10px;
    text-transform: uppercase; letter-spacing: 0.01em;
  }}
  .cov-sub {{
    display: inline-block; margin-top: 32px;
    background: var(--ink); color: var(--cream);
    font-family: var(--font-mono); font-size: 28px; font-weight: 700;
    padding: 10px 18px; letter-spacing: 0.08em;
  }}
  .cov-src {{
    position: absolute; left: 64px; bottom: 454px;
    max-width: calc(100% - 128px);
    background: var(--ink); color: var(--cream);
    font-family: var(--font-mono); font-size: 23px; padding: 9px 16px;
    letter-spacing: 0.08em;
  }}

  /* Interactive scrubber UI (hidden in headless Chrome) */
  #preview-ui {{
    position: fixed;
    top: 12px;
    right: 12px;
    background: rgba(16,24,20,0.92);
    padding: 10px 14px;
    border: 2px solid var(--lime);
    color: var(--cream);
    font-family: var(--font-mono);
    font-size: 14px;
    display: flex;
    gap: 10px;
    align-items: center;
    z-index: 200;
  }}
  body.headless #preview-ui {{ display: none !important; }}
</style>
</head>
<body>
<div id="stage" class="theme-cobalt">
  <div id="bg-pattern" class="bg-blueprint_grid"></div>

  <svg id="bg-chrome" viewBox="0 0 1080 1920">
    <g stroke="#d8fc54" stroke-opacity="0.42" stroke-width="2.5">
      <path d="M36 36 h40 M36 36 v40"/>
      <path d="M1044 36 h-40 M1044 36 v40"/>
      <path d="M36 1884 h40 M36 1884 v-40"/>
      <path d="M1044 1884 h-40 M1044 1884 v-40"/>
    </g>
    <g id="arc-badge" fill="none" stroke="#f8f4f0" stroke-opacity="0.16" stroke-width="2.2">
      <circle cx="980" cy="1840" r="260"/>
      <circle cx="980" cy="1840" r="390"/>
      <circle cx="980" cy="1840" r="520"/>
    </g>
  </svg>

  <div id="header">
    <div class="header-left">
      <div class="brand-chip" id="h-brand">CRONISPHERE</div>
      <div class="kicker-chip" id="h-kicker">THE BREAKDOWN</div>
    </div>
    <div class="header-right">
      <div class="mode-chip" id="h-mode">HOOK</div>
      <div class="step-chip" id="h-step">01 / 06</div>
    </div>
  </div>

  <div id="caption-box">
    <div id="caption-line"></div>
  </div>

  <div id="hero-viewport">
    <div id="hero-stage">
      <svg id="hero-svg" viewBox="0 0 1080 970"></svg>
    </div>
  </div>

  <div id="stamp-wrap">
    <div id="stamp-word"></div>
  </div>

  <div id="bottom-zone">
    <div id="bottom-pill"></div>
    <div id="source-pill"></div>
  </div>

  <div id="footer"></div>
  <div id="progress-wrap">
    <div id="progress-fill"></div>
    <div id="progress-ticks"></div>
  </div>

  <!-- Cover Poster Overlay -->
  <div id="cover-overlay">
    <svg viewBox="0 0 1080 1920" style="position:absolute;inset:0;width:1080px;height:1920px;pointer-events:none;">
      <g fill="none" stroke="#f8f4f0" stroke-opacity="0.24" stroke-width="2.5">
        <circle cx="980" cy="1840" r="300"/>
        <circle cx="980" cy="1840" r="460"/>
        <circle cx="980" cy="1840" r="620"/>
        <circle cx="980" cy="1840" r="780"/>
        <circle cx="980" cy="1840" r="940"/>
      </g>
    </svg>
    <div style="position:relative;z-index:2;">
      <div class="cov-header">
        <span class="cov-brand" id="cov-brand"></span>
        <span class="cov-kicker" id="cov-kicker"></span>
      </div>
      <div id="cov-top-wrap"></div>
      <div style="height:24px"></div>
      <div id="cov-lime-wrap"></div>
      <div><span class="cov-sub" id="cov-sub"></span></div>
    </div>
    <div class="cov-src" id="cov-src"></div>
  </div>
</div>

<div id="preview-ui">
  <button id="btn-play" style="background:#d8fc54;border:0;padding:5px 10px;font-weight:900;cursor:pointer;">PLAY</button>
  <button id="btn-prev" style="background:#2434bc;color:#fff;border:0;padding:5px 8px;cursor:pointer;">◀</button>
  <button id="btn-next" style="background:#2434bc;color:#fff;border:0;padding:5px 8px;cursor:pointer;">▶</button>
  <input id="scrub" type="range" min="0" max="45" step="0.03" value="0" style="width:180px;">
  <span id="time-readout">0.0s</span>
</div>

<script>
const DATA = {data_json};
const C = DATA.brand.colors;
const F = DATA.brand.fonts;
const SVG_NS = "http://www.w3.org/2000/svg";

const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const easeOutCubic = t => 1 - Math.pow(1 - clamp(t), 3);
const easeOutQuart = t => 1 - Math.pow(1 - clamp(t), 4);
const easeOutBack = t => {{
  const x = clamp(t);
  const c1 = 1.70158, c3 = c1 + 1;
  return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
}};

function el(tag, attrs = {{}}, parent = null) {{
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}}
function txt(str, attrs = {{}}, parent = null) {{
  const node = el("text", attrs, parent);
  node.textContent = String(str ?? "");
  return node;
}}

// Wrap short uppercase strings cleanly across lines
function wrapLines(str, maxChars = 18, maxLines = 2) {{
  const words = String(str || "").split(/\\s+/).filter(Boolean);
  const lines = [];
  let cur = "";
  for (const w of words) {{
    if ((cur + " " + w).trim().length > maxChars && cur) {{
      lines.push(cur);
      cur = w;
    }} else {{
      cur = (cur + " " + w).trim();
    }}
  }}
  if (cur) lines.push(cur);
  return lines.slice(0, maxLines);
}}

// 14 Crisp Inline Geometric Icons (centered in 0..40 box)
const ICON_PATHS = {{
  chip:   '<rect x="11" y="11" width="18" height="18" rx="3"/><rect x="16" y="16" width="8" height="8" rx="1"/><path d="M16 5v6M24 5v6M16 29v6M24 29v6M5 16h6M5 24h6M29 16h6M29 24h6"/>',
  lock:   '<rect x="9" y="18" width="22" height="16" rx="4"/><path d="M14 18v-5a6 6 0 0 1 12 0v5"/><circle cx="20" cy="26" r="2.2"/>',
  key:    '<circle cx="14" cy="20" r="6"/><path d="M20 20h14M29 20v5M33 20v4"/>',
  shield: '<path d="M20 5l13 5v10c0 8-5.5 13-13 15-7.5-2-13-7-13-15V10z"/><path d="M14 20l4 4 8-8"/>',
  globe:  '<circle cx="20" cy="20" r="14"/><ellipse cx="20" cy="20" rx="6.5" ry="14"/><path d="M6 20h28M9 12h22M9 28h22"/>',
  server: '<rect x="7" y="7" width="26" height="10" rx="2"/><rect x="7" y="23" width="26" height="10" rx="2"/><circle cx="13" cy="12" r="1.5"/><circle cx="13" cy="28" r="1.5"/><path d="M20 12h8M20 28h8"/>',
  db:     '<ellipse cx="20" cy="10" rx="12" ry="4.5"/><path d="M8 10v20c0 2.5 5.4 4.5 12 4.5s12-2 12-4.5V10"/><path d="M8 20c0 2.5 5.4 4.5 12 4.5s12-2 12-4.5"/>',
  brain:  '<circle cx="14" cy="13" r="4"/><circle cx="26" cy="13" r="4"/><circle cx="10" cy="24" r="4"/><circle cx="20" cy="29" r="4"/><circle cx="30" cy="24" r="4"/><path d="M17 15l6 0M13 17l-2 3M27 17l2 3M14 26l3 2M26 26l-3 2M16 16l4 9M24 16l-4 9"/>',
  bolt:   '<polygon points="22,4 8,22 19,22 17,36 32,17 21,17"/>',
  clock:  '<circle cx="20" cy="20" r="14"/><path d="M20 11v9l6 4"/>',
  warning:'<path d="M20 6L5 33h30z"/><path d="M20 15v9M20 28.5v1"/>',
  user:   '<circle cx="20" cy="13" r="6"/><path d="M8 33c0-6.6 5.4-11 12-11s12 4.4 12 11"/>',
  code:   '<path d="M14 12l-8 8 8 8M26 12l8 8-8 8M22 9l-4 22"/>',
  layers: '<polygon points="20,6 34,13 20,20 6,13"/><path d="M6 20l14 7 14-7M6 27l14 7 14-7"/>',
}};

function drawIcon(name, x, y, size, color, strokeW = 2.8, parent = null) {{
  const g = el("g", {{
    transform: `translate(${{x}}, ${{y}}) scale(${{size / 40}})`,
    fill: "none", stroke: color, "stroke-width": strokeW,
    "stroke-linecap": "round", "stroke-linejoin": "round",
  }}, parent);
  g.innerHTML = ICON_PATHS[name] || ICON_PATHS.chip;
  return g;
}}

// Theme palette lookup for SVG elements
function themePalette(theme) {{
  if (theme === "cream") return {{
    cardBg: C.ink, cardFg: C.cream, cardSub: "rgba(248,244,240,0.72)",
    altBg: "#2434bc", altFg: C.cream,
    panelBg: "#ffffff", panelFg: C.ink, panelBorder: C.ink,
    shadow: "rgba(16,24,20,0.22)", line: "#2434bc", accent: "#2434bc",
    accentText: C.cream, limeText: C.ink, textMain: C.ink, muted: "rgba(16,24,20,0.62)",
  }};
  if (theme === "ink") return {{
    cardBg: "#17221d", cardFg: C.cream, cardSub: "rgba(248,244,240,0.68)",
    altBg: "#2434bc", altFg: C.cream,
    panelBg: "#141d18", panelFg: C.cream, panelBorder: C.accent_lime,
    shadow: "rgba(0,0,0,0.55)", line: C.grid_line, accent: C.accent_lime,
    accentText: C.ink, limeText: C.ink, textMain: C.cream, muted: "rgba(248,244,240,0.62)",
  }};
  if (theme === "deep") return {{
    cardBg: "#101814", cardFg: C.cream, cardSub: "rgba(248,244,240,0.70)",
    altBg: "#1e2e99", altFg: C.cream,
    panelBg: "#f8f4f0", panelFg: C.ink, panelBorder: C.ink,
    shadow: "rgba(0,0,0,0.48)", line: C.accent_lime, accent: C.accent_lime,
    accentText: C.ink, limeText: C.ink, textMain: C.cream, muted: "rgba(248,244,240,0.68)",
  }};
  return {{
    cardBg: C.ink, cardFg: C.cream, cardSub: "rgba(248,244,240,0.72)",
    altBg: C.cream, altFg: C.ink,
    panelBg: C.cream, panelFg: C.ink, panelBorder: C.ink,
    shadow: "rgba(16,24,20,0.46)", line: C.cream, accent: C.accent_lime,
    accentText: C.ink, limeText: C.ink, textMain: C.cream, muted: "rgba(248,244,240,0.70)",
  }};
}}

// Initialize static labels & progress ticks
document.getElementById("h-brand").textContent = DATA.brand.brand_name;
document.getElementById("h-kicker").textContent = DATA.kicker;
document.getElementById("footer").textContent = DATA.brand.handle;
document.getElementById("scrub").max = DATA.total_duration;
document.getElementById("bg-pattern").className = `bg-${{DATA.bg_variant}}`;

const ticksEl = document.getElementById("progress-ticks");
DATA.scenes.forEach(() => ticksEl.appendChild(document.createElement("div")));

// Cover Mode setup
document.getElementById("cov-brand").textContent = DATA.brand.brand_name;
document.getElementById("cov-kicker").textContent = DATA.kicker;
document.getElementById("cov-sub").textContent = DATA.cover.sub;
document.getElementById("cov-src").textContent = DATA.cover.source;

const covTopWrap = document.getElementById("cov-top-wrap");
wrapLines(DATA.cover.top, 14, 3).forEach(ln => {{
  const d = document.createElement("div");
  const sp = document.createElement("span");
  sp.className = "cov-hl-cream";
  sp.textContent = ln;
  d.appendChild(sp);
  covTopWrap.appendChild(d);
}});
const covLimeWrap = document.getElementById("cov-lime-wrap");
wrapLines(DATA.cover.lime, 13, 3).forEach(ln => {{
  const d = document.createElement("div");
  const sp = document.createElement("span");
  sp.className = "cov-hl-lime";
  sp.textContent = ln;
  d.appendChild(sp);
  covLimeWrap.appendChild(d);
}});

// Short header badge per visual_type
const MODE_LABEL = {{
  big_stat_hero: "STAT",
  cutaway_stack: "STACK",
  zoom_detail: "ZOOM",
  flow_pipeline: "FLOW",
  split_vs: "VS",
  bar_compare: "DATA",
  timeline_strip: "TIME",
  terminal_trace: "TRACE",
  card_grid: "GRID",
  breaking_hero: "HOT",
  quote_pull: "QUOTE",
  animated_close: "ASK",
}};

// Pre-build one reusable SVG group per scene — fast, deterministic, zero DOM churn!
const svg = document.getElementById("hero-svg");
const defs = el("defs", {{}}, svg);
const pat = el("pattern", {{ id: "hatch", width: 14, height: 14, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }}, defs);
el("line", {{ x1: 0, y1: 0, x2: 0, y2: 14, stroke: C.ink, "stroke-opacity": 0.22, "stroke-width": 4 }}, pat);
for (const [id, col] of [["arr-red", C.alert_red], ["arr-lime", C.accent_lime], ["arr-cream", C.cream], ["arr-blue", C.bg_primary]]) {{
  const m = el("marker", {{ id, markerWidth: 9, markerHeight: 9, refX: 6, refY: 3.5, orient: "auto" }}, defs);
  el("polygon", {{ points: "0 0, 8 3.5, 0 7", fill: col }}, m);
}}

// -----------------------------------------------------------------------------
// 9 DISTINCT VISUAL SCENE BUILDERS (each returns an update(local, p, t) hook!)
// -----------------------------------------------------------------------------

function buildBigStatHero(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const cx = 540, cy = 380;

  // Outer blueprint calibration ring + rotating dashed ring
  const ringStatic = el("circle", {{ cx, cy, r: 290, fill: "none", stroke: pal.line, "stroke-opacity": 0.35, "stroke-width": 3 }}, root);
  const ringRot = el("circle", {{ cx, cy, r: 262, fill: "none", stroke: pal.accent, "stroke-width": 7, "stroke-dasharray": "28 18", "stroke-linecap": "round" }}, root);
  // 12 radial drafting ticks
  for (let i = 0; i < 12; i++) {{
    const a = i * 30 * Math.PI / 180;
    el("line", {{
      x1: cx + Math.cos(a) * 282, y1: cy + Math.sin(a) * 282,
      x2: cx + Math.cos(a) * 308, y2: cy + Math.sin(a) * 308,
      stroke: pal.textMain, "stroke-opacity": 0.55, "stroke-width": i % 3 === 0 ? 5 : 2.5
    }}, root);
  }}

  // Shadowed solid centerpiece disc
  const discGroup = el("g", {{}}, root);
  el("circle", {{ cx: cx + 12, cy: cy + 14, r: 224, fill: pal.shadow }}, discGroup);
  el("circle", {{ cx, cy, r: 224, fill: pal.panelBg, stroke: C.ink, "stroke-width": 8 }}, discGroup);
  el("circle", {{ cx, cy, r: 196, fill: sc.theme === "cream" ? C.ink : pal.cardBg, stroke: pal.accent, "stroke-width": 4 }}, discGroup);

  // Top icon pill inside disc
  el("circle", {{ cx, cy: cy - 118, r: 34, fill: C.accent_lime, stroke: C.ink, "stroke-width": 4 }}, discGroup);
  drawIcon(sp.icon || "bolt", cx - 22, cy - 140, 44, C.ink, 3, discGroup);

  // Oversized stat value
  const valStr = String(sp.value || "100%");
  const valSize = valStr.length > 7 ? 78 : (valStr.length > 5 ? 102 : 128);
  const valEl = txt(valStr, {{
    x: cx, y: cy + 28, "text-anchor": "middle", fill: C.accent_lime,
    "font-family": F.display, "font-size": valSize, "font-weight": 900, "letter-spacing": 2
  }}, discGroup);

  // Unit badge under value
  if (sp.unit) {{
    el("rect", {{ x: cx - 125, y: cy + 56, width: 250, height: 44, rx: 6, fill: C.bg_primary, stroke: C.cream, "stroke-width": 3 }}, discGroup);
    txt(sp.unit, {{
      x: cx, y: cy + 87, "text-anchor": "middle", fill: C.cream,
      "font-family": F.mono, "font-size": 24, "font-weight": 700, "letter-spacing": 2
    }}, discGroup);
  }}

  // Label banner
  const lblGroup = el("g", {{}}, root);
  el("rect", {{ x: 180, y: 694, width: 720, height: 64, rx: 6, fill: C.accent_lime, stroke: C.ink, "stroke-width": 6 }}, lblGroup);
  txt(sp.label || "KEY METRIC", {{
    x: 540, y: 740, "text-anchor": "middle", fill: C.ink,
    "font-family": F.display, "font-size": 46, "font-weight": 900, "letter-spacing": 2
  }}, lblGroup);

  // Two sub-context cards
  const subs = (sp.sub_points || []).slice(0, 2);
  const subGroups = subs.map((s, i) => {{
    const gx = 90 + i * 468;
    const g = el("g", {{}}, root);
    el("rect", {{ x: gx + 8, y: 800, width: 432, height: 96, rx: 8, fill: pal.shadow }}, g);
    el("rect", {{ x: gx, y: 792, width: 432, height: 96, rx: 8, fill: pal.cardBg, stroke: pal.accent, "stroke-width": 4 }}, g);
    el("rect", {{ x: gx, y: 792, width: 16, height: 96, fill: i === 0 ? C.cream : C.accent_lime }}, g);
    txt(s, {{
      x: gx + 224, y: 851, "text-anchor": "middle", fill: pal.cardFg,
      "font-family": F.mono, "font-size": s.length > 20 ? 20 : 24, "font-weight": 700
    }}, g);
    return g;
  }});

  return (local, p, t) => {{
    const discIn = easeOutBack(clamp(local / 0.55));
    discGroup.setAttribute("transform", `translate(${{cx * (1 - discIn)}}, ${{cy * (1 - discIn)}}) scale(${{discIn.toFixed(3)}})`);
    ringRot.setAttribute("transform", `rotate(${{(t * 16) % 360}}, ${{cx}}, ${{cy}})`);
    const lIn = easeOutCubic(clamp((local - 0.16) / 0.4));
    lblGroup.setAttribute("opacity", lIn.toFixed(2));
    lblGroup.setAttribute("transform", `translate(0, ${{(1 - lIn) * 34}})`);
    subGroups.forEach((g, i) => {{
      const sIn = easeOutBack(clamp((local - 0.30 - i * 0.14) / 0.42));
      g.setAttribute("opacity", clamp((local - 0.25 - i * 0.14) / 0.22).toFixed(2));
      g.setAttribute("transform", `translate(0, ${{(1 - sIn) * 46}})`);
    }});
    const pulse = 1 + Math.sin(t * 5) * 0.015;
    ringStatic.setAttribute("r", (290 * pulse).toFixed(1));
  }};
}}

function buildCutawayStack(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const layers = (sp.layers || []).slice(0, 3);
  const activeIdx = typeof sp.active_idx === "number" ? sp.active_idx : 1;
  const eff = sp.effect || "none";

  // Diagram title strip
  el("rect", {{ x: 90, y: 52, width: 420, height: 44, rx: 4, fill: pal.cardBg, stroke: pal.accent, "stroke-width": 3 }}, root);
  txt(DATA.diagram_title || "ARCHITECTURE", {{
    x: 114, y: 82, fill: C.accent_lime, "font-family": F.mono, "font-size": 21, "font-weight": 700, "letter-spacing": 2
  }}, root);

  // Base platform plinth
  el("rect", {{ x: 84, y: 818, width: 912, height: 34, rx: 4, fill: C.ink }}, root);
  el("rect", {{ x: 96, y: 827, width: 888, height: 14, fill: "url(#hatch)" }}, root);

  // Draw vertical conduit pipes connecting L1 -> L2 -> L3
  [280, 540, 800].forEach(px => {{
    el("line", {{ x1: px, y1: 185, x2: px, y2: 818, stroke: pal.accent, "stroke-width": 8, "stroke-opacity": 0.45 }}, root);
  }});
  // Animated packets riding vertical conduits
  const conduits = [280, 540, 800].map((px, ci) =>
    el("circle", {{ cx: px, cy: 500, r: 10, fill: eff === "leak" || eff === "attack" ? C.alert_red : C.accent_lime, stroke: C.ink, "stroke-width": 3 }}, root)
  );

  // Render 3 bold architectural layers (index 0 bottom, 2 top)
  const yPositions = [612, 392, 168];
  const widths = [820, 740, 620];
  const layerGroups = layers.map((ly, i) => {{
    const y = yPositions[i];
    const w = widths[i];
    const x = (1080 - w) / 2;
    const isAct = i === activeIdx;
    const g = el("g", {{}}, root);
    const slabFill = isAct ? C.cream : (i === 1 ? pal.cardBg : pal.altBg);
    const darkBg = slabFill !== C.cream;
    const accentBar = isAct ? (eff === "leak" || eff === "attack" ? C.alert_red : C.accent_lime) : C.accent_lime;
    const clipId = `cs-clip-${{sc.id}}-${{i}}`;
    const cp = el("clipPath", {{ id: clipId }}, defs);
    el("rect", {{ x, y, width: w, height: 164, rx: 14 }}, cp);

    // Hard offset shadow
    el("rect", {{ x: x + 12, y: y + 12, width: w, height: 164, rx: 14, fill: pal.shadow }}, g);
    // Main slab (clipped inner accent bar for crisp rounded corners)
    const slabInner = el("g", {{ "clip-path": `url(#${{clipId}})` }}, g);
    el("rect", {{ x, y, width: w, height: 164, fill: slabFill }}, slabInner);
    el("rect", {{ x, y, width: 22, height: 164, fill: accentBar }}, slabInner);
    el("rect", {{
      x, y, width: w, height: 164, rx: 14, fill: "none",
      stroke: isAct ? (eff === "leak" || eff === "attack" ? C.alert_red : C.accent_lime) : C.ink,
      "stroke-width": isAct ? 9 : 7,
    }}, g);
    el("rect", {{ x: x + 46, y: y + 36, width: 92, height: 92, rx: 12, fill: isAct ? C.ink : C.accent_lime, stroke: C.ink, "stroke-width": 4 }}, g);
    drawIcon(ly.icon || "chip", x + 64, y + 54, 56, isAct ? C.accent_lime : C.ink, 3, g);

    // Layer index tag
    txt(`L${{i + 1}}`, {{
      x: x + w - 44, y: y + 48, "text-anchor": "end",
      fill: darkBg ? C.accent_lime : C.ink,
      "font-family": F.mono, "font-size": 24, "font-weight": 900
    }}, g);
    // LED dots
    for (let d = 0; d < 3; d++) {{
      el("circle", {{
        cx: x + w - 50 - d * 24, cy: y + 126, r: 7,
        fill: d === 0 && isAct ? (eff === "leak" || eff === "attack" ? C.alert_red : C.accent_lime) : (darkBg ? "rgba(248,244,240,0.35)" : "#bbb"),
        stroke: C.ink, "stroke-width": 2
      }}, g);
    }}
    // Bold display label + subtitle
    txt(ly.label, {{
      x: x + 162, y: y + 82,
      fill: darkBg ? C.cream : C.ink,
      "font-family": F.display, "font-size": ly.label.length > 14 ? 44 : 52, "font-weight": 900, "letter-spacing": 1
    }}, g);
    txt(ly.sub || "", {{
      x: x + 162, y: y + 122,
      fill: darkBg ? "rgba(248,244,240,0.78)" : "rgba(16,24,20,0.70)",
      "font-family": F.mono, "font-size": 21, "font-weight": 700, "letter-spacing": 1.5
    }}, g);
    return g;
  }});

  // Shield or Leak/Attack FX overlays
  const fxGroup = el("g", {{}}, root);
  if (eff === "shield") {{
    const sh = el("rect", {{
      x: 94, y: 136, width: 892, height: 672, rx: 28, fill: "none",
      stroke: C.accent_lime, "stroke-width": 9, "stroke-dasharray": "22 14", id: `sh-${{sc.id}}`
    }}, fxGroup);
    fxGroup.__shield = sh;
  }} else if (eff === "leak" || eff === "attack") {{
    const paths = eff === "leak"
      ? ["M210 470 L95 430", "M870 470 L985 430", "M280 180 L170 96", "M800 180 L910 96"]
      : ["M80 280 L230 380", "M1000 280 L850 380", "M540 60 L540 162"];
    fxGroup.__arrows = paths.map(d => el("path", {{
      d, stroke: C.alert_red, "stroke-width": 11, fill: "none", "stroke-linecap": "round",
      "marker-end": "url(#arr-red)", "stroke-dasharray": "260", "stroke-dashoffset": "260"
    }}, fxGroup));
  }}

  if (sp.badge_label) {{
    el("rect", {{ x: 640, y: 52, width: 350, height: 44, rx: 4, fill: (eff === "leak" || eff === "attack") ? C.alert_red : C.accent_lime, stroke: C.ink, "stroke-width": 3 }}, fxGroup);
    txt(sp.badge_label, {{
      x: 815, y: 82, "text-anchor": "middle",
      fill: (eff === "leak" || eff === "attack") ? C.cream : C.ink,
      "font-family": F.mono, "font-size": 20, "font-weight": 900, "letter-spacing": 1.5
    }}, fxGroup);
  }}

  return (local, p, t) => {{
    layerGroups.forEach((g, i) => {{
      const lIn = easeOutBack(clamp((local - i * 0.1) / 0.45));
      const floatY = i === activeIdx ? Math.sin(t * 3.5) * 4 : 0;
      g.setAttribute("transform", `translate(0, ${{(1 - lIn) * 60 + floatY}})`);
      g.setAttribute("opacity", clamp((local - i * 0.08) / 0.25).toFixed(2));
    }});
    conduits.forEach((c, ci) => {{
      const ph = ((t * 0.55 + ci * 0.33) % 1);
      const y = eff === "leak" ? 210 + ph * 570 : 780 - ph * 570;
      c.setAttribute("cy", y.toFixed(1));
    }});
    if (fxGroup.__shield) {{
      fxGroup.__shield.setAttribute("stroke-dashoffset", String(-t * 50));
      fxGroup.__shield.setAttribute("opacity", easeOutCubic(clamp((local - 0.3) / 0.4)).toFixed(2));
    }}
    if (fxGroup.__arrows) {{
      const dp = easeOutCubic(clamp((local - 0.25) / 0.5));
      fxGroup.__arrows.forEach(a => a.setAttribute("stroke-dashoffset", (260 * (1 - dp)).toFixed(1)));
    }}
  }};
}}

function buildZoomDetail(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const cx = 540, cy = 416, R = 296;

  // Drafting crosshairs behind giant lens
  el("line", {{ x1: 90, y1: cy, x2: 990, y2: cy, stroke: pal.line, "stroke-opacity": 0.45, "stroke-width": 2.5, "stroke-dasharray": "12 10" }}, root);
  el("line", {{ x1: cx, y1: 60, x2: cx, y2: 790, stroke: pal.line, "stroke-opacity": 0.45, "stroke-width": 2.5, "stroke-dasharray": "12 10" }}, root);

  // Corner callout leader lines
  el("path", {{ d: "M120 120 H250 L330 200", fill: "none", stroke: pal.textMain, "stroke-opacity": 0.55, "stroke-width": 3 }}, root);
  txt("MAGNIFY // 8X", {{ x: 120, y: 106, fill: pal.accent, "font-family": F.mono, "font-size": 21, "font-weight": 700, "letter-spacing": 2 }}, root);

  const lensG = el("g", {{}}, root);
  // Drop shadow & thick lens bezel
  el("circle", {{ cx: cx + 16, cy: cy + 18, r: R, fill: pal.shadow }}, lensG);
  el("circle", {{ cx, cy, r: R, fill: C.cream, stroke: C.ink, "stroke-width": 12 }}, lensG);
  el("circle", {{ cx, cy, r: R - 26, fill: C.ink }}, lensG);
  const dialRing = el("circle", {{ cx, cy, r: R - 42, fill: "none", stroke: C.accent_lime, "stroke-opacity": 0.5, "stroke-width": 3, "stroke-dasharray": "6 18" }}, lensG);

  // Handle protruding diagonally bottom-right
  el("path", {{ d: `M${{cx + 210}} ${{cy + 210}} L${{cx + 340}} ${{cy + 340}}`, stroke: C.ink, "stroke-width": 44, "stroke-linecap": "round" }}, lensG);
  el("path", {{ d: `M${{cx + 210}} ${{cy + 210}} L${{cx + 340}} ${{cy + 340}}`, stroke: C.accent_lime, "stroke-width": 24, "stroke-linecap": "round" }}, lensG);

  // Title inside lens
  el("circle", {{ cx, cy: cy - 178, r: 30, fill: C.bg_primary, stroke: C.accent_lime, "stroke-width": 3 }}, lensG);
  drawIcon(sp.icon || "chip", cx - 19, cy - 197, 38, C.accent_lime, 2.8, lensG);
  txt(sp.title || "INSIDE VIEW", {{
    x: cx, y: cy - 112, "text-anchor": "middle", fill: C.cream,
    "font-family": F.mono, "font-size": 25, "font-weight": 700, "letter-spacing": 2
  }}, lensG);

  // Dynamic interior visualization by wave_mode
  const waveMode = sp.wave_mode || "sine";
  const animParts = {{}};
  if (waveMode === "bars") {{
    animParts.bars = [];
    for (let i = 0; i < 11; i++) {{
      animParts.bars.push(el("rect", {{
        x: cx - 172 + i * 32, y: cy + 120, width: 20, height: 60, rx: 4,
        fill: i % 3 === 0 ? C.accent_lime : C.bg_primary, stroke: C.cream, "stroke-width": 1.5
      }}, lensG));
    }}
  }} else if (waveMode === "matrix") {{
    animParts.cells = [];
    for (let r = 0; r < 3; r++) {{
      for (let c = 0; c < 6; c++) {{
        animParts.cells.push(el("rect", {{
          x: cx - 165 + c * 56, y: cy + 68 + r * 36, width: 46, height: 26, rx: 4,
          fill: "#1b2848", stroke: C.grid_line, "stroke-width": 2
        }}, lensG));
      }}
    }}
  }} else if (waveMode === "pulse") {{
    animParts.rings = [0, 1, 2].map(() =>
      el("circle", {{ cx, cy: cy + 115, r: 20, fill: "none", stroke: C.accent_lime, "stroke-width": 4 }}, lensG)
    );
  }} else {{
    animParts.wave1 = el("path", {{ fill: "none", stroke: C.accent_lime, "stroke-width": 6, "stroke-linecap": "round" }}, lensG);
    animParts.wave2 = el("path", {{ fill: "none", stroke: C.cream, "stroke-opacity": 0.45, "stroke-width": 3.5, "stroke-linecap": "round" }}, lensG);
  }}

  // Hero formula box
  el("rect", {{ x: cx - 220, y: cy - 66, width: 440, height: 102, rx: 10, fill: C.bg_primary, stroke: C.accent_lime, "stroke-width": 5 }}, lensG);
  const fStr = String(sp.formula || "CORE(x)");
  txt(fStr, {{
    x: cx, y: cy, "text-anchor": "middle", fill: C.accent_lime,
    "font-family": F.mono, "font-size": fStr.length > 14 ? 30 : (fStr.length > 10 ? 38 : 46), "font-weight": 700
  }}, lensG);

  // Verdict badge on lens rim
  const badge = sp.badge || "none";
  let badgeG = null;
  if (badge === "check" || badge === "cross") {{
    badgeG = el("g", {{}}, root);
    el("circle", {{ cx: cx + 224, cy: cy - 196, r: 64, fill: badge === "check" ? C.accent_lime : C.alert_red, stroke: C.ink, "stroke-width": 9 }}, badgeG);
    el("path", {{
      d: badge === "check"
        ? `M${{cx + 196}} ${{cy - 196}} L${{cx + 216}} ${{cy - 176}} L${{cx + 254}} ${{cy - 216}}`
        : `M${{cx + 200}} ${{cy - 220}} L${{cx + 248}} ${{cy - 172}} M${{cx + 248}} ${{cy - 220}} L${{cx + 200}} ${{cy - 172}}`,
      fill: "none", stroke: badge === "check" ? C.ink : C.cream, "stroke-width": 13, "stroke-linecap": "round", "stroke-linejoin": "round"
    }}, badgeG);
  }}

  // Bottom caption banner
  const capG = el("g", {{}}, root);
  el("rect", {{ x: 160, y: 786, width: 760, height: 76, rx: 8, fill: pal.cardBg, stroke: C.accent_lime, "stroke-width": 5 }}, capG);
  txt(sp.caption || "CRITICAL MECHANISM", {{
    x: 540, y: 834, "text-anchor": "middle", fill: C.accent_lime,
    "font-family": F.mono, "font-size": 28, "font-weight": 700, "letter-spacing": 2
  }}, capG);

  return (local, p, t) => {{
    const lIn = easeOutBack(clamp(local / 0.5));
    lensG.setAttribute("transform", `translate(${{cx * (1 - lIn)}}, ${{cy * (1 - lIn)}}) scale(${{lIn.toFixed(3)}})`);
    dialRing.setAttribute("transform", `rotate(${{(-t * 22) % 360}}, ${{cx}}, ${{cy}})`);
    if (animParts.wave1) {{
      let d1 = "", d2 = "";
      for (let i = 0; i <= 28; i++) {{
        const px = cx - 180 + (i / 28) * 360;
        const py1 = cy + 122 + Math.sin(i * 0.45 + t * 5.2) * 30;
        const py2 = cy + 122 + Math.cos(i * 0.38 - t * 3.8) * 20;
        d1 += (i === 0 ? "M" : "L") + px.toFixed(1) + " " + py1.toFixed(1) + " ";
        d2 += (i === 0 ? "M" : "L") + px.toFixed(1) + " " + py2.toFixed(1) + " ";
      }}
      animParts.wave1.setAttribute("d", d1);
      animParts.wave2.setAttribute("d", d2);
    }}
    if (animParts.bars) {{
      animParts.bars.forEach((b, i) => {{
        const h = 24 + Math.abs(Math.sin(t * 4.5 + i * 0.7)) * 96;
        b.setAttribute("y", (cy + 178 - h).toFixed(1));
        b.setAttribute("height", h.toFixed(1));
      }});
    }}
    if (animParts.cells) {{
      animParts.cells.forEach((c, i) => {{
        const hot = Math.sin(t * 4 + i * 0.9) > 0.35;
        c.setAttribute("fill", hot ? C.accent_lime : (i % 5 === 0 ? "#2b42d4" : "#1b2848"));
      }});
    }}
    if (animParts.rings) {{
      animParts.rings.forEach((r, i) => {{
        const ph = ((t * 0.8 + i / 3) % 1);
        r.setAttribute("r", (14 + ph * 86).toFixed(1));
        r.setAttribute("opacity", (1 - ph).toFixed(2));
      }});
    }}
    if (badgeG) {{
      const bp = easeOutBack(clamp((local - 0.42) / 0.35));
      badgeG.setAttribute("transform", `translate(${{(cx + 224) * (1 - bp)}}, ${{(cy - 196) * (1 - bp)}}) scale(${{bp.toFixed(3)}})`);
    }}
    const cIn = easeOutCubic(clamp((local - 0.2) / 0.4));
    capG.setAttribute("opacity", cIn.toFixed(2));
    capG.setAttribute("transform", `translate(0, ${{(1 - cIn) * 30}})`);
  }};
}}

function buildFlowPipeline(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const nodes = (sp.nodes || []).slice(0, 4);
  const n = nodes.length;

  // Vertical spacing balanced for 3 or 4 nodes
  const gapY = n === 4 ? 204 : 264;
  const startY = n === 4 ? 92 : 124;
  const boxW = 760, boxH = n === 4 ? 146 : 172;

  const coords = nodes.map((_, i) => ({{
    x: i % 2 === 0 ? 112 : 208,
    y: startY + i * gapY,
  }}));

  // Draw orthogonal connectors between nodes
  const edgePaths = [];
  for (let i = 0; i < n - 1; i++) {{
    const a = coords[i], b = coords[i + 1];
    const x1 = a.x + boxW * 0.5, y1 = a.y + boxH;
    const x2 = b.x + boxW * 0.5, y2 = b.y;
    const midY = (y1 + y2) / 2;
    const d = `M${{x1}} ${{y1}} L${{x1}} ${{midY}} L${{x2}} ${{midY}} L${{x2}} ${{y2 - 8}}`;
    edgePaths.push({{ x1, y1, x2, y2, midY, d }});
    el("path", {{ d, fill: "none", stroke: pal.accent, "stroke-width": 7, "stroke-linecap": "round", "marker-end": sc.theme === "cream" ? "url(#arr-blue)" : "url(#arr-lime)" }}, root);
  }}

  // Render node cards first, then packet overlay ON TOP so packet label never clips!
  const nodeGroups = nodes.map((nd, i) => {{
    const pos = coords[i];
    const stCol = nd.status === "hot" ? C.alert_red : (nd.status === "warn" ? C.warn_amber : C.accent_lime);
    const g = el("g", {{}}, root);
    el("rect", {{ x: pos.x + 10, y: pos.y + 10, width: boxW, height: boxH, rx: 14, fill: pal.shadow }}, g);
    el("rect", {{ x: pos.x, y: pos.y, width: boxW, height: boxH, rx: 14, fill: pal.panelBg, stroke: nd.status === "hot" ? C.alert_red : pal.panelBorder, "stroke-width": nd.status === "hot" ? 8 : 6 }}, g);
    // Step pill on left edge
    el("rect", {{ x: pos.x + 22, y: pos.y + (boxH - 86) / 2, width: 86, height: 86, rx: 12, fill: stCol, stroke: C.ink, "stroke-width": 4 }}, g);
    drawIcon(nd.icon || "chip", pos.x + 39, pos.y + (boxH - 86) / 2 + 17, 52, nd.status === "hot" ? C.cream : C.ink, 3, g);

    // Step counter badge
    el("rect", {{ x: pos.x + boxW - 108, y: pos.y + 18, width: 86, height: 38, rx: 6, fill: C.ink }}, g);
    txt(`0${{i + 1}}`, {{ x: pos.x + boxW - 65, y: pos.y + 45, "text-anchor": "middle", fill: stCol, "font-family": F.mono, "font-size": 22, "font-weight": 900 }}, g);

    // Title & sub
    txt(nd.label, {{
      x: pos.x + 134, y: pos.y + boxH * 0.48,
      fill: pal.panelFg, "font-family": F.display, "font-size": nd.label.length > 12 ? 44 : 52, "font-weight": 900, "letter-spacing": 1
    }}, g);
    txt(nd.sub || "", {{
      x: pos.x + 134, y: pos.y + boxH * 0.76,
      fill: pal.panelFg, "fill-opacity": 0.68, "font-family": F.mono, "font-size": 22, "font-weight": 700, "letter-spacing": 1.5
    }}, g);
    return {{ g, st: nd.status, pos }};
  }});

  // Packet dot + trailing pill (appended LAST so always above node borders!)
  const packet = el("g", {{}}, root);
  el("circle", {{ r: 14, fill: C.accent_lime, stroke: C.ink, "stroke-width": 5 }}, packet);
  if (sp.packet_label) {{
    const pw = Math.max(94, sp.packet_label.length * 14 + 26);
    el("rect", {{ x: 20, y: -17, width: pw, height: 34, rx: 6, fill: C.ink, stroke: C.accent_lime, "stroke-width": 3 }}, packet);
    txt(sp.packet_label, {{ x: 20 + pw / 2, y: 7, "text-anchor": "middle", fill: C.accent_lime, "font-family": F.mono, "font-size": 18, "font-weight": 900 }}, packet);
  }}

  return (local, p, t) => {{
    nodeGroups.forEach((ng, i) => {{
      const sIn = easeOutBack(clamp((local - i * 0.12) / 0.42));
      const dir = i % 2 === 0 ? -1 : 1;
      ng.g.setAttribute("opacity", clamp((local - i * 0.1) / 0.25).toFixed(2));
      ng.g.setAttribute("transform", `translate(${{(1 - sIn) * 80 * dir}}, 0)`);
    }});
    // Animate traveling packet along edges
    if (edgePaths.length > 0) {{
      const totalSeg = edgePaths.length;
      const travel = (t * 0.65) % totalSeg;
      const si = Math.floor(travel);
      const spf = travel - si;
      const e = edgePaths[si];
      let px = e.x1, py = e.y1;
      if (spf < 0.35) {{ px = e.x1; py = e.y1 + (e.midY - e.y1) * (spf / 0.35); }}
      else if (spf < 0.65) {{ px = e.x1 + (e.x2 - e.x1) * ((spf - 0.35) / 0.3); py = e.midY; }}
      else {{ px = e.x2; py = e.midY + (e.y2 - e.midY) * ((spf - 0.65) / 0.35); }}
      packet.setAttribute("transform", `translate(${{px.toFixed(1)}}, ${{py.toFixed(1)}})`);
    }}
  }};
}}

function buildSplitVs(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const win = sp.winner || "right";

  function buildCard(y, title, icon, points, isWinner, isTop) {{
    const g = el("g", {{}}, root);
    const x = 84, w = 912, h = 340;
    const bg = isWinner ? C.cream : pal.cardBg;
    const fg = isWinner ? C.ink : pal.cardFg;
    const bCol = isWinner ? C.accent_lime : (isTop ? C.alert_red : C.grid_line);

    const clipId = `vs-clip-${{sc.id}}-${{isTop ? "t" : "b"}}`;
    const cp = el("clipPath", {{ id: clipId }}, defs);
    el("rect", {{ x, y, width: w, height: h, rx: 16 }}, cp);

    el("rect", {{ x: x + 12, y: y + 12, width: w, height: h, rx: 16, fill: pal.shadow }}, g);
    const inner = el("g", {{ "clip-path": `url(#${{clipId}})` }}, g);
    el("rect", {{ x, y, width: w, height: h, fill: bg }}, inner);
    el("rect", {{ x, y, width: w, height: 96, fill: isWinner ? C.accent_lime : (isTop ? C.alert_red : C.bg_primary) }}, inner);
    el("line", {{ x1: x, y1: y + 96, x2: x + w, y2: y + 96, stroke: C.ink, "stroke-width": 5 }}, inner);
    el("rect", {{ x, y, width: w, height: h, rx: 16, fill: "none", stroke: bCol, "stroke-width": isWinner ? 10 : 6 }}, g);

    const hCol = isWinner ? C.ink : C.cream;
    drawIcon(icon || "chip", x + 32, y + 22, 52, hCol, 3.2, g);
    txt(title, {{ x: x + 104, y: y + 66, fill: hCol, "font-family": F.display, "font-size": 52, "font-weight": 900, "letter-spacing": 1.5 }}, g);

    if (isWinner) {{
      el("rect", {{ x: x + w - 210, y: y + 22, width: 182, height: 52, rx: 6, fill: C.ink }}, g);
      txt("★ WINNER", {{ x: x + w - 119, y: y + 56, "text-anchor": "middle", fill: C.accent_lime, "font-family": F.mono, "font-size": 22, "font-weight": 900 }}, g);
    }}

    // Bullet rows
    (points || []).slice(0, 3).forEach((pt, idx) => {{
      const ry = y + 158 + idx * 66;
      el("rect", {{ x: x + 36, y: ry - 22, width: 28, height: 28, rx: 4, fill: isWinner ? C.ink : C.accent_lime }}, g);
      txt(isWinner ? "✓" : "•", {{ x: x + 50, y: ry, "text-anchor": "middle", fill: isWinner ? C.accent_lime : C.ink, "font-family": F.mono, "font-size": 22, "font-weight": 900 }}, g);
      txt(pt, {{ x: x + 84, y: ry, fill: fg, "font-family": F.mono, "font-size": 28, "font-weight": 700 }}, g);
    }});
    return g;
  }}

  const topG = buildCard(78, sp.left_title || "OPTION A", sp.left_icon || "clock", sp.left_points, win === "left", true);
  const botG = buildCard(546, sp.right_title || "OPTION B", sp.right_icon || "bolt", sp.right_points, win === "right", false);

  // Diagonal VS medallion right in center gap
  const vsG = el("g", {{}}, root);
  el("line", {{ x1: 60, y1: 482, x2: 1020, y2: 482, stroke: pal.accent, "stroke-width": 6, "stroke-dasharray": "18 12" }}, vsG);
  el("circle", {{ cx: 540, cy: 482, r: 66, fill: C.ink, stroke: C.accent_lime, "stroke-width": 8 }}, vsG);
  txt("VS", {{ x: 540, y: 504, "text-anchor": "middle", fill: C.accent_lime, "font-family": F.display, "font-size": 62, "font-weight": 900, "letter-spacing": 2 }}, vsG);

  return (local) => {{
    const tIn = easeOutQuart(clamp(local / 0.45));
    const bIn = easeOutQuart(clamp((local - 0.14) / 0.45));
    const vIn = easeOutBack(clamp((local - 0.28) / 0.35));
    topG.setAttribute("transform", `translate(${{(1 - tIn) * -140}}, 0)`);
    topG.setAttribute("opacity", tIn.toFixed(2));
    botG.setAttribute("transform", `translate(${{(1 - bIn) * 140}}, 0)`);
    botG.setAttribute("opacity", bIn.toFixed(2));
    vsG.setAttribute("transform", `translate(${{540 * (1 - vIn)}}, ${{482 * (1 - vIn)}}) scale(${{vIn.toFixed(3)}})`);
  }};
}}

function buildBarCompare(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const bars = (sp.bars || []).slice(0, 4);
  const maxVal = Math.max(1, ...bars.map(b => Number(b.value) || 1));
  const hiIdx = typeof sp.highlight_idx === "number" ? sp.highlight_idx : bars.length - 1;

  // Frame card
  el("rect", {{ x: 76, y: 98, width: 928, height: 774, rx: 16, fill: pal.shadow }}, root);
  el("rect", {{ x: 64, y: 86, width: 928, height: 774, rx: 16, fill: pal.panelBg, stroke: pal.panelBorder, "stroke-width": 7 }}, root);
  el("rect", {{ x: 64, y: 86, width: 928, height: 82, rx: 10, fill: C.ink }}, root);
  el("rect", {{ x: 64, y: 146, width: 928, height: 22, fill: C.ink }}, root);
  txt(`METRIC COMPARISON${{sp.unit ? " (" + sp.unit + ")" : ""}}`, {{
    x: 104, y: 138, fill: C.accent_lime, "font-family": F.mono, "font-size": 24, "font-weight": 700, "letter-spacing": 2
  }}, root);

  // Subtle vertical reference grid lines
  [300, 480, 660, 840].forEach(gx => {{
    el("line", {{ x1: gx, y1: 196, x2: gx, y2: 816, stroke: pal.panelFg, "stroke-opacity": 0.12, "stroke-width": 2, "stroke-dasharray": "8 8" }}, root);
  }});

  const usableW = 600;
  const barSlot = 610 / Math.max(1, bars.length);
  const barH = Math.min(86, barSlot * 0.56);

  const barItems = bars.map((b, i) => {{
    const yTop = 216 + i * barSlot;
    const isHi = i === hiIdx;
    const targetW = Math.max(36, (Math.max(1, Number(b.value) || 1) / maxVal) * usableW);
    const fillCol = isHi ? (sc.bottom_tone === "alert" ? C.alert_red : C.accent_lime) : (sc.theme === "cream" ? C.ink : C.bg_primary);
    const valCol = isHi && sc.bottom_tone !== "alert" ? C.ink : pal.panelFg;

    txt(b.label, {{
      x: 104, y: yTop + 18, fill: pal.panelFg,
      "font-family": F.mono, "font-size": 26, "font-weight": 900, "letter-spacing": 1
    }}, root);
    // Track background
    el("rect", {{ x: 104, y: yTop + 32, width: usableW + 170, height: barH, rx: 10, fill: pal.panelFg, "fill-opacity": 0.08, stroke: C.ink, "stroke-width": 3 }}, root);
    // Animated bar fill
    const rect = el("rect", {{ x: 104, y: yTop + 32, width: 10, height: barH, rx: 10, fill: fillCol, stroke: C.ink, "stroke-width": 4 }}, root);
    // Value pill riding next to bar
    const valBg = el("rect", {{ x: 118, y: yTop + 32 + (barH - 48) / 2, width: Math.max(106, b.display.length * 16 + 26), height: 48, rx: 6, fill: C.ink }}, root);
    const valTx = txt(b.display, {{
      x: 118 + Math.max(106, b.display.length * 16 + 26) / 2, y: yTop + 32 + (barH - 48) / 2 + 33,
      "text-anchor": "middle", fill: isHi ? (sc.bottom_tone === "alert" ? C.alert_red : C.accent_lime) : C.cream,
      "font-family": F.mono, "font-size": 24, "font-weight": 900
    }}, root);
    return {{ rect, valBg, valTx, targetW, y: yTop + 32 + (barH - 48) / 2, dispW: Math.max(106, b.display.length * 16 + 26) }};
  }});

  return (local) => {{
    barItems.forEach((it, i) => {{
      const p = easeOutQuart(clamp((local - 0.14 - i * 0.12) / 0.62));
      const w = Math.max(12, it.targetW * p);
      it.rect.setAttribute("width", w.toFixed(1));
      const px = 104 + w + 14;
      it.valBg.setAttribute("x", px.toFixed(1));
      it.valTx.setAttribute("x", (px + it.dispW / 2).toFixed(1));
      it.valBg.setAttribute("opacity", clamp((local - 0.12 - i * 0.12) / 0.25).toFixed(2));
      it.valTx.setAttribute("opacity", clamp((local - 0.12 - i * 0.12) / 0.25).toFixed(2));
    }});
  }};
}}

function buildTimelineStrip(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const events = (sp.events || []).slice(0, 4);
  const spineX = 186;
  const topY = 108, botY = 858;
  const stepY = events.length > 1 ? (botY - topY - 120) / (events.length - 1) : 200;

  // Background track & animated lime spine
  el("line", {{ x1: spineX, y1: topY, x2: spineX, y2: botY, stroke: pal.line, "stroke-opacity": 0.35, "stroke-width": 10 }}, root);
  const spine = el("line", {{ x1: spineX, y1: topY, x2: spineX, y2: topY, stroke: pal.accent, "stroke-width": 10, "stroke-linecap": "round" }}, root);

  const items = events.map((ev, i) => {{
    const cy = topY + 60 + i * stepY;
    const isLast = i === events.length - 1;
    const g = el("g", {{}}, root);

    // Year/tag badge left of spine
    el("rect", {{ x: 52, y: cy - 30, width: 102, height: 60, rx: 8, fill: isLast ? C.accent_lime : C.ink, stroke: C.ink, "stroke-width": 4 }}, g);
    txt(ev.tag, {{
      x: 103, y: cy + 10, "text-anchor": "middle",
      fill: isLast ? C.ink : C.accent_lime,
      "font-family": F.mono, "font-size": ev.tag.length > 5 ? 20 : 25, "font-weight": 900
    }}, g);

    // Spine dot
    el("circle", {{ cx: spineX, cy, r: isLast ? 22 : 16, fill: isLast ? C.accent_lime : C.cream, stroke: C.ink, "stroke-width": 6 }}, g);
    // Horizontal connector
    el("line", {{ x1: spineX + 20, y1: cy, x2: 248, y2: cy, stroke: pal.accent, "stroke-width": 5 }}, g);

    // Event card
    const h = events.length === 4 ? 142 : 170;
    const cyTop = cy - h / 2;
    el("rect", {{ x: 258, y: cyTop + 10, width: 742, height: h, rx: 14, fill: pal.shadow }}, g);
    el("rect", {{ x: 248, y: cyTop, width: 742, height: h, rx: 14, fill: isLast ? C.cream : pal.panelBg, stroke: isLast ? C.accent_lime : pal.panelBorder, "stroke-width": isLast ? 8 : 6 }}, g);
    el("rect", {{ x: 248, y: cyTop, width: 18, height: h, fill: isLast ? C.accent_lime : C.bg_primary }}, g);
    txt(ev.title, {{
      x: 292, y: cyTop + h * 0.45,
      fill: isLast ? C.ink : pal.panelFg, "font-family": F.display, "font-size": ev.title.length > 15 ? 42 : 50, "font-weight": 900, "letter-spacing": 1
    }}, g);
    txt(ev.sub || "", {{
      x: 292, y: cyTop + h * 0.76,
      fill: isLast ? C.ink : pal.panelFg, "fill-opacity": 0.72, "font-family": F.mono, "font-size": 22, "font-weight": 700
    }}, g);
    return g;
  }});

  return (local) => {{
    const spP = easeOutCubic(clamp(local / 0.85));
    spine.setAttribute("y2", (topY + (botY - topY) * spP).toFixed(1));
    items.forEach((g, i) => {{
      const sIn = easeOutBack(clamp((local - i * 0.16) / 0.42));
      g.setAttribute("opacity", clamp((local - i * 0.14) / 0.25).toFixed(2));
      g.setAttribute("transform", `translate(${{(1 - sIn) * 60}}, 0)`);
    }});
  }};
}}

function buildTerminalTrace(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const lines = (sp.lines || []).slice(0, 5);
  const wx = 70, wy = 104, ww = 940, wh = 758;

  // Hard shadow & terminal window chrome
  el("rect", {{ x: wx + 14, y: wy + 14, width: ww, height: wh, rx: 16, fill: "rgba(0,0,0,0.55)" }}, root);
  el("rect", {{ x: wx, y: wy, width: ww, height: wh, rx: 16, fill: "#0d1310", stroke: C.accent_lime, "stroke-width": 7 }}, root);
  // Top chrome bar
  el("rect", {{ x: wx, y: wy, width: ww, height: 74, rx: 12, fill: "#1b2620" }}, root);
  el("rect", {{ x: wx, y: wy + 52, width: ww, height: 22, fill: "#1b2620" }}, root);
  el("line", {{ x1: wx, y1: wy + 74, x2: wx + ww, y2: wy + 74, stroke: C.accent_lime, "stroke-width": 4 }}, root);
  [C.alert_red, C.warn_amber, C.accent_lime].forEach((col, i) =>
    el("circle", {{ cx: wx + 40 + i * 32, cy: wy + 37, r: 10, fill: col }}, root)
  );
  txt(sp.title || "SYSTEM // TRACE", {{
    x: wx + ww - 32, y: wy + 46, "text-anchor": "end", fill: C.cream,
    "font-family": F.mono, "font-size": 22, "font-weight": 700, "letter-spacing": 2
  }}, root);

  const stMeta = {{
    ok:   {{ col: C.accent_lime, tag: "OK" }},
    lime: {{ col: C.accent_lime, tag: "HIT" }},
    warn: {{ col: C.warn_amber,  tag: "WARN" }},
    err:  {{ col: C.alert_red,   tag: "FAIL" }},
  }};

  const lineSlot = 610 / Math.max(1, lines.length);
  const lineRefs = lines.map((ln, i) => {{
    const y = wy + 138 + i * lineSlot;
    const meta = stMeta[ln.status] || stMeta.ok;
    const bg = el("rect", {{ x: wx + 28, y: y - 42, width: ww - 56, height: lineSlot - 22, rx: 10, fill: i % 2 === 0 ? "#141e19" : "#101914", stroke: meta.col, "stroke-opacity": 0.35, "stroke-width": 2.5 }}, root);
    const pref = txt(ln.prefix || ">>>", {{ x: wx + 52, y: y + 10, fill: meta.col, "font-family": F.mono, "font-size": 28, "font-weight": 900 }}, root);
    const tx = txt("", {{ x: wx + 132, y: y + 10, fill: C.cream, "font-family": F.mono, "font-size": ln.text.length > 24 ? 25 : 29, "font-weight": 700 }}, root);
    const badgeBg = el("rect", {{ x: wx + ww - 154, y: y - 20, width: 106, height: 42, rx: 6, fill: meta.col }}, root);
    const badgeTx = txt(meta.tag, {{ x: wx + ww - 101, y: y + 9, "text-anchor": "middle", fill: ln.status === "err" ? C.cream : C.ink, "font-family": F.mono, "font-size": 21, "font-weight": 900 }}, root);
    return {{ bg, pref, tx, badgeBg, badgeTx, full: String(ln.text || ""), status: ln.status }};
  }});

  const cursor = el("rect", {{ x: wx + 132, y: wy + 122, width: 18, height: 34, fill: C.accent_lime }}, root);

  return (local, p, t) => {{
    const span = Math.max(0.5, (sc.end - sc.start) * 0.72);
    const per = span / Math.max(1, lineRefs.length);
    let activeY = wy + 138;
    let activeX = wx + 132;
    lineRefs.forEach((lr, i) => {{
      const lStart = 0.08 + i * per;
      const lp = clamp((local - lStart) / (per * 0.85));
      const vis = local >= lStart;
      lr.bg.setAttribute("opacity", vis ? "1" : "0.18");
      lr.pref.setAttribute("opacity", vis ? "1" : "0.25");
      const chars = Math.floor(lr.full.length * lp);
      lr.tx.textContent = lr.full.slice(0, chars);
      const done = lp >= 0.98;
      lr.badgeBg.setAttribute("opacity", done ? "1" : "0");
      lr.badgeTx.setAttribute("opacity", done ? "1" : "0");
      if (vis && (!done || i === lineRefs.length - 1)) {{
        activeY = wy + 138 + i * lineSlot;
        let tw = chars * 16;
        try {{ tw = lr.tx.getComputedTextLength(); }} catch {{}}
        activeX = Math.min(wx + ww - 188, wx + 138 + tw);
      }}
    }});
    cursor.setAttribute("y", (activeY - 16).toFixed(1));
    cursor.setAttribute("x", activeX.toFixed(1));
    cursor.setAttribute("opacity", Math.sin(t * 10) > 0 ? "1" : "0");
  }};
}}

function buildCardGrid(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const cards = (sp.cards || []).slice(0, 4);
  const isQuad = cards.length === 4;

  const refs = cards.map((cd, i) => {{
    const stCol = cd.status === "bad" ? C.alert_red : (cd.status === "good" ? C.accent_lime : C.bg_primary);
    const stGlyph = cd.status === "bad" ? "✕" : (cd.status === "good" ? "✓" : "●");
    let x, y, w, h;
    if (isQuad) {{
      const col = i % 2, row = Math.floor(i / 2);
      w = 446; h = 344;
      x = 76 + col * 482;
      y = 112 + row * 392;
    }} else {{
      const slot = 720 / cards.length;
      w = 900; h = Math.min(208, slot - 32);
      x = 90;
      y = 118 + i * slot;
    }}
    const g = el("g", {{}}, root);
    const clipId = `cg-clip-${{sc.id}}-${{i}}`;
    const cp = el("clipPath", {{ id: clipId }}, defs);
    el("rect", {{ x, y, width: w, height: h, rx: 16 }}, cp);
    el("rect", {{ x: x + 12, y: y + 12, width: w, height: h, rx: 16, fill: pal.shadow }}, g);
    const inner = el("g", {{ "clip-path": `url(#${{clipId}})` }}, g);
    el("rect", {{ x, y, width: w, height: h, fill: pal.panelBg }}, inner);
    el("rect", {{ x, y, width: w, height: 18, fill: stCol }}, inner);
    el("rect", {{ x, y, width: w, height: h, rx: 16, fill: "none", stroke: pal.panelBorder, "stroke-width": 7 }}, g);

    // Status corner badge
    el("circle", {{ cx: x + w - 44, cy: y + 58, r: 24, fill: stCol, stroke: C.ink, "stroke-width": 4 }}, g);
    txt(stGlyph, {{ x: x + w - 44, y: y + 67, "text-anchor": "middle", fill: cd.status === "good" ? C.ink : C.cream, "font-family": F.mono, "font-size": 24, "font-weight": 900 }}, g);

    if (isQuad) {{
      el("rect", {{ x: x + 32, y: y + 48, width: 92, height: 92, rx: 14, fill: C.ink, stroke: C.accent_lime, "stroke-width": 4 }}, g);
      drawIcon(cd.icon || "chip", x + 50, y + 66, 56, C.accent_lime, 3, g);
      const tl = wrapLines(cd.title, 12, 2);
      tl.forEach((ln, li) => {{
        txt(ln, {{ x: x + 32, y: y + 204 + li * 48, fill: pal.panelFg, "font-family": F.display, "font-size": 46, "font-weight": 900, "letter-spacing": 1 }}, g);
      }});
      txt(cd.sub || "", {{ x: x + 32, y: y + h - 38, fill: pal.panelFg, "fill-opacity": 0.68, "font-family": F.mono, "font-size": 20, "font-weight": 700 }}, g);
    }} else {{
      el("rect", {{ x: x + 32, y: y + (h - 96) / 2, width: 96, height: 96, rx: 14, fill: C.ink, stroke: stCol, "stroke-width": 4 }}, g);
      drawIcon(cd.icon || "chip", x + 52, y + (h - 96) / 2 + 20, 56, C.accent_lime, 3, g);
      txt(cd.title, {{ x: x + 158, y: y + h * 0.48, fill: pal.panelFg, "font-family": F.display, "font-size": 52, "font-weight": 900, "letter-spacing": 1 }}, g);
      txt(cd.sub || "", {{ x: x + 158, y: y + h * 0.76, fill: pal.panelFg, "fill-opacity": 0.70, "font-family": F.mono, "font-size": 23, "font-weight": 700 }}, g);
    }}
    return {{ g, cx: x + w / 2, cy: y + h / 2 }};
  }});

  return (local) => {{
    refs.forEach((rf, i) => {{
      const sIn = easeOutBack(clamp((local - i * 0.11) / 0.4));
      rf.g.setAttribute("opacity", clamp((local - i * 0.1) / 0.22).toFixed(2));
      rf.g.setAttribute("transform", `translate(${{rf.cx * (1 - sIn)}}, ${{rf.cy * (1 - sIn)}}) scale(${{sIn.toFixed(3)}})`);
    }});
  }};
}}

function buildBreakingHero(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const clipId = `bh-clip-${{sc.id}}`;
  const cp = el("clipPath", {{ id: clipId }}, defs);
  el("rect", {{ x: 76, y: 122, width: 928, height: 392, rx: 18 }}, cp);

  // Top live-pulse breaking ribbon
  const topBar = el("g", {{}}, root);
  el("rect", {{ x: 76, y: 46, width: 928, height: 58, rx: 10, fill: C.ink, stroke: C.alert_red, "stroke-width": 4 }}, topBar);
  const pulseDot = el("circle", {{ cx: 114, cy: 75, r: 12, fill: C.alert_red }}, topBar);
  txt(sp.kicker || "BREAKING NEWS", {{ x: 142, y: 84, fill: C.accent_lime, "font-family": F.mono, "font-size": 24, "font-weight": 900, "letter-spacing": 2 }}, topBar);
  txt(sp.source_tag || "LIVE BRIEF", {{ x: 974, y: 83, "text-anchor": "end", fill: C.cream, "font-family": F.mono, "font-size": 21, "font-weight": 700, "letter-spacing": 1.5 }}, topBar);

  // Hero visual frame (real licensed photo data URI if provided, else bold editorial graphic!)
  const frameG = el("g", {{}}, root);
  el("rect", {{ x: 88, y: 134, width: 928, height: 392, rx: 18, fill: pal.shadow }}, frameG);
  const inner = el("g", {{ "clip-path": `url(#${{clipId}})` }}, frameG);
  if (sp.photo_data_uri) {{
    el("image", {{
      href: sp.photo_data_uri, x: 76, y: 122, width: 928, height: 392,
      preserveAspectRatio: "xMidYMid slice",
    }}, inner);
    el("rect", {{ x: 76, y: 122, width: 928, height: 392, fill: "rgba(16,24,20,0.16)" }}, inner);
  }} else {{
    el("rect", {{ x: 76, y: 122, width: 928, height: 392, fill: sc.theme === "cream" ? C.bg_primary : "#11184d" }}, inner);
    // Diagonal drafting sweep band
    el("polygon", {{ points: "560,122 860,122 680,514 380,514", fill: C.accent_lime, "fill-opacity": 0.14 }}, inner);
    // Animated radar rings behind center emblem
    const radar = [0, 1, 2].map(() =>
      el("circle", {{ cx: 540, cy: 318, r: 90, fill: "none", stroke: C.accent_lime, "stroke-width": 3.5 }}, inner)
    );
    frameG.__radar = radar;
    el("circle", {{ cx: 540, cy: 318, r: 84, fill: C.accent_lime, stroke: C.ink, "stroke-width": 8 }}, inner);
    drawIcon(sp.icon || "bolt", 540 - 44, 318 - 44, 88, C.ink, 3.2, inner);
    // Corner editorial stamps
    el("rect", {{ x: 102, y: 148, width: 224, height: 42, rx: 6, fill: C.ink }}, inner);
    txt(sp.category || "TECH UPDATE", {{ x: 214, y: 176, "text-anchor": "middle", fill: C.accent_lime, "font-family": F.mono, "font-size": 20, "font-weight": 900, "letter-spacing": 1.5 }}, inner);
    if (sp.tag_right) {{
      el("rect", {{ x: 782, y: 446, width: 196, height: 42, rx: 6, fill: C.alert_red }}, inner);
      txt(sp.tag_right, {{ x: 880, y: 474, "text-anchor": "middle", fill: C.cream, "font-family": F.mono, "font-size": 20, "font-weight": 900 }}, inner);
    }}
  }}
  el("rect", {{ x: 76, y: 122, width: 928, height: 392, rx: 18, fill: "none", stroke: C.accent_lime, "stroke-width": 7 }}, frameG);

  // Staggered condensed headline strips (Cronisphere cover DNA!)
  const hlLines = wrapLines(sp.headline || sc.stamp_word || DATA.title, 20, 3);
  const hlGroups = hlLines.map((ln, i) => {{
    const g = el("g", {{}}, root);
    const y = 550 + i * 94;
    const fSize = ln.length > 18 ? 58 : (ln.length > 14 ? 66 : 74);
    const estW = Math.min(928, Math.max(240, ln.length * (fSize * 0.42) + 64));
    const fill = i === hlLines.length - 1 ? C.accent_lime : C.cream;
    el("rect", {{ x: 84, y: y + 8, width: estW, height: 80, rx: 6, fill: pal.shadow }}, g);
    el("rect", {{ x: 76, y, width: estW, height: 80, rx: 6, fill, stroke: C.ink, "stroke-width": 5 }}, g);
    txt(ln, {{ x: 104, y: y + 58, fill: C.ink, "font-family": F.display, "font-size": fSize, "font-weight": 900, "letter-spacing": 1 }}, g);
    return g;
  }});

  // Scrolling ticker tape bar
  const tickClipId = `tk-clip-${{sc.id}}`;
  const tcp = el("clipPath", {{ id: tickClipId }}, defs);
  el("rect", {{ x: 76, y: 856, width: 928, height: 54, rx: 8 }}, tcp);
  el("rect", {{ x: 76, y: 856, width: 928, height: 54, rx: 8, fill: C.ink, stroke: pal.accent, "stroke-width": 3.5 }}, root);
  const tickWrap = el("g", {{ "clip-path": `url(#${{tickClipId}})` }}, root);
  const tStr = (sp.ticker || `${{sp.kicker || "BREAKING"}}  ///  VERIFIED SOURCE  ///  ${{sp.category || "TECH"}}  ///  `).repeat(3);
  const tickTx = txt(tStr, {{ x: 100, y: 891, fill: C.accent_lime, "font-family": F.mono, "font-size": 23, "font-weight": 700, "letter-spacing": 2 }}, tickWrap);

  return (local, p, t) => {{
    pulseDot.setAttribute("opacity", Math.sin(t * 7.5) > -0.2 ? "1" : "0.28");
    const fIn = easeOutBack(clamp(local / 0.45));
    frameG.setAttribute("transform", `translate(0, ${{(1 - fIn) * 36}})`);
    frameG.setAttribute("opacity", clamp(local / 0.2).toFixed(2));
    if (frameG.__radar) {{
      frameG.__radar.forEach((r, i) => {{
        const ph = ((t * 0.55 + i / 3) % 1);
        r.setAttribute("r", (84 + ph * 170).toFixed(1));
        r.setAttribute("opacity", ((1 - ph) * 0.72).toFixed(2));
      }});
    }}
    hlGroups.forEach((g, i) => {{
      const sIn = easeOutQuart(clamp((local - 0.14 - i * 0.11) / 0.36));
      g.setAttribute("transform", `translate(${{(1 - sIn) * -120}}, 0)`);
      g.setAttribute("opacity", sIn.toFixed(2));
    }});
    tickTx.setAttribute("x", String(100 - ((t * 78) % 620)));
  }};
}}

function buildQuotePull(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);

  // Oversized geometric quote mark badge (pure vector — zero font baseline shift!)
  const qMark = el("g", {{}}, root);
  el("rect", {{ x: 76, y: 66, width: 124, height: 108, rx: 14, fill: C.accent_lime, stroke: C.ink, "stroke-width": 7 }}, qMark);
  el("path", {{
    d: "M104 148 v-24 c0-20 12-30 26-34 l4 12 c-10 4-14 10-14 20 h14 v26 z M144 148 v-24 c0-20 12-30 26-34 l4 12 c-10 4-14 10-14 20 h14 v26 z",
    fill: C.ink
  }}, qMark);

  // Top tag ribbon next to quote mark
  const tagG = el("g", {{}}, root);
  el("rect", {{ x: 224, y: 94, width: 420, height: 56, rx: 8, fill: pal.cardBg, stroke: pal.accent, "stroke-width": 4 }}, tagG);
  txt(sp.kicker || "KEY STATEMENT", {{ x: 254, y: 131, fill: C.accent_lime, "font-family": F.mono, "font-size": 24, "font-weight": 900, "letter-spacing": 2 }}, tagG);

  // Main quote card (clipped cleanly for rounded left accent bar)
  const clipId = `qp-clip-${{sc.id}}`;
  const cp = el("clipPath", {{ id: clipId }}, defs);
  el("rect", {{ x: 76, y: 196, width: 928, height: 472, rx: 20 }}, cp);
  const cardG = el("g", {{}}, root);
  el("rect", {{ x: 90, y: 210, width: 928, height: 472, rx: 20, fill: pal.shadow }}, cardG);
  const inner = el("g", {{ "clip-path": `url(#${{clipId}})` }}, cardG);
  el("rect", {{ x: 76, y: 196, width: 928, height: 472, fill: pal.panelBg }}, inner);
  el("rect", {{ x: 76, y: 196, width: 26, height: 472, fill: C.accent_lime }}, inner);
  el("rect", {{ x: 76, y: 196, width: 928, height: 472, rx: 20, fill: "none", stroke: pal.panelBorder, "stroke-width": 8 }}, cardG);

  const qRaw = String(sp.quote || sc.narration || "").trim();
  const maxC = qRaw.length > 90 ? 28 : (qRaw.length > 55 ? 24 : 20);
  const lines = wrapLines(qRaw, maxC, 5);
  const fSize = lines.length >= 4 ? 50 : (lines.length === 3 ? 58 : 66);
  const lineH = fSize * 1.28;
  const startY = 432 - ((lines.length - 1) * lineH) / 2 + fSize * 0.34;
  const lineEls = lines.map((ln, i) =>
    txt(ln, {{
      x: 138, y: startY + i * lineH, fill: pal.panelFg,
      "font-family": F.body, "font-size": fSize, "font-weight": 800, "letter-spacing": -0.5
    }}, cardG)
  );

  // Attribution card below
  const attrG = el("g", {{}}, root);
  el("rect", {{ x: 88, y: 720, width: 928, height: 146, rx: 14, fill: pal.shadow }}, attrG);
  el("rect", {{ x: 76, y: 708, width: 928, height: 146, rx: 14, fill: C.ink, stroke: C.accent_lime, "stroke-width": 6 }}, attrG);
  el("circle", {{ cx: 158, cy: 781, r: 44, fill: C.accent_lime, stroke: C.cream, "stroke-width": 4 }}, attrG);
  drawIcon(sp.icon || "user", 132, 755, 52, C.ink, 3.2, attrG);
  txt(sp.speaker || "OFFICIAL STATEMENT", {{ x: 226, y: 772, fill: C.cream, "font-family": F.display, "font-size": 48, "font-weight": 900, "letter-spacing": 1 }}, attrG);
  txt(sp.role || sp.source_tag || "VERIFIED REPORT", {{ x: 226, y: 814, fill: C.accent_lime, "font-family": F.mono, "font-size": 22, "font-weight": 700, "letter-spacing": 1.5 }}, attrG);
  const sweepBar = el("rect", {{ x: 226, y: 830, width: 0, height: 6, rx: 3, fill: C.accent_lime }}, attrG);

  return (local) => {{
    const qIn = easeOutBack(clamp(local / 0.42));
    qMark.setAttribute("transform", `translate(${{142 * (1 - qIn)}}, ${{122 * (1 - qIn)}}) scale(${{qIn.toFixed(3)}})`);
    const cIn = easeOutQuart(clamp((local - 0.08) / 0.4));
    cardG.setAttribute("opacity", cIn.toFixed(2));
    cardG.setAttribute("transform", `translate(0, ${{(1 - cIn) * 34}})`);
    lineEls.forEach((le, i) => {{
      le.setAttribute("opacity", clamp((local - 0.14 - i * 0.1) / 0.28).toFixed(2));
    }});
    const aIn = easeOutBack(clamp((local - 0.26) / 0.42));
    attrG.setAttribute("opacity", clamp((local - 0.22) / 0.22).toFixed(2));
    attrG.setAttribute("transform", `translate(0, ${{(1 - aIn) * 40}})`);
    sweepBar.setAttribute("width", (easeOutCubic(clamp((local - 0.45) / 0.7)) * 520).toFixed(1));
  }};
}}

function buildAnimatedClose(sc, root) {{
  const sp = sc.visual_spec || {{}};
  const pal = themePalette(sc.theme);
  const hasMeme = Boolean(sp.meme_data_uri);

  // Subtle ambient rotating ring keeps EVERY closing frame alive (zero frozen tail!)
  const bgRing = el("circle", {{ cx: 540, cy: 430, r: 350, fill: "none", stroke: pal.accent, "stroke-opacity": 0.28, "stroke-width": 5, "stroke-dasharray": "24 20" }}, root);

  // Optional Meme card OR oversized Question badge
  const topG = el("g", {{}}, root);
  if (hasMeme) {{
    const mClip = el("clipPath", {{ id: `mm-clip-${{sc.id}}` }}, defs);
    el("rect", {{ x: 160, y: 60, width: 760, height: 320, rx: 18 }}, mClip);
    el("rect", {{ x: 172, y: 72, width: 760, height: 320, rx: 18, fill: pal.shadow }}, topG);
    const mi = el("g", {{ "clip-path": `url(#mm-clip-${{sc.id}})` }}, topG);
    el("image", {{ href: sp.meme_data_uri, x: 160, y: 60, width: 760, height: 320, preserveAspectRatio: "xMidYMid slice" }}, mi);
    el("rect", {{ x: 160, y: 60, width: 760, height: 320, rx: 18, fill: "none", stroke: "#ffa8cc", "stroke-width": 8 }}, topG);
    el("rect", {{ x: 192, y: 40, width: 204, height: 44, rx: 6, fill: "#ffa8cc", stroke: C.ink, "stroke-width": 4 }}, topG);
    txt("MEME TIME", {{ x: 294, y: 70, "text-anchor": "middle", fill: C.ink, "font-family": F.mono, "font-size": 22, "font-weight": 900 }}, topG);
  }} else {{
    el("circle", {{ cx: 540, cy: 176, r: 86, fill: C.accent_lime, stroke: C.ink, "stroke-width": 9 }}, topG);
    txt("?", {{ x: 540, y: 222, "text-anchor": "middle", fill: C.ink, "font-family": F.display, "font-size": 144, "font-weight": 900 }}, topG);
  }}

  // Bold Question headline strips
  const qTop = hasMeme ? 426 : 302;
  const qLines = wrapLines(sp.question || "What happens next?", 16, 3);
  const qGroups = qLines.map((ln, i) => {{
    const g = el("g", {{}}, root);
    const y = qTop + i * 88;
    const fSize = ln.length > 14 ? 56 : 68;
    const w = Math.min(920, Math.max(320, ln.length * (fSize * 0.54) + 60));
    const x = (1080 - w) / 2;
    el("rect", {{ x: x + 8, y: y + 8, width: w, height: 76, rx: 8, fill: pal.shadow }}, g);
    el("rect", {{ x, y, width: w, height: 76, rx: 8, fill: i === qLines.length - 1 ? C.accent_lime : C.cream, stroke: C.ink, "stroke-width": 5 }}, g);
    txt(ln.toUpperCase(), {{ x: 540, y: y + 55, "text-anchor": "middle", fill: C.ink, "font-family": F.display, "font-size": fSize, "font-weight": 900, "letter-spacing": 1 }}, g);
    return g;
  }});

  // Two poll option chips (if provided)
  const opts = (sp.options || []).slice(0, 2);
  const optY = hasMeme ? 694 : 582;
  const optGroups = opts.map((op, i) => {{
    const g = el("g", {{}}, root);
    const gx = 92 + i * 468;
    el("rect", {{ x: gx + 8, y: optY + 8, width: 428, height: 82, rx: 10, fill: pal.shadow }}, g);
    el("rect", {{ x: gx, y: optY, width: 428, height: 82, rx: 10, fill: C.ink, stroke: i === 0 ? C.accent_lime : "#ffa8cc", "stroke-width": 5 }}, g);
    txt(i === 0 ? "A" : "B", {{ x: gx + 38, y: optY + 54, "text-anchor": "middle", fill: i === 0 ? C.accent_lime : "#ffa8cc", "font-family": F.display, "font-size": 46, "font-weight": 900 }}, g);
    txt(op, {{ x: gx + 74, y: optY + 51, fill: C.cream, "font-family": F.mono, "font-size": op.length > 16 ? 20 : 24, "font-weight": 700 }}, g);
    return g;
  }});

  // Kinetic Follow CTA bar (perfectly centered at x=540)
  const ctaY = hasMeme ? 802 : 708;
  const ctaW = 708;
  const ctaX = (1080 - ctaW) / 2;
  const ctaG = el("g", {{}}, root);
  el("rect", {{ x: ctaX + 12, y: ctaY + 10, width: ctaW, height: 118, rx: 18, fill: pal.shadow }}, ctaG);
  el("rect", {{ x: ctaX, y: ctaY, width: ctaW, height: 118, rx: 18, fill: "#ffa8cc", stroke: C.ink, "stroke-width": 8 }}, ctaG);
  txt("FOLLOW", {{ x: ctaX + 50, y: ctaY + 78, fill: C.ink, "font-family": F.display, "font-size": 68, "font-weight": 900, "letter-spacing": 2 }}, ctaG);
  el("rect", {{ x: ctaX + 288, y: ctaY + 28, width: 386, height: 62, rx: 10, fill: C.ink }}, ctaG);
  txt(DATA.brand.handle || "@cronispherenews", {{ x: ctaX + 481, y: ctaY + 69, "text-anchor": "middle", fill: C.accent_lime, "font-family": F.mono, "font-size": 27, "font-weight": 900 }}, ctaG);

  return (local, p, t) => {{
    bgRing.setAttribute("transform", `rotate(${{(t * 14) % 360}}, 540, 430)`);
    const tIn = easeOutBack(clamp(local / 0.45));
    const bob = Math.sin(t * 3.8) * 6;
    topG.setAttribute("transform", `translate(0, ${{(1 - tIn) * -36 + bob}})`);
    qGroups.forEach((g, i) => {{
      const sIn = easeOutBack(clamp((local - 0.1 - i * 0.1) / 0.4));
      const s = 0.9 + sIn * 0.1;
      const cyLine = qTop + i * 88 + 38;
      g.setAttribute("opacity", clamp((local - 0.08 - i * 0.1) / 0.2).toFixed(2));
      g.setAttribute("transform", `translate(${{(540 * (1 - s)).toFixed(1)}}, ${{(cyLine * (1 - s)).toFixed(1)}}) scale(${{s.toFixed(3)}})`);
    }});
    optGroups.forEach((g, i) => {{
      const oIn = easeOutBack(clamp((local - 0.28 - i * 0.12) / 0.38));
      g.setAttribute("opacity", clamp((local - 0.25 - i * 0.12) / 0.2).toFixed(2));
      g.setAttribute("transform", `translate(0, ${{(1 - oIn) * 32}})`);
    }});
    const pulse = 1 + Math.sin(t * 5.2) * 0.025;
    ctaG.setAttribute("transform", `translate(${{540 * (1 - pulse)}}, ${{(ctaY + 59) * (1 - pulse)}}) scale(${{pulse.toFixed(4)}})`);
  }};
}}

const BUILDERS = {{
  big_stat_hero: buildBigStatHero,
  cutaway_stack: buildCutawayStack,
  zoom_detail: buildZoomDetail,
  flow_pipeline: buildFlowPipeline,
  split_vs: buildSplitVs,
  bar_compare: buildBarCompare,
  timeline_strip: buildTimelineStrip,
  terminal_trace: buildTerminalTrace,
  card_grid: buildCardGrid,
  breaking_hero: buildBreakingHero,
  quote_pull: buildQuotePull,
  animated_close: buildAnimatedClose,
}};

const sceneControllers = DATA.scenes.map((sc, idx) => {{
  const g = el("g", {{ id: `scene-${{idx}}`, style: "display:none" }}, svg);
  const fn = BUILDERS[sc.visual_type] || buildCardGrid;
  const update = fn(sc, g);
  return {{ g, update, sc }};
}});

// DOM handles
const stageEl = document.getElementById("stage");
const heroStage = document.getElementById("hero-stage");
const hMode = document.getElementById("h-mode");
const hStep = document.getElementById("h-step");
const capLine = document.getElementById("caption-line");
const stampWord = document.getElementById("stamp-word");
const bottomPill = document.getElementById("bottom-pill");
const sourcePill = document.getElementById("source-pill");
const progFill = document.getElementById("progress-fill");
const coverOverlay = document.getElementById("cover-overlay");

function renderCaption(sc, t) {{
  const words = sc.words || [];
  if (!words.length) {{
    capLine.textContent = sc.narration;
    return;
  }}
  let activeIdx = 0;
  for (let i = 0; i < words.length; i++) {{
    if (t >= words[i].start && t <= words[i].end + 0.08) {{ activeIdx = i; break; }}
    if (t > words[i].end) activeIdx = i;
  }}
  const chunkSize = 5;
  const chunkStart = Math.floor(activeIdx / chunkSize) * chunkSize;
  const chunk = words.slice(chunkStart, chunkStart + chunkSize);
  const kwSet = new Set((sc.highlight_keywords || []).map(x => x.toUpperCase()));

  capLine.innerHTML = "";
  chunk.forEach((w, idx) => {{
    const gi = chunkStart + idx;
    const sp = document.createElement("span");
    const clean = w.text.replace(/[^a-zA-Z0-9$%-]/g, "").toUpperCase();
    sp.className = "w";
    if (kwSet.has(clean)) sp.classList.add("kw");
    if (gi === activeIdx && t >= sc.start) sp.classList.add("active");
    sp.textContent = w.text;
    capLine.appendChild(sp);
  }});
}}

let lastTheme = "";
function setTime(tRaw) {{
  const t = clamp(tRaw, 0, DATA.total_duration);
  progFill.style.width = `${{(t / DATA.total_duration) * 100}}%`;

  let scIdx = DATA.scenes.findIndex(s => t >= s.start && t < s.end);
  if (scIdx === -1) scIdx = t < DATA.scenes[0].start ? 0 : DATA.scenes.length - 1;
  const sc = DATA.scenes[scIdx];
  const local = Math.max(0, t - sc.start);
  const dur = Math.max(0.5, sc.end - sc.start);
  const p = clamp(local / dur);

  // Switch scene theme class cleanly
  const theme = sc.theme || "cobalt";
  if (theme !== lastTheme) {{
    stageEl.className = `theme-${{theme}}`;
    lastTheme = theme;
  }}

  hMode.textContent = MODE_LABEL[sc.visual_type] || "VIEW";
  hStep.textContent = `${{String(scIdx + 1).padStart(2, "0")}} / ${{String(DATA.scenes.length).padStart(2, "0")}}`;
  renderCaption(sc, t);

  // Show only active scene SVG group & update its internal deterministic animations
  sceneControllers.forEach((ctrl, idx) => {{
    if (idx === scIdx) {{
      ctrl.g.style.display = "block";
      ctrl.update(local, p, t);
    }} else {{
      ctrl.g.style.display = "none";
    }}
  }});

  // Smooth scene-entry transition on heroStage
  const tr = sc.transition || "none";
  const trP = easeOutQuart(clamp(local / 0.42));
  if (tr === "slide_left") {{
    heroStage.style.clipPath = "none";
    heroStage.style.transform = `translateX(${{((1 - trP) * 140).toFixed(1)}}px) scale(${{(0.97 + trP * 0.03).toFixed(3)}})`;
    heroStage.style.opacity = clamp(local / 0.2).toFixed(2);
  }} else if (tr === "zoom_in") {{
    heroStage.style.clipPath = "none";
    heroStage.style.transform = `scale(${{(0.84 + trP * 0.16).toFixed(3)}})`;
    heroStage.style.opacity = clamp(local / 0.22).toFixed(2);
  }} else if (tr === "wipe_up") {{
    heroStage.style.clipPath = `inset(${{((1 - trP) * 100).toFixed(1)}}% 0 0 0)`;
    heroStage.style.transform = "none";
    heroStage.style.opacity = "1";
  }} else if (tr === "iris") {{
    heroStage.style.clipPath = `circle(${{(trP * 92).toFixed(1)}}% at 50% 45%)`;
    heroStage.style.transform = "none";
    heroStage.style.opacity = "1";
  }} else {{
    heroStage.style.clipPath = "none";
    heroStage.style.transform = `scale(${{(0.98 + Math.sin(p * Math.PI) * 0.02).toFixed(4)}})`;
    heroStage.style.opacity = "1";
  }}

  // Stamp word cleanly below hero viewport (zero overlap!)
  if (sc.stamp_word) {{
    const sp = easeOutBack(clamp((local - 0.24) / 0.36));
    stampWord.style.display = "inline-block";
    stampWord.textContent = sc.stamp_word;
    stampWord.style.fontSize = sc.stamp_word.length > 12 ? "58px" : (sc.stamp_word.length > 9 ? "66px" : "74px");
    stampWord.style.opacity = clamp((local - 0.18) / 0.2).toFixed(2);
    stampWord.style.transform = `rotate(${{scIdx % 2 === 0 ? -1.4 : 1.2}}deg) scale(${{sp.toFixed(3)}})`;
    stampWord.style.background = sc.bottom_tone === "alert" ? C.alert_red : C.accent_lime;
    stampWord.style.color = sc.bottom_tone === "alert" ? C.cream : C.ink;
  }} else {{
    stampWord.style.display = "none";
  }}

  bottomPill.textContent = sc.bottom_pill || "";
  bottomPill.style.color = sc.bottom_tone === "alert" ? "#ff7b7b" : (sc.bottom_tone === "safe" ? C.accent_lime : C.cream);
  sourcePill.textContent = `TRACE: ${{sc.cite_label}}`;
}}

function setCoverMode(on) {{
  coverOverlay.classList.toggle("on", !!on);
}}

// Deterministic hooks for capture.mjs
window.__TOTAL_DURATION__ = DATA.total_duration;
window.__setTime = setTime;
window.__setCoverMode = setCoverMode;

setTime(0);

// Interactive preview playback when opened manually in a browser
if (navigator.webdriver) {{
  document.body.classList.add("headless");
}} else {{
  let playing = false, raf = 0, last = 0, cur = 0;
  const btn = document.getElementById("btn-play");
  const prevBtn = document.getElementById("btn-prev");
  const nextBtn = document.getElementById("btn-next");
  const scrub = document.getElementById("scrub");
  const readout = document.getElementById("time-readout");
  const sync = (v) => {{
    cur = clamp(v, 0, DATA.total_duration);
    setTime(cur);
    scrub.value = cur.toFixed(2);
    readout.textContent = `${{cur.toFixed(1)}}s`;
  }};
  function tick(ts) {{
    if (!playing) return;
    if (!last) last = ts;
    sync(cur + (ts - last) / 1000);
    last = ts;
    if (cur >= DATA.total_duration) {{ playing = false; btn.textContent = "PLAY"; return; }}
    raf = requestAnimationFrame(tick);
  }}
  btn.onclick = () => {{
    playing = !playing;
    btn.textContent = playing ? "PAUSE" : "PLAY";
    last = 0;
    if (playing) {{ if (cur >= DATA.total_duration - 0.05) cur = 0; raf = requestAnimationFrame(tick); }}
    else cancelAnimationFrame(raf);
  }};
  prevBtn.onclick = () => {{
    const idx = Math.max(0, DATA.scenes.findIndex(s => cur >= s.start && cur < s.end) - 1);
    sync(DATA.scenes[idx].start + 1.2);
  }};
  nextBtn.onclick = () => {{
    const idx = DATA.scenes.findIndex(s => cur >= s.start && cur < s.end);
    const next = Math.min(DATA.scenes.length - 1, (idx < 0 ? 0 : idx) + 1);
    sync(DATA.scenes[next].start + 1.2);
  }};
  scrub.oninput = () => sync(parseFloat(scrub.value));
}}
</script>
</body>
</html>
"""

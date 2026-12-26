"""Builds self-contained 1080x1920 05_scenes.html fusing @costruttore.spiega's cutaway format with Cronisphere palette."""

from __future__ import annotations

import json
from typing import Any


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

    # Build source lookup map for crisp on-screen provenance chips
    source_map = {}
    for s in research.get("sources", []):
        prov = str(s.get("provider", "source")).upper()
        if prov.startswith("NEWS:"):
            prov = prov.split(":", 1)[1][:14]
        elif prov == "HACKER_NEWS":
            prov = "HN"
        source_map[s["id"]] = prov

    scenes_payload = []
    timings = voice_meta.get("scene_timings", [])
    for i, sc in enumerate(plan["scenes"]):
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

    payload = {
        "brand": brand,
        "title": plan["title"],
        "kicker": plan.get("kicker", brand.get("kicker", "THE BREAKDOWN")),
        "archetype": plan.get("archetype", "system_cutaway"),
        "diagram_title": plan.get("diagram_title", "SYSTEM CUTAWAY"),
        "layers": plan.get("layers", []),
        "cover": {
            "top": plan.get("cover_headline_top", plan["title"]),
            "lime": plan.get("cover_headline_lime", "HOW IT BREAKS"),
            "sub": plan.get("cover_sub", script_data["topic"].upper()),
            "source": f"SOURCE: {source_map.get(scenes_payload[0]['source_ids'][0], 'NEWS & WIKI')}"
            if scenes_payload and scenes_payload[0].get("source_ids")
            else "SOURCES: WIKIPEDIA & NEWS",
        },
        "total_duration": round(total_dur, 3),
        "scenes": scenes_payload,
    }

    data_json = json.dumps(payload, ensure_ascii=False)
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
    background:
      radial-gradient(circle at 50% 44%, #2a3cd2 0%, var(--bg) 56%, var(--bg-deep) 100%);
  }}
  /* Blueprint grid layer (matches @costruttore.spiega cutaway grid in Cronisphere cobalt) */
  #bg-grid {{
    position: absolute;
    inset: 380px 0 280px 0;
    background-image:
      linear-gradient(rgba(76,88,212,0.34) 2px, transparent 2px),
      linear-gradient(90deg, rgba(76,88,212,0.34) 2px, transparent 2px),
      linear-gradient(rgba(248,244,240,0.06) 1px, transparent 1px),
      linear-gradient(90deg, rgba(248,244,240,0.06) 1px, transparent 1px);
    background-size: 96px 96px, 96px 96px, 24px 24px, 24px 24px;
    border-top: 2px solid rgba(248,244,240,0.18);
    border-bottom: 2px solid rgba(248,244,240,0.18);
  }}
  #bg-arcs {{
    position: absolute;
    inset: 0;
    width: 1080px;
    height: 1920px;
    pointer-events: none;
  }}
  /* Top Cronisphere Header Strip */
  #header {{
    position: absolute;
    top: 86px;
    left: 64px;
    right: 64px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    z-index: 20;
  }}
  .header-left {{
    display: flex;
    align-items: center;
    gap: 14px;
  }}
  .brand-chip {{
    background: var(--lime);
    color: var(--ink);
    font-family: var(--font-display);
    font-size: 40px;
    font-weight: 900;
    letter-spacing: 0.03em;
    padding: 8px 18px 4px;
    line-height: 0.95;
  }}
  .kicker-chip {{
    background: var(--ink);
    color: var(--cream);
    font-family: var(--font-mono);
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 0.08em;
    padding: 10px 16px;
    line-height: 1;
  }}
  .step-chip {{
    background: rgba(16,24,20,0.82);
    color: var(--lime);
    border: 2px solid var(--grid);
    font-family: var(--font-mono);
    font-size: 24px;
    font-weight: 700;
    padding: 9px 15px;
    letter-spacing: 0.06em;
  }}

  /* Progressive Top Captions (@costruttore.spiega exact anchor) */
  #caption-box {{
    position: absolute;
    top: 198px;
    left: 68px;
    right: 68px;
    height: 170px;
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    z-index: 25;
  }}
  #caption-line {{
    font-family: var(--font-body);
    font-size: 56px;
    line-height: 1.24;
    font-weight: 600;
    color: var(--cream);
    letter-spacing: -0.01em;
    text-shadow: 0 3px 16px rgba(16,24,20,0.35);
    max-width: 940px;
  }}
  #caption-line .w {{
    display: inline-block;
    padding: 2px 8px;
    margin: 2px 3px;
    border-radius: 3px;
    transition: none;
  }}
  #caption-line .w.active {{
    background: var(--lime);
    color: var(--ink);
    font-weight: 900;
    transform: scale(1.06);
    text-shadow: none;
  }}
  #caption-line .w.kw {{
    font-weight: 800;
    color: var(--lime);
  }}
  #caption-line .w.kw.active {{
    color: var(--ink);
  }}

  /* Hero Cutaway Stage */
  #hero-wrap {{
    position: absolute;
    left: 0;
    top: 390px;
    width: 1080px;
    height: 1060px;
    transform-origin: 50% 54%;
    z-index: 10;
  }}
  #hero-svg {{
    width: 1080px;
    height: 1060px;
    display: block;
    overflow: visible;
  }}

  /* Metric Pill (floating top-left above cutaway — zero overlap with dome/arrows) */
  #metric-pill {{
    position: absolute;
    top: 414px;
    left: 64px;
    background: var(--ink);
    color: var(--lime);
    border: 4px solid var(--cream);
    font-family: var(--font-display);
    font-size: 52px;
    font-weight: 900;
    letter-spacing: 0.04em;
    padding: 10px 24px 6px;
    line-height: 0.95;
    box-shadow: 8px 8px 0 rgba(16,24,20,0.55);
    z-index: 26;
    white-space: nowrap;
  }}

  /* Big Keyword Stamp (like "REFRATTARI" popping over diagram) */
  #stamp-word {{
    position: absolute;
    bottom: 430px;
    left: 50%;
    transform: translate(-50%, 0) rotate(-1.5deg);
    background: var(--lime);
    color: var(--ink);
    border: 6px solid var(--ink);
    font-family: var(--font-display);
    font-size: 104px;
    font-weight: 900;
    letter-spacing: 0.03em;
    padding: 12px 38px 6px;
    line-height: 0.92;
    box-shadow: 12px 12px 0 var(--ink);
    z-index: 24;
    white-space: nowrap;
  }}

  /* Bottom Summary Pill (exact @costruttore.spiega + Cronisphere black monospace bar) */
  #bottom-zone {{
    position: absolute;
    left: 60px;
    right: 60px;
    bottom: 240px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 18px;
    z-index: 25;
  }}
  #bottom-pill {{
    background: var(--ink);
    color: var(--lime);
    font-family: var(--font-mono);
    font-size: 32px;
    font-weight: 700;
    padding: 16px 30px;
    border-radius: 10px;
    letter-spacing: 0.01em;
    text-align: center;
    box-shadow: 0 10px 28px rgba(16,24,20,0.45);
    max-width: 960px;
  }}
  #source-pill {{
    background: rgba(16,24,20,0.78);
    color: var(--cream);
    font-family: var(--font-mono);
    font-size: 20px;
    letter-spacing: 0.08em;
    padding: 8px 18px;
    text-transform: uppercase;
  }}

  /* Footer handle watermark */
  #footer {{
    position: absolute;
    bottom: 132px;
    left: 0;
    right: 0;
    text-align: center;
    font-family: var(--font-mono);
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.16em;
    color: rgba(248,244,240,0.34);
    z-index: 20;
  }}
  /* Progress Bar */
  #progress-wrap {{
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 12px;
    background: rgba(16,24,20,0.45);
    z-index: 30;
  }}
  #progress-fill {{
    height: 100%;
    width: 0%;
    background: var(--lime);
  }}

  /* COVER MODE (matches uploaded Cronisphere reference PNG, 100% IG crop-safe inside y:430..1490!) */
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
    background: var(--ink); color: var(--cream);
    font-family: var(--font-mono); font-size: 23px; padding: 9px 16px;
    letter-spacing: 0.08em;
  }}

  /* Optional interactive scrubber when opened manually in Safari/Chrome */
  #preview-ui {{
    position: fixed;
    top: 12px;
    right: 12px;
    background: rgba(16,24,20,0.86);
    padding: 8px 12px;
    border: 1px solid var(--lime);
    color: var(--cream);
    font-family: var(--font-mono);
    font-size: 14px;
    display: flex;
    gap: 8px;
    align-items: center;
    z-index: 200;
  }}
  body.headless #preview-ui {{ display: none !important; }}
</style>
</head>
<body>
<div id="stage">
  <div id="bg-grid"></div>
  <!-- Concentric Cronisphere blueprint arcs -->
  <svg id="bg-arcs" viewBox="0 0 1080 1920">
    <g fill="none" stroke="#f8f4f0" stroke-opacity="0.20" stroke-width="2.2">
      <circle cx="960" cy="1820" r="320"/>
      <circle cx="960" cy="1820" r="460"/>
      <circle cx="960" cy="1820" r="600"/>
      <circle cx="960" cy="1820" r="740"/>
      <circle cx="960" cy="1820" r="880"/>
    </g>
    <!-- Subtle top-left drafting crosshairs -->
    <g stroke="#d8fc54" stroke-opacity="0.38" stroke-width="2">
      <path d="M40 40 h36 M40 40 v36"/>
      <path d="M1040 40 h-36 M1040 40 v36"/>
      <path d="M40 1880 h36 M40 1880 v-36"/>
      <path d="M1040 1880 h-36 M1040 1880 v-36"/>
    </g>
  </svg>

  <div id="header">
    <div class="header-left">
      <div class="brand-chip" id="h-brand">CRONISPHERE</div>
      <div class="kicker-chip" id="h-kicker">THE BREAKDOWN</div>
    </div>
    <div class="step-chip" id="h-step">01 / 06</div>
  </div>

  <div id="caption-box">
    <div id="caption-line"></div>
  </div>

  <div id="metric-pill"></div>

  <div id="hero-wrap">
    <svg id="hero-svg" viewBox="0 0 1080 1060"></svg>
  </div>

  <div id="stamp-word"></div>

  <div id="bottom-zone">
    <div id="bottom-pill"></div>
    <div id="source-pill"></div>
  </div>

  <div id="footer"></div>
  <div id="progress-wrap"><div id="progress-fill"></div></div>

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
  <button id="btn-play" style="background:#d8fc54;border:0;padding:4px 8px;font-weight:700;cursor:pointer;">PLAY</button>
  <input id="scrub" type="range" min="0" max="45" step="0.03" value="0" style="width:160px;">
  <span id="time-readout">0.0s</span>
</div>

<script>
const DATA = {data_json};
const C = DATA.brand.colors;
const SVG_NS = "http://www.w3.org/2000/svg";

// Utility easing functions for smooth deterministic animation
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const easeOutCubic = t => 1 - Math.pow(1 - clamp(t), 3);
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
  node.textContent = str;
  return node;
}}

// Initialize static labels
document.getElementById("h-brand").textContent = DATA.brand.brand_name;
document.getElementById("h-kicker").textContent = DATA.kicker;
document.getElementById("footer").textContent = DATA.brand.handle;
document.getElementById("scrub").max = DATA.total_duration;

// Cover Mode setup (matches Cronisphere PNG layout)
document.getElementById("cov-brand").textContent = DATA.brand.brand_name;
document.getElementById("cov-kicker").textContent = DATA.kicker;
document.getElementById("cov-sub").textContent = DATA.cover.sub;
document.getElementById("cov-src").textContent = DATA.cover.source;

function splitLines(text, maxChars = 14) {{
  const words = String(text || "").split(/\\s+/);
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
  return lines.slice(0, 3);
}}
const covTopWrap = document.getElementById("cov-top-wrap");
for (const ln of splitLines(DATA.cover.top, 14)) {{
  const d = document.createElement("div");
  const sp = document.createElement("span");
  sp.className = "cov-hl-cream";
  sp.textContent = ln;
  d.appendChild(sp);
  covTopWrap.appendChild(d);
}}
const covLimeWrap = document.getElementById("cov-lime-wrap");
for (const ln of splitLines(DATA.cover.lime, 13)) {{
  const d = document.createElement("div");
  const sp = document.createElement("span");
  sp.className = "cov-hl-lime";
  sp.textContent = ln;
  d.appendChild(sp);
  covLimeWrap.appendChild(d);
}}

// Build persistent @costruttore.spiega-style cutaway SVG diagram once, then animate its state per frame
const svg = document.getElementById("hero-svg");
const defs = el("defs", {{}}, svg);
// Blueprint hatch pattern
const pat = el("pattern", {{ id: "hatch", width: 14, height: 14, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }}, defs);
el("line", {{ x1: 0, y1: 0, x2: 0, y2: 14, stroke: C.ink, "stroke-opacity": 0.25, "stroke-width": 4 }}, pat);
// Arrow markers
for (const [id, col] of [["arr-red", C.alert_red], ["arr-lime", C.accent_lime], ["arr-cream", C.cream]]) {{
  const m = el("marker", {{ id, markerWidth: 10, markerHeight: 10, refX: 6, refY: 3.5, orient: "auto" }}, defs);
  el("polygon", {{ points: "0 0, 8 3.5, 0 7", fill: col }}, m);
}}

// Ground blueprint base platform
const gBase = el("g", {{ id: "layer-base" }}, svg);
el("rect", {{ x: 110, y: 760, width: 860, height: 34, fill: C.ink, rx: 4 }}, gBase);
el("rect", {{ x: 120, y: 770, width: 840, height: 12, fill: "url(#hatch)" }}, gBase);
txt(DATA.diagram_title, {{
  x: 130, y: 834, fill: C.cream, "fill-opacity": 0.72,
  "font-family": DATA.brand.fonts.mono, "font-size": 22, "letter-spacing": 3, "font-weight": 700
}}, gBase);

// Extract 3 persistent layer labels
const L1 = DATA.layers[0] || {{ label: "FOUNDATION", sub: "BASE LAYER" }};
const L2 = DATA.layers[1] || {{ label: "CORE ENGINE", sub: "LOGIC LAYER" }};
const L3 = DATA.layers[2] || {{ label: "EXPOSED EDGE", sub: "INTERFACE" }};

// Dynamic layer groups (L1 bottom, L2 mid, L3 dome/core)
const gL1 = el("g", {{ id: "layer-L1" }}, svg);
const gL2 = el("g", {{ id: "layer-L2" }}, svg);
const gL3 = el("g", {{ id: "layer-L3" }}, svg);
const gParticles = el("g", {{ id: "layer-particles" }}, svg);
const gArrows = el("g", {{ id: "layer-arrows" }}, svg);
const gMag = el("g", {{ id: "layer-magnifier" }}, svg);

function buildCutawayArchetype(arch) {{
  // Shadow backing behind hero machine
  el("rect", {{ x: 158, y: 632, width: 788, height: 128, rx: 8, fill: C.ink, "fill-opacity": 0.5 }}, gL1);
  // L1 foundation slab (all archetypes have a bold architectural cross-section plinth)
  el("rect", {{ x: 146, y: 620, width: 788, height: 128, rx: 8, fill: C.cream, stroke: C.ink, "stroke-width": 7 }}, gL1);
  // Brick/module subdivisions along L1
  for (let i = 1; i < 6; i++) {{
    el("line", {{ x1: 146 + i * 131, y1: 620, x2: 146 + i * 131, y2: 748, stroke: C.ink, "stroke-width": 3, "stroke-opacity": 0.25 }}, gL1);
  }}
  el("rect", {{ x: 146, y: 620, width: 22, height: 128, fill: C.accent_lime, stroke: C.ink, "stroke-width": 5 }}, gL1);
  txt(L1.label, {{ x: 196, y: 682, fill: C.ink, "font-family": DATA.brand.fonts.display, "font-size": 52, "font-weight": 900, "letter-spacing": 1 }}, gL1);
  txt(L1.sub, {{ x: 196, y: 720, fill: C.ink, "fill-opacity": 0.72, "font-family": DATA.brand.fonts.mono, "font-size": 22, "font-weight": 700, "letter-spacing": 2 }}, gL1);
  // Status LED strip on L1
  for (let i = 0; i < 4; i++) {{
    el("rect", {{ x: 780 + i * 32, y: 668, width: 20, height: 34, rx: 4, fill: i % 2 === 0 ? C.ink : C.bg_primary, stroke: C.ink, "stroke-width": 3 }}, gL1);
  }}

  if (arch === "crypto_vault") {{
    // L2: Heavy segmented cryptographic ring/chamber (like oven cutaway!)
    el("rect", {{ x: 196, y: 454, width: 688, height: 158, rx: 10, fill: C.ink, stroke: C.cream, "stroke-width": 6 }}, gL2);
    // Dedicated bottom data conduit rail so flowing dots NEVER cross text labels
    el("line", {{ x1: 222, y1: 590, x2: 858, y2: 590, stroke: C.grid_line, "stroke-width": 4, "stroke-opacity": 0.6 }}, gL2);
    // Hash block bricks inside L2
    for (let i = 0; i < 5; i++) {{
      const bx = 222 + i * 128;
      el("rect", {{ x: bx, y: 482, width: 112, height: 86, rx: 6, fill: i === 2 ? C.accent_lime : "#1a2840", stroke: i === 2 ? C.ink : C.grid_line, "stroke-width": 4 }}, gL2);
      txt(i === 2 ? "KEY" : `B${{i+1}}`, {{
        x: bx + 56, y: 536, "text-anchor": "middle",
        fill: i === 2 ? C.ink : C.cream,
        "font-family": DATA.brand.fonts.mono, "font-size": 28, "font-weight": 700
      }}, gL2);
      if (i < 4) el("line", {{ x1: bx + 112, y1: 525, x2: bx + 128, y2: 525, stroke: C.accent_lime, "stroke-width": 5 }}, gL2);
    }}
    // Crisp L2 label aligned on right side below plinth so dome NEVER covers it
    txt(L2.label, {{ x: 950, y: 834, "text-anchor": "end", fill: C.accent_lime, "font-family": DATA.brand.fonts.mono, "font-size": 22, "font-weight": 700, "letter-spacing": 2 }}, gL2);

    // L3: Vault Dome Archway Cutaway (iconic @costruttore.spiega arch silhouette!)
    el("path", {{
      d: "M220 454 A320 260 0 0 1 860 454 L806 454 A266 206 0 0 0 274 454 Z",
      fill: C.cream, stroke: C.ink, "stroke-width": 7
    }}, gL3);
    // Brick/voussoir radial seams around dome arch
    for (let a = 20; a <= 160; a += 20) {{
      const rad = a * Math.PI / 180;
      el("line", {{
        x1: 540 - Math.cos(rad) * 266, y1: 454 - Math.sin(rad) * 206,
        x2: 540 - Math.cos(rad) * 320, y2: 454 - Math.sin(rad) * 260,
        stroke: C.ink, "stroke-width": 4, "stroke-opacity": 0.45
      }}, gL3);
    }}
    // Dark inner vault cavity
    el("path", {{
      d: "M274 454 A266 206 0 0 1 806 454 Z",
      fill: C.ink
    }}, gL3);
    // Glowing core lock / elliptic glyph inside dome
    el("circle", {{ cx: 540, cy: 368, r: 66, fill: "#1d2b24", stroke: C.accent_lime, "stroke-width": 5, id: "vault-core-ring" }}, gL3);
    el("rect", {{ x: 514, y: 362, width: 52, height: 42, rx: 6, fill: C.accent_lime, stroke: C.ink, "stroke-width": 4 }}, gL3);
    el("path", {{ d: "M524 362 v-18 a16 16 0 0 1 32 0 v18", fill: "none", stroke: C.accent_lime, "stroke-width": 7, "stroke-linecap": "round" }}, gL3);
    el("circle", {{ cx: 540, cy: 382, r: 5, fill: C.ink }}, gL3);
    // Crack line shown during failure role
    el("path", {{ id: "vault-crack", d: "M486 196 L516 254 L498 292 L542 332 L528 368 L560 404", fill: "none", stroke: C.alert_red, "stroke-width": 9, "stroke-linejoin": "round", "stroke-linecap": "round", opacity: 0 }}, gL3);
    // Dome label pill (raised cleanly above shield arc)
    el("rect", {{ x: 378, y: 112, width: 324, height: 48, rx: 6, fill: C.ink, stroke: C.accent_lime, "stroke-width": 3 }}, gL3);
    txt(L3.label, {{ x: 540, y: 145, "text-anchor": "middle", fill: C.accent_lime, "font-family": DATA.brand.fonts.mono, "font-size": 24, "font-weight": 700, "letter-spacing": 2 }}, gL3);
  }} else if (arch === "neural_stack") {{
    // L2: Transformer / Tensor Execution & Memory Bus cross-section
    el("rect", {{ x: 188, y: 454, width: 704, height: 158, rx: 10, fill: C.ink, stroke: C.cream, "stroke-width": 6 }}, gL2);
    // Dedicated bottom conduit rail so flowing tensor packets NEVER overlap labels
    el("line", {{ x1: 218, y1: 590, x2: 862, y2: 590, stroke: C.grid_line, "stroke-width": 4, "stroke-opacity": 0.6 }}, gL2);
    // Tensor matrix cell grid (visualizes multidimensional arrays / tensors!)
    const tensorLabels = ["T[x]", "W₁", "ADD", "ReLU", "W₂", "LOSS"];
    for (let i = 0; i < 6; i++) {{
      const cx = 216 + i * 110;
      const isHot = i === 1 || i === 3 || i === 5;
      el("rect", {{
        x: cx, y: 482, width: 96, height: 86, rx: 7,
        fill: i === 5 ? C.accent_lime : (isHot ? "#1f3068" : "#15213d"),
        stroke: i === 5 ? C.ink : (isHot ? C.accent_lime : C.grid_line),
        "stroke-width": 3.5
      }}, gL2);
      // Tiny matrix dot hint inside cell
      for (let r = 0; r < 2; r++) {{
        for (let c = 0; c < 3; c++) {{
          el("rect", {{
            x: cx + 24 + c * 18, y: 496 + r * 14, width: 11, height: 8, rx: 1.5,
            fill: i === 5 ? C.ink : C.cream, "fill-opacity": i === 5 ? 0.25 : 0.22
          }}, gL2);
        }}
      }}
      txt(tensorLabels[i], {{
        x: cx + 48, y: 550, "text-anchor": "middle",
        fill: i === 5 ? C.ink : C.cream,
        "font-family": DATA.brand.fonts.mono, "font-size": 21, "font-weight": 700
      }}, gL2);
      if (i < 5) {{
        el("line", {{ x1: cx + 96, y1: 525, x2: cx + 110, y2: 525, stroke: C.accent_lime, "stroke-width": 4.5 }}, gL2);
      }}
    }}
    // Crisp L2 label aligned on right side below plinth so nothing ever overlaps it
    txt(L2.label, {{ x: 950, y: 834, "text-anchor": "end", fill: C.accent_lime, "font-family": DATA.brand.fonts.mono, "font-size": 22, "font-weight": 700, "letter-spacing": 2 }}, gL2);

    // L3: Computational Graph / Neural Die Cutaway
    el("rect", {{ x: 236, y: 196, width: 608, height: 232, rx: 22, fill: C.cream, stroke: C.ink, "stroke-width": 7 }}, gL3);
    el("rect", {{ x: 264, y: 224, width: 552, height: 176, rx: 14, fill: C.ink }}, gL3);
    // Subtle die pin notches along left/right frame
    for (let p = 0; p < 4; p++) {{
      el("rect", {{ x: 218, y: 248 + p * 38, width: 18, height: 14, rx: 2, fill: C.accent_lime, stroke: C.ink, "stroke-width": 3 }}, gL3);
      el("rect", {{ x: 844, y: 248 + p * 38, width: 18, height: 14, rx: 2, fill: C.accent_lime, stroke: C.ink, "stroke-width": 3 }}, gL3);
    }}
    // Layered neural node graph (3 -> 4 -> 2 nodes + weighted edges)
    const cols = [
      [[336, 266], [336, 312], [336, 358]],
      [[540, 250], [540, 291], [540, 333], [540, 374]],
      [[744, 286], [744, 338]]
    ];
    for (let ci = 0; ci < cols.length - 1; ci++) {{
      for (const [x1, y1] of cols[ci]) {{
        for (const [x2, y2] of cols[ci + 1]) {{
          el("line", {{
            x1, y1, x2, y2,
            stroke: (ci === 1) ? C.accent_lime : C.grid_line,
            "stroke-opacity": (ci === 1) ? 0.65 : 0.7,
            "stroke-width": (ci === 1) ? 2.8 : 2.2
          }}, gL3);
        }}
      }}
    }}
    cols.forEach((col, ci) => col.forEach(([cx, cy], ni) => {{
      const fillCol = ci === 2 ? C.accent_lime : (ci === 1 && ni % 2 === 0 ? "#2434bc" : "#182442");
      el("circle", {{
        cx, cy, r: ci === 2 ? 20 : 16,
        fill: fillCol, stroke: ci === 2 ? C.ink : C.cream, "stroke-width": 3.5,
        id: (ci === 1 && ni === 1) ? "vault-core-ring" : ""
      }}, gL3);
    }}));
    // Backprop / fault crack line shown during failure role
    el("path", {{ id: "vault-crack", d: "M724 312 L620 278 L540 333 L420 296 L336 312", fill: "none", stroke: C.alert_red, "stroke-width": 7, "stroke-dasharray": "12 7", "stroke-linecap": "round", opacity: 0 }}, gL3);
    // Raised L3 badge pill cleanly above die
    el("rect", {{ x: 356, y: 122, width: 368, height: 48, rx: 6, fill: C.ink, stroke: C.accent_lime, "stroke-width": 3 }}, gL3);
    txt(L3.label, {{ x: 540, y: 155, "text-anchor": "middle", fill: C.accent_lime, "font-family": DATA.brand.fonts.mono, "font-size": 24, "font-weight": 700, "letter-spacing": 2 }}, gL3);
  }} else {{
    // Universal / Network cutaway stack
    el("rect", {{ x: 186, y: 438, width: 708, height: 170, rx: 10, fill: C.ink, stroke: C.cream, "stroke-width": 6 }}, gL2);
    for (let i = 0; i < 3; i++) {{
      const nx = 228 + i * 224;
      el("rect", {{ x: nx, y: 472, width: 176, height: 104, rx: 8, fill: i === 1 ? C.accent_lime : "#1a2840", stroke: C.cream, "stroke-width": 4 }}, gL2);
      txt(["NODE A", "CORE", "NODE B"][i], {{
        x: nx + 88, y: 534, "text-anchor": "middle",
        fill: i === 1 ? C.ink : C.cream, "font-family": DATA.brand.fonts.mono, "font-size": 26, "font-weight": 700
      }}, gL2);
    }}
    el("path", {{ d: "M404 524 h48 M628 524 h48", stroke: C.accent_lime, "stroke-width": 6 }}, gL2);
    txt(L2.label, {{ x: 204, y: 422, fill: C.accent_lime, "font-family": DATA.brand.fonts.mono, "font-size": 24, "font-weight": 700, "letter-spacing": 2 }}, gL2);

    el("path", {{ d: "M240 438 L310 240 H770 L840 438 Z", fill: C.cream, stroke: C.ink, "stroke-width": 7 }}, gL3);
    el("path", {{ d: "M294 422 L348 274 H732 L786 422 Z", fill: C.ink }}, gL3);
    txt(L3.label, {{ x: 540, y: 362, "text-anchor": "middle", fill: C.accent_lime, "font-family": DATA.brand.fonts.display, "font-size": 58, "font-weight": 900 }}, gL3);
  }}
}}
buildCutawayArchetype(DATA.archetype);

// Build animated arrow banks (radiating outward like the pizza oven heat arrows!)
const leakArrowPaths = DATA.archetype === "neural_stack"
  ? [
      "M290 280 L150 185",
      "M345 196 L275 82",
      "M735 196 L805 82",
      "M790 280 L930 185",
      "M236 375 L100 392",
      "M844 375 L980 392",
    ]
  : [
      "M300 320 L165 205",
      "M405 232 L335 88",
      "M675 232 L745 88",
      "M780 320 L915 205",
      "M240 410 L102 390",
      "M840 410 L978 390",
    ];
const attackArrowPaths = [
  "M120 170 L300 305",
  "M960 170 L780 305",
  "M540 35 L540 200",
  "M95 450 L250 450",
  "M985 450 L830 450",
];
const shieldArrowPaths = DATA.archetype === "neural_stack"
  ? [
      "M210 434 V180 H870 V434",
      "M192 446 V164 H888 V446",
    ]
  : [
      "M204 454 A336 276 0 0 1 876 454",
      "M184 454 A356 296 0 0 1 896 454",
    ];

// Magnifier callout (matches circular zoomed brick + green checkmark / red X!)
el("line", {{ id: "mag-line", x1: 605, y1: 355, x2: 810, y2: 200, stroke: C.cream, "stroke-width": 4, "stroke-dasharray": "10 8" }}, gMag);
el("circle", {{ cx: 838, cy: 190, r: 122, fill: C.ink, "fill-opacity": 0.48 }}, gMag);
el("circle", {{ cx: 830, cy: 182, r: 122, fill: C.cream, stroke: C.ink, "stroke-width": 8 }}, gMag);
el("circle", {{ cx: 830, cy: 182, r: 102, fill: C.ink }}, gMag);
txt("", {{ id: "mag-title", x: 830, y: 146, "text-anchor": "middle", fill: C.cream, "font-family": DATA.brand.fonts.mono, "font-size": 20, "font-weight": 700, "letter-spacing": 1.5 }}, gMag);
el("rect", {{ x: 750, y: 162, width: 160, height: 54, rx: 6, fill: C.bg_primary, stroke: C.accent_lime, "stroke-width": 3 }}, gMag);
txt("", {{ id: "mag-code", x: 830, y: 199, "text-anchor": "middle", fill: C.accent_lime, "font-family": DATA.brand.fonts.mono, "font-size": 27, "font-weight": 700 }}, gMag);
// Mini schematic wave inside magnifier
el("path", {{ d: "M764 242 Q796 218 830 242 T896 242", fill: "none", stroke: C.cream, "stroke-opacity": 0.55, "stroke-width": 3 }}, gMag);
// Check / Cross badge on magnifier rim
const gBadge = el("g", {{ id: "mag-badge" }}, gMag);
el("circle", {{ id: "badge-bg", cx: 922, cy: 268, r: 44, fill: C.accent_lime, stroke: C.ink, "stroke-width": 7 }}, gBadge);
el("path", {{ id: "badge-glyph", d: "M904 268 L917 281 L942 254", fill: "none", stroke: C.ink, "stroke-width": 10, "stroke-linecap": "round", "stroke-linejoin": "round" }}, gBadge);

// Populate arrow nodes cleanly
const leakNodes = leakArrowPaths.map(d => el("path", {{ d, stroke: C.alert_red, "stroke-width": 9, fill: "none", "stroke-linecap": "round", "marker-end": "url(#arr-red)", "stroke-dasharray": "420", "stroke-dashoffset": "420" }}, gArrows));
const attackNodes = attackArrowPaths.map(d => el("path", {{ d, stroke: C.alert_red, "stroke-width": 10, fill: "none", "stroke-linecap": "round", "marker-end": "url(#arr-red)", "stroke-dasharray": "420", "stroke-dashoffset": "420" }}, gArrows));
const shieldNodes = shieldArrowPaths.map((d, i) => el("path", {{ d, stroke: i === 0 ? C.accent_lime : C.cream, "stroke-width": i === 0 ? 11 : 5, fill: "none", "stroke-dasharray": i === 0 ? "18 10" : "980", "stroke-dashoffset": "0", opacity: 0 }}, gArrows));
const arrowLabelBg = el("rect", {{ x: 350, y: 862, width: 380, height: 46, rx: 6, fill: C.ink, stroke: C.grid_line, "stroke-width": 2, opacity: 0 }}, gArrows);
const arrowLabelTxt = txt("", {{ x: 540, y: 894, "text-anchor": "middle", fill: C.cream, "font-family": DATA.brand.fonts.mono, "font-size": 23, "font-weight": 700, "letter-spacing": 2, opacity: 0 }}, gArrows);

// Ambient flowing data dots (gives continuous motion between beats)
const dotNodes = [];
for (let i = 0; i < 8; i++) {{
  dotNodes.push(el("circle", {{ r: 8, fill: C.accent_lime, stroke: C.ink, "stroke-width": 2.5, opacity: 0.9 }}, gParticles));
}}

// Cache DOM handles
const hStep = document.getElementById("h-step");
const capLine = document.getElementById("caption-line");
const metricPill = document.getElementById("metric-pill");
const stampWord = document.getElementById("stamp-word");
const bottomPill = document.getElementById("bottom-pill");
const sourcePill = document.getElementById("source-pill");
const progFill = document.getElementById("progress-fill");
const heroWrap = document.getElementById("hero-wrap");
const coverOverlay = document.getElementById("cover-overlay");

function renderCaption(sc, t) {{
  const words = sc.words || [];
  if (!words.length) {{
    capLine.textContent = sc.narration;
    return;
  }}
  // Find active word index
  let activeIdx = -1;
  for (let i = 0; i < words.length; i++) {{
    if (t >= words[i].start && t <= words[i].end + 0.08) {{
      activeIdx = i;
      break;
    }}
    if (t > words[i].end) activeIdx = i;
  }}
  if (activeIdx < 0) activeIdx = 0;

  // Show punchy 5-word rolling window (exact @costruttore.spiega pacing!)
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

function setTime(tRaw) {{
  const t = clamp(tRaw, 0, DATA.total_duration);
  progFill.style.width = `${{(t / DATA.total_duration) * 100}}%`;

  let scIdx = DATA.scenes.findIndex(s => t >= s.start && t < s.end);
  if (scIdx === -1) scIdx = t < DATA.scenes[0].start ? 0 : DATA.scenes.length - 1;
  const sc = DATA.scenes[scIdx];
  const local = Math.max(0, t - sc.start);
  const dur = Math.max(0.5, sc.end - sc.start);
  const p = clamp(local / dur);

  hStep.textContent = `${{String(scIdx + 1).padStart(2, "0")}} / ${{String(DATA.scenes.length).padStart(2, "0")}}`;
  renderCaption(sc, t);

  // Persistent cutaway build-in animation (subtle assembly across scenes 1->2->3)
  const l1In = scIdx === 0 ? easeOutBack(clamp(t / 0.65)) : 1;
  const l2In = scIdx === 0 ? easeOutBack(clamp((t - 0.12) / 0.65)) : 1;
  const l3In = scIdx === 0 ? easeOutBack(clamp((t - 0.24) / 0.7)) : 1;
  gL1.setAttribute("transform", `translate(0, ${{(1 - l1In) * 60}})`);
  gL2.setAttribute("transform", `translate(0, ${{(1 - l2In) * 50}})`);
  gL3.setAttribute("transform", `translate(0, ${{(1 - l3In) * 40}})`);

  // Highlight active layer brightness / opacity
  const foc = sc.focus_layer || "L3";
  gL1.setAttribute("opacity", foc === "L1" ? "1" : "0.86");
  gL2.setAttribute("opacity", foc === "L2" ? "1" : "0.86");
  gL3.setAttribute("opacity", foc === "L3" ? "1" : "0.90");

  // Smooth @costruttore.spiega camera zoom/pan
  let zoom = 1.0 + Math.sin(p * Math.PI) * 0.03;
  let panY = 0;
  if (sc.role === "mechanism") {{ zoom = 1.05 + p * 0.02; panY = 22; }}
  else if (sc.role === "failure") {{ zoom = 1.02 + Math.sin(local * 18) * (local < 0.45 ? 0.008 : 0); panY = 8; }}
  else if (sc.role === "fix") {{ zoom = 1.04; panY = 12; }}
  heroWrap.style.transform = `translateY(${{panY.toFixed(1)}}px) scale(${{zoom.toFixed(4)}})`;

  // Core ring pulse color (switches red on failure!) + crack/backprop reveal
  const ring = document.getElementById("vault-core-ring");
  if (ring) {{
    const isAlert = sc.role === "failure";
    ring.setAttribute("stroke", isAlert ? C.alert_red : C.accent_lime);
    ring.setAttribute("stroke-width", String(4.5 + Math.sin(t * 7) * 2.0));
  }}
  const crack = document.getElementById("vault-crack");
  if (crack) {{
    crack.setAttribute("opacity", sc.role === "failure" ? String(easeOutCubic(clamp((local - 0.1) / 0.4))) : "0");
  }}

  // Ambient data particles traveling along dedicated bottom conduit rail (never overlapping labels)
  dotNodes.forEach((dot, i) => {{
    const phase = ((t * 0.42 + i / dotNodes.length) % 1);
    const x = 222 + phase * 636;
    const y = 590;
    dot.setAttribute("cx", x.toFixed(1));
    dot.setAttribute("cy", y.toFixed(1));
    dot.setAttribute("r", "7");
    dot.setAttribute("fill", sc.role === "failure" ? C.alert_red : C.accent_lime);
    dot.setAttribute("opacity", scIdx >= 1 ? "0.95" : "0.55");
  }});

  // Metric pill pop-in (top-left anchor — zero collision with centered dome/arrows!)
  if (sc.metric_pill) {{
    const mp = easeOutBack(clamp((local - 0.1) / 0.42));
    metricPill.style.display = "block";
    metricPill.textContent = sc.metric_pill;
    metricPill.style.opacity = clamp(local / 0.25).toFixed(2);
    metricPill.style.transform = `scale(${{mp.toFixed(3)}})`;
    metricPill.style.transformOrigin = "left center";
    metricPill.style.color = sc.bottom_tone === "alert" ? C.alert_red : C.accent_lime;
  }} else {{
    metricPill.style.display = "none";
  }}

  // Stamp word pop-in (delayed punch beat like "REFRATTARI")
  if (sc.stamp_word) {{
    const sp = easeOutBack(clamp((local - 0.28) / 0.38));
    stampWord.style.display = "block";
    stampWord.textContent = sc.stamp_word;
    const len = sc.stamp_word.length;
    stampWord.style.fontSize = len > 12 ? "74px" : (len > 9 ? "86px" : "104px");
    stampWord.style.opacity = clamp((local - 0.22) / 0.2).toFixed(2);
    stampWord.style.transform = `translate(-50%, 0) rotate(${{scIdx % 2 === 0 ? -1.8 : 1.4}}deg) scale(${{sp.toFixed(3)}})`;
    stampWord.style.background = sc.bottom_tone === "alert" ? C.alert_red : C.accent_lime;
    stampWord.style.color = sc.bottom_tone === "alert" ? C.cream : C.ink;
  }} else {{
    stampWord.style.display = "none";
  }}

  // Magnifier callout animation
  const mag = sc.magnifier || {{}};
  if (mag.show) {{
    const mIn = easeOutBack(clamp((local - 0.2) / 0.45));
    gMag.style.display = "block";
    gMag.setAttribute("opacity", clamp((local - 0.15) / 0.25).toFixed(2));
    gMag.setAttribute("transform", `translate(${{830 * (1 - mIn)}}, ${{182 * (1 - mIn)}}) scale(${{mIn.toFixed(3)}})`);
    document.getElementById("mag-title").textContent = mag.title || "ZOOM";
    const magCodeEl = document.getElementById("mag-code");
    const mc = mag.code || "DETAIL";
    magCodeEl.textContent = mc;
    magCodeEl.setAttribute("font-size", mc.length > 10 ? "19" : (mc.length > 7 ? "23" : "27"));
    if (mag.badge === "check" || mag.badge === "cross") {{
      const bp = easeOutBack(clamp((local - 0.55) / 0.32));
      gBadge.style.display = "block";
      gBadge.setAttribute("transform", `translate(${{922 * (1 - bp)}}, ${{268 * (1 - bp)}}) scale(${{bp.toFixed(3)}})`);
      const bg = document.getElementById("badge-bg");
      const gl = document.getElementById("badge-glyph");
      if (mag.badge === "check") {{
        bg.setAttribute("fill", C.accent_lime);
        gl.setAttribute("d", "M904 268 L917 281 L942 254");
        gl.setAttribute("stroke", C.ink);
      }} else {{
        bg.setAttribute("fill", C.alert_red);
        gl.setAttribute("d", "M906 252 L938 284 M938 252 L906 284");
        gl.setAttribute("stroke", C.cream);
      }}
    }} else {{
      gBadge.style.display = "none";
    }}
  }} else {{
    gMag.style.display = "none";
  }}

  // Animated arrows (leak red / attack red / shield lime)
  const arr = sc.arrows || {{}};
  const mode = arr.show ? arr.mode : "none";
  const drawP = easeOutCubic(clamp((local - 0.18) / 0.55));
  leakNodes.forEach((n, i) => {{
    n.setAttribute("opacity", mode === "leak_red" ? "1" : "0");
    if (mode === "leak_red") {{
      const off = 420 * (1 - clamp((drawP * 1.3) - i * 0.06));
      n.setAttribute("stroke-dashoffset", off.toFixed(1));
    }}
  }});
  attackNodes.forEach((n, i) => {{
    n.setAttribute("opacity", mode === "attack_red" ? "1" : "0");
    if (mode === "attack_red") {{
      const off = 420 * (1 - clamp((drawP * 1.3) - i * 0.07));
      n.setAttribute("stroke-dashoffset", off.toFixed(1));
    }}
  }});
  shieldNodes.forEach((n, i) => {{
    const show = mode === "shield_lime" || mode === "flow_lime";
    n.setAttribute("opacity", show ? String(drawP * (i === 0 ? 1 : 0.65)) : "0");
    if (show && i === 0) {{
      n.setAttribute("stroke-dashoffset", String(-t * 42));
    }}
  }});
  if (arr.show && arr.label && mode !== "none") {{
    arrowLabelBg.setAttribute("opacity", drawP.toFixed(2));
    arrowLabelTxt.setAttribute("opacity", drawP.toFixed(2));
    arrowLabelTxt.textContent = arr.label;
    arrowLabelTxt.setAttribute("fill", mode.includes("red") ? C.alert_red : C.accent_lime);
  }} else {{
    arrowLabelBg.setAttribute("opacity", "0");
    arrowLabelTxt.setAttribute("opacity", "0");
  }}

  // Ensure layer label badge stays legible and never clips top of viewport
  const heroTitle = document.getElementById("metric-pill");
  if (sc.metric_pill) {{
    heroTitle.style.zIndex = 26;
  }}
  // Bottom summary pill + provenance chip
  bottomPill.textContent = sc.bottom_pill || "";
  bottomPill.style.color = sc.bottom_tone === "alert" ? "#ff7b7b" : (sc.bottom_tone === "safe" ? C.accent_lime : C.cream);
  sourcePill.textContent = `TRACE: ${{sc.cite_label}}`;
}}

function setCoverMode(on) {{
  coverOverlay.classList.toggle("on", !!on);
}}

// Expose deterministic hooks for headless frame capture
window.__TOTAL_DURATION__ = DATA.total_duration;
window.__setTime = setTime;
window.__setCoverMode = setCoverMode;

// Initial render
setTime(0);

// Interactive preview playback when opened manually in a browser
if (navigator.webdriver) {{
  document.body.classList.add("headless");
}} else {{
  let playing = false, raf = 0, last = 0, cur = 0;
  const btn = document.getElementById("btn-play");
  const scrub = document.getElementById("scrub");
  const readout = document.getElementById("time-readout");
  function tick(ts) {{
    if (!playing) return;
    if (!last) last = ts;
    cur = Math.min(DATA.total_duration, cur + (ts - last) / 1000);
    last = ts;
    setTime(cur);
    scrub.value = cur.toFixed(2);
    readout.textContent = `${{cur.toFixed(1)}}s`;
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
  scrub.oninput = () => {{ cur = parseFloat(scrub.value); setTime(cur); readout.textContent = `${{cur.toFixed(1)}}s`; }};
}}
</script>
</body>
</html>
"""

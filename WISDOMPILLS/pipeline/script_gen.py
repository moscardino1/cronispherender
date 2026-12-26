"""Structured @costruttore.spiega-style Tech & AI Reel script + cutaway blueprint generator."""

from __future__ import annotations

import json
import re
from typing import Any

from .llm import call_llm

SYSTEM_PROMPT = """You are the head technical writer and motion-graphics director for a viral Tech & AI Instagram Reels channel modeled on @costruttore.spiega's crisp 2D cutaway explainer format.

Rules:
1. Write punchy, crystal-clear English narration (ELI12 — smart, zero fluff, straight to the hook in sentence 1).
2. Total narration MUST be 110 to 138 words (about 42 to 54 seconds spoken — STRICTLY under 60 seconds). Each scene narration should be 18 to 23 vivid, punchy spoken words explaining the actual engineering mechanism step by step (like @costruttore.spiega).
3. Technical accuracy is critical: NEVER invent fake key sizes, CVEs, or stats. Distinguish clearly between breaking underlying cryptography math vs. stealing keys/draining exchanges.
4. Every single scene MUST include "source_ids" referencing ONLY IDs present in the SOURCES list.
5. Structure the explainer like a persistent physical cutaway machine (explaining brick by brick):
   - Scene 1 (hook): State the core tension or headline immediately.
   - Scene 2 (build): Introduce the system's core architecture / first layer.
   - Scene 3 (mechanism): Zoom inside the critical mechanism (magnifier callout!).
   - Scene 4 (failure): Show the exact leak / weak link / attack vector with red arrows & cross badge!
   - Scene 5 (fix): Show the engineering defense / fix with lime checkmark!
   - Scene 6 (cta): One sharp takeaway + follow question CTA.
6. NEVER copy placeholder/instruction text into JSON values (no "max 28 chars", no placeholder words).
7. Return ONLY valid JSON matching the exact schema requested."""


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

Choose ONE archetype that best fits the topic visually:
- "crypto_vault" (cryptography, bitcoin, blockchain, wallets, keys, signatures, hacks, quantum)
- "neural_stack" (AI, LLMs, GPUs, chips, transformers, agents, training, inference)
- "network_architecture" (cloud, cyberattacks, protocols, APIs, internet, firewalls, breaches)
- "system_cutaway" (general hardware/software architecture, OS, databases, robotics)

Return strictly this JSON object (replace every angle-bracket guide with real topic-specific text):
{{
  "title": "<short uppercase title, up to 6 words>",
  "kicker": "<2 uppercase words>",
  "archetype": "<crypto_vault | neural_stack | network_architecture | system_cutaway>",
  "diagram_title": "<short uppercase label for cutaway>",
  "layers": [
    {{"id": "L1", "label": "<bottom layer name>", "sub": "<tiny tech subtitle>"}},
    {{"id": "L2", "label": "<middle layer name>", "sub": "<tiny tech subtitle>"}},
    {{"id": "L3", "label": "<top layer or core>", "sub": "<tiny tech subtitle>"}}
  ],
  "cover_headline_top": "<3-4 uppercase words>",
  "cover_headline_lime": "<2-3 uppercase words>",
  "cover_sub": "<short uppercase sub-tag>",
  "caption": "<2 short punchy paragraphs + question CTA grounded in the sources>",
  "hashtags": ["#tech", "#ai", "#cybersecurity", "#explained", "#engineering"],
  "scenes": [
    {{
      "id": 1,
      "role": "hook",
      "narration": "<15-24 spoken words starting straight with the hook>",
      "focus_layer": "L3",
      "highlight_keywords": ["<key_word_from_narration>", "<second_key_word>"],
      "metric_pill": "<short stat or spec from topic>",
      "stamp_word": "<1-2 punchy uppercase words>",
      "bottom_pill": "<4-7 word takeaway>",
      "bottom_tone": "alert",
      "magnifier": {{"show": false, "title": "", "code": "", "badge": "none"}},
      "arrows": {{"show": false, "mode": "none", "label": ""}},
      "source_ids": ["S1"]
    }}
  ]
}}

Requirements for the 6 scenes array:
- Exactly 6 scenes with roles in order: "hook", "build", "mechanism", "failure", "fix", "cta".
- "bottom_tone" must be one of: "neutral", "alert", "safe".
- "magnifier.badge" must be one of: "none", "check", "cross".
- "magnifier.code" is a tiny 4-12 char formula or token relevant ONLY to this specific topic.
- "arrows.mode" must be one of: "none", "flow_lime", "leak_red", "attack_red", "shield_lime".
- Show the magnifier in scenes 3, 4, and 5!
- Show "leak_red" or "attack_red" arrows in scene 4, and "shield_lime" or "flow_lime" arrows in scene 5!
- Keep "bottom_pill" concise (4-7 words), "metric_pill" concise (1-3 tokens, e.g. a real number or tech spec), and "stamp_word" 1-2 short uppercase words!
- NEVER copy placeholder strings, and keep TOTAL narration across all 6 scenes UNDER 135 words so the video stays under 55 seconds!
- Cite real source IDs from SOURCES above in EVERY scene."""


def _smart_trim(text: str, max_len: int) -> str:
    """Trim cleanly on a word boundary and compact verbose currency phrases."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    # Compact phrases like "6.3 billion US dollars" -> "$6.3B"
    s = re.sub(r"\$?\s*(\d+(?:\.\d+)?)\s*billion(?:\s+us)?\s+dollars?", r"$\1B", s, flags=re.I)
    s = re.sub(r"\$?\s*(\d+(?:\.\d+)?)\s*million(?:\s+us)?\s+dollars?", r"$\1M", s, flags=re.I)
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rsplit(" ", 1)[0].strip()
    return cut if len(cut) >= max_len // 2 else s[:max_len].strip()


def _sanitize_plan(plan: dict[str, Any], valid_source_ids: set[str], topic: str) -> tuple[dict[str, Any], dict[str, Any]]:
    audit: dict[str, Any] = {
        "total_scenes": 0,
        "cited_scenes": 0,
        "valid_ids_used": [],
        "invalid_ids_removed": [],
        "uncited_scenes": [],
    }
    valid_used: set[str] = set()
    invalid_removed: set[str] = set()

    scenes = plan.get("scenes") or []
    if not isinstance(scenes, list) or len(scenes) == 0:
        raise ValueError("LLM returned no scenes.")

    allowed_archetypes = {"crypto_vault", "neural_stack", "network_architecture", "system_cutaway"}
    if plan.get("archetype") not in allowed_archetypes:
        plan["archetype"] = "system_cutaway"

    layers = plan.get("layers") or []
    if not isinstance(layers, list) or len(layers) < 3:
        plan["layers"] = [
            {"id": "L1", "label": "FOUNDATION", "sub": "BASE PROTOCOL"},
            {"id": "L2", "label": "ENGINE LAYER", "sub": "CORE LOGIC"},
            {"id": "L3", "label": "EXPOSED EDGE", "sub": "ATTACK SURFACE"},
        ]
    else:
        for i, lyr in enumerate(layers[:3], 1):
            lyr["id"] = f"L{i}"
            lyr["label"] = _smart_trim(lyr.get("label", f"LAYER {i}"), 20).upper()
            lyr["sub"] = _smart_trim(lyr.get("sub", ""), 24).upper()
        plan["layers"] = layers[:3]

    allowed_roles = ["hook", "build", "mechanism", "failure", "fix", "cta"]
    for i, sc in enumerate(scenes):
        sc["id"] = i + 1
        if sc.get("role") not in allowed_roles:
            sc["role"] = allowed_roles[min(i, len(allowed_roles) - 1)]
        if sc.get("focus_layer") not in {"L1", "L2", "L3"}:
            sc["focus_layer"] = ["L3", "L1", "L2", "L3", "L2", "L3"][min(i, 5)]
        if sc.get("bottom_tone") not in {"neutral", "alert", "safe"}:
            sc["bottom_tone"] = "alert" if sc["role"] in {"hook", "failure"} else ("safe" if sc["role"] in {"fix", "cta"} else "neutral")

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
            "show": bool(mag.get("show", sc["role"] in {"mechanism", "failure", "fix"})),
            "title": str(mag.get("title", ""))[:18].upper(),
            "code": str(mag.get("code", ""))[:18],
            "badge": mag.get("badge") if mag.get("badge") in {"none", "check", "cross"} else "none",
        }

        arr = sc.get("arrows") if isinstance(sc.get("arrows"), dict) else {}
        mode = arr.get("mode", "none")
        if mode not in {"none", "flow_lime", "leak_red", "attack_red", "shield_lime"}:
            mode = "leak_red" if sc["role"] == "failure" else ("shield_lime" if sc["role"] == "fix" else "none")
        sc["arrows"] = {
            "show": bool(arr.get("show", mode != "none")),
            "mode": mode,
            "label": str(arr.get("label", ""))[:22].upper(),
        }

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
        # Do NOT invent fake citations; leave empty if none valid so trace report flags it!
        sc["source_ids"] = clean_ids
        if clean_ids:
            audit["cited_scenes"] += 1
        else:
            audit["uncited_scenes"].append(sc["id"])

    audit["total_scenes"] = len(scenes)
    audit["valid_ids_used"] = sorted(valid_used)
    audit["invalid_ids_removed"] = sorted(invalid_removed)

    plan["title"] = _smart_trim(plan.get("title") or topic, 48).upper()
    plan["kicker"] = _smart_trim(plan.get("kicker") or "THE BREAKDOWN", 20).upper()
    plan["diagram_title"] = _smart_trim(plan.get("diagram_title") or "SYSTEM CUTAWAY", 26).upper()
    plan["cover_headline_top"] = _smart_trim(re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan.get("cover_headline_top") or plan["title"]), flags=re.I), 32).upper()
    plan["cover_headline_lime"] = _smart_trim(re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan.get("cover_headline_lime") or "HOW IT BREAKS"), flags=re.I), 32).upper()
    plan["cover_sub"] = _smart_trim(re.sub(r"^max\s+\d+\s+chars\s*:\s*", "", str(plan.get("cover_sub") or topic.upper()), flags=re.I), 36).upper()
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
            extra = "\n\nIMPORTANT: Return STRICT valid JSON only. Keep TOTAL narration UNDER 135 words (max 22 words per scene)."
        elif attempt == 2:
            extra = "\n\nCRITICAL: Previous output was too long or invalid. Write 16-20 words per scene ONLY. Strict JSON."
        res = call_llm(
            prompt=prompt + extra,
            system_prompt=SYSTEM_PROMPT,
            provider=provider,
            model=model,
            ollama_url=ollama_url,
            temperature=0.3 if attempt == 0 else 0.15,
        )
        llm_res = res
        try:
            cand = json.loads(res["clean_json_text"])
            scenes = cand.get("scenes") or []
            wc = sum(len(str(sc.get("narration", "")).split()) for sc in scenes)
            parsed = cand
            if 50 <= wc <= 150 or attempt == 2:
                break
        except Exception as exc:
            last_err = exc
    else:
        raise RuntimeError(f"Failed to parse valid JSON from {provider}: {last_err}")

    plan, audit = _sanitize_plan(parsed, valid_ids, topic)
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

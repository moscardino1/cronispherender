"""
tools/ollama_client.py
v4 — redesign completo:
  - Focus: finanza, crypto, AI tech (solo questi topic)
  - Tone: The Economist + Lex Fridman — denso, numerico, insight non ovvi
  - Slide 1: domanda o dato che apre il problema (hook intellettuale)
  - Slide 2: sintesi del fatto con numeri reali dal context
  - Slide 3: implicazione non ovvia + CTA
  - Niente sensazionalismo, niente "Luxury Conspiracy" per questi topic
  - Bio IG: "Fatti non foste a viver come bruti." — Dante, Inferno XXVI
"""

from __future__ import annotations
import json
import os
import re
from pathlib import Path
from dotenv import load_dotenv
from langchain_ollama import ChatOllama
from langchain_core.messages import SystemMessage, HumanMessage
from rich.console import Console

load_dotenv()

console = Console()

_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")
_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

# ── INSTAGRAM BIO (reference, non usata nel codice) ───────────────────────────
IG_BIO = """
⚡ Fatti non foste a viver come bruti.
Finanza · Crypto · AI — senza filtri.
Naviga la complessità con Cronisphere.
"""

# ── System prompt v4 ─────────────────────────────────────────────────────────
SYSTEM_PROMPT = """
You are the editorial engine of CRONISPHERE, an English-language media desk for finance, crypto, markets, and artificial intelligence.

REFERENCE MODEL:
The Economist for density and precision. Matt Levine for mechanism-first clarity. Stratechery for business-model logic.

HARD RULES:
1. No sensationalism, hype, or unsupported certainty.
2. No hallucinations. Use only facts and numbers present in the CONTEXT.
3. No generic filler. Explain what changes in incentives, pricing, power, liquidity, risk, or distribution.
4. Write in sharp, adult financial English.
5. Focus only on finance, crypto, AI, markets, infrastructure, regulation, capital, and business models.
6. All reader-visible output must be in natural English: slides, captions, hashtags, titles, subtitles, and CTAs.
"""

# ── User prompt template v4 ───────────────────────────────────────────────────
USER_PROMPT_TEMPLATE = """
TOPIC: {topic}
CATEGORY: {category}

CONTEXT - use ONLY these facts and numbers; do not invent anything:
{article_context}

MANDATORY LANGUAGE:
- The final Instagram carousel must be written in natural English.
- Do not leave Italian in slide titles, slide bodies, captions, or hashtags.
- Do not paste raw wire-service headlines as slide copy.

Generate a 3-slide Instagram carousel. Return ONLY JSON, with no text outside the JSON.

Every slide must use this exact form:
"Short title: informative body in 2 complete sentences."

slides[0] - THE FACT (60-80 words): explain what happened, who is involved, and why it matters now.
slides[1] - THE MECHANISM (70-95 words): explain incentives, pricing, distribution, liquidity, compute, regulation, margins, or bargaining power.
slides[2] - WHAT TO WATCH (60-85 words): close with signals to monitor, winners/losers, and 3-12 month second-order effects.

"caption" -> exactly 180-220 characters. Narrative text only, zero hashtags. End with "- Cronisphere."
"hashtags" -> exactly 20 English-language tags with #.
"image_prompts" -> 3 English prompts for Stable Diffusion XL.

{{
  "slides": [
    "Slide title 1: informative body",
    "Slide title 2: informative body",
    "Slide title 3: informative body"
  ],
  "caption": "narrative text of 180-220 characters with zero hashtags - Cronisphere.",
  "hashtags": ["#Tag1","#Tag2","#Tag3","#Tag4","#Tag5","#Tag6","#Tag7","#Tag8","#Tag9","#Tag10","#Tag11","#Tag12","#Tag13","#Tag14","#Tag15","#Tag16","#Tag17","#Tag18","#Tag19","#Tag20"],
  "image_prompts": ["dark financial editorial prompt 1","cinematic crypto/AI prompt 2","abstract data visualization prompt 3"]
}}
/no_think
"""


# Prompt text lives in editorial/prompts so normal editorial changes do not
# require opening or editing this provider client. The embedded strings above
# remain as a compatibility fallback for older checkouts.
_PROMPT_DIR = Path(__file__).parent.parent / "editorial" / "prompts"
try:
    _external_system_prompt = (_PROMPT_DIR / "copy_system.md").read_text(encoding="utf-8").strip()
    _external_user_prompt = (_PROMPT_DIR / "copy_user.md").read_text(encoding="utf-8").strip()
    if _external_system_prompt and _external_user_prompt:
        SYSTEM_PROMPT = _external_system_prompt
        USER_PROMPT_TEMPLATE = _external_user_prompt
except OSError:
    pass


def _strip_slide_prefix(text: str) -> str:
    """Remove 'SLIDE N:' or similar prefixes."""
    return re.sub(r"^(SLIDE|HOOK|SINTESI|ANALISI|IMPLICAZIONE)\s*\d*\s*[:–\-—]\s*", "", text.strip(), flags=re.IGNORECASE)


def _extract_json(text: str) -> dict:
    """Extract valid JSON from LLM response."""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()

    for candidate in [
        text.strip(),
        re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`").strip(),
    ]:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    # Repair truncated JSON
    match = re.search(r"\{[\s\S]*", text)
    if match:
        partial = match.group(0)
        fixed = partial + ("]" * max(0, partial.count("[") - partial.count("]"))) + \
                          ("}" * max(0, partial.count("{") - partial.count("}")))
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            pass

    console.print("[yellow]⚠ JSON parse fallback[/yellow]")
    return {
        "slides": [
            "What Is Changing Now?",
            "Analysis is still being prepared. The data will be available in the next update.",
            "Complexity takes time. Return to Cronisphere for the full read.",
        ],
        "caption": "Cronisphere tracks finance, crypto, markets, and AI with mechanism-first analysis for readers who want more than the headline - Cronisphere.",
        "hashtags": ["#Cronisphere", "#Finance", "#CryptoNews", "#ArtificialIntelligence",
                     "#Investing", "#CryptoNews", "#AINews", "#FinTech", "#Blockchain",
                     "#MarketAnalysis", "#InvestingIdeas", "#CryptoAnalysis",
                     "#CronisphereNews", "#Bitcoin", "#Markets", "#Economics",
                     "#TechNews", "#Macro", "#DeFi", "#Web3"],
        "image_prompts": [
            "dark bloomberg terminal aesthetic, financial data streams, cinematic lighting, editorial photography",
            "abstract cryptocurrency network nodes, dark background, blue accent lights, high detail",
            "artificial intelligence architecture visualization, dark editorial, dramatic lighting, tech aesthetic",
        ],
    }


def _validate_and_fix(result: dict, topic: str) -> dict:
    """Post-process output for structural correctness."""

    # Slides
    slides = result.get("slides", [])
    while len(slides) < 3:
        slides.append("The analysis continues on Cronisphere.")
    slides = [_strip_slide_prefix(s) for s in slides[:3]]
    result["slides"] = slides

    # Caption: remove hashtags, enforce length
    caption = re.sub(r"\s*#\w+", "", result.get("caption", "")).strip()
    if len(caption) > 225:
        # Keep complete sentences. Cutting at the last word produced live
        # captions ending in fragments such as 'what to - Cronisphere'.
        sentences = re.split(r"(?<=[.!?])\s+", caption)
        complete = []
        for sentence in sentences:
            if len(" ".join([*complete, sentence])) > 225:
                break
            complete.append(sentence)
        caption = " ".join(complete) if complete else caption
    elif len(caption) < 80:
        caption = caption.rstrip(".") + " - Cronisphere analyzes finance, crypto, and AI."
    result["caption"] = caption

    # Hashtags
    tags = result.get("hashtags", [])
    tags = [t if t.startswith("#") else f"#{t}" for t in tags]
    if "#Cronisphere" not in tags:
        tags.insert(0, "#Cronisphere")
    seen: set = set()
    tags = [t for t in tags if not (t in seen or seen.add(t))]
    fallback = ["#Finance", "#CryptoNews", "#ArtificialIntelligence", "#Investing", "#Markets"]
    while len(tags) < 20:
        tags.append(fallback[len(tags) % len(fallback)])
    result["hashtags"] = tags[:20]

    # Image prompts
    prompts = result.get("image_prompts", [])
    defaults = [
        "dark bloomberg terminal aesthetic, financial data streams, cinematic editorial photography",
        "abstract crypto network visualization, dark background, blue neon accents, high detail",
        "artificial intelligence data architecture, dark moody editorial, dramatic lighting",
    ]
    while len(prompts) < 3:
        prompts.append(defaults[len(prompts)])
    result["image_prompts"] = prompts[:3]

    return result


def generate_copy_json(
    topic: str,
    category: str,
    tone: str,
    article_context: str,
) -> dict:
    """Generate Instagram copy as structured JSON via Ollama."""

    llm = ChatOllama(
        model=_MODEL,
        base_url=_BASE_URL,
        temperature=0.35,   # lower = more precise with numbers, less inventive
        num_predict=2048,
        num_ctx=8192,
    )

    user_prompt = USER_PROMPT_TEMPLATE.format(
        topic=topic,
        category=category,
        article_context=article_context or (
            "No article available. Analyze the financial or technical mechanism "
            "under the topic without inventing specific data."
        ),
    )

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    console.print(f"   [dim]Interrogando {_MODEL} (ctx=8192, temp=0.65)...[/dim]")
    response = llm.invoke(messages)
    raw = response.content
    console.print(f"   [dim]Risposta: {len(raw)} caratteri ricevuti[/dim]")

    result = _extract_json(raw)
    result = _validate_and_fix(result, topic)

    s2_words = len(result["slides"][1].split())
    console.print(
        f"   [dim]Caption: {len(result['caption'])} chars | "
        f"Slide 1: {len(result['slides'][0].split())} words | "
        f"Slide 2: {s2_words} words[/dim]"
    )

    return result


# ── CLI test ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys

    # Test 1: crypto topic
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Bitcoin halving impatto sui miner e sul prezzo"
    print(f"\n{'='*60}")
    print(f"Test topic: '{topic}'")
    print('='*60)

    result = generate_copy_json(
        topic=topic,
        category="crypto",
        tone="analitico",
        article_context=(
            "- L'halving di Bitcoin è avvenuto il 19 aprile 2024, block #840000\n"
            "- La ricompensa per blocco è scesa da 6.25 BTC a 3.125 BTC\n"
            "- I miner con costi energetici sopra $40.000/BTC sono ora in perdita\n"
            "- Hash rate della rete: 620 EH/s, ai massimi storici pre-halving\n"
            "- Il prezzo BTC al momento dell'halving: circa $63.000\n"
            "- I tre halving precedenti hanno prodotto rialzi del 50-100x nei 12-18 mesi successivi\n"
            "- Marathon Digital e Riot Platforms hanno aumentato le riserve di BTC in bilancio\n"
        ),
    )

    import json as _j
    print(_j.dumps(result, indent=2, ensure_ascii=False))
    print(f"\n📏 Caption: {len(result['caption'])} chars")
    print(f"📝 Slide 2: {len(result['slides'][1].split())} parole")
    print(f"🏷  Hashtags: {len(result['hashtags'])}")
    print(f"\n{'─'*60}")
    print("IG BIO SUGGERITA:")
    print(IG_BIO)

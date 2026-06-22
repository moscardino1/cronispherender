"""
Node 3 — generate_copy
Sends context to Ollama llama3.1:8b and receives structured Italian copy:
  - 3 slide texts
  - Instagram caption
  - 20 hashtags
  - 3 SDXL image prompts
"""

from __future__ import annotations
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from agent.state import AgentState
from tools.ollama_client import generate_copy_json
from rich.console import Console
from rich.panel import Panel

console = Console()

EDITORIAL_FORMATS = {
    "market_open": (
        "FORMAT: MARKET OPEN. Apri con il movimento o la decisione che cambia la giornata. "
        "Slide 2: cosa è successo e quale meccanismo muove prezzi/liquidità. "
        "Slide 3: watchlist concreta per le prossime 24 ore. Ritmo rapido, numerico, operativo."
    ),
    "ai_brief": (
        "FORMAT: AI LUNCH BRIEF. Spiega una sola svolta di prodotto, business o talento. "
        "Hook chiarissimo; poi modello economico e vantaggio competitivo; chiudi con chi guadagna "
        "e chi perde. Niente panoramiche generiche sul settore AI."
    ),
    "tech_signal": (
        "FORMAT: TECH SIGNAL. Seleziona una novità concreta di prodotto, modello, chip, robotica "
        "o infrastruttura. Slide 1: cosa è cambiato. Slide 2: come funziona e perché è diverso. "
        "Slide 3: quale mercato o comportamento modifica nei prossimi 6-12 mesi. Tono netto e accessibile."
    ),
    "power_shift": (
        "FORMAT: CAPITAL & POWER. Trova l'angolo meno ovvio e leggermente contrarian. "
        "Slide 2: segui capitale, incentivi e potere negoziale. Slide 3: vincitori, perdenti "
        "e conseguenza di secondo ordine. Evita il semplice recap di mercato."
    ),
    "night_dossier": (
        "FORMAT: NIGHT DOSSIER. Tono calmo, autorevole e più profondo. "
        "Parti da un fatto preciso, poi collega tecnologia, capitale e strategia. "
        "Chiudi con una tesi memorabile, non con una CTA promozionale."
    ),
}


def generate_copy(state: AgentState) -> dict:
    """
    LangGraph node — generate_copy.
    Uses Ollama to generate all Italian copy + SDXL prompts.
    """
    console.print(f"\n[bold cyan]✍️  GENERATE_COPY[/bold cyan] — Ollama sta scrivendo...")

    topic = state["topic"]
    category = state["category"]
    tone = state["tone"]
    articles = state["articles"]
    openrouter_on = state.get("openrouter_on", False)

    # Build article summaries for context
    today = datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "Europe/Rome")))
    article_context = "\n".join(
        f"- [{art.get('source','?')}] pubblicato {art.get('published') or 'data non disponibile'} "
        f"| {art['title']}: {art.get('snippet','')}"
        for art in articles[:5]
    )
    article_context = (
        f"DATA CORRENTE: {today.strftime('%d %B %Y')} ({today.year}).\n"
        "REGOLE TEMPORALI: tratta come attuali solo eventi supportati dalle fonti recenti qui sotto. "
        f"Non presentare il 2024 o anni precedenti come presente: oggi siamo nel {today.year}. "
        "Puoi citare anni precedenti quando servono come contesto storico, indicando chiaramente "
        "che si tratta del passato (per esempio: 'nel 2008, durante la crisi').\n\n"
        f"{article_context}"
    )
    editorial_format = os.getenv("CRONISPHERE_EDITORIAL_FORMAT", "")
    if editorial_format in EDITORIAL_FORMATS:
        article_context += f"\n\nDIREZIONE EDITORIALE OBBLIGATORIA:\n{EDITORIAL_FORMATS[editorial_format]}"
        console.print(f"   [dim]Formato editoriale: {editorial_format}[/dim]")

    # --- Universal Fallback (Smart Redirect) ---
    result = None
    
    if openrouter_on:
        from tools.openrouter_client import generate_copy_openrouter
        result = generate_copy_openrouter(
            topic=topic,
            category=category,
            tone=tone,
            article_context=article_context,
        )
        # Check if we got a real result or a fallback 'service unavailable' slide
        if not result.get("slides") or "Errore" in result["slides"][0]:
            if os.environ.get("RENDER") == "true":
                raise RuntimeError("OpenRouter non disponibile su Render")
            console.print("[yellow]⚠ OpenRouter non disponibile. Reindirizzamento automatico su Ollama...[/yellow]")
            result = generate_copy_json(topic=topic, category=category, tone=tone, article_context=article_context)
    else:
        try:
            result = generate_copy_json(
                topic=topic,
                category=category,
                tone=tone,
                article_context=article_context,
            )
        except Exception as e:
            console.print(f"[yellow]⚠ Ollama Error: {e}. Reindirizzamento automatico su OpenRouter...[/yellow]")
            from tools.openrouter_client import generate_copy_openrouter
            result = generate_copy_openrouter(topic=topic, category=category, tone=tone, article_context=article_context)

    # Final validation fallback
    if not result:
        result = {"slides": ["Analisi in corso", "Approfondimento tecnico", "Cronisphere."], "caption": "", "hashtags": [], "image_prompts": []}

    slides = result.get("slides", ["", "", ""])
    caption = result.get("caption", "")
    hashtags = result.get("hashtags", [])
    image_prompts = result.get("image_prompts", [])

    # Normalize slides (handle cases where LLM returns dicts instead of strings)
    normalized_slides = []
    for s in slides:
        if isinstance(s, dict):
            val = next(iter(s.values())) if s else ""
            normalized_slides.append(str(val))
        else:
            normalized_slides.append(str(s))
    # Normalize image_prompts similarly
    normalized_prompts = []
    for p in image_prompts:
        if isinstance(p, dict):
            val = next(iter(p.values())) if p else ""
            normalized_prompts.append(str(val))
        else:
            normalized_prompts.append(str(p))

    # Ensure lengths and types are exact
    slides = [
        _normalize_brand_name(text)
        for text in (normalized_slides + ["Punto di vista editoriale in arrivo...", "Analisi in corso...", "Continua a seguirci."])[:3]
    ]
    caption = _normalize_brand_name(str(caption))
    hashtags = [
        _normalize_brand_name(str(tag))
        for tag in (hashtags + ["#cronisphere"] * 20)[:20]
    ]
    image_prompts = (normalized_prompts + ["editorial photography, cinematic lighting"] * 3)[:3]

    # Display
    for i, slide in enumerate(slides, 1):
        console.print(Panel(slide, title=f"[cyan]Slide {i}[/cyan]", border_style="dim"))

    console.print(f"\n[bold]Caption:[/bold] {caption[:100]}...")
    console.print(f"[dim]Hashtag: {' '.join(hashtags[:5])} ...[/dim]")
    console.print(f"[dim]SDXL prompts generati: {len(image_prompts)}[/dim]")

    return {
        "slides": slides,
        "caption": caption,
        "hashtags": hashtags,
        "image_prompts": image_prompts,
    }


def _normalize_brand_name(text: str) -> str:
    return re.sub(r"cronosphere", "Cronisphere", text, flags=re.IGNORECASE)

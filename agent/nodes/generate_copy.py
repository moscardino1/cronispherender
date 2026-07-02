"""
Node 3 — generate_copy
Sends context to Ollama llama3.1:8b and receives structured Italian copy:
  - 3-5 slide texts
  - Instagram caption
  - 20 hashtags
  - 3-5 SDXL image prompts
"""

from __future__ import annotations
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from agent.state import AgentState
from tools.copy_polish import normalize_brand_name, polish_social_text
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

HIPSTER_STYLES = {"hipster_tabloid", "hipster_field_report"}
MAX_HIPSTER_SLIDES = 5
CONTINUATION_PREFIX = "CONTINUATION"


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

    if _is_generic_copy(normalized_slides, caption):
        source_title = _source_title_from_topic(topic)
        normalized_slides = _fallback_slides_from_source(source_title, category)
        caption = (
            f"{source_title}. Il punto non e il titolo: e cosa cambia per capitale, "
            "tecnologia e potere negoziale nelle prossime settimane"
        )
        if not normalized_prompts:
            normalized_prompts = [f"editorial news photo about {source_title}"]

    # Ensure lengths and types. Hipster layouts may expand dense copy into
    # two extra carousel slides so the typography keeps its shape.
    base_slides = [
        polish_social_text(text, strip_final_period=True)
        for text in (normalized_slides + ["Punto di vista editoriale in arrivo...", "Analisi in corso...", "Continua a seguirci."])[:3]
    ]
    caption = polish_social_text(str(caption), strip_final_period=True)
    hashtags = [
        normalize_brand_name(str(tag))
        for tag in (hashtags + ["#cronisphere"] * 20)[:20]
    ]
    base_prompts = (normalized_prompts + ["editorial photography, cinematic lighting"] * 3)[:3]
    if os.getenv("CRONISPHERE_VISUAL_STYLE", "") in HIPSTER_STYLES:
        slides, image_prompts = _expand_hipster_carousel(base_slides, base_prompts)
    else:
        slides, image_prompts = base_slides, base_prompts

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


def _expand_hipster_carousel(slides: list[str], prompts: list[str]) -> tuple[list[str], list[str]]:
    expanded_slides: list[str] = []
    expanded_prompts: list[str] = []
    fallback_prompt = prompts[-1] if prompts else "editorial photography, cinematic lighting"
    visual_style = os.getenv("CRONISPHERE_VISUAL_STYLE", "")

    for index, slide in enumerate(slides):
        prompt = prompts[index] if index < len(prompts) else fallback_prompt
        pieces = _split_dense_slide(slide, visual_style=visual_style)
        for piece in pieces:
            if len(expanded_slides) >= MAX_HIPSTER_SLIDES:
                break
            expanded_slides.append(piece)
            expanded_prompts.append(prompt)
        if len(expanded_slides) >= MAX_HIPSTER_SLIDES:
            break

    return expanded_slides[:MAX_HIPSTER_SLIDES], expanded_prompts[:MAX_HIPSTER_SLIDES]


def _split_dense_slide(slide: str, visual_style: str = "") -> list[str]:
    title, body = _split_title_body(slide)
    body_words = body.split()
    title_words = title.split()
    total_words = len(title_words) + len(body_words)
    total_limit = 30 if visual_style == "hipster_field_report" else 32
    body_limit = 18 if visual_style == "hipster_field_report" else 20
    chunk_size = 18 if visual_style == "hipster_field_report" else 20
    if total_words <= total_limit or len(body_words) <= body_limit:
        return [slide]

    chunks = _chunk_words(body_words, chunk_size)
    pieces = []
    for idx, chunk in enumerate(chunks[:3]):
        text = " ".join(chunk).strip()
        if idx == 0:
            pieces.append(f"{title}: {text}" if text else title)
        elif text:
            pieces.append(f"{CONTINUATION_PREFIX}: {text}")
    return pieces or [slide]


def _split_title_body(slide: str) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", slide).strip()
    if ":" in text and text.find(":") < 80:
        title, body = text.split(":", 1)
        return title.strip(), body.strip()
    parts = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    if len(parts) > 1:
        return parts[0].strip(), parts[1].strip()
    words = text.split()
    return " ".join(words[:8]).strip(), " ".join(words[8:]).strip()


def _chunk_words(words: list[str], chunk_size: int) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    for word in words:
        current.append(word)
        sentence_end = bool(re.search(r"[.!?]$", word))
        if len(current) >= chunk_size and sentence_end:
            chunks.append(current)
            current = []
        elif len(current) >= chunk_size + 8:
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


def _is_generic_copy(slides: list[str], caption: str) -> bool:
    text = " ".join([*slides, caption]).lower()
    generic_phrases = (
        "cronisphere analizza finanza, crypto e ai",
        "punto di vista editoriale in arrivo",
        "analisi in corso",
        "approfondimento tecnico",
        "continua a seguirci",
    )
    return any(phrase in text for phrase in generic_phrases)


def _source_title_from_topic(topic: str) -> str:
    cleaned = re.sub(r"^(finanza|intelligenza artificiale|ai|tech),?\s*notizia del giorno:\s*", "", topic, flags=re.IGNORECASE)
    cleaned = cleaned.strip(" .")
    return cleaned or topic.strip() or "La notizia del giorno"


def _fallback_slides_from_source(source_title: str, category: str) -> list[str]:
    lower_category = category.lower()
    if "fin" in lower_category:
        return [
            f"Il segnale: {source_title}",
            "La domanda vera: chi cambia prezzo, credito o potere negoziale dopo questa mossa?",
            "Cosa guardare: reazione dei mercati, guidance degli operatori e secondo effetto sul capitale",
        ]
    return [
        f"Il segnale AI: {source_title}",
        "La domanda vera: non solo modello o prodotto, ma distribuzione, accesso e potere dei clienti",
        "Cosa guardare: chi integra per primo, chi paga meno compute e chi perde vantaggio",
    ]

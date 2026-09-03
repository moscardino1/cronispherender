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
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from tools.copy_polish import normalize_brand_name, polish_social_text
from tools.editorial_config import editorial_prompt, title_rules_for
from tools.ollama_client import generate_copy_json
from tools.title_quality import safe_title, terminal_fragment_error, title_quality_error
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
    "daily_editorial": (
        "FORMAT: DAILY EDITORIAL. Non scegliere una nuova news: lavora sulla MEMORIA EDITORIALE "
        "dei post pubblicati oggi. Scrivi come un breve editoriale italiano: asciutto, colto, "
        "un po' novecentesco, con ombre di Montale, Ungaretti, Svevo e D'Annunzio, ma senza "
        "imitare frasi o stilemi riconoscibili. Deve restare informativo: finanza e AI come "
        "segnali di capitale, potere, lavoro, infrastruttura e desiderio. Slide 1: la tesi "
        "della giornata. Slide 2: il meccanismo comune tra le storie. Slide 3: cosa Cronisphere "
        "ha imparato oggi e quale domanda resta aperta. Evita 'notizia 1/2/3', evita CTA, "
        "evita prosa fumosa: ogni slide deve avere fatti e interpretazione. Ogni slide deve avere "
        "un titolo breve e un corpo autonomo: non ripetere il titolo nel corpo, non duplicare la "
        "stessa espressione due volte, non lasciare nomi o frasi tagliate a metà."
    ),
}

EDITORIAL_LAYOUT_STYLES = {
    "hipster_tabloid",
    "hipster_field_report",
    "news_cut",
    "dossier",
    "signal",
    "clean_editorial",
    "studio_magazine",
}


class GeneratedPostCopy(BaseModel):
    model_config = ConfigDict(extra="allow")

    slides: list[str] = Field(default_factory=list)
    caption: str = ""
    hashtags: list[str] = Field(default_factory=list)
    image_prompts: list[str] = Field(default_factory=list)

    @field_validator("slides", "hashtags", "image_prompts", mode="before")
    @classmethod
    def _coerce_text_list(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            value = [value]
        result: list[str] = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, dict):
                item = next(iter(item.values())) if item else ""
            result.append(str(item))
        return result

    @field_validator("caption", mode="before")
    @classmethod
    def _coerce_caption(cls, value: object) -> str:
        return "" if value is None else str(value)


class CleanCoverDeck(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = ""
    subtitle: str = ""
    title_fallback: str = "Segnali da guardare"
    subtitle_fallback: str = ""
    source_title: str = ""

    @field_validator("title", "subtitle", mode="before")
    @classmethod
    def _coerce_text(cls, value: object) -> str:
        return re.sub(r"\s+", " ", "" if value is None else str(value)).strip()

    @field_validator("subtitle")
    @classmethod
    def _cap_subtitle(cls, value: str) -> str:
        text = re.sub(r"\s+", " ", value).strip(" .,:;")
        if not text:
            return ""
        first_sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0].strip(" .,:;")
        if first_sentence:
            text = first_sentence
        if text and not re.search(r"[.!?]$", text):
            text += "."
        return text

    @model_validator(mode="after")
    def _repair_language_and_fragments(self) -> "CleanCoverDeck":
        title = re.sub(r"\s+", " ", self.title).strip(" .,:;")
        fallback_title = re.sub(r"\s+", " ", self.title_fallback).strip(" .,:;") or "Segnali da guardare"
        if title_quality_error(title):
            title = fallback_title
        if title_quality_error(title):
            title = "Segnali da guardare"

        subtitle = _cover_subtitle_sentence(
            self.subtitle,
            fallback=self.subtitle_fallback or _cover_subtitle_fallback("AI", self.source_title),
            source_title=self.source_title,
            max_words=16,
        )
        self.title = title
        self.subtitle = subtitle
        return self

    def as_slide(self) -> str:
        return f"{self.title}: {self.subtitle}" if self.subtitle else self.title


class CleanEditorialBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    body: str = ""

    @field_validator("body", mode="before")
    @classmethod
    def _coerce_text(cls, value: object) -> str:
        return re.sub(r"\s+", " ", "" if value is None else str(value)).strip()

    @field_validator("body")
    @classmethod
    def _normalize_body(cls, value: str) -> str:
        return _clean_body_line(value, 98)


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
    editorial_context = str(state.get("editorial_context") or "").strip()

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
        "REGOLE LINGUA: le fonti sotto possono essere in inglese, ma slide e caption finali devono "
        "essere scritte in italiano naturale da redazione italiana. Non copiare frasi, titoli o "
        "costruzioni inglesi nel corpo del post. I titoli delle slide e il sottotitolo della cover "
        "devono essere in italiano: non usare mai headline Reuters/Bloomberg/FT in inglese come "
        "titolo. Traduci e rielabora tutto, mantenendo solo brand, "
        "ticker e termini tecnici internazionali come AI, LLM, chip, cloud, IPO, guidance, spread.\n\n"
        f"{article_context}"
    )
    editorial_format = os.getenv("CRONISPHERE_EDITORIAL_FORMAT", "")
    visual_style = os.getenv("CRONISPHERE_VISUAL_STYLE", "")
    scheduled_slot = os.getenv("CRONISPHERE_SCHEDULED_SLOT", "")
    title_rules = title_rules_for(scheduled_slot, editorial_format, visual_style)
    editorial_direction = editorial_prompt(editorial_format) or EDITORIAL_FORMATS.get(editorial_format, "")
    if editorial_direction:
        article_context += f"\n\nDIREZIONE EDITORIALE OBBLIGATORIA:\n{editorial_direction}"
        console.print(f"   [dim]Formato editoriale: {editorial_format}[/dim]")
    if editorial_context:
        article_context += (
            "\n\nSISTEMA OPERATIVO EDITORIALE OBBLIGATORIO:\n"
            f"{editorial_context}\n"
            "Vincolo finale: il copy deve usare il dossier come base fattuale unica. "
            "Non aggiungere nomi, numeri, causalita o conseguenze non presenti nelle fonti o nel dossier."
        )
        console.print("   [dim]Editorial OS: dossier/scoring attivi[/dim]")
    try:
        recent_titles = json.loads(os.getenv("CRONISPHERE_RECENT_TITLES_JSON", "[]"))
    except json.JSONDecodeError:
        recent_titles = []
    if isinstance(recent_titles, list):
        recent_titles = [str(title).strip() for title in recent_titles if str(title).strip()]
    if recent_titles:
        article_context += (
            "\n\nTITOLI GIA USATI DI RECENTE — NON RIPETERE:\n"
            + "\n".join(f"- {title}" for title in recent_titles[:20])
            + "\nI tre titoli nuovi devono avere formulazione, verbo e angolo distinti da questo elenco."
        )
        console.print("   [dim]Anti-ripetizione titoli: attiva[/dim]")
    article_context += (
        "\n\nREGOLE TITOLI OBBLIGATORIE:\n"
        "Ogni slide deve usare la forma 'Titolo: corpo'. "
        f"Titolo: minimo {title_rules['min_words']} parole e {title_rules['min_chars']} caratteri; "
        f"massimo {title_rules['max_words']} parole e {title_rules['max_chars']} caratteri. "
        "Non usare titoli generici come 'Il fatto', 'Il meccanismo' o 'Cosa guardare' se puoi "
        "scrivere un titolo piu specifico. Il corpo deve rimanere dopo i due punti. "
        "Slide 2 e 3 devono avere almeno 35 parole ciascuna: niente slide vuote, niente due righe sole."
    )
    if visual_style in {"clean_editorial", "studio_magazine"}:
        article_context += (
            "\nREGOLE COVER FOTOGRAFICA: la slide 1 e una cover fotografica. "
            "Il corpo dopo i due punti deve essere un sottotitolo netto da 8-16 parole, "
            "non un paragrafo. Meglio una frase grande e leggibile che tre concetti compressi. "
            "Non troncare mai il sottotitolo: non deve finire con 'di', 'del', 'con', 'per', "
            "'mentre' o altri articoli/preposizioni. Se serve accorciare, riscrivi la frase. "
            "Non citare Reuters, Bloomberg, FT o altre fonti nel sottotitolo della cover: la fonte va nel footer."
        )
    if visual_style == "studio_magazine":
        article_context += (
            "\nREGOLE STUDIO MAGAZINE: pensa a una cover da rivista, con headline breve e "
            "sottotitolo corto. Slide 2 e 3 devono essere blocchi editoriali autonomi: titolo breve, "
            "poi corpo completo, senza ripetere la prima frase del corpo dentro il titolo."
        )
    editorial_memory = os.getenv("CRONISPHERE_EDITORIAL_MEMORY_JSON", "").strip()
    if editorial_memory:
        article_context += (
            "\n\nMEMORIA EDITORIALE OBBLIGATORIA:\n"
            "Usa questi appunti come fonte primaria dell'editoriale. Non inventare post non presenti.\n"
            f"{editorial_memory}"
        )
        console.print("   [dim]Memoria editoriale: attiva[/dim]")
    retry_reason = os.getenv("CRONISPHERE_RETRY_REASON", "").strip()
    if retry_reason:
        article_context += (
            "\n\nCORREZIONE OBBLIGATORIA PER RETRY:\n"
            f"Il tentativo precedente e stato bloccato dal quality gate per: {retry_reason}. "
            "Rigenera il copy correggendo esattamente questo difetto. Mantieni 3 slide con struttura "
            "'Titolo: corpo', titoli da almeno 2 parole, corpi informativi completi da 55-95 parole, "
            "frasi concluse, nessun testo generico e lingua italiana naturale in slide e caption."
        )
        console.print(f"   [dim]Retry quality gate: {retry_reason}[/dim]")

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
    parsed_result = GeneratedPostCopy.model_validate(result)
    raw_result_for_trace = _copy_result_for_trace(result)

    slides = parsed_result.slides
    caption = parsed_result.caption
    hashtags = parsed_result.hashtags
    image_prompts = parsed_result.image_prompts
    copy_model_used = str(result.get("_openrouter_model") or os.getenv("OLLAMA_MODEL", "llama3.1"))
    copy_attempted_models = result.get("_openrouter_attempted_models") or []
    if not isinstance(copy_attempted_models, list):
        copy_attempted_models = []

    normalized_slides = slides
    normalized_prompts = image_prompts

    if _is_generic_copy(normalized_slides, caption):
        source_title = _source_title_from_topic(topic)
        normalized_slides = _fallback_slides_from_source(source_title, category)
        caption = (
            f"{source_title}. Il punto non e il titolo: e cosa cambia per capitale, "
            "tecnologia e potere negoziale nelle prossime settimane"
        )
        if not normalized_prompts:
            normalized_prompts = [f"editorial news photo about {source_title}"]

    # Ensure lengths and types. Hipster layouts use a strict three-slide
    # editorial structure: title, explanation, closing/source context.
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
    if os.getenv("CRONISPHERE_VISUAL_STYLE", "") in EDITORIAL_LAYOUT_STYLES:
        slides, image_prompts = _structure_hipster_carousel(base_slides, base_prompts, topic, category, title_rules)
    else:
        slides, image_prompts = base_slides, base_prompts

    # Display
    for i, slide in enumerate(slides, 1):
        console.print(Panel(slide, title=f"[cyan]Slide {i}[/cyan]", border_style="dim"))

    console.print(f"\n[bold]Caption:[/bold] {caption[:100]}...")
    console.print(f"[dim]Hashtag: {' '.join(hashtags[:5])} ...[/dim]")
    console.print(f"[dim]SDXL prompts generati: {len(image_prompts)}[/dim]")
    console.print(f"[dim]Copy model: {copy_model_used or 'unknown'}[/dim]")

    return {
        "slides": slides,
        "caption": caption,
        "hashtags": hashtags,
        "image_prompts": image_prompts,
        "copy_model_used": copy_model_used,
        "copy_attempted_models": copy_attempted_models,
        "copy_raw_result": raw_result_for_trace,
        "copy_base_slides": base_slides,
    }


def _structure_hipster_carousel(
    slides: list[str],
    prompts: list[str],
    topic: str,
    category: str,
    title_rules: dict[str, int] | None = None,
) -> tuple[list[str], list[str]]:
    title_rules = title_rules or {"min_words": 2, "max_words": 8, "min_chars": 10, "max_chars": 56}
    source_title = _source_title_from_topic(topic)
    source_title = _strip_source_suffix(source_title)
    source_title_it = _italian_cover_title_fallback(category, source_title)
    title_1, body_1 = _split_title_body(slides[0] if slides else source_title)
    title_2, body_2 = _split_title_body(slides[1] if len(slides) > 1 else "")
    title_3, body_3 = _split_title_body(slides[2] if len(slides) > 2 else "")
    visual_style = os.getenv("CRONISPHERE_VISUAL_STYLE", "")
    is_clean = visual_style == "clean_editorial"
    is_compact_cover = visual_style in {"clean_editorial", "studio_magazine"}
    section_rules = {**title_rules, "min_words": 2, "min_chars": 10} if is_compact_cover else title_rules

    headline = _clean_editorial_line(title_1 or source_title, title_rules["max_words"])
    if not headline or headline.lower() in {"analisi in corso", "approfondimento tecnico"}:
        headline = _clean_editorial_line(source_title, title_rules["max_words"])

    cover_body_words = 16 if is_compact_cover else 90
    raw_opener_text = body_1 or body_2 or _default_opener(category)
    opener = _clean_body_line(raw_opener_text, cover_body_words)
    if is_compact_cover and terminal_fragment_error(raw_opener_text, field="testo"):
        opener = _cover_subtitle_fallback(category)
    if os.getenv("CRONISPHERE_EDITORIAL_FORMAT", "") == "daily_editorial":
        headline = _clean_editorial_line(title_1 or "La tesi del giorno", title_rules["max_words"])
        mechanism_title = _section_title_or_default(
            title_2,
            fallback="Il meccanismo comune",
            rules=section_rules,
        )
        closing_title = _section_title_or_default(
            title_3,
            fallback="La domanda aperta",
            rules=section_rules,
        )
        mechanism_body = _clean_body_line(
            _remove_leading_title(body_2 or body_1, mechanism_title) or _default_mechanism(category),
            105,
        )
        closing_body = _clean_body_line(
            _remove_leading_title(body_3, closing_title) or _default_watch(category),
            92,
        )
    else:
        mechanism_title = _section_title_or_default(
            title_2,
            fallback=_default_mechanism_title(category),
            rules=section_rules,
            prefer_fallback=is_compact_cover,
        )
        closing_title = _section_title_or_default(
            title_3,
            fallback="Cosa guardare",
            rules=section_rules,
            prefer_fallback=is_compact_cover,
        )
        mechanism_body = _clean_body_line(_body_from_title_and_body(title_2, body_2, body_1 or _default_mechanism(category)), 105)
        closing_body = _clean_body_line(_body_from_title_and_body(title_3, body_3, _default_watch(category)), 92)

    headline = _fit_title_to_rules(headline, title_rules, fallback=source_title_it)
    mechanism_title = _fit_title_to_rules(mechanism_title, section_rules, fallback="Il meccanismo comune")
    closing_title = _fit_title_to_rules(closing_title, section_rules, fallback="Cosa guardare ora")
    if os.getenv("CRONISPHERE_EDITORIAL_FORMAT", "") == "daily_editorial":
        headline = safe_title(
            headline,
            rules=title_rules,
            fallback="Finanza e AI convergono",
            generic_fallback="Segnali in convergenza",
        )
        mechanism_title = safe_title(
            mechanism_title,
            rules=title_rules,
            fallback="Il meccanismo comune",
            generic_fallback="Capitale e infrastruttura",
        )
        closing_title = safe_title(
            closing_title,
            rules=title_rules,
            fallback="La domanda aperta",
            generic_fallback="Cosa resta aperto",
        )
    if is_compact_cover:
        cover = CleanCoverDeck.model_validate(
            {
                "title": headline,
                "subtitle": opener,
                "title_fallback": source_title_it,
                "subtitle_fallback": _cover_subtitle_fallback(category, source_title),
                "source_title": source_title,
            }
        )
        headline = cover.title
        opener = cover.subtitle
        mechanism_body = CleanEditorialBody.model_validate(
            {
                "body": _expand_short_body_line(
                    mechanism_body,
                    fallback=_default_mechanism(category),
                    min_words=35,
                    max_words=98,
                )
            }
        ).body
        closing_body = CleanEditorialBody.model_validate(
            {
                "body": _expand_short_body_line(
                    closing_body,
                    fallback=_default_watch(category),
                    min_words=35,
                    max_words=88,
                )
            }
        ).body
    structured = [
        f"{headline}: {opener}",
        f"{mechanism_title}: {mechanism_body}",
        f"{closing_title}: {closing_body}",
    ]
    fallback_prompt = prompts[-1] if prompts else "editorial news photography, real subject, magazine layout"
    structured_prompts = (prompts + [fallback_prompt] * 3)[:3]
    return structured, structured_prompts


def _copy_result_for_trace(result: dict) -> dict:
    allowed = {
        "slides",
        "caption",
        "hashtags",
        "image_prompts",
        "_openrouter_model",
        "_openrouter_attempted_models",
    }
    trace: dict = {}
    for key in allowed:
        if key in result:
            trace[key] = result.get(key)
    return trace


def _split_title_body(slide: str) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", slide).strip()
    if ":" in text and text.find(":") < 80:
        title, body = text.split(":", 1)
        return title.strip(), body.strip()
    parts = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    if len(parts) > 1:
        return parts[0].strip(), parts[1].strip()
    return text, ""


def _clean_editorial_line(text: str, max_words: int) -> str:
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = re.sub(r"^(il fatto|il meccanismo|cosa guardare|perche conta|la conseguenza)\s*:\s*", "", text, flags=re.IGNORECASE)
    first_sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0].strip(" .")
    if first_sentence and len(first_sentence.split()) <= max_words:
        return first_sentence

    words = text.split()
    if len(words) <= max_words:
        return text.strip(" .")
    candidate = " ".join(words[:max_words]).strip(" ,;:-.")
    if "," in candidate:
        left = candidate.rsplit(",", 1)[0].strip(" ,;:-.")
        if len(left.split()) >= 5:
            return left
    return candidate


def _section_title_or_default(
    candidate: str,
    *,
    fallback: str,
    rules: dict[str, int],
    prefer_fallback: bool = False,
) -> str:
    cleaned = re.sub(r"\s+", " ", str(candidate or "")).strip(" .,:;")
    if prefer_fallback or _looks_like_body_fragment(cleaned, rules):
        return fallback
    return _clean_editorial_line(cleaned, rules["max_words"]) or fallback


def _looks_like_body_fragment(title: str, rules: dict[str, int]) -> bool:
    if not title:
        return True
    words = re.findall(r"\w+", title)
    if len(words) > int(rules.get("max_words", 8)) or len(title) > int(rules.get("max_chars", 56)):
        return True
    if title[:1].islower():
        return True
    if re.search(r"[.!?]", title):
        return True
    if "," in title and len(words) > 4:
        return True
    if re.match(r"^(quando|se|mentre|dopo|prima|perche|perchè|il punto e|la domanda e)\b", title, flags=re.IGNORECASE):
        return True
    return bool(title_quality_error(title))


def _fit_title_to_rules(text: str, rules: dict[str, int], fallback: str) -> str:
    title = _clean_editorial_line(text or fallback, rules["max_words"])
    title = re.sub(r"\s+", " ", title).strip(" .,:;")
    if len(title) > rules["max_chars"]:
        shortened = title[: rules["max_chars"]].rsplit(" ", 1)[0].strip(" .,:;")
        title = shortened or title[: rules["max_chars"]].strip(" .,:;")

    words = title.split()
    if len(words) > rules["max_words"]:
        title = " ".join(words[: rules["max_words"]]).strip(" .,:;")
        words = title.split()

    if len(words) < rules["min_words"] or len(title) < rules["min_chars"]:
        expanded = _clean_editorial_line(fallback, rules["max_words"])
        if expanded and expanded.lower() != title.lower():
            title = expanded
        words = title.split()
        if len(words) < rules["min_words"]:
            title = f"{title} ora".strip()

    if len(title) > rules["max_chars"]:
        title = title[: rules["max_chars"]].rsplit(" ", 1)[0].strip(" .,:;")
    words = title.split()
    if len(words) > rules["max_words"]:
        title = " ".join(words[: rules["max_words"]]).strip(" .,:;")
    return _repair_title_quality(title, rules, fallback)


def _repair_title_quality(title: str, rules: dict[str, int], fallback: str) -> str:
    candidates = [
        title,
        _clean_editorial_line(fallback, rules["max_words"]),
        "Segnali da guardare",
    ]
    for candidate in candidates:
        cleaned = re.sub(r"\s+", " ", candidate).strip(" .,:;")
        while "titolo tronco" in title_quality_error(cleaned):
            words = cleaned.split()
            if len(words) <= rules["min_words"]:
                break
            shortened = " ".join(words[:-1]).strip(" .,:;")
            if len(shortened) < rules["min_chars"]:
                break
            cleaned = shortened
        words = re.findall(r"\w+", cleaned)
        if (
            not title_quality_error(cleaned)
            and rules["min_words"] <= len(words) <= rules["max_words"]
            and rules["min_chars"] <= len(cleaned) <= rules["max_chars"]
        ):
            return cleaned
    return safe_title(
        title,
        rules=rules,
        fallback=fallback,
        generic_fallback="Segnali da guardare",
    )


def _clean_body_line(text: str, max_words: int) -> str:
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = re.sub(
        r"^(il fatto|il meccanismo|cosa guardare|perche conta|la conseguenza|la chiusura|"
        r"why it matters|what to watch|the mechanism|the signal)\s*[:.;,-]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = _collapse_repeated_phrases(text)
    words = text.split()
    if len(words) <= max_words:
        return _repair_terminal_fragment(text, fallback="", max_words=max_words)

    sentences = [sentence.strip(" .") for sentence in re.split(r"(?<=[.!?])\s+", text) if sentence.strip(" .")]
    picked: list[str] = []
    count = 0
    for sentence in sentences:
        sentence_words = sentence.split()
        if picked and count + len(sentence_words) > max_words:
            break
        if len(sentence_words) > max_words and not picked:
            return _repair_terminal_fragment(
                " ".join(sentence_words[:max_words]).strip(" ,;:-."),
                fallback="",
                max_words=max_words,
            )
        picked.append(sentence.strip(" ."))
        count += len(sentence_words)
    return _repair_terminal_fragment(" ".join(picked).strip(" ,;:-.") or text, fallback="", max_words=max_words)


def _repair_terminal_fragment(text: str, *, fallback: str, max_words: int) -> str:
    candidate = re.sub(r"\s+", " ", str(text or "")).strip(" .,:;")
    if not candidate:
        return _ensure_sentence_end(_truncate_words(fallback, max_words).strip(" .,:;"))
    candidate = _truncate_words(candidate, max_words).strip(" .,:;")
    while terminal_fragment_error(candidate, field="testo"):
        words = candidate.split()
        if len(words) <= 7:
            fallback_candidate = _truncate_words(fallback, max_words).strip(" .,:;")
            if fallback_candidate and fallback_candidate.lower() != candidate.lower():
                return _repair_terminal_fragment(fallback_candidate, fallback="", max_words=max_words)
            break
        candidate = " ".join(words[:-1]).strip(" .,:;")
    if terminal_fragment_error(candidate, field="testo") and fallback:
        fallback_candidate = _truncate_words(fallback, max_words).strip(" .,:;")
        if fallback_candidate and fallback_candidate.lower() != candidate.lower():
            return _repair_terminal_fragment(fallback_candidate, fallback="", max_words=max_words)
    return _ensure_sentence_end(candidate)


def _cover_subtitle_sentence(text: str, *, fallback: str, source_title: str = "", max_words: int = 16) -> str:
    cleaned = _sanitize_cover_subtitle_text(text)
    fallback_clean = _sanitize_cover_subtitle_text(fallback) or _cover_subtitle_from_source(source_title, "AI")
    source_fallback = _cover_subtitle_from_source(source_title, "AI")
    candidates: list[str] = []
    if cleaned and not terminal_fragment_error(cleaned, field="testo"):
        candidates.append(cleaned)
        candidates.extend(_cover_subtitle_fragments(cleaned))
    candidates.extend([fallback_clean, source_fallback])

    for candidate in candidates:
        normalized = _repair_terminal_fragment(candidate, fallback="", max_words=max_words)
        if _is_valid_cover_subtitle(normalized, max_words=max_words):
            return normalized
    return _ensure_sentence_end(_truncate_words(fallback_clean or source_fallback, max_words))


def _sanitize_cover_subtitle_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip(" .,:;")
    if not cleaned:
        return ""
    cleaned = _strip_source_suffix(cleaned)
    cleaned = re.sub(
        r"\s*[-–—]\s*(?:Reuters|Bloomberg(?:\.com)?|Financial Times|FT|WSJ|The Wall Street Journal|"
        r"The New York Times|NYT|The Washington Post|TechCrunch|The Verge|Wired|MIT Technology Review|"
        r"The Economist)\b[^.!?]*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" .,:;")
    cleaned = re.sub(
        r"\b(?:Reuters|Bloomberg(?:\.com)?|Financial Times|FT|WSJ|The Wall Street Journal|"
        r"The New York Times|NYT|The Washington Post|TechCrunch|The Verge|Wired|MIT Technology Review|"
        r"The Economist)\s+(?:segnala|segnalano|riporta|riportano|dice|scrive|racconta|raccontano)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" .,:;")
    return cleaned


def _cover_subtitle_fragments(text: str) -> list[str]:
    fragments = [
        part.strip(" .,:;")
        for part in re.split(r"\s+[–—-]\s+|;\s+|:\s+|\bmentre\b|\bma\b", text)
        if part.strip(" .,:;")
    ]
    return fragments[1:] + fragments[:1]


def _is_valid_cover_subtitle(text: str, *, max_words: int) -> bool:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    words = re.findall(r"\w+", cleaned)
    if not (6 <= len(words) <= max_words):
        return False
    if terminal_fragment_error(cleaned, field="testo"):
        return False
    if re.search(r"\b(?:Reuters|Bloomberg|Financial Times|FT|WSJ|TechCrunch|The Verge)\b", cleaned, re.IGNORECASE):
        return False
    return bool(re.search(r"[.!?]$", cleaned))


def _truncate_words(text: str, max_words: int) -> str:
    words = re.sub(r"\s+", " ", str(text or "")).strip().split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words])


def _expand_short_body_line(text: str, *, fallback: str, min_words: int, max_words: int) -> str:
    cleaned = _clean_body_line(text, max_words)
    if _body_word_count(cleaned) >= min_words:
        return cleaned

    fallback_clean = _clean_body_line(fallback, max_words)
    if cleaned:
        combined = _clean_body_line(f"{cleaned} {fallback_clean}", max_words)
        if _body_word_count(combined) >= min_words:
            return combined
    return fallback_clean


def _body_word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def _collapse_repeated_phrases(text: str) -> str:
    words = text.split()
    for size in range(5, 1, -1):
        cleaned: list[str] = []
        index = 0
        while index < len(words):
            current = words[index : index + size]
            following = words[index + size : index + (2 * size)]
            if current and len(current) == len(following) and _same_words(current, following):
                cleaned.extend(current)
                index += 2 * size
            else:
                cleaned.append(words[index])
                index += 1
        words = cleaned
    return " ".join(words)


def _remove_leading_title(body: str, title: str) -> str:
    body = re.sub(r"\s+", " ", body).strip(" .")
    title = re.sub(r"\s+", " ", title).strip(" .")
    if not body or not title:
        return body
    pattern = rf"^{re.escape(title)}\s*[:.;,-]?\s+"
    cleaned = re.sub(pattern, "", body, flags=re.IGNORECASE).strip(" .")
    return _sentence_case_first(cleaned)


def _sentence_case_first(text: str) -> str:
    if not text:
        return text
    return text[0].upper() + text[1:]


def _same_words(left: list[str], right: list[str]) -> bool:
    normalize = lambda word: re.sub(r"\W+", "", word.lower())
    return [normalize(word) for word in left] == [normalize(word) for word in right]


def _ensure_sentence_end(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text:
        return text
    if re.search(r"[!?]$", text):
        return text
    return f"{text}."


def _body_from_title_and_body(title: str, body: str, fallback: str) -> str:
    cleaned_title = re.sub(r"\s+", " ", title).strip(" .")
    cleaned_body = re.sub(r"\s+", " ", body).strip(" .")
    structural = {
        "il fatto",
        "il meccanismo",
        "perche conta",
        "perche conta?",
        "why it matters",
        "why it matters?",
        "cosa guardare",
        "cosa guardare?",
        "what to watch",
        "what to watch?",
        "la conseguenza",
        "la chiusura",
        "the mechanism",
        "the signal",
    }
    if cleaned_title.lower() in structural:
        return cleaned_body or fallback
    combined = ". ".join(part for part in [cleaned_title, cleaned_body] if part).strip()
    return combined or fallback


def _strip_source_suffix(text: str) -> str:
    return re.sub(r"\s+-\s+(Reuters|Bloomberg(?:\\.com)?|Financial Times|FT|WSJ|The Wall Street Journal|The New York Times|NYT|The Washington Post|TechCrunch|The Verge|Wired|MIT Technology Review|The Economist)\s*$", "", text, flags=re.IGNORECASE).strip()


def _default_opener(category: str) -> str:
    if "fin" in category.lower():
        return (
            "La notizia conta perche cambia le aspettative su liquidita, costo del capitale e propensione al rischio. "
            "Il punto non e il titolo in se, ma il modo in cui investitori e operatori riprezzano duration, credito "
            "e settori piu sensibili nelle prossime sedute."
        )
    return (
        "La notizia conta perche sposta il confine tra demo tecnologica e prodotto distribuito davvero. "
        "Nel mercato AI il valore non nasce solo dal modello, ma da accesso ai clienti, integrazione nei workflow, "
        "costo di compute e capacita di trasformare uso sperimentale in ricavi ricorrenti."
    )


def _italian_cover_title_fallback(category: str, source_title: str) -> str:
    text = f"{category} {source_title}".lower()
    if any(marker in text for marker in ["hack", "rogue", "safety", "security", "test"]):
        return "Sicurezza AI sotto pressione"
    if any(marker in text for marker in ["kkr", "private equity", "earnings", "sales", "vendite", "utili"]):
        return "Capitale privato sotto esame"
    if any(marker in text for marker in ["openai", "anthropic", "claude", "chatgpt", "llm", "model"]):
        return "AI al test del mercato"
    if any(marker in text for marker in ["nvidia", "chip", "gpu", "data center", "compute"]):
        return "Compute al centro"
    if any(marker in text for marker in ["fed", "bce", "rates", "tassi", "wall street", "stocks"]):
        return "Mercati alla prova"
    if "fin" in category.lower():
        return "Capitale in movimento"
    return "Tecnologia sotto pressione"


def _cover_subtitle_fallback(category: str, source_title: str = "") -> str:
    specific = _cover_subtitle_from_source(source_title, category)
    if specific:
        return specific
    if "fin" in category.lower():
        return "La notizia pesa su prezzi, liquidita e rischio nelle prossime sedute."
    return "La notizia pesa su distribuzione, sicurezza e potere competitivo nelle prossime settimane."


def _cover_subtitle_from_source(source_title: str, category: str) -> str:
    text = f"{category} {source_title}".lower()
    if any(marker in text for marker in ("prezzo guerra", "price war", "openai", "anthropic")):
        return "La pressione sui prezzi cambia margini, clienti enterprise e corsa ai modelli."
    if any(marker in text for marker in ("safety", "rogue", "hack", "security", "sicurezza")):
        return "La fiducia nei sistemi AI diventa un problema operativo e politico."
    if any(marker in text for marker in ("nvidia", "chip", "gpu", "compute", "data center")):
        return "La partita del compute decide costi, margini e potere di mercato."
    if any(marker in text for marker in ("kkr", "private equity", "earnings", "sales", "vendite", "utili")):
        return "I numeri ridisegnano aspettative, multipli e disciplina del capitale."
    if any(marker in text for marker in ("fed", "bce", "rates", "tassi", "yield", "rendimenti")):
        return "Il mercato rilegge tassi, liquidita e rischio per le prossime sedute."
    return ""


def _default_mechanism_title(category: str) -> str:
    if "fin" in category.lower():
        return "Il meccanismo"
    return "Perche conta"


def _default_mechanism(category: str) -> str:
    if "fin" in category.lower():
        return (
            "Il meccanismo passa dal prezzo degli asset al costo del rischio. Quando cambiano aspettative su tassi, "
            "utili o liquidita, il mercato non reagisce solo alla notizia: ricalibra multipli, spread, coperture e "
            "posizionamento. Chi e esposto a duration o leva sente prima il movimento."
        )
    return (
        "Il meccanismo e distribuzione piu economia unitaria. I modelli diventano difendibili quando entrano nei dati, "
        "nei permessi e nei processi delle aziende, perche a quel punto il cliente valuta produttivita, compliance e "
        "costo operativo, non solo benchmark tecnici o annunci di prodotto."
    )


def _default_watch(category: str) -> str:
    if "fin" in category.lower():
        return (
            "Guarda se il movimento resta confinato al titolo della news o si allarga a rendimenti, volumi, credito e "
            "settori collegati. La conferma arriva quando la reazione dura piu di una seduta e cambia la narrativa su "
            "utili, finanziamento o allocazione del capitale."
        )
    return (
        "Guarda rinnovi pagati, costi di compute, integrazioni enterprise e risposta dei concorrenti. Se i clienti "
        "adottano senza sconti pesanti, la storia passa da hype a infrastruttura; se l'uso resta pilota, il vantaggio "
        "rimane fragile e facilmente copiabile."
    )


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

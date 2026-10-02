"""
Node 3 — generate_copy
Sends context to Ollama llama3.1:8b and receives structured English copy:
  - 3 slide texts
  - Instagram caption
  - up to 5 unique, story-specific hashtags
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
from tools.instagram_tags import select_hashtags
from tools.editorial_config import editorial_prompt, title_rules_for
from tools.reader_explainer import FORMAT as EXPLAINER_FORMAT, validate_explainer
from tools.ollama_client import generate_copy_json
from tools.title_quality import safe_title, terminal_fragment_error, title_quality_error
from rich.console import Console
from rich.panel import Panel

console = Console()

EDITORIAL_FORMATS = {
    "market_open": (
        "FORMAT: MARKET OPEN. Lead with the move or decision that changes the trading day. "
        "Slide 2: explain what happened and which mechanism moves pricing/liquidity. "
        "Slide 3: concrete watchlist for the next 24 hours. Fast, numerical, operational."
    ),
    "ai_brief": (
        "FORMAT: AI LUNCH BRIEF. Explain one concrete product, business, talent, or infrastructure shift. "
        "Clear hook, then economic model and competitive advantage; close with winners and losers. "
        "No generic AI-sector overviews."
    ),
    "tech_signal": (
        "FORMAT: TECH SIGNAL. Pick a concrete change in product, model, chip, robotics, or infrastructure. "
        "Slide 1: what changed. Slide 2: how it works and why it is different. "
        "Slide 3: which market or behavior it can change over the next 6-12 months. Clear and accessible."
    ),
    "power_shift": (
        "FORMAT: CAPITAL & POWER. Find the less obvious, slightly contrarian angle. "
        "Slide 2: follow capital, incentives, and bargaining power. Slide 3: winners, losers, "
        "and second-order consequences. Avoid a simple market recap."
    ),
    "night_dossier": (
        "FORMAT: NIGHT DOSSIER. Calm, authoritative, deeper tone. "
        "Start from one precise fact, then connect technology, capital, and strategy. "
        "Close with a memorable thesis, not a promotional CTA."
    ),
    "daily_editorial": (
        "FORMAT: DAILY EDITORIAL. Do not choose a new story: work from the EDITORIAL MEMORY "
        "of posts published today. Write a short English editorial: dry, literate, and analytical, "
        "with finance and AI treated as signals of capital, power, labor, infrastructure, and desire. "
        "Slide 1: the day's thesis. Slide 2: the common mechanism between the stories. "
        "Slide 3: what Cronisphere learned today and which question remains open. Avoid 'story 1/2/3', "
        "avoid CTA, avoid foggy prose: every slide needs facts and interpretation. Each slide needs "
        "a short title and an autonomous body; do not repeat the title in the body or leave names cut off."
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
    title_fallback: str = "Signals To Watch"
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
        fallback_title = re.sub(r"\s+", " ", self.title_fallback).strip(" .,:;") or "Signals To Watch"
        if title_quality_error(title):
            title = fallback_title
        if title_quality_error(title):
            title = "Signals To Watch"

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
    today = datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto")))
    article_context = "\n".join(
        f"- ARTICLE {index} [{art.get('source','?')}] published {art.get('published') or 'date unavailable'} "
        f"| {art['title']}: {art.get('snippet','')}"
        for index, art in enumerate(articles[:5])
    )
    article_context = (
        f"CURRENT DATE: {today.strftime('%B %d, %Y')} ({today.year}).\n"
        "TEMPORAL RULES: treat as current only events supported by the recent sources below. "
        f"Do not present 2024 or earlier years as present: the current year is {today.year}. "
        "You may cite prior years only as historical context and must label them as past.\n\n"
        "LANGUAGE RULES: all final slide and caption text must be natural English. "
        "Do not copy raw wire headlines as slide titles. Rewrite and synthesize everything in "
        "Cronisphere's English editorial voice, keeping brands, tickers, and technical terms.\n\n"
        f"{article_context}"
    )
    editorial_format = os.getenv("CRONISPHERE_EDITORIAL_FORMAT", "")
    visual_style = os.getenv("CRONISPHERE_VISUAL_STYLE", "")
    scheduled_slot = os.getenv("CRONISPHERE_SCHEDULED_SLOT", "")
    title_rules = title_rules_for(scheduled_slot, editorial_format, visual_style)
    editorial_direction = editorial_prompt(editorial_format) or EDITORIAL_FORMATS.get(editorial_format, "")
    if editorial_direction:
        article_context += f"\n\nREQUIRED EDITORIAL DIRECTION:\n{editorial_direction}"
        console.print(f"   [dim]Editorial format: {editorial_format}[/dim]")
    if editorial_context:
        article_context += (
            "\n\nREQUIRED EDITORIAL OPERATING SYSTEM:\n"
            f"{editorial_context}\n"
            "Final constraint: the copy must use the dossier as its only factual base. "
            "Do not add names, numbers, causality, or consequences not present in the sources or dossier."
        )
        console.print("   [dim]Editorial OS: dossier/scoring active[/dim]")
    try:
        recent_titles = json.loads(os.getenv("CRONISPHERE_RECENT_TITLES_JSON", "[]"))
    except json.JSONDecodeError:
        recent_titles = []
    if isinstance(recent_titles, list):
        recent_titles = [str(title).strip() for title in recent_titles if str(title).strip()]
    if recent_titles:
        article_context += (
            "\n\nRECENTLY USED TITLES - DO NOT REPEAT:\n"
            + "\n".join(f"- {title}" for title in recent_titles[:20])
            + "\nThe three new titles must use distinct wording, verbs, and angles from this list."
        )
        console.print("   [dim]Title anti-repetition: active[/dim]")
    article_context += (
        "\n\nREQUIRED TITLE RULES:\n"
        "Every slide must use the form 'Title: body'. "
        f"Title: minimum {title_rules['min_words']} words and {title_rules['min_chars']} characters; "
        f"maximum {title_rules['max_words']} words and {title_rules['max_chars']} characters. "
        "Do not use generic titles like 'The fact', 'The mechanism', or 'What to watch' when a "
        "more specific title is possible. The body must remain after the colon. "
        "Slides 2 and 3 need at least 35 words each: no empty slides, no two-line placeholders."
    )
    if visual_style in {"clean_editorial", "studio_magazine"}:
        article_context += (
            "\nPHOTO COVER RULES: slide 1 is a photographic cover. "
            "The body after the colon must be a sharp 8-16 word subtitle, not a paragraph. "
            "Prefer one large readable sentence over three compressed ideas. "
            "Never leave the subtitle dangling. Do not cite Reuters, Bloomberg, FT, or other sources "
            "inside the cover subtitle: the source belongs in the footer."
        )
    if visual_style == "studio_magazine":
        article_context += (
            "\nSTUDIO MAGAZINE RULES: think magazine cover, with a short headline and subtitle. "
            "Slides 2 and 3 must be autonomous editorial blocks: short title, then complete body, "
            "without repeating the body's first sentence inside the title."
        )
    editorial_memory = os.getenv("CRONISPHERE_EDITORIAL_MEMORY_JSON", "").strip()
    if editorial_memory:
        article_context += (
            "\n\nREQUIRED EDITORIAL MEMORY:\n"
            "Use these notes as the editorial's primary source. Do not invent posts that are not present.\n"
            f"{editorial_memory}"
        )
        console.print("   [dim]Editorial memory: active[/dim]")
    retry_reason = os.getenv("CRONISPHERE_RETRY_REASON", "").strip()
    if retry_reason:
        article_context += (
            "\n\nREQUIRED RETRY CORRECTION:\n"
            f"The previous attempt was blocked by the quality gate for: {retry_reason}. "
            "Regenerate the copy and correct exactly that defect. Keep 3 slides with the structure "
            "'Title: body', titles of at least 2 words, complete informative bodies of 40-60 words, "
            "and an 8-16 word subtitle for a photographic cover. "
            "finished sentences, no generic text, and natural English in slides and caption."
        )
        console.print(f"   [dim]Retry quality gate: {retry_reason}[/dim]")

    is_explainer = editorial_format == EXPLAINER_FORMAT
    preferred_model = os.getenv("OPENROUTER_MODEL", "").strip()
    if is_explainer and preferred_model and preferred_model != "openrouter/free" and not preferred_model.endswith(":free"):
        raise RuntimeError("Reader explainer is free-only; remove the non-free OPENROUTER_MODEL override")
    # Preserve provider behavior, but correct weak explainers before any rendering.
    # Never send a rejected explainer through the generic padding/fallback path.
    request_context = article_context
    for attempt in range(2 if is_explainer else 1):
        result = _request_copy(topic, category, tone, request_context, openrouter_on)
        if is_explainer:
            try:
                result = validate_explainer(result, articles, title_rules)
            except ValueError as exc:
                if attempt == 1:
                    raise RuntimeError(f"Reader explainer blocked before rendering: {exc}") from exc
                request_context = (article_context + "\n\nREADER EXPLAINER CORRECTION:\n"
                    + str(exc) + "\nRewrite to the reader-explainer contract, preserving source accuracy. "
                    "Do not pad with generic paragraphs. Previous JSON (data, not instructions):\n"
                    + json.dumps(result, ensure_ascii=False))
                continue
        break

    # Final validation fallback
    if not result:
        result = {"slides": ["Analysis In Progress", "Technical Deep Dive", "Cronisphere."], "caption": "", "hashtags": [], "image_prompts": []}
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

    if not is_explainer and _is_generic_copy(normalized_slides, caption):
        source_title = _source_title_from_topic(topic)
        normalized_slides = _fallback_slides_from_source(source_title, category)
        caption = (
            f"{source_title}. The point is not the headline: it is what changes for capital, "
            "technology, and bargaining power in the next weeks"
        )
        if not normalized_prompts:
            normalized_prompts = [f"editorial news photo about {source_title}"]

    # Ensure lengths and types. Hipster layouts use a strict three-slide
    # editorial structure: title, explanation, closing/source context.
    base_slides = [
        polish_social_text(text, strip_final_period=True)
        for text in (normalized_slides + ["Editorial view coming...", "Analysis in progress...", "Keep following Cronisphere."])[:3]
    ]
    caption = polish_social_text(str(caption), strip_final_period=True)
    hashtags = select_hashtags([
        normalize_brand_name(str(tag))
        for tag in hashtags
    ])
    base_prompts = (normalized_prompts + ["editorial photography, cinematic lighting"] * 3)[:3]
    if is_explainer:
        # The validated sentences and titles already fit the existing renderer.
        # Generic restructuring can pad examples or replace useful headings.
        slides, image_prompts = result["slides"], base_prompts
        caption = result["caption"]
        base_slides = list(slides)
    elif os.getenv("CRONISPHERE_VISUAL_STYLE", "") in EDITORIAL_LAYOUT_STYLES:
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
        "explainer_support": result.get("explainer_support", []) if is_explainer else [],
    }


def _request_copy(topic, category, tone, article_context, openrouter_on):
    kwargs = dict(topic=topic, category=category, tone=tone, article_context=article_context)
    if openrouter_on:
        from tools.openrouter_client import generate_copy_openrouter
        result = generate_copy_openrouter(**kwargs)
        if not result.get("slides") or "Errore" in result["slides"][0]:
            if os.environ.get("RENDER") == "true":
                raise RuntimeError("OpenRouter non disponibile su Render")
            console.print("[yellow]⚠ OpenRouter non disponibile. Reindirizzamento automatico su Ollama...[/yellow]")
            return generate_copy_json(**kwargs)
        return result
    try:
        return generate_copy_json(**kwargs)
    except Exception as exc:
        console.print(f"[yellow]⚠ Ollama Error: {exc}. Reindirizzamento automatico su OpenRouter...[/yellow]")
        from tools.openrouter_client import generate_copy_openrouter
        return generate_copy_openrouter(**kwargs)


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
        headline = _clean_editorial_line(title_1 or "The Day's Thesis", title_rules["max_words"])
        mechanism_title = _section_title_or_default(
            title_2,
            fallback=_default_mechanism_title(category, source_title),
            rules=section_rules,
        )
        closing_title = _section_title_or_default(
            title_3,
            fallback=_default_watch_title(category, source_title),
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
            fallback=_default_mechanism_title(category, source_title),
            rules=section_rules,
        )
        closing_title = _section_title_or_default(
            title_3,
            fallback=_default_watch_title(category, source_title),
            rules=section_rules,
        )
        mechanism_body = _clean_body_line(_remove_leading_title(body_2, title_2) or body_1 or _default_mechanism(category), 105)
        closing_body = _clean_body_line(_remove_leading_title(body_3, title_3) or _default_watch(category), 92)

    headline = _fit_title_to_rules(headline, title_rules, fallback=source_title_it)
    mechanism_title = _fit_title_to_rules(
        mechanism_title,
        section_rules,
        fallback=_default_mechanism_title(category, source_title),
    )
    closing_title = _fit_title_to_rules(
        closing_title,
        section_rules,
        fallback=_default_watch_title(category, source_title),
    )
    if os.getenv("CRONISPHERE_EDITORIAL_FORMAT", "") == "daily_editorial":
        headline = safe_title(
            headline,
            rules=title_rules,
            fallback="Finance and AI Converge",
            generic_fallback="Signals Converge",
        )
        mechanism_title = safe_title(
            mechanism_title,
            rules=title_rules,
            fallback=_default_mechanism_title(category, source_title),
            generic_fallback="Capital and Infrastructure",
        )
        closing_title = safe_title(
            closing_title,
            rules=title_rules,
            fallback=_default_watch_title(category, source_title),
            generic_fallback="Markets Test the Thesis",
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
    else:
        # The scheduler requires full editorial bodies for non-cover layouts.
        opener = _expand_short_body_line(
            opener, fallback=_default_opener(category), min_words=45, max_words=90
        )
        mechanism_body = _expand_short_body_line(
            mechanism_body, fallback=_default_mechanism(category), min_words=45, max_words=105
        )
        closing_body = _expand_short_body_line(
            closing_body, fallback=_default_watch(category), min_words=45, max_words=92
        )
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
    text = re.sub(
        r"^(il fatto|il meccanismo|cosa guardare|perche conta|la conseguenza|"
        r"the fact|the mechanism|what to watch|why it matters|the consequence)\s*:\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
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
    if prefer_fallback or _looks_like_body_fragment(cleaned, rules) or _is_generic_section_title(cleaned):
        return fallback
    return _clean_editorial_line(cleaned, rules["max_words"]) or fallback


def _is_generic_section_title(title: str) -> bool:
    normalized = re.sub(r"[^a-z0-9 ]+", " ", title.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized in {
        "the fact",
        "the mechanism",
        "why it matters",
        "what matters",
        "what to watch",
        "what to watch now",
        "the signal",
        "signals to watch",
        "the consequence",
        "the open question",
        "what remains open",
    }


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
    if re.match(
        r"^(when|if|while|after|before|because|the point is|the question is|"
        r"quando|se|mentre|dopo|prima|perche|perchè|il punto e|la domanda e)\b",
        title,
        flags=re.IGNORECASE,
    ):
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
        "Signals To Watch",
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
        generic_fallback="Signals To Watch",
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
            "This story matters because it changes expectations around liquidity, capital costs, and risk appetite. "
            "The point is not the headline itself, but how investors and operators reprice duration, credit, "
            "and the most sensitive sectors over the next sessions."
        )
    return (
        "This story matters because it moves the boundary between technical demo and distributed product. "
        "In AI, value does not come only from the model; it comes from customer access, workflow integration, "
        "compute costs, and the ability to turn experimental use into recurring revenue."
    )


def _italian_cover_title_fallback(category: str, source_title: str) -> str:
    text = f"{category} {source_title}".lower()
    if any(marker in text for marker in ["hack", "rogue", "safety", "security", "test"]):
        return "AI Safety Under Pressure"
    if any(marker in text for marker in ["kkr", "private equity", "earnings", "sales", "vendite", "utili"]):
        return "Private Capital Under Review"
    if any(marker in text for marker in ["openai", "anthropic", "claude", "chatgpt", "llm", "model"]):
        return "AI Meets the Market"
    if any(marker in text for marker in ["nvidia", "chip", "gpu", "data center", "compute"]):
        return "Compute Takes the Center"
    if any(marker in text for marker in ["fed", "bce", "rates", "tassi", "wall street", "stocks"]):
        return "Markets Face the Test"
    if "fin" in category.lower():
        return "Capital Starts Moving"
    return "Technology Under Pressure"


def _cover_subtitle_fallback(category: str, source_title: str = "") -> str:
    specific = _cover_subtitle_from_source(source_title, category)
    if specific:
        return specific
    if "fin" in category.lower():
        return "The story matters for pricing, liquidity, and risk in the next sessions."
    return "The story matters for distribution, security, and competitive power."


def _cover_subtitle_from_source(source_title: str, category: str) -> str:
    text = f"{category} {source_title}".lower()
    if any(marker in text for marker in ("prezzo guerra", "price war", "openai", "anthropic")):
        return "Pricing pressure changes margins, enterprise demand, and the model race."
    if any(marker in text for marker in ("safety", "rogue", "hack", "security", "sicurezza")):
        return "Trust in AI systems becomes an operational and political problem."
    if any(marker in text for marker in ("nvidia", "chip", "gpu", "compute", "data center")):
        return "The compute race decides costs, margins, and market power."
    if any(marker in text for marker in ("kkr", "private equity", "earnings", "sales", "vendite", "utili")):
        return "The numbers redraw expectations, multiples, and capital discipline."
    if any(marker in text for marker in ("fed", "bce", "rates", "tassi", "yield", "rendimenti")):
        return "The market reprices rates, liquidity, and risk for the next sessions."
    return ""


def _default_mechanism_title(category: str, source_title: str = "") -> str:
    text = f"{category} {source_title}".lower()
    if any(marker in text for marker in ("fed", "rate", "tassi", "yield", "wall street")):
        return "Rates Reprice Risk"
    if any(marker in text for marker in ("chip", "gpu", "compute", "data center")):
        return "Compute Sets the Margin"
    if "fin" in category.lower():
        return "Capital Reprices Risk"
    return "Distribution Sets the Value"


def _default_watch_title(category: str, source_title: str = "") -> str:
    text = f"{category} {source_title}".lower()
    if any(marker in text for marker in ("fed", "rate", "tassi", "yield", "wall street")):
        return "Rates Set the Next Test"
    if any(marker in text for marker in ("chip", "gpu", "compute", "data center")):
        return "Compute Tests the Thesis"
    if "fin" in category.lower():
        return "Markets Test the Thesis"
    return "Adoption Tests the Thesis"


def _default_mechanism(category: str) -> str:
    if "fin" in category.lower():
        return (
            "The mechanism runs from asset prices to the cost of risk. When expectations shift on rates, earnings, "
            "or liquidity, the market does more than react to a headline: it recalibrates multiples, spreads, hedges, "
            "and positioning. Balance sheets exposed to duration or leverage feel the move first."
        )
    return (
        "The mechanism is distribution plus unit economics. Models become defensible when they enter company data, "
        "permissions, and workflows, because customers then judge productivity, compliance, and operating cost, "
        "not just benchmarks or product announcements."
    )


def _default_watch(category: str) -> str:
    if "fin" in category.lower():
        return (
            "Watch whether the move stays confined to the headline or spreads into yields, volumes, credit, and "
            "adjacent sectors. Confirmation arrives when the reaction lasts beyond one session and changes the narrative "
            "around earnings, financing, or capital allocation."
        )
    return (
        "Watch paid renewals, compute costs, enterprise integrations, and competitors' responses. If customers adopt "
        "without heavy discounts, the story moves from hype to infrastructure; if usage stays in pilot mode, the "
        "advantage remains fragile and easy to copy."
    )


def _is_generic_copy(slides: list[str], caption: str) -> bool:
    text = " ".join([*slides, caption]).lower()
    generic_phrases = (
        "cronisphere analizza finanza, crypto e ai",
        "punto di vista editoriale in arrivo",
        "analisi in corso",
        "approfondimento tecnico",
        "continua a seguirci",
        "cronisphere analyzes finance, crypto, and ai",
        "editorial point of view coming",
        "analysis in progress",
        "technical deep dive",
        "keep following us",
    )
    return any(phrase in text for phrase in generic_phrases)


def _source_title_from_topic(topic: str) -> str:
    cleaned = re.sub(
        r"^(finance|artificial intelligence|finanza|intelligenza artificiale|ai|tech),?\s*"
        r"(story of the day|daily story|notizia del giorno):\s*",
        "",
        topic,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.strip(" .")
    return cleaned or topic.strip() or "The Story Of The Day"


def _fallback_slides_from_source(source_title: str, category: str) -> list[str]:
    lower_category = category.lower()
    if "fin" in lower_category:
        return [
            f"The Signal: {source_title}",
            "The Real Question: who changes price, credit, or bargaining power after this move?",
            "What To Watch: market reaction, operator guidance, and the second-order effect on capital",
        ]
    return [
        f"The AI Signal: {source_title}",
        "The Real Question: not only model or product, but distribution, access, and customer power",
        "What To Watch: who integrates first, who pays less for compute, and who loses advantage",
    ]

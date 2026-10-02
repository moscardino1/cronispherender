"""Mechanical checks for the reader-explainer experiment, not a fact checker."""
from __future__ import annotations

import re

from tools.spoken_text import complete_sentences
from tools.title_quality import title_quality_error

FORMAT = "reader_explainer"


def _text(value):
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def _numbers(text):
    return set(re.findall(r"(?<!\w)\d+(?:[.,]\d+)*(?:%)?", text))


def validate_explainer(copy, articles, rules):
    """Reject invalid copy without padding, shortening or inventing a fallback."""
    if not isinstance(copy, dict):
        raise ValueError("Reader explainer: return a JSON object")
    slides = copy.get("slides")
    if not isinstance(slides, list) or len(slides) != 3:
        raise ValueError("Reader explainer: exactly three slides are required")
    bodies, cleaned = [], []
    for index, slide in enumerate(slides):
        title, sep, body = _text(slide).partition(":")
        title = title.strip()
        body = body.strip()
        section_rules = rules if index == 0 else {**rules, "min_words": 2, "min_chars": 10}
        if not sep or not body:
            raise ValueError(f"Reader explainer: slide {index + 1} needs Title: body")
        if (not section_rules["min_words"] <= len(title.split()) <= section_rules["max_words"]
                or not section_rules["min_chars"] <= len(title) <= section_rules["max_chars"]
                or title_quality_error(title) or "…" in title or "..." in title):
            raise ValueError(f"Reader explainer: rewrite slide {index + 1}'s title within the supplied limits")
        if title.lower() in {"what this means for you", "the fact", "the mechanism", "what to watch"}:
            raise ValueError("Reader explainer: use a story-specific title")
        low, high = (8, 16) if index == 0 else (35, 55)
        sentences = complete_sentences(body)
        expected = (1, 1) if index == 0 else (2, 3)
        if not low <= len(body.split()) <= high:
            raise ValueError(f"Reader explainer: slide {index + 1} body needs {low}–{high} words")
        if (" ".join(sentences) != body or not expected[0] <= len(sentences) <= expected[1]
                or any(len(sentence.split()) > 32 for sentence in sentences)):
            raise ValueError(f"Reader explainer: slide {index + 1} needs complete, short sentences")
        bodies.append(sentences)
        cleaned.append(f"{title}: {body}")

    if not any(s.startswith("For example,") for s in bodies[1]):
        raise ValueError("Reader explainer: slide 2 needs a labelled 'For example,' sentence")
    if not any(s.startswith("Watch ") for s in bodies[2]):
        raise ValueError("Reader explainer: slide 3 needs a 'Watch' sentence naming an observable check")
    if not re.search(r"\b(not yet|unclear|unknown|depends on|does not|do not|cannot|can't|may not|might not|if|whether|has not|have not|hasn't|haven't)\b", " ".join(bodies[2]), re.I):
        raise ValueError("Reader explainer: slide 3 must state a limitation or uncertainty")

    caption = _text(copy.get("caption"))
    if not 180 <= len(caption) <= 220 or not caption.endswith("?") or caption.count("?") != 1:
        raise ValueError("Reader explainer: caption needs 180–220 characters ending in one specific question")
    if " ".join(complete_sentences(caption)) != caption or "#" in caption:
        raise ValueError("Reader explainer: caption must contain complete sentences without hashtags")
    if re.search(r"\b(thoughts|agree|would you use this)\s*\?|\b(like and|tag (a|your)|comment below|comment ['\"]|follow for|save this)\b", caption, re.I):
        raise ValueError("Reader explainer: replace generic engagement bait with a question about the explained trade-off")
    visible = " ".join([*cleaned, caption])
    if re.search(r"\b(risk calculus|bargaining power|analysis in progress|pricing pressure changes margins|guaranteed returns|buy this stock)\b", visible, re.I):
        raise ValueError("Reader explainer: remove generic filler, unexplained jargon or investment instructions")

    support = copy.get("explainer_support")
    if not isinstance(support, list) or not 3 <= len(support) <= 6:
        raise ValueError("Reader explainer: add source-support passages for all three slides")
    referenced = {1: [], 2: [], 3: []}
    evidence, used = [], set()
    for item in support:
        if not isinstance(item, dict):
            raise ValueError("Reader explainer: each support record must be an object")
        slide, article = item.get("slide"), item.get("article")
        if (type(slide) is not int or slide not in referenced or type(article) is not int
                or not 0 <= article < min(5, len(articles))):
            raise ValueError("Reader explainer: invalid slide/article reference")
        source = articles[article]
        fields = [_text(source.get(key)) for key in ("title", "snippet")]
        quote = _text(item.get("quote"))
        if not 4 <= len(quote.split()) <= 70 or not any(quote.casefold() in field.casefold() for field in fields):
            raise ValueError(f"Reader explainer: slide {slide} needs an exact 4–70 word source passage")
        referenced[slide].extend(fields)
        used.add(article)
        evidence.append({"slide": slide, "article": article, "quote": quote})
    if 0 not in used or not all(referenced.values()):
        raise ValueError("Reader explainer: support every slide and include the selected primary article")
    for index, slide in enumerate(cleaned, 1):
        if _numbers(slide) - _numbers(" ".join(referenced[index])):
            raise ValueError(f"Reader explainer: slide {index} contains a numeral absent from its cited source")
    if _numbers(caption) - _numbers(" ".join(text for fields in referenced.values() for text in fields)):
        raise ValueError("Reader explainer: caption contains a numeral absent from the cited sources")
    return {**copy, "slides": cleaned, "caption": caption, "explainer_support": evidence}

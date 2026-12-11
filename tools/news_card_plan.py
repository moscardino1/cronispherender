"""Editorial and timing contracts for the local Tech Files card experiment."""
import os
import re

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr
from typing import Literal

from tools.spoken_text import complete_sentences


class Card(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["headline", "meme", "big_number", "closer"]
    text: StrictStr = Field(min_length=1, max_length=280)
    sentence_indexes: list[StrictInt] = Field(min_length=1)
    still_indexes: list[StrictInt] = Field(default_factory=list, max_length=2)


def active(edition, *, pilot=False):
    return (edition == "tech_files" and pilot is True and os.getenv("NEWS_CARDS") == "1"
            and not os.getenv("GITHUB_ACTIONS") and not os.getenv("GITHUB_EVENT_NAME")
            and os.getenv("PUBLISH_EVENING", "").lower() != "true")


def style_name(style=None):
    style = style if style is not None else os.getenv("NEWS_CARDS_STYLE", "plain")
    if style not in {"plain", "white"}:
        raise ValueError("This local preview uses the approved white card style")
    return "plain"


def scope(sources):
    """The selector's first report names the chosen development."""
    from tools.daily_news_sources import shared_development_words

    lead = sources[0]
    selected, excluded = [lead], []
    lead_anchors = {word.casefold() for word in re.findall(r"\b[A-Z][A-Za-z]+\b", lead["title"])}
    products = re.compile(r"\b([a-z]+)\s+(\d{1,3})\b")
    lead_products = set(products.findall(lead["title"].casefold()))
    for source in sources[1:]:
        shared = shared_development_words(lead, source)
        title_words = re.findall(r"\b\w+\b", source["title"].casefold())
        named = lead_anchors & set(title_words)
        # Same brand alone is common in multi-story pools. Keep corroboration
        # when the titles also share an event detail, or a numbered product.
        material = shared - {"launch", "new", "announce", "tech", "phone", "update"}
        candidate_products = set(products.findall(source["title"].casefold()))
        named_product = bool(lead_products & candidate_products)
        other_model = any(a == b and x != y for a, x in lead_products for b, y in candidate_products)
        supported = named_product or (not other_model and len(material) >= 2 and named)
        (selected if supported else excluded).append(source)
    return tuple(selected), tuple(excluded)


def require_one_story(scenes, selected, excluded):
    """Reject a distinct excluded development, even when brands overlap."""
    from tools.daily_news_sources import headline_words

    selected_text = " ".join(report["title"] + " " + report["text"] for report in selected)
    known = headline_words({"title": selected_text})
    for report in excluded:
        foreign = headline_words(report) - known
        names = re.findall(r"\b[A-Z][\w-]*(?:\s+[A-Z0-9][\w-]*){0,3}\b", report["title"])
        names = [name for name in names if name.lower() not in {"the", "a", "an", "new", "this"}]
        for index, scene in enumerate(scenes):
            text = scene["narration"]
            words = headline_words({"title": text})
            named = any(re.search(rf"\b{re.escape(name)}\b", text, re.I)
                        and not re.search(rf"\b{re.escape(name)}\b", selected_text, re.I) for name in names)
            if named or len(foreign & words) >= 2:
                raise ValueError(f"Scene {index + 1} introduces a second development: {report['title']}")


def default_cards(scenes):
    index = 0
    result = []
    for number, scene in enumerate(scenes):
        sentences = complete_sentences(scene["narration"])
        ending = index + len(sentences)
        kind = "headline" if number == 0 else "closer" if number == len(scenes) - 1 else "big_number"
        text = next((line for line in sentences if kind == "big_number" and re.search(r"\d", line)), sentences[0])
        result.append({"kind": kind, "text": text, "sentence_indexes": list(range(index, ending))})
        index = ending
    return result


def require_distinct_slots(*values):
    seen = set()
    for value in values:
        for sentence in complete_sentences(value) or [value]:
            text = " ".join(sentence.split()).strip(".!?").casefold()
            if text and text in seen:
                raise ValueError("The same sentence appears twice on one card")
            seen.add(text)


def validate_cards(script, *, visual_reference=False):
    raw = script.get("cards")
    if not isinstance(raw, list) or not 3 <= len(raw) <= 5:
        raise ValueError("A card plan needs three to five cards")
    cards = [Card.model_validate(card).model_dump() for card in raw]
    kinds = [card["kind"] for card in cards]
    if (kinds[0] != "headline" or kinds[-1] != "closer"
            or kinds.count("headline") != 1 or kinds.count("closer") != 1 or kinds.count("meme") > 1):
        raise ValueError("Card plan needs one opening, one closer and at most one standalone meme")
    sentences = complete_sentences(script["narration"])
    indexes = [index for card in cards for index in card["sentence_indexes"]]
    if indexes != list(range(len(sentences))):
        raise ValueError("Card sentence indexes must cover narration once, in order")
    if any(index < 0 for card in cards for index in card["still_indexes"]):
        raise ValueError("Card still indexes must be non-negative")
    for card in cards:
        require_distinct_slots(card["text"])
        spoken = [sentences[i] for i in card["sentence_indexes"]]
        if card["kind"] != "meme" and not visual_reference and card["text"] not in [*spoken, " ".join(spoken)]:
            raise ValueError("Card text must match its bound narration")
    return cards


def hot_opening_card(script, claim):
    """Supply visual copy without changing the spoken card or its sentence indexes."""
    from tools.hot_white_canary import FORMAT

    if (script.get("hot_format") != FORMAT or script.get("slot") != "hot"
            or script.get("edition") != "daily_news" or script.get("headline_claim") != claim):
        raise ValueError("Reviewed white-card headline is only for the verified Hot format")
    opening = validate_cards(script)[0]
    return {**opening, "text": claim["text"]}


def can_review_meme(proposal, sources):
    if not isinstance(proposal, dict):
        return False
    from tools.attribution_check import attribution_defects

    text, premise = proposal.get("text"), proposal.get("premise")
    ref = proposal.get("source_id")
    if not isinstance(text, str) or not isinstance(premise, str) or len(premise.split()) < 5:
        return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(text) > 280 or len(lines) != 3 or any(len(line) > 56 or not re.fullmatch(r'[^:]+:\s*["“].+["”]', line) for line in lines):
        return False
    return (any(report["id"] == ref and premise in report["text"] for report in sources)
            and not attribution_defects(text, sources))


def reviewed_cards(script, proposal, verdict):
    cards = default_cards(script["scenes"])
    script.pop("card_meme_review", None)
    if (can_review_meme(proposal, script["sources"]) and verdict.get("meme_supported") is True
            and verdict.get("meme_issues") == []):
        cards[1] = {**cards[1], "kind": "meme", "text": proposal["text"]}
        script["card_meme_review"] = {"supported": True, "proposal": proposal}
    script["cards"] = cards
    validate_cards(script)
    return script


def card_boundaries(script, words, duration):
    from tools.video_briefing import normalized

    starts, offset = {}, 0
    for word in words:
        starts[offset] = word["start"]
        offset += len(normalized(word["text"]))
    offsets, offset = [], 0
    for sentence in complete_sentences(script["narration"]):
        offsets.append(offset)
        offset += len(normalized(sentence))
    boundaries = [0.0]
    for card in script["cards"][1:]:
        stamp = starts.get(offsets[card["sentence_indexes"][0]])
        if stamp is None or not boundaries[-1] < stamp < duration:
            raise ValueError("Card cut lacks a measured sentence boundary")
        boundaries.append(stamp)
    return [*boundaries, duration]

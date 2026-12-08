"""Prefer recent-news variety using existing publication receipts."""
from datetime import datetime
import re

from tools.spoken_text import complete_sentences

COOLDOWN_HOURS = 72
ENTITIES = {
    "nvidia": ("nvidia", "jensen huang", "jensen", "huang"),
    "openai": ("openai", "sam altman", "altman", "chatgpt"),
    "anthropic": ("anthropic", "claude", "dario amodei"),
    "apple": ("apple", "iphone", "ipad", "macbook", "tim cook"),
    "google": ("google", "alphabet", "gemini", "sundar pichai"),
    "microsoft": ("microsoft", "satya nadella", "copilot"),
    "meta": ("meta", "zuckerberg", "instagram", "whatsapp"),
    "amazon": ("amazon", "aws", "jeff bezos", "andy jassy"),
    "tesla": ("tesla", "elon musk", "musk", "spacex", "xai"),
    **{name: (name,) for name in ("samsung", "intel", "amd", "tsmc", "qualcomm", "tiktok", "bytedance")},
}
ENTITY_PATTERNS = {
    name: re.compile(r"\b(?:" + "|".join(map(re.escape, aliases)) + r")\b")
    for name, aliases in ENTITIES.items()
}
TOPICS = {
    "post_quantum_crypto": re.compile(r"encrypt|cryptograph|post-quantum|quantum|cipher|nist\b"),
    "bitcoin_crypto_markets": re.compile(r"bitcoin|ethereum|crypto(?:currency)?\b"),
}
NEW_DEVELOPMENT = re.compile(
    r"\b(?:acquir\w*|acquisition|merger|merges?|ipo|bankrupt\w*|recall\w*|outage|breach\w*|hack\w*"
    r"|bans?|banned|arrest\w*|indict\w*|charged|verdict|ruling|settle\w*|resign\w*|fired|ousted"
    r"|dies|died|layoffs?|earnings|record|stake|invests?|investment)\b", re.I)
DEVELOPMENT_STEMS = (
    "acqui", "merg", "bankrupt", "recall", "breach", "hack", "ban", "arrest",
    "indict", "settl", "resign", "die", "layoff", "invest",
)


def subjects(title):
    title = (title or "").lower()
    return {name for name, pattern in (ENTITY_PATTERNS | TOPICS).items() if pattern.search(title)}


def _recent_matches(title, recent_stories, now):
    wanted = subjects(title)
    if not wanted or not COOLDOWN_HOURS:
        return
    for record in recent_stories:
        if record.get("state") != "published":
            continue
        try:
            timestamp = record["published_at"]
            if timestamp.endswith("Z"):
                timestamp = timestamp[:-1] + "+00:00"
            stamp = datetime.fromisoformat(timestamp)
            if stamp.utcoffset() is None:
                continue
            age = (now - stamp).total_seconds() / 3600
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            continue
        if not 0 <= age < COOLDOWN_HOURS:
            continue
        sentences = complete_sentences(record.get("narration") or "")
        text = f"{record.get('title') or ''} {sentences[0] if sentences else ''}"
        shared = wanted & subjects(text)
        if shared:
            yield shared, age, text


def _latest_ages(matches):
    result = {}
    for shared, age, _ in matches:
        for subject in shared:
            result[subject] = min(result.get(subject, age), age)
    return result


def cooled_subjects(source, recent_stories, now):
    return _latest_ages(_recent_matches(source.get("title"), recent_stories, now))


def _development_words(text):
    words = NEW_DEVELOPMENT.findall(text.lower())
    return {next((stem for stem in DEVELOPMENT_STEMS if word.startswith(stem)), word) for word in words}


def entity_cooled(source, recent_stories, now):
    if not COOLDOWN_HOURS or source.get("forced") is True:
        return False, ""
    title = source.get("title") or ""
    matches = list(_recent_matches(title, recent_stories, now))
    if not matches:
        return False, ""
    new_words = _development_words(title)
    if new_words and new_words - _development_words(" ".join(text for _, _, text in matches)):
        return False, "new development"
    shared = _latest_ages(matches)
    return True, f"{sorted(shared)} covered {min(shared.values()):.0f}h ago"

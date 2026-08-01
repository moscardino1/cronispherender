from __future__ import annotations

import re

_DANGLING_WORDS = {
    "a", "ad", "al", "alla", "allo", "ai", "agli", "con", "da", "dal",
    "dalla", "dello", "dei", "del", "della", "di", "e", "il", "in",
    "la", "le", "lo", "ma", "mentre", "nel", "nella", "o", "oppure", "per",
    "prima", "quando", "se", "senza", "su", "sul", "tra", "un", "una", "verso",
}

_ITALIAN_MARKERS = {
    "che", "con", "come", "cosa", "cambia", "conta", "della", "dello",
    "delle", "degli", "del", "dei", "di", "il", "la", "le", "lo", "nel",
    "nella", "per", "perche", "perché", "potere", "mercato", "capitale",
    "rischio", "tecnologia", "modello", "modelli", "sicurezza", "domanda",
}

_ENGLISH_MARKERS = {
    "after", "amid", "against", "as", "at", "backed", "companies", "deal",
    "during", "from", "growth", "hacked", "into", "market", "officials",
    "over", "reported", "reports", "safety", "said", "says", "sales",
    "tests", "the", "to", "under", "with", "while",
}


def title_quality_error(title: str) -> str:
    title = re.sub(r"\s+", " ", str(title)).strip(" .,:;")
    if not title:
        return "titolo vuoto."

    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]+", title)
    if not words:
        return "titolo senza parole."

    english_error = _likely_english_error(title, words)
    if english_error:
        return english_error

    fragment_error = terminal_fragment_error(title, field="titolo")
    if fragment_error:
        return fragment_error

    for word in words:
        if _has_broken_mixed_case(word):
            return f"titolo con maiuscole/minuscole corrotte: '{word}'."

    return ""


def terminal_fragment_error(text: str, *, field: str = "testo") -> str:
    cleaned = re.sub(r"\s+", " ", str(text)).strip()
    if not cleaned:
        return ""
    if re.search(r"[,;:/-]\s*$", cleaned):
        return f"{field} tronco: finisce con punteggiatura aperta."
    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]+", cleaned)
    if not words:
        return ""
    last_word = words[-1]
    last = last_word.lower()
    if last in _DANGLING_WORDS and not _is_preserved_acronym(last_word):
        return f"{field} tronco: finisce con '{words[-1]}'."
    if len(words) >= 2 and words[-2].lower() in _DANGLING_WORDS and re.fullmatch(r"\d+", words[-1]):
        return f"{field} tronco: finisce con '{words[-2]} {words[-1]}'."
    if re.search(r":\s*(?:il|la|lo|un|una|del|della|di|nel|al|alla)\s+\d+\s*$", cleaned, re.IGNORECASE):
        return f"{field} tronco dopo i due punti."
    return ""


def _likely_english_error(title: str, words: list[str]) -> str:
    if re.search(r"\b[A-Za-z0-9&.-]+'s\b", title):
        return "titolo in inglese/non tradotto."
    normalized = [word.lower() for word in words]
    english_hits = {word for word in normalized if word in _ENGLISH_MARKERS}
    italian_hits = {word for word in normalized if word in _ITALIAN_MARKERS}
    if len(english_hits) >= 2 and len(italian_hits) <= 1:
        return "titolo in inglese/non tradotto."
    if len(english_hits) >= 3:
        return "titolo in inglese/non tradotto."
    return ""


def _is_preserved_acronym(word: str) -> bool:
    return bool(re.fullmatch(r"[A-Z]{2,}", word))


def safe_title(title: str, *, rules: dict[str, int], fallback: str, generic_fallback: str) -> str:
    for candidate in (title, fallback, generic_fallback, "Segnali in convergenza"):
        if title_quality_error(candidate):
            continue
        cleaned = _trim_to_rules(_normalize_title_case(candidate), rules)
        if not _title_violates_rules(cleaned, rules) and not title_quality_error(cleaned):
            return cleaned
    return "Segnali in convergenza"


def _has_broken_mixed_case(word: str) -> bool:
    if len(word) < 4 or not any(ch.isalpha() for ch in word):
        return False
    if word.isupper() or word.islower() or word.istitle():
        return False
    if word in {"iPhone", "eBay", "OpenAI", "ChatGPT", "DeepMind", "YouTube", "GitHub", "Nvidia"}:
        return False
    if re.fullmatch(r"[A-Z][a-z]{2,}(?:[A-Z][a-z0-9]+)+", word):
        return False
    letters = [ch for ch in word if ch.isalpha()]
    uppercase_after_lower = any(
        letters[index].isupper() and any(prev.islower() for prev in letters[:index])
        for index in range(1, len(letters))
    )
    prefix = re.match(r"^[A-ZÀ-Ö]{2,}", word)
    uppercase_prefix = len(prefix.group(0)) if prefix else 0
    return uppercase_after_lower or uppercase_prefix >= 2


def _normalize_title_case(title: str) -> str:
    title = re.sub(r"\s+", " ", str(title)).strip(" .,:;")
    if not title:
        return title
    return " ".join(_normalize_word(word, index == 0) for index, word in enumerate(title.split())).strip(" .,:;")


def _normalize_word(word: str, first: bool) -> str:
    stripped = word.strip(" .,:;")
    preserved = {"AI", "IA", "UE", "USA", "Fed", "BCE", "CEO", "IPO", "GPU", "LLM", "OpenAI", "ChatGPT"}
    if stripped in preserved:
        return stripped
    lowered = stripped.lower()
    if not first:
        return lowered
    return lowered[:1].upper() + lowered[1:]


def _trim_to_rules(title: str, rules: dict[str, int]) -> str:
    max_words = int(rules.get("max_words", 8))
    max_chars = int(rules.get("max_chars", 56))
    words = title.split()
    if len(words) > max_words:
        title = " ".join(words[:max_words]).strip(" .,:;")
    if len(title) > max_chars:
        title = title[:max_chars].rsplit(" ", 1)[0].strip(" .,:;") or title[:max_chars].strip(" .,:;")
    return title


def _title_violates_rules(title: str, rules: dict[str, int]) -> bool:
    words = re.findall(r"\w+", title)
    return (
        len(words) < int(rules.get("min_words", 2))
        or len(words) > int(rules.get("max_words", 8))
        or len(title) < int(rules.get("min_chars", 8))
        or len(title) > int(rules.get("max_chars", 56))
    )

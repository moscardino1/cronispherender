"""Conservative sentence boundaries for speech, never visual character limits."""
import re

_DOT = "\ue000"
_ABBREVIATIONS = re.compile(r"\b(?:(?:[A-Za-z]\.){2,}|(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|Inc|Corp|Ltd|St|vs|etc)\.)", re.I)
_NEW_SENTENCE = re.compile(r"\s+(?:The|This|That|These|Those|It|They|But|Meanwhile|However|Instead|Investors|We)\b")


def complete_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    def protect(match):
        value = match[0].replace(".", _DOT)
        # Acronyms can also end a sentence; be conservative at an ambiguous
        # capital ("U.S. Treasury" is not two sentences).
        if match.end() == len(text) or _NEW_SENTENCE.match(text[match.end():]):
            value = value[:-1] + "."
        return value
    protected = _ABBREVIATIONS.sub(protect, text)
    sentences = []
    for raw in re.split(r"(?<=[.!?])\s+", protected):
        part = raw.replace(_DOT, ".").strip()
        if not part.endswith((".", "!", "?")) or "…" in part or "..." in part:
            continue
        if re.search(r"\b(wil|will|would|could|should|the|and|or|to|with|of)\s*[.!?]+$", part, re.I):
            continue
        if re.match(r"(?:will|would|could|should)\s+(?:the|this|that|these|those|an?|upcoming)\b", part, re.I) and not part.endswith("?"):
            continue
        sentences.append(part)
    return sentences

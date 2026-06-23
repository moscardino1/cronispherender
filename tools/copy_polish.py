from __future__ import annotations

import re


def normalize_brand_name(text: str) -> str:
    return re.sub(r"cronosphere", "Cronisphere", str(text), flags=re.IGNORECASE)


def polish_social_text(text: str, strip_final_period: bool = False) -> str:
    """Remove mechanical punctuation artifacts without rewriting the copy."""
    text = normalize_brand_name(text)
    text = re.sub(r"\s+([,;:?!\.])", r"\1", text)
    text = re.sub(r"([?!])\s*\.+", r"\1", text)
    text = re.sub(r"\.{2,}", ".", text)
    text = re.sub(r"([?!]){2,}", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    if strip_final_period:
        text = re.sub(r"\.(?=(?:[\"')\]]*)$)", "", text).rstrip()
    return text

"""Shared runtime budget for the three daily portrait Reel formats."""
from __future__ import annotations

import math

OPENING_SECONDS = 3.0  # Silent cover; the complete narrated body follows.
FOLLOW_SECONDS = 2.0
CREDITS_SECONDS = 4.0
MAX_TOTAL_SECONDS = 80.0
# Leave room for AAC/frame rounding when the final cards are appended.
MAX_NARRATION_SECONDS = MAX_TOTAL_SECONDS - OPENING_SECONDS - FOLLOW_SECONDS - CREDITS_SECONDS - .2
MIN_NARRATION_SECONDS = 20.0
TARGET_NARRATION_SECONDS = 51.0  # About 60 seconds including opening and ending.
TARGET_WORDS = 125
# Writing estimates are not duration measurements. A small margin avoids
# discarding a complete draft over a few words; recorded/exported time stays hard.
MAX_WORDS = 180
MAX_OPENING_WORDS = 24
MAX_SENTENCE_WORDS = 36
MAX_NUMERICAL_FACTS = 4


def require_reel_runtime(duration, narration_duration, *, minimum_narration=3.0, opening_seconds=0.0):
    """Check measured media, never a word estimate or the claimed quality flag."""
    limit = MAX_TOTAL_SECONDS - FOLLOW_SECONDS - CREDITS_SECONDS - opening_seconds - .2
    if (any(type(value) not in (int, float) or not math.isfinite(value)
            for value in (duration, narration_duration))
            or not minimum_narration <= narration_duration <= limit
            or not narration_duration <= duration <= MAX_TOTAL_SECONDS):
        raise ValueError(
            f"Reel must be at most {MAX_TOTAL_SECONDS:g} seconds including cover, follow card and credits; "
            f"narration must last {minimum_narration:g}–{limit:g} seconds")

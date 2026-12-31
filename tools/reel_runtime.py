"""Shared runtime budget for the three daily portrait Reel formats."""
from __future__ import annotations

import math

OPENING_SECONDS = 0.0  # Story footage and narration start immediately.
FOLLOW_SECONDS = 2.0
CREDITS_SECONDS = 4.0
TARGET_WORDS = 125
# Writing estimates are not measured duration limits.
MAX_WORDS = 180
WORD_BUDGETS = {"origins": {"min": 90, "target": 145, "max": 200}}
MAX_OPENING_WORDS = 24
MAX_OPENING_CHARACTERS = 180
MAX_SENTENCE_WORDS = 36
MAX_NUMERICAL_FACTS = 4
def require_reel_runtime(duration, narration_duration, *, minimum_narration=3.0, opening_seconds=0.0, series=None):
    """Check timing is coherent without imposing an editorial duration cap.

    The extra keyword arguments remain accepted for callers and saved reviews.
    """
    if (any(type(value) not in (int, float) or not math.isfinite(value)
            for value in (duration, narration_duration))
            or not 0 < narration_duration <= duration):
        raise ValueError("Reel and narration durations must be finite, positive, and consistent")

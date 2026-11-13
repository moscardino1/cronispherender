import math

import pytest

from tools.reel_runtime import require_reel_runtime


@pytest.mark.parametrize("total,narration", [(36, 30), (50, 44), (59.8, 53.8), (70, 64), (79.8, 73.8), (120, 114)])
def test_full_reel_accepts_longer_explanation_with_room_for_both_cards(total, narration):
    require_reel_runtime(total, narration)


@pytest.mark.parametrize("total,narration", [
    (0, 0), (-1, 1), (50, 51), (math.inf, 44), (50, math.nan),
])
def test_measured_total_and_narration_are_bounded(total, narration):
    with pytest.raises(ValueError, match="finite, positive, and consistent"):
        require_reel_runtime(total, narration)


def test_legacy_opening_metadata_does_not_impose_a_duration_cutoff():
    require_reel_runtime(79.8, 70.8, opening_seconds=3)
    require_reel_runtime(79.8, 73.8, opening_seconds=0)
    require_reel_runtime(79.8, 73.8, opening_seconds=3)

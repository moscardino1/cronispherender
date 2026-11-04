import math

import pytest

from tools.reel_runtime import require_reel_runtime


@pytest.mark.parametrize("total,narration", [(36, 30), (50, 44), (59.8, 53.8), (70, 64), (79.8, 73.8)])
def test_full_reel_accepts_longer_explanation_with_room_for_both_cards(total, narration):
    require_reel_runtime(total, narration)


@pytest.mark.parametrize("total,narration", [
    (80.01, 73.8), (80.1, 74.1), (50, 51), (math.inf, 44), (50, math.nan),
])
def test_measured_total_and_narration_are_bounded(total, narration):
    with pytest.raises(ValueError, match="at most 80 seconds"):
        require_reel_runtime(total, narration)

import pytest

from tools.tech_video_review import require_frame_verdict, VisualPlanRejected
from tools.test_tech_video_pipeline import frame_verdict


@pytest.mark.parametrize('area,passed', [(0.031, True), (0.029, False)])
def test_subject_area_threshold_has_hard_floor(area, passed):
    verdict = frame_verdict()
    for evidence in verdict['evidence']:
        evidence['subject_box'] = [0, 0, 0.1, area / 0.1]
    if passed:
        require_frame_verdict(verdict, [1, 4, 7], 0, stage='source')
    else:
        with pytest.raises(VisualPlanRejected, match='small background'):
            require_frame_verdict(verdict, [1, 4, 7], 0, stage='source')

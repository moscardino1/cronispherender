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


@pytest.mark.parametrize('length,total,expected', [(11, 110, False), (30, 110, True)])
def test_copied_run_thresholds(length, total, expected):
    from tools.evening_script import copied_run_diagnostics, classify_copied_runs
    from tools.tech_video_editor import policy
    source = [f'copy{i}' for i in range(length)]
    spoken = source + [f'original{i}' for i in range(total-length)]
    windows = {tuple(source[i:i+10]) for i in range(len(source)-9)}
    result = copied_run_diagnostics(spoken, windows)
    rules = policy()
    blocks = result['covered_fraction'] >= rules['copied_run_block_fraction'] or result['longest_run'] >= rules['copied_run_block_tokens']
    assert blocks is expected
    assert classify_copied_runs(result, rules)[0] == ('issue' if expected else 'warning')
    assert result['longest_run'] == length


def test_disjoint_copied_runs_can_block_on_coverage_alone():
    from tools.evening_script import copied_run_diagnostics
    source = [f'copy{i}' for i in range(20)] + ['separator'] + [f'copy{i}' for i in range(20, 40)]
    spoken = source[:20] + [f'original{i}' for i in range(60)] + source[-20:]
    windows = {tuple(source[i:i+10]) for i in range(len(source)-9)}
    result = copied_run_diagnostics(spoken, windows)
    assert result['covered_fraction'] == .4 and result['longest_run'] == 20

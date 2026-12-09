from copy import deepcopy
import json
from unittest.mock import patch

import pytest

from tests.test_origins_writer_validators import writer_example
from tools import tech_video_editor as editor

DEFINITION = "A transistor is a semiconductor device."
CURIOSITY = "A transistor does more than switch electrical signals."
WARNING = "::warning::Origins hook style"


@pytest.mark.parametrize("last_weak", [True, False])
def test_only_final_origins_hook_style_is_advisory(last_weak, tmp_path, capsys):
    original, strong, verdict = writer_example("transistor")
    weak = deepcopy(strong)
    weak["scenes"][0]["narration"] = weak["scenes"][0]["narration"].replace(CURIOSITY, DEFINITION)
    responses = [deepcopy(weak), deepcopy(weak), weak if last_weak else strong, verdict]
    with patch("tools.openrouter_client.review_json", side_effect=responses) as model:
        episode, report = editor.prepare_episode(original, tmp_path)
    assert model.call_count == 4
    for call in model.call_args_list[1:3]:
        assert editor.HOOK_CORRECTION in json.loads(call.kwargs["user"])["corrections"]
    assert (WARNING in capsys.readouterr().out) == last_weak
    if last_weak:
        assert report["warnings"] == [{"check": "origins_hook_style", "opening": DEFINITION}]
        assert episode["scenes"][0]["narration"].startswith(DEFINITION)
    else:
        assert "warnings" not in report
        assert episode["scenes"][0]["narration"].startswith(CURIOSITY)
    editor.require_prepared_episode(original, episode, report)
    assert json.loads((tmp_path / "editorial_plan.json").read_text())["review"] == report


def test_final_weak_hook_still_requires_successful_fact_review(tmp_path, capsys):
    original, weak, verdict = writer_example("transistor")
    weak["scenes"][0]["narration"] = weak["scenes"][0]["narration"].replace(CURIOSITY, DEFINITION)
    verdict.update(supported=False, issues=[
        {"scene": 0, "field": "narration", "quote": DEFINITION, "defect": "Unsupported claim in the hook"},
    ])
    with patch("tools.openrouter_client.review_json", side_effect=[deepcopy(weak) for _ in range(3)] + [verdict]) as model:
        with pytest.raises(RuntimeError, match="Editorial review rejected"):
            editor.prepare_episode(original, tmp_path)
    assert model.call_count == 4
    assert not (tmp_path / "editorial_plan.json").exists()
    assert WARNING not in capsys.readouterr().out

from copy import deepcopy
import json
from unittest.mock import patch

import pytest

from tests.test_origins_writer_validators import writer_example
from tools import tech_video_editor as editor
from tools.tech_history import load_catalog

WIKIPEDIA = {"source_basis": "wikipedia_snapshot_v1"}
PREVIOUS_POLICY = "10e4edac52acb1e6d33d14bc24456fb2242e04afa39ac66bf6145eca1c337abf"


@pytest.mark.parametrize("title,hook", [
    ("Headphones", "Headphones let a single user listen to an audio source privately."),
    ("Lithium-ion battery (technology)", "A lithium-ion battery stores energy through the reversible intercalation of lithium ions into solid electrodes."),
    ("Encryption", "A handwritten note written in clear language is the plaintext."),
    ("Encryption", "Encryption refers to turning text into code."),
    ("Encryption", "It is used with AI."),
    ("Telephone", "In 1876 Alexander Graham Bell received a patent that eventually allowed voice signals to travel across networks to distant households."),
])
def test_rejects_definition_or_missing_hook(title, hook):
    with pytest.raises(editor.HookStyleError, match="at most 14 words"):
        editor.require_curiosity_hook([{"narration": hook}], {**WIKIPEDIA, "title": title})


@pytest.mark.parametrize("hook", [
    "In 1876 Alexander Graham Bell received his first US telephone patent.",
    "Your headphones have a Viking name.",
    "Why did early cameras save photos onto cassette tape?",
    "Could early cameras save photos onto cassette tape?",
    "The early device failed before its second design.",
])
def test_accepts_specific_short_hook(hook):
    editor.require_curiosity_hook([{"narration": hook}], {**WIKIPEDIA, "title": "Telephone"})


def test_curated_catalog_and_scandals_skip_deterministic_hook_check():
    episodes = load_catalog()["episodes"]
    assert len(episodes) == 25
    assert editor.require_curiosity_hook([], episodes[0]) is None
    assert editor.require_curiosity_hook([], {"series": "Tech Scandals"}) is None


def test_definition_triggers_one_corrected_draft_and_then_review(tmp_path):
    original, corrected, verdict = writer_example('transistor')
    first = deepcopy(corrected)
    first['scenes'][0]['narration'] = first['scenes'][0]['narration'].replace(
        "A transistor does more than switch electrical signals.", "A transistor is a semiconductor device.")
    with patch("tools.openrouter_client.review_json", side_effect=[first, corrected, verdict]) as writer:
        episode, report = editor.prepare_episode(original, tmp_path)
    assert writer.call_count == 3 and report["attempt"] == 2
    assert json.loads(writer.call_args_list[1].kwargs["user"])["corrections"] == [editor.HOOK_CORRECTION]
    assert writer.call_args_list[2].kwargs["exclude_models"] == ["writer/free"]
    editor.require_curiosity_hook(episode["scenes"], original)


def test_style_is_not_reapplied_when_validating_prepared_episode(tmp_path):
    original, draft, verdict = writer_example('transistor')
    draft["scenes"][0]["narration"] = draft["scenes"][0]["narration"].replace(
        "A transistor does more than switch electrical signals.", "A transistor is a semiconductor device.")
    with patch.object(editor, "require_curiosity_hook"), \
         patch("tools.openrouter_client.review_json", side_effect=[draft, verdict]):
        episode, report = editor.prepare_episode(original, tmp_path)
    with pytest.raises(editor.HookStyleError):
        editor.require_curiosity_hook(episode["scenes"], original)
    editor.require_prepared_episode(original, episode, report)


def test_prior_policy_checkpoint_must_get_new_approval(tmp_path):
    original, draft, verdict = writer_example('transistor')
    with patch("tools.openrouter_client.review_json", side_effect=[deepcopy(draft), verdict]):
        editor.prepare_episode(original, tmp_path)
    cache = tmp_path / "editorial_plan.json"
    old = json.loads(cache.read_text())
    old["review"]["policy_sha256"] = PREVIOUS_POLICY
    cache.write_text(json.dumps(old))
    assert editor.policy_digest() != PREVIOUS_POLICY
    with patch("tools.openrouter_client.review_json", side_effect=[deepcopy(draft), verdict]) as model:
        _, approval = editor.prepare_episode(original, tmp_path)
    assert model.call_count == 2
    assert approval["policy_sha256"] == editor.policy_digest()

from copy import deepcopy
from datetime import date
from io import BytesIO
import json
from unittest.mock import Mock, patch
import zipfile

import pytest
from PIL import Image

from tools.tech_history import load_catalog
from tools.tech_video_editor import (digest, policy_digest, prepare_episode, require_editor_verdict,
    require_prepared_episode, validate_scenes, VERSION)
from tools.tech_video_review import (VisualPlanRejected, require_frame_verdict, review_frames, sample_sheet)
from tools.tech_video_queue import artifact_name, extract_ready, restore_ready


@pytest.fixture
def edited():
    original = load_catalog()["episodes"][0]
    original["scenes"][1]["narration"] += (" The coffee pot was downstairs, and the camera showed its picture"
                                         " to researchers at their computer screens.")
    original["scenes"][2]["narration"] += (" The network camera appeared in 1991, before it was later"
                                         " connected to the Web.")
    original["share_reason"] = "The camera let researchers check coffee availability without leaving their desks."
    episode = deepcopy(original)
    for index, scene in enumerate(episode["scenes"]):
        scene["headline"] = "Checking the coffee pot"
        variants = [("brewing", "pouring", "close up"), ("pouring", "close up", "brewing"),
                    ("close up", "brewing", "pouring")][index]
        scene["visual_queries"] = [[f"coffee pot {v}", ["coffee"]] for v in variants]
        scene["visual_contract"] = {"must_show": "A clearly visible coffee pot", "reject": ["empty offices"], "context": "illustrative"}
    episode["visual_queries"] = episode["scenes"][0]["visual_queries"]
    verdict = {"supported": True, "clear": True, "specific_hook": True, "concrete_payoff": True,
        "filmable": True, "adds_non_obvious_detail": True, "issues": [], "_review_model": "fixture/free",
        "scene_evidence": [{"scene": i, "fact_indices": [1]} for i, s in enumerate(original["scenes"])]}
    report = {"version": VERSION, "passed": True, "original_sha256": digest(original),
              "episode_sha256": digest(episode), "policy_sha256": policy_digest(), "verdict": verdict}
    return original, episode, report


def frame_verdict(times=(1, 4, 7)):
    return {"scene": 0, "score": 4, "subject_visible": True, "contradiction": False,
            "synthetic_or_still": False, "text_readable": True,
            "evidence": [{"at_seconds": t, "observation": "A compact cassette spinning inside a tape player",
                          "subject_box": [.1, .3, .9, .7]} for t in times]}


@pytest.mark.parametrize("change", ["identity", "source", "policy", "script"])
def test_prepared_edit_cannot_change_protected_facts_or_reuse_stale_review(edited, change):
    original, episode, report = edited
    require_prepared_episode(original, episode, report)
    if change == "identity":
        episode["id"] = "another-story"
    elif change == "source":
        episode["source"]["url"] = "https://unreviewed.example/"
    elif change == "policy":
        report["policy_sha256"] = "old"
    else:
        episode["scenes"][0]["narration"] = episode["scenes"][0]["narration"].replace("1991", "2001")
    with pytest.raises(ValueError):
        require_prepared_episode(original, episode, report)


def test_automatic_plan_cannot_replace_scene_subject_with_another_device(edited):
    original, episode, report = edited
    episode["scenes"][2]["visual_queries"] = [[f"camera {v}", ["camera"]]
                                             for v in ("close up", "in hand", "on table")]
    report["episode_sha256"] = digest(episode)
    with pytest.raises(ValueError, match="original scene's subject anchor|name its searched subject"):
        require_prepared_episode(original, episode, report)


def test_wikipedia_visual_subject_clarification_keeps_original_requirement(edited):
    from tools.tech_video_editor import clarify_shared_subject
    scenes = deepcopy(edited[1]["scenes"])
    scenes[0]["visual_contract"]["must_show"] = "A working kitchen appliance shown close up"
    with pytest.raises(ValueError, match="name its searched subject"):
        validate_scenes(scenes)
    clarify_shared_subject(scenes)
    assert "working kitchen appliance" in scenes[0]["visual_contract"]["must_show"]
    assert "coffee" in scenes[0]["visual_contract"]["must_show"]
    validate_scenes(scenes)
    scenes[0]["visual_contract"]["must_show"] = "one observable object/action; plausible licensed stock"
    clarify_shared_subject(scenes)
    with pytest.raises(ValueError, match="schema placeholder"):
        validate_scenes(scenes)


def test_longer_clear_opening_does_not_fail_an_arbitrary_word_limit(edited):
    scenes = deepcopy(edited[1]["scenes"])
    scenes[0]["narration"] = ("The first camera showed researchers whether the coffee pot was empty before they walked across the building. "
                              "It sent pictures over a network.")
    validate_scenes(scenes)


def test_dns_archived_drafts_enforce_caption_sentence_floor():
    from pathlib import Path
    from tools.tech_video_editor import CaptionStructureError, require_caption_sentence_floor
    from tools.post_contract import caption
    from tools.brand import first_sentence
    drafts = json.loads((Path(__file__).resolve().parents[1] / 'tests/fixtures/origins_dns_45307275941_narrations.json').read_text())
    def make_caption(scenes):
        return caption(first_sentence(scenes[0]['narration']), [s['narration'] for s in scenes],
                       'This naming service helps people reach online resources.', 'What should we explore next?', ['Wikipedia'])
    for scenes in drafts[:2]:
        require_caption_sentence_floor(scenes)
        make_caption(scenes)
    with pytest.raises(CaptionStructureError, match='three after the opening hook'):
        require_caption_sentence_floor(drafts[2])
    with pytest.raises(ValueError, match='three or four short fact paragraphs'):
        make_caption(drafts[2])
    drafts[2][0]['narration'] += ' DNS translates memorable names into numeric IP addresses.'
    require_caption_sentence_floor(drafts[2])
    make_caption(drafts[2])


def test_last_structure_failure_gets_one_repair_then_independent_review(edited, tmp_path):
    from tools import tech_video_editor as editor
    original, episode, report = edited
    scenes = deepcopy(episode['scenes'])
    from tools.spoken_text import complete_sentences
    for scene in scenes:
        scene['narration'] = complete_sentences(scene['narration'])[0]
    draft = {'scenes': scenes, 'share_reason': episode['share_reason'], '_review_model': 'writer/free'}
    addition = 'The camera sent pictures over a network.'
    actual_policy = editor.policy()
    actual_policy['max_script_attempts'] = 1
    with patch.object(editor, 'policy', return_value=actual_policy), \
         patch.object(editor, 'validate_scenes'), patch.object(editor, 'require_visual_subjects'), \
         patch.object(editor, 'require_factual_ceiling'), patch.object(editor, 'require_supported_reason'), \
         patch.object(editor, 'require_editor_verdict') as review_gate, \
         patch('tools.tech_history.build_caption') as caption_gate, \
         patch('tools.openrouter_client.review_json', side_effect=[draft, {'sentence': addition}, report['verdict']]) as model:
        result, _ = prepare_episode(original, tmp_path, correction='Keep the same story')
    assert result['scenes'][0]['narration'] == scenes[0]['narration'] + ' ' + addition
    assert [s['narration'] for s in result['scenes'][1:]] == [s['narration'] for s in scenes[1:]]
    assert model.call_count == 3 and review_gate.called and caption_gate.called
    editor.require_caption_sentence_floor(result['scenes'])


def test_unusable_wikipedia_searches_are_replaced_without_changing_the_subject(edited):
    from tools.tech_video_editor import repair_footage_queries
    scenes = deepcopy(edited[1]["scenes"])
    scene = scenes[0]
    scene["visual_queries"][0][0] = "coffee animation"
    scene["visual_queries"][1][0] = "coffee diagram"
    repair_footage_queries(scenes)
    assert all("coffee" in q and not ("animation" in q or "diagram" in q)
               for q, _ in scene["visual_queries"])
    assert all(anchors == ["coffee"] for _, anchors in scene["visual_queries"])
    validate_scenes(scenes)
    scene["visual_queries"] = [[f"animation {suffix}", ["animation"]]
                               for suffix in ("close up", "in use", "example")]
    repair_footage_queries(scenes)
    validate_scenes(scenes)  # The named coffee-pot contract repairs the bad anchor.


def test_single_subject_string_is_normalized_without_rewriting_supported_speech(edited):
    from tools.tech_video_editor import repair_footage_queries
    _, episode, _ = edited
    scenes = episode["scenes"]
    before = deepcopy(scenes)
    for scene in scenes:
        for plan in scene["visual_queries"]:
            plan[1] = plan[1][0]
    repair_footage_queries(scenes)
    assert scenes == before
    validate_scenes(scenes)


@pytest.mark.parametrize("mutation", ["made_up_quote", "missing_scene", "string_boolean", "negative"])
def test_editor_needs_real_evidence_and_explicit_approval(edited, mutation):
    original, _, report = edited
    verdict = report["verdict"]
    if mutation == "made_up_quote":
        verdict["scene_evidence"][0]["fact_indices"] = [999999]
    elif mutation == "missing_scene":
        verdict["scene_evidence"].pop()
    elif mutation == "string_boolean":
        verdict["supported"] = "true"
    else:
        verdict["clear"] = False
    with pytest.raises(ValueError):
        require_editor_verdict(verdict, original)


def test_rejected_editor_draft_is_revised_and_cached_only_after_review(edited, tmp_path):
    original, episode, report = edited
    for scene in original["scenes"]:
        scene["headline"] = "Checking the coffee pot"
    draft = {"scenes": episode["scenes"], "_review_model": "writer/free"}
    bad = {**deepcopy(report["verdict"]), "concrete_payoff": False, "issues": [{
        "scene": 2, "field": "narration", "quote": original["scenes"][2]["narration"],
        "defect": "Final sentence needs a concrete payoff"}]}
    with patch("tools.openrouter_client.review_json", side_effect=[draft, bad, draft, report["verdict"]]) as model:
        result, approval = prepare_episode(original, tmp_path, correction="Improve the concrete payoff")
    assert approval["attempt"] == 2
    assert "corrections" in model.call_args_list[2].kwargs["user"]
    assert model.call_args_list[3].kwargs["exclude_models"] == ["writer/free"]
    with patch("tools.openrouter_client.review_json") as unused:
        assert prepare_episode(original, tmp_path)[0] == result
    unused.assert_not_called()


def test_longer_origin_can_explain_all_beats_without_overwriting_the_reviewed_subjects(edited, tmp_path):
    original, episode, report = edited
    passages = [
        "A famous early webcam watched a coffee pot. Cambridge researchers wanted to avoid walking downstairs to find it empty. The camera was already on a local network in 1991.",
        "They pointed a camera at the pot and sent its picture to their computer screens. The image refreshed about three times a minute. Researchers could check the pot from their desks before walking downstairs.",
        "This network camera existed before its Web connection. It showed a periodically refreshed picture rather than a continuous stream. It was later connected to the Web so the image could be viewed there.",
    ]
    for scene, passage in zip(episode["scenes"], passages):
        scene["narration"] = passage
    draft = {"scenes": episode["scenes"], "_review_model": "writer/free"}
    with patch("tools.openrouter_client.review_json", side_effect=[draft, report["verdict"]]) as model:
        result, approval = prepare_episode(original, tmp_path, correction="Explain the reviewed mechanism more fully")
    assert 90 <= sum(len(s["narration"].split()) for s in result["scenes"]) <= 200
    assert [s["narration"] for s in result["scenes"]] == passages
    assert model.call_count == 2
    require_prepared_episode(original, result, approval)
    for scene, source in zip(result["scenes"], original["scenes"]):
        assert scene["visual_queries"] == source["visual_queries"]


def test_short_instant_camera_catalog_story_is_expanded_and_reviewed(tmp_path):
    original = next(e for e in load_catalog()["episodes"] if e["id"] == "instant-camera-question")
    verdict = {"supported": True, "clear": True, "specific_hook": True, "concrete_payoff": True,
        "filmable": True, "adds_non_obvious_detail": True, "issues": [], "_review_model": "reviewer/free",
        "scene_evidence": [{"scene": i, "fact_indices": [1]} for i, s in enumerate(original["scenes"])]}
    scenes = deepcopy(original['scenes'])
    scenes[0]['narration'] += ' Land later recalled the question from the family vacation in 1943.'
    scenes[1]['narration'] += ' He envisioned combining photographic processing into a self-contained system.'
    scenes[2]['narration'] += ' Contemporaneous records also describe his earlier thinking about the process.'
    draft = {'scenes': scenes, 'share_reason': 'Instant photography avoided a separate wait for processing.', '_review_model': 'writer/free'}
    with patch("tools.openrouter_client.review_json", side_effect=[draft, verdict]) as review:
        result, approval = prepare_episode(original, tmp_path)
    assert review.call_count == 2
    assert [s["narration"] for s in result["scenes"]] == [s["narration"] for s in scenes]
    assert approval["writer_model"] == "writer/free"
    require_prepared_episode(original, result, approval)


@pytest.mark.parametrize("issue", [
    "Opening has no familiar object",
    {"scene": 0, "field": "narration", "quote": "Seven firms", "defect": "Opening lacks an object"},
    {"scene": 0, "field": "narration", "quote": "Checking the coffee pot", "defect": "Headline mistaken for spoken text"},
])
def test_ungrounded_critic_retries_another_reviewer_without_rewriting_the_catalog(edited, tmp_path, issue):
    original, episode, report = edited
    for scene in original["scenes"]:
        scene["headline"] = "Checking the coffee pot"
    bad = {**deepcopy(report["verdict"]), "specific_hook": False, "issues": [issue], "_review_model": "unreliable/free"}
    reason = {"share_reason": original["share_reason"]}
    with patch("tools.openrouter_client.review_json", side_effect=[reason, bad, report["verdict"]]) as model:
        result, approval = prepare_episode(original, tmp_path)
    assert model.call_count == 3
    assert model.call_args_list[2].kwargs["exclude_models"] == ["source-reviewed-catalog", "unreliable/free"]
    assert all(a["narration"] == b["narration"] for a, b in zip(result["scenes"], original["scenes"]))
    assert approval["writer_model"] == "source-reviewed-catalog"


def test_repeated_invalid_reviews_never_become_approval(edited, tmp_path):
    original, episode, report = edited
    for scene in original["scenes"]:
        scene["headline"] = "Checking the coffee pot"
    invalid = {**report["verdict"], "clear": False, "issues": [], "_review_model": "unreliable/free"}
    reason = {"share_reason": original["share_reason"]}
    with patch("tools.openrouter_client.review_json", side_effect=[reason, invalid, invalid, invalid]) as model:
        with pytest.raises(RuntimeError, match="editorial revision exhausted"):
            prepare_episode(original, tmp_path)
    assert model.call_count == 4
    assert not (tmp_path / "editorial_plan.json").exists()


def test_invalid_review_on_final_rewrite_retries_same_script_with_independent_budget(edited, tmp_path):
    original, episode, report = edited
    good = {"scenes": episode["scenes"], "share_reason": original["share_reason"], "_review_model": "writer/free"}
    bad_draft = {**good, "share_reason": "Only this camera let researchers check their coffee."}
    bad_review = {**report["verdict"], "filmable": False, "_review_model": "bad-critic/free", "issues": [{
        "scene": 0, "field": "visual_contract", "quote": 'must_show":"coffee pot"',
        "defect": "The reviewer used a JSON fragment instead of an exact scene field."}]}
    with patch("tools.openrouter_client.review_json", side_effect=[bad_draft, bad_draft, good, bad_review, report["verdict"]]) as model:
        result, approval = prepare_episode(original, tmp_path, correction="Repair the previous draft")
    assert model.call_count == 5  # Three drafts, two reviews of the identical final draft.
    assert json.loads(model.call_args_list[3].kwargs["user"]) == json.loads(model.call_args_list[4].kwargs["user"])
    assert "bad-critic/free" in model.call_args_list[4].kwargs["exclude_models"]
    assert result["share_reason"] == original["share_reason"]
    require_prepared_episode(original, result, approval)


def test_rewrite_receives_every_quoted_fact_defect_without_truncated_feedback(edited, tmp_path):
    original, episode, report = edited
    draft = {"scenes": episode["scenes"], "share_reason": original["share_reason"], "_review_model": "writer/free"}
    issues = [{"scene": i, "field": "narration", "quote": s["narration"],
               "defect": "Unsupported detail must be removed. " * 8 + f"Distinct correction {i}."}
              for i, s in enumerate(episode["scenes"])]
    rejected = {**report["verdict"], "supported": False, "issues": issues}
    with patch("tools.openrouter_client.review_json", side_effect=[draft, rejected, draft, report["verdict"]]) as model:
        prepare_episode(original, tmp_path, correction="Check the facts")
    feedback = json.loads(model.call_args_list[2].kwargs["user"])["corrections"][-1]
    assert all(f"Distinct correction {i}." in feedback for i in range(3))


def test_catalog_shot_contract_cannot_be_replaced_by_an_unfilmable_editor_plan(edited, tmp_path):
    original, episode, report = edited
    original["scenes"][0]["visual_contract"] = deepcopy(episode["scenes"][0]["visual_contract"])
    draft = {"scenes": deepcopy(episode["scenes"]), "_review_model": "writer/free"}
    draft["scenes"][0]["visual_contract"]["must_show"] = "a period-appropriate reconstruction of a historical prototype"
    draft["scenes"][0]["visual_queries"] = [[f"camera {v}", ["camera"]]
                                            for v in ("in hand", "close up", "on table")]
    with patch("tools.openrouter_client.review_json", side_effect=[draft, report["verdict"]]):
        result, approval = prepare_episode(original, tmp_path, correction="An earlier shot plan copied placeholders")
    for key in ("visual_contract", "visual_queries", "visual_note"):
        assert result["scenes"][0][key] == original["scenes"][0][key]
    require_prepared_episode(original, result, approval)
    result["scenes"][0]["visual_contract"]["must_show"] = "Some other footage with coffee in it"
    approval["episode_sha256"] = digest(result)
    with pytest.raises(ValueError, match="fixed illustrative shot plan"):
        require_prepared_episode(original, result, approval)


def test_ipod_plan_survives_placeholder_and_impossible_transfer_drafts(tmp_path):
    original = next(e for e in load_catalog()["episodes"] if e["id"] == "ipod-hard-drive")
    draft = {"scenes": deepcopy(original["scenes"]), "_review_model": "writer/free"}
    draft['scenes'][0]['narration'] += ' Apple introduced the original iPod in 2001 with a hard drive.'
    draft['scenes'][1]['narration'] += ' The drive held five gigabytes and FireWire provided the connection.'
    draft['scenes'][2]['narration'] += ' The original iPod used iTunes Auto-Sync to transfer its music collection.'
    draft["scenes"][0]["visual_contract"]["must_show"] = "one observable object/action; plausible licensed stock"
    draft["scenes"][2]["visual_contract"]["must_show"] = "iPod connected to computer with visible FireWire cable"
    verdict = {"supported": True, "clear": True, "specific_hook": True, "concrete_payoff": True,
        "filmable": True, "adds_non_obvious_detail": True, "issues": [], "_review_model": "review/free",
        "scene_evidence": [{"scene": i, "fact_indices": [1]} for i, s in enumerate(original["scenes"])]}
    with patch("tools.openrouter_client.review_json", side_effect=[draft, verdict]) as model:
        result, approval = prepare_episode(original, tmp_path, correction="An earlier shot plan copied placeholders")
    assert approval["attempt"] == 1
    assert model.call_count == 2
    require_prepared_episode(original, result, approval)
    for scene, source in zip(result["scenes"], original["scenes"]):
        for key in ("visual_contract", "visual_queries", "visual_note"):
            assert scene[key] == source[key]
    reviewed = json.loads(model.call_args.kwargs["user"])["proposed_scenes"]
    assert "hard disk drive" in reviewed[1]["visual_contract"]["must_show"]


@pytest.mark.parametrize("case", ["animation", "broadening", "speech_symbol", "montage"])
def test_editor_blocks_unfilmable_or_unspoken_plans(edited, case):
    scenes = edited[1]["scenes"]
    if case == "animation":
        scenes[0]["visual_queries"][0][0] = "coffee animation"
    elif case == "broadening":
        scenes[0]["visual_queries"][0][1] = ["skyscraper"]
    elif case == "speech_symbol":
        scenes[0]["narration"] = scenes[0]["narration"].replace("coffee", "@", 1)
    else:
        scenes[0]["visual_contract"]["must_show"] = "at least two screens showing a coffee pot"
    with pytest.raises(ValueError):
        validate_scenes(scenes)


@pytest.mark.parametrize("key,value", [("score", 3), ("score", True), ("subject_visible", False),
    ("contradiction", True), ("synthetic_or_still", True), ("text_readable", False)])
def test_frame_gate_rejects_irrelevant_or_unreadable_video(key, value):
    verdict = frame_verdict()
    verdict[key] = value
    with pytest.raises(VisualPlanRejected):
        require_frame_verdict(verdict, [1, 4, 7], 0)


def test_frame_observations_must_correspond_to_actual_sample_times():
    verdict = frame_verdict()
    verdict["evidence"][1]["at_seconds"] = 100
    with pytest.raises(VisualPlanRejected, match="timestamped"):
        require_frame_verdict(verdict, [1, 4, 7], 0)


def test_raw_labels_do_not_block_relevant_footage_but_finished_captions_must_be_readable():
    verdict = frame_verdict()
    verdict["text_readable"] = False
    require_frame_verdict(verdict, [1, 4, 7], 0, stage="source")
    with pytest.raises(VisualPlanRejected):
        require_frame_verdict(verdict, [1, 4, 7], 0, stage="finished")
    verdict["subject_visible"] = False
    with pytest.raises(VisualPlanRejected):
        require_frame_verdict(verdict, [1, 4, 7], 0, stage="source")


def test_camera_in_corner_is_rejected_even_when_model_gives_it_five():
    verdict = frame_verdict()
    verdict["score"] = 5
    verdict["evidence"][0]["subject_box"] = [.8, .4, .9, .5]
    with pytest.raises(VisualPlanRejected, match="small background prop"):
        require_frame_verdict(verdict, [1, 4, 7], 0)


def test_still_frames_fail_before_a_model_call(tmp_path):
    with patch("tools.reel_credits.decoded_frame", return_value=Image.new("RGB", (360, 640), "red")):
        with pytest.raises(VisualPlanRejected, match="no detectable"):
            sample_sheet(tmp_path / "video.mp4", [1, 4, 7], tmp_path / "samples.jpg")


def sample_frames():
    return [Image.new("RGB", (640, 360), color) for color in ("red", "green", "blue")]


def test_review_outage_never_becomes_visual_approval(edited, tmp_path):
    from tools.openrouter_client import ReviewUnavailable
    with patch("tools.reel_credits.decoded_frame", side_effect=sample_frames()), \
         patch("tools.openrouter_client.review_json", side_effect=ReviewUnavailable("offline")):
        with pytest.raises(ReviewUnavailable):
            review_frames(tmp_path / "video.mp4", edited[1]["scenes"][0], 0, [1, 4, 7], tmp_path, stage="source")


def test_visual_review_preserves_landscape_area_and_batches_all_timestamps(edited, tmp_path):
    verdict = {**frame_verdict(), "coordinate_space": "normalized_1000"}
    for e in verdict["evidence"]:
        e["subject_box"] = [100, 300, 900, 700]
    with patch("tools.reel_credits.decoded_frame", side_effect=sample_frames()), \
         patch("tools.tech_video_review.file_digest", return_value="video-sha"), \
         patch("tools.openrouter_client.review_json", return_value={"scenes": [verdict], "_review_model": "vision/free"}) as review:
        report = review_frames(tmp_path / "video.mp4", edited[1]["scenes"][0], 0, [1, 4, 7], tmp_path, stage="source")
    assert review.call_count == 1
    images = review.call_args.kwargs["images"]
    assert len(images) == 3
    for image in images:
        with Image.open(BytesIO(image)) as frame:
            assert frame.size == (640, 360)  # No black padding to shrink the subject.
    assert json.loads(review.call_args.kwargs["user"])["scenes"][0]["timestamps"] == [1, 4, 7]
    assert report["verdict"]["evidence"][0]["subject_box"] == [.1, .3, .9, .7]


@pytest.mark.parametrize("change", [
    {"evidence": frame_verdict((1,))["evidence"]},  # An ignored image is never approved.
    {"coordinate_space": "pixels"},
    {"score": 3},
])
def test_batch_review_rejects_missing_evidence_units_and_bad_footage(edited, tmp_path, change):
    from tools.openrouter_client import ReviewUnavailable
    (tmp_path / 'video.mp4').write_bytes(b'test video')
    verdict = {**frame_verdict(), "coordinate_space": "normalized_1", **change}
    with patch("tools.reel_credits.decoded_frame", side_effect=sample_frames()), \
         patch("tools.openrouter_client.review_json", return_value={"scenes": [verdict], "_review_model": "vision/free"}):
        with pytest.raises((VisualPlanRejected, ReviewUnavailable)):
            review_frames(tmp_path / "video.mp4", edited[1]["scenes"][0], 0, [1, 4, 7], tmp_path, stage="source")


def test_ready_key_changes_with_episode_and_policy(edited):
    day = date(2026, 10, 12)
    original = artifact_name(day)
    with patch("tools.tech_video_queue.policy_digest", return_value="new policy"):
        assert artifact_name(day) != original
    assert artifact_name(date(2026, 10, 13)) != original


@pytest.mark.parametrize("bad", ["../tech-history.mp4", "sub/tech-history.mp4", "extra.txt"])
def test_queue_archive_never_extracts_unexpected_paths(tmp_path, bad):
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(bad, b"fake")
    with pytest.raises(ValueError, match="fixed files"):
        extract_ready(output.getvalue(), tmp_path)
    assert not list(tmp_path.iterdir())


def test_missing_queue_credentials_does_not_claim_a_ready_video(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with patch("tools.tech_video_queue.requests.get") as get:
        assert restore_ready(date(2026, 10, 12), tmp_path) is False
    get.assert_not_called()


def test_invalid_ready_artifact_is_never_copied_to_publish_folder(tmp_path, monkeypatch):
    from tools.tech_history_artifact import FILES
    monkeypatch.setenv("GITHUB_TOKEN", "fake")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    day = date(2026, 10, 12)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for filename, _ in FILES.values():
            archive.writestr(filename, b"invalid-video-or-review")
    download = Mock()
    download.iter_content.return_value = [buffer.getvalue()]
    context = Mock(__enter__=Mock(return_value=download), __exit__=Mock(return_value=False))
    listing = Mock(json=Mock(return_value={"artifacts": [{"id": 123, "name": artifact_name(day)}]}))
    with patch("tools.tech_video_queue.requests.get", side_effect=[listing, context]), \
         patch("tools.tech_history_artifact.validate_artifact", side_effect=ValueError("stale review")) as validate:
        assert restore_ready(day, tmp_path / "publish") is False
    validate.assert_called_once()
    assert not (tmp_path / "publish").exists()


@pytest.mark.parametrize("alternate_provider", [False, True])
def test_visual_selector_retries_wrong_subject_and_keeps_approved_file(edited, tmp_path, alternate_provider):
    from tools.tech_video_review import select_reviewed_clip
    from tools.youtube_daily import DailyStory
    episode = edited[1]
    scene = {**episode["scenes"][0], "start": 0, "end": 8}
    story = DailyStory("tech_history", "coffee", scene["narration"], [], "2026-10-12", visual_queries=scene["visual_queries"])
    def candidate(i):
        return {"provider": "pexels", "remote_id": str(i), "source_url": f"https://www.pexels.com/video/{i}",
            "video_url": f"https://videos.pexels.com/{i}.mp4", "title": "coffee pot brewing",
            "license": "Pexels License", "license_url": "https://www.pexels.com/license/", "author": "Camera operator"}
    def download(url, target):
        target.write_bytes(url.encode())
    candidates = [candidate(1), candidate(2)]
    if alternate_provider:
        candidates = [{**candidate(1), "provider": "Wikimedia Commons"},
                      {**candidate(3), "provider": "Wikimedia Commons"}, candidate(2)]
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=candidates), \
         patch("tools.youtube_daily._download_stock_video", side_effect=download), \
         patch("tools.youtube_daily._media_duration", return_value=12), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()), \
         patch("tools.youtube_daily._record_stock_video_use"), \
         patch("tools.tech_video_review.review_frames", side_effect=[VisualPlanRejected("Wrong visible subject"),
            {"verdict": {"score": 5}, "model": "vision/free", "scene": 0,
             "scene_sha256": digest(scene), "media_sha256": "fixture"}]) as inspect:
        kind, path, meta = select_reviewed_clip(story, scene, tmp_path, tmp_path / "stock", 0, 8, set())
    assert inspect.call_count == 2
    assert kind == "video" and path.read_bytes() == b"https://videos.pexels.com/2.mp4"
    assert meta["stock_remote_id"] == "2"
    assert json.loads((tmp_path / "visual_review/scene_0/searches.json").read_text())[0]["eligible"] == len(candidates)


def test_empty_visual_searches_leave_diagnostics_without_model_calls(edited, tmp_path):
    from tools.tech_video_review import select_reviewed_clip
    from tools.youtube_daily import DailyStory
    scene = edited[1]["scenes"][0]
    story = DailyStory("tech_history", "coffee", scene["narration"], [], "2026-10-15", visual_queries=scene["visual_queries"])
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=[]), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()), \
         patch("tools.tech_video_review.review_frames") as review:
        with pytest.raises(VisualPlanRejected):
            select_reviewed_clip(story, scene, tmp_path, tmp_path / "stock", 0, 8, set())
    review.assert_not_called()
    searches = json.loads((tmp_path / "visual_review/scene_0/searches.json").read_text())
    assert len(searches) == 6
    assert sum(bool(search.get("broadened")) for search in searches) == 3
    assert all(s["returned"] == s["eligible"] == 0 for s in searches)


@pytest.mark.parametrize("review_available", [True, False])
def test_revised_scene_rereviews_own_cached_clip_instead_of_excluding_it(edited, tmp_path, review_available):
    from tools.tech_video_review import select_reviewed_clip, file_digest
    from tools.openrouter_client import ReviewUnavailable
    from tools.youtube_daily import DailyStory
    stock = tmp_path / "stock"
    stock.mkdir()
    clip = stock / "clip_00.mp4"
    clip.write_bytes(b"fixture video")
    clip.with_suffix(".json").write_text(json.dumps({"stock_provider": "pexels", "stock_remote_id": "42",
        "stock_query": edited[1]["scenes"][0]["visual_queries"][0][0]}))
    report = {"media_sha256": file_digest(clip), "scene": 0, "scene_sha256": "old-headline",
              "policy_sha256": policy_digest(), "frames": [{"at_seconds": t} for t in (1, 4, 7)],
              "verdict": frame_verdict(), "model": "fixture/free"}
    (stock / "clip_00.review.json").write_text(json.dumps(report))
    scene = edited[1]["scenes"][0]
    story = DailyStory("tech_history", "coffee", scene["narration"], [], "2026-10-15", visual_queries=scene["visual_queries"])
    with patch("tools.youtube_daily._media_duration", return_value=12), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value={"pexels:42"}), \
         patch("tools.youtube_daily._search_stock_video_candidates") as search, \
         patch("tools.tech_video_review.review_frames", side_effect=None if review_available else ReviewUnavailable("offline"),
               return_value={**report, "scene_sha256": digest(scene)}) as review:
        if review_available:
            kind, path, _ = select_reviewed_clip(story, scene, tmp_path, stock, 0, 8, set())
            assert kind == "video" and path == clip
        else:
            with pytest.raises(ReviewUnavailable):
                select_reviewed_clip(story, scene, tmp_path, stock, 0, 8, set())
    review.assert_called_once()
    search.assert_not_called()


def test_vision_provider_uses_only_free_image_capable_models(monkeypatch):
    from tools import openrouter_client as client
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setenv("GROQ_API_KEY", "must-not-be-used")
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {})
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    def model(name, price="0", modalities=("text", "image")):
        return {"id": name, "pricing": {"prompt": price, "completion": "0"},
                "architecture": {"input_modalities": modalities, "output_modalities": ["text"]}}
    available = [model("paid:free", ".1"), model("text-only", modalities=["text"]), model("real-free")]
    response = Mock(status_code=200)
    response.iter_content.return_value = [json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}]}).encode()]
    post = Mock()
    post.__enter__ = Mock(return_value=response)
    post.__exit__ = Mock(return_value=False)
    with patch.object(client.requests, "get", return_value=Mock(json=Mock(return_value={"data": available}))), \
         patch.object(client.requests, "post", return_value=post) as send:
        with client.review_request_budget():
            assert client.review_json(system="review", user="scene", images=[b"jpeg"])["ok"]
    payload = send.call_args.kwargs["json"]
    assert send.call_args.args[0] == client._BASE_URL
    assert payload["provider"]["max_price"] == {"prompt": 0, "completion": 0, "image": 0, "request": 0}
    assert payload["model"] == "real-free"
    assert payload["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_review_excludes_writer_and_rejects_router_returning_same_model(monkeypatch):
    from tools import openrouter_client as client
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {False: ["writer:free", "reviewer"]})
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    response = Mock(status_code=200)
    response.iter_content.return_value = [json.dumps({"model": "writer:free", "choices": [
        {"message": {"content": '{"ok":true}'}}]}).encode()]
    post = Mock(__enter__=Mock(return_value=response), __exit__=Mock(return_value=False))
    with client.review_request_budget(), \
         patch.object(client, "_filter_rate_limited_models", side_effect=lambda models: models), \
         patch.object(client.requests, "post", return_value=post) as send:
        with pytest.raises(client.ReviewUnavailable):
            client.review_json(system="review", user="scene", exclude_models=["writer"])
    assert send.call_count == 1
    assert send.call_args.kwargs["json"]["model"] == "reviewer"


def test_request_cap_counts_failed_requests_and_resets_for_next_episode(monkeypatch):
    from tools import openrouter_client as client
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setenv("GROQ_API_KEY", "must-not-be-used")
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {False: ["free-a", "free-b", "free-c"]})
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    monkeypatch.setattr(client, "_REVIEW_REQUEST_LIMIT", 2)
    response = Mock(status_code=503)
    post = Mock(__enter__=Mock(return_value=response), __exit__=Mock(return_value=False))
    with patch.object(client, "_filter_rate_limited_models", side_effect=lambda models: models), \
         patch.object(client.time, "sleep"), \
         patch.object(client.requests, "post", return_value=post) as send:
        for episode in range(2):
            with client.review_request_budget():
                with pytest.raises(client.ReviewUnavailable, match="request budget exhausted"):
                    client.review_json(system="review", user="scene")
                with pytest.raises(client.ReviewUnavailable, match="request budget exhausted"):
                    client.review_json(system="review", user="scene")
            assert send.call_count == (episode + 1) * 2
    assert all(call.args[0] == client._BASE_URL for call in send.call_args_list)


def test_subject_crop_preserves_union_of_moving_subject():
    from tools.tech_video_review import subject_bounds
    from tools.reel_visuals import story_media_filter
    meta = {"visual_review": {"verdict": {"evidence": [
        {"subject_box": [.1, .3, .5, .6]}, {"subject_box": [.3, .2, .8, .7]}]}}}
    box = subject_bounds(meta)
    assert box == [.1, .2, .8, .7]
    assert "crop=iw*0.920000:ih*0.740000:iw*0.000000:ih*0.080000" in story_media_filter(box)


def test_echoed_request_retries_review_without_rewriting_episode(edited, tmp_path):
    valid = {**frame_verdict(), "coordinate_space": "normalized_1"}
    responses = [{"scenes": [{"scene": 0, "narration": "echoed request"}], "_review_model": "bad/free"},
                 {"scenes": [valid], "_review_model": "good/free"}]
    with patch("tools.reel_credits.decoded_frame", side_effect=sample_frames()), patch("tools.tech_video_review.file_digest", return_value="sha"), patch("tools.openrouter_client.review_json", side_effect=responses) as review:
        report = review_frames(tmp_path / "v.mp4", edited[1]["scenes"][0], 0, [1, 4, 7], tmp_path, stage="finished")
    assert report["model"] == "good/free"
    assert review.call_args_list[1].kwargs["exclude_models"] == ["bad/free"]
    assert "Missing typed verdict fields" in json.loads(review.call_args_list[1].kwargs["user"])["previous_format_error"]


@pytest.mark.parametrize("change", [None, "bytes", "scene", "times", "policy", "verdict"])
def test_finished_review_resumes_only_identical_approved_media(edited, tmp_path, change):
    scene = edited[1]["scenes"][0]
    valid = {"scenes": [{**frame_verdict(), "coordinate_space": "normalized_1"}], "_review_model": "critic/free"}
    with patch("tools.reel_credits.decoded_frame", side_effect=sample_frames()), \
         patch("tools.tech_video_review.file_digest", return_value="original-sha"), \
         patch("tools.openrouter_client.review_json", return_value=valid):
        saved = review_frames(tmp_path / "v.mp4", scene, 0, [1, 4, 7], tmp_path, stage="finished")
    times = [1, 4, 7]
    if change == "scene":
        scene = {**scene, "narration": "A corrected sentence."}
    if change == "times":
        times = [2, 4, 7]
    if change in {"policy", "verdict"}:
        corrupted = deepcopy(saved)
        if change == "policy": corrupted['policy_sha256'] = 'old-policy'
        else: corrupted['verdict']['subject_visible'] = False
        (tmp_path / "finished_0.json").write_text(json.dumps(corrupted))
    with patch("tools.tech_video_review.file_digest", return_value="changed-sha" if change == "bytes" else "original-sha"), \
         patch("tools.tech_video_review.sample_sheet", side_effect=RuntimeError("Fresh QA required")) as samples, \
         patch("tools.openrouter_client.review_json") as review:
        if change:
            with pytest.raises(RuntimeError, match="Fresh QA required"):
                review_frames(tmp_path / "v.mp4", scene, 0, times, tmp_path, stage="finished")
        else:
            assert review_frames(tmp_path / "v.mp4", scene, 0, times, tmp_path, stage="finished") == saved
            samples.assert_not_called()
        review.assert_not_called()


def test_editor_cannot_copy_a_schema_placeholder_into_shot_contract(edited):
    scenes = edited[1]["scenes"]
    scenes[0]["visual_contract"]["must_show"] = "one observable object/action; plausible licensed stock"
    with pytest.raises(ValueError, match="placeholder"):
        validate_scenes(scenes)


@pytest.mark.parametrize("status,finish,detail", [
    (429, "stop", "HTTP 429"), (503, "stop", "HTTP 503"), (200, "length", "truncated JSON response"),
])
def test_unavailable_visual_review_reports_the_actual_failure_without_private_payloads(monkeypatch, status, finish, detail):
    from tools import openrouter_client as client
    monkeypatch.setenv("OPENROUTER_API_KEY", "private-key-must-not-leak")
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {True: ["vision:free"]})
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    response = Mock(status_code=status)
    response.iter_content.return_value = [json.dumps({"choices": [
        {"finish_reason": finish, "message": {"content": "private-response-must-not-leak"}}]}).encode()]
    post = Mock(__enter__=Mock(return_value=response), __exit__=Mock(return_value=False))
    with client.review_request_budget(), \
         patch.object(client, "_filter_rate_limited_models", side_effect=lambda models: models), \
         patch.object(client, "_check_daily_quota"), \
         patch.object(client, "_remember_rate_limited_model"), \
         patch.object(client.time, "sleep"), \
         patch.object(client.requests, "post", return_value=post) as send:
        with pytest.raises(client.ReviewUnavailable, match=detail) as error:
            client.review_json(system="private-prompt-must-not-leak", user="private-facts-must-not-leak", images=[b"private-image"])
    assert "vision:free" in str(error.value)
    assert "private-" not in str(error.value)
    assert send.call_count == (2 if status in {429, 503} else 1)


@pytest.mark.parametrize("daily_exhausted", [False, True])
def test_review_recovers_through_real_http_after_throttling_but_never_retries_daily_exhaustion(monkeypatch, daily_exhausted):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from tools import openrouter_client as client
    received = []
    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(received) == 1:
                metadata = {"limit_source": "openrouter_free_tier_daily"} if daily_exhausted else {"provider_name": "temporary-test-provider"}
                status, payload = 429, {"error": {"metadata": metadata}}
            else:
                status, payload = 200, {"model": "vision:free", "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"supported":true}'}}]}
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Retry-After", "0.01")
            self.end_headers()
            self.wfile.write(body)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    monkeypatch.setenv("OPENROUTER_API_KEY", "local-test-only")
    monkeypatch.setattr(client, "_BASE_URL", f"http://127.0.0.1:{server.server_port}/completions")
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {True: ["vision:free"]})
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    monkeypatch.setattr(client, "_filter_rate_limited_models", lambda models: models)
    monkeypatch.setattr(client, "_REVIEW_REQUEST_LIMIT", 2)
    try:
        with client.review_request_budget():
            if daily_exhausted:
                with pytest.raises(client.ReviewUnavailable, match="Daily free review quota exhausted"):
                    client.review_json(system="Review", user="Evidence", images=[b"test-image"])
                assert len(received) == 1
            else:
                assert client.review_json(system="Review", user="Evidence", images=[b"test-image"])["supported"] is True
                assert len(received) == 2 and received[0] == received[1]
            assert all(payload["provider"]["max_price"] == {"prompt": 0, "completion": 0, "image": 0, "request": 0}
                       for payload in received)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

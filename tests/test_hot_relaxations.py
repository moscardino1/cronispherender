from hashlib import sha256

import pytest

from tools import evening_script, post_contract, source_explainer_card


def test_source_card_needs_exact_cited_narration_and_is_byte_bound(tmp_path):
    source = {"id": "r1", "newsroom": "The Guardian",
              "text": "The Guardian reports the archive is testing a new access system."}
    scene = {"start": 0, "end": 5, "narration": "The archive is testing a new access system.",
             "evidence": [{"source_id": "r1", "quote": "The Guardian reports the archive is testing a new access system."}]}
    path = tmp_path / "source_explainer_2.png"
    path.write_bytes(b"checked source card")
    record = {"scene": 2, "kind": source_explainer_card.KIND, "narration": scene["narration"],
              "evidence": source_explainer_card.evidence_rows(scene, [source]),
              "card_sha256": sha256(path.read_bytes()).hexdigest()}

    source_explainer_card.validate(scene, [source], record, 2, path=path)
    changed = {**scene, "narration": "The archive launched a new access system."}
    with pytest.raises(ValueError, match="checked narration or exact cited evidence"):
        source_explainer_card.validate(changed, [source], record, 2, path=path)


def test_source_card_render_uses_checked_words_and_labels_it(capsys, tmp_path):
    source = {"id": "r1", "newsroom": "The Guardian",
              "text": "The Guardian reports the archive is testing a new access system."}
    scene = {"narration": "The archive is testing a new access system.",
             "evidence": [{"source_id": "r1", "quote": source["text"]}]}
    kind, path, record = source_explainer_card.prepare({"sources": [source]}, scene, 2, tmp_path)
    assert kind == source_explainer_card.KIND
    assert path.is_file() and record["narration"] == scene["narration"]
    source_explainer_card.validate(scene, [source], record, 2, path=path)
    assert "reason=video_and_photo_unavailable" in capsys.readouterr().out


def test_source_card_is_last_visual_fallback_after_video_and_photo(monkeypatch, tmp_path):
    from tools import evening_render, manual_reel_still
    from tools.white_footage import FootageMetadataNoMatch

    events = []
    scene = {"start": 0, "end": 5, "narration": "The archive is testing a new access system.",
             "evidence": [{"source_id": "r1", "quote": "The Guardian reports the archive is testing a new access system."}]}
    plan = ({"title": "approved story"}, scene)
    card = (source_explainer_card.KIND, tmp_path / "source_explainer_2.png", {"kind": source_explainer_card.KIND})
    monkeypatch.setattr(evening_render, "footage_scene_plan", lambda script, current, index, **kwargs:
                        ({"title": "approved story"}, current))
    monkeypatch.setattr("tools.footage_probe.probe_all", lambda *args, **kwargs: None)
    def no_video(*args, **kwargs):
        index = args[4]
        events.append(f"video{index}")
        if index < 2:
            return "video", tmp_path / f"video{index}.mp4", {"kind": "video"}
        raise FootageMetadataNoMatch(2)
    monkeypatch.setattr("tools.tech_video_review.select_reviewed_clip", no_video)
    monkeypatch.setattr(manual_reel_still, "select", lambda *args, **kwargs: events.append("photo"))
    monkeypatch.setattr(evening_render, "white_merge_plan", lambda *args: None)
    def make_card(*args):
        events.append("card")
        return card
    monkeypatch.setattr(source_explainer_card, "prepare", make_card)
    script = {"one_button_hot": "white_meme_hot_v1", "manual_reel": "manual_reel_v1", "date": "2026-12-24",
              "narration": plan[1]["narration"]}

    scenes = [scene, scene, scene]
    selected = evening_render.select_white_footage(script, scenes, tmp_path, set(), record_usage=False)
    assert selected == {0: ("video", tmp_path / "video0.mp4", {"kind": "video"}),
                        1: ("video", tmp_path / "video1.mp4", {"kind": "video"}), 2: card}
    assert events == ["video0", "video1", "video2", "photo", "card"]


def test_final_caption_appends_verified_source_line_and_keeps_source_check():
    caption = post_contract.caption(
        "The Guardian reports an archive access test.",
        ["The archive is testing access.", "Visitors may use a new interface.", "The report gives no launch date."],
        "The test could affect public access.", "Would you use the new interface?", ["The Guardian"])
    assert caption.splitlines()[-1] == "Source: The Guardian"
    post_contract.require_caption(caption, publishers=["The Guardian"])
    with pytest.raises(ValueError, match="publisher differs"):
        post_contract.require_caption(caption, publishers=["Another newsroom"])


def test_number_and_lead_repair_directions_keep_evidence_checks_hard():
    guidance = evening_script.targeted_narration_repair([
        "Scene 2 has unsupported numeric values: ['1990']",
        "Single-source hook must carry the report's lead",
    ])
    assert "1990s" in guidance and "Remove any figure" in guidance
    assert "must_cover.lede" in guidance and "exact excerpt" in guidance


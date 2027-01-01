"""The opt-in HTML branch must not alter the legacy Fresh Hot path."""
import json
import subprocess
from unittest.mock import Mock
from tempfile import TemporaryFile
from datetime import datetime

import pytest

from tools import one_button_hot, white_opening_preflight
from tools.fresh_hot_adapter import build_fresh_hot_html


def test_v3_capture_failure_logs_redacted_output_tails_and_frame_counts(monkeypatch, tmp_path, capsys):
    from tools import fresh_hot_v3

    failure = subprocess.CalledProcessError(1, ["node", "capture.mjs"],
        output="Chrome failed at https://example.test/private?token=abc123",
        stderr="Authorization: Bearer short-secret\nFrame renderer crashed")
    monkeypatch.setattr(fresh_hot_v3.subprocess, "run", Mock(side_effect=failure))
    with pytest.raises(RuntimeError, match="Chrome capture failed"):
        fresh_hot_v3._capture_video(["node", "capture.mjs"], tmp_path / "video.mp4", "ffprobe", 120)
    line = capsys.readouterr().out.strip()
    assert line.startswith("FRESH_HOT_V3_CAPTURE ")
    diagnostic = json.loads(line.partition(" ")[2])
    assert diagnostic["expected_frames"] == 120 and diagnostic["actual_frames"] is None
    assert "Frame renderer crashed" in diagnostic["stderr_tail"]
    assert "https://" not in line and "short-secret" not in line and "abc123" not in line


def test_v3_missing_frames_logs_actual_count_and_capture_tails(monkeypatch, tmp_path, capsys):
    from tools import fresh_hot_v3

    monkeypatch.setattr(fresh_hot_v3.subprocess, "run", Mock(return_value=subprocess.CompletedProcess(
        ["node"], 0, stdout="Captured 118 frames", stderr="Chrome dropped two frames")))
    monkeypatch.setattr(fresh_hot_v3, "_frames", Mock(return_value=118))
    with pytest.raises(ValueError, match="export is missing captured frames"):
        fresh_hot_v3._capture_video(["node", "capture.mjs"], tmp_path / "video.mp4", "ffprobe", 120)
    diagnostic = json.loads(capsys.readouterr().out.strip().partition(" ")[2])
    assert diagnostic == {"event": "frames_missing", "expected_frames": 120,
                          "actual_frames": 118, "stdout_tail": "Captured 118 frames",
                          "stderr_tail": "Chrome dropped two frames"}


def test_v3_adapter_uses_reviewed_newsroom_and_scene_timing():
    script = {
        "title": "A chip maker opens a new factory",
        "sources": [{"id": "S1", "newsroom": "Reuters", "title": "Factory opens"}],
        "scenes": [{"headline": "Factory opens", "narration": "A chip maker opens a new factory.",
                    "visual_override": {"visual_type": "big_stat_hero", "visual_spec": {"value": "999"}},
                    "evidence": [{"source_id": "S1", "quote": "A new factory opened"}]}],
        "scene_timing": [{"start": 0.0, "end": 3.0}],
    }
    words = [{"text": "A", "start": 0.0, "end": 0.2},
             {"text": "chip", "start": 0.2, "end": 0.5}]
    html, report = build_fresh_hot_html(script=script, words=words, duration=3.0,
                                        tail_seconds=3.5)
    assert "REUTERS" in html
    assert report["scene_count"] == 2
    assert report["visuals"] == ["breaking_hero", "animated_close"]


def test_v3_opening_fallback_is_scoped_to_fresh_hot(monkeypatch, tmp_path):
    def unavailable(*_args, **_kwargs):
        raise white_opening_preflight.OpeningVisualUnfilmable()

    monkeypatch.setattr(white_opening_preflight, "prepare_white_opening", unavailable)
    script = {"one_button_hot": "white_meme_hot_v1", "slot": "hot"}
    with pytest.raises(white_opening_preflight.OpeningVisualUnfilmable):
        white_opening_preflight.prepare_fresh_hot_opening(script, tmp_path)
    monkeypatch.setenv("FRESH_HOT_ENGINE", "v3")
    result = white_opening_preflight.prepare_fresh_hot_opening(script, tmp_path)
    assert result["fresh_hot_v3_opening_fallback"] is True
    with pytest.raises(white_opening_preflight.OpeningVisualUnfilmable):
        white_opening_preflight.prepare_fresh_hot_opening({"slot": "news"}, tmp_path)


def test_v3_build_uses_html_render_and_existing_artifact_gate(monkeypatch, tmp_path):
    from tools import evening_publish, evening_render, evening_script, hot_photo_opener, manual_reel
    from tools import fresh_hot_v3

    monkeypatch.setenv("FRESH_HOT_ENGINE", "v3")
    monkeypatch.setattr(evening_script, "build_script", Mock(return_value={"date": "2026-12-30",
                                                                    "edition": "daily_news"}))
    monkeypatch.setattr(white_opening_preflight, "prepare_fresh_hot_opening",
                        lambda script, _folder: script)
    monkeypatch.setattr(hot_photo_opener, "prepare", Mock(side_effect=white_opening_preflight.OpeningVisualUnfilmable))
    render = Mock()
    monkeypatch.setattr(fresh_hot_v3, "render", render)
    legacy = Mock(side_effect=AssertionError("legacy renderer ran"))
    monkeypatch.setattr(evening_render, "render", legacy)
    checked = Mock(return_value={"script": {}, "quality": {}})
    monkeypatch.setattr(evening_publish, "validate_artifact", checked)
    required = Mock()
    monkeypatch.setattr(manual_reel, "require_format", required)
    context = {"date": "2026-12-30", "cover": {"color": "pink"},
               "previous_meme_art": [], "last_track": None}
    one_button_hot.build(tmp_path, [], context, b"music")
    assert render.call_args.args[0]["fresh_hot_engine"] == "v3"
    assert render.call_args.kwargs["opening_still"] is None
    assert checked.call_count == required.call_count == 1
    legacy.assert_not_called()


def test_v3_archive_carries_html_audio_cover_and_warnings_to_receiver(tmp_path):
    from tools.fresh_hot_v3 import ARCHIVE_LIMITS
    from tools.manual_reel_stage import write_archive
    from tools.publishing_window import TZ

    source = tmp_path / "source"
    source.mkdir()
    for name in one_button_hot.render_reel_preview.LIMITS | ARCHIVE_LIMITS:
        (source / name).write_bytes(b"fixture")
    (source / "video_quality.json").write_text('{"scene_visuals": []}')
    limits = one_button_hot.hot_archive_limits(source)
    assert set(ARCHIVE_LIMITS) <= set(limits)
    day = datetime.now(TZ).date().isoformat()
    with TemporaryFile() as pack:
        write_archive(pack, source, day, "hot", "123", limits=limits)
        target = tmp_path / "receiver"
        target.mkdir()
        manifest = one_button_hot.unpack_hot_archive(pack, target, "123", day)
    assert set(ARCHIVE_LIMITS) <= set(manifest["files"])
    assert all((target / name).read_bytes() == b"fixture" for name in ARCHIVE_LIMITS)


def test_v3_visuals_require_reviewed_source_ids():
    from tools.fresh_hot_v3 import scene_visuals

    script = {"sources": [{"id": "S1", "newsroom": "Reuters"}],
              "scenes": [{"evidence": [{"source_id": "S1"}]}]}
    assert scene_visuals(script)[0]["trace_attribution"] == "TRACE · Reuters"
    script["scenes"][0]["evidence"][0]["source_id"] = "unknown"
    with pytest.raises(ValueError, match="unknown source"):
        scene_visuals(script)


def test_v3_uncited_scene_uses_one_licensed_credited_still(monkeypatch, tmp_path):
    from tools.fresh_hot_v3 import scene_visuals
    from tools import manual_reel_still

    photo = tmp_path / "hot_opener_photo.jpg"
    photo.write_bytes(b"licensed photo fixture")
    check = Mock()
    monkeypatch.setattr(manual_reel_still, "validate", check)
    script = {"sources": [{"id": "S1", "newsroom": "Reuters"}],
              "hot_cover_photo": {"stock_author": "Photo Author", "stock_url": "https://example.test/photo"},
              "v3_credited_still_scene": 1,
              "scenes": [{"evidence": [{"source_id": "S1"}]}, {"evidence": []}]}
    visuals = scene_visuals(script, photo_path=photo)
    assert visuals[1]["kind"] == manual_reel_still.KIND
    assert visuals[1]["stock_url"] == "https://example.test/photo"
    assert visuals[1]["trace_attribution"] == "TRACE · PHOTO: Photo Author"
    check.assert_called_once()
    with pytest.raises(ValueError, match="no source or licensed still"):
        scene_visuals(script)


def test_v3_uncited_scene_displays_the_credited_photo_once(tmp_path):
    from PIL import Image

    photo = tmp_path / "licensed.jpg"
    Image.new("RGB", (24, 24), "blue").save(photo)
    script = {"title": "A sourced update", "sources": [{"id": "S1", "newsroom": "Reuters"}],
              "hot_cover_photo": {"stock_author": "Photo Author"}, "v3_credited_still_scene": 1,
              "scenes": [{"headline": "Opening", "narration": "The update arrived.",
                          "evidence": [{"source_id": "S1"}]},
                         {"headline": "Photo", "narration": "A photo shows the subject.", "evidence": []}],
              "scene_timing": [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]}
    html, report = build_fresh_hot_html(script=script, words=[], duration=4.0, photo_path=photo)
    assert report["visuals"] == ["breaking_hero", "breaking_hero", "animated_close"]
    assert html.count("data:image/jpeg;base64,") == 1
    assert "TRACE · PHOTO: Photo Author" in html

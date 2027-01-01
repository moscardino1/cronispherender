"""The receiver checks v3 source provenance without applying legacy footage gates."""
import json
from unittest.mock import Mock

import pytest

from tools import prepublish_qa
from tools.fresh_hot_v3 import GRAPHIC_KIND
from tools.white_story import FORMAT


@pytest.fixture
def export(tmp_path, monkeypatch):
    cover = tmp_path / "reel_cover.jpg"
    cover.write_bytes(b"cover")
    (tmp_path / "caption.txt").write_text("Reviewed caption")
    script = {"fresh_hot_engine": "v3", "presentation": FORMAT, "edition": "daily_news",
              "slot": "hot", "headline_claim": {"text": "Reviewed headline"},
              "sources": [{"id": "S1", "newsroom": "Reuters"}], "scenes": [{}]}
    quality = {"body_layout": FORMAT, "brand": {"cover": {"sha256": prepublish_qa.brand.sha(cover)}},
               "sha256": "video-digest", "cover_sha256": prepublish_qa.brand.sha(cover),
               "scene_visuals": [{"scene": 0, "kind": GRAPHIC_KIND, "source_ids": ["S1"],
                                  "trace_attribution": "TRACE · Reuters"}]}
    monkeypatch.setattr(prepublish_qa, "require_headline", lambda _claim: {"text": "Reviewed headline"})
    monkeypatch.setattr(prepublish_qa, "omits_caption_why", lambda *_a: False)
    monkeypatch.setattr(prepublish_qa, "require_caption", lambda *_a, **_k: None)
    from tools import fresh_hot_v3

    def validated(folder, **_kwargs):
        (folder / "prepublish_qa.json").write_text(json.dumps({"moving_scenes": [{"scene": 0}]}))
        return {"caption": "Reviewed caption"}

    gate = Mock(side_effect=validated)
    monkeypatch.setattr(fresh_hot_v3, "validate_export", gate)
    return tmp_path, script, quality, gate


def test_v3_receiver_accepts_source_bound_graphic(export):
    folder, script, quality, gate = export
    result = prepublish_qa.check_reel(folder, script=script, quality=quality)
    assert result["passed"] is True
    assert result["trace_attribution"] == ["TRACE · Reuters"]
    gate.assert_called_once()


def test_v3_receiver_accepts_bound_credited_still(export):
    from tools.manual_reel_still import KIND

    folder, script, quality, gate = export
    quality["scene_visuals"][0] = {"scene": 0, "kind": KIND, "source_ids": [],
                                   "stock_url": "https://example.test/photo",
                                   "trace_attribution": "TRACE · PHOTO: Photo Author"}
    assert prepublish_qa.check_reel(folder, script=script, quality=quality)["passed"] is True
    gate.assert_called_once()


def test_v3_receiver_rejects_unknown_source_id(export):
    folder, script, quality, _ = export
    quality["scene_visuals"][0]["source_ids"] = ["missing"]
    with pytest.raises(prepublish_qa.QARejected, match="source attribution"):
        prepublish_qa.check_reel(folder, script=script, quality=quality)

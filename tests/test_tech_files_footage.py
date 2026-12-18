from datetime import datetime
from unittest.mock import Mock

import pytest

from tests.test_footage_story_retry import reports
from tools import daily_news_sources, evening_render, run_evening_briefing_job as worker
from tools import tech_files_footage as footage, tech_video_review, white_story, youtube_daily
from tools.openrouter_client import FootageReviewUnavailable, ReviewUnavailable
from tools.reel_editorial_retry import record_rejected_story, rejected_stories
from tools.white_footage import FootageMetadataNoMatch


DAY = "2026-12-08"
NOW = datetime.fromisoformat(DAY + "T19:00:00-05:00")
NOUNS = ("coffee pot", "microscope lens", "train station", "washing machine")


def draft(*, short=False, broken=False):
    lead = "A coffee pot brews the first batch."
    passages = [lead, "The microscope lens focuses on a slide.",
                "A train station serves the nearby town.", "A washing machine runs with water inside."]
    if not short:
        passages = [text + " A second example appears in the reports and is included for additional context."
                    for text in passages]
    if broken:
        passages[1] = "The nature of the investigation remains uncertain according to the report on the case."
    scenes = [{"narration": text, "visual_query": "potential national implications" if broken and i == 1 else noun,
               "evidence": [{"quote": part, "source_id": f"s{i % 2}"}]}
              for i, (text, noun, part) in enumerate(zip(passages, NOUNS, passages))]
    return {"date": DAY, "edition": "tech_files", "presentation": white_story.FORMAT,
            "delivery_queue_id": DAY + "-tech_files", "title": "A coffee pot brews the first batch",
            "narration": " ".join(passages), "sources": reports("tech_files"), "scenes": scenes}


def candidate(noun, i):
    title = f"{noun} close up {i}"
    return {"provider": "pexels", "remote_id": str(i), "title": title,
            "source_url": "https://www.pexels.com/video/" + title.replace(" ", "-") + "/",
            "video_url": f"https://videos.pexels.com/video-files/{i}/{i}.mp4", "duration": 25,
            "license": "Pexels License", "license_url": "https://www.pexels.com/license/",
            "author": "Camera operator", "context": "Illustrative footage"}


@pytest.fixture
def stock(monkeypatch):
    clips = {noun: candidate(noun, i) for i, noun in enumerate(NOUNS, 10)}

    def search(query, *, limit, errors):
        errors.coverage.append({"provider": "pexels", "status": "completed"})
        return [asset for noun, asset in clips.items() if noun in query.lower()]

    monkeypatch.setenv("VIDEO_PROVIDERS", "commons")
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", searches := Mock(side_effect=search))
    monkeypatch.setattr(youtube_daily, "_recent_stock_video_keys", lambda _date: set())
    monkeypatch.setattr(youtube_daily, "_download_stock_video", lambda url, path: path.write_bytes(url.encode()))
    monkeypatch.setattr(youtube_daily, "_media_duration", lambda *_: 25.0)
    monkeypatch.setattr(youtube_daily, "_record_stock_video_use", usage := Mock())
    monkeypatch.setattr(tech_video_review, "sample_sheet", lambda _, times, dest:
                        (b"", [{"at_seconds": t, "frame_sha256": "a" * 64} for t in times]))
    return clips, searches, usage


def test_complete_plan_rechecks_exact_assets_at_measured_timings(tmp_path, stock):
    _, search, usage = stock
    script = draft(short=True)
    plan = footage.preflight(script, tmp_path)
    assert set(plan.clips) == set(range(4))
    assert not usage.called
    assert len({row[2]["stock_remote_id"] for row in plan.clips.values()}) == 4
    assert "scene_timing" not in script
    calls = search.call_count
    plan.require_script(script)
    updated = {**script, "scene_timing": [{"start": 3 * i, "end": 3 * (i + 1)} for i in range(4)]}
    bound = plan.bind(updated, tmp_path, set())
    assert [clip[2]["visual_review"]["frames"][1]["at_seconds"] for clip in bound.values()] == [1.5] * 4
    assert search.call_count == calls and usage.call_count == 4
    with pytest.raises(ValueError, match="copy changed"):
        plan.require_script({**script, "narration": script["narration"] + " Another sentence."})
    plan.clips[2][1].write_bytes(b"a different file")
    with pytest.raises(FootageMetadataNoMatch, match="preflight_clip_changed"):
        plan.require_script(script)
    with pytest.raises(FootageMetadataNoMatch, match="does_not_fit_measured_speech"):
        plan.bind(updated, tmp_path, set())
    assert search.call_count == calls and usage.call_count == 4


@pytest.mark.parametrize("defect", ["unlicensed", "irrelevant", "recent"])
def test_preflight_rejects_an_unusable_looking_hit(tmp_path, stock, defect):
    clips, _, usage = stock
    recent = []
    if defect == "unlicensed":
        clips[NOUNS[1]]["license_url"] = "https://example.com/reuse"
    elif defect == "irrelevant":
        clips[NOUNS[1]] = candidate("flowers beside river", 21)
    else:
        recent = [clips[NOUNS[1]]]
    with pytest.raises(FootageMetadataNoMatch) as caught:
        footage.preflight(draft(short=True), tmp_path, recent_assets=recent)
    assert caught.value.scene == 1
    usage.assert_not_called()


def test_later_miss_triggers_one_shorter_grounded_cut_then_requires_all_clips(monkeypatch, tmp_path, stock):
    script = draft(broken=True)
    short = draft(short=True)
    writer = Mock(return_value=short)
    monkeypatch.setattr(worker, "build_script", writer)
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", alternate := Mock())
    monkeypatch.setattr(evening_render, "cache_narration", speech := Mock())
    ready, plan = worker.prepare_white_story_opening(script, tmp_path, slot="tech_files", queued=False,
                                                     allow_files_reselection=True, now=NOW)
    assert ready["narration"] == short["narration"] and len(plan.clips) == 4
    assert ready["sources"] == script["sources"] and ready["scenes"][0]["narration"] in script["scenes"][0]["narration"]
    assert "coffee pot" in writer.call_args.kwargs["correction"].lower()
    writer.assert_called_once()
    alternate.assert_not_called()
    speech.assert_not_called()
    # Restore of the failed draft is bounded by the persisted edit, not a second writer call.
    worker.prepare_white_story_opening(script, tmp_path, slot="tech_files", queued=False,
                                       allow_files_reselection=True, now=NOW)
    writer.assert_called_once()


def test_shorter_cut_can_never_replace_the_core_claim(tmp_path):
    script = draft(broken=True)
    other_hook = draft(short=True)
    other_hook["scenes"][0]["narration"] = "An unrelated statement."
    failure = FootageMetadataNoMatch(1)
    with pytest.raises(FootageMetadataNoMatch):
        footage.shorter_cut(script, failure, tmp_path, writer=Mock(return_value=other_hook), previous_reel="")
    writer = Mock()
    with pytest.raises(FootageMetadataNoMatch):
        footage.shorter_cut(script, failure, tmp_path, writer=writer, previous_reel="")
    writer.assert_not_called()


def test_prior_opener_rejection_spends_same_alternate_budget(monkeypatch, tmp_path, stock):
    script = draft(broken=True)
    record_rejected_story(tmp_path, DAY, reports("tech_files", "old"), "visual: Scene 0: opening_visual_unfilmable")
    writer = Mock(return_value=draft(short=True, broken=True))
    monkeypatch.setattr(worker, "build_script", writer)
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", alternate := Mock())
    monkeypatch.setattr(evening_render, "cache_narration", speech := Mock())
    with pytest.raises(FootageMetadataNoMatch, match="Scene 1: no_compatible_white_beat"):
        worker.prepare_white_story_opening(script, tmp_path, slot="tech_files", queued=False,
                                           allow_files_reselection=True, now=NOW)
    assert len(rejected_stories(tmp_path, DAY)) == 2
    writer.assert_called_once()
    alternate.assert_not_called()
    speech.assert_not_called()


def test_provider_unavailable_does_not_consume_fallback(monkeypatch, tmp_path):
    script = draft(short=True)
    monkeypatch.setattr(footage, "preflight", Mock(side_effect=FootageReviewUnavailable.from_error(ReviewUnavailable("429"))))
    monkeypatch.setattr(worker, "build_script", writer := Mock())
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", alternate := Mock())
    with pytest.raises(FootageReviewUnavailable):
        worker.prepare_white_story_opening(script, tmp_path, slot="tech_files", queued=False,
                                           allow_files_reselection=True, now=NOW)
    assert not rejected_stories(tmp_path, DAY)
    writer.assert_not_called()
    alternate.assert_not_called()


def test_queued_draft_bypasses_new_preflight(monkeypatch, tmp_path):
    script = draft(broken=True)
    monkeypatch.setattr(footage, "preflight", preflight := Mock())
    ready, plan = worker.prepare_white_story_opening(script, tmp_path, slot="tech_files", queued=True,
                                                     allow_files_reselection=False, now=NOW)
    assert ready is script and plan is None
    preflight.assert_not_called()

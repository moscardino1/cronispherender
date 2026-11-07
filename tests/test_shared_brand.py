import base64
from copy import deepcopy
from datetime import datetime
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
import pytest

from tools import brand
from tools.post_contract import caption
from tools.prepublish_qa import check_carousel, check_reel, QARejected
from tools.publishing_window import in_window, next_window, WindowClosedBeforePublish


@pytest.fixture
def deck(tmp_path):
    photo = tmp_path / "topic.jpg"
    Image.new("RGB", (640, 480), "#687990").save(photo)
    title = "The camera brings processing into the device."
    path = brand.render_cover(photo, title, tmp_path / "slide_1.png", size=(1080, 1350))
    text = caption(title, ["The first supported fact.", "The second supported fact.", "The third supported fact."],
                   "Processing becomes part of the device.", "Which design would you use?", ["Archive"])
    source = "The camera brings photographic processing into the device and produces a finished photograph."
    record = {"caption": text, "headline_claim": {"text": title, "reviewed": True, "evidence": [
        {"publisher": "Archive", "url": "https://example.org/archive", "passage": source, "source_text": source}]},
        "cover_relevance": {"reviewed": True, "model": "fixture/free", "headline": title, "photo_sha256": brand.sha(photo)}}
    (tmp_path / "content.json").write_text(json.dumps(record))
    return tmp_path, path, text, record, photo


def test_same_fixed_chip_and_tokens_for_all_rendered_cards(deck):
    folder, cover, _, _, photo = deck
    cards = [cover, brand.render_cover(photo, "The camera brings processing into the device.", folder / "reel.jpg"),
             brand.render_slide("The process moves inside.", "The source describes the mechanism.", folder / "slide_2.png")]
    cards += [brand.render_end(folder / (lane.replace(" ", "_") + ".png"), lane, "Source: Archive") for lane in brand.LANES]
    for path in cards:
        report = brand.manifest(path)
        assert report["tokens"] == brand.tokens()
        assert brand.validate_card(path, report)
        with Image.open(path) as image:
            assert max(abs(a-b) for a,b in zip(image.getpixel((70,82)), Image.new("RGB", (1,1), brand.ACCENT).getpixel((0,0)))) <= 12
    assert brand.contrast(brand.BACKGROUND, brand.ACCENT) >= 4.5


@pytest.mark.parametrize("damage", ["pixels", "tokens", "overflow", "contrast", "evidence", "off_topic", "missing_photo", "publisher", "strip"])
def test_prepublish_rejects_deliberately_broken_carousel(deck, damage):
    folder, path, text, record, _ = deck
    assert check_carousel(folder, [path], text)["passed"]
    report = brand.manifest(path)
    if damage == "pixels":
        Image.new("RGB", (1080,1350), "black").save(path)
    elif damage == "tokens":
        report["tokens"]["accent"] = "#6633AA"
    elif damage == "overflow":
        report["text"][0]["bounds"][2] = 1200
    elif damage == "contrast":
        report["text"][0].update(foreground="#777777", background="#777777")
    elif damage == "evidence":
        record["headline_claim"]["evidence"] = []
    elif damage == "off_topic":
        record["cover_relevance"]["reviewed"] = False
    elif damage == "publisher":
        text = text.replace("Source: Archive", "Source: An invented publisher")
        record["caption"] = text
    elif damage == "strip":
        from PIL import ImageDraw
        image = Image.open(path).convert("RGB")
        strip = next(t for t in report["text"] if t.get("highlight"))
        ImageDraw.Draw(image).rectangle((strip["box"][0], strip["bounds"][1], strip["box"][2], strip["bounds"][3]), fill=brand.BACKGROUND)
        image.save(path)
        report["sha256"] = brand.sha(path)  # Matching metadata must not hide wrong pixels.
    else:
        report["photo"] = None
    path.with_suffix(".brand.json").write_text(json.dumps(report))
    (folder / "content.json").write_text(json.dumps(record))
    with pytest.raises(QARejected):
        check_carousel(folder, [path], text)
    assert json.loads((folder / "prepublish_qa.json").read_text())["passed"] is False


def test_overflow_fails_at_render_instead_of_clipping(deck):
    with pytest.raises(ValueError, match="overflows"):
        brand.render_slide("The mechanism changes.", "A long explanation. " * 400, deck[0] / "broken.png")


def test_retired_template_cannot_be_selected(deck, monkeypatch):
    from tools.compositor import composite_slide
    monkeypatch.setenv("CRONISPHERE_VISUAL_STYLE", "studio_magazine")
    with pytest.raises(ValueError, match="Deprecated"):
        composite_slide("A title\n\nA fact.", 1, str(deck[0] / "old.png"), str(deck[-1]))


def test_still_scene_is_blocked_before_any_publish_or_video_decode(deck):
    folder, cover, text, record, photo = deck
    reel_cover = brand.render_cover(photo, record["headline_claim"]["text"], folder / "reel_cover.jpg")
    end = brand.render_end(folder / "source_end_card.png", "TECH ORIGINS", "Source: Archive")
    quality = {"brand": {"caption_tokens": brand.tokens(), "cover": brand.manifest(reel_cover), "end": brand.manifest(end)},
               "scene_visuals": [{"scene": 0, "kind": "photo"}]}
    (folder / "caption.txt").write_text(text)
    with pytest.raises(QARejected, match="moving video"):
        check_reel(folder, quality=quality, script={"headline_claim": record["headline_claim"], "scenes": [{}]})


def test_publish_window_and_dst_keep_deferred_work_in_toronto_daytime():
    assert not in_window(datetime.fromisoformat("2026-10-26T11:59:59-04:00"))
    assert in_window(datetime.fromisoformat("2026-10-26T12:00:00-04:00"))
    assert in_window(datetime.fromisoformat("2026-10-26T20:59:59-04:00"))
    assert not in_window(datetime.fromisoformat("2026-10-26T21:00:00-04:00"))
    tomorrow = next_window(datetime.fromisoformat("2026-10-31T21:01:00-04:00"))
    assert tomorrow.isoformat() == "2026-11-01T12:00:00-05:00"


def test_nine_pm_race_stops_before_instagrams_irreversible_request():
    from tools.instagram_graph import _publish_request
    with patch("tools.publishing_window.in_window", return_value=False), patch("tools.instagram_graph.requests.post") as send:
        with pytest.raises(WindowClosedBeforePublish):
            _publish_request("https://graph.facebook.com/example/media_publish", data={})
        send.assert_not_called()


def test_late_episode_is_durable_and_idempotent_with_original_sources(tmp_path):
    from tools.delivery_queue import defer
    script = {"date": "2026-10-26", "narration": "The complete approved story.", "sources": [{"text": "Original reporting"}]}
    (tmp_path / "script.json").write_text(json.dumps(script))
    (tmp_path / "video_quality.json").write_text('{"render_run_id":"123"}')
    storage = {}
    queue = Mock()
    queue.read.side_effect = lambda key: (storage.get(key), "sha" if key in storage else None)
    queue.write.side_effect = lambda record, sha=None: storage.update({record["id"]: deepcopy(record)})
    now = datetime.fromisoformat("2026-10-26T21:05:00-04:00")
    with patch("tools.delivery_queue.DeliveryQueue", return_value=queue):
        result = defer(tmp_path, "news", "2026-10-26", "test", now=now)
        assert result["queued"] is True and result["not_before"] == "2026-10-27T12:00:00-04:00"
        assert storage[result["queue_id"]]["script"] == script
        assert storage[result["queue_id"]]["source_run_id"] == "123"
        defer(tmp_path, "news", "2026-10-26", "test", now=now)
        assert queue.write.call_count == 1
        (tmp_path / "video_quality.json").write_text('{"render_run_id":"456"}')
        defer(tmp_path, "news", "2026-10-26", "test", now=now)
        assert storage[result["queue_id"]]["source_run_id"] == "456"
        assert storage[result["queue_id"]]["superseded_render_runs"] == ["123"]
        (tmp_path / "script.json").write_text(json.dumps({**script, "narration": "A different story."}))
        (tmp_path / "video_quality.json").write_text('{"render_run_id":"789"}')
        defer(tmp_path, "news", "2026-10-26", "test", now=now)
        assert storage[result["queue_id"]]["source_run_id"] == "456"
        assert storage[result["queue_id"]]["script"] == script
        storage[result["queue_id"]]["state"] = "published"
        (tmp_path / "script.json").write_text(json.dumps(script))
        assert defer(tmp_path, "news", "2026-10-26", "test", now=now)["published"] is True
        assert storage[result["queue_id"]]["source_run_id"] == "456"


@pytest.mark.parametrize("prior_hours,expected", [
    ([], "queued_episode_dispatched"),
    ([1, 2, 9], "queued_episode_dispatched"),
    ([12, 12, 12], "queued_daily_budget_retained"),
])
def test_queue_dispatch_is_leased_and_never_acknowledged_without_a_receipt(prior_hours, expected):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("shared_delivery", root / ".github/scripts/dispatch_due_reels.py")
    scheduler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scheduler)
    config = json.loads((root / "editorial/reel_schedule.json").read_text())
    record = {"id":"2026-10-25-news","date":"2026-10-25","slot":"news","state":"queued",
              "not_before":"2026-10-26T12:00:00-04:00","dispatches":[]}
    sent=[]
    api=Mock()
    def request(path, *, method="GET", body=None, **params):
        if path == "/contents/reel-delivery-queue":
            return [{"name":record["id"]+".json"}]
        if path.startswith("/contents/reel-delivery-queue/"):
            if method == "PUT":
                record.update(json.loads(base64.b64decode(body["content"])))
                return {}
            return {"content":base64.b64encode(json.dumps(record).encode()).decode(),"sha":"sha"}
        if path.endswith("/runs"):
            return {"workflow_runs":[{"head_branch":"main", "status":"completed", "conclusion":"success",
                "created_at":f"2026-10-26T{hour:02d}:00:00-04:00"} for hour in prior_hours]}
        if path.endswith("/dispatches"):
            sent.append(body); return {}
        return None
    api.request.side_effect=request
    now=datetime.fromisoformat("2026-10-26T12:10:00-04:00")
    assert scheduler.recover_queue(api,now,config)[0]["status"] == expected
    if expected == "queued_daily_budget_retained":
        assert not sent and record["state"] == "queued"
        return
    assert sent[0]["inputs"]["queue_id"]==record["id"]
    assert record["state"]=="queued"
    assert scheduler.recover_queue(api,now,config)[0]["status"]=="queued_waiting"
    assert len(sent)==1
    assert scheduler.recover_queue(api,datetime.fromisoformat("2026-10-26T21:01:00-04:00"),config)[0]["status"]=="outside_publishing_window"


def test_encoded_still_is_blocked_even_when_it_is_an_mp4(tmp_path):
    import shutil
    import subprocess
    from tools.prepublish_qa import require_moving_scenes
    from tools.tech_video_review import VisualPlanRejected
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('Actual encoded-motion check requires ffmpeg')
    video = tmp_path / 'frozen.mp4'
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'color=c=black:size=320x240:rate=10', '-t', '4', '-c:v',
                    'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', str(video)], check=True)
    with pytest.raises(VisualPlanRejected, match='no detectable visual change'):
        require_moving_scenes(video, [{'start':0,'end':4}], tmp_path)


@pytest.mark.parametrize('lane', brand.LANES)
def test_closing_card_matches_cover_highlights_and_safe_area(tmp_path, lane):
    card = brand.render_end(tmp_path / 'ending.png', lane, 'Source: Archive · Footage: Pexels')
    report = brand.manifest(card)
    body = [item for item in report['text'] if item['text'] != 'CRONISPHERE']
    for item in body:
        left, top, right, bottom = item['bounds']
        assert 76 <= left <= 80
        assert right <= 1002
        assert item['contrast'] >= brand.MIN_CONTRAST
    assert ' '.join(item['text'] for item in body[:2]) == lane
    for item in [*body[:2], body[-2]]:
        assert item['highlight']
        assert item['foreground'] == '#FFFFFF'
        assert item['background'] == '#000000'
        assert item['weight'] == brand.HEADLINE_WEIGHT
    for previous, following in zip(body, body[1:]):
        assert previous['bounds'][3] + 24 < following['bounds'][1]
    assert body[-1]['bounds'][3] <= 1560


def test_translucent_caption_contrast_is_enforced_for_bright_footage(monkeypatch):
    assert brand.caption_style().startswith('Style: Speech,Roboto,58,&H00FFFFFF')
    monkeypatch.setattr(brand, 'CAPTION_OPACITY', 20)
    with pytest.raises(ValueError, match='contrast'):
        brand.caption_style()


@pytest.mark.parametrize("intro,hold", [(3.0, 3.0), (0.0, 3.0), (0.0, 1.5)])
def test_motion_checks_sample_each_exported_scene_after_correct_opening(tmp_path, intro, hold):
    from tools.prepublish_qa import require_moving_scenes
    timings = [{"start": 0, "end": 8}, {"start": 8, "end": 16}]
    with patch("tools.tech_video_review.sample_sheet", return_value=(None, [])) as sample:
        require_moving_scenes(tmp_path / "reel.mp4", timings, tmp_path,
                              opening_seconds=hold, narration_starts_at=intro)
    for scene, call in zip(timings, sample.call_args_list):
        assert all(max(hold, scene["start"] + intro) < stamp < scene["end"] + intro
                   for stamp in call.args[1])


def test_new_cover_has_regular_white_type_on_black_and_legacy_tokens_stay_exact(deck):
    folder, _, _, _, photo = deck
    path = brand.render_cover(photo, "The camera brings processing into the device.", folder / "reel.jpg")
    report = brand.manifest(path)
    titles = [line for line in report["text"] if line["highlight"]]
    assert all(line["weight"] == 400 and line["foreground"] == "#FFFFFF"
               and line["background"] == "#000000" for line in titles)
    legacy = {**brand.tokens(), "version": "cronisphere_blue_glass_v2", "headline_weight": 900}
    legacy.pop("headline_surface")
    assert brand.supported_tokens(legacy)
    assert not brand.supported_tokens({**legacy, "accent": "#6633AA"})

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
        ImageDraw.Draw(image).rectangle(tuple(strip["highlight_box"]), fill=brand.BACKGROUND)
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
    end = brand.render_end(folder / "source_end_card.png", "TECH ORIGINS", "Source: Archive", photo=photo, placement=brand.manifest(reel_cover)["placement"])
    quality = {"brand": {"caption_tokens": brand.tokens(), "cover": brand.manifest(reel_cover), "end": brand.manifest(end)},
               "scene_visuals": [{"scene": 0, "kind": "photo"}]}
    (folder / "caption.txt").write_text(text)
    with pytest.raises(QARejected, match="moving video"):
        check_reel(folder, quality=quality, script={"headline_claim": record["headline_claim"], "scenes": [{}]})


def test_publish_window_and_dst_keep_deferred_work_in_toronto_daytime():
    assert not in_window(datetime.fromisoformat("2026-10-26T08:59:59-04:00"))
    assert in_window(datetime.fromisoformat("2026-10-26T09:00:00-04:00"))
    assert in_window(datetime.fromisoformat("2026-10-26T20:59:59-04:00"))
    assert not in_window(datetime.fromisoformat("2026-10-26T21:00:00-04:00"))
    tomorrow = next_window(datetime.fromisoformat("2026-10-31T21:01:00-04:00"))
    assert tomorrow.isoformat() == "2026-11-01T09:00:00-05:00"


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
        assert result["queued"] is True and result["not_before"] == "2026-10-27T09:00:00-04:00"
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
    record = {"id":"2026-10-25-origins","date":"2026-10-25","slot":"origins","state":"queued",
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
    now=datetime.fromisoformat("2026-10-26T20:30:00-04:00")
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
@pytest.mark.parametrize('placement', ['top', 'bottom'])
def test_closing_card_matches_cover_photo_and_centres_highlights(tmp_path, lane, placement):
    photo = tmp_path / 'topic.jpg'
    Image.new('RGB', (1200, 900), (110, 145, 185)).save(photo)
    cover = brand.render_cover(photo, 'A camera changes how people share photographs.', tmp_path / 'cover.jpg', lane=lane, placement=placement)
    card = brand.render_end(tmp_path / 'ending.png', lane, 'Source: Archive · Footage: Pexels', photo=photo, placement=placement)
    report, opening = brand.manifest(card), brand.manifest(cover)
    assert report['placement'] == opening['placement'] == placement
    assert report['photo'] == opening['photo']
    body = [item for item in report['text'] if item['text'] != 'CRONISPHERE']
    assert body[0]['text'] == lane
    assert any(item['text'] == 'follow @cronispherenews' for item in body)
    assert any(item['text'].startswith('Source:') for item in body)
    for item in body:
        assert item['highlight'] and item['contrast'] >= brand.MIN_CONTRAST
        strip = item['highlight_box']; bounds = item['bounds']
        assert abs((bounds[1] - strip[1]) - (strip[3] - bounds[3])) <= 2
        assert bounds[3] <= 1650
    with Image.open(cover) as a, Image.open(card) as b:
        box = report['photo']['box']
        # Same sharp real-image region; account for JPEG encoding on the cover.
        from PIL import ImageChops, ImageStat
        difference = ImageChops.difference(a.convert('RGB').crop(tuple(box)), b.convert('RGB').crop(tuple(box)))
        assert sum(ImageStat.Stat(difference).mean) / 3 < 3


def test_translucent_caption_contrast_is_enforced_for_bright_footage(monkeypatch):
    assert brand.caption_style().startswith('Style: Speech,Roboto,58,&H00FFFFFF')
    # ASS bottom alignment stays comfortably within the centered square crop.
    margin_v = int(brand.caption_style().split(',')[-2])
    assert 1920 - margin_v <= brand.REEL_CROP_SAFE[3] - 50
    monkeypatch.setattr(brand, 'CAPTION_OPACITY', 20)
    with pytest.raises(ValueError, match='contrast'):
        brand.caption_style()


@pytest.mark.parametrize("intro,hold", [(2.0, 2.0), (3.0, 3.0), (0.0, 3.0), (0.0, 1.5)])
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


def test_photo_choice_is_stable_and_varies_across_real_input_images(tmp_path):
    placements = set()
    for i in range(16):
        photo = tmp_path / f"photo-{i}.png"
        Image.new("RGB", (120, 90), (i * 13, 100, 200)).save(photo)
        first = brand.photo_layout(photo)[1]
        assert brand.photo_layout(photo)[1] == first
        placements.add(first)
    assert placements == {"top", "bottom"}


def test_new_cover_and_end_must_share_photo_and_orientation(tmp_path):
    photo = tmp_path / "photo.png"
    Image.new("RGB", (160, 120), "orange").save(photo)
    cover = brand.manifest(brand.render_cover(photo, "A camera makes photography accessible.", tmp_path / "cover.jpg", placement="top"))
    ending = brand.manifest(brand.render_end(tmp_path / "end.png", "TECH FILES", "Source: Archive", photo=photo, placement="top"))
    brand.require_matching_photo_layout(cover, ending)
    for broken in ({**ending, "placement": "bottom"}, {**ending, "photo": {**ending["photo"], "sha256": "0" * 64}}):
        with pytest.raises(ValueError, match="opening cover"):
            brand.require_matching_photo_layout(cover, broken)
    brand.require_matching_photo_layout({"layout": "image_led_reel_white_on_black_v2"}, {})


@pytest.mark.parametrize('placement', ['top', 'bottom'])
@pytest.mark.parametrize('title', [
    'A transistor can switch or amplify electrical signals.',
    'A small semiconductor device can control electric current and make modern electronic circuits work in many different kinds of equipment.',
])
def test_reel_cover_and_outro_survive_centered_feed_crop(tmp_path, placement, title):
    photo = tmp_path / 'topic.jpg'
    Image.new('RGB', (1200, 900), (90, 155, 205)).save(photo)
    cover = brand.render_cover(photo, title, tmp_path / 'cover.jpg', placement=placement)
    ending = brand.render_end(tmp_path / 'ending.png', 'TECH ORIGINS',
                              'Source: Wikipedia · Footage: Pexels', photo=photo, placement=placement)
    for card in (cover, ending):
        report = brand.manifest(card)
        assert report['crop_safe'] == [64, 420, 1016, 1500]
        for line in report['text']:
            if line['text'] == 'CRONISPHERE':
                continue  # The small full-frame brand chip is decorative.
            x1, y1, x2, y2 = line['highlight_box'] or line['bounds']
            assert 64 <= x1 <= x2 <= 1016 and 420 <= y1 <= y2 <= 1500
        brand.validate_card(card, report)
    broken = brand.manifest(cover)
    next(line for line in broken['text'] if line['highlight'])['highlight_box'][1] = 100
    with pytest.raises(ValueError, match='feed crop'):
        brand.validate_card(cover, broken)

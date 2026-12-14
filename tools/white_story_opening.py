"""Verify that the story footage is present in the encoded White opening and cover."""
from io import BytesIO
import math
import subprocess

from PIL import Image, ImageChops, ImageStat

from tools.news_card_render import FPS, HEADLINE_BOX, SIZE, footage_layout, verify_hot_opening_headline
from tools.news_card_visuals import asset_file
from tools.reel_credits import decoded_frame

GRID_CROP = (0, 240, 1080, 1680)


def require_opening(folder, video, cover, opening, plan, quality, ffmpeg, *, lane, illustrated, large=False, white=False):
    visual = plan["visual"]
    box, transform = footage_layout(hot_opening=large, white=white)
    if visual["kind"] != "cleared_subject_footage" or tuple(plan["content_box"]) != box:
        raise ValueError("White opening requires cleared moving footage of the reviewed story")
    if quality["card_cover_time"] != min(1.2, quality["card_timing"][0]["end"] / 2):
        raise ValueError("White cover must use the reviewed opening frame")
    rendered = [verify_footage_at(folder, video, visual["asset"], box, transform, ffmpeg, 0, timestamp)
                for timestamp in (0, quality["card_cover_time"])]
    with Image.open(cover) as image:
        if image.size != SIZE or HEADLINE_BOX[1] < GRID_CROP[1] or HEADLINE_BOX[3] > GRID_CROP[3]:
            raise ValueError("White cover headline must fit the centered 3:4 grid crop")
        verify_hot_opening_headline(opening, image, *rendered, lane=lane, illustrated=illustrated)
        expected_jpeg = BytesIO()
        frame = rendered[-1]
        if white:
            from tools.white_spoken import clean_cover_frame
            frame = clean_cover_frame(frame)
        frame.save(expected_jpeg, "JPEG", quality=96)
        with Image.open(expected_jpeg) as expected:
            difference = ImageChops.difference(image.convert("RGB"), expected.convert("RGB"))
        if any(high > 3 for _, high in difference.resize((30, 48), Image.Resampling.BOX).getextrema()):
            raise ValueError("White cover does not match the encoded opening frame")


def verify_footage_at(folder, video, asset, box, transform, ffmpeg, start, timestamp):
    footage = asset_file(folder, asset)
    frame = decoded_frame(video, ffmpeg, timestamp)
    index = math.ceil(timestamp * FPS - 1e-7) - round(start * FPS)
    command = [ffmpeg, "-v", "error", "-i", str(footage), "-vf",
               f"{transform},select=eq(n\\,{index})", "-frames:v", "1", "-c:v", "png",
               "-threads", "1", "-f", "image2pipe", "pipe:1"]
    try:
        result = subprocess.run(command, check=True, capture_output=True, timeout=20)
        with Image.open(BytesIO(result.stdout)) as expected:
            difference = ImageChops.difference(frame.crop(box), expected.convert("RGB"))
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Cleared footage must cover the sampled White frames") from exc
    tiles = difference.resize((24, 24), Image.Resampling.BOX)
    if max(ImageStat.Stat(tiles).mean) > 7 or any(high > 55 for _, high in tiles.getextrema()):
        raise ValueError("Encoded White window differs from the cleared footage")
    return frame

"""Render approved white Tech Files cards from local typed visual plans."""
import math
from pathlib import Path
import subprocess

from PIL import Image, ImageChops, ImageDraw, ImageOps

from tools import brand
from tools.news_card_visuals import asset_file

SIZE = (1080, 1920)
FPS = 30
CONTENT = (66, 580, 1014, 1640)
FOOTAGE_BOX = (66, 625, 1014, 1545)
FOOTAGE_FILTER = ("fps=30,scale=948:920:force_original_aspect_ratio=decrease,"
                  "pad=948:920:(ow-iw)/2:(oh-ih)/2:white,setsar=1")
HOT_FOOTAGE_BOX = (32, 604, 1048, 1484)
HOT_FOOTAGE_FILTER = ("fps=30,scale=1016:880:force_original_aspect_ratio=increase,"
                      "crop=1016:880,setsar=1")
WHITE_FOOTAGE_BOX = (32, 594, 1048, 1432)
WHITE_FOOTAGE_FILTER = ("fps=30,scale=1016:838:force_original_aspect_ratio=increase,"
                        "crop=1016:838,setsar=1")
INK = "#181818"
GRAY = "#505050"
RULE = "#dedede"
ACCENT = "#163a7a"
HEADLINE_BOX = (60, 300, 1020, CONTENT[1])
PARODY_LABEL = "PARODY / FICTIONAL DIALOGUE"
HOT_INK = "#101D30"
HOT_BLUE = "#174ADC"


def encoder(*args):
    program, *options = args
    try:
        subprocess.run([program, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, options)],
                       check=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", "replace")[-1200:] if isinstance(exc.stderr, bytes) else str(exc.stderr)[-1200:]
        print(f"ENCODER_FAILED code={exc.returncode} detail={detail.strip()}", flush=True)
        raise


def _fit(draw, value, width, size, *, lines=1, minimum=30):
    for point in range(size, minimum - 1, -2):
        font = brand.font(point)
        try:
            rows = brand.wrap(draw, value, font, width)
        except ValueError:
            continue
        if len(rows) <= lines:
            return rows, font, point
    raise ValueError("Card text exceeds the display area")


def _header(card, source_line, lane, *, synthetic=False, private=True, illustrated=False, white=False):
    hot = illustrated and lane in {"HOT NEWS", "TECH FILES"}
    image = Image.new("RGB", SIZE, "#f8faff" if hot else "#ffffff")
    draw = ImageDraw.Draw(image)
    draw.text((68, 175), "CRONISPHERE", font=brand.font(29, heavy=hot), fill=HOT_INK if hot else GRAY, anchor="lt")
    if hot:
        draw.rounded_rectangle((790, 167, 1012, 220), radius=26, fill=HOT_BLUE)
        draw.text((901, 194), lane, font=brand.font(24, heavy=True), fill="white", anchor="mm")
    else:
        draw.text((1012, 175), lane, font=brand.font(29), fill=GRAY, anchor="rt")
    draw.line((68, 232, 1012, 232), fill=RULE, width=2)
    draw.text((68, 1755), source_line, font=brand.font(26), fill=GRAY, anchor="lt")
    if synthetic or private:
        draw.text((68, 1800), "SYNTHETIC QA / PRIVATE PREVIEW" if synthetic else "PRIVATE PREVIEW",
                  font=brand.font(22), fill=GRAY, anchor="lt")
    if card["kind"] == "meme":
        draw.text((68, 314), PARODY_LABEL, font=brand.font(38), fill=INK, anchor="lt")
    else:
        try:
            rows, font, point = _fit(draw, card["text"], 940, 68, lines=3, minimum=40)
        except ValueError:
            if not white or card["kind"] == "headline":
                raise
            rows, font, point = _fit(draw, card["text"], 940, 52, lines=4, minimum=40)
        for index, row in enumerate(rows):
            top = 311 + index * (point + 13)
            if hot:
                draw.rectangle((64, top - 6, 84 + int(draw.textlength(row, font=font)), top + point + 5), fill=HOT_INK)
            draw.text((74 if hot else 68, top), row, font=font, fill="white" if hot else INK, anchor="lt")
    return image


def verify_hot_opening_headline(display_card, *frames, illustrated=False, lane="HOT NEWS"):
    """Compare actual title glyphs, ignoring codec noise and animated content."""
    def ink_mask(image):
        if image.size != SIZE:
            raise ValueError("Hot opening must use portrait card dimensions")
        return image.crop(HEADLINE_BOX).convert("L").point(lambda level: 255 if level < 128 else 0)

    expected = ink_mask(_header(display_card, "", lane, illustrated=illustrated))
    expected_ink = expected.histogram()[255]
    for frame in frames:
        different = ImageChops.difference(ink_mask(frame), expected).histogram()[255]
        if different > expected_ink * .02:
            raise ValueError("Rendered Hot headline differs from the verified claim")


def _parody(image, input_folder, asset, text, *, loud=False):
    left, top, width, height = 66, 588, 948, 750
    with Image.open(asset_file(input_folder, asset)) as source:
        painting = ImageOps.fit(source.convert("RGB"), (width, height), Image.Resampling.LANCZOS)
    image.paste(painting, (left, top))
    draw = ImageDraw.Draw(image)
    if asset.get("library_id"):
        for index, line in enumerate(line.strip() for line in text.splitlines() if line.strip()):
            y = 980 + 118 * index
            punch = loud and index == 2
            draw.rounded_rectangle((90, y, 990, y + 104), radius=26,
                                   fill="#F6E05C" if punch else "#ffffff",
                                   outline="#5024D1" if loud else HOT_INK, width=4 if punch else 3)
            rows, font, point = _fit(draw, line, 850, 42, lines=2, minimum=26)
            top_line = y + (104 - len(rows) * (point + 7)) // 2
            for row, value in enumerate(rows):
                draw.text((540, top_line + row * (point + 7)), value, font=font, fill=HOT_INK, anchor="mt")
        return
    for x, y in [(left + 12, top - 15), (left + width - 110, top + height - 16)]:
        draw.polygon([(x, y+7), (x+90, y), (x+99, y+25), (x+8, y+33)], fill="#e7dfc4")
    quotes = dict(line.split(":", 1) for line in text.splitlines() if line.strip())
    boxes = {"left": (93, 641, 427, 788), "right": (665, 641, 989, 788), "centre": (332, 1127, 755, 1274)}
    for index, speaker in enumerate(asset["speakers"]):
        punch = loud and index == 2
        x, y, r, b = boxes[speaker["position"]]
        target = (round(left + width * speaker["point"][0]), round(top + height * speaker["point"][1]))
        origin = ((x + r) // 2, y if speaker["position"] == "centre" else b)
        draw.line((origin, target), fill="black", width=10)
        draw.line((origin, target), fill="white", width=5)
        draw.ellipse((target[0]-7, target[1]-7, target[0]+7, target[1]+7), fill="#ffffff", outline=INK, width=2)
        draw.rounded_rectangle((x, y, r, b), radius=13, fill="#ffffff", outline=INK, width=2)
        draw.text((x+18, y+13), speaker["name"], font=brand.font(27), fill=ACCENT, anchor="lt")
        rows, font, point = _fit(draw, quotes[speaker["name"]].strip(), r-x-36, 35, lines=2)
        for index, row in enumerate(rows):
            draw.text((x+18, y+53+index*(point+7)), row, font=font, fill=INK, anchor="lt")




def archival_label(asset):
    image = Image.new("RGB", (958, 48), "#f8faff")
    ImageDraw.Draw(image).text((8, 8), f"ARCHIVAL FOOTAGE · {asset['archival_year']}",
                               font=brand.font(28, heavy=True), fill=HOT_INK, anchor="lt")
    return image

def footage_layout(*, hot_opening=False, white=False):
    if white:
        return WHITE_FOOTAGE_BOX, WHITE_FOOTAGE_FILTER
    return (HOT_FOOTAGE_BOX, HOT_FOOTAGE_FILTER) if hot_opening else (FOOTAGE_BOX, FOOTAGE_FILTER)


def hot_parody_start(start, end):
    return round((start + end) * FPS / 2) / FPS


def hot_parody_plates(script, card, visual, folder):
    from tools.spoken_text import complete_sentences

    sources = "Source · " + " / ".join(dict.fromkeys(source["newsroom"] for source in script["sources"]))
    options = {"synthetic": script.get("hot_synthetic") is True,
               "private": not script.get("hot_preview_provenance"), "illustrated": True,
               "white": bool(script.get("white_spoken"))}
    painting = _header(card, sources, "HOT NEWS", **options)
    _parody(painting, folder, visual["asset"], card["text"], loud=bool(script.get("white_motion")))
    sentence = complete_sentences(script["narration"])[card["sentence_indexes"][0]]
    fact = _header({**card, "kind": "big_number", "text": sentence}, sources, "HOT NEWS", **options)
    return fact, painting

def _fact_panel(fact, path, *, white=False):
    panel = Image.new("RGBA", (948, 250))
    draw = ImageDraw.Draw(panel)
    left = 34 if white else 6
    if white:
        draw.rounded_rectangle((1, 3, 946, 239), radius=25, fill="#eaf0fc", outline="#b3c5e6", width=3)
        draw.rounded_rectangle((1, 20, 9, 220), radius=4, fill=HOT_BLUE)
    else:
        draw.line((0, 8, 947, 8), fill=RULE, width=2)
    if fact["label"]:
        draw.text((left, 31), fact["label"], font=brand.font(32), fill=GRAY, anchor="lt")
    value = fact["value"]
    rows, font, point = _fit(draw, value, 878 if white else 918, 95 if fact["label"] else 59,
                             lines=1 if fact["label"] else 2, minimum=32)
    top = 88 if fact["label"] else (239 - len(rows) * (point + 10)) // 2 if white else 37
    for i, row in enumerate(rows):
        draw.text((left, top + i*(point+10)), row, font=font,
                  fill=ACCENT if fact["label"] else INK, anchor="lt")
    if path is not None:
        panel.save(path)
    return panel


def fact_plate(fact):
    return _fact_panel(fact, None, white=True)


def render_card_segments(script, scenes, words, plans, folder, ffmpeg, ffprobe, *, hot_claim=None):
    """Render visual segments only. Shared packaging handles the original audio."""
    from tools.evening_render import dump, source_credits
    from tools.news_card_plan import hot_opening_card
    from tools.white_story_edit import parody_time, reveals as spoken_reveals
    from tools.white_motion import LEFT as MOTION_LEFT, layout as motion_layout

    folder = Path(folder)
    cards = script["cards"]
    if len(cards) != len(scenes) or len(plans) != len(cards) or not words:
        raise ValueError("Every card needs a timed interval and a verified visual plan")
    source_line = "Source · " + " / ".join(dict.fromkeys(line.split(" / ", 1)[0] for line in source_credits(script["sources"])))
    opening = hot_opening_card(script, hot_claim) if hot_claim is not None else None
    parts, report = [], []
    white = bool(script.get("white_spoken"))
    for index, (card, timing, visual) in enumerate(zip(cards, scenes, plans)):
        seconds = timing["end"] - timing["start"]
        if not math.isfinite(seconds) or seconds < .25:
            raise ValueError("Every card needs enough time to read its content")
        synthetic = script.get("hot_synthetic") is True or script.get("files_white_synthetic") is True
        display_card = opening if index == 0 and opening is not None else card
        image = _header(display_card, source_line,
                        "HOT NEWS" if script.get("slot") == "hot" else "TECH FILES", synthetic=synthetic,
                        private=not (script.get("hot_preview_provenance") or script.get("files_white_format")),
                        illustrated=script.get("hot_layout") == "illustrated_v1" or bool(script.get("files_white_format")),
                        white=white)
        kind = visual["kind"]
        if kind == "cleared_subject_footage" and visual["asset"].get("archival_year"):
            label = archival_label(visual["asset"])
            image.paste(label, (60, 1444 if white else 1562))
        parody_start = None
        shortened = kind == "parody_art" and (white or script.get("hot_white_edit") == "footage_first_v1")
        if shortened:
            image, painting = hot_parody_plates(script, card, visual, folder)
            painting_path = folder / f"card-{index:02d}-parody.png"
            painting.save(painting_path)
            parody_start = (parody_time if white else hot_parody_start)(timing["start"], timing["end"])
        elif kind == "parody_art":
            _parody(image, folder, visual["asset"], card["text"])
        moving_facts = spoken_reveals(script, visual, words, timing) if white and kind == "sourced_fact_graphic" else None
        diagram, fact_tops = motion_layout(script, index, card, timing, words, moving_facts) if moving_facts is not None else ([], [])
        # The header stays in the lower panel and starts with the beat.
        if diagram:
            image.paste(diagram[0].image, (MOTION_LEFT, diagram[0].top))
        plate = folder / f"card-{index:02d}.png"
        image.save(plate)
        inputs = ["-loop", "1", "-framerate", FPS, "-i", plate]
        filters, base, reveals = [], "0:v", []
        box = list(CONTENT if not white else (66, 580, 1014, 1476))
        if shortened:
            inputs += ["-loop", "1", "-framerate", FPS, "-i", painting_path]
            split = round(parody_start * FPS) - round(timing["start"] * FPS)
            filters.append(f"[0:v][1:v]overlay=0:0:enable='gte(n,{split})'[painting]")
            base = "painting"
        elif kind == "sourced_fact_graphic":
            facts = visual["facts"]
            if moving_facts is not None:
                spoken = {row["sentence_index"]: row for row in facts}
                facts = [spoken[row["sentence_index"]] for row in moving_facts]
            # A one-sentence card still moves, using a rule instead of
            # printing the same sentence below the title.
            for i, fact in enumerate(facts if white else facts or [{"label": "", "value": ""}]):
                path = folder / f"card-{index:02d}-fact-{i}.png"
                if fact["value"]:
                    _fact_panel(fact, path, white=white)
                else:
                    rule = Image.new("RGBA", (948, 250))
                    ImageDraw.Draw(rule).rectangle((0, 0, 947, 14), fill=ACCENT)
                    rule.save(path)
                inputs += ["-loop", "1", "-framerate", FPS, "-i", path]
                stamp = (moving_facts[i]["at"] - timing["start"] if white
                         else round((.10 + i*.23) * min(seconds, 3.5), 4))
                reveals.append(stamp)
                top = fact_tops[i] if white else 638 + 296 * i
                filters.append(f"[{base}][{i + 1}:v]overlay=x='66+44*max(0,1-(t-{stamp})/.22)':"
                               f"y={top}:enable='gte(t,{stamp})'[fact{i}]")
                base = f"fact{i}"
            for i, layer in enumerate(diagram[1:]):
                path = folder / f"card-{index:02d}-motion-{i}.png"
                layer.image.save(path)
                track = len(filters) + 1
                inputs += ["-loop", "1", "-framerate", FPS, "-i", path]
                stamp = layer.at - timing["start"]
                filters.append(f"[{base}][{track}:v]overlay=x='{MOTION_LEFT}+36*max(0,1-(t-{stamp})/.22)':"
                               f"y={layer.top}:enable='gte(t,{stamp})'[step{i}]")
                base = f"step{i}"
        elif kind == "cleared_subject_footage":
            path = asset_file(folder, visual["asset"])
            inputs += ["-stream_loop", "-1", "-i", path]
            footage_box, transform = footage_layout(
                hot_opening=index == 0 and script.get("hot_white_edit") == "footage_first_v1", white=white)
            x, y, _, _ = footage_box
            filters += [f"[1:v]{transform}[clip]", f"[0:v][clip]overlay={x}:{y}[subject]"]
            base, box = "subject", list(footage_box)
        if filters:
            inputs += ["-filter_complex_threads", "1", "-filter_complex", ";".join(filters), "-map", f"[{base}]"]
        else:
            inputs += ["-map", "0:v:0"]
        part = folder / f"card-{index:02d}.mp4"
        frames_count = round(timing["end"] * FPS) - round(timing["start"] * FPS)
        encoder(ffmpeg, *inputs, "-an", "-frames:v", frames_count, "-r", FPS, "-c:v", "libx264",
                "-preset", "ultrafast", "-threads", "2", "-crf", "19", "-pix_fmt", "yuv420p", part)
        report.append({"kind": card["kind"], "text": card["text"], **timing, "visual": visual, "frames": frames_count,
                       "content_box": box, "reveals": reveals, "parody_label": PARODY_LABEL if kind == "parody_art" else None})
        if moving_facts is not None:
            report[-1]["spoken_reveals"] = moving_facts
        if parody_start is not None:
            report[-1]["parody_start"] = parody_start
        if index == 0 and opening is not None:
            report[-1]["display_text"] = opening["text"]
        parts.append(part)
    dump(folder / "card_plan.json", report)
    return parts

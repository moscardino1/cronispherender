"""Narration-timed diagrams for White Meme, kept outside the subtitle rail."""
from dataclasses import dataclass
import re

from PIL import Image, ImageDraw

from tools import brand
from tools.white_spoken import PAPER

VERSION = "white_motion_v1"
LEFT = 66
WIDTH = 948
RIBBON_TOP = 594
BLUE = "#5024D1"
MINT = "#37DCA6"
INK = "#101D30"
RED = "#A42F3E"

# Match only this explicitly narrated condition. Other stories use their
# source-bound fact reveals without adding an implied cause or outcome.
SAFETY_GATE = re.compile(
    r"\bwould block (?:the release of )?new (?:AI )?models that fail "
    r"(?:to meet )?government safety standards\b", re.I
)


@dataclass(frozen=True)
class Layer:
    top: int
    at: float
    image: Image.Image


def require_capability(capabilities, script=None):
    if (script is None or script.get("white_motion")) and capabilities.get("white_motion_version") != VERSION:
        raise ValueError("White export requires the matching motion renderer")


def ribbon(index, count, *, proposed):
    image = Image.new("RGB", (WIDTH, 82), PAPER)
    draw = ImageDraw.Draw(image)
    labels = {1: "WHAT CHANGED", 2: "HOW IT WORKS", 3: "WHAT HAPPENS NEXT"}
    name = "PROPOSED RELEASE RULE" if proposed else labels.get(index, "THE NEXT BEAT")
    draw.rounded_rectangle((1, 18, 13, 66), 6, fill=MINT)
    draw.text((30, 26), name, fill=BLUE, font=brand.font(29, heavy=True), anchor="lt")
    for beat in range(count):
        x = WIDTH - (count - beat) * 48 - 20
        draw.rounded_rectangle((x, 39, x + 34, 46), 3, fill=MINT if beat == index else BLUE if beat < index else "#B5C7E5")
    return image


def gate_step(title, *, blocked=False, connector=False):
    image = Image.new("RGB", (WIDTH, 139), PAPER)
    draw = ImageDraw.Draw(image)
    if connector:
        draw.line((WIDTH // 2, 2, WIDTH // 2, 22), fill=BLUE, width=4)
        draw.polygon([(WIDTH // 2 - 6, 17), (WIDTH // 2 + 6, 17), (WIDTH // 2, 24)], fill=BLUE)
    draw.rounded_rectangle((20, 26, WIDTH - 21, 132), 22, fill=RED if blocked else "#EEE9FD",
                           outline=RED if blocked else "#9CB5E7", width=2)
    draw.text((WIDTH // 2, 61), title, font=brand.font(43, heavy=True),
              fill="white" if blocked else INK, anchor="mt")
    return image


def layout(script, index, card, timing, words, cues):
    if not script.get("white_motion") or index == 0:
        return [], [638 + 296 * row for row in range(len(cues))]
    if script["white_motion"] != VERSION:
        raise ValueError("Unknown White motion layout")

    start, end = timing["start"], timing["end"]
    stamps = {}
    if len(cues) <= 1 and SAFETY_GATE.search(card["text"]):
        for word in words:
            if start <= word["start"] < end:
                stamps.setdefault(re.sub(r"\W+", "", word["text"]).lower(), word["start"])
    stages = [stamps.get(word) for word in ("models", "fail", "standards")]
    proposed = (all(value is not None for value in stages)
                and stages[0] < stages[1] < stages[2] < end - .34)
    layers = [Layer(RIBBON_TOP, start, ribbon(index, len(script["cards"]), proposed=proposed))]
    if not proposed:
        return layers, [710 + 306 * row for row in range(len(cues))]
    for index, (at, title) in enumerate(zip(stages, ("New AI model", "Fails safety standards", "Release would be blocked"))):
        layers.append(Layer(695 + index * 139, at, gate_step(title, blocked=index == 2, connector=index > 0)))
    return layers, [1130] if cues else []

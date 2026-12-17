"""Story angles and rotation for the mandatory White Story parody inset."""
from datetime import date
import hashlib
import re

from tools.reel_formats import series_for

VERSION = "white_story_meme_v1"
NARRATED = "white_story_meme_v2"
DECK = {
    "privacy": (r"eavesdropp\w*|always[- ]listening|privacy|surveillance",
                ("eavesdropper", "met_744466"),
                ("SHHH. I’M TAKING MINUTES.", "THE WALLS WANT A LOGIN.")),
    "empire": (r"antitrust|monopol\w*|market dominance",
               ("met_342053", "met_371002"),
               ("THE EMPIRE WOULD LIKE A WORD.", "COMPETITION HAS LEFT THE ROOM.")),
    "cope": (r"outages?|downtime|service disruption",
             ("met_341322", "met_459504"),
             ("THE STATUS PAGE IS DOING GREAT.", "HAVE YOU TRIED TURNING IT ON?")),
    "detention": (r"suspensions?|suspended|detentions?",
                  ("village-school", "met_337725"),
                  ("ACHIEVEMENT UNLOCKED. DETENTION.", "PLEASE REPORT TO THE OFFICE.")),
    "layoffs": (r"layoffs?|lay(?:ing)? off|job cuts|cuts? jobs|restructur\w*",
                ("met_195382", "met_392958"),
                ("FEWER HUMANS. MORE SYNERGY.", "THE ORG CHART NEEDED A DIET.")),
    "chips_export": (r"chips?|export(?:s|ed| controls?)?|china|sanctions?|smuggl\w*|nvidia",
                     ("met_44410", "met_35952"),
                     ("FOREIGN POLICY, IN THE CART.", "PLEASE DECLARE YOUR MICROCHIPS.")),
    "regulator": (r"regulators?|congress|hearings?|investigat\w*|bans?|lawsuits?|charged",
                  ("met_755026", "met_744279"),
                  ("THE REGULATOR IS TYPING.", "PLEASE HOLD FOR OVERSIGHT.")),
    "safety": (r"safety|guardrails?|responsible|alignment|polic(?:y|ies)",
               ("met_22739", "met_22469"),
               ("SAFETY, NOW WITH MORE PR.", "THE GUARDRAIL GOT A PRESS BADGE.")),
    "money": (r"prices?|pricing|subscriptions?|billions?|revenue|raises?|valuation",
              ("met_237071", "met_449912"),
              ("THE INVOICE IS THE PRODUCT.", "THE PRICE TAG HAS A ROAD MAP.")),
    "founder": (r"ceo|chief executive|vision|mission|humanity",
                ("met_11334", "met_342660"),
                ("THE FUTURE HAS A SUBSCRIPTION.", "PLEASE CLAP FOR THE VISION.")),
    "agent_launch": (r"agents?|assistants?|computer[- ]use|desktop control|automat\w*|launch\w*|features?",
                     ("met_54432", "met_415319"),
                     ("THE LAPTOP HAS A LAPTOP NOW.", "{actor}PAY THE CURSOR.")),
    "fallback": (None, ("met_371700", "met_343561", "met_788244"),
                 ("THE CURRENT THING, EXPLAINED.", "SOURCES BELOW. SARCASM ABOVE.", "REAL FOOTAGE. ODD INCENTIVES.")),
}
# The taller tablet engravings need different crops in the wide video inset.
VIDEO_FOCAL_POINTS = {"met_415319": [.5, .05], "met_54432": [.5, .85]}
ACTOR = re.compile(r"\b(OpenAI|Apple|NVIDIA|Meta|Google|Microsoft|Amazon)\b", re.I)
LEGACY_ART = {
    "eavesdropper": {"id": "eavesdropper", "path": "assets/white-story/eavesdropper.jpg",
                    "license": "public_domain", "tags": ["privacy"], "focal_point": [.42, .45],
                    "credit": "Nicolaes Maes, Eavesdropper with a Scolding Woman (1655), public domain",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Nicolaes_Maes_-_Eavesdropper_with_a_Scolding_Woman_-_WGA13817.jpg"},
    "village-school": {"id": "village-school", "path": "assets/white-story/village-school.jpg",
                       "license": "public_domain", "tags": ["detention"], "focal_point": [.45, .51],
                       "credit": "Jan Steen, The Village School, National Gallery of Ireland, public domain",
                       "source_url": "https://commons.wikimedia.org/wiki/File:Jan_Steen_-_The_Village_School_(National_Gallery_of_Ireland).jpg"},
}


class MemeMissing(ValueError):
    pass


def fail(reason):
    print(f"WHITE_STORY meme_missing reason={reason}", flush=True)
    raise MemeMissing(f"meme_missing: {reason}")


def angle_for(script):
    headline = script["headline_claim"]["text"]
    reviewed = " ".join(scene["narration"] for scene in script["scenes"])
    excerpts = " ".join(ref["quote"] for scene in script["scenes"] for ref in scene.get("evidence", []))
    for text in (headline, reviewed, excerpts):
        for angle, (pattern, _, _) in DECK.items():
            if pattern and re.search(r"\b(?:" + pattern + r")\b", text, re.I):
                return angle
    return "fallback"


def select(script):
    angle = angle_for(script)
    _, assets, lines = DECK[angle]
    series = series_for(script)
    offset = int.from_bytes(hashlib.sha256(f"{series}|{angle}".encode()).digest()[:8], "big")
    # Advance a seeded rotation by one slot per editorial date.
    ordinal = date.fromisoformat(script["date"]).toordinal()
    art_id = assets[(offset + ordinal) % len(assets)]
    punchline = lines[(offset // len(assets) + ordinal) % len(lines)]
    actor = ACTOR.search(script["headline_claim"]["text"])
    return angle, art_id, punchline.format(actor=f"{actor[0].upper()}, " if actor else "")


def narrated_bundle(script, root):
    from tools.spoken_text import complete_sentences
    from tools.tech_video_editor import digest

    beats = [(i, sentence, scene.get("evidence", [])) for i, scene in enumerate(script["scenes"])
             for sentence in complete_sentences(scene["narration"])]
    last = beats[-1][1] if beats else ""
    choice = None
    for index, sentence, refs in beats:
        excerpts = " ".join(ref["quote"] for ref in refs)
        if (re.search(r"\bchip companies\b.*\bweight\b.*\bindex\b", sentence, re.I)
                and re.search(r"\bweight on the S&P 500\b", excerpts, re.I)
                and sentence == last and script["scenes"][index]["narration"].strip() != sentence):
            choice = (index, sentence, refs, "index_concentration",
                      "A few chip stocks are doing the heavy lifting for the whole market.",
                      (("met_371002", "GROUP PROJECT: CHIP STOCKS."),), sentence)
            break
    if choice is None:
        candidates = [(i, s, refs) for i, s, refs in beats if s != last and refs and 5 <= len(s.split()) <= 16]
        for angle in DECK:
            pattern, assets, lines = DECK[angle]
            if angle == "agent_launch":
                pattern += r"|controls computers|desktop software"
            hit = next(((i, s, refs) for i, s, refs in candidates if pattern is None
                        or re.search(r"\b(?:" + pattern + r")\b", s, re.I)), None)
            if hit:
                index, sentence, refs = hit
                choice = (index, sentence, refs, angle, sentence,
                          tuple(zip(assets, lines)), None)
                break
    if choice is None:
        fail("no_short_reviewed_spoken_beat")
    index, sentence, refs, angle, line, pairs, moved = choice
    ordinal = date.fromisoformat(script["date"]).toordinal()
    seed = int(digest([series_for(script), angle])[:8], 16) + ordinal
    actor = ACTOR.search(script["headline_claim"]["text"])
    for offset in range(min(2, len(pairs))):
        asset_id, punchline = pairs[(seed + offset) % len(pairs)]
        try:
            asset, _, art_sha = asset_for(asset_id, root)
        except MemeMissing:
            if offset + 1 == min(2, len(pairs)):
                raise
            continue
        return {"version": NARRATED, "angle": angle, "art": asset_id, "art_sha256": art_sha,
                "art_credit": asset["credit"], "art_source_url": asset["source_url"],
                "punchline": punchline.format(actor=f"{actor[0].upper()}, " if actor else ""),
                "beat": {"scene": index, "sentence": sentence, "evidence_sha256": digest(refs)},
                "spoken_text": line, "moved_sentence": moved}


def body_script(script, plan):
    moved = plan.get("moved_sentence")
    if not moved:
        return script
    scenes = [dict(scene) for scene in script["scenes"]]
    scene = scenes[plan["beat"]["scene"]]
    if not scene["narration"].endswith(moved):
        fail("cannot_move_reviewed_beat")
    scene["narration"] = scene["narration"].removesuffix(moved).rstrip()
    return {**script, "scenes": scenes, "narration": " ".join(s["narration"] for s in scenes)}


def spoken_script(script, plan):
    body = body_script(script, plan)
    line = plan["spoken_text"]
    return {**body, "narration": body["narration"] + " " + line,
            "scenes": [*body["scenes"], {"narration": line}]}


def asset_for(asset_id, root):
    from tools import brand, brand_current

    try:
        asset = LEGACY_ART.get(asset_id) or brand_current.library()[asset_id]
        path = root / asset["path"]
        if (asset["license"] not in {"cc0", "public_domain"} or not asset["tags"]
                or not asset["source_url"].startswith("https://") or not asset["credit"]
                or path.is_symlink() or not path.is_file()):
            fail(f"unavailable_or_uncleared_art:{asset_id}")
        digest = brand.sha(path)
        if asset.get("sha256", digest) != digest:
            fail(f"art_bytes_changed:{asset_id}")
        if asset_id in VIDEO_FOCAL_POINTS:
            asset = {**asset, "focal_point": VIDEO_FOCAL_POINTS[asset_id]}
        return asset, path, digest
    except (KeyError, OSError) as exc:
        fail(f"unavailable_art:{asset_id}:{type(exc).__name__}")
    except ValueError as exc:
        if isinstance(exc, MemeMissing):
            raise
        fail(f"invalid_art_library:{type(exc).__name__}")

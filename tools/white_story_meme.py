"""Story angles and rotation for the mandatory White Story parody inset."""
from datetime import date
import hashlib
import re

VERSION = "white_story_meme_v1"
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
HOT_PAINTINGS = {
    "met_438817": ("Edgar Degas, The Dance Class (1874)",
                   "862cec29085e76e237c7dfee541030e8b93ce8b5f7d14a82f61c78f9cca5af88"),
    "met_436535": ("Vincent van Gogh, Wheat Field with Cypresses (1889)",
                   "a27d650e30b3ce7023b83bc923b8cb531dbbf336a85602e25e67cc4bb13bb49d"),
    "met_435868": ("Paul Cézanne, The Card Players (1890–92)",
                   "ccf5e07edd67646a30c29fd64524c459861651c04c2c75a08c00728dc51fc074"),
    "met_435882": ("Paul Cézanne, Still Life with Apples and a Pot of Primroses (ca. 1890)",
                   "5f69eef713a169e948e0063fc25bae275559da428eaa052df0a33feff589af46"),
    "met_925118": ("Johann Georg Platzer, Amusement at the Court (ca. 1738)",
                   "8a7881c95718bd4c2f686efd22cf75da594584a1fb9bcf4fe886fdb1f6450c60"),
    "met_435997": ("Pierre-Auguste Cot, The Storm (1880)",
                   "8c4cf9bda3f68bc9c7c82f7353d35d48fa84a181f65967cb5ca50fc86f55d64f"),
    "met_11050": ("Martin Johnson Heade, Approaching Thunder Storm (1859)",
                  "465e0d24d5bd0c32f8092c79f59e65e5b996d625dcf4e6961b9c7e84f625c9e7"),
    "met_439333": ("Julius von Leypold, Wanderer in the Storm (1835)",
                   "c2d82d3ecb5cb0a2774dd30e88aae631cdba010c0e8f55e6baa84f4a1ea5b280"),
    "met_438129": ("Giovanni Battista Tiepolo, The Meeting of Antony and Cleopatra (ca. 1745–47)",
                   "48052dc7bddb109bf145c2c939aaba6f4787ed20ed3858e192f7aa96613c9025"),
    "met_437525": ("Peter Paul Rubens, The Feast of Acheloüs (ca. 1615)",
                   "67bc78e7390b88da0f1e7cb33a480248295d5aaf340bc09040f5d4d774a5bd5f"),
    "met_436838": ("Georges de La Tour, The Fortune-Teller (probably 1630s)",
                   "304888a404068aeb9916d9a05bf26a5fdb6844c7b4c0a2f09b4573da1b4bc77f"),
}
# Tags describe the visible mood/action in each cleared work. Angle tags below
# describe the kind of joke the story is making, not the story's subject words.
PAINTING_TAGS = {
    "met_438817": {"performance", "group", "instruction"},
    "met_436535": {"nature", "isolation"},
    "met_435868": {"strategy", "stakes", "game"},
    "met_435882": {"objects", "abundance", "still_life"},
    "met_925118": {"celebration", "crowd", "performance"},
    "met_435997": {"storm", "flight", "romance"},
    "met_11050": {"storm", "nature", "threat"},
    "met_439333": {"isolation", "storm", "nature"},
    "met_438129": {"meeting", "power", "crowd"},
    "met_437525": {"celebration", "feast", "abundance"},
    "met_436838": {"deception", "distraction", "crowd"},
    "eavesdropper": {"spying", "privacy", "suspicion"},
    "village-school": {"authority", "discipline", "confusion"},
}
ANGLE_TAGS = {
    "privacy": {"spying", "privacy", "suspicion"},
    "empire": {"power", "meeting", "crowd"},
    "cope": {"storm", "flight", "threat", "confusion"},
    "detention": {"discipline", "instruction", "authority"},
    "layoffs": {"isolation", "flight", "threat"},
    "chips_export": {"stakes", "strategy", "deception"},
    "regulator": {"authority", "meeting", "discipline"},
    "safety": {"threat", "storm", "suspicion"},
    "money": {"abundance", "stakes", "game", "deception"},
    "founder": {"performance", "power", "celebration"},
    "agent_launch": {"instruction", "strategy", "distraction"},
    "fallback": set(),
}
PAINTING_ROTATION = (*LEGACY_ART, *HOT_PAINTINGS)
LEGACY_PAINTING_ROTATION = (*LEGACY_ART, "met_438817", "met_436535", "met_435868", "met_435882")
HOT_PICKER = "tagged_paintings_v1"


class MemeMissing(ValueError):
    pass


def fail(reason):
    print(f"WHITE_STORY meme_missing reason={reason}", flush=True)
    raise MemeMissing(f"meme_missing: {reason}")


def angle_for(script):
    if script.get('locked_preview'):
        from tools.locked_reel_preview import active

        if active(script):
            # The word "launch" in this preview is a rocket, not an AI agent.
            return "fallback"
    headline = script["headline_claim"]["text"]
    reviewed = " ".join(scene["narration"] for scene in script["scenes"])
    excerpts = " ".join(ref["quote"] for scene in script["scenes"] for ref in scene.get("evidence", []))
    for text in (headline, reviewed, excerpts):
        for angle, (pattern, _, _) in DECK.items():
            if pattern and re.search(r"\b(?:" + pattern + r")\b", text, re.I):
                return angle
    return "fallback"


def select(script):
    from tools.white_story import story_series

    angle = angle_for(script)
    _, assets, lines = DECK[angle]
    series = story_series(script)
    offset = int.from_bytes(hashlib.sha256(f"{series}|{angle}".encode()).digest()[:8], "big")
    # Advance a seeded rotation by one slot per editorial date.
    ordinal = date.fromisoformat(script["date"]).toordinal()
    art_id = assets[(offset + ordinal) % len(assets)]
    punchline = lines[(offset // len(assets) + ordinal) % len(lines)]
    actor = ACTOR.search(script["headline_claim"]["text"])
    if script.get("edition") == "tech_drawn" and punchline == "REAL FOOTAGE. ODD INCENTIVES.":
        punchline = "TINY DIAGRAM. BIG FEELINGS."
    return angle, art_id, punchline.format(actor=f"{actor[0].upper()}, " if actor else "")


def hot_selection(script, angle, punchline):
    """Keep the reviewed subject in the joke and avoid already used artwork."""
    from tools.daily_news_sources import headline_words

    picker = script.get("hot_meme_picker")
    if picker not in (None, HOT_PICKER):
        fail("unknown_hot_meme_picker")
    excluded = set(script.get("previous_meme_art", ()))
    def candidates_for(rotation, tagged):
        unused = [art for art in rotation if art not in excluded]
        if not tagged:
            return unused
        tags = ANGLE_TAGS.get(angle, set())
        scores = {art: len(tags & PAINTING_TAGS[art]) for art in unused}
        best = max(scores.values(), default=0)
        return [art for art in unused if scores[art] == best] if best else unused

    def pick(candidates):
        if not candidates:
            fail("no_unused_paintings")
        seed = hashlib.sha256(f"{script['date']}|{headline}".encode()).digest()
        return candidates[int.from_bytes(seed[:8], "big") % len(candidates)]

    headline = script["headline_claim"]["text"]
    selected_art = pick(candidates_for(PAINTING_ROTATION, True)) if picker == HOT_PICKER else pick(
        candidates_for(LEGACY_PAINTING_ROTATION, False))
    # Exports made during the unversioned tagged-picker release already bind
    # their painting. Accept that deterministic choice without changing old art.
    if picker is None and isinstance(script.get("white_story_meme"), dict):
        bound = script["white_story_meme"]
        if bound.get("art") != selected_art:
            tagged_art = pick(candidates_for(PAINTING_ROTATION, True))
            if bound.get("art") == tagged_art:
                selected_art = tagged_art
    actor = ACTOR.search(headline)
    words = set(headline_words({"title": headline}))
    tokens = [token for token in re.findall(r"[A-Za-z][A-Za-z0-9-]*", headline)
              if (token.lower() in words or token.lower().rstrip("s") in words)
              and not re.fullmatch(r"announc\w*|unveil\w*|launch\w*|reveal\w*|introduc\w*", token, re.I)]
    if actor:
        tokens = [actor[0], *(token for token in tokens if token.casefold() != actor[0].casefold())]
    subject = " ".join(tokens[:2])[:24] or headline.split()[0][:24]
    if angle == "fallback":
        punchline = f"{subject} has entered the group chat."
    else:
        if actor and punchline.startswith(f"{actor[0].upper()}, "):
            punchline = f"{actor[0]}, {punchline.split(', ', 1)[1].lower()}"
        else:
            punchline = f"{subject}: {punchline.lower()}"
    return selected_art, punchline


def asset_for(asset_id, root):
    from tools import brand, brand_current

    try:
        if asset_id in HOT_PAINTINGS:
            credit, digest = HOT_PAINTINGS[asset_id]
            number = asset_id.removeprefix("met_")
            asset = {"path": f"assets/white-story/painting-{number}.jpg", "license": "public_domain",
                     "tags": ["painting"], "focal_point": [.5, .5], "sha256": digest,
                     "credit": f"{credit}, The Metropolitan Museum of Art, public domain",
                     "source_url": f"https://www.metmuseum.org/art/collection/search/{number}"}
        else:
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

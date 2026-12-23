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
}
PAINTING_ROTATION = (*LEGACY_ART, *HOT_PAINTINGS)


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

    excluded = set(script.get("previous_meme_art", ()))
    candidates = [art for art in PAINTING_ROTATION if art not in excluded]
    if not candidates:
        fail("no_unused_paintings")
    headline = script["headline_claim"]["text"]
    seed = hashlib.sha256(f"{script['date']}|{headline}".encode()).digest()
    selected_art = candidates[int.from_bytes(seed[:8], "big") % len(candidates)]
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

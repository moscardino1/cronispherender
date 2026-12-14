"""Source and rights bindings for the local white Tech Files cards."""
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from tools.spoken_text import complete_sentences

ROOT = Path(__file__).resolve().parents[1]
XIAOMI_SOURCE = "https://www.theverge.com/tech/1053560/xiaomi-18-launch-china-cameras-specs-price"
MET_OBJECT = "https://www.metmuseum.org/art/collection/search/435868"
MET_RIGHTS = "https://collectionapi.metmuseum.org/public/collection/v1/objects/435868"
MET_IMAGE = "https://images.metmuseum.org/CRDImages/ep/web-large/DP231550.jpg"
XIAOMI_JOKE = ('18 Pro: "I raise you a rear screen."\n'
               '18 Pro Max: "I\'ll match."\n'
               'Xiaomi 18: "I\'ll keep the cameras."')
XIAOMI_ART = {
    "kind": "parody_art", "file": "met-435868.jpg",
    "sha256": "23257f41fb04bd058dd01cb51b2883847fbc877d5409c66b2aa0cfc985de2f71",
    "title": "The Card Players", "artist": "Paul Cezanne", "institution": "The Metropolitan Museum of Art",
    "source_url": MET_OBJECT, "image_url": MET_IMAGE, "rights_url": MET_RIGHTS, "license": "public_domain",
    "mapping_reviewed": True, "visible_credit_required": False,
    "rationale": "Three seated players visibly play cards. The left and right players raise and match the rear display; the center player's hand represents the base model keeping the cameras.",
    "speakers": [{"name": "18 Pro", "position": "left", "point": [.29, .43]},
                 {"name": "18 Pro Max", "position": "right", "point": [.78, .42]},
                 {"name": "Xiaomi 18", "position": "centre", "point": [.54, .48]}],
    "credit": "Artwork: Paul Cezanne, The Card Players (1890-92), The Metropolitan Museum of Art. Public domain.",
}
XIAOMI_COPY = (
    "Xiaomi launched the 18 in China with the same main and telephoto cameras as the 18 Pro.",
    XIAOMI_JOKE,
    "The Xiaomi 18 starts at 5,499 yuan in China, about US$825.",
    "Launched in China. The Verge reported no announced international launch.",
)
XIAOMI_ROWS = {
    0: [("Launch market", "China", 0), ("Main camera", "200 MP", 0), ("Telephoto camera", "200 MP", 0)],
    1: [("Main camera", "200 MP", 0), ("Telephoto camera", "200 MP", 0),
        ("Rear display", "Omitted on Xiaomi 18", 0)],
    2: [("Battery capacity", "7,250 mAh", 1),
        ("China starting price", "5,499 yuan (about US$825)", 1),
        ("Chip", "Snapdragon 8 Elite Gen 6", 1)],
    3: [("China", "Launched", 0), ("International launch", "Not announced in the cited report", 1)],
}
XIAOMI_EVIDENCE = (
    "China launch. The Xiaomi 18 shares the 200 MP main and telephoto cameras with the Pro models, but omits their secondary rear screen.",
    "Snapdragon 8 Elite Gen 6 and a 7,250 mAh battery. Starting price of 5,499 yuan, about US$825. International availability not announced in this report.",
)


def _https(value):
    return isinstance(value, str) and urlsplit(value).scheme == "https" and bool(urlsplit(value).hostname)


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def asset_file(folder, record):
    name = record.get("file")
    if not isinstance(name, str):
        raise ValueError("Visual asset is missing its local filename")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Visual paths must stay inside the saved input folder")
    path = folder / relative
    if (path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(folder.resolve())
            or record.get("sha256") != file_digest(path)):
        raise ValueError("Visual asset is missing or its SHA-256 differs")
    return path


def load_overrides(folder):
    path = Path(folder) / "cleared_visuals.json"
    if not path.exists():
        return {}
    if path.is_symlink():
        raise ValueError("Cleared visuals manifest must be a local file")
    manifest = json.loads(path.read_text())
    if not isinstance(manifest, dict) or any(
        not key.isdecimal() or not (
            isinstance(record, dict)
            or isinstance(record, list) and 1 <= len(record) <= 8
            and all(isinstance(item, dict) and item.get("kind") == "parody_art" for item in record)
        )
        for key, record in manifest.items()
    ):
        raise ValueError("Cleared visuals needs a mapping from card index to local asset records")
    return manifest


def _passage(report, quote, reference):
    if not isinstance(quote, str) or not quote.strip():
        return False
    return quote in report.get("evidence_notes", []) if reference else quote in report.get("text", "")


def _xiaomi_source(script):
    sources = script.get("sources", [])
    if (len(sources) != 1 or sources[0].get("url") != XIAOMI_SOURCE
            or sources[0].get("evidence_notes") != list(XIAOMI_EVIDENCE)):
        raise ValueError("Xiaomi graphic evidence does not match the verified reference")
    return sources[0]


def _approved_sentences(script, card):
    sentences = complete_sentences(script["narration"])
    return [sentences[i] for i in card["sentence_indexes"]]


def fact_rows(script, card, index, reference):
    if reference:
        report = _xiaomi_source(script)
        expected = _approved_sentences(script, card)[0] if index == 1 else XIAOMI_COPY[index]
        if card["text"] != expected:
            raise ValueError("Unsupported or altered headline copy in the Xiaomi reference")
        return [{"label": label, "value": value, "source_id": report["id"], "quote": XIAOMI_EVIDENCE[n]}
                for label, value, n in XIAOMI_ROWS[index]]
    spoken = _approved_sentences(script, card)
    bound = list(zip(card["sentence_indexes"], spoken))
    from tools.news_card_plan import require_distinct_slots

    display = script["headline_claim"]["text"] if script.get("hot_format") and index == 0 else card["text"]
    distinct = []
    for sentence_index, line in bound:
        try:
            require_distinct_slots(display, *(value for _, value in distinct), line)
        except ValueError:
            continue
        distinct.append((sentence_index, line))
    bound = distinct
    return [{"label": "", "value": line, "sentence_index": index} for index, line in bound[:3]]


def meme_digest(proposal):
    record = {key: proposal.get(key) for key in ("text", "source_id", "premise")}
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def library_backdrop(script):
    from tools.brand_current import load_manifest

    pool = load_manifest(ROOT / "assets/memes/manifest.json", "meme", root=ROOT)
    order = sorted(pool)
    if not order:
        raise ValueError("The public-domain meme library is empty")
    item = pool[order[date.fromisoformat(script["date"]).toordinal() % len(order)]]
    return {
        "kind": "parody_art", "library_id": item["id"], "file": item["path"],
        "sha256": item["sha256"], "credit": item["credit"],
        "license": item["license"], "source_url": item["source_url"],
        "rights_url": item["license_url"],
    }


def _art_binding(script, card, record, reference):
    if reference:
        report = _xiaomi_source(script)
        proposal = {"source_id": report["id"], "premise": XIAOMI_EVIDENCE[0], "text": XIAOMI_JOKE}
        expected = {**XIAOMI_ART, "premise_sha256": meme_digest(proposal),
                    "premise": proposal["premise"], "source_id": proposal["source_id"]}
        if card["text"] != XIAOMI_JOKE or record != expected:
            raise ValueError("Painting or mapping differs from the approved Xiaomi reference")
        return
    from tools.news_card_plan import can_review_meme

    review = script.get("card_meme_review", {})
    proposal = review.get("proposal")
    if (review.get("supported") is not True or not can_review_meme(proposal, script["sources"])
            or proposal["text"] != card["text"]):
        raise ValueError("Art is not bound to the independently reviewed joke premise")
    if "library_id" in record:
        if (script.get("slot"), script.get("hot_layout")) != ("hot", "illustrated_v1"):
            raise ValueError("Library backdrops are available only for illustrated Hot")
        expected = library_backdrop(script)
        if record != {**expected, "file": record["file"]}:
            raise ValueError("Parody backdrop differs from the dated public-domain library selection")
        return
    if record.get("premise_sha256") != meme_digest(proposal):
        raise ValueError("Art is not bound to the independently reviewed joke premise")
    if (record.get("mapping_reviewed") is not True or not record.get("rationale")
            or any(not isinstance(record.get(key), str) or not record[key].strip()
                   for key in ("title", "artist", "institution", "credit"))
            or record.get("license") not in {"public_domain", "cc0"}
            or not all(_https(record.get(key)) for key in ("source_url", "rights_url"))
            or record.get("visible_credit_required") is not False):
        raise ValueError("Painting requires a reviewed mapping and public-domain or CC0 proof")
    speakers = record.get("speakers")
    names = [line.split(":", 1)[0] for line in card["text"].splitlines() if line.strip()]
    if (not isinstance(speakers, list) or len(speakers) != 3
            or any(not isinstance(speaker, dict) for speaker in speakers)
            or [speaker.get("name") for speaker in speakers] != names
            or {speaker.get("position") for speaker in speakers} != {"left", "right", "centre"}
            or any(not isinstance(s.get("point"), list) or len(s["point"]) != 2
                   or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in s["point"]) for s in speakers)):
        raise ValueError("Painting needs three distinct reviewed speaker positions")
    positions = {speaker["position"]: speaker["point"][0] for speaker in speakers}
    if not positions["left"] < positions["centre"] < positions["right"]:
        raise ValueError("Painting pointers do not match their reviewed positions")


def _footage_binding(script, card, record, index):
    subject = record.get("subject")
    year = record.get("archival_year")
    if year is not None and (type(year) is not int or not 1888 <= year < date.fromisoformat(script["date"]).year):
        raise ValueError("Archival footage requires a documented earlier year")
    source = next((s for s in script["sources"] if s["id"] == record.get("source_id")), {})
    spoken = " ".join(_approved_sentences(script, card))
    named_in_card = isinstance(subject, str) and subject.casefold() in spoken.casefold()
    alias = record.get("spoken_alias")
    if alias is not None:
        # A later Files card can use the surname of an identified person.
        # Its opening must have introduced the exact named archival subject.
        if (not script.get("files_white_format") or index == 0 or year is None
                or not isinstance(alias, str) or not isinstance(subject, str)
                or re.fullmatch(r"[A-Z][a-z'-]{2,}", alias) is None
                or not subject.endswith(" " + alias)
                or subject not in " ".join(_approved_sentences(script, script["cards"][0]))
                or re.search(rf"\b{re.escape(alias)}\b", spoken) is None):
            raise ValueError("Archival subject alias must match the person introduced in the opening")
        named_in_card = True
    if script.get("white_spoken") and record.get("license") == "cc_by_4_0":
        credit = record.get("credit") or ""
        if (not record.get("author") or not all(isinstance(value, str) and value and value in credit
                for value in (record.get("author"), record.get("source_url"), record.get("rights_url")))):
            raise ValueError("White CC BY footage needs author, source and licence in its caption credit")
    if (record.get("identity_reviewed") is not True or record.get("literal_subject") is not True
            or record.get("rights_reviewed") is not True or record.get("story_title") != script["title"]
            or record.get("license") not in {"public_domain", "cc0", "cc_by_4_0"}
            or record.get("visible_credit_required") is not False
            or not all(_https(record.get(key)) for key in ("source_url", "identity_url", "rights_url"))
            or not isinstance(record.get("credit"), str) or not record["credit"].strip()
            or not isinstance(subject, str) or len(subject.split()) < 2
            or not _passage(source, record.get("identity_quote"), False)
            or subject.casefold() not in record["identity_quote"].casefold()
            or not named_in_card):
        raise ValueError("Footage is generic or lacks documented identity or compatible rights")


def verify_visual(script, card, index, visual, folder, *, reference=False):
    kind = visual["kind"]
    if kind == "sourced_fact_graphic":
        if card["kind"] == "meme" or visual.get("facts") != fact_rows(script, card, index, reference):
            raise ValueError("Unsupported or altered on-screen fact")
        return
    asset = visual["asset"]
    if asset["kind"] != kind:
        raise ValueError("Media type differs from the approved local asset")
    asset_file(folder, asset)
    if kind == "parody_art" and card["kind"] == "meme":
        _art_binding(script, card, asset, reference)
    elif kind == "cleared_subject_footage" and card["kind"] != "meme" and not reference:
        _footage_binding(script, card, asset, index)
    else:
        raise ValueError("Visual type is not permitted for this card")


def resolve_visuals(script, folder, *, reference=False):
    from PIL import Image
    import subprocess
    import tempfile

    try:
        overrides = {} if reference else load_overrides(folder)
    except (OSError, ValueError) as exc:
        print(f"Optional card visuals unavailable: {exc}", flush=True)
        overrides = {}
    resolved = []
    for index, card in enumerate(script["cards"]):
        assets = overrides.get(str(index), [])
        if isinstance(assets, list) and assets:
            offset = date.fromisoformat(script["date"]).toordinal() % len(assets)
            assets = assets[offset:] + assets[:offset]
        elif isinstance(assets, dict):
            assets = [assets]
        if reference and card["kind"] == "meme":
            proposal = {"source_id": _xiaomi_source(script)["id"], "premise": XIAOMI_EVIDENCE[0], "text": XIAOMI_JOKE}
            assets = [{**XIAOMI_ART, "premise_sha256": meme_digest(proposal),
                       "premise": proposal["premise"], "source_id": proposal["source_id"]}]
        for asset in assets:
            visual = {"kind": asset.get("kind"), "asset": asset}
            try:
                verify_visual(script, card, index, visual, folder, reference=reference)
                path = asset_file(folder, asset)
                if visual["kind"] == "parody_art":
                    with Image.open(path) as painting:
                        painting.verify()
                else:
                    from tools.tech_video_review import sample_sheet
                    from tools.youtube_daily import _media_duration
                    import shutil

                    duration = _media_duration(path, shutil.which("ffprobe"))
                    if duration < .3:
                        raise ValueError("Cleared asset has no motion")
                    with tempfile.TemporaryDirectory() as check:
                        sample_sheet(path, [.05, duration * .45, duration * .8], Path(check) / "motion.jpg")
            except (KeyError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"Local card {index + 1}: using sourced graphics ({exc})", flush=True)
            else:
                resolved.append(visual)
                break
        else:
            if card["kind"] == "meme" and (script.get("slot"), script.get("hot_layout")) == ("hot", "illustrated_v1"):
                try:
                    asset = library_backdrop(script)
                    visual = {"kind": "parody_art", "asset": asset}
                    verify_visual(script, card, index, visual, ROOT)
                    with Image.open(asset_file(ROOT, asset)) as image:
                        image.verify()
                except (KeyError, OSError, ValueError) as exc:
                    print(f"Optional library backdrop unavailable: {exc}", flush=True)
                else:
                    resolved.append(visual)
                    continue
            if card["kind"] == "meme":
                if script.get("white_spoken"):
                    from tools.news_card_plan import default_cards
                    card.update(default_cards(script["scenes"])[index])
                else:
                    card.update(kind="big_number", text=_approved_sentences(script, card)[0])
            resolved.append({"kind": "sourced_fact_graphic", "facts": fact_rows(script, card, index, reference)})
    return resolved

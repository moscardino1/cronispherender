"""White-only editorial finishing from the already reviewed script and word timing."""
import json
import re

from tools.news_card_plan import can_review_meme, default_cards, reviewed_cards
from tools.video_briefing import normalized
from tools.news_card_visuals import meme_digest

# Characters are fictional roles or objects. A real name never appears as a speaker.
PARODY_ROLES = frozenset({
    "auditor", "builder", "buffer", "committee", "desk", "display", "engineer", "manual",
    "memo", "office", "reviewer", "rulebook", "screen", "sensor", "test bench", "timer",
})
# This is an additional reject check, not a review of Meta's current rules.
UNSAFE_DIALOGUE = re.compile(
    r"\b(?:kill|murder|shoot|rape|suicide|doxx?|lynch|hang them|go die|subhuman|vermin)\b", re.I
)


def candidate(script):
    """One extractive premise and one original local joke, using no provider."""
    catalog = {source["id"]: source["text"] for source in script["sources"]}
    angles = (
        (r"\b(?:safety|test|standards?|audits?)\b", "THE PRESS RELEASE PASSED THE SAFETY TEST."),
        (r"\b(?:privacy|tracking|personal data|consent)\b", "IT'S PERSONAL DATA UNTIL IT'S A BUSINESS MODEL."),
        (r"\b(?:layoffs?|buyouts?|cut jobs|cuts jobs)\b", "THE CUTS CAME WITH A MISSION STATEMENT."),
        (r"\b(?:outage|downtime|went down|disruption)\b", "THE STATUS PAGE IS DOING GREAT."),
        (r"\b(?:price|cost|subscription|fees?)\b", "THE PRICE WENT UP. THEY CALLED IT INNOVATION."),
        (r"\b(?:subsidy|subsidies|bailout|tax breaks?)\b", "FREE MARKET. INVOICE ATTACHED."),
        (r"\b(?:deadline|delay|pushed back)\b", "PUT THE DEADLINE ON A VISION BOARD."),
        (r"\b(?:regulators?|rules?|regulation|oversight)\b", "THEY DIDN'T FIX IT. THEY OPENED A CONSULTATION."),
    )
    ordered = [script["scenes"][i] for i in (2, 1, 3, 0)]
    supported = [
        (scene, ref) for scene in ordered for ref in scene["evidence"]
        if len(ref["quote"].split()) >= 5 and ref["quote"] in catalog.get(ref["source_id"], "")
    ]
    if not supported:
        return None
    # Prefer the exact evidence passage that carries the angle of the joke.
    scene, evidence, punch = next(
        ((scene, ref, punch) for scene, ref in supported for pattern, punch in angles
         if re.search(pattern, ref["quote"], re.I)),
        (*supported[0], "WE MADE A PROBLEM. NOW IT'S A ROADMAP."),
    )
    focus = re.sub(r'["“”:\x00-\x1f]', "", scene.get("headline", "")).strip(" .!?")
    if not focus or len(focus) > 48:
        return None
    return {"source_id": evidence["source_id"], "premise": evidence["quote"],
            "text": f'Memo: "{focus}."\nReviewer: "Okay. Sell me on this."\nAuditor: "{punch}"'}


POLICY_REFERENCES = frozenset({
    "https://help.instagram.com/477434105621119",
    "https://transparency.meta.com/policies/community-standards/",
})


def policy_attested(script, proposal):
    if script.get("hot_synthetic") is True or script.get("files_white_synthetic") is True:
        return True  # Isolated layout proof, never delivery approval.
    record = script.get("white_meme_policy")
    if not isinstance(record, dict) or not isinstance(record.get("official_references"), list):
        return False
    return (record.get("date") == script["date"] and record.get("decision") == "allowed"
            and record.get("proposal_sha256") == meme_digest(proposal)
            and all(isinstance(url, str) for url in record["official_references"])
            and POLICY_REFERENCES <= set(record["official_references"])
            and isinstance(record.get("reviewer"), str) and bool(record["reviewer"].strip()))


def load_policy(script, saved):
    script.pop("white_meme_policy", None)
    path = saved / "white-meme-policy.json"
    if path.is_file() and not path.is_symlink() and path.stat().st_size <= 4096:
        try:
            script["white_meme_policy"] = json.loads(path.read_text())
        except (OSError, ValueError):
            pass  # The factual fallback records that no policy review was available.

def rejection(script, proposal):
    if not can_review_meme(proposal, script["sources"]):
        return "premise_or_copy_unusable"
    supported = any(
        ref["source_id"] == proposal["source_id"] and ref["quote"] == proposal["premise"]
        for scene in script["scenes"] for ref in scene["evidence"]
    )
    if not supported:
        return "premise_not_in_reviewed_story"
    roles = {line.partition(":")[0].strip().casefold() for line in proposal["text"].splitlines() if line.strip()}
    if not roles <= PARODY_ROLES or UNSAFE_DIALOGUE.search(proposal["text"]):
        return "unsafe_or_attributed_dialogue"
    review = script.get("card_meme_review")
    if review != {"supported": True, "proposal": proposal}:
        return "independent_review_unavailable"
    if not policy_attested(script, proposal):
        return "current_policy_review_unavailable"
    return None


def plan_meme(script):
    # Hot may already have a single independently reviewed original proposal
    # from the automatic reviewed-input workflow. Do not generate a second.
    reviewed = script.get("card_meme_review", {}).get("proposal")
    proposal = reviewed if reviewed is not None else candidate(script)
    reason = rejection(script, proposal)
    if reason is None:
        reviewed_cards(script, proposal, {"meme_supported": True, "meme_issues": []})
    else:
        script["cards"] = default_cards(script["scenes"])
        script.pop("card_meme_review", None)
    script["white_meme"] = {"attempts": 1, "proposal": proposal,
                            "review": "supported" if reason is None else "rejected", "reason": reason}
    if reason == "unsafe_or_attributed_dialogue":
        script["white_meme"].update(proposal=None, rejected_proposal_sha256=meme_digest(proposal))


def finish_meme(script, visuals):
    report = script["white_meme"]
    shown = any(visual["kind"] == "parody_art" for visual in visuals)
    report["shown"] = shown
    if not shown and report["reason"] is None:
        report["reason"] = "no_cleared_art_or_readable_slot"
    if not shown:
        script.pop("card_meme_review", None)
    print(f"WHITE_MEME attempt=1 review={report['review']} shown={shown} reason={report['reason']}", flush=True)


def verify_meme(script, plans):
    report = script.get("white_meme", {})
    shown = [plan for plan in plans if plan["visual"]["kind"] == "parody_art"]
    if (report.get("attempts") != 1 or report.get("shown") is not bool(shown)
            or report.get("review") not in {"supported", "rejected"} or len(shown) > 1):
        raise ValueError("White rendition must record exactly one meme attempt")
    proposal = report.get("proposal")
    if shown:
        if (report["review"] != "supported" or report.get("reason") or rejection(script, proposal) is not None
                or shown[0]["text"] != proposal["text"]):
            raise ValueError("White rendition contains an unreviewed or unsafe joke")
    elif not report.get("reason") or any(card["kind"] == "meme" for card in script["cards"]):
        raise ValueError("Rejected White jokes must be replaced by the exact factual beat")


def reveals(script, visual, words, timing):
    from tools.spoken_text import complete_sentences
    from tools.news_card_render import fact_plate

    facts = visual["facts"]
    if not facts:
        return []
    sentences = complete_sentences(script["narration"])
    offsets, offset = [], 0
    for sentence in sentences:
        offsets.append(offset)
        offset += len(normalized(sentence))
    starts, offset = {}, 0
    for word in words:
        starts[offset] = word["start"]
        offset += len(normalized(word["text"]))
    result = []
    for row in facts:
        start = starts.get(offsets[row["sentence_index"]])
        if start is None or timing["end"] - start < .42:
            continue
        try:
            fact_plate(row)
        except ValueError:
            continue  # The complete phrase remains in the voice captions.
        result.append({"sentence_index": row["sentence_index"], "at": max(timing["start"] + .04, start)})
        if len(result) == 2:
            break
    return result


def parody_time(start, end):
    """Keep the gag at the end of a factual beat, with a readable lead-in."""
    if end - start < 4.65:
        return None
    length = max(4.0, min(6.0, (end - start) / 2))
    return round((end - length) * 30) / 30

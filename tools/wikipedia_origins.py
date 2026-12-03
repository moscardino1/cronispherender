"""Turn a frozen Wikipedia research lead into a source-bound Origins seed.

The seed is NOT an approved script. The existing free-model editor, separate
fact reviewer, footage review and pre-publish checks must all pass before use.
"""
from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from tools.spoken_text import complete_sentences

ROOT = Path(__file__).resolve().parents[1]
POOL = ROOT / "editorial/research/wikipedia_technology_stories.json"
START = date(2026, 11, 7)  # New slots only; older failed episodes retain their original identities.
BASIS = "wikipedia_snapshot_v1"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"


def load_pool(path=POOL):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    stories = data.get("stories")
    if not isinstance(stories, list) or not stories:
        raise ValueError("Wikipedia Origins pool is empty or invalid")
    seen = set()
    for item in stories:
        if not isinstance(item, dict) or not re.fullmatch(r"wikipedia-[1-9][0-9]*", str(item.get("id", ""))):
            raise ValueError("Wikipedia Origins lead has an invalid identity")
        src = item.get("source") or {}
        rid = src.get("revision_id")
        url, original = src.get("permanent_url", ""), src.get("url", "")
        if (item["id"] in seen or not isinstance(item.get("topic"), str)
                or not 1 <= len(item["topic"]) <= 160 or len(item.get("summary", "").split()) < 20
                or item.get("summary_kind") != "wikipedia_lead_excerpt"
                or type(rid) is not int or rid <= 0
                or url != f"https://en.wikipedia.org/w/index.php?oldid={rid}"
                or urlparse(original).scheme != "https" or urlparse(original).hostname != "en.wikipedia.org"
                or not urlparse(original).path.startswith("/wiki/")
                or src.get("license_url") != LICENSE or not src.get("retrieved_at")):
            raise ValueError("Wikipedia Origins lead has invalid provenance or duplicate identity")
        date.fromisoformat(src["retrieved_at"][:10])
        if "lead_full" in item:
            lead = item["lead_full"]
            summary = " ".join(item["summary"].split())
            if (not isinstance(lead, str) or len(lead.strip()) <= len(item["summary"].strip())
                    or summary not in " ".join(lead.split())):
                raise ValueError("Wikipedia expanded lead must contain the entire locked summary and be longer")
        seen.add(item["id"])
    return stories


def seed_for(day, *, path=POOL):
    """Select one stable topic per day without repeating or reassigning old slots."""
    if day < START:
        return None
    return seed_at((day - START).days, path=path)


def seed_at(index, *, path=POOL):
    stories = load_pool(path)
    if not 0 <= index < len(stories):
        return None
    story = stories[index]
    source = story["source"]
    lead = story.get("lead_full", story["summary"])
    sentences = complete_sentences(lead)
    if len(sentences) < 2:
        raise ValueError("Wikipedia lead needs at least two complete sentences")
    cuts = [sentences[0], sentences[1], " ".join(sentences[2:]) or sentences[-1]]
    topic = re.sub(r"\s*\([^)]*\)", "", story["topic"]).strip()
    # These are prompts for the writer, not approved footage. The writer must
    # propose scene-specific real-world shots and every shot is then reviewed.
    subjects = [[f"{topic} close up", [topic]], [f"{topic} in use", [topic]],
                [f"{topic} technology", [topic]]]
    scenes = [{"headline": topic, "narration": passage,
               "visual_queries": subjects, "visual_note": "Find a real-world illustration of " + topic,
               "visual_kind": "video"} for passage in cuts]
    source_name = (f"Wikipedia contributors, {story['topic']} (adapted; CC BY-SA 4.0: {LICENSE}; "
                   f"article: {source['url']})")
    episode = {"id": story["id"], "series": "Tech Origins", "title": story["topic"],
        "reviewed_at": source["retrieved_at"][:10], "source_basis": BASIS,
        "source": {"name": source_name, "url": source["permanent_url"]},
        "source_snapshot": {"text": lead, "url": source["permanent_url"],
                            "page_url": source["url"], "revision_id": source["revision_id"],
                            "license_url": LICENSE},
        "fact_notes": lead,
        "share_reason": "Understanding the technology makes the tools around us easier to understand.",
        "question": "What technology should we explain next?",
        "visual_queries": subjects, "scenes": scenes}
    # Keep date/topic assignments, episode digests and the frozen pool immutable.
    # The editor writes a durable diagnostic before rejecting this seed.
    from tools.tech_video_editor import DepthMaterialMissing, require_depth_material
    try:
        require_depth_material(episode)
    except DepthMaterialMissing as exc:
        print(f"::warning::{exc}", flush=True)
    return episode, len(stories) - index - 1

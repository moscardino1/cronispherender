"""Collect an attributed, resumable technology-story research pool from Wikipedia.

This is a source collector, not a publishing bypass: its short summaries are
Wikipedia lead excerpts. Existing Origins generation still needs an original
script, factual review, relevant licensed moving footage, and pre-publish QA.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT / "editorial/research/wikipedia_topics.json"
OUTPUT = ROOT / "editorial/research/wikipedia_technology_stories.json"
API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "CronisphereNewsResearch/1.0 (https://github.com/moscardino1/cronispherender)"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
BATCH_SIZE = 20
# Topics already covered by the existing Origins / Scandals catalog. Canonical
# page IDs also deduplicate redirects inside the newly collected pool.
EXISTING_TOPICS = frozenset(x.casefold() for x in (
    "Webcam", "Text messaging", "World Wide Web", "Bluetooth", "QR code", "Hard disk drive",
    "ARPANET", "Apollo Guidance Computer", "Barcode", "Computer mouse", "MP3", "Emoji",
    "Digital camera", "Email", "Floppy disk", "Walkman", "iPod", "Amazon Kindle", "Wi-Fi",
    "USB", "Noise-cancelling headphones", "Optical mouse", "Compact disc", "Instant camera",
    "Automated teller machine", "Theranos", "Volkswagen emissions scandal"))


def ordered_topics(config):
    """Interleave categories so a 200-story pool isn't dominated by one theme."""
    groups = config["groups"]
    if not isinstance(groups, list) or not groups:
        raise ValueError("The topic list must contain categories")
    topics, seen = [], set()
    for position in range(max(len(group["titles"]) for group in groups)):
        for group in groups:
            if position >= len(group["titles"]):
                continue
            title = str(group["titles"][position]).strip()
            if not title or "|" in title or len(title) > 200:
                raise ValueError("Invalid Wikipedia topic title")
            if title.casefold() in seen or title.casefold() in EXISTING_TOPICS:
                continue
            seen.add(title.casefold())
            topics.append({"topic": title, "category": group["category"]})
    return topics


def fetch_batch(session, topics, *, sleep=time.sleep):
    """Use the documented batched lead-extract API with bounded retries."""
    params = {"action": "query", "format": "json", "formatversion": 2,
              "prop": "extracts|revisions|info|pageprops", "exintro": 1,
              "explaintext": 1, "exsentences": 4, "exlimit": BATCH_SIZE,
              "rvprop": "ids|timestamp", "inprop": "url", "ppprop": "disambiguation",
              "redirects": 1, "maxlag": 5, "titles": "|".join(t["topic"] for t in topics)}
    for attempt in range(4):
        try:
            response = session.get(API, params=params, timeout=(10, 35))
            if response.status_code in {429, 500, 502, 503, 504}:
                if attempt == 3:
                    raise RuntimeError(f"Wikipedia temporarily unavailable (HTTP {response.status_code})")
                try:
                    delay = max(1, int(response.headers.get("Retry-After", 2 ** (attempt + 1))))
                except (TypeError, ValueError):
                    delay = 2 ** (attempt + 1)
                if delay > 30:
                    raise RuntimeError(f"Wikipedia requests a {delay}s backoff; retry later with --resume")
                sleep(delay)
                continue
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                code = data["error"].get("code", "unknown")
                if code in {"maxlag", "ratelimited"} and attempt < 3:
                    sleep(5 * (attempt + 1))
                    continue
                raise RuntimeError("Wikipedia API rejected the request: " + code)
            query = data.get("query")
            if not isinstance(query, dict) or not isinstance(query.get("pages"), list):
                raise ValueError("Wikipedia returned an incomplete page response")
            return query
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt == 3:
                raise RuntimeError("Wikipedia connection failed after bounded retries") from exc
            sleep(2 ** (attempt + 1))
    raise RuntimeError("Wikipedia retries exhausted")


def stories_from_batch(topics, result, seen_ids, *, retrieved_at):
    """Preserve input order and exact page identity despite redirects."""
    aliases = {item["from"]: item["to"] for kind in ("normalized", "converted", "redirects")
               for item in result.get(kind, [])}
    pages = {page["title"]: page for page in result["pages"]}
    stories, rejected = [], []
    for topic in topics:
        title, visited = topic["topic"], set()
        while title in aliases and title not in visited:
            visited.add(title)
            title = aliases[title]
        page = pages.get(title, {})
        page_id = page.get("pageid")
        props = page.get("pageprops") or {}
        revisions = page.get("revisions") or []
        excerpt = re.sub(r"\s+", " ", str(page.get("extract", ""))).strip()
        reason = None
        if not isinstance(page_id, int) or page_id <= 0 or "missing" in page:
            reason = "missing page"
        elif "disambiguation" in props or re.match(r"^(?:List|Index|Outline) of ", title, re.I):
            reason = "disambiguation or list"
        elif page_id in seen_ids or title.casefold() in EXISTING_TOPICS:
            reason = "duplicate or previously covered topic"
        elif len(excerpt.split()) < 20 or not revisions or not revisions[0].get("revid"):
            reason = "insufficient extract or revision metadata"
        if reason:
            rejected.append({"topic": topic["topic"], "reason": reason})
            continue
        revision = revisions[0]
        page_url = f"https://en.wikipedia.org/wiki/{requests.utils.quote(title.replace(' ', '_'), safe='()_,')}"
        seen_ids.add(page_id)
        stories.append({"id": f"wikipedia-{page_id}", "category": topic["category"],
            "topic": title, "summary": excerpt, "summary_kind": "wikipedia_lead_excerpt",
            "source": {"publisher": "Wikipedia contributors", "title": title, "url": page_url,
                       "revision_id": revision["revid"], "revision_timestamp": revision.get("timestamp"),
                       "permanent_url": f"https://en.wikipedia.org/w/index.php?oldid={revision['revid']}",
                       "retrieved_at": retrieved_at,
                       "license": "CC BY-SA 4.0", "license_url": LICENSE_URL,
                       "attribution": f"Wikipedia contributors, {title}, {page_url}; excerpt from the linked revision."},
            "stage": "source_collected"})
    return stories, rejected


def atomic_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def collect(config, count, output, session, *, resume=False, sleep=time.sleep):
    if not 1 <= count <= 500:
        raise ValueError("Story count must be between 1 and 500")
    topics = ordered_topics(config)
    if len(topics) < count:
        raise ValueError("The topic list has fewer unique eligible titles than requested")
    output = Path(output)
    partial = output.with_name(output.name + ".partial")
    fingerprint = hashlib.sha256(json.dumps(topics, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    state = {"version": 1, "requested": count, "topics_sha256": fingerprint,
             "next_offset": 0, "stories": [], "rejected": []}
    if resume and partial.exists():
        state = json.loads(partial.read_text(encoding="utf-8"))
        if state.get("topics_sha256") != fingerprint or state.get("requested") != count:
            raise ValueError("Partial results use a different topic list or requested count")
    if len(state["stories"]) == count:
        os.replace(partial, output)
        return state
    seen = {int(story["id"].removeprefix("wikipedia-")) for story in state["stories"]}
    for offset in range(state["next_offset"], len(topics), BATCH_SIZE):
        batch = topics[offset:offset + BATCH_SIZE]
        result = fetch_batch(session, batch, sleep=sleep)
        stories, rejected = stories_from_batch(batch, result, seen,
            retrieved_at=datetime.now(timezone.utc).isoformat())
        state["stories"].extend(stories[:count - len(state["stories"])])
        state["rejected"].extend(rejected)
        state["next_offset"] = offset + len(batch)
        atomic_json(partial, state)
        print(f"Collected {len(state['stories'])}/{count} unique stories", flush=True)
        if len(state["stories"]) == count:
            output.parent.mkdir(parents=True, exist_ok=True)
            os.replace(partial, output)
            return state
        sleep(0.25)
    raise RuntimeError(f"Only {len(state['stories'])}/{count} eligible pages; partial results retained at {partial}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200, help="Number of distinct stories (default: 200)")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--topics", type=Path, default=SEEDS)
    parser.add_argument("--resume", action="store_true", help="Resume a matching interrupted collection")
    args = parser.parse_args(argv)
    config = json.loads(args.topics.read_text(encoding="utf-8"))
    with requests.Session() as session:
        session.headers.update({"User-Agent": os.getenv("WIKIPEDIA_USER_AGENT", USER_AGENT),
                                "Accept": "application/json"})
        collect(config, args.count, args.output, session, resume=args.resume)
    print(f"Saved {args.count} attributed Wikipedia story leads to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

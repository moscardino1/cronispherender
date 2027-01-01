"""100% free, zero-API-key research stage: Wikipedia API + Google News RSS + Hacker News Algolia."""

from __future__ import annotations

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import requests

USER_AGENT = "CronisphereReelPipeline/1.0 (local traceable research script)"
TIMEOUT = 12
TOPIC_STOPWORDS = {
    "a", "an", "and", "are", "can", "does", "drop", "drops", "for", "from", "how",
    "in", "is", "it", "of", "on", "run", "runs", "the", "to", "what", "when",
    "where", "why", "with", "work", "works", "your", "still", "scan", "scans",
    "tear", "tears", "torn", "off", "disrupt", "disrupts",
    "carry", "carries", "connect", "connects", "transmit", "transmits",
    "send", "sends", "travel", "travels",
}
SHORT_TECH_TERMS = {"ai", "ip", "qr", "vr", "ar", "5g"}
CLAUSE_BREAKS = {"when", "while", "because", "if", "that", "carry", "carries",
                 "connect", "connects", "transmit", "transmits", "send", "sends",
                 "travel", "travels", "work", "works", "scan", "scans", "drop", "drops"}


class ResearchOffTopic(ValueError):
    def __init__(self, anchor: str, dropped_titles: list[str], surviving: int):
        self.anchor = anchor
        self.dropped_titles = dropped_titles
        self.surviving = surviving
        super().__init__(f"Research has no adequate coverage of topic anchor '{anchor}' ({surviving} relevant sources)")


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        return word[:-2]
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def topic_anchors(topic: str) -> list[str]:
    normalized = re.sub(r"wi[\s-]?fi", "wifi", topic.casefold())
    tokens = re.findall(r"[a-z0-9]+", normalized)
    content = [_stem(word) for word in tokens
               if (len(word) > 2 or word in SHORT_TECH_TERMS) and word not in TOPIC_STOPWORDS]
    first_clause = tokens[:next((i for i, word in enumerate(tokens) if word in CLAUSE_BREAKS), len(tokens))]
    clause_content = [_stem(word) for word in first_clause
                      if (len(word) > 2 or word in SHORT_TECH_TERMS) and word not in TOPIC_STOPWORDS]
    main_noun = clause_content[-1] if clause_content else (content[-1] if content else None)
    ranked = sorted(set(content), key=lambda word: (-len(word), word))
    return ([main_noun] if main_noun else []) + [word for word in ranked if word != main_noun][:2]


def _anchor_hits(item: dict[str, Any], anchors: list[str]) -> list[str]:
    text = re.sub(r"wi[\s-]?fi", "wifi", f"{item.get('title', '')} {item.get('snippet', '')}".casefold())
    tokens = {_stem(word) for word in re.findall(r"[a-z0-9]+", text)}
    return [anchor for anchor in anchors if anchor in tokens]


def _clean_text(raw: str, max_len: int = 420) -> str:
    txt = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:max_len]


def _fetch_wikipedia(topic: str, limit: int = 3) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    meta: dict[str, Any] = {"provider": "wikipedia", "status": "ok", "results": 0}
    items: list[dict[str, Any]] = []
    try:
        search_url = "https://en.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "list": "search",
            "srsearch": topic,
            "srlimit": limit,
            "format": "json",
        }
        r = requests.get(search_url, params=params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        meta["http_status"] = r.status_code
        r.raise_for_status()
        hits = r.json().get("query", {}).get("search", [])
        titles = [h["title"] for h in hits if "title" in h]

        extracts: dict[str, dict[str, str]] = {}
        if titles:
            ext_params = {
                "action": "query",
                "prop": "extracts|info",
                "exintro": 1,
                "explaintext": 1,
                "exchars": 700,
                "inprop": "url",
                "titles": "|".join(titles),
                "format": "json",
            }
            er = requests.get(search_url, params=ext_params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
            er.raise_for_status()
            pages = er.json().get("query", {}).get("pages", {})
            for page in pages.values():
                t = page.get("title", "")
                extracts[t] = {
                    "extract": _clean_text(page.get("extract", ""), 680),
                    "url": page.get("fullurl", f"https://en.wikipedia.org/wiki/{urllib.parse.quote(t.replace(' ', '_'))}"),
                }

        for h in hits:
            title = h.get("title", "")
            info = extracts.get(title, {})
            snippet = info.get("extract") or _clean_text(h.get("snippet", ""), 420)
            items.append({
                "provider": "wikipedia",
                "title": title,
                "url": info.get("url", ""),
                "snippet": snippet,
                "published_at": h.get("timestamp", "")[:10],
            })
        meta["results"] = len(items)
    except Exception as exc:
        meta["status"] = "error"
        meta["error"] = str(exc)
    return items, meta


def _fetch_google_news_rss(topic: str, limit: int = 4) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    meta: dict[str, Any] = {"provider": "google_news_rss", "status": "ok", "results": 0}
    items: list[dict[str, Any]] = []
    try:
        q = urllib.parse.quote_plus(topic)
        url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        meta["http_status"] = r.status_code
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for node in root.findall(".//item")[:limit]:
            title = _clean_text(node.findtext("title", ""), 180)
            link = (node.findtext("link") or "").strip()
            pub = (node.findtext("pubDate") or "").strip()
            desc = _clean_text(node.findtext("description", ""), 320)
            source_el = node.find("source")
            pub_name = source_el.text.strip() if source_el is not None and source_el.text else "News"
            items.append({
                "provider": f"news:{pub_name}",
                "title": title,
                "url": link,
                "snippet": desc if desc and desc != title else title,
                "published_at": pub[:16],
            })
        meta["results"] = len(items)
    except Exception as exc:
        meta["status"] = "error"
        meta["error"] = str(exc)
    return items, meta


def _fetch_hacker_news(topic: str, limit: int = 4) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    meta: dict[str, Any] = {"provider": "hacker_news_algolia", "status": "ok", "results": 0}
    items: list[dict[str, Any]] = []
    try:
        url = "https://hn.algolia.com/api/v1/search"
        params = {"query": topic, "tags": "story", "hitsPerPage": limit}
        r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        meta["http_status"] = r.status_code
        r.raise_for_status()
        for hit in r.json().get("hits", []):
            title = _clean_text(hit.get("title", ""), 180)
            link = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID','')}"
            pts = hit.get("points", 0)
            comments = hit.get("num_comments", 0)
            created = str(hit.get("created_at", ""))[:10]
            story_txt = _clean_text(hit.get("story_text") or "", 260)
            snippet = story_txt or f"Tech community discussion ({pts} points, {comments} comments) on {created}."
            items.append({
                "provider": "hacker_news",
                "title": title,
                "url": link,
                "snippet": snippet,
                "published_at": created,
            })
        meta["results"] = len(items)
    except Exception as exc:
        meta["status"] = "error"
        meta["error"] = str(exc)
    return items, meta


def research_topic(topic: str, max_sources: int = 9) -> dict[str, Any]:
    """Fetch grounded sources from Wikipedia, Google News RSS, and Hacker News."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    all_items: list[dict[str, Any]] = []
    providers: list[dict[str, Any]] = []

    wiki_items, wiki_meta = _fetch_wikipedia(topic, limit=3)
    providers.append(wiki_meta)
    all_items.extend(wiki_items)

    news_items, news_meta = _fetch_google_news_rss(topic, limit=4)
    providers.append(news_meta)
    all_items.extend(news_items)

    hn_items, hn_meta = _fetch_hacker_news(topic, limit=3)
    providers.append(hn_meta)
    all_items.extend(hn_items)

    anchors = topic_anchors(topic)
    scored = [(item, _anchor_hits(item, anchors)) for item in all_items]
    dropped_titles = [str(item.get("title", "")) for item, hits in scored if not hits]
    seen_titles: set[str] = set()
    relevant = []
    for item, hits in scored:
        key = re.sub(r"\W+", "", item.get("title", "").lower())[:60]
        if hits and key and key not in seen_titles:
            seen_titles.add(key)
            relevant.append((item, hits))
    counts = {anchor: sum(anchor in hits for _, hits in relevant) for anchor in anchors}
    best = max(counts.values(), default=0)
    print(f"RESEARCH_RELEVANCE anchors={anchors!r} anchor_counts={counts!r} dropped_titles={dropped_titles!r} surviving={len(relevant)}", flush=True)
    if best < 3:
        missing = next((anchor for anchor in anchors if counts[anchor] == 0), None)
        raise ResearchOffTopic(missing or max(anchors, key=lambda anchor: counts[anchor], default="topic"),
                               dropped_titles, len(relevant))

    # Deduplicate by normalized title and assign stable IDs S1, S2, ...
    sources: list[dict[str, Any]] = []
    for item, _ in relevant:
        item["id"] = f"S{len(sources) + 1}"
        item["fetched_at"] = fetched_at
        sources.append(item)
        if len(sources) >= max_sources:
            break

    return {
        "topic": topic,
        "fetched_at": fetched_at,
        "providers": providers,
        "topic_anchors": anchors,
        "anchor_counts": counts,
        "dropped_titles": dropped_titles,
        "source_count": len(sources),
        "sources": sources,
    }

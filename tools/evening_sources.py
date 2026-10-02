"""Dated, full-text closing reports from publicly offered syndication feeds.

No search-snippet writing, paywall workarounds, or previous-day fallback. The
newsroom is verified in the article, not inferred from the syndication domain.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("America/New_York")
CONFIG = ROOT / "editorial/evening_briefing.json"
HEADERS = {"User-Agent": "CronisphereNews/1.0 (editorial source checking)"}
HOSTS = {"wtaq.com", "www.wptf.com"}
CLOSE = re.compile(r"\b(closed|closing bell|ended|finished|trading day)\b", re.I)
MARKETS = re.compile(r"\b(stocks?|wall street|markets?|equities|s&p|nasdaq|bonds?)\b", re.I)
US_MARKETS = re.compile(r"\b(wall street|u\.?s\.? stocks?)\b", re.I)


def plain(text):
    return re.sub(r"\s+", " ", BeautifulSoup(text, "html.parser").get_text(" ", strip=True)).strip()


def read_public(url):
    """Bound downloads and redirects to explicitly configured public publishers."""
    for _ in range(4):
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in HOSTS or parsed.port not in {None, 443} or parsed.username:
            raise ValueError("Unapproved source URL")
        with requests.get(url, headers=HEADERS, timeout=(5, 25), stream=True, allow_redirects=False) as response:
            if response.is_redirect:
                from urllib.parse import urljoin
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > 2_000_000:
                    raise ValueError("Source exceeds download limit")
                chunks.append(chunk)
            return b"".join(chunks)
    raise ValueError("Too many source redirects")


def article_body(raw):
    soup = BeautifulSoup(raw, "html.parser")
    for selector in (".socast-blog-post-content", ".blog-post-content", ".entry-content", "[itemprop=articleBody]", "article"):
        node = soup.select_one(selector)
        if node:
            paragraphs = [plain(str(p)) for p in node.find_all("p")]
            if len(" ".join(paragraphs)) >= 800:
                return " ".join(paragraphs)
    raise ValueError("No complete article body; do not use a snippet")


def validate_source(source, day, *, now=None):
    now = now or datetime.now(timezone.utc)
    stamp = datetime.fromisoformat(source["published_at"])
    target = date.fromisoformat(day)
    if stamp.tzinfo is None or stamp > now or stamp.astimezone(TZ).date() != target:
        raise ValueError("Report is not from the requested Eastern session")
    if stamp.astimezone(TZ).time() < time(16):
        raise ValueError("Report predates the US close")
    title, body = source["title"], source["text"]
    if len(body) < 800 or not CLOSE.search(title + " " + body[:1500]) or not MARKETS.search(title):
        raise ValueError("A complete closing report is required")
    if source["newsroom"] == "Reuters":
        if not re.search(r"\(Reuters\)", body):
            raise ValueError("Reuters byline could not be verified")
    elif source["newsroom"] == "AP":
        if not re.search(r"\bAssociated Press\b|\bAP Business Writers\b|\(AP\)", body):
            raise ValueError("AP byline could not be verified")
    else:
        raise ValueError("Unapproved newsroom")
    if urlparse(source["url"]).hostname not in HOSTS:
        raise ValueError("Unapproved source URL")
    return source


def collect_reports(day, *, now=None):
    """At most 48 small RSS requests; stop each feed once past the session."""
    target = date.fromisoformat(day)
    now = now or datetime.now(timezone.utc)
    if target >= now.astimezone(TZ).date() and now.astimezone(TZ).time() < time(16):
        raise ValueError("Today's market has not closed; no previous-day substitution")
    results, diagnostics, seen = [], [], set()
    for feed in json.loads(CONFIG.read_text())["feeds"]:
        accepted = []
        for page in range(1, 25):
            try:
                entries = feedparser.parse(read_public(feed["url"] + f"?paged={page}")).entries
            except (requests.RequestException, ValueError) as exc:
                diagnostics.append(f"{feed['newsroom']}: {type(exc).__name__}")
                break
            if not entries:
                break
            older = []
            for entry in entries:
                try:
                    stamp = parsedate_to_datetime(entry.get("published", ""))
                    older.append(stamp.astimezone(TZ).date() < target)
                    title, url = plain(entry.get("title", "")), entry.get("link", "")
                    if stamp.astimezone(TZ).date() != target or stamp.astimezone(TZ).time() < time(16):
                        continue
                    # A final AP report may retain a descriptive headline such as
                    # "Swings in the bond market...". Verify closing language in
                    # the full body rather than rejecting it at the RSS headline.
                    if url in seen or not MARKETS.search(title) or not (CLOSE.search(title) or US_MARKETS.search(title)):
                        continue
                    seen.add(url)
                    raw = (entry.get("content") or [{"value": ""}])[0]["value"]
                    body = plain(raw)
                    if len(body) < 800:
                        body = article_body(read_public(url))
                    source = {"title": title, "url": url, "newsroom": feed["newsroom"],
                              "published_at": stamp.isoformat(), "retrieved_at": now.isoformat(), "text": body}
                    validate_source(source, day, now=now)
                    accepted.append(source)
                except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
                    diagnostics.append(f"{feed['newsroom']}: {type(exc).__name__}: {str(exc)[:90]}")
            if accepted or (older and all(older)):
                break
        accepted.sort(key=lambda s: ("trading day" in s["title"].lower(), s["published_at"]), reverse=True)
        results.extend(accepted[:1])
    if len({s["newsroom"] for s in results}) < 2:
        raise RuntimeError("Need two independent full-text closing reports; found " +
                           ", ".join(s["newsroom"] for s in results) + ". No carousel fallback. " + "; ".join(diagnostics[-4:]))
    return [{**s, "id": f"s{i}"} for i, s in enumerate(results)]

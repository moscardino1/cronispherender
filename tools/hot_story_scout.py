"""Public headline signals for ranking already validated News reports."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup
import feedparser
import requests

from tools.evening_sources import HEADERS

TECHMEME_URL = "https://www.techmeme.com/feed.xml"
HN_URL = "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=60"
SCOUT_HOSTS = {"www.techmeme.com", "hn.algolia.com"}
HN_MIN_POINTS = 150
MAX_AGE_HOURS = 24
MAX_BYTES = 2_000_000
HEAT_POINTS = {"techmeme": 30, "hackernews": 20}


def fetch(url):
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname not in SCOUT_HOSTS
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in {None, 443}):
        raise ValueError("Unapproved scout URL")
    with requests.get(url, headers=HEADERS, timeout=(5, 15), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("Scout response must be HTTP 200")
        body = bytearray()
        for chunk in response.iter_content(65536):
            if len(body) + len(chunk) > MAX_BYTES:
                raise ValueError("Scout response exceeds download limit")
            body.extend(chunk)
        return bytes(body)


def _recent(stamp, now):
    return stamp.utcoffset() is not None and timedelta(0) <= now - stamp <= timedelta(hours=MAX_AGE_HOURS)


def _external_https(url, own_host):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
        host = parsed.hostname
    except ValueError:
        return False
    return (parsed.scheme == "https" and host and host != own_host
            and not host.endswith("." + own_host))


def techmeme_items(raw, now):
    feed = feedparser.parse(raw)
    if feed.bozo and not feed.entries:
        raise ValueError("Invalid Techmeme feed")
    items = []
    for entry in feed.entries:
        stamp = entry.get("published_parsed")
        if stamp is None or not _recent(datetime(*stamp[:6], tzinfo=timezone.utc), now):
            continue
        summary = BeautifulSoup(entry.get("summary", ""), "html.parser")
        url = next((link["href"] for link in summary.select("a[href]")
                    if _external_https(link["href"], "techmeme.com")), None)
        if not url:
            continue
        headline = summary.select_one("b a")
        title = headline.get_text(" ", strip=True) if headline else ""
        title = title or re.sub(r"\s+\([^()]+\)\s*$", "", entry.get("title", "")).strip()
        if title:
            items.append({"source": "techmeme", "title": title, "url": url})
    return items


def hn_items(raw, now):
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
        raise ValueError("Invalid Hacker News response")
    items = []
    for hit in payload["hits"]:
        if not isinstance(hit, dict):
            continue
        points, title, url = hit.get("points"), hit.get("title"), hit.get("url")
        if (type(points) is not int or points < HN_MIN_POINTS
                or not isinstance(title, str) or not title.strip()
                or not _external_https(url, "news.ycombinator.com")):
            continue
        published = hit.get("created_at")
        if not isinstance(published, str):
            continue
        try:
            if not _recent(datetime.fromisoformat(published.replace("Z", "+00:00")), now):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        items.append({"source": "hackernews", "title": title.strip(), "url": url, "points": points})
    return items


def collect(now=None):
    if os.getenv("HOT_STORY_SCOUT", "on").lower() == "off":
        return []
    now = now or datetime.now(timezone.utc)
    results = []
    for source, url, parse in (("Techmeme", TECHMEME_URL, techmeme_items), ("Hacker News", HN_URL, hn_items)):
        try:
            items = parse(fetch(url), now)
        except (requests.RequestException, ValueError, KeyError, TypeError, OSError) as exc:
            print(f"::warning::Hot-story scout: {source} unavailable ({type(exc).__name__})", flush=True)
            items = []
        results.append(items)
    techmeme, hackernews = results
    print(f"Hot-story scout: {len(techmeme)} Techmeme, {len(hackernews)} Hacker News items", flush=True)
    return techmeme + hackernews


def normalize_url(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").removeprefix("www.")
    return host + parsed.path.rstrip("/") if host else ""


def heat_points(candidate, heat):
    if not heat:
        return 0
    from tools.daily_news_sources import headline_words

    url = normalize_url(candidate["url"])
    words = headline_words(candidate)
    matched = {item["source"] for item in heat if item["source"] in HEAT_POINTS
               and ((url and normalize_url(item["url"]) == url) or len(headline_words(item) & words) >= 3)}
    return sum(HEAT_POINTS[source] for source in matched)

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
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("America/New_York")
CONFIG = ROOT / "editorial/evening_briefing.json"
HEADERS = {"User-Agent": "CronisphereNews/1.0 (editorial source checking)"}
HOSTS = {"wtaq.com", "www.wptf.com", "www.kiplinger.com", "arstechnica.com", "www.theverge.com", "www.engadget.com", "techcrunch.com", "www.zdnet.com", "www.wired.com", "www.theguardian.com", "www.cnbc.com", "www.theblock.co", "decrypt.co", "cointelegraph.com"}
CLOSE = re.compile(r"\b(closed|(?:at|by) the close|closing bell|ended|finished|trading day)\b", re.I)
MARKETS = re.compile(r"\b(stocks?|wall st(?:reet)?|markets?|equities|s&p|nasdaq|bonds?)\b", re.I)
US_MARKETS = re.compile(r"\b(wall st(?:reet)?|u\.?s\.? stocks?)\b", re.I)


def plain(text):
    return re.sub(r"\s+", " ", BeautifulSoup(text, "html.parser").get_text(" ", strip=True)).strip()


def read_public(url, *, same_host=False):
    """Bound downloads and redirects to explicitly configured public publishers."""
    source_host = urlparse(url).hostname if same_host else None
    for _ in range(4):
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in HOSTS or parsed.port not in {None, 443} or parsed.username:
            raise ValueError("Unapproved source URL")
        if same_host and (parsed.hostname != source_host or parsed.username is not None or parsed.password is not None):
            raise ValueError("Explicit article URL must remain on its approved newsroom host")
        with requests.get(url, headers=HEADERS, timeout=(5, 25), stream=True, allow_redirects=False) as response:
            if response.is_redirect:
                from urllib.parse import urljoin
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                # The publisher's article pages include several MB of layout,
                # structured metadata and scripts before the complete report.
                if size > 6_000_000:
                    raise ValueError("Source exceeds download limit")
                chunks.append(chunk)
            return b"".join(chunks)
    raise ValueError("Too many source redirects")


def article_body(raw):
    soup = BeautifulSoup(raw, "html.parser")
    for selector in (".ArticleBody-articleBody", "#article-body", ".socast-blog-post-content", ".blog-post-content", ".entry-content", ".story-body", ".post-content", ".ct-prose", "[itemprop=articleBody]", "article"):
        node = soup.select_one(selector)
        if node:
            paragraphs = [plain(str(p)) for p in node.find_all("p")
                          if selector != "#article-body" or p.parent is node]
            paragraphs = [p for p in paragraphs if not p.startswith("Looking for more timely stock market news")]
            if len(" ".join(paragraphs)) >= 800:
                return " ".join(paragraphs)
    raise ValueError("No complete article body; do not use a snippet")


def validate_source(source, day, *, now=None, manual=False, allow_previous_day=False):
    if source.get("edition") in {"daily_news", "tech_files", "tech_backup"}:
        from tools.daily_news_sources import validate_report
        return validate_report(source, day, now=now, allow_previous_day=allow_previous_day)
    now = now or datetime.now(timezone.utc)
    stamp = datetime.fromisoformat(source["published_at"])
    target = date.fromisoformat(day)
    if stamp.tzinfo is None or stamp > now or stamp.astimezone(TZ).date() != target:
        raise ValueError("Report is not from the requested Eastern session")
    if source.get("original_published_at"):
        original = datetime.fromisoformat(source["original_published_at"])
        if original.tzinfo is None or original.astimezone(TZ).date() != target:
            raise ValueError("An updated old report is not today's closing report")
    from tools.us_equity_close import session_close
    close = session_close(target) if manual else time(16)
    if close is None or stamp.astimezone(TZ).time() < close:
        raise ValueError("Report does not follow the actual US close")
    title, body = source["title"], source["text"]
    closing_text = body if source["newsroom"] == "Kiplinger" else body[:1500]
    if len(body) < 800 or not CLOSE.search(title + " " + closing_text) or not MARKETS.search(title):
        raise ValueError("A complete closing report is required")
    if source["newsroom"] == "Reuters":
        if not re.search(r"\(Reuters\)", body):
            raise ValueError("Reuters byline could not be verified")
    elif source["newsroom"] == "AP":
        if not re.search(r"\bAssociated Press\b|\bAP Business Writers?\b|\(AP\)", body):
            raise ValueError("AP byline could not be verified")
    elif source["newsroom"] == "Kiplinger":
        if (urlparse(source["url"]).hostname != "www.kiplinger.com"
                or source.get("publisher") != "Kiplinger" or not source.get("author")
                or not re.search(r"\b(?:at|by) the (?:close|closing bell)\b.{0,500}\b(?:Nasdaq|S&P|Dow)\b", body, re.I)):
            raise ValueError("Kiplinger publisher, author and final US close could not be verified")
    else:
        raise ValueError("Unapproved newsroom")
    if urlparse(source["url"]).hostname not in HOSTS:
        raise ValueError("Unapproved source URL")
    return source


def collect_index_report(index, day, now, *, manual=False):
    """Discover original closing reports from the publisher's own public index."""
    soup = BeautifulSoup(read_public(index["url"]), "html.parser")
    links = dict.fromkeys(urljoin(index["url"], a["href"]) for a in soup.select("a[href]")
                          if "stock-market-today" in a["href"]
                          and urlparse(urljoin(index["url"], a["href"])).hostname == "www.kiplinger.com")
    diagnostics = []
    for url in list(links)[:10]:
        try:
            raw = read_public(url)
            page = BeautifulSoup(raw, "html.parser")
            for node in page.select('script[type="application/ld+json"]'):
                for metadata in article_metadata(json.loads(node.get_text())):
                    publisher, author = metadata.get("publisher", {}), metadata.get("author", {})
                    if isinstance(author, list):
                        author = next((a for a in author if isinstance(a, dict) and a.get("name")), {})
                    if not isinstance(publisher, dict) or not isinstance(author, dict):
                        continue
                    source = {"title": plain(metadata.get("headline", "")), "url": url,
                              "newsroom": index["newsroom"], "publisher": publisher.get("name"),
                              "author": author.get("name"), "published_at": metadata.get("dateModified") or metadata.get("datePublished", ""),
                              "original_published_at": metadata.get("datePublished", ""),
                              "retrieved_at": now.isoformat(), "text": article_body(raw)}
                    # Updated articles still need an explicit final US close in
                    # their complete body and the exact requested Eastern date.
                    return validate_source(source, day, now=now, manual=manual)
        except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
            diagnostics.append(type(exc).__name__ + ": " + str(exc)[:120])
            continue
    raise ValueError("No verified final closing report in backup publisher index: " + "; ".join(diagnostics[-3:]))


def article_metadata(value):
    if isinstance(value, list):
        for item in value:
            yield from article_metadata(item)
    elif isinstance(value, dict):
        types = value.get("@type", [])
        if "NewsArticle" in ([types] if isinstance(types, str) else types):
            yield value
        yield from article_metadata(value.get("@graph", []))


def collect_reports(day, *, now=None, manual=False):
    """Bound feed scans; use a verified original publisher only if a wire is missing."""
    target = date.fromisoformat(day)
    now = now or datetime.now(timezone.utc)
    from tools.us_equity_close import session_close
    close = session_close(target) if manual else time(16)
    if close is None or target >= now.astimezone(TZ).date() and now.astimezone(TZ).time() < close:
        raise ValueError("Today's market has not closed; no previous-day substitution")
    results, diagnostics, seen = [], [], set()
    config = json.loads(CONFIG.read_text())
    for feed in config["feeds"]:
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
                    if stamp.astimezone(TZ).date() != target or stamp.astimezone(TZ).time() < close:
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
                    validate_source(source, day, now=now, manual=manual)
                    accepted.append(source)
                except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
                    diagnostics.append(f"{feed['newsroom']}: {type(exc).__name__}: {str(exc)[:90]}")
            if accepted or (older and all(older)):
                break
        accepted.sort(key=lambda s: ("trading day" in s["title"].lower(), s["published_at"]), reverse=True)
        results.extend(accepted[:1])
    for index in config.get("fallback_indexes", []):
        if len({s["newsroom"] for s in results}) >= 2:
            break
        try:
            results.append(collect_index_report(index, day, now, **({"manual": True} if manual else {})))
        except (ValueError, requests.RequestException) as exc:
            diagnostics.append(f"{index['newsroom']}: {type(exc).__name__}: {str(exc)[:90]}")
    if len({s["newsroom"] for s in results}) < 2:
        raise RuntimeError("Need two independent full-text closing reports; found " +
                           ", ".join(s["newsroom"] for s in results) + ". No carousel fallback. " + "; ".join(diagnostics[-4:]))
    return [{**s, "id": f"s{i}"} for i, s in enumerate(results)]

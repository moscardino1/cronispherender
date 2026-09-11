"""
tools/rss_client.py
Fetches English-language finance, technology, and business news from RSS feeds.
Filters results by topic keyword relevance.
"""

from __future__ import annotations
import feedparser
from datetime import datetime, timezone
from typing import Optional


# ── RSS Feed URLs ──────────────────────────────────────────────────────────────
RSS_FEEDS = [
    # English-language finance, technology, and business news
    {"url": "https://feeds.bbci.co.uk/news/business/rss.xml", "source": "BBC Business"},
    {"url": "https://feeds.bbci.co.uk/news/technology/rss.xml", "source": "BBC Technology"},
    {"url": "https://www.cnbc.com/id/100003114/device/rss/rss.html", "source": "CNBC Technology"},
    {"url": "https://www.cnbc.com/id/10001147/device/rss/rss.html", "source": "CNBC Markets"},
    {"url": "https://www.theverge.com/rss/index.xml", "source": "The Verge"},
    # Targeted Search (Dynamic)
    {"url": "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en", "source": "Google News US"},
    {"url": "https://news.google.com/rss/search?q={query}+finance&hl=en-US&gl=US&ceid=US:en", "source": "Google Finance"},
]


def _parse_date(entry) -> Optional[datetime]:
    """Parse published date from feedparser entry."""
    for attr in ("published_parsed", "updated_parsed"):
        val = getattr(entry, attr, None)
        if val:
            try:
                return datetime(*val[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    return None


def _score_article(entry, topic_keywords: list[str]) -> int:
    """Score an article by how many topic keywords appear in title + summary."""
    text = (
        getattr(entry, "title", "") + " " +
        getattr(entry, "summary", "") + " " +
        getattr(entry, "description", "")
    ).lower()
    return sum(1 for kw in topic_keywords if kw in text)


def fetch_rss_articles(topic: str, max_results: int = 10) -> list[dict]:
    """
    Fetch and filter articles from all RSS feeds.

    Args:
        topic: The raw topic string (used for keyword extraction).
        max_results: Maximum number of articles to return.

    Returns:
        List of article dicts: {title, source, url, snippet, published}
    """
    topic_keywords = [kw.lower().strip() for kw in topic.split() if len(kw) > 2]

    articles: list[dict] = []

    for feed_info in RSS_FEEDS:
        try:
            url = feed_info["url"]
            if "{query}" in url:
                query_str = "+".join(topic_keywords) if topic_keywords else topic.replace(" ", "+")
                url = url.format(query=query_str)

            feed = feedparser.parse(url)
            if feed.bozo and not feed.entries:
                continue

            for entry in feed.entries:
                title = getattr(entry, "title", "").strip()
                link = getattr(entry, "link", "").strip()
                summary = getattr(entry, "summary", getattr(entry, "description", "")).strip()
                published = _parse_date(entry)

                if not title or not link:
                    continue

                score = _score_article(entry, topic_keywords) if topic_keywords else 1

                articles.append({
                    "title": title,
                    "source": feed_info["source"],
                    "url": link,
                    "snippet": summary[:250] if summary else "",
                    "published": published.isoformat() if published else "",
                    "_score": score,
                    "_published_dt": published or datetime.min.replace(tzinfo=timezone.utc),
                })
        except Exception:
            continue

    # Sort: keyword matches first, then by recency
    articles.sort(key=lambda a: (-a["_score"], a["_published_dt"]), reverse=False)
    articles.sort(key=lambda a: (-a["_score"]))

    # Strip internal fields (keep _score for evaluation)
    result = []
    for art in articles:
        art.pop("_published_dt", None)
        result.append(art)

    return result[:max_results]


# ── CLI test ───────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "inflation economy"
    print(f"\nFetching RSS for: '{topic}'\n")
    arts = fetch_rss_articles(topic)
    for i, a in enumerate(arts, 1):
        print(f"{i}. [{a['source']}] {a['title']}")
        print(f"   {a['url']}")
        print(f"   {a['snippet'][:100]}")
        print()

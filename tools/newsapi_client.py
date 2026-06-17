"""
tools/newsapi_client.py
Optional NewsAPI enrichment layer (24h delay, 100 req/day free tier).
Gracefully skipped if NEWSAPI_KEY is not set in .env.
"""

from __future__ import annotations
import os
from dotenv import load_dotenv

load_dotenv()

_NEWSAPI_KEY = os.getenv("NEWSAPI_KEY", "").strip()


def fetch_newsapi_articles(
    topic: str,
    max_results: int = 5,
    sort_by: str = "publishedAt",
    language: str = "it",
) -> list[dict]:
    """
    Fetch articles from NewsAPI for the given topic.
    Returns empty list if NEWSAPI_KEY is not configured.

    Args:
        topic: Search query string.
        max_results: Maximum number of articles to return.

    Returns:
        List of article dicts: {title, source, url, snippet, published}
    """
    if not _NEWSAPI_KEY:
        raise ValueError("NEWSAPI_KEY not set — using RSS-only mode")

    try:
        from newsapi import NewsApiClient  # type: ignore
    except ImportError:
        raise ImportError("newsapi-python not installed. Run: pip install newsapi-python")

    client = NewsApiClient(api_key=_NEWSAPI_KEY)

    response = client.get_everything(
        q=topic,
        language=language,
        sort_by=sort_by,
        page_size=max_results,
    )

    articles = []
    for art in response.get("articles", []):
        articles.append({
            "title": art.get("title", "").strip(),
            "source": art.get("source", {}).get("name", "NewsAPI"),
            "url": art.get("url", ""),
            "snippet": (art.get("description") or "")[:250],
            "published": art.get("publishedAt", ""),
        })

    return [a for a in articles if a["title"]]


# ── CLI test ───────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "mercati finanziari"
    print(f"\nFetching NewsAPI for: '{topic}'\n")
    try:
        arts = fetch_newsapi_articles(topic)
        for i, a in enumerate(arts, 1):
            print(f"{i}. [{a['source']}] {a['title']}")
    except ValueError as e:
        print(f"⚠ {e}")

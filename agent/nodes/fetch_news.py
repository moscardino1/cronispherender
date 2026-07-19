"""
Node 2 — fetch_news
Queries ANSA + Corriere RSS and optionally NewsAPI, returns top-5 articles.
"""

from __future__ import annotations
import json
import os
from agent.state import AgentState
from tools.editorial_config import slot_config
from tools.editorial_os import build_editorial_package
from tools.rss_client import fetch_rss_articles
from tools.newsapi_client import fetch_newsapi_articles
from rich.console import Console
from rich.table import Table

console = Console()


def fetch_news(state: AgentState) -> dict:
    """
    LangGraph node — fetch_news.
    Pulls articles from RSS feeds + NewsAPI, deduplicates, returns top 5.
    """
    topic = state["topic"]
    console.print(f"\n[bold cyan]📰 FETCH_NEWS[/bold cyan] — ricerca: '{topic}'")

    source_articles_json = os.getenv("CRONISPHERE_SOURCE_ARTICLES_JSON", "").strip()
    if source_articles_json:
        try:
            source_articles = json.loads(source_articles_json)
            if isinstance(source_articles, list) and source_articles:
                console.print(f"   Fonte schedulata → {len(source_articles[:5])} articoli pre-selezionati")
                package = _editorial_package(topic, source_articles[:5])
                return {
                    "articles": source_articles[:5],
                    "editorial_os": package,
                    "event_dossier": package.get("dossier", {}),
                    "editorial_context": package.get("context", ""),
                }
        except json.JSONDecodeError as exc:
            console.print(f"   [yellow]⚠ Fonte schedulata non valida: {exc}[/yellow]")

    articles: list[dict] = []

    # ── RSS sources (real-time, no limits) ────────────────────────────────────
    try:
        rss_articles = fetch_rss_articles(topic, max_results=10)
        articles.extend(rss_articles)
        console.print(f"   RSS        → {len(rss_articles)} articoli trovati")
    except Exception as e:
        console.print(f"   [red]RSS error: {e}[/red]")

    # ── NewsAPI (optional enrichment, 24h delay) ───────────────────────────────
    try:
        newsapi_articles = fetch_newsapi_articles(topic, max_results=5)
        articles.extend(newsapi_articles)
        console.print(f"   NewsAPI    → {len(newsapi_articles)} articoli trovati")
    except Exception as e:
        console.print(f"   [dim]NewsAPI skip: {e}[/dim]")

    # ── Dedup + rank ──────────────────────────────────────────────────────────
    seen_titles: set[str] = set()
    unique: list[dict] = []
    for art in articles:
        title_key = art["title"].lower().strip()[:60]
        if title_key not in seen_titles:
            seen_titles.add(title_key)
            unique.append(art)

    # Filter by relevance: keep only articles with keywords if any exist
    relevant = [a for a in unique if a.get("_score", 1) > 0]
    
    if not relevant and unique:
        console.print("[yellow]⚠ Nessuna notizia con parole chiave trovata. Fallback generico...[/yellow]")
        top5 = unique[:5]
    else:
        top5 = relevant[:5]

    # ── Display ───────────────────────────────────────────────────────────────
    table = Table(title="Top articoli", show_lines=True)
    table.add_column("#", style="dim", width=3)
    table.add_column("Fonte", style="cyan", width=12)
    table.add_column("Titolo", style="white")
    for i, art in enumerate(top5, 1):
        table.add_row(str(i), art.get("source", "?"), art["title"][:70])
    console.print(table)

    if not top5:
        console.print("[yellow]⚠ Nessun articolo trovato. Continuo con topic generico.[/yellow]")

    package = _editorial_package(topic, top5)
    return {
        "articles": top5,
        "editorial_os": package,
        "event_dossier": package.get("dossier", {}),
        "editorial_context": package.get("context", ""),
    }


def _editorial_package(topic: str, articles: list[dict]) -> dict:
    scheduled_slot = os.getenv("CRONISPHERE_SCHEDULED_SLOT", "")
    config = slot_config(scheduled_slot) if scheduled_slot else {}
    kind = str(config.get("kind") or _infer_kind(topic, articles))
    try:
        return build_editorial_package(
            topic=topic,
            articles=articles,
            kind=kind,
            slot=scheduled_slot or "adhoc",
        )
    except Exception as exc:
        console.print(f"   [yellow]⚠ Editorial OS non disponibile: {exc}[/yellow]")
        return {}


def _infer_kind(topic: str, articles: list[dict]) -> str:
    text = " ".join(
        [
            topic,
            *[
                " ".join(str(article.get(key) or "") for key in ("title", "snippet", "source"))
                for article in articles[:5]
            ],
        ]
    ).lower()
    if any(marker in text for marker in ("openai", "anthropic", "nvidia", " ai ", "llm", "chip", "data center")):
        return "ai"
    if any(marker in text for marker in ("fed", "bce", "ecb", "market", "mercati", "stock", "tassi", "earnings")):
        return "finance"
    return ""

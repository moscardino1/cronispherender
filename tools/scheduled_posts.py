from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import json
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlparse
from zoneinfo import ZoneInfo

import feedparser
import requests
from dotenv import load_dotenv

from tools.rss_client import fetch_rss_articles
from tools.newsapi_client import fetch_newsapi_articles
from tools.editorial_config import editorial_slots, title_rules_for
from tools.editorial_os import (
    automatic_editorial_checks,
    build_event_dossier,
    score_topic_candidate,
)
from tools.editorial_trace import read_decision_trace, write_decision_trace
from tools.content_history import record_content_history
from tools.run_manifest import read_run_manifest
from tools.editorial_memory import build_daily_editorial_source_articles, record_editorial_result
from tools.schedule_announcement import build_schedule_post
from tools.title_quality import terminal_fragment_error, title_quality_error

load_dotenv()

ScheduledKind = Literal["finance", "ai"]
CLEAN_EDITORIAL_MIN_BODY_WORDS = 34
ScheduledSlot = Literal[
    "catch_up",
    "market_open",
    "ai_lunch",
    "tech_signal",
    "power_close",
    "night_dossier",
    "daily_editorial",
    "schedule_announcement",
]

SCHEDULED_SLOT_TIMES: tuple[tuple[ScheduledSlot, tuple[int, int]], ...] = (
    ("market_open", (7, 45)),
    ("ai_lunch", (11, 45)),
)

SLOT_CONFIG: dict[ScheduledSlot, dict[str, str]] = {
    "market_open": {
        "kind": "finance",
        "label": "Market Open",
        "visual_style": "hipster_tabloid",
        "editorial_format": "market_open",
        "query": "Fed OR ECB OR stocks OR Wall Street OR bitcoin OR markets OR earnings when:1d",
    },
    "ai_lunch": {
        "kind": "ai",
        "label": "AI Lunch Brief",
        "visual_style": "hipster_field_report",
        "cover_treatment": "full_image",
        "editorial_format": "reader_explainer",
        "market_tape": "false",
        "query": "OpenAI OR Anthropic OR Claude OR ChatGPT OR Nvidia OR \"Sam Altman\" OR LLM when:2d",
    },
    "tech_signal": {
        "kind": "ai",
        "label": "Tech Signal",
        "visual_style": "studio_magazine",
        "cover_treatment": "full_image",
        "editorial_format": "tech_signal",
        "query": "AI product OR AI model OR AI chips OR robotics OR cybersecurity OR data center when:2d",
    },
    "power_close": {
        "kind": "finance",
        "label": "Capital & Power",
        "visual_style": "hipster_tabloid",
        "editorial_format": "power_shift",
        "query": "IPO OR M&A OR earnings OR banks OR private equity OR tariffs OR markets when:1d",
    },
    "night_dossier": {
        "kind": "ai",
        "label": "Night Dossier",
        "visual_style": "hipster_field_report",
        "editorial_format": "night_dossier",
        "query": "AI funding OR AI IPO OR OpenAI OR Anthropic OR Nvidia OR AI chips OR data center when:2d",
    },
    "daily_editorial": {
        "kind": "ai",
        "label": "Daily Editorial",
        "visual_style": "hipster_field_report",
        "editorial_format": "daily_editorial",
        "query": "",
        "market_tape": "false",
    },
    "schedule_announcement": {
        "kind": "ai",
        "label": "Schedule Announcement",
        "visual_style": "hipster_tabloid",
        "editorial_format": "schedule_announcement",
        "query": "",
        "market_tape": "false",
    },
}
SLOT_CONFIG.update(editorial_slots())

TOPIC_QUERIES: dict[ScheduledKind, str] = {
    "finance": "markets OR stocks OR Wall Street OR ECB OR Fed OR bitcoin OR banks when:1d",
    "ai": "OpenAI OR Anthropic OR Claude OR ChatGPT OR Nvidia OR \"Sam Altman\" OR LLM when:2d",
}

EXTRA_GOOGLE_QUERIES: dict[ScheduledKind, list[tuple[str, str, str, str]]] = {
    "finance": [
        ("Fed OR ECB OR Wall Street OR stocks OR bitcoin OR markets when:1d", "Google News US Finance", "en-US", "US"),
    ],
    "ai": [
        (
            "OpenAI OR Anthropic OR Claude OR ChatGPT OR \"Sam Altman\" OR \"Google DeepMind\" when:2d",
            "Google News US AI",
            "en-US",
            "US",
        ),
        (
            "Nvidia OR \"AI chip\" OR \"data center\" OR \"artificial intelligence\" when:2d",
            "Google News US AI Chips",
            "en-US",
            "US",
        ),
        (
            "\"AI startup\" OR \"AI IPO\" OR \"LLM\" OR \"AI funding\" when:2d",
            "Google News US AI Deals",
            "en-US",
            "US",
        ),
    ],
}

TOPIC_PREFIX: dict[ScheduledKind, str] = {
    "finance": "Finance, story of the day",
    "ai": "Artificial intelligence, story of the day",
}


def _story_reuse_lookback_days() -> int:
    try:
        return max(1, int(os.getenv("CRONISPHERE_STORY_REUSE_LOOKBACK_DAYS", "2")))
    except ValueError:
        return 2

STOPWORDS = {
    "alla",
    "alle",
    "anche",
    "come",
    "con",
    "dai",
    "dal",
    "dalla",
    "delle",
    "del",
    "dopo",
    "gli",
    "il",
    "la",
    "le",
    "nel",
    "nella",
    "per",
    "piu",
    "sul",
    "sulla",
    "tra",
    "una",
    "uno",
    "the",
    "and",
    "for",
    "from",
    "with",
    "that",
    "this",
    "into",
    "after",
    "over",
    "about",
    "says",
    "said",
    "new",
}

ENTITY_STOPWORDS = STOPWORDS | {
    "ai",
    "api",
    "ceo",
    "cfo",
    "cto",
    "eu",
    "us",
    "uk",
    "usa",
    "fed",
    "ecb",
    "bce",
    "ipo",
    "llm",
    "m&a",
    "news",
    "report",
    "exclusive",
    "analysis",
    "reuters",
    "bloomberg",
    "cnbc",
    "wsj",
    "ft",
    "financial",
    "times",
    "new",
    "york",
    "washington",
    "wall",
    "street",
    "post",
    "economist",
    "verge",
    "wired",
    "techcrunch",
    "journal",
    "decoder",
}

SOURCE_AUTHORITY = {
    "reuters": 35,
    "bloomberg": 34,
    "financial times": 33,
    "new york times": 33,
    "nytimes": 33,
    "washington post": 32,
    "the economist": 35,
    "economist": 35,
    "wall street journal": 32,
    "wsj": 32,
    "cnbc": 28,
    "marketwatch": 24,
    "the information": 30,
    "axios": 27,
    "semafor": 25,
    "business insider": 22,
    "fortune": 22,
    "forbes": 20,
    "the verge": 26,
    "wired": 25,
    "techcrunch": 24,
    "venturebeat": 23,
    "ars technica": 24,
    "the decoder": 23,
    "technology review": 30,
    "mit technology review": 30,
    "il sole 24 ore": 31,
    "sole 24 ore": 31,
    "ansa": 24,
    "ansa economia": 25,
    "ansa tech": 24,
    "repubblica": 20,
    "corriere": 20,
    "google news it": 8,
    "google news us ai": 10,
    "google news us ai chips": 10,
    "google news us ai deals": 10,
    "google news us finance": 10,
    "google finance": 8,
}

PREMIUM_SOURCE_NAMES = {
    "reuters",
    "bloomberg",
    "financial times",
    "new york times",
    "nytimes",
    "washington post",
    "the economist",
    "economist",
    "wall street journal",
    "wsj",
    "techcrunch",
    "the verge",
    "wired",
    "mit technology review",
    "technology review",
    "the information",
}

KIND_KEYWORDS: dict[ScheduledKind, set[str]] = {
    "finance": {
        "mercati",
        "borsa",
        "azioni",
        "wall",
        "street",
        "fed",
        "bce",
        "tassi",
        "spread",
        "bitcoin",
        "crypto",
        "banche",
        "inflazione",
        "nasdaq",
        "s&p",
        "ipo",
        "earnings",
        "utili",
        "merger",
        "acquisition",
        "private",
        "equity",
        "tariffs",
        "dazi",
        "capital",
        "deal",
    },
    "ai": {
        "ai",
        "ia",
        "intelligenza artificiale",
        "artificial intelligence",
        "intelligenza",
        "artificiale",
        "artificial",
        "intelligence",
        "openai",
        "anthropic",
        "claude",
        "chatgpt",
        "sam",
        "altman",
        "nvidia",
        "google",
        "deepmind",
        "microsoft",
        "chip",
        "semiconduttori",
        "modello",
        "llm",
        "machine",
        "learning",
        "startup",
        "ipo",
        "funding",
        "valuation",
        "acquisition",
    },
}


def choose_daily_topic(
    kind: ScheduledKind,
    query_override: str | None = None,
) -> tuple[str, list[dict], str, dict]:
    """Pick the most relevant/authoritative daily story for a scheduled topic."""
    query = query_override or TOPIC_QUERIES[kind]
    _log_to_file(f"SCHEDULED_TOPIC_SEARCH kind={kind} query='{query}'")
    articles = _collect_candidate_articles(kind, query)
    _log_to_file(f"SCHEDULED_TOPIC_SEARCH_RESULTS count={len(articles)}")
    if not articles:
        raise RuntimeError(f"No RSS news found for {kind}; skipping publication.")

    scored = _rank_candidate_articles(kind, articles)
    trace_candidates: list[dict] = []
    for idx, (score, article, reasons) in enumerate(scored[:8], 1):
        trace_candidates.append(
            {
                "rank": idx,
                "score": round(score, 1),
                "source": _publisher_name(article),
                "title": article.get("title"),
                "url": article.get("url"),
                "published": article.get("published"),
                "reasons": _score_reasons_dict(reasons),
            }
        )
        _log_to_file(
            "SCHEDULED_TOPIC_CANDIDATE "
            f"rank={idx} score={score:.1f} source={_publisher_name(article)} "
            f"reasons={reasons} title={article.get('title')}"
        )

    story_lookback_days = _story_reuse_lookback_days()
    published_stories = _recent_published_stories(days=story_lookback_days)
    instagram_stories = _recent_instagram_captions(days=story_lookback_days)
    claimed_stories = _active_story_claims()
    recent_stories = _dedupe_story_history(
        [*published_stories, *instagram_stories, *claimed_stories]
    )
    same_day_stories = _same_day_story_history(recent_stories)
    _log_to_file(
        "SCHEDULED_DEDUPE_HISTORY "
        f"lookback_days={story_lookback_days} "
        f"local={len(published_stories)} instagram={len(instagram_stories)} "
        f"claims={len(claimed_stories)} recent={len(recent_stories)} "
        f"same_day={len(same_day_stories)}"
    )
    selected_score = 0.0
    selected: dict = {}
    selected_reasons = ""
    rejected: list[dict] = []
    for candidate_score, candidate, candidate_reasons in scored:
        duplicate = _matching_same_day_theme(candidate, same_day_stories)
        if duplicate:
            rejected.append(
                {
                    "title": candidate.get("title"),
                    "source": _publisher_name(candidate),
                    "score": round(candidate_score, 1),
                    "reason": "same_day_theme",
                    "matched": duplicate.get("topic"),
                    "match_reason": duplicate.get("match_reason", "semantic"),
                }
            )
            _log_to_file(
                "SCHEDULED_SAME_DAY_THEME_SKIP "
                f"title={candidate.get('title')} matched={duplicate.get('topic')} "
                f"reason={duplicate.get('match_reason', 'semantic')}"
            )
            continue

        duplicate = _matching_published_story(candidate.get("title", ""), published_stories, candidate.get("url", ""))
        if not duplicate:
            duplicate = _matching_instagram_caption(candidate.get("title", ""), instagram_stories)
        if duplicate:
            rejected.append(
                {
                    "title": candidate.get("title"),
                    "source": _publisher_name(candidate),
                    "score": round(candidate_score, 1),
                    "reason": "recent_duplicate",
                    "matched": duplicate.get("topic"),
                }
            )
            _log_to_file(
                "SCHEDULED_STORY_DUPLICATE_SKIP "
                f"title={candidate.get('title')} matched={duplicate.get('topic')}"
            )
            continue

        duplicate = _matching_same_day_theme(candidate, recent_stories)
        if duplicate:
            rejected.append(
                {
                    "title": candidate.get("title"),
                    "source": _publisher_name(candidate),
                    "score": round(candidate_score, 1),
                    "reason": "recent_theme",
                    "matched": duplicate.get("topic"),
                    "match_reason": duplicate.get("match_reason", "semantic"),
                }
            )
            _log_to_file(
                "SCHEDULED_RECENT_THEME_SKIP "
                f"lookback_days={story_lookback_days} title={candidate.get('title')} "
                f"matched={duplicate.get('topic')} "
                f"reason={duplicate.get('match_reason', 'semantic')}"
            )
            continue
        selected_score, selected, selected_reasons = candidate_score, candidate, candidate_reasons
        break

    if not selected:
        raise RuntimeError(
            "All relevant stories are already published or too similar "
            f"to the last {story_lookback_days} days."
        )

    if selected_score < 38:
        raise RuntimeError(
            "No story is relevant/authoritative enough to publish "
            f"(best_score={selected_score:.1f}, title={selected.get('title')})."
        )

    _claim_story(selected, slot=os.getenv("CRONISPHERE_SCHEDULED_SLOT", ""))

    related = _related_articles(selected, [article for _, article, _ in scored])
    selected_dossier = build_event_dossier(
        topic=str(selected.get("title") or ""),
        articles=related[:5],
        kind=kind,
        slot="",
    )
    selected_editorial_score = score_topic_candidate(
        kind=kind,
        article=selected,
        related_articles=related[:5],
        dossier=selected_dossier,
    )
    topic = f"{TOPIC_PREFIX[kind]}: {selected['title']}"
    story_fingerprint = _story_fingerprint(selected["title"])
    selection_trace = {
        "kind": kind,
        "query": query,
        "candidate_count": len(articles),
        "candidates": trace_candidates,
        "rejected": rejected[:12],
        "selected": {
            "score": round(selected_score, 1),
            "source": _publisher_name(selected),
            "title": selected.get("title"),
            "url": selected.get("url"),
            "published": selected.get("published"),
            "reasons": _score_reasons_dict(selected_reasons),
        },
        "event_dossier": selected_dossier,
        "editorial_os": {
            "scoring": selected_editorial_score,
            "workflow": [
                "collect",
                "normalize",
                "cluster",
                "build_dossier",
                "score_topics",
                "select_angle",
                "write_storyboard",
                "verify_each_claim",
                "render",
                "publish",
                "measure",
                "learn",
            ],
            "approval_mode": "auto_approved_content",
            "storage": "json_files_no_database",
        },
        "related_articles": [
            {
                "source": _publisher_name(article),
                "title": article.get("title"),
                "url": article.get("url"),
                "published": article.get("published"),
            }
            for article in related[:5]
        ],
        "dedupe_history": {
            "lookback_days": story_lookback_days,
            "local_published": len(published_stories),
            "instagram": len(instagram_stories),
            "recent": len(recent_stories),
            "same_day": len(same_day_stories),
        },
    }
    _log_to_file(
        "SCHEDULED_TOPIC_SELECTED "
        f"score={selected_score:.1f} source={_publisher_name(selected)} "
        f"reasons={selected_reasons} title={selected.get('title')}"
    )
    return topic, related[:5], story_fingerprint, selection_trace


def _score_reasons_dict(reasons: str) -> dict[str, float | str]:
    parsed: dict[str, float | str] = {}
    for part in reasons.split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        try:
            parsed[key] = float(value)
        except ValueError:
            parsed[key] = value
    return parsed


def _collect_candidate_articles(kind: ScheduledKind, query: str) -> list[dict]:
    articles: list[dict] = []
    try:
        articles.extend(fetch_rss_articles(query, max_results=50))
    except Exception as exc:
        _log_to_file(f"SCHEDULED_RSS_ERROR {exc}")

    try:
        direct_source = f"Google News US {kind.title()} Slot"
        direct_articles = _fetch_google_news_articles(query, direct_source, hl="en-US", gl="US", max_results=40)
        articles.extend(direct_articles)
        _log_to_file(
            f"SCHEDULED_GOOGLE_NEWS source={direct_source} count={len(direct_articles)} query='{query}'"
        )
    except Exception as exc:
        _log_to_file(f"SCHEDULED_GOOGLE_NEWS_ERROR source=slot_query error={exc}")

    for google_query, source, hl, gl in EXTRA_GOOGLE_QUERIES.get(kind, []):
        try:
            google_articles = _fetch_google_news_articles(google_query, source, hl=hl, gl=gl, max_results=35)
            articles.extend(google_articles)
            _log_to_file(
                f"SCHEDULED_GOOGLE_NEWS source={source} count={len(google_articles)} query='{google_query}'"
            )
        except Exception as exc:
            _log_to_file(f"SCHEDULED_GOOGLE_NEWS_ERROR source={source} error={exc}")

    try:
        language = "en" if kind == "ai" else "it"
        newsapi_articles = fetch_newsapi_articles(
            _newsapi_query(kind),
            max_results=20,
            sort_by="popularity",
            language=language,
        )
        for article in newsapi_articles:
            article["_popularity_source"] = "newsapi"
        articles.extend(newsapi_articles)
        _log_to_file(f"SCHEDULED_NEWSAPI_POPULARITY count={len(newsapi_articles)}")
    except Exception as exc:
        _log_to_file(f"SCHEDULED_NEWSAPI_SKIP {exc}")

    deduped: list[dict] = []
    seen: set[str] = set()
    for article in articles:
        title = article.get("title", "").strip()
        if not title or _is_generic_title(title):
            continue
        if not _is_premium_source(article):
            continue
        key = " ".join(_title_keywords(title)[:8])
        if key in seen:
            continue
        seen.add(key)
        if not _is_recent_article(article):
            continue
        if _topic_relevance(kind, article) <= 0:
            continue
        deduped.append(article)
    _log_to_file(f"SCHEDULED_RECENT_DEDUPED count={len(deduped)}")
    return deduped


def _fetch_google_news_articles(
    query: str,
    source: str,
    hl: str,
    gl: str,
    max_results: int,
) -> list[dict]:
    ceid_lang = hl.split("-", 1)[0]
    url = (
        "https://news.google.com/rss/search?"
        f"q={quote_plus(query)}&hl={hl}&gl={gl}&ceid={gl}:{ceid_lang}"
    )
    feed = feedparser.parse(url)
    articles: list[dict] = []
    for entry in feed.entries[:max_results]:
        title = getattr(entry, "title", "").strip()
        link = getattr(entry, "link", "").strip()
        summary = getattr(entry, "summary", getattr(entry, "description", "")).strip()
        published = None
        for attr in ("published_parsed", "updated_parsed"):
            value = getattr(entry, attr, None)
            if value:
                try:
                    published = datetime(*value[:6], tzinfo=timezone.utc)
                    break
                except Exception:
                    pass
        if title and link:
            articles.append(
                {
                    "title": title,
                    "source": source,
                    "url": link,
                    "snippet": summary[:250] if summary else "",
                    "published": published.isoformat() if published else "",
                }
            )
    return articles


def _newsapi_query(kind: ScheduledKind) -> str:
    if kind == "ai":
        return 'OpenAI OR Anthropic OR Claude OR ChatGPT OR Nvidia OR "artificial intelligence" OR LLM'
    return "markets OR stocks OR Wall Street OR ECB OR Fed OR bitcoin OR banks"


def _rank_candidate_articles(kind: ScheduledKind, articles: list[dict]) -> list[tuple[float, dict, str]]:
    keyword_clusters = Counter()
    for article in articles:
        keyword_clusters.update(set(_title_keywords(article.get("title", ""))))

    now = datetime.now(timezone.utc)
    scored: list[tuple[float, dict, str]] = []
    for article in articles:
        title_keywords = set(_title_keywords(article.get("title", "")))
        cluster_score = min(sum(keyword_clusters[word] for word in title_keywords), 45)
        source_score = _source_authority(article)
        relevance_score = _topic_relevance(kind, article) * 8
        recency_score = _recency_score(article, now)
        event_score = _event_importance_score(kind, article)
        editorial_score = score_topic_candidate(
            kind=kind,
            article=article,
            related_articles=_related_articles(article, articles),
        )
        editorial_score_points = float(editorial_score.get("score_100") or 0.0) * 0.65
        generic_penalty = _generic_market_penalty(kind, article)
        unsupported_source_penalty = _unsupported_source_penalty(article, articles)
        popularity_score = 14 if article.get("_popularity_source") == "newsapi" else 0
        source_diversity_score = min(len({_publisher_name(a) for a in _related_articles(article, articles)}), 5) * 3
        score = (
            cluster_score
            + source_score
            + relevance_score
            + recency_score
            + event_score
            + editorial_score_points
            + popularity_score
            + source_diversity_score
            - generic_penalty
            - unsupported_source_penalty
        )
        reasons = (
            f"cluster={cluster_score},authority={source_score},relevance={relevance_score},"
            f"recency={recency_score},event={event_score},editorial_os={editorial_score_points:.1f},"
            f"editorial_os_raw={editorial_score.get('score_100')},popularity={popularity_score},"
            f"sources={source_diversity_score},generic_penalty={generic_penalty},"
            f"unsupported_source_penalty={unsupported_source_penalty}"
        )
        scored.append((score, article, reasons))

    scored.sort(key=lambda item: item[0], reverse=True)
    return scored


def _related_articles(selected: dict, articles: list[dict]) -> list[dict]:
    selected_keywords = set(_title_keywords(selected.get("title", "")))

    def overlap(article: dict) -> tuple[int, int]:
        keywords = set(_title_keywords(article.get("title", "")))
        return (len(selected_keywords & keywords), _source_authority(article))

    related = sorted(articles, key=overlap, reverse=True)
    return [article for article in related if overlap(article)[0] >= 1][:6] or [selected]


def _recent_published_stories(days: int) -> list[dict]:
    output_base = Path("output")
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stories: list[dict] = []
    if output_base.exists():
        for output_dir in output_base.iterdir():
            if not output_dir.is_dir():
                continue
            manifest = read_run_manifest(output_dir)
            if not manifest.get("posted") and manifest.get("publish_status") != "published":
                continue
            timestamp = _parse_published(str(manifest.get("published_at") or manifest.get("updated_at") or ""))
            if not timestamp or timestamp < cutoff:
                continue
            topic = str(manifest.get("topic", ""))
            if not topic:
                continue
            trace = read_decision_trace(output_dir)
            selected = {}
            if isinstance(trace.get("source_decision"), dict):
                selected = trace["source_decision"].get("selected") if isinstance(trace["source_decision"].get("selected"), dict) else {}
            stories.append(
                _story_history_record(
                    topic=topic,
                    timestamp=timestamp,
                    fingerprint=str(manifest.get("story_fingerprint") or ""),
                    source_url=str(selected.get("url") or ""),
                    source_title=str(selected.get("title") or ""),
                    source=str(selected.get("source") or ""),
                )
            )
    stories.extend(_content_history_stories(cutoff))
    stories.extend(_github_content_history_stories(cutoff))
    return _dedupe_story_history(stories)


def _content_history_stories(cutoff: datetime) -> list[dict]:
    history = _read_content_history_file(Path("data/post_history.json"))
    return _stories_from_content_history(history, cutoff)


def _story_claims_path() -> Path:
    return Path(os.getenv("CRONISPHERE_STORY_CLAIMS_PATH", "data/scheduled_story_claims.json"))


def _active_story_claims(max_age_hours: int = 6) -> list[dict]:
    """Load short-lived pre-publication claims to prevent cross-slot races."""
    data = _read_content_history_file(_story_claims_path())
    claims = data.get("claims") if isinstance(data.get("claims"), list) else []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    active: list[dict] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        timestamp = _parse_published(str(claim.get("timestamp") or claim.get("claimed_at") or ""))
        if not timestamp or timestamp < cutoff:
            continue
        active.append(claim)
    return active


def _claim_story(article: dict, *, slot: str = "") -> None:
    """Reserve a selected story before generation/publishing begins."""
    if not slot or slot == "adhoc":
        return
    path = _story_claims_path()
    existing = _active_story_claims()
    timestamp = datetime.now(timezone.utc).replace(microsecond=0)
    claim = _story_history_record(
        topic=str(article.get("title") or ""),
        timestamp=timestamp,
        source_url=str(article.get("url") or ""),
        source_title=str(article.get("title") or ""),
        source=_publisher_name(article),
    )
    claim["terms"] = sorted(claim.get("terms") or [])
    claim["entities"] = sorted(claim.get("entities") or [])
    claim["slot"] = slot
    claim["claimed_at"] = timestamp.isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(
        json.dumps({"claims": [*existing, claim]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(path)
    _log_to_file(
        f"SCHEDULED_STORY_CLAIM slot={slot} source={_publisher_name(article)} "
        f"url={_canonical_article_url(str(article.get('url') or ''))}"
    )


def _recent_deck_titles(days: int = 1) -> list[str]:
    """Return recent published slide titles for prompt-level novelty control."""
    local_tz = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    now = datetime.now(local_tz)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    history = _read_content_history_file(Path("data/post_history.json"))
    posts = history.get("posts") if isinstance(history.get("posts"), list) else []
    titles: list[str] = []
    for post in posts:
        if not isinstance(post, dict) or str(post.get("status") or "") != "published":
            continue
        timestamp = _parse_published(str(post.get("recorded_at") or ""))
        if not timestamp or timestamp < cutoff or timestamp.astimezone(local_tz).date() != now.date():
            continue
        slides = post.get("slides") if isinstance(post.get("slides"), list) else []
        titles.extend(_slide_title(str(slide)) for slide in slides[:3])
    return list(dict.fromkeys(title for title in titles if title))[-20:]


def _github_content_history_stories(cutoff: datetime) -> list[dict]:
    return _stories_from_content_history(_github_content_history(), cutoff)


def _github_content_history() -> dict:
    token = os.getenv("GITHUB_CONTENT_LOG_TOKEN", "").strip()
    repo = os.getenv("GITHUB_CONTENT_LOG_REPO") or os.getenv("GITHUB_REPOSITORY", "")
    branch = os.getenv("GITHUB_CONTENT_LOG_BRANCH", "main").strip()
    path = os.getenv("GITHUB_CONTENT_LOG_PATH", "data/post_history.json").strip()
    if not token or not repo or not branch or not path:
        return {}

    api_url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.raw",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        response = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=(5, 10))
        response.raise_for_status()
        history = _github_history_from_response(response)
    except Exception as exc:
        _log_to_file(f"SCHEDULED_CONTENT_HISTORY_FETCH_SKIP error={_safe_log_error(exc)}")
        return {}
    return history


def _stories_from_content_history(history: dict, cutoff: datetime) -> list[dict]:
    stories: list[dict] = []
    posts = history.get("posts") if isinstance(history.get("posts"), list) else []
    for post in posts:
        if not isinstance(post, dict) or str(post.get("status") or "") != "published":
            continue
        timestamp = _parse_published(str(post.get("recorded_at") or ""))
        if not timestamp or timestamp < cutoff:
            continue
        topic = str(post.get("topic") or "")
        if not topic:
            continue
        selected_source = post.get("selected_source") if isinstance(post.get("selected_source"), dict) else {}
        slides = post.get("slides") if isinstance(post.get("slides"), list) else []
        slide_titles = " ".join(_slide_title(str(slide)) for slide in slides[:3])
        caption = str(post.get("caption") or "")
        history_text = " ".join(
            part
            for part in (
                topic,
                str(selected_source.get("title") or ""),
                slide_titles,
                caption,
            )
            if part
        )
        stories.append(
            _story_history_record(
                topic=history_text or topic,
                timestamp=timestamp,
                fingerprint=str(post.get("fingerprint") or ""),
                source_url=str(selected_source.get("url") or ""),
                source_title=str(selected_source.get("title") or ""),
                source=str(selected_source.get("source") or ""),
                titles=[_slide_title(str(slide)) for slide in slides[:3]],
            )
        )
    return stories


def _story_history_record(
    *,
    topic: str,
    timestamp: datetime,
    fingerprint: str = "",
    source_url: str = "",
    source_title: str = "",
    source: str = "",
    titles: list[str] | None = None,
) -> dict:
    source_text = " ".join(part for part in (source_title, source) if part)
    story_text = " ".join(part for part in (topic, source_text) if part)
    return {
        "topic": topic,
        "source_url": source_url,
        "source_url_key": _canonical_article_url(source_url),
        "source_title": source_title,
        "source": source,
        "titles": [str(title).strip() for title in (titles or []) if str(title).strip()],
        "fingerprint": fingerprint or _story_fingerprint(story_text),
        "terms": _story_terms(story_text),
        "entities": _story_entities(story_text),
        "timestamp": timestamp.isoformat(),
    }


def _dedupe_story_history(stories: list[dict]) -> list[dict]:
    deduped: list[dict] = []
    seen: set[str] = set()
    for story in stories:
        url_key = str(story.get("source_url_key") or "")
        fingerprint = str(story.get("fingerprint") or "")
        topic_key = _normalize_text(str(story.get("topic") or ""))[:160]
        key = url_key or fingerprint or topic_key
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(story)
    return deduped


def _read_content_history_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _github_history_from_response(response: requests.Response) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = json.loads(response.text)
    if isinstance(data, dict) and isinstance(data.get("posts"), list):
        return data
    if isinstance(data, dict) and isinstance(data.get("content"), str):
        raw_content = base64.b64decode(str(data.get("content")).encode("ascii"), validate=False)
        decoded = json.loads(raw_content.decode("utf-8"))
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _canonical_article_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    if not host or not path:
        return ""
    return f"{host}{path}".lower()


def _recent_instagram_captions(days: int) -> list[dict]:
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not user_id:
        return []

    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/{user_id}/media",
            params={
                "fields": "id,caption,timestamp",
                "limit": 40,
                "access_token": token,
            },
            timeout=(5, 20),
        )
        response.raise_for_status()
        media = response.json().get("data", [])
    except Exception as exc:
        _log_to_file(f"SCHEDULED_INSTAGRAM_HISTORY_SKIP error={_safe_log_error(exc)}")
        return []

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stories: list[dict] = []
    for item in media:
        timestamp = _parse_published(str(item.get("timestamp", "")))
        caption = str(item.get("caption", "")).strip()
        if not timestamp or timestamp < cutoff or not caption:
            continue
        stories.append(
            {
                "topic": _caption_topic(caption, item.get("id")),
                "caption": caption,
                "terms": _story_terms(caption),
                "entities": _story_entities(caption),
                "timestamp": timestamp.isoformat(),
            }
        )
    return stories


def _caption_topic(caption: str, media_id: object) -> str:
    first_line = next((line.strip() for line in caption.splitlines() if line.strip()), "")
    if first_line:
        return first_line[:140].rstrip()
    if media_id:
        return f"Instagram media {media_id}"
    return ""


def _instagram_publish_preflight(publish: bool) -> str:
    if not publish:
        return ""
    if os.getenv("IG_PUBLISH_MODE", "graph").strip().lower() != "graph":
        return ""

    try:
        from tools.instagram_graph import check_graph_credentials

        status = check_graph_credentials()
    except Exception as exc:
        return f"Instagram Graph preflight failed: {_safe_log_error(exc)}"

    if status.get("ok"):
        username = status.get("username") or status.get("id") or "configured Instagram account"
        _log_to_file(f"SCHEDULED_INSTAGRAM_PREFLIGHT_OK account={username}")
        return ""
    return str(status.get("error") or "Instagram Graph preflight failed")


def _safe_log_error(exc: object) -> str:
    text = str(exc)
    text = re.sub(r"(access_token=)[^&\s]+", r"\1<redacted>", text)
    text = re.sub(r"('access_token':\s*')[^']+", r"\1<redacted>", text)
    text = re.sub(r'("access_token":\s*")[^"]+', r'\1<redacted>', text)
    return text


def _matching_published_story(title: str, published_stories: list[dict], article_url: str | None = None) -> dict | None:
    article_url_key = _canonical_article_url(str(article_url or ""))
    if article_url_key:
        for story in published_stories:
            if article_url_key == story.get("source_url_key"):
                return story

    candidate_terms = _story_terms(title)
    if not candidate_terms:
        return None
    candidate_fingerprint = _story_fingerprint(title)

    for story in published_stories:
        if candidate_fingerprint == story.get("fingerprint"):
            return story
        existing_terms = set(story.get("terms") or [])
        union = candidate_terms | existing_terms
        overlap = candidate_terms & existing_terms
        similarity = len(overlap) / len(union) if union else 0
        if similarity >= 0.45 or (len(overlap) >= 3 and len(overlap) / len(candidate_terms) >= 0.6):
            return story
        entity_overlap = _entity_overlap(title, story.get("topic", ""))
        if _same_entity_story(entity_overlap, overlap):
            return story
    return None


def _matching_instagram_caption(title: str, instagram_stories: list[dict]) -> dict | None:
    title_entities = _story_entities(title)
    title_numbers = set(re.findall(r"\b\d+(?:[.,]\d+)?\b", title))
    title_terms = _story_terms(title)

    for story in instagram_stories:
        caption = _normalize_text(story.get("caption", ""))
        entity_matches = {entity for entity in title_entities if entity and entity in caption}
        number_matches = {number for number in title_numbers if number in caption}
        keyword_matches = title_terms & set(story.get("terms") or _story_terms(caption))

        if len(entity_matches) >= 2:
            return story
        if entity_matches and number_matches:
            return story
        if len(keyword_matches) >= 4:
            return story
        entity_overlap = title_entities & set(story.get("entities") or _story_entities(story.get("caption", "")))
        if _same_entity_story(entity_overlap, keyword_matches):
            return story
    return None


def _same_day_story_history(stories: list[dict]) -> list[dict]:
    local_tz = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    today = datetime.now(local_tz).date()
    same_day: list[dict] = []
    for story in stories:
        timestamp = _parse_published(str(story.get("timestamp") or ""))
        if not timestamp or timestamp.astimezone(local_tz).date() != today:
            continue
        same_day.append(story)
    return same_day


def _matching_same_day_theme(candidate: dict, same_day_stories: list[dict]) -> dict | None:
    if not same_day_stories:
        return None

    candidate_url_key = _canonical_article_url(str(candidate.get("url") or ""))
    if candidate_url_key:
        for story in same_day_stories:
            if candidate_url_key == story.get("source_url_key"):
                return {**story, "match_reason": "same_source_url"}

    candidate_text = " ".join(
        str(candidate.get(key) or "")
        for key in ("title", "snippet", "description")
    )
    candidate_terms = _story_terms(candidate_text)
    candidate_entities = _story_entities(candidate_text)
    candidate_fingerprint = _story_fingerprint(candidate_text)
    candidate_signature = _story_signature_terms(candidate_text)
    if not candidate_terms and not candidate_entities:
        return None

    for story in same_day_stories:
        existing_text = " ".join(
            str(story.get(key) or "")
            for key in ("topic", "caption", "source_title")
        )
        existing_terms = set(story.get("terms") or _story_terms(existing_text))
        existing_entities = set(story.get("entities") or _story_entities(existing_text))
        existing_signature = _story_signature_terms(existing_text)
        if candidate_fingerprint and candidate_fingerprint == story.get("fingerprint"):
            return {**story, "match_reason": "same_fingerprint"}

        term_overlap = candidate_terms & existing_terms
        entity_overlap = candidate_entities & existing_entities
        signature_overlap = candidate_signature & existing_signature
        union = candidate_terms | existing_terms
        jaccard = len(term_overlap) / len(union) if union else 0.0
        coverage = len(term_overlap) / max(1, min(len(candidate_terms), len(existing_terms)))

        if len(entity_overlap) >= 2 and (signature_overlap or len(term_overlap) >= 2):
            return {
                **story,
                "match_reason": (
                    f"entity_overlap:{','.join(sorted(entity_overlap)[:4])};"
                    f"signature={','.join(sorted(signature_overlap)[:4]) or 'terms'}"
                ),
            }
        if entity_overlap and signature_overlap:
            return {
                **story,
                "match_reason": (
                    f"entity_theme:{','.join(sorted(entity_overlap)[:3])};"
                    f"signature={','.join(sorted(signature_overlap)[:4])}"
                ),
            }
        if entity_overlap and len(term_overlap) >= 4 and jaccard >= 0.20:
            return {
                **story,
                "match_reason": (
                    f"entity_term_similarity:{','.join(sorted(entity_overlap)[:3])};"
                    f"jaccard={jaccard:.2f};terms={','.join(sorted(term_overlap)[:5])}"
                ),
            }
        if len(term_overlap) >= 5 and (jaccard >= 0.28 or coverage >= 0.45):
            return {
                **story,
                "match_reason": (
                    f"term_similarity:jaccard={jaccard:.2f};coverage={coverage:.2f};"
                    f"terms={','.join(sorted(term_overlap)[:5])}"
                ),
            }
    return None


def _story_signature_terms(text: str) -> set[str]:
    normalized = _normalize_text(text)
    groups = {
        "listing_market": {
            "listing",
            "listed",
            "nasdaq",
            "inclusion",
            "ipo",
            "quotazione",
            "debutto",
            "mercato",
            "borsa",
        },
        "trading_liquidity": {
            "trading",
            "shares",
            "stock",
            "stocks",
            "scambi",
            "azioni",
            "liquidita",
            "liquidità",
            "volumi",
        },
        "bank_results": {
            "bank",
            "banks",
            "earnings",
            "results",
            "quarterly",
            "banche",
            "banca",
            "risultati",
            "trimestrali",
            "utili",
        },
        "manager_hiring": {
            "hire",
            "hiring",
            "appoints",
            "appointed",
            "names",
            "manager",
            "executive",
            "ceo",
            "cfo",
            "assume",
            "assunzione",
            "nomina",
            "manager",
            "dirigente",
            "amministratore",
        },
        "lease_contract": {
            "lease",
            "contract",
            "deal",
            "agreement",
            "campus",
            "contratto",
            "accordo",
            "locazione",
            "infrastruttura",
            "infrastrutture",
        },
        "chip_supply": {
            "chip",
            "chips",
            "nvidia",
            "gpu",
            "server",
            "semiconductor",
            "semiconduttori",
            "fornitura",
            "supply",
        },
        "rates_policy": {
            "fed",
            "ecb",
            "bce",
            "minutes",
            "rates",
            "yield",
            "yields",
            "tassi",
            "rendimenti",
            "verbali",
            "inflazione",
        },
    }
    tokens = set(normalized.split())
    signature: set[str] = set()
    for label, aliases in groups.items():
        if any(alias in tokens for alias in aliases):
            signature.add(label)
    for number in re.findall(r"\b\d+(?:[.,]\d+)?\b", normalized):
        signature.add(f"number:{number.replace(',', '.')}")
    return signature


def _entity_overlap(candidate_text: str, existing_text: str) -> set[str]:
    return _story_entities(candidate_text) & _story_entities(existing_text)


def _same_entity_story(entity_overlap: set[str], term_overlap: set[str]) -> bool:
    if not entity_overlap:
        return False
    has_specific_phrase = any(" " in entity for entity in entity_overlap)
    if has_specific_phrase and len(term_overlap) >= 1:
        return True
    if len(entity_overlap) >= 2 and len(term_overlap) >= 1:
        return True
    return len(entity_overlap) >= 1 and len(term_overlap) >= 2


def _story_terms(title: str) -> set[str]:
    publisher = title.rsplit(" - ", 1)[1] if " - " in title else ""
    ignored = STOPWORDS | set(_normalize_text(publisher).split()) | {
        "finanza",
        "notizia",
        "giorno",
        "intelligenza",
        "artificiale",
        "exclusive",
    }
    return {
        word
        for word in _normalize_text(title).split()
        if len(word) > 3 and word not in ignored
    }


def _story_entities(text: str) -> set[str]:
    """Extract distinctive people/company names for semantic dedupe."""
    title = text.split("\n", 1)[0]
    if " - " in title:
        title = title.rsplit(" - ", 1)[0]

    entities: set[str] = set()
    for match in re.finditer(r"\b[A-Z][A-Za-z0-9&.-]{2,}(?:\s+[A-Z][A-Za-z0-9&.-]{2,}){0,3}\b", title):
        phrase = match.group(0).strip()
        normalized_phrase = _normalize_text(phrase)
        words = [word for word in normalized_phrase.split() if word not in ENTITY_STOPWORDS]
        if not words:
            continue
        if len(words) >= 2:
            entities.add(" ".join(words))
        for word in words:
            if len(word) >= 5:
                entities.add(word)
    return entities


def _story_fingerprint(title: str) -> str:
    import hashlib

    normalized = "|".join(sorted(_story_terms(title)))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]


def _publisher_name(article: dict) -> str:
    title = article.get("title", "")
    if " - " in title:
        suffix = title.rsplit(" - ", 1)[1].strip()
        if suffix:
            return suffix
    return article.get("source", "unknown")


def _source_authority(article: dict) -> int:
    publisher = _publisher_name(article).lower().replace("-", " ").replace(".", " ")
    for name, score in SOURCE_AUTHORITY.items():
        if name in publisher:
            return score
    return 12


def _is_premium_source(article: dict) -> bool:
    publisher = _publisher_name(article).lower().replace("-", " ").replace(".", " ")
    return any(name in publisher for name in PREMIUM_SOURCE_NAMES)


def _unsupported_source_penalty(article: dict, articles: list[dict]) -> int:
    """Penalize unknown publishers unless a stronger outlet corroborates the same story."""
    if _source_authority(article) > 12:
        return 0

    candidate_terms = set(_title_keywords(article.get("title", "")))
    for other in articles:
        if other is article or _source_authority(other) < 24:
            continue
        other_terms = set(_title_keywords(other.get("title", "")))
        if len(candidate_terms & other_terms) >= 2:
            return 0
    return 34


def _topic_relevance(kind: ScheduledKind, article: dict) -> int:
    text = f"{article.get('title', '')} {article.get('snippet', '')}".lower()
    normalized = "".join(ch.lower() if ch.isalnum() else " " for ch in text)
    tokens = set(normalized.split())
    score = 0
    for keyword in KIND_KEYWORDS[kind]:
        if " " in keyword:
            phrase = " ".join(keyword.split())
            if phrase in normalized:
                score += 1
        elif keyword in tokens:
            score += 1
    if kind == "ai":
        strong_markers = {
            "ai",
            "openai",
            "anthropic",
            "chatgpt",
            "nvidia",
            "deepmind",
            "llm",
            "artificial intelligence",
            "machine learning",
            "data center",
            "robotics",
            "cybersecurity",
        }
        has_strong_marker = any(
            marker in tokens if " " not in marker else marker in normalized
            for marker in strong_markers
        )
        if not has_strong_marker:
            return 0
    return score


def _event_importance_score(kind: ScheduledKind, article: dict) -> int:
    text = f"{article.get('title', '')} {article.get('snippet', '')}".lower()
    if kind == "finance":
        weights = {
            "fed": 30,
            "bce": 24,
            "tassi": 26,
            "inflazione": 22,
            "pil": 18,
            "occupazione": 18,
            "trimestrale": 16,
            "utili": 16,
            "bitcoin": 18,
            "etf": 16,
            "petrolio": 14,
            "dazi": 14,
            "tariffs": 14,
            "earnings": 18,
            "ipo": 20,
            "merger": 18,
            "acquisition": 18,
            "private equity": 20,
            "deal": 14,
        }
    else:
        weights = {
            "openai": 28,
            "nvidia": 26,
            "anthropic": 24,
            "google": 20,
            "deepmind": 22,
            "microsoft": 18,
            "chip": 20,
            "modello": 16,
            "llm": 18,
            "data center": 18,
            "investimento": 18,
            "funding": 18,
            "valuation": 18,
            "ipo": 20,
            "startup": 14,
            "acquisition": 16,
            "sam altman": 18,
            "chatgpt": 18,
            "accordo": 14,
            "regol": 14,
        }
    return min(sum(weight for keyword, weight in weights.items() if keyword in text), 42)


def _generic_market_penalty(kind: ScheduledKind, article: dict) -> int:
    if kind != "finance":
        return 0
    title = article.get("title", "").lower()
    generic_market = (
        title.startswith("borsa:")
        or "europa in ordine sparso" in title
        or "milano piatta" in title
        or "finale fiacco" in title
    )
    has_real_event = any(word in title for word in ["fed", "bce", "tassi", "inflazione", "pil", "bitcoin", "dazi"])
    return 22 if generic_market and not has_real_event else 0


def _recency_score(article: dict, now: datetime) -> int:
    published = _parse_published(article.get("published", ""))
    if not published:
        return 4
    age = now - published
    if age < timedelta(hours=8):
        return 18
    if age < timedelta(hours=24):
        return 14
    if age < timedelta(hours=48):
        return 8
    return 0


def _is_recent_article(article: dict, max_age_hours: int = 48) -> bool:
    published = _parse_published(article.get("published", ""))
    if not published:
        return False
    age = datetime.now(timezone.utc) - published
    return timedelta(0) <= age <= timedelta(hours=max_age_hours)


def _parse_published(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def _is_generic_title(title: str) -> bool:
    normalized = title.lower()
    generic_phrases = [
        "le ultime notizie",
        "news in tempo reale",
        "notizie di oggi",
        "diretta",
        "live",
        "cronaca",
    ]
    return any(phrase in normalized for phrase in generic_phrases)


def run_scheduled_post(
    kind: ScheduledKind | None = None,
    slot: ScheduledSlot | None = None,
    publish: bool = True,
    groq_api_key: str = "",
) -> dict:
    """Generate and publish one scheduled Instagram carousel."""
    from tools.publishing_policy import carousels_enabled
    if publish and not carousels_enabled():
        return {"ok": True, "skipped": True, "published": False, "slot": slot,
                "skip_reason": "carousel_publishing_paused", "return_code": 0}
    started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if slot == "catch_up":
        slot = _next_due_slot()
        if not slot:
            _log_to_file("SCHEDULED_CATCH_UP_IDLE reason=no_due_unpublished_slot")
            return {
                "ok": True,
                "kind": kind,
                "slot": "catch_up",
                "skipped": True,
                "skip_reason": "no_due_unpublished_slot",
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "return_code": 0,
            }
        _log_to_file(f"SCHEDULED_CATCH_UP_SELECTED slot={slot}")

    slot_config = SLOT_CONFIG.get(slot) if slot else None
    if slot_config:
        kind = slot_config["kind"]  # type: ignore[assignment]
    if kind not in TOPIC_QUERIES:
        raise ValueError(f"Unsupported scheduled post kind: {kind}")

    existing_run = _published_slot_today(slot) if publish and slot and slot != "schedule_announcement" else ""
    if existing_run:
        message = f"Slot {slot} was already published today; duplicate run skipped."
        _log_to_file(f"SCHEDULED_SLOT_DUPLICATE_SKIP slot={slot} output_dir={existing_run}")
        _notify(message)
        return {
            "ok": True,
            "kind": kind,
            "slot": slot,
            "skipped": True,
            "skip_reason": "slot_already_published_today",
            "output_dir": existing_run,
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "return_code": 0,
        }

    preflight_error = _instagram_publish_preflight(publish)
    if preflight_error:
        _log_to_file(f"SCHEDULED_INSTAGRAM_PREFLIGHT_FAIL reason={preflight_error}")
        _notify(f"Post schedulato non avviato:\n{preflight_error}")
        return {
            "ok": False,
            "kind": kind,
            "slot": slot,
            "skip_reason": "instagram_preflight_failed",
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "return_code": 1,
            "error": preflight_error,
        }

    if slot == "schedule_announcement":
        slot_label = slot_config.get("label") if slot_config else "Schedule Announcement"
        topic = "Cronisphere editorial schedule"
        _log_to_file(f"--- SCHEDULED {str(slot_label).upper()} RUN START: {topic} ---")
        _notify(f"Avvio <b>{slot_label}</b>:\n{topic}")

        env = os.environ.copy()
        env.setdefault("IG_PUBLISH_MODE", "graph")
        env["CRONISPHERE_SCHEDULED_SLOT"] = slot
        env["CRONISPHERE_EDITORIAL_FORMAT"] = slot_config.get("editorial_format", "schedule_announcement") if slot_config else "schedule_announcement"
        env["CRONISPHERE_VISUAL_STYLE"] = slot_config.get("visual_style", "news_cut") if slot_config else "news_cut"
        env["CRONISPHERE_MARKET_TAPE"] = slot_config.get("market_tape", "false") if slot_config else "false"

        _log_to_file("SCHEDULED_GENERATE_START deterministic_schedule=true")
        output_dir = str(build_schedule_post().resolve())
        _log_to_file(f"SCHEDULED_GENERATE_DONE return_code=0 output_dir={output_dir}")
        if not publish:
            result = {
                "ok": True,
                "kind": kind,
                "slot": slot,
                "topic": topic,
                "source_articles": [],
                "output_dir": output_dir,
                "preview_only": True,
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "return_code": 0,
            }
            return result

        publish_cmd = [sys.executable, "-u", "main.py", "REPOST", "--publish-dir", output_dir, "--headless"]
        _log_to_file("SCHEDULED_PUBLISH_START")
        publish_result = _run_command(publish_cmd, env)
        return_code = publish_result["return_code"]
        _log_to_file(f"SCHEDULED_PUBLISH_DONE return_code={return_code}")
        result = {
            "ok": return_code == 0,
            "kind": kind,
            "slot": slot,
            "topic": topic,
            "source_articles": [],
            "output_dir": output_dir,
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "return_code": return_code,
        }
        if return_code == 0:
            _log_to_file(f"SCHEDULED_PUBLISH_OK slot={slot} output_dir={output_dir}")
        else:
            result["error"] = _summarize_failure(publish_result["log_lines"])
            _notify(f"Errore pubblicazione post palinsesto:\n{result['error']}")
        return result

    editorial_memory_context = ""
    if slot == "daily_editorial":
        try:
            topic, source_articles, story_fingerprint, editorial_memory_context = build_daily_editorial_source_articles()
            selection_trace = {
                "kind": kind,
                "query": "editorial_memory",
                "candidate_count": len(source_articles),
                "selected": {
                    "source": "Cronisphere Memory",
                    "title": topic,
                    "reasons": {"memory_posts": len(source_articles)},
                },
                "related_articles": source_articles,
                "rejected": [],
                "dedupe_history": {},
            }
        except RuntimeError as exc:
            result = {
                "ok": True,
                "kind": kind,
                "slot": slot,
                "skipped": True,
                "skip_reason": "daily_editorial_memory_empty",
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "return_code": 0,
                "error": str(exc),
            }
            _log_to_file(f"SCHEDULED_DAILY_EDITORIAL_SKIP reason={exc}")
            _notify(f"Editoriale serale saltato:\n{exc}")
            return result
    else:
        query_override = slot_config.get("query") if slot_config else None
        topic, source_articles, story_fingerprint, selection_trace = choose_daily_topic(kind, query_override=query_override)
    slot_label = slot_config.get("label") if slot_config else kind
    _log_to_file(f"--- SCHEDULED {str(slot_label).upper()} RUN START: {topic} ---")
    _notify(f"Avvio <b>{slot_label}</b>:\n{topic}")

    env = os.environ.copy()
    # The authenticated Actions job supplies its existing repository secret.
    # Scope it to this child process; never persist it or mutate server globals.
    if groq_api_key:
        env["GROQ_API_KEY"] = groq_api_key
    env.setdefault("IMAGE_MODE", "search")
    env.setdefault("IMAGE_PROVIDER", "api")
    env.setdefault("IG_PUBLISH_MODE", "graph")
    env["CRONISPHERE_SOURCE_ARTICLES_JSON"] = json.dumps(source_articles, ensure_ascii=False)
    env["CRONISPHERE_SELECTION_TRACE_JSON"] = json.dumps(selection_trace, ensure_ascii=False)
    env["CRONISPHERE_STORY_FINGERPRINT"] = story_fingerprint
    env["CRONISPHERE_SCHEDULED_SLOT"] = slot or "adhoc"
    recent_titles = _recent_deck_titles(days=1)
    if recent_titles:
        env["CRONISPHERE_RECENT_TITLES_JSON"] = json.dumps(recent_titles, ensure_ascii=False)
    if editorial_memory_context:
        env["CRONISPHERE_EDITORIAL_MEMORY_JSON"] = editorial_memory_context
    if slot_config:
        env["CRONISPHERE_EDITORIAL_FORMAT"] = slot_config["editorial_format"]
        env["CRONISPHERE_VISUAL_STYLE"] = slot_config["visual_style"]
        if "cover_treatment" in slot_config:
            env["CRONISPHERE_COVER_TREATMENT"] = slot_config["cover_treatment"]
        if "market_tape" in slot_config:
            env["CRONISPHERE_MARKET_TAPE"] = slot_config["market_tape"]

    generate_cmd = [sys.executable, "-u", "main.py", topic, "--headless", "--OR", "--no-post"]
    max_generate_attempts = max(1, int(os.getenv("SCHEDULED_GENERATE_MAX_ATTEMPTS", "2")))
    output_dir = ""
    quality_error = ""
    generate_result: dict = {"return_code": 1, "output_dir": "", "log_lines": []}
    for attempt in range(1, max_generate_attempts + 1):
        if attempt > 1 and quality_error:
            env["CRONISPHERE_RETRY_REASON"] = quality_error
        elif attempt == 1:
            env.pop("CRONISPHERE_RETRY_REASON", None)

        _log_to_file(f"SCHEDULED_GENERATE_START publish={str(publish).lower()} attempt={attempt}/{max_generate_attempts}")
        generate_result = _run_command(generate_cmd, env)
        output_dir = generate_result["output_dir"]
        _log_to_file(
            "SCHEDULED_GENERATE_DONE "
            f"attempt={attempt}/{max_generate_attempts} "
            f"return_code={generate_result['return_code']} output_dir={output_dir}"
        )

        if generate_result["return_code"] != 0:
            error_summary = _summarize_failure(generate_result["log_lines"])
            if attempt < max_generate_attempts and _retryable_generation_error(error_summary):
                quality_error = error_summary
                _log_to_file(f"SCHEDULED_GENERATE_RETRY reason={error_summary}")
                time.sleep(15)
                continue
            result = {
                "ok": False,
                "kind": kind,
                "slot": slot,
                "topic": topic,
                "source_articles": source_articles,
                "output_dir": output_dir,
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "return_code": generate_result["return_code"],
                "error": error_summary,
            }
            _notify(f"Errore generazione post schedulato <b>{kind}</b>:\n{result['error']}")
            return result

        if slot == "daily_editorial":
            quality_error = _daily_editorial_quality_error(output_dir)
        else:
            quality_error = _scheduled_quality_error(output_dir, topic, source_articles)
        if not quality_error:
            break

        _log_to_file(
            f"SCHEDULED_QUALITY_FAIL attempt={attempt}/{max_generate_attempts} reason={quality_error}"
        )
        _record_quality_trace(
            output_dir,
            {
                "status": "failed",
                "attempt": attempt,
                "max_attempts": max_generate_attempts,
                "reason": quality_error,
            },
        )
        if attempt < max_generate_attempts and _retryable_quality_error(quality_error):
            _log_to_file(f"SCHEDULED_QUALITY_RETRY reason={quality_error}")
            time.sleep(10)
            continue

        result = {
            "ok": False,
            "kind": kind,
            "slot": slot,
            "topic": topic,
            "source_articles": source_articles,
            "output_dir": output_dir,
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "return_code": 1,
            "error": quality_error,
        }
        _notify(f"Post schedulato <b>{kind}</b> NON pubblicato:\n{quality_error}")
        return result

    _log_to_file("SCHEDULED_QUALITY_PASS")
    _record_quality_trace(
        output_dir,
        {
            "status": "passed",
            "attempts": attempt,
            "max_attempts": max_generate_attempts,
        },
    )
    if not publish:
        result = {
            "ok": True,
            "kind": kind,
            "slot": slot,
            "topic": topic,
            "source_articles": source_articles,
            "output_dir": output_dir,
            "preview_only": True,
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "return_code": 0,
        }
        _record_content_history_safe(output_dir, status="dry_run_ready", result=result)
        return result

    publish_cmd = [sys.executable, "-u", "main.py", "REPOST", "--publish-dir", output_dir, "--headless"]
    _log_to_file("SCHEDULED_PUBLISH_START")
    publish_result = _run_command(publish_cmd, env)
    return_code = publish_result["return_code"]
    _log_to_file(f"SCHEDULED_PUBLISH_DONE return_code={return_code}")
    result = {
        "ok": return_code == 0,
        "kind": kind,
        "slot": slot,
        "topic": topic,
        "source_articles": source_articles,
        "output_dir": output_dir,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "return_code": return_code,
    }

    if return_code == 0:
        if slot == "daily_editorial":
            record_editorial_result(output_dir, published=True)
        _record_content_history_safe(output_dir, status="published", result=result)
        _log_to_file(f"SCHEDULED_PUBLISH_OK slot={slot} output_dir={output_dir}")
    else:
        result["error"] = _summarize_failure(publish_result["log_lines"])
        _notify(f"Errore pubblicazione post schedulato <b>{kind}</b>:\n{result['error']}")

    return result


def _published_slot_today(slot: ScheduledSlot | None) -> str:
    if not slot or slot == "catch_up":
        return ""
    output_base = Path("output")
    local_tz = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    today = datetime.now(local_tz).date()
    if output_base.exists():
        for output_dir in sorted(output_base.iterdir(), reverse=True):
            if not output_dir.is_dir():
                continue
            manifest = read_run_manifest(output_dir)
            if not manifest.get("posted") and manifest.get("publish_status") != "published":
                continue
            if manifest.get("scheduled_slot") != slot:
                continue

            timestamp = manifest.get("published_at") or manifest.get("updated_at")
            published_at = _parse_published(str(timestamp or ""))
            if published_at and _slot_editorial_date(published_at, slot, local_tz) == today:
                return str(output_dir.resolve())

    for history in (
        _read_content_history_file(Path("data/post_history.json")),
        _github_content_history(),
    ):
        posts = history.get("posts") if isinstance(history.get("posts"), list) else []
        for post in reversed(posts):
            if not isinstance(post, dict):
                continue
            if post.get("status") != "published" or post.get("slot") != slot:
                continue
            timestamp = _parse_published(str(post.get("recorded_at") or ""))
            if timestamp and _slot_editorial_date(timestamp, slot, local_tz) == today:
                return f"history:{post.get('id') or slot}"
    return ""


def _slot_editorial_date(timestamp: datetime, slot: ScheduledSlot, local_tz: ZoneInfo):
    local_timestamp = timestamp.astimezone(local_tz)
    if slot in {"night_dossier", "daily_editorial"} and local_timestamp.hour < 7:
        return local_timestamp.date() - timedelta(days=1)
    return local_timestamp.date()


def _next_due_slot(now: datetime | None = None) -> ScheduledSlot | None:
    local_tz = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    local_now = now.astimezone(local_tz) if now else datetime.now(local_tz)
    for slot, (hour, minute) in SCHEDULED_SLOT_TIMES:
        due_at = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if local_now >= due_at and not _published_slot_today(slot):
            return slot
    return None


def _record_quality_trace(output_dir: str, quality: dict) -> None:
    if not output_dir:
        return
    try:
        trace = read_decision_trace(output_dir)
        if not trace:
            return
        existing_quality = trace.get("quality") if isinstance(trace.get("quality"), dict) else {}
        trace["quality"] = {**existing_quality, **quality}
        write_decision_trace(output_dir, trace)
    except Exception as exc:
        _log_to_file(f"SCHEDULED_TRACE_UPDATE_SKIP error={_safe_log_error(exc)}")


def _record_content_history_safe(output_dir: str, *, status: str, result: dict) -> None:
    try:
        record_content_history(output_dir, status=status, result=result)
        _log_to_file(f"SCHEDULED_CONTENT_HISTORY_RECORDED status={status} output_dir={output_dir}")
    except Exception as exc:
        _log_to_file(f"SCHEDULED_CONTENT_HISTORY_SKIP error={_safe_log_error(exc)}")


def _run_command(cmd: list[str], env: dict[str, str]) -> dict:
    output_dir = ""
    started_at = time.time()
    _log_to_file(f"SCHEDULED_COMMAND {' '.join(cmd)}")
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    log_lines: list[str] = []

    assert process.stdout is not None
    for line in process.stdout:
        clean_line = line.strip()
        log_lines.append(clean_line)
        del log_lines[:-100]
        _log_to_file(clean_line)
        maybe_output = _extract_output_dir(clean_line)
        if maybe_output:
            output_dir = maybe_output

    return_code = process.wait()
    if not output_dir:
        output_dir = _latest_output_dir_since(started_at)
    return {"return_code": return_code, "output_dir": output_dir, "log_lines": log_lines}


def _retryable_generation_error(error: str) -> bool:
    normalized = error.lower()
    retryable_markers = (
        "429",
        "timeout",
        "timed out",
        "temporarily",
        "rate limit",
        "connection",
        "openrouter",
        "non disponibile",
        "service unavailable",
        "reader explainer blocked before rendering",
    )
    return any(marker in normalized for marker in retryable_markers)


def _retryable_quality_error(error: str) -> bool:
    normalized = error.lower()
    retryable_markers = (
        "contenuto troppo corto",
        "deck cover troppo corto",
        "titolo troppo povero",
        "senza struttura titolo",
        "senza frase completa",
        "caption troppo corta",
        "non ancorate alla news",
        "not anchored to the selected news story",
        "caption too short",
        "generic/fallback output detected",
        "titolo fuori range",
        "output generico",
        "fallback rilevato",
        "brand scritto",
        "title already used today",
        "title too similar to a post from today",
    )
    non_retryable_markers = (
        "nessuna fonte reale",
        "anni passati presentati",
        "memoria editoriale insufficiente",
        "no real source",
        "past years presented as current",
    )
    return any(marker in normalized for marker in retryable_markers) and not any(
        marker in normalized for marker in non_retryable_markers
    )


def _title_keywords(title: str) -> list[str]:
    normalized = "".join(ch.lower() if ch.isalnum() else " " for ch in title)
    return [
        word
        for word in normalized.split()
        if len(word) > 3 and word not in STOPWORDS and not word.isdigit()
    ][:8]


def _extract_output_dir(log_line: str) -> str:
    marker = "Output:"
    if marker not in log_line:
        return ""
    candidate = log_line.split(marker, 1)[1].strip()
    if candidate and Path(candidate).exists():
        return str(Path(candidate).resolve())
    return candidate


def _latest_output_dir_since(started_at: float) -> str:
    output_base = Path("output")
    if not output_base.exists():
        return ""
    candidates = [
        path
        for path in output_base.iterdir()
        if path.is_dir() and path.stat().st_mtime >= started_at and (path / "caption.txt").exists()
    ]
    if not candidates:
        return ""
    return str(max(candidates, key=lambda path: path.stat().st_mtime).resolve())


def _scheduled_quality_error(output_dir: str, topic: str, source_articles: list[dict]) -> str:
    if not source_articles:
        return "nessuna fonte reale selezionata."

    output_path = Path(output_dir)
    caption_path = output_path / "caption.txt"
    if not output_dir or not output_path.exists() or not caption_path.exists():
        return "preview generata senza caption/output verificabile."

    caption_text = caption_path.read_text(encoding="utf-8")
    content_path = output_path / "content.json"
    generated_text = caption_text
    content: dict = {}
    if content_path.exists():
        try:
            content = json.loads(content_path.read_text(encoding="utf-8"))
            generated_text = "\n".join(
                [
                    *(str(slide) for slide in content.get("slides", [])),
                    str(content.get("caption", "")),
                    " ".join(str(tag) for tag in content.get("hashtags", [])),
                ]
            )
        except (OSError, json.JSONDecodeError):
            generated_text = caption_text

    # Recheck saved copy before publication as well as at generation time.
    # Use the run manifest too, so a missing content format cannot bypass checks.
    manifest = read_run_manifest(output_dir)
    if "reader_explainer" in {content.get("editorial_format"), manifest.get("editorial_format")}:
        from tools.reader_explainer import validate_explainer
        try:
            validate_explainer(content, source_articles, title_rules_for(
                str(manifest.get("scheduled_slot") or "ai_lunch"), "reader_explainer",
                str(content.get("visual_style") or "studio_magazine")))
        except ValueError as exc:
            return str(exc)

    normalized = generated_text.lower()
    forbidden = [
        "cronisphere analizza finanza, crypto e ai",
        "analisi in elaborazione",
        "cosa sta cambiando davvero",
        "la complessità richiede tempo",
        "punto di vista editoriale in arrivo",
    ]
    for phrase in forbidden:
        if phrase in normalized:
            return f"generic/fallback output detected: '{phrase}'."
    language_error = _english_language_quality_error(generated_text)
    if language_error:
        return language_error

    if "cronosphere" in normalized:
        return "brand written as Cronosphere instead of Cronisphere."

    visual_style = str(content.get("visual_style") or "")
    trace = read_decision_trace(output_dir)
    if visual_style in {"hipster_tabloid", "hipster_field_report", "news_cut", "dossier", "signal", "clean_editorial", "studio_magazine"}:
        images_trace = trace.get("images") if isinstance(trace.get("images"), dict) else {}
        background_count = int(images_trace.get("background_count") or 0)
        image_mode = str(images_trace.get("mode") or "").lower()
        if image_mode == "search" and background_count < 1:
            return "no real image found: avoiding publication of graphic placeholders."

    if visual_style in {"hipster_tabloid", "hipster_field_report", "news_cut", "dossier", "signal", "clean_editorial", "studio_magazine"}:
        slide_error = _hipster_slide_quality_error(
            content.get("slides", []),
            relaxed_cover=visual_style in {"clean_editorial", "studio_magazine"},
            relaxed_terminal_punctuation=visual_style in {"clean_editorial", "studio_magazine"},
            min_body_words=CLEAN_EDITORIAL_MIN_BODY_WORDS if visual_style in {"clean_editorial", "studio_magazine"} else 45,
        )
        if slide_error:
            return slide_error
        title_error = _slide_title_rules_error(content.get("slides", []), output_dir)
        if title_error:
            return title_error
        same_day_title_error = _same_day_deck_title_error(content.get("slides", []))
        if same_day_title_error:
            return same_day_title_error

    current_year = datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))).year
    historical_years = sorted(
        {
            int(year)
            for year in re.findall(r"\b(?:19|20)\d{2}\b", generated_text)
            if int(year) <= current_year - 2
        }
    )
    misrepresented_years = _misrepresented_stale_years(generated_text, current_year)
    if misrepresented_years:
        return (
            f"past years presented as current in copy {misrepresented_years}; "
            f"current year is {current_year}."
        )
    if historical_years:
        _log_to_file(
            "SCHEDULED_QUALITY_HISTORICAL_YEARS "
            f"allowed={historical_years} current_year={current_year}"
        )

    selected_title = source_articles[0].get("title", "")
    anchor_matches = _quality_anchor_matches(selected_title, generated_text)
    _log_to_file(f"SCHEDULED_QUALITY_ANCHORS matches={anchor_matches}")
    if not anchor_matches:
        return f"caption/slides are not anchored to the selected news story: {selected_title}"

    editorial_warnings = _editorial_os_quality_warnings(output_dir, generated_text)
    if editorial_warnings:
        _log_to_file("SCHEDULED_EDITORIAL_OS_WARNINGS " + " | ".join(editorial_warnings))
        _record_quality_trace(output_dir, {"editorial_os_warnings": editorial_warnings})

    if len(caption_text.strip()) < 120:
        return "caption too short for a scheduled post."

    return ""


def _editorial_os_quality_warnings(output_dir: str, generated_text: str) -> list[str]:
    trace = read_decision_trace(output_dir)
    dossier = {}
    if isinstance(trace.get("event_dossier"), dict):
        dossier = trace["event_dossier"]
    elif isinstance(trace.get("source_decision"), dict) and isinstance(
        trace["source_decision"].get("event_dossier"), dict
    ):
        dossier = trace["source_decision"]["event_dossier"]
    return automatic_editorial_checks(generated_text, dossier)


def _daily_editorial_quality_error(output_dir: str) -> str:
    output_path = Path(output_dir)
    caption_path = output_path / "caption.txt"
    content_path = output_path / "content.json"
    if not output_dir or not output_path.exists() or not caption_path.exists() or not content_path.exists():
        return "editorial generated without verifiable output."

    try:
        content = json.loads(content_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "editorial content.json is not readable."

    generated_text = "\n".join(
        [
            *(str(slide) for slide in content.get("slides", [])),
            str(content.get("caption", "")),
            " ".join(str(tag) for tag in content.get("hashtags", [])),
        ]
    )
    normalized = generated_text.lower()
    forbidden = [
        "cronisphere analizza finanza, crypto e ai",
        "analisi in elaborazione",
        "punto di vista editoriale in arrivo",
        "notizia 1",
        "notizia 2",
        "notizia 3",
    ]
    for phrase in forbidden:
        if phrase in normalized:
            return f"generic/fallback editorial detected: '{phrase}'."
    language_error = _english_language_quality_error(generated_text)
    if language_error:
        return language_error
    if "cronosphere" in normalized:
        return "brand written as Cronosphere instead of Cronisphere."

    slide_error = _hipster_slide_quality_error(
        content.get("slides", []),
        relaxed_cover=str(content.get("visual_style") or "") == "clean_editorial",
        relaxed_terminal_punctuation=str(content.get("visual_style") or "") == "clean_editorial",
        min_body_words=(
            CLEAN_EDITORIAL_MIN_BODY_WORDS
            if str(content.get("visual_style") or "") == "clean_editorial"
            else 45
        ),
    )
    if slide_error:
        return slide_error
    title_error = _slide_title_rules_error(content.get("slides", []), output_dir)
    if title_error:
        return title_error

    caption_text = caption_path.read_text(encoding="utf-8")
    if len(caption_text.strip()) < 180:
        return "editorial caption too short."

    current_year = datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))).year
    misrepresented_years = _misrepresented_stale_years(generated_text, current_year)
    if misrepresented_years:
        return (
            f"past years presented as current in copy {misrepresented_years}; "
            f"current year is {current_year}."
        )

    return ""


def _english_language_quality_error(text: str) -> str:
    normalized = _normalize_text(text)
    old_hashtags = {
        "finanzaitalia",
        "aiitalia",
        "cryptoitalia",
        "mercati",
        "economia",
        "analisifinanziaria",
        "investireoggi",
        "intelligenzaartificiale",
    }
    tokens = set(normalized.split())
    hashtag_hits = old_hashtags & tokens
    if hashtag_hits:
        return f"Italian-market hashtag leak: {sorted(hashtag_hits)}."

    italian_markers = {
        "anche",
        "cambia",
        "capitale",
        "cosa",
        "della",
        "delle",
        "degli",
        "dopo",
        "giornata",
        "mercato",
        "notizia",
        "perche",
        "potere",
        "quando",
        "rischio",
        "senza",
        "tecnologia",
    }
    hits = italian_markers & tokens
    if len(hits) >= 4:
        return f"Italian language leak in generated copy: {sorted(hits)}."
    return ""


def _hipster_slide_quality_error(
    slides: object,
    *,
    relaxed_cover: bool = False,
    relaxed_terminal_punctuation: bool = False,
    min_body_words: int = 45,
) -> str:
    if not isinstance(slides, list) or len(slides) not in {3, 4}:
        return "carousel hipster deve avere 3 slide editoriali e al massimo una Market Tape opzionale."

    editorial_slides = slides[:3]
    if len(slides) == 4 and not str(slides[3]).lower().startswith("market tape"):
        return "quarta slide ammessa solo come Market Tape."

    for index, raw_slide in enumerate(editorial_slides, 1):
        slide = re.sub(r"\s+", " ", str(raw_slide)).strip()
        if ":" not in slide or slide.find(":") > 90:
            return f"slide {index} senza struttura titolo: corpo."
        title, body = slide.split(":", 1)
        title_words = re.findall(r"\w+", title)
        body_words = re.findall(r"\w+", body)
        if len(title_words) < 2:
            return f"slide {index} titolo troppo povero."
        title_error = title_quality_error(title)
        if title_error:
            return f"slide {index} {title_error}"
        fragment_error = terminal_fragment_error(body, field=f"slide {index} contenuto")
        if fragment_error:
            return fragment_error
        if relaxed_cover and index == 1:
            if len(body_words) < 8:
                return f"slide {index} deck cover troppo corto."
            continue
        if len(body_words) < min_body_words:
            return f"slide {index} contenuto troppo corto."
        if len(body_words) > 115:
            return f"slide {index} contenuto troppo lungo per il layout hipster."
        if not relaxed_terminal_punctuation and not re.search(r"[.!?]\s*$", body.strip()):
            return f"slide {index} contenuto senza frase completa finale."

    return ""


def _slide_title_rules_error(slides: object, output_dir: str) -> str:
    if not isinstance(slides, list):
        return ""
    manifest = read_run_manifest(output_dir)
    slot = str(manifest.get("scheduled_slot") or "")
    editorial_format = str(manifest.get("editorial_format") or "")
    visual_style = str(manifest.get("visual_style") or "")
    rules = title_rules_for(slot, editorial_format, visual_style)
    for index, raw_slide in enumerate(slides[:3], 1):
        slide = re.sub(r"\s+", " ", str(raw_slide)).strip()
        if ":" not in slide:
            continue
        title = slide.split(":", 1)[0].strip()
        title_words = re.findall(r"\w+", title)
        char_count = len(title)
        quality_error = title_quality_error(title)
        if quality_error:
            return f"slide {index} {quality_error}"
        if visual_style in {"clean_editorial", "studio_magazine"} and len(title_words) >= 2:
            min_words = 2
            min_chars = 10
        else:
            min_words = rules["min_words"]
            min_chars = rules["min_chars"]
        if len(title_words) < min_words or len(title_words) > rules["max_words"]:
            return (
                f"slide {index} titolo fuori range parole "
                f"({len(title_words)}; atteso {min_words}-{rules['max_words']})."
            )
        if char_count < min_chars or char_count > rules["max_chars"]:
            return (
                f"slide {index} titolo fuori range caratteri "
                f"({char_count}; atteso {min_chars}-{rules['max_chars']})."
            )
    return ""


def _same_day_deck_title_error(slides: object) -> str:
    if not isinstance(slides, list) or not slides:
        return ""
    titles = [
        _slide_title(str(slide))
        for slide in slides[:3]
        if _slide_title(str(slide))
    ]
    if not titles:
        return ""

    histories = _same_day_story_history(
        [
            *_recent_published_stories(days=1),
            *_recent_instagram_captions(days=1),
        ]
    )
    for title in titles:
        title_key = _deck_title_key(title)
        title_terms = _story_terms(title)
        if not title_key and not title_terms:
            continue
        for story in histories:
            previous_titles = list(story.get("titles") or [])
            caption = str(story.get("caption") or "")
            caption_topic = _caption_topic(caption, story.get("id")) if caption else ""
            previous_titles.extend(
                value
                for value in (
                    caption_topic,
                    str(story.get("source_title") or ""),
                )
                if value
            )
            for previous in previous_titles:
                previous_key = _deck_title_key(previous)
                if title_key and previous_key and title_key == previous_key:
                    return f"title already used today: '{title}'."
                previous_terms = _story_terms(previous)
                overlap = title_terms & previous_terms
                coverage = len(overlap) / max(1, min(len(title_terms), len(previous_terms)))
                if len(overlap) >= 3 and coverage >= 0.75:
                    return f"title too similar to a post from today: '{title}'."
    return ""


def _slide_title(slide: str) -> str:
    text = re.sub(r"\s+", " ", str(slide or "")).strip(" .,:;")
    if ":" in text and text.find(":") < 80:
        return text.split(":", 1)[0].strip(" .,:;")
    parts = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    return (parts[0] if parts else text).strip(" .,:;")


def _deck_title_key(title: str) -> str:
    normalized = _normalize_text(title)
    words = [
        word
        for word in re.findall(r"[a-z0-9]+", normalized)
        if word not in STOPWORDS and len(word) > 2
    ]
    return " ".join(words[:8])


def _misrepresented_stale_years(text: str, current_year: int) -> list[int]:
    """Return old years explicitly described as the current date."""
    normalized = _normalize_text(text).replace("quest anno", "questanno")
    stale_years = {
        int(year)
        for year in re.findall(r"\b(?:19|20)\d{2}\b", normalized)
        if int(year) <= current_year - 2
    }
    invalid: list[int] = []

    for year in stale_years:
        patterns = (
            rf"\b(?:oggi|attualmente|adesso|al momento)\s+"
            rf"(?:(?:siamo|ci troviamo|e|è)\s+)?(?:nel|nell anno|anno)?\s*\b{year}\b",
            rf"\b(?:nel|nell anno)\s+\b{year}\b[\s,]*(?:oggi|attualmente|adesso|al momento)\b",
            rf"\b(?:questanno|anno corrente)\s*(?:e|è|:)?\s*\b{year}\b",
            rf"\b{year}\b\s*(?:e|è)?\s*(?:questanno|l anno corrente)\b",
        )
        if any(re.search(pattern, normalized) for pattern in patterns):
            invalid.append(year)

    return sorted(invalid)


def _quality_anchor_matches(title: str, caption: str) -> list[str]:
    caption_normalized = _normalize_text(caption)
    matches: list[str] = []

    source_suffix = title.rsplit(" - ", 1)[1].strip() if " - " in title else ""
    ignored_entities = {
        "exclusive",
        "news",
        "report",
        "reuters",
        "bloomberg",
        "cnbc",
        "wsj",
        "journal",
        "decoder",
    }
    if source_suffix:
        ignored_entities.update(_normalize_text(source_suffix).split())

    entities = re.findall(r"\b[A-Z][A-Za-z0-9&.-]{2,}\b", title)
    for entity in entities:
        normalized_entity = _normalize_text(entity)
        if normalized_entity in ignored_entities:
            continue
        if normalized_entity and normalized_entity in caption_normalized:
            matches.append(f"entity:{entity}")

    title_numbers = re.findall(r"\b\d+(?:[.,]\d+)?\b", title)
    for number in title_numbers:
        normalized_number = number.replace(",", ".")
        if normalized_number in caption_normalized.replace(",", "."):
            matches.append(f"number:{number}")

    exact_keywords = [
        word
        for word in _normalize_text(title).split()
        if len(word) > 4 and word not in STOPWORDS and word not in ignored_entities
    ]
    exact_matches = [word for word in exact_keywords if word in caption_normalized]
    if len(exact_matches) >= 2:
        matches.append(f"keywords:{','.join(exact_matches[:4])}")

    concept_aliases = {
        "rates": ("tassi",),
        "hike": ("rialzo", "aumento"),
        "sinks": ("calo", "crollo", "perde"),
        "cheaper": ("econom", "costo"),
        "billion": ("miliard",),
        "million": ("milion",),
        "betting": ("invest", "scommess"),
        "funding": ("finanziament", "raccolta"),
        "joins": ("entra", "passa"),
        "researcher": ("ricercator",),
        "startup": ("startup",),
        "models": ("modell",),
        "chips": ("chip",),
        "earnings": ("utili", "trimestral", "risultat"),
        "investors": ("investitor", "mercat"),
        "higher": ("rialzo", "sale", "positiv"),
        "wall": ("wall street",),
        "street": ("wall street",),
    }
    normalized_title = _normalize_text(title)
    semantic_matches = []
    for source_word, aliases in concept_aliases.items():
        if source_word not in normalized_title:
            continue
        if any(alias in caption_normalized for alias in aliases):
            semantic_matches.append(source_word)
    if len(semantic_matches) >= 2:
        matches.append(f"translated:{','.join(semantic_matches[:4])}")

    return list(dict.fromkeys(matches))


def _normalize_text(text: str) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in text).split())


def _notify(text: str) -> None:
    if os.getenv("SCHEDULED_POST_NOTIFY_TELEGRAM", "false").lower() != "true":
        return
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if token and chat_id:
        try:
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
                timeout=(5, 15),
            )
        except Exception as exc:
            _log_to_file(f"Telegram scheduled notification failed: {exc}")


def _log_to_file(text: str) -> None:
    timestamp = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
    clean_text = text.replace("[bold]", "").replace("[/bold]", "").replace("[dim]", "").replace("[/dim]", "")
    with open("cronisphere.log", "a", encoding="utf-8") as handle:
        handle.write(f"{timestamp} {clean_text}\n")
    print(f"{timestamp} {clean_text}", flush=True)


def _summarize_failure(lines: list[str]) -> str:
    for line in reversed(lines):
        if re.search(r"\b\w*(?:Error|Exception|Exhausted):", line) or "daily free quota exhausted" in line.lower():
            return line[-900:]
    for line in reversed(lines):
        if "Instagram API error" in line or "Errore:" in line or "error" in line.lower():
            return line[-900:]
    return "controlla i log Render per i dettagli."

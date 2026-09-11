from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from tools.run_manifest import read_run_manifest

OUTPUT_ROOT = Path("output")
MEMORY_PATH = OUTPUT_ROOT / "editorial_memory.json"
MEMORY_VERSION = 1

SLOT_NAMES = {
    "market_open": "Market Open",
    "ai_lunch": "AI Lunch",
    "tech_signal": "Tech Signal",
    "power_close": "Power Close",
    "night_dossier": "Night Dossier",
}

NON_EDITORIAL_MEMORY_SLOTS = {"daily_editorial", "schedule_announcement"}
NON_EDITORIAL_CAPTION_MARKERS = {
    "palinsesto",
    "ora italiana",
    "save this map",
    "salva la mappa",
    "quando vengono postati",
    "schedule",
}


def build_daily_editorial_source_articles(
    *,
    target_date: date | None = None,
    lookback_days: int = 10,
) -> tuple[str, list[dict], str, str]:
    """Build the synthetic source package for the end-of-day editorial."""
    local_tz = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    target_date = target_date or datetime.now(local_tz).date()
    posts = _collect_recent_posts(local_tz, lookback_days=lookback_days)
    today_posts = [post for post in posts if post["date"] == target_date.isoformat()]
    if len(today_posts) < int(os.getenv("CRONISPHERE_EDITORIAL_MIN_POSTS", "2")):
        recovered = _collect_instagram_memory_posts(target_date, local_tz, lookback_days=3)
        known_keys = {_post_key(post) for post in today_posts}
        for post in recovered:
            if _post_key(post) not in known_keys:
                today_posts.append(post)
                known_keys.add(_post_key(post))
    previous_posts = [post for post in posts if post["date"] != target_date.isoformat()]
    min_posts = int(os.getenv("CRONISPHERE_EDITORIAL_MIN_POSTS", "2"))
    if len(today_posts) < min_posts:
        raise RuntimeError(
            f"Memoria editoriale insufficiente: trovati {len(today_posts)} post news di oggi, "
            f"minimo richiesto {min_posts}. Palinsesti e post di servizio sono esclusi."
        )

    memory = _load_memory()
    memory_entry = _build_memory_entry(target_date, today_posts, previous_posts)
    memory.setdefault("version", MEMORY_VERSION)
    memory.setdefault("days", {})
    memory["days"][target_date.isoformat()] = memory_entry
    memory["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    _write_memory(memory)

    memory_context = _format_memory_context(memory_entry, memory)
    title = f"Editoriale Cronisphere del {target_date.isoformat()}: finanza e AI dopo il rumore"
    snippet = _shorten(memory_context, 1700)
    source_articles = [
        {
            "title": title,
            "source": "Cronisphere Memory",
            "url": "",
            "published": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "snippet": snippet,
        }
    ]
    topic = (
        "Editoriale serale Cronisphere: cosa hanno rivelato oggi finanza e AI, "
        "letto attraverso la memoria dei post pubblicati"
    )
    fingerprint = "daily-editorial-" + hashlib.sha1(target_date.isoformat().encode("utf-8")).hexdigest()[:12]
    return topic, source_articles, fingerprint, memory_context


def record_editorial_result(output_dir: str, *, published: bool) -> None:
    """Attach the generated editorial output to the daily memory file."""
    if not output_dir:
        return
    output_path = Path(output_dir)
    manifest = read_run_manifest(output_path)
    content = _read_json(output_path / "content.json")
    local_tz = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    timestamp = str(manifest.get("published_at") or manifest.get("updated_at") or "")
    parsed = _parse_datetime(timestamp)
    day = (parsed.astimezone(local_tz).date() if parsed else datetime.now(local_tz).date()).isoformat()

    memory = _load_memory()
    entry = memory.setdefault("days", {}).setdefault(day, {})
    entry["editorial"] = {
        "published": bool(published),
        "output_dir": str(output_path),
        "topic": str(manifest.get("topic") or content.get("topic") or ""),
        "slides": [str(slide) for slide in content.get("slides", [])[:3]],
        "caption": str(content.get("caption") or ""),
        "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    memory["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    _write_memory(memory)


def _collect_recent_posts(local_tz: ZoneInfo, *, lookback_days: int) -> list[dict]:
    if not OUTPUT_ROOT.exists():
        return []

    cutoff = datetime.now(local_tz).date().toordinal() - lookback_days
    posts: list[dict] = []
    for output_dir in sorted(OUTPUT_ROOT.iterdir()):
        if not output_dir.is_dir() or output_dir.name == "youtube":
            continue
        manifest = read_run_manifest(output_dir)
        if not manifest.get("posted") and manifest.get("publish_status") != "published":
            continue
        slot = str(manifest.get("scheduled_slot") or "adhoc")
        if slot in NON_EDITORIAL_MEMORY_SLOTS:
            continue

        published_at = str(manifest.get("published_at") or manifest.get("updated_at") or "")
        published_dt = _parse_datetime(published_at)
        if not published_dt:
            continue
        local_day = published_dt.astimezone(local_tz).date()
        if local_day.toordinal() < cutoff:
            continue

        content = _read_json(output_dir / "content.json")
        slides = [str(slide) for slide in content.get("slides", [])[:3]]
        caption = str(content.get("caption") or "")
        posts.append(
            {
                "date": local_day.isoformat(),
                "slot": slot,
                "slot_label": SLOT_NAMES.get(slot, slot),
                "topic": str(manifest.get("topic") or content.get("topic") or output_dir.name),
                "source": str(content.get("source_label") or manifest.get("source_label") or ""),
                "slides": slides,
                "caption": caption,
                "published_at": published_dt.isoformat(),
            }
        )

    posts.sort(key=lambda item: (item["date"], item["published_at"], item["slot"]))
    return posts


def _collect_instagram_memory_posts(target_date: date, local_tz: ZoneInfo, *, lookback_days: int) -> list[dict]:
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not user_id:
        return []

    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/{user_id}/media",
            params={
                "fields": "id,caption,timestamp,media_type",
                "limit": 30,
                "access_token": token,
            },
            timeout=(5, 30),
        )
        response.raise_for_status()
    except requests.RequestException:
        return []

    posts: list[dict] = []
    for item in response.json().get("data", []):
        caption = str(item.get("caption") or "").strip()
        published_at = str(item.get("timestamp") or "")
        published_dt = _parse_datetime(published_at)
        if not caption or not published_dt:
            continue
        local_day = published_dt.astimezone(local_tz).date()
        if local_day > target_date or local_day < target_date - timedelta(days=lookback_days):
            continue
        if _is_service_caption(caption):
            continue

        headline = _caption_headline(caption)
        posts.append(
            {
                "date": target_date.isoformat(),
                "slot": "instagram_feed",
                "slot_label": "Instagram Feed",
                "topic": headline,
                "source": "Instagram published post",
                "slides": _caption_sentences(caption),
                "caption": caption,
                "published_at": published_dt.isoformat(),
            }
        )

    posts.sort(key=lambda item: item["published_at"])
    return posts[:8]


def _is_service_caption(caption: str) -> bool:
    normalized = _normalize(caption)
    if any(marker in normalized for marker in NON_EDITORIAL_CAPTION_MARKERS):
        return True
    if "daily editorial" in normalized and "memoria" in normalized:
        return True
    return False


def _caption_headline(caption: str) -> str:
    first_line = caption.splitlines()[0].strip()
    first_line = re.sub(r"#\w+", "", first_line).strip(" .")
    return _shorten(first_line or "Post Cronisphere", 180)


def _caption_sentences(caption: str) -> list[str]:
    clean = re.sub(r"#\w+", "", caption)
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", clean) if len(part.split()) > 8]
    return [_shorten(sentence, 260) for sentence in sentences[:3]]


def _post_key(post: dict[str, Any]) -> str:
    return _normalize(str(post.get("topic") or ""))[:120]


def _build_memory_entry(target_date: date, today_posts: list[dict], previous_posts: list[dict]) -> dict:
    today_text = " ".join(
        " ".join([post.get("topic", ""), post.get("caption", ""), *post.get("slides", [])])
        for post in today_posts
    )
    previous_text = " ".join(
        " ".join([post.get("topic", ""), post.get("caption", ""), *post.get("slides", [])])
        for post in previous_posts[-18:]
    )
    return {
        "date": target_date.isoformat(),
        "post_count": len(today_posts),
        "posts": [
            {
                "slot": post["slot"],
                "topic": _shorten(post["topic"], 220),
                "source": _shorten(post["source"], 180),
                "takeaway": _extract_takeaway(post),
            }
            for post in today_posts
        ],
        "today_terms": _keywords(today_text, limit=16),
        "memory_terms": _keywords(previous_text, limit=16),
        "open_questions": _open_questions(today_posts, previous_posts),
    }


def _format_memory_context(entry: dict, memory: dict) -> str:
    recent_days = [
        day
        for key, day in sorted((memory.get("days") or {}).items(), reverse=True)
        if key != entry.get("date")
    ][:5]
    lines = [
        f"DATA MEMORIA: {entry.get('date')}",
        f"POST PUBBLICATI OGGI: {entry.get('post_count', 0)}",
        "POST DI OGGI:",
    ]
    for post in entry.get("posts", []):
        lines.append(
            f"- {post.get('slot')}: {post.get('topic')} | {post.get('takeaway')} | {post.get('source')}"
        )
    lines.extend(
        [
            "",
            "PAROLE RICORRENTI DI OGGI: " + ", ".join(entry.get("today_terms", [])),
            "MEMORIA RECENTE: " + ", ".join(entry.get("memory_terms", [])),
            "DOMANDE APERTE:",
        ]
    )
    for question in entry.get("open_questions", []):
        lines.append(f"- {question}")
    if recent_days:
        lines.append("")
        lines.append("GIORNI PRECEDENTI DA NON RIPETERE ALLA LETTERA:")
        for day in recent_days:
            day_terms = ", ".join(day.get("today_terms", [])[:8])
            lines.append(f"- {day.get('date')}: {day_terms}")
    return "\n".join(lines)


def _extract_takeaway(post: dict) -> str:
    slides = [str(slide) for slide in post.get("slides", [])]
    candidate = slides[1] if len(slides) > 1 else slides[0] if slides else post.get("caption", "")
    if ":" in candidate:
        candidate = candidate.split(":", 1)[1]
    return _shorten(candidate, 260)


def _open_questions(today_posts: list[dict], previous_posts: list[dict]) -> list[str]:
    today_terms = set(_keywords(" ".join(post.get("topic", "") for post in today_posts), limit=10))
    previous_terms = set(_keywords(" ".join(post.get("topic", "") for post in previous_posts[-20:]), limit=20))
    repeated = sorted(today_terms & previous_terms)[:5]
    questions = [
        "Quale fatto di oggi e un segnale duraturo, e quale e solo rumore da feed?",
        "Dove capitale, calcolo e potere negoziale stanno cambiando mano?",
    ]
    if repeated:
        questions.append("Cosa stiamo imparando dalla ricorrenza di: " + ", ".join(repeated) + "?")
    return questions[:3]


def _keywords(text: str, *, limit: int) -> list[str]:
    stopwords = {
        "alla",
        "anche",
        "come",
        "con",
        "dalla",
        "delle",
        "degli",
        "del",
        "dell",
        "gli",
        "che",
        "per",
        "nel",
        "nella",
        "sono",
        "tra",
        "una",
        "uno",
        "the",
        "and",
        "for",
        "from",
        "with",
        "this",
        "that",
        "cronisphere",
        "fonte",
    }
    counts: dict[str, int] = {}
    for word in re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9]{3,}", text.lower()):
        if word in stopwords or word.isdigit():
            continue
        counts[word] = counts.get(word, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [word for word, _count in ranked[:limit]]


def _load_memory() -> dict:
    if not MEMORY_PATH.exists():
        return {"version": MEMORY_VERSION, "days": {}}
    try:
        data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": MEMORY_VERSION, "days": {}}
    return data if isinstance(data, dict) else {"version": MEMORY_VERSION, "days": {}}


def _write_memory(memory: dict) -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    temp_path = MEMORY_PATH.with_suffix(".json.tmp")
    temp_path.write_text(json.dumps(memory, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    temp_path.replace(MEMORY_PATH)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    if re.search(r"[+-]\d{4}$", value):
        value = f"{value[:-2]}:{value[-2:]}"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _shorten(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text)).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."


def _normalize(text: str) -> str:
    text = str(text).lower()
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    return re.sub(r"\s+", " ", text).strip()

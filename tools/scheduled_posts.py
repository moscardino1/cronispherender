from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import requests
from dotenv import load_dotenv

from tools.rss_client import fetch_rss_articles

load_dotenv()

ScheduledKind = Literal["finance", "ai"]

TOPIC_QUERIES: dict[ScheduledKind, str] = {
    "finance": "mercati finanza borsa azioni banche BCE Fed crypto",
    "ai": "intelligenza artificiale AI OpenAI Google Microsoft Nvidia chip",
}

TOPIC_PREFIX: dict[ScheduledKind, str] = {
    "finance": "Finanza, notizia del giorno",
    "ai": "Intelligenza artificiale, notizia del giorno",
}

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
}


def choose_daily_topic(kind: ScheduledKind) -> tuple[str, list[dict]]:
    """Pick a daily editorial topic from the most repeated/recent RSS results."""
    query = TOPIC_QUERIES[kind]
    articles = fetch_rss_articles(query, max_results=15)
    if not articles:
        return TOPIC_PREFIX[kind], []

    clusters = Counter()
    for article in articles:
        clusters.update(_title_keywords(article.get("title", "")))

    def article_score(article: dict) -> tuple[int, int, str]:
        keywords = _title_keywords(article.get("title", ""))
        cluster_score = sum(clusters[word] for word in keywords)
        source_bonus = 2 if "Google" in article.get("source", "") else 0
        return (cluster_score + source_bonus, int(article.get("_score", 0)), article.get("published", ""))

    selected = max(articles, key=article_score)
    topic = f"{TOPIC_PREFIX[kind]}: {selected['title']}"
    return topic, articles[:5]


def run_scheduled_post(kind: ScheduledKind) -> dict:
    """Generate and publish one scheduled Instagram carousel."""
    if kind not in TOPIC_QUERIES:
        raise ValueError(f"Unsupported scheduled post kind: {kind}")

    started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    topic, source_articles = choose_daily_topic(kind)
    _log_to_file(f"--- SCHEDULED {kind.upper()} RUN START: {topic} ---")
    _notify(f"Avvio post schedulato <b>{kind}</b>:\n{topic}")

    cmd = [sys.executable, "-u", "main.py", topic, "--headless", "--OR"]
    env = os.environ.copy()
    env.setdefault("IMAGE_MODE", "search")
    env.setdefault("IMAGE_PROVIDER", "api")
    env.setdefault("IG_PUBLISH_MODE", "graph")

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    log_lines: list[str] = []
    output_dir = ""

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
    result = {
        "ok": return_code == 0,
        "kind": kind,
        "topic": topic,
        "source_articles": source_articles,
        "output_dir": output_dir,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "return_code": return_code,
    }

    if return_code == 0:
        _notify(f"Post schedulato <b>{kind}</b> pubblicato.\n{topic}")
    else:
        result["error"] = _summarize_failure(log_lines)
        _notify(f"Errore post schedulato <b>{kind}</b>:\n{result['error']}")

    return result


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


def _notify(text: str) -> None:
    if os.getenv("SCHEDULED_POST_NOTIFY_TELEGRAM", "true").lower() == "false":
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
        if "Instagram API error" in line or "Errore:" in line or "error" in line.lower():
            return line[-900:]
    return "controlla i log Render per i dettagli."

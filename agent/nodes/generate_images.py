"""Render shared-brand carousels from verified facts and real topic photography."""

from __future__ import annotations
import json
import re
import os
from datetime import datetime
from pathlib import Path
from agent.state import AgentState
from tools.run_manifest import update_run_manifest


def generate_images(state: AgentState) -> dict:
    """Real topic photography, one template, automated evidence/layout gates."""
    from tools import brand
    from tools.post_evidence import bind_headline, review_photo
    from tools.post_contract import caption
    from tools.prepublish_qa import check_carousel
    from tools.brand import slide_copy as _split_slide_title_body
    from tools.reel_visuals import ensure_story_photo
    from tools.youtube_daily import DailyStory
    style = os.getenv("CRONISPHERE_VISUAL_STYLE", brand.TEMPLATE) or brand.TEMPLATE
    if style != brand.TEMPLATE:
        raise ValueError("Deprecated carousel template; use cronisphere")
    output_dir = Path("output") / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_dir.mkdir(parents=True, exist_ok=True)
    slides = state["slides"]
    pieces = [_split_slide_title_body(text) for text in slides]
    title = brand.first_sentence(pieces[0][1] or pieces[0][0])
    sources = [{"publisher": str(a.get("source") or a.get("publisher") or "").strip(),
                "url": str(a.get("url") or a.get("link") or ""),
                "text": str(a.get("text") or a.get("content") or a.get("snippet") or "")[:24000]}
               for a in state.get("articles", [])]
    sources = [source for source in sources if source["publisher"] and source["url"] and source["text"]]
    claim = bind_headline(title, sources, output_dir)
    story = DailyStory("technology", str(state["topic"]), title, [body for _, body in pieces],
                       datetime.now().date().isoformat())
    excluded = set()
    for attempt in range(3):
        photo, meta = ensure_story_photo(story, output_dir, exclude_urls=excluded)
        try:
            relevance = review_photo(photo, title, output_dir)
            break
        except ValueError:
            excluded.add(meta["source_url"])
            if attempt == 2:
                raise
    paths = []
    for i, (heading, body) in enumerate(pieces, 1):
        destination = output_dir / f"slide_{i}.png"
        if i == 1:
            brand.render_cover(photo, title, destination, lane="TECH FILES", size=(1080, 1350), subject_box=relevance["subject_box"])
        else:
            heading = brand.first_sentence(body or heading)
            remainder = body[len(heading):].strip() if body.startswith(heading) else body
            brand.render_slide(heading, remainder, destination, number=i, total=len(slides))
        paths.append(str(destination.resolve()))
    raw = state.get("copy_raw_result", {})
    original_caption = state["caption"].strip()
    question = raw.get("question") or next((sentence for sentence in reversed(re.split(r"(?<=[.!?])\s+", original_caption))
                                            if sentence.endswith("?")), "How would this affect the technology you use?")
    why = raw.get("why_it_matters") or original_caption.replace(question, "").strip()
    credits = ([f"Photo: {meta['author']} — {meta.get('title', '')} — {meta['license']} {meta['license_url']} {meta['source_url']}"]
               if "creativecommons.org" in meta["license_url"] else [])
    full_caption = caption(title, [body or heading for heading, body in pieces], why, question,
                           [ref["publisher"] for ref in claim["evidence"]], credits=credits)
    record = {"topic": state["topic"], "slides": slides, "caption": full_caption,
              "visual_style": brand.TEMPLATE, "headline_claim": claim, "cover_relevance": relevance,
              "photo_source": meta, "source_articles": sources, "hashtags": []}
    (output_dir / "content.json").write_text(json.dumps(record, indent=2))
    (output_dir / "caption.txt").write_text(full_caption)
    check_carousel(output_dir, paths, full_caption)
    update_run_manifest(output_dir, preview_status="ready", publish_status="not_requested",
                        visual_style=brand.TEMPLATE, slide_count=len(paths), topic=state["topic"])
    return {"image_paths": paths, "output_dir": str(output_dir.resolve()), "caption": full_caption,
            "hashtags": [], "approved": True}


def _source_label_from_env() -> str:
    raw = os.getenv("CRONISPHERE_SOURCE_ARTICLES_JSON", "").strip()
    if not raw:
        return ""
    try:
        articles = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    if not isinstance(articles, list) or not articles:
        return ""

    article = articles[0] if isinstance(articles[0], dict) else {}
    title = str(article.get("title") or "").strip()
    publisher = _publisher_from_article(article)
    title = _strip_source_suffix(title, publisher)
    title = _shorten_source_title(title)
    if publisher and title:
        return f"Source: {publisher} - \"{title}\""
    if publisher:
        return f"Source: {publisher}"
    if title:
        return f"Source: \"{title}\""
    return ""


def _selection_trace_from_env() -> dict:
    raw = os.getenv("CRONISPHERE_SELECTION_TRACE_JSON", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"error": "CRONISPHERE_SELECTION_TRACE_JSON was not valid JSON"}
    return data if isinstance(data, dict) else {}


def _background_source_records(output_dir: Path) -> list[dict]:
    path = output_dir / "image_sources.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    images = data.get("images")
    return images if isinstance(images, list) else []


def _publisher_from_article(article: dict) -> str:
    title = str(article.get("title") or "")
    source = str(article.get("source") or "").strip()
    if " - " in title:
        suffix = title.rsplit(" - ", 1)[1].strip()
        if suffix:
            return suffix
    return source


def _strip_source_suffix(title: str, publisher: str) -> str:
    if " - " in title:
        head, suffix = title.rsplit(" - ", 1)
        if not publisher or suffix.strip().lower() == publisher.strip().lower():
            return head.strip()
    return title


def _shorten_source_title(title: str, limit: int = 112) -> str:
    title = " ".join(title.split())
    if len(title) <= limit:
        return title
    return title[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."

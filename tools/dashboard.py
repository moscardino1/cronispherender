from __future__ import annotations

import hmac
import html
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import requests

from tools.editorial_config import editorial_formats, editorial_slots, editorial_prompt
from tools.editorial_trace import read_decision_trace
from tools.run_manifest import read_run_manifest

_CACHE: dict[str, dict[str, Any]] = {}


def dashboard_authorized(token: str | None) -> bool:
    secret = os.getenv("DASHBOARD_SECRET", "").strip()
    return bool(secret and token and hmac.compare_digest(token, secret))


def build_dashboard_status(private: bool = False, refresh: bool = False) -> dict[str, Any]:
    max_runs = _env_int("DASHBOARD_MAX_RUNS", 20)
    status: dict[str, Any] = {
        "ok": True,
        "generated_at": _now_iso(),
        "runtime": {
            "render": os.getenv("RENDER") == "true",
            "telegram_mode": os.getenv("TELEGRAM_MODE", "polling"),
        },
        "runs": _list_runs(max_runs=max_runs, private=private),
    }

    if private:
        status["config"] = {
            "image_mode": os.getenv("IMAGE_MODE", ""),
            "image_provider": os.getenv("IMAGE_PROVIDER", ""),
            "image_providers": os.getenv("IMAGE_PROVIDERS", ""),
            "ig_publish_mode": os.getenv("IG_PUBLISH_MODE", ""),
            "ig_graph_api_version": os.getenv("IG_GRAPH_API_VERSION", ""),
            "openrouter_model": os.getenv("OPENROUTER_MODEL", ""),
            "cache_ttl_seconds": _env_int("DASHBOARD_CACHE_TTL_SECONDS", 600),
        }
        status["providers"] = _provider_status(refresh=refresh)
        status["editorial"] = _editorial_status()
        status["recent_logs"] = _recent_logs()
        status["format_lab"] = _format_lab_status()

    return status


def render_public_home(status: dict[str, Any]) -> str:
    runs = status.get("runs", [])
    last_run = runs[0] if runs else None
    last_text = "No runs found yet."
    if last_run:
        last_text = f"Last run: {_escape(last_run.get('id'))} ({_escape(last_run.get('age'))})"

    dashboard_secret = os.getenv("DASHBOARD_SECRET", "").strip()
    dashboard_href = "/control-center"
    dashboard_copy = "DASHBOARD_SECRET is not configured yet."
    if dashboard_secret:
        dashboard_copy = "Open editorial config, traces, logs, provider checks, recent posts, captions, and publish status with your private token."

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Cronisphere Bot</title>
  <style>{_CSS}</style>
</head>
<body>
  <main class="shell narrow">
    <section class="hero">
      <p class="eyebrow">Cronisphere</p>
      <h1>Bot online</h1>
      <p class="muted">Telegram webhook and Render service are available.</p>
      <div class="cards two">
        <a class="card link-card" href="/health">
          <span class="pill ok">Online</span>
          <h2>Service</h2>
          <p>Wake and check the Render service with <code>/health</code>.</p>
          <span class="card-action">Open health</span>
        </a>
        <a class="card link-card" href="{_escape(dashboard_href)}">
          <span class="pill neutral">Private</span>
          <h2>Control center</h2>
          <p>{_escape(dashboard_copy)}</p>
          <span class="card-action">Open control center</span>
        </a>
      </div>
      <p class="footnote">{last_text}</p>
    </section>
  </main>
</body>
</html>"""


def render_private_dashboard(status: dict[str, Any], title: str = "Render dashboard") -> str:
    provider_cards = "\n".join(_render_provider_card(name, data) for name, data in status.get("providers", {}).items())
    editorial_html = _render_editorial_status(status.get("editorial") or {})
    format_lab_html = _render_format_lab(status.get("format_lab") or {})
    log_html = _render_recent_logs(status.get("recent_logs") or [])
    run_cards = "\n".join(_render_run_card(run) for run in status.get("runs", []))
    if not run_cards:
        run_cards = '<article class="card"><p class="muted">No output folders found yet.</p></article>'

    config = status.get("config", {})
    generated = _escape(status.get("generated_at", ""))
    refresh_query = urlencode({"token": os.getenv("DASHBOARD_SECRET", ""), "refresh": "1"})
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Cronisphere Control Center</title>
  <style>{_CSS}</style>
</head>
<body>
  <main class="shell">
    <header class="topbar">
      <div>
        <p class="eyebrow">Cronisphere</p>
        <h1>{_escape(title)}</h1>
        <p class="muted">Generated {generated}. Provider checks are cached for {_escape(config.get('cache_ttl_seconds'))} seconds.</p>
      </div>
      <a class="button" href="?{_escape(refresh_query)}">Refresh checks</a>
    </header>

    <section>
      <h2>Provider status</h2>
      <div class="cards providers">{provider_cards}</div>
    </section>

    <section>
      <h2>Runtime</h2>
      <div class="cards four">
        {_metric_card("Image mode", config.get("image_mode"))}
        {_metric_card("Image providers", config.get("image_providers"))}
        {_metric_card("Publish mode", config.get("ig_publish_mode"))}
        {_metric_card("OpenRouter model", config.get("openrouter_model"))}
      </div>
    </section>

    <section>
      <h2>Editorial control</h2>
      {editorial_html}
    </section>

    <section>
      <h2>Format Lab</h2>
      {format_lab_html}
    </section>

    <section>
      <h2>Recent Render logs</h2>
      {log_html}
    </section>

    <section>
      <h2>Recent runs</h2>
      <div class="runs">{run_cards}</div>
    </section>
  </main>
</body>
</html>"""


def _provider_status(refresh: bool = False) -> dict[str, Any]:
    return {
        "openrouter": _cached("openrouter", _check_openrouter, refresh),
        "pexels": _cached("pexels", _check_pexels, refresh),
        "pixabay": _cached("pixabay", _check_pixabay, refresh),
        "instagram": _cached("instagram", _check_instagram, refresh),
        "telegram": _cached("telegram", _check_telegram, refresh),
    }


def _editorial_status() -> dict[str, Any]:
    slots = editorial_slots()
    formats = editorial_formats()
    prompt_summaries = {}
    for slot, config in slots.items():
        prompt_id = str(config.get("editorial_format") or "")
        prompt = editorial_prompt(prompt_id)
        prompt_summaries[slot] = {
            "prompt_id": prompt_id,
            "prompt_preview": prompt[:360],
            "prompt_chars": len(prompt),
        }
    return {
        "slots": slots,
        "formats": formats,
        "prompts": prompt_summaries,
    }


def _recent_logs(limit: int = 80) -> list[str]:
    log_path = Path("cronisphere.log")
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    markers = (
        "SCHEDULED_",
        "FETCH_NEWS",
        "GENERATE_COPY",
        "GENERATE_IMAGES",
        "POST_INSTAGRAM",
        "FORMAT_LAB",
        "OpenRouter",
        "Errore",
        "error",
    )
    relevant = [line for line in lines if any(marker in line for marker in markers)]
    return [_redact(line)[-900:] for line in relevant[-limit:]]


def _format_lab_status() -> dict[str, Any]:
    root = Path("output/format_prototypes")
    if not root.exists():
        return {"exists": False, "runs": []}
    dirs = sorted([path for path in root.iterdir() if path.is_dir()], key=lambda path: path.stat().st_mtime, reverse=True)
    runs = []
    for run_dir in dirs[:3]:
        manifest_path = run_dir / "manifest.json"
        manifest: dict[str, Any] = {}
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        except (OSError, json.JSONDecodeError):
            manifest = {}
        formats = []
        for style_dir in sorted([path for path in run_dir.iterdir() if path.is_dir()]):
            slides = _slide_paths(style_dir)
            formats.append(
                {
                    "id": style_dir.name,
                    "label": style_dir.name.replace("_", " ").title(),
                    "slides": [{"name": path.name, "url": _media_url(path)} for path in slides],
                }
            )
        runs.append(
            {
                "id": run_dir.name,
                "created_at": manifest.get("created_at") or _created_from_name(run_dir) or _from_timestamp(run_dir.stat().st_mtime),
                "age": _age(manifest.get("created_at") or _from_timestamp(run_dir.stat().st_mtime)),
                "benchmark": manifest.get("benchmark", ""),
                "publish_status": manifest.get("publish_status", "lab_only"),
                "formats": formats,
            }
        )
    return {"exists": True, "runs": runs}


def _cached(name: str, fn, refresh: bool) -> dict[str, Any]:
    ttl = _env_int("DASHBOARD_CACHE_TTL_SECONDS", 600)
    now = time.time()
    entry = _CACHE.get(name)
    if not refresh and entry and now - entry["time"] < ttl:
        data = dict(entry["data"])
        data["cached"] = True
        data["cache_age_seconds"] = int(now - entry["time"])
        return data

    data = fn()
    data["checked_at"] = _now_iso()
    data["cached"] = False
    _CACHE[name] = {"time": now, "data": data}
    return data


def _check_openrouter() -> dict[str, Any]:
    token = (os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTERKEY", "")).strip()
    if not token:
        return _missing("OPENROUTER_API_KEY")

    try:
        resp = requests.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {token}"},
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        return _error("OpenRouter request failed", exc)

    if resp.status_code != 200:
        return _http_error(resp)

    try:
        data = resp.json().get("data", {})
    except ValueError:
        return {"status": "error", "error": "OpenRouter returned a non-JSON response", "details": {}}
    return {
        "status": "ok",
        "details": {
            "limit": data.get("limit"),
            "limit_remaining": data.get("limit_remaining"),
            "limit_reset": data.get("limit_reset"),
            "usage": data.get("usage"),
            "usage_daily": data.get("usage_daily"),
            "usage_weekly": data.get("usage_weekly"),
            "usage_monthly": data.get("usage_monthly"),
            "is_free_tier": data.get("is_free_tier"),
        },
    }


def _check_pexels() -> dict[str, Any]:
    token = os.getenv("PEXELS_API_KEY", "").strip()
    if not token:
        return _missing("PEXELS_API_KEY")

    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": token},
            params={"query": "finance", "per_page": 1, "orientation": "portrait"},
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        return _error("Pexels request failed", exc)

    if resp.status_code != 200:
        return _http_error(resp)

    return {
        "status": "ok",
        "details": {
            "limit": resp.headers.get("X-Ratelimit-Limit"),
            "remaining": resp.headers.get("X-Ratelimit-Remaining"),
            "reset": _format_unix(resp.headers.get("X-Ratelimit-Reset")),
        },
    }


def _check_pixabay() -> dict[str, Any]:
    token = os.getenv("PIXABAY_API_KEY", "").strip()
    if not token:
        return _missing("PIXABAY_API_KEY")

    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={"key": token, "q": "finance", "image_type": "photo", "safesearch": "true", "per_page": 3},
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        return _error("Pixabay request failed", exc)

    if resp.status_code != 200:
        return _http_error(resp)

    try:
        body = resp.json()
    except ValueError:
        return {"status": "error", "error": "Pixabay returned a non-JSON response", "details": {}}
    return {
        "status": "ok",
        "details": {
            "limit": resp.headers.get("X-RateLimit-Limit"),
            "remaining": resp.headers.get("X-RateLimit-Remaining"),
            "reset_seconds": resp.headers.get("X-RateLimit-Reset"),
            "total_hits": body.get("totalHits"),
        },
    }


def _check_instagram() -> dict[str, Any]:
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not ig_user_id:
        return _missing("IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    try:
        resp = requests.get(
            f"https://graph.facebook.com/{version}/{ig_user_id}",
            params={"fields": "id,username,account_type", "access_token": token},
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        return _error("Instagram Graph request failed", exc)

    if resp.status_code != 200:
        return _http_error(resp)

    try:
        data = resp.json()
    except ValueError:
        return {"status": "error", "error": "Instagram Graph returned a non-JSON response", "details": {}}
    return {
        "status": "ok",
        "details": {
            "id": data.get("id"),
            "username": data.get("username"),
            "account_type": data.get("account_type"),
        },
    }


def _check_telegram() -> dict[str, Any]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return _missing("TELEGRAM_BOT_TOKEN")

    try:
        resp = requests.get(f"https://api.telegram.org/bot{token}/getWebhookInfo", timeout=(5, 15))
    except requests.RequestException as exc:
        return _error("Telegram request failed", exc)

    if resp.status_code != 200:
        return _http_error(resp)

    try:
        result = resp.json().get("result", {})
    except ValueError:
        return {"status": "error", "error": "Telegram returned a non-JSON response", "details": {}}
    details = {
        "webhook_configured": bool(result.get("url")),
        "pending_update_count": result.get("pending_update_count"),
        "last_error_date": _format_unix(result.get("last_error_date")),
        "last_error_message": result.get("last_error_message"),
        "max_connections": result.get("max_connections"),
    }
    return {"status": "warn" if result.get("last_error_message") else "ok", "details": details}


def _list_runs(max_runs: int, private: bool) -> list[dict[str, Any]]:
    output_root = Path("output")
    if not output_root.exists():
        return []

    dirs = sorted(
        [path for path in output_root.iterdir() if path.is_dir()],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    runs: list[dict[str, Any]] = []
    for output_dir in dirs[:max_runs]:
        manifest = read_run_manifest(output_dir)
        slides = _slide_paths(output_dir)
        caption_path = output_dir / "caption.txt"
        created_at = manifest.get("created_at") or _created_from_name(output_dir) or _from_timestamp(output_dir.stat().st_mtime)
        run = {
            "id": output_dir.name,
            "created_at": created_at,
            "age": _age(created_at),
            "slide_count": len(slides),
            "has_caption": caption_path.exists(),
            "preview_status": manifest.get("preview_status", "unknown"),
            "publish_status": manifest.get("publish_status", "unknown"),
        }

        if private:
            caption = caption_path.read_text(encoding="utf-8") if caption_path.exists() else ""
            decision_trace = read_decision_trace(output_dir)
            run.update({
                "topic": manifest.get("topic", output_dir.name),
                "caption": caption,
                "slides": [{"name": path.name, "url": _media_url(path)} for path in slides],
                "instagram_media_id": manifest.get("instagram_media_id"),
                "published_at": manifest.get("published_at"),
                "error": manifest.get("error"),
                "image_provider": manifest.get("image_provider"),
                "openrouter_model": manifest.get("openrouter_model"),
                "decision_trace": decision_trace,
            })

        runs.append(run)
    return runs


def _slide_paths(output_dir: Path) -> list[Path]:
    pngs = sorted(output_dir.glob("slide_*.png"))
    if pngs:
        return pngs
    return sorted(output_dir.glob("slide_*.jpg"))


def _media_url(path: Path) -> str | None:
    secret = os.getenv("PUBLIC_MEDIA_SECRET") or os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret:
        return None

    try:
        rel_path = path.resolve().relative_to(Path("output").resolve())
    except ValueError:
        return None

    quoted = "/".join(quote(part) for part in rel_path.parts)
    return f"/media/{quoted}?{urlencode({'secret': secret})}"


def _render_provider_card(name: str, data: dict[str, Any]) -> str:
    status = data.get("status", "unknown")
    detail_rows = "".join(
        f"<dt>{_escape(key)}</dt><dd>{_escape(value)}</dd>"
        for key, value in (data.get("details") or {}).items()
        if value not in (None, "")
    )
    if data.get("error"):
        detail_rows += f"<dt>Error</dt><dd>{_escape(data.get('error'))}</dd>"
    if data.get("cached"):
        detail_rows += f"<dt>Cache</dt><dd>{_escape(data.get('cache_age_seconds'))}s old</dd>"
    return f"""<article class="card">
  <span class="pill {status}">{_escape(status)}</span>
  <h3>{_escape(name.title())}</h3>
  <dl>{detail_rows or '<dt>Details</dt><dd>No data</dd>'}</dl>
</article>"""


def _render_editorial_status(editorial: dict[str, Any]) -> str:
    slots = editorial.get("slots") if isinstance(editorial.get("slots"), dict) else {}
    formats = editorial.get("formats") if isinstance(editorial.get("formats"), dict) else {}
    prompts = editorial.get("prompts") if isinstance(editorial.get("prompts"), dict) else {}

    slot_cards = "".join(
        _render_slot_card(slot, config, prompts.get(slot) if isinstance(prompts.get(slot), dict) else {})
        for slot, config in slots.items()
        if isinstance(config, dict)
    )
    if not slot_cards:
        slot_cards = '<article class="card"><p class="muted">No editable slot config loaded.</p></article>'

    format_swatches = "".join(
        _render_format_swatch(name, config)
        for name, config in formats.items()
        if isinstance(config, dict)
    )
    if not format_swatches:
        format_swatches = '<p class="muted">No editable format config loaded.</p>'

    return f"""
      <div class="format-swatches">{format_swatches}</div>
      <div class="slot-grid">{slot_cards}</div>
    """


def _render_slot_card(slot: str, config: dict[str, Any], prompt: dict[str, Any]) -> str:
    title_rules = config.get("title_rules") if isinstance(config.get("title_rules"), dict) else {}
    query = str(config.get("query") or "")
    query_preview = query[:220] + ("..." if len(query) > 220 else "")
    prompt_preview = str(prompt.get("prompt_preview") or "")
    prompt_preview = prompt_preview[:260] + ("..." if len(prompt_preview) > 260 else "")
    title_rule_text = (
        f"{title_rules.get('min_words', '?')}-{title_rules.get('max_words', '?')} words / "
        f"{title_rules.get('min_chars', '?')}-{title_rules.get('max_chars', '?')} chars"
    )
    return f"""<article class="card slot-card">
      <div class="run-head">
        <div>
          <h3>{_escape(config.get("label") or slot)}</h3>
          <p class="muted">{_escape(slot)}</p>
        </div>
        <span class="pill neutral">{_escape(config.get("visual_style") or "style?")}</span>
      </div>
      <dl class="compact">
        <dt>Prompt</dt><dd>{_escape(config.get("editorial_format"))}</dd>
        <dt>Title rules</dt><dd>{_escape(title_rule_text)}</dd>
        <dt>Market tape</dt><dd>{_escape(config.get("market_tape", "true"))}</dd>
        <dt>Query</dt><dd>{_escape(query_preview or "n/a")}</dd>
      </dl>
      <details>
        <summary>Prompt preview</summary>
        <p class="caption">{_escape(prompt_preview or "No prompt loaded.")}</p>
      </details>
    </article>"""


def _render_format_swatch(name: str, config: dict[str, Any]) -> str:
    palette = config.get("palette") if isinstance(config.get("palette"), dict) else {}
    background = _css_rgb(palette.get("background"), fallback="#191d24")
    accent = _css_rgb(palette.get("accent"), fallback="#f5efe7")
    secondary = _css_rgb(palette.get("secondary"), fallback="#a7a9b2")
    return f"""<article class="format-swatch" style="--swatch-bg:{background};--swatch-accent:{accent};--swatch-secondary:{secondary};">
      <span></span>
      <div>
        <strong>{_escape(config.get("label") or name)}</strong>
        <small>{_escape(config.get("signal") or name)}</small>
      </div>
    </article>"""


def _css_rgb(value: Any, fallback: str) -> str:
    if not isinstance(value, list) or len(value) < 3:
        return fallback
    try:
        channels = [int(value[0]), int(value[1]), int(value[2])]
    except (TypeError, ValueError):
        return fallback
    return f"rgb({channels[0]} {channels[1]} {channels[2]})"


def _render_recent_logs(lines: list[str]) -> str:
    if not lines:
        return '<article class="card"><p class="muted">No recent scheduled logs found.</p></article>'
    rows = "\n".join(f"<li>{_escape(line)}</li>" for line in lines[-80:])
    return f"""<article class="card log-card">
      <ol class="log-list">{rows}</ol>
    </article>"""


def _render_format_lab(lab: dict[str, Any]) -> str:
    runs = lab.get("runs") if isinstance(lab.get("runs"), list) else []
    if not runs:
        return """<article class="card">
          <p class="muted">No Format Lab run yet. Trigger <code>/api/format-lab</code> or wait for the hourly workflow.</p>
        </article>"""
    latest = runs[0]
    format_cards = []
    for item in latest.get("formats", []):
        if not isinstance(item, dict):
            continue
        thumbs = "".join(
            f'<img src="{_escape(slide.get("url"))}" alt="{_escape(item.get("id"))} {index}" loading="lazy">'
            for index, slide in enumerate(item.get("slides", [])[:3], 1)
            if isinstance(slide, dict) and slide.get("url")
        )
        if not thumbs:
            thumbs = '<p class="muted">Images generated, but media URLs need PUBLIC_MEDIA_SECRET.</p>'
        format_cards.append(
            f"""<article class="card lab-format">
              <h3>{_escape(item.get("label") or item.get("id"))}</h3>
              <div class="lab-thumbs">{thumbs}</div>
            </article>"""
        )
    cards = "\n".join(format_cards) or '<article class="card"><p class="muted">No lab formats found.</p></article>'
    return f"""<article class="card lab-head">
      <div class="run-head">
        <div>
          <h3>Latest lab: {_escape(latest.get("id"))}</h3>
          <p class="muted">{_escape(latest.get("age"))} · {_escape(latest.get("publish_status"))}</p>
        </div>
        <span class="pill neutral">Lab only</span>
      </div>
      <p class="muted">{_escape(latest.get("benchmark") or "Margin-inspired visual prototypes translated into Cronisphere formats.")}</p>
    </article>
    <div class="lab-grid">{cards}</div>"""


def _render_run_card(run: dict[str, Any]) -> str:
    slides = "".join(
        f'<img src="{_escape(slide.get("url"))}" alt="{_escape(slide.get("name"))}" loading="lazy">'
        for slide in run.get("slides", [])
        if slide.get("url")
    )
    caption = _escape(run.get("caption", ""))[:2200]
    error = f'<p class="error">{_escape(run.get("error"))}</p>' if run.get("error") else ""
    media_id = run.get("instagram_media_id") or "n/a"
    trace_html = _render_decision_trace(run.get("decision_trace") or {})
    return f"""<article class="run card">
  <div class="run-head">
    <div>
      <h3>{_escape(run.get("topic") or run.get("id"))}</h3>
      <p class="muted">{_escape(run.get("id"))} · {_escape(run.get("age"))}</p>
    </div>
    <span class="pill {run.get('publish_status', 'unknown')}">{_escape(run.get('publish_status', 'unknown'))}</span>
  </div>
  <div class="thumbs">{slides}</div>
  <dl class="compact">
    <dt>Preview</dt><dd>{_escape(run.get("preview_status"))}</dd>
    <dt>Instagram media</dt><dd>{_escape(media_id)}</dd>
    <dt>Image provider</dt><dd>{_escape(run.get("image_provider") or "unknown")}</dd>
    <dt>Model</dt><dd>{_escape(run.get("openrouter_model") or "unknown")}</dd>
  </dl>
  {error}
  <details>
    <summary>Caption</summary>
    <p class="caption">{caption}</p>
  </details>
  {trace_html}
</article>"""


def _render_decision_trace(trace: dict[str, Any]) -> str:
    if not trace:
        return """<details>
    <summary>Decision trace</summary>
    <p class="muted">No structured trace for this run.</p>
  </details>"""

    source = trace.get("source_decision") if isinstance(trace.get("source_decision"), dict) else {}
    copy = trace.get("copy") if isinstance(trace.get("copy"), dict) else {}
    images = trace.get("images") if isinstance(trace.get("images"), dict) else {}
    quality = trace.get("quality") if isinstance(trace.get("quality"), dict) else {}
    selected = source.get("selected") if isinstance(source.get("selected"), dict) else {}
    candidates = source.get("candidates") if isinstance(source.get("candidates"), list) else []
    rejected = source.get("rejected") if isinstance(source.get("rejected"), list) else []

    candidate_rows = "".join(_render_candidate_row(candidate) for candidate in candidates[:8])
    if not candidate_rows:
        candidate_rows = '<li class="muted">No candidate ranking available.</li>'
    rejected_rows = "".join(
        f"<li><strong>{_escape(item.get('reason'))}</strong> - {_escape(item.get('title'))}</li>"
        for item in rejected[:8]
        if isinstance(item, dict)
    )
    if not rejected_rows:
        rejected_rows = '<li class="muted">No rejected duplicate/theme candidates recorded.</li>'

    slides = copy.get("slides") if isinstance(copy.get("slides"), list) else []
    base_slides = copy.get("base_slides") if isinstance(copy.get("base_slides"), list) else []
    raw_result = copy.get("raw_result") if isinstance(copy.get("raw_result"), dict) else {}
    raw_json = json.dumps(raw_result, ensure_ascii=False, indent=2)[:5000] if raw_result else ""
    base_slide_rows = "".join(
        f"<li><strong>Base {index}</strong>: {_escape(slide)}</li>"
        for index, slide in enumerate(base_slides[:4], 1)
    )
    if not base_slide_rows:
        base_slide_rows = '<li class="muted">No base model slides recorded.</li>'
    slide_rows = "".join(
        f"<li><strong>Slide {index}</strong>: {_escape(slide)}</li>"
        for index, slide in enumerate(slides[:4], 1)
    )
    if not slide_rows:
        slide_rows = '<li class="muted">No slide parsing available.</li>'

    backgrounds = images.get("backgrounds") if isinstance(images.get("backgrounds"), list) else []
    background_rows = "".join(f"<li>{_escape(Path(str(path)).name)}</li>" for path in backgrounds[:6])
    if not background_rows:
        background_rows = '<li class="muted">No external backgrounds recorded.</li>'

    return f"""<details class="trace">
    <summary>Decision trace</summary>
    <div class="trace-grid">
      <section>
        <h4>Selected story</h4>
        <dl class="compact">
          <dt>Source</dt><dd>{_escape(selected.get("source") or "unknown")}</dd>
          <dt>Score</dt><dd>{_escape(selected.get("score") or "n/a")}</dd>
          <dt>Title</dt><dd>{_escape(selected.get("title") or "n/a")}</dd>
          <dt>Query</dt><dd>{_escape(source.get("query") or "n/a")}</dd>
        </dl>
      </section>
      <section>
        <h4>Copy</h4>
        <dl class="compact">
          <dt>Model</dt><dd>{_escape(copy.get("model") or "unknown")}</dd>
          <dt>Slides</dt><dd>{_escape(len(slides))}</dd>
          <dt>Quality</dt><dd>{_escape(quality.get("status") or "unknown")}</dd>
          <dt>Images</dt><dd>{_escape(images.get("background_count", 0))} backgrounds</dd>
        </dl>
      </section>
    </div>
    <h4>Candidate ranking</h4>
    <ol class="trace-list">{candidate_rows}</ol>
    <h4>Rejected alternatives</h4>
    <ul class="trace-list">{rejected_rows}</ul>
    <h4>OpenRouter/model output</h4>
    <ol class="trace-list">{base_slide_rows}</ol>
    <details>
      <summary>Raw structured copy JSON</summary>
      <pre class="json-block">{_escape(raw_json or "No raw model result recorded.")}</pre>
    </details>
    <h4>Parsed slides</h4>
    <ol class="trace-list">{slide_rows}</ol>
    <h4>Image sources</h4>
    <ul class="trace-list">{background_rows}</ul>
  </details>"""


def _render_candidate_row(candidate: Any) -> str:
    if not isinstance(candidate, dict):
        return ""
    reasons = candidate.get("reasons") if isinstance(candidate.get("reasons"), dict) else {}
    reason_bits = ", ".join(
        f"{key}={value:g}" if isinstance(value, float) else f"{key}={value}"
        for key, value in reasons.items()
    )
    return (
        f"<li><strong>#{_escape(candidate.get('rank'))} "
        f"{_escape(candidate.get('source'))}</strong> "
        f"score {_escape(candidate.get('score'))}: {_escape(candidate.get('title'))}"
        f"<br><span class=\"muted\">{_escape(reason_bits)}</span></li>"
    )


def _metric_card(label: str, value: Any) -> str:
    return f"""<article class="card metric">
  <p class="muted">{_escape(label)}</p>
  <strong>{_escape(value or "not set")}</strong>
</article>"""


def _missing(name: str) -> dict[str, Any]:
    return {"status": "missing", "details": {"required": name}}


def _error(message: str, exc: Exception) -> dict[str, Any]:
    return {"status": "error", "error": f"{message}: {_redact(str(exc))}"[:320], "details": {}}


def _http_error(resp: requests.Response) -> dict[str, Any]:
    message = resp.text[:260]
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            message = payload.get("error", {}).get("message") or payload.get("message") or message
    except ValueError:
        pass
    return {"status": "error", "error": _redact(f"HTTP {resp.status_code}: {message}")[:320], "details": {}}


def _redact(text: str) -> str:
    for secret_name in (
        "OPENROUTER_API_KEY",
        "OPENROUTERKEY",
        "PEXELS_API_KEY",
        "PIXABAY_API_KEY",
        "IG_GRAPH_ACCESS_TOKEN",
        "TELEGRAM_BOT_TOKEN",
        "DASHBOARD_SECRET",
    ):
        secret = os.getenv(secret_name, "").strip()
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _created_from_name(path: Path) -> str | None:
    try:
        return datetime.strptime(path.name, "%Y-%m-%d_%H-%M").replace(tzinfo=timezone.utc).isoformat()
    except ValueError:
        return None


def _from_timestamp(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(microsecond=0).isoformat()


def _format_unix(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(value), timezone.utc).replace(microsecond=0).isoformat()
    except (TypeError, ValueError, OSError):
        return str(value)


def _age(iso_value: str | None) -> str:
    if not iso_value:
        return "unknown"
    try:
        created = datetime.fromisoformat(iso_value.replace("Z", "+00:00"))
    except ValueError:
        return "unknown"
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    seconds = max(0, int((datetime.now(timezone.utc) - created).total_seconds()))
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _escape(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


_CSS = """
:root {
  color-scheme: dark;
  --bg: #08090b;
  --panel: #12151a;
  --panel-2: #191d24;
  --text: #f5efe7;
  --muted: #a7a9b2;
  --line: #303542;
  --ok: #38d39f;
  --warn: #f2c766;
  --error: #ff6b6b;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.shell { width: min(1180px, calc(100% - 32px)); margin: 0 auto; padding: 40px 0; }
.shell.narrow { width: min(840px, calc(100% - 32px)); }
.hero, .topbar { border-bottom: 1px solid var(--line); padding-bottom: 28px; margin-bottom: 28px; }
.topbar { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; }
.eyebrow { color: var(--muted); text-transform: uppercase; letter-spacing: .12em; font-size: 12px; margin: 0 0 8px; }
h1, h2, h3, p { margin-top: 0; }
h1 { font-size: clamp(34px, 5vw, 64px); line-height: 1; margin-bottom: 12px; }
h2 { font-size: 20px; margin: 30px 0 14px; }
h3 { font-size: 17px; margin-bottom: 12px; }
h4 { font-size: 14px; margin: 18px 0 8px; color: var(--text); }
.muted, .footnote { color: var(--muted); }
code { background: var(--panel-2); border: 1px solid var(--line); border-radius: 6px; padding: 2px 6px; }
.cards { display: grid; gap: 14px; }
.cards.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.cards.four, .cards.providers { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.slot-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.format-swatches { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
.format-swatch { align-items: center; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; display: inline-flex; gap: 10px; padding: 10px 12px; }
.format-swatch span { background: linear-gradient(135deg, var(--swatch-bg), var(--swatch-bg) 48%, var(--swatch-accent) 49%, var(--swatch-accent) 68%, var(--swatch-secondary) 69%); border: 1px solid var(--line); display: block; height: 34px; width: 34px; }
.format-swatch strong, .format-swatch small { display: block; }
.format-swatch small { color: var(--muted); font-size: 12px; }
.lab-head { margin-bottom: 14px; }
.lab-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.lab-format h3 { margin-bottom: 12px; }
.lab-thumbs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.lab-thumbs img { width: 100%; aspect-ratio: 4 / 5; object-fit: cover; border: 1px solid var(--line); border-radius: 6px; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 18px; }
a.card { color: inherit; display: block; text-decoration: none; }
.link-card { min-height: 180px; transition: border-color .15s ease, transform .15s ease; }
.link-card:hover { border-color: rgba(245, 239, 231, .55); transform: translateY(-1px); }
.card-action { color: var(--text); display: inline-flex; font-weight: 700; margin-top: 8px; }
.button { color: var(--bg); background: var(--text); border-radius: 6px; padding: 10px 14px; text-decoration: none; font-weight: 700; white-space: nowrap; }
.pill { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; padding: 3px 9px; margin-bottom: 12px; font-size: 12px; text-transform: uppercase; }
.pill.ok, .pill.published { color: var(--ok); border-color: rgba(56, 211, 159, .4); }
.pill.warn, .pill.publishing { color: var(--warn); border-color: rgba(242, 199, 102, .45); }
.pill.error, .pill.failed { color: var(--error); border-color: rgba(255, 107, 107, .45); }
.pill.missing, .pill.unknown, .pill.neutral, .pill.not_requested { color: var(--muted); }
dl { display: grid; grid-template-columns: minmax(90px, .8fr) 1.2fr; gap: 7px 12px; margin: 0; }
dt { color: var(--muted); }
dd { margin: 0; overflow-wrap: anywhere; }
.runs { display: grid; gap: 16px; }
.run-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.thumbs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 12px 0; }
.thumbs img { width: 100%; aspect-ratio: 4 / 5; object-fit: cover; border-radius: 6px; border: 1px solid var(--line); }
.compact { margin: 12px 0; }
.caption { white-space: pre-wrap; color: var(--muted); }
.error { color: var(--error); }
summary { cursor: pointer; color: var(--text); }
.trace { margin-top: 12px; border-top: 1px solid var(--line); padding-top: 12px; }
.trace-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.trace-list { margin: 0; padding-left: 22px; color: var(--text); }
.trace-list li { margin: 8px 0; overflow-wrap: anywhere; }
.log-list { color: var(--muted); font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; margin: 0; max-height: 420px; overflow: auto; padding-left: 20px; }
.log-list li { margin: 6px 0; overflow-wrap: anywhere; }
.json-block { background: var(--panel-2); border: 1px solid var(--line); border-radius: 6px; color: var(--muted); font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; max-height: 360px; overflow: auto; padding: 12px; white-space: pre-wrap; }
@media (max-width: 900px) {
  .cards.two, .cards.four, .cards.providers, .slot-grid, .lab-grid { grid-template-columns: 1fr; }
  .trace-grid { grid-template-columns: 1fr; }
  .topbar, .run-head { display: block; }
  .button { display: inline-block; margin-top: 12px; }
}
"""

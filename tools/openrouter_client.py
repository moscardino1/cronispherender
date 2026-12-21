"""
tools/openrouter_client.py
Interacts with OpenRouter API to generate structured Instagram copy.
Reuses the "The Sentinel" persona and structured JSON output.
"""

from __future__ import annotations
import json
import math
import os
import random
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
import requests
from dotenv import load_dotenv
from rich.console import Console

# Reuse the prompts and helpers from ollama_client
from tools.ollama_client import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE, _extract_json, _validate_and_fix

load_dotenv()

console = Console()

_API_KEY = (os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTERKEY", "")).strip()
_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
_MODELS_URL = "https://openrouter.ai/api/v1/models"
_RATE_LIMIT_CACHE_PATH = Path(os.getenv("OPENROUTER_RATE_LIMIT_CACHE", "data/openrouter_rate_limits.json"))
_RATE_LIMIT_COOLDOWN_SECONDS = 7200
try:
    _RATE_LIMIT_COOLDOWN_SECONDS = int(os.getenv("OPENROUTER_RATE_LIMIT_COOLDOWN_SECONDS", "7200"))
except ValueError:
    pass

# Cache for discovered free models
_CACHED_FREE_MODELS = []
_CACHED_REVIEW_MODELS = {}
_REVIEW_REQUESTS = ContextVar("review_requests", default=0)
_REVIEW_REQUEST_LIMIT = 24
_DAILY_QUOTA_RESET = 0.0
_DAILY_QUOTA_MESSAGE = ""


class DailyFreeQuotaExhausted(RuntimeError):
    """An account-wide daily limit cannot be recovered by switching models."""


class ReviewUnavailable(RuntimeError):
    """No review was obtained; callers must not turn this into an approval."""

    def __init__(self, message, *, provider=None, modality=None, reset_at=None, status=None):
        super().__init__(message)
        self.provider, self.modality, self.reset_at = provider, modality, reset_at
        self.status = status


class ReviewBudgetExhausted(ReviewUnavailable):
    """The episode cap applies across both providers."""


class ProvidersUnavailable(ReviewUnavailable):
    """Every eligible route failed before an approved result was obtained."""

    def __init__(self, failures):
        self.statuses = {provider: status for provider, status, _ in failures}
        resets = [reset for _, _, reset in failures if reset and reset > time.time()]
        details = " ".join(f"{provider}={status}" for provider, status in self.statuses.items())
        super().__init__(f"provider_unavailable {details}", modality="text",
                         reset_at=min(resets, default=None))


class FootageReviewUnavailable(ReviewUnavailable):
    """No subject verdict was issued. Resume the same footage plan later."""

    @classmethod
    def from_error(cls, error):
        return cls(str(error), provider=error.provider, modality="vision", reset_at=error.reset_at)


def require_vision_review_available():
    """Avoid starting footage work while the required free vision quota is known exhausted."""
    from tools.review_retry_state import provider_reset
    reset = max(_DAILY_QUOTA_RESET, provider_reset('openrouter'))
    if reset > time.time():
        raise ReviewUnavailable('OpenRouter free vision review quota is exhausted',
                                provider='openrouter', modality='vision', reset_at=reset)
    from tools.review_budget import current_lane, require_lane_budget, config
    require_lane_budget(current_lane.get(), config()['min_to_start_footage'])


def remaining_review_requests():
    """Remaining request allowance in the current episode review context."""
    return max(0, _REVIEW_REQUEST_LIMIT - _REVIEW_REQUESTS.get())


@contextmanager
def review_request_budget():
    """Bound one episode, including revisions, without sharing concurrent counters."""
    token = _REVIEW_REQUESTS.set(0)
    try:
        yield
    finally:
        _REVIEW_REQUESTS.reset(token)


def _retry_delay(value, attempt):
    from email.utils import parsedate_to_datetime

    if value:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            try:
                seconds = parsedate_to_datetime(value).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError):
                seconds = math.nan
        if math.isfinite(seconds):
            return max(0, seconds)
    return 2 * (2 ** attempt)


def actions_fast_fail():
    return os.getenv("ACTIONS_PROVIDER_FAST_FAIL") == "1"


def model_identity(model):
    return str(model).removeprefix("groq/").removesuffix(":free")


def provider_attempt(provider, model, status):
    print(f"PROVIDER_ATTEMPT provider={provider} model={model} status={status}", flush=True)


def provider_served(provider, model):
    print(f"PROVIDER_SERVED provider={provider} model={model}", flush=True)


def actions_provider_unavailable(provider, status, retry_after=None, modality=None):
    from tools.review_retry_state import provider_reset, remember_provider

    now = time.time()
    retry_at = now + _retry_delay(retry_after, 0) if retry_after else 0
    if modality == "text" and retry_at > now:
        remember_provider(f"{provider}_text", retry_at)
    reset_at = max(provider_reset(provider), retry_at)
    raise ReviewUnavailable(f"{provider} provider unavailable ({status})", provider=provider,
                            modality=modality, reset_at=reset_at if reset_at > now else None, status=status)


def _check_provider_cooldown(provider):
    from tools.review_retry_state import provider_reset

    reset = max(provider_reset(provider), provider_reset(f"{provider}_text"))
    if provider == "openrouter":
        reset = max(reset, _DAILY_QUOTA_RESET)
    if reset > time.time():
        raise ReviewUnavailable(f"{provider} provider cooldown", provider=provider,
                                modality="text", reset_at=reset, status="cooldown")


def _route_text(primary, openrouter, groq):
    """Visit each configured text provider once, without bouncing back."""
    routes = [("openrouter", openrouter)]
    if os.getenv("GROQ_API_KEY", "").strip():
        entry = ("groq", groq)
        if primary == "groq":
            routes.insert(0, entry)
        else:
            routes.append(entry)
    fast = actions_fast_fail()
    failures = []
    for provider, complete in routes:
        try:
            if fast:
                _check_provider_cooldown(provider)
            return complete()
        except ReviewBudgetExhausted:
            raise
        except RuntimeError as exc:
            if not fast and provider == routes[-1][0]:
                raise
            reset = getattr(exc, "reset_at", None)
            status = getattr(exc, "status", None)
            if isinstance(exc, DailyFreeQuotaExhausted):
                reset, status = _DAILY_QUOTA_RESET, "HTTP 429 daily_quota"
            status = status or type(exc).__name__
            print(f"PROVIDER_FALLTHROUGH provider={provider} status={status}", flush=True)
            failures.append((provider, status, reset))
    error = ProvidersUnavailable(failures)
    print(error, flush=True)
    raise error


def consume_review_request():
    if _REVIEW_REQUESTS.get() >= _REVIEW_REQUEST_LIMIT:
        raise ReviewBudgetExhausted("Free review request budget exhausted; retry on a later run")
    _REVIEW_REQUESTS.set(_REVIEW_REQUESTS.get() + 1)


_OR_MINUTE = "openrouter_free_tier_per_minute"
_OR_DAILY = "openrouter_free_tier_daily"
_OR_UPSTREAM = "upstream_provider_shared_pool"
_OR_THROTTLE_KINDS = frozenset({_OR_MINUTE, _OR_DAILY, _OR_UPSTREAM})
_OR_MAX_INLINE_WAIT = 65


def _throttle_fields(response, deadline):
    """Extract a small set of verified diagnostics, never return raw provider data."""
    metadata = {}
    try:
        body = bytearray()
        for part in response.iter_content(chunk_size=4096):
            if time.monotonic() >= deadline or len(body) + len(part) > 32768:
                break
            body.extend(part)
        else:
            metadata = json.loads(body).get("error", {}).get("metadata", {})
    except (ValueError, TypeError, AttributeError, requests.RequestException):
        pass
    if not isinstance(metadata, dict):
        metadata = {}
    raw_kind = metadata.get("limit_source")
    kind = raw_kind if isinstance(raw_kind, str) and raw_kind in _OR_THROTTLE_KINDS else "unknown"
    nested = metadata.get("headers")
    allowed = {"x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset", "retry-after"}
    field_sources = []
    for container in (response.headers, nested):
        if hasattr(type(container), "items"):
            field_sources.append({k.lower(): v for k,v in container.items()
                                  if isinstance(k,str) and k.lower() in allowed})

    def integers(name, width):
        values = []
        for source in field_sources:
            v = source.get(name)
            if isinstance(v,(int,str)) and not isinstance(v,bool) and re.fullmatch(r"[0-9]{1,%d}" % width, str(v)):
                values.append(int(v))
        return values

    limits = integers("x-ratelimit-limit",7)
    remaining = integers("x-ratelimit-remaining",7)
    now = time.time()
    resets = [v/1000 for v in integers("x-ratelimit-reset",13) if now-2 <= v/1000 <= now+7*86400]
    retries = []
    for source in field_sources:
        v = source.get("retry-after")
        if isinstance(v,(str,int)) and not isinstance(v,bool) and len(str(v))<=48:
            raw = str(v)
            if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,3})?", raw):
                retries.append(float(raw))
            else:
                from email.utils import parsedate_to_datetime
                try:
                    parsed = parsedate_to_datetime(raw)
                    if parsed.tzinfo is not None:
                        seconds = parsed.timestamp()-now
                        if 0 <= seconds <= 7*86400:
                            retries.append(seconds)
                except (ValueError,TypeError,OverflowError):
                    pass
    wait = max([0, *retries, *(reset-now for reset in resets)]) if retries or resets else None
    limit = limits[0] if limits and len(set(limits))==1 else None
    print(json.dumps({"event":"openrouter_throttle","class":kind,"limit":limit,
                      "remaining":min(remaining,default=None),
                      "reset_epoch":math.ceil(max(resets)) if resets else None,
                      "retry_after_seconds":math.ceil(max(retries)) if retries else None},sort_keys=True),flush=True)
    return kind, limit, wait, max(resets,default=None), bool(limits and set(limits)!={20})


def _hold_daily_quota(reset_epoch=None, limit=None):
    global _DAILY_QUOTA_RESET, _DAILY_QUOTA_MESSAGE
    _DAILY_QUOTA_RESET = reset_epoch or (time.time() // 86400 + 1) * 86400
    from tools.review_retry_state import remember_provider
    remember_provider("openrouter", _DAILY_QUOTA_RESET)
    reset_at = datetime.fromtimestamp(_DAILY_QUOTA_RESET, timezone.utc).isoformat()
    count = str(limit) if type(limit) is int else "account"
    _DAILY_QUOTA_MESSAGE = f"OpenRouter daily free quota exhausted ({count} requests/day); resets at {reset_at}. " \
                           "Model fallback cannot bypass this account-wide limit."
    raise DailyFreeQuotaExhausted(_DAILY_QUOTA_MESSAGE)


def _review_request(key, payload, deadline, *, minute_retry_used=None):
    """Retry transient transport failures within the existing episode cap."""
    fast = actions_fast_fail()
    vision = isinstance((payload.get("messages") or [{}])[-1].get("content"), list)
    if minute_retry_used is None:
        minute_retry_used = [False]
    for attempt in range(2):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ReviewUnavailable("Free review deadline reached")
        consume_review_request()
        from tools.review_budget import current_lane, record_call, require_lane_budget
        require_lane_budget(current_lane.get(), 1)
        record_call()
        start = time.monotonic()
        status, delay = "transport", 0
        try:
            with requests.post(_BASE_URL, headers={"Authorization": f"Bearer {key}"}, json=payload,
                               timeout=(min(5 if fast else 10, remaining), min(20 if fast else 40 if vision else 45, remaining)),
                               stream=True) as response:
                status = response.status_code
                if status == 429 and fast and not vision and str(payload.get("model", "")).endswith(":free"):
                    kind, limit, wait, reset_epoch, wrong_limit = _throttle_fields(response, deadline)
                    if kind == _OR_DAILY:
                        _hold_daily_quota(reset_epoch, limit)
                    if (kind == _OR_MINUTE and not wrong_limit and attempt == 0 and not minute_retry_used[0]
                            and wait is not None and wait + .25 <= _OR_MAX_INLINE_WAIT
                            and deadline-time.monotonic() >= wait+8):
                        minute_retry_used[0] = True
                        delay = wait+.25
                    else:
                        # Keep the provider fallback. Only the parsed numeric delay
                        # survives; no raw headers are allowed into diagnostics.
                        actions_provider_unavailable("openrouter", "HTTP 429", str(wait) if wait is not None else None, "text")
                elif status == 429:
                    _check_daily_quota(response)
                if not delay and fast and (status in {408, 425, 429} or status >= 500):
                    actions_provider_unavailable("openrouter", f"HTTP {status}", response.headers.get("Retry-After"),
                                                 "vision" if vision else "text")
                if status == 200:
                    chunks, size = [], 0
                    for chunk in response.iter_content(chunk_size=None):
                        size += len(chunk)
                        if time.monotonic() >= deadline or size > 1_000_000:
                            raise ValueError("Review response exceeded bounds")
                        chunks.append(chunk)
                    return status, json.loads(b"".join(chunks))
                if not delay:
                    wait = _retry_delay(response.headers.get("Retry-After"), attempt) + random.uniform(.15, .65)
                    if (attempt or (status not in {408, 425, 429} and status < 500)
                            or wait > 30 or deadline - time.monotonic() < wait + 3):
                        return status, None
                    delay = wait
        except (requests.ConnectionError, requests.Timeout) as exc:
            status = type(exc).__name__
            if fast:
                actions_provider_unavailable("openrouter", status, modality="vision" if vision else "text")
            wait = _retry_delay(None, attempt) + random.uniform(.15, .65)
            if attempt or deadline - time.monotonic() < wait + 3:
                raise
            delay = wait
        except ValueError:
            status = "malformed_response"
            raise
        finally:
            if vision:
                print(f"FOOTAGE_REVIEW_ATTEMPT provider=openrouter model={payload['model']} status={status} "
                      f"latency_seconds={time.monotonic() - start:.2f} retry_delay_seconds={delay:.2f}", flush=True)
            else:
                provider_attempt("openrouter", payload.get("model", "unknown"), status)
        if delay:
            time.sleep(delay)


def review_json(*, system: str, user: str, images=(), max_tokens: int = 2500, exclude_models=()) -> dict:
    """Generic bounded JSON/image review. Only discovered zero-price models.

    Images are local JPEG/PNG bytes, never remote URLs or caller credentials.
    Business rules and verdict validation belong to the caller.
    """
    kwargs = dict(system=system, user=user, max_tokens=max_tokens, exclude_models=exclude_models)
    if images:
        # The configured Groq Free route is text-only.
        return _review_json_openrouter(images=images, **kwargs)
    from tools.groq_client import generate_json as groq_json

    return _route_text(os.getenv("REVIEW_PRIMARY_PROVIDER", "openrouter").strip().lower(),
                       lambda: _review_json_openrouter(**kwargs),
                       lambda: groq_json(include_model=True, before_request=consume_review_request, **kwargs))


def _review_json_openrouter(*, system, user, images=(), max_tokens, exclude_models):
    import base64
    from decimal import Decimal, InvalidOperation
    from tools.review_retry_state import provider_reset

    key = (os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTERKEY", "")).strip()
    reset = max(_DAILY_QUOTA_RESET, provider_reset("openrouter"))
    if not key or reset > time.time():
        raise ReviewUnavailable("Free review credentials/quota unavailable", provider='openrouter',
                                modality='vision' if images else 'text', reset_at=reset if reset > time.time() else None)
    vision = bool(images)
    models = _CACHED_REVIEW_MODELS.get(vision)
    if models is None:
        try:
            response = requests.get(_MODELS_URL, timeout=(5, 20))
            response.raise_for_status()
            candidates = []
            for item in response.json()["data"]:
                architecture, prices = item.get("architecture", {}), item.get("pricing", {})
                try:
                    free = ("prompt" in prices and "completion" in prices
                            and all(Decimal(str(value)) == 0 for value in prices.values()))
                except (InvalidOperation, ValueError, TypeError):
                    free = False
                if (free and "text" in architecture.get("output_modalities", [])
                        and (not vision or "image" in architecture.get("input_modalities", []))
                        and not any(word in item.get("id", "") for word in ("safety", "moderation"))):
                    candidates.append(item)
            # Prefer the non-reasoning multimodal family for short evidence
            # classification; the generic writing rank favours reasoning MoEs.
            candidates.sort(key=lambda m: _free_model_quality_score(m)
                            + (250 if str(m.get("id", "")).startswith("google/gemma-") else 0), reverse=True)
            models = [item["id"] for item in candidates]
            if not models:
                raise ValueError("No free model with the required modalities")
            _CACHED_REVIEW_MODELS[vision] = models
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise ReviewUnavailable("Free review model discovery failed") from exc
    content = [{"type": "text", "text": user}]
    for payload in images:
        if not isinstance(payload, bytes) or not 0 < len(payload) <= 5_000_000:
            raise ValueError("Review images must be bounded local bytes")
        mime = "image/png" if payload.startswith(b"\x89PNG") else "image/jpeg"
        content.append({"type": "image_url", "image_url": {
            "url": f"data:{mime};base64," + base64.b64encode(payload).decode()}})
    deadline = time.monotonic() + 150
    excluded = {model_identity(model) for model in exclude_models}
    choices = [model for model in _filter_rate_limited_models(models) if model_identity(model) not in excluded]
    failures = []
    minute_retry_used = [False]  # one extra call across all candidate models for this review step
    for model in choices[:4 if vision else 3]:
        if time.monotonic() >= deadline:
            failures.append("review deadline reached")
            break
        try:
            status, data = _review_request(key,
                    {"model": model, "messages": [{"role": "system", "content": system},
                          {"role": "user", "content": content if vision else user}],
                          "temperature": 0.1, "max_tokens": max_tokens,
                          "provider": {"max_price": {"prompt": 0, "completion": 0, "image": 0, "request": 0}},
                          "reasoning": {"enabled": False}, "response_format": {"type": "json_object"}}, deadline,
                    minute_retry_used=minute_retry_used)
            if status == 429:
                _remember_rate_limited_model(model)
            if status != 200:
                failures.append(f"{model}: HTTP {status}")
                continue
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                failures.append(f"{model}: truncated JSON response")
                continue
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", choice["message"]["content"].strip())
            result = json.loads(raw)
            actual_model = data.get("model") or model
            if isinstance(result, dict) and model_identity(actual_model) not in excluded:
                provider_served("openrouter", actual_model)
                return {**result, "_review_model": actual_model}
            failures.append(f"{model}: non-object or excluded-model response")
            if vision:
                print(f"FOOTAGE_REVIEW_RESPONSE model={model} status=malformed_response", flush=True)
        except DailyFreeQuotaExhausted as exc:
            raise ReviewUnavailable("Daily free review quota exhausted", provider='openrouter',
                                    modality='vision' if vision else 'text', reset_at=_DAILY_QUOTA_RESET or None,
                                    status='HTTP 429 daily_quota') from exc
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            # Report status/type only: response bodies, prompts and image bytes
            # can contain private data and are not needed to diagnose an outage.
            failures.append(f"{model}: {type(exc).__name__}")
            if vision and not isinstance(exc, requests.RequestException):
                print(f"FOOTAGE_REVIEW_RESPONSE model={model} status=malformed_response", flush=True)
            continue
    reason = "; ".join(failures) or "no eligible free models outside cooldown/exclusions"
    raise ReviewUnavailable("Free review providers unavailable; no approval issued: " + reason)


def _check_daily_quota(response):
    global _DAILY_QUOTA_RESET, _DAILY_QUOTA_MESSAGE
    try:
        metadata = response.json().get("error", {}).get("metadata", {})
        if metadata.get("limit_source") != "openrouter_free_tier_daily":
            return
        headers = metadata.get("headers") or {}
        reset = headers.get("X-RateLimit-Reset")
        reset_at = datetime.fromtimestamp(int(reset) / 1000, timezone.utc).isoformat() if reset else "the next UTC day"
        limit = headers.get("X-RateLimit-Limit", "account")
    except (ValueError, TypeError, AttributeError, OverflowError):
        return
    response.close()
    _DAILY_QUOTA_RESET = int(reset) / 1000 if reset else (time.time() // 86400 + 1) * 86400
    from tools.review_retry_state import remember_provider
    remember_provider("openrouter", _DAILY_QUOTA_RESET)
    _DAILY_QUOTA_MESSAGE = f"OpenRouter daily free quota exhausted ({limit} requests/day); resets at {reset_at}. " \
                           "Model fallback cannot bypass this account-wide limit."
    raise DailyFreeQuotaExhausted(_DAILY_QUOTA_MESSAGE)


def get_available_free_models() -> list[str]:
    """Dynamically fetch currently available free models from OpenRouter."""
    global _CACHED_FREE_MODELS
    if _CACHED_FREE_MODELS:
        return _CACHED_FREE_MODELS

    try:
        headers = {"Authorization": f"Bearer {_API_KEY}"} if _API_KEY else {}
        resp = requests.get(_MODELS_URL, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            models = data.get("data", [])
            free_models = [m for m in models if _is_free_model(m)]
            ranked = sorted(free_models, key=_free_model_quality_score, reverse=True)
            _CACHED_FREE_MODELS = [str(m.get("id")) for m in ranked if m.get("id")]
            return _CACHED_FREE_MODELS
    except Exception as e:
        console.print(f"[dim]⚠ Errore durante auto-discovery modelli: {e}[/dim]")
    
    # Absolute fallback if API fails
    return ["meta-llama/llama-3.2-3b-instruct:free", "mistralai/mistral-7b-instruct:free"]


def _is_free_model(model: dict) -> bool:
    model_id = str(model.get("id") or "")
    if ":free" in model_id:
        return True
    pricing = model.get("pricing") if isinstance(model.get("pricing"), dict) else {}
    prompt_price = str(pricing.get("prompt", "")).strip()
    completion_price = str(pricing.get("completion", "")).strip()
    return prompt_price in {"0", "0.0", "0.000000"} and completion_price in {"0", "0.0", "0.000000"}


def _free_model_quality_score(model: dict) -> float:
    model_id = str(model.get("id") or "").lower()
    name = str(model.get("name") or "").lower()
    text = f"{model_id} {name}"
    score = 0.0

    # Prefer currently strong free large/MoE models when OpenRouter exposes them.
    priority_keywords = {
        "tencent/hy3": 180,
        "gpt-oss-120b": 170,
        "qwen3": 150,
        "qwen-3": 150,
        "llama-3.3": 145,
        "nemotron": 140,
        "deepseek": 135,
        "gemma-3": 120,
        "mistral": 70,
    }
    for keyword, weight in priority_keywords.items():
        if keyword in text:
            score += weight

    for size, weight in (
        ("405b", 90),
        ("295b", 85),
        ("120b", 80),
        ("70b", 60),
        ("32b", 35),
        ("27b", 30),
        ("14b", 20),
        ("8b", 10),
    ):
        if size in text:
            score += weight

    supported = model.get("supported_parameters")
    if isinstance(supported, list):
        supported_text = " ".join(str(item).lower() for item in supported)
        if "structured_outputs" in supported_text or "response_format" in supported_text:
            score += 25
        if "tools" in supported_text:
            score += 8

    try:
        context_length = int(model.get("context_length") or 0)
    except (TypeError, ValueError):
        context_length = 0
    score += min(context_length / 10000, 20)

    # Keep tiny free demo models as fallbacks, not first-choice editorial writers.
    if any(tiny in text for tiny in ("3b", "1b", "0.5b")):
        score -= 50

    return score

def generate_copy_openrouter(
    topic: str,
    category: str,
    tone: str,
    article_context: str,
) -> dict:
    """Keep the carousel schema and use Groq when OpenRouter is unavailable."""
    try:
        if _DAILY_QUOTA_RESET > time.time():
            raise DailyFreeQuotaExhausted(_DAILY_QUOTA_MESSAGE)
        return _generate_copy_openrouter(topic, category, tone, article_context)
    except RuntimeError as exc:
        if actions_fast_fail() and isinstance(exc, ReviewUnavailable):
            raise
        if not os.getenv("GROQ_API_KEY", "").strip():
            raise
        from tools.groq_client import generate_json as groq_json
        console.print("[yellow]OpenRouter unavailable; using Groq Free for carousel copy.[/yellow]")
        prompt = USER_PROMPT_TEMPLATE.format(topic=topic, category=category,
            article_context=article_context or "Explain the mechanism without inventing specific data.")
        result = groq_json(system=SYSTEM_PROMPT, user=prompt, max_tokens=4000)
        slides = result.get("slides")
        if (not isinstance(slides, list) or len(slides) != 3
                or not all(isinstance(slide, str) and slide.strip() for slide in slides)
                or slides[0] == "What Is Changing Now?"
                or not isinstance(result.get("caption"), str) or not result["caption"].strip()):
            raise RuntimeError("Groq returned unusable carousel copy; no placeholder will be published")
        result = _validate_and_fix(result, topic)
        result["_openrouter_model"] = "groq/free"
        result["_openrouter_attempted_models"] = ["openrouter", "groq/free"]
        return result


def _generate_copy_openrouter(
    topic: str,
    category: str,
    tone: str,
    article_context: str,
) -> dict:
    """Generate Instagram copy as structured JSON via OpenRouter."""

    if not _API_KEY:
        console.print("[red]❌ OPENROUTER_API_KEY non trovata nel file .env[/red]")
        raise RuntimeError("OpenRouter unavailable: missing API credentials")

    user_prompt = USER_PROMPT_TEMPLATE.format(
        topic=topic,
        category=category,
        article_context=article_context or (
            "No article available. Analyze the financial or technical mechanism "
            "under the topic without inventing specific data."
        ),
    )

    headers = {
        "Authorization": f"Bearer {_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/alessandrocarli/Cronisphere", 
        "X-Title": "Cronisphere AI Agent",
    }

    # Discover free models
    available_models = _filter_rate_limited_models(get_available_free_models())
    
    # Ensure the user's preferred model is first if it's free
    pref_model = os.getenv("OPENROUTER_MODEL", "").strip()
    if pref_model and pref_model in available_models:
        available_models.remove(pref_model)
        available_models.insert(0, pref_model)
    elif pref_model and pref_model not in available_models:
        console.print("[dim]Skipping preferred model absent from the available free catalog.[/dim]")

    attempted_models: list[str] = []
    for current_model in available_models[:5]: # Try top 5 best free models
        attempted_models.append(current_model)
        console.print(f"   [dim]Interrogando OpenRouter ({current_model})...[/dim]")
        
        payload = {
            "model": current_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.35,
        }
            
        try:
            from tools.review_budget import record_call
            record_call()
            response = requests.post(_BASE_URL, headers=headers, json=payload, timeout=60)
            
            if response.status_code == 429:
                _check_daily_quota(response)
                _remember_rate_limited_model(current_model)
                console.print(
                    f"   [yellow]⚠ OpenRouter rate limit su {current_model}. "
                    "Lo salto temporaneamente e provo il prossimo...[/yellow]"
                )
                continue

            if response.status_code == 524:
                console.print(f"   [yellow]⚠ Timeout (524) con {current_model}. Provo il prossimo...[/yellow]")
                continue
                
            if response.status_code != 200:
                console.print(f"   [yellow]⚠ Errore {response.status_code} con {current_model}. Provo il prossimo...[/yellow]")
                continue
                
            data = response.json()
            if "choices" not in data:
                continue
                
            choices = data.get("choices") or []
            if not choices:
                continue
            raw = (choices[0].get("message") or {}).get("content")
            if not isinstance(raw, str) or not raw.strip():
                continue
            console.print(f"   [dim]Risposta OpenRouter ricevuta ({len(raw)} caratteri)[/dim]")
            
            result = _extract_json(raw)
            # A parse-error placeholder is not successful editorial copy. Try
            # the next provider instead of rendering a fake success.
            if not isinstance(result, dict) or result.get("slides", [])[:1] == ["What Is Changing Now?"]:
                continue
            if not result.get("caption") or len(result.get("slides") or []) != 3:
                continue
            result = _validate_and_fix(result, topic)
            result["_openrouter_model"] = current_model
            result["_openrouter_attempted_models"] = attempted_models
            return result

        except DailyFreeQuotaExhausted:
            raise
        except Exception as e:
            console.print(f"   [dim]Errore con {current_model}: {e}[/dim]")
            continue

    # If all models fail
    console.print("[red]❌ Tutti i modelli OpenRouter disponibili hanno fallito.[/red]")
    raise RuntimeError("OpenRouter service unavailable: no usable editorial copy from attempted models")


def generate_json(*, system: str, user: str, max_tokens: int = 6000, model: str | None = None,
                  exclude_models=(), include_model=False) -> dict:
    """Keep caller schemas and checks while falling back to a separate Free service."""
    from tools.groq_client import generate_json as groq_json

    routing = {"exclude_models": exclude_models, "include_model": include_model} if exclude_models or include_model else {}
    kwargs = dict(system=system, user=user, max_tokens=max_tokens, **routing)

    def openrouter():
        if _DAILY_QUOTA_RESET > time.time():
            raise DailyFreeQuotaExhausted(_DAILY_QUOTA_MESSAGE)
        return _generate_json_openrouter(model=model, **kwargs)

    return _route_text(os.getenv("JSON_PRIMARY_PROVIDER", "openrouter").strip().lower(),
                       openrouter, lambda: groq_json(**kwargs))


def _json_post_with_retry(*, deadline, **kwargs):
    """Retry the same writing request once; daily exhaustion is never retried."""
    model = kwargs.get("json", {}).get("model", "unknown")
    for attempt in range(2):
        response = None
        try:
            from tools.review_budget import record_call
            record_call()
            response = requests.post(_BASE_URL, **kwargs)
            provider_attempt("openrouter", model, response.status_code)
            if response.status_code == 429:
                try:
                    _check_daily_quota(response)
                except DailyFreeQuotaExhausted as exc:
                    if actions_fast_fail():
                        raise ReviewUnavailable(str(exc), provider="openrouter", modality="text",
                                                reset_at=_DAILY_QUOTA_RESET, status="HTTP 429 daily_quota") from exc
                    raise
            if actions_fast_fail() and (response.status_code in {408, 425, 429} or response.status_code >= 500):
                status, retry_after = response.status_code, response.headers.get("Retry-After")
                response.close()
                actions_provider_unavailable("openrouter", f"HTTP {status}", retry_after, "text")
            if response.status_code not in {408, 425, 429, 500, 502, 503, 504}:
                return response
            try:
                delay = float(response.headers.get("Retry-After", "8"))
            except (ValueError, TypeError):
                delay = 8
        except (requests.ConnectionError, requests.Timeout) as exc:
            provider_attempt("openrouter", model, type(exc).__name__)
            if actions_fast_fail():
                actions_provider_unavailable("openrouter", type(exc).__name__, modality="text")
            delay = 8
            if attempt or deadline - time.monotonic() < delay + 5:
                raise
        if attempt or not 0 < delay <= 30 or deadline - time.monotonic() < delay + 5:
            return response
        if response is not None:
            response.close()
        print(f"OpenRouter temporary writing failure; retrying in {delay:g}s", flush=True)
        time.sleep(delay)


def _generate_json_openrouter(*, system: str, user: str, max_tokens: int = 6000, model: str | None = None,
                  exclude_models=(), include_model=False) -> dict:
    """Generic JSON completion; callers own editorial schemas and validation."""
    if not _API_KEY:
        raise RuntimeError("OpenRouter unavailable: missing API credentials")
    models = _filter_rate_limited_models(get_available_free_models())
    preferred = model or os.getenv("OPENROUTER_MODEL", "").strip()
    if preferred:
        models = [preferred] + [m for m in models if m != preferred]
    excluded = {model_identity(candidate) for candidate in exclude_models}
    models = [candidate for candidate in models if model_identity(candidate) not in excluded]
    failures = []
    deadline = time.monotonic() + 150
    for model in models[:4]:
        if time.monotonic() >= deadline:
            failures.append("JSON request deadline exceeded")
            break
        console.print(f"   [dim]JSON request: {model}[/dim]")
        try:
            response = _json_post_with_retry(deadline=deadline,
                headers={"Authorization": f"Bearer {_API_KEY}"},
                json={"model": model, "messages": [{"role": "system", "content": system},
                      {"role": "user", "content": user}], "temperature": 0.2,
                      "reasoning": {"enabled": False},
                      "response_format": {"type": "json_object"}, "max_tokens": max_tokens,
                      "provider": {"max_price": {"prompt": 0, "completion": 0, "image": 0, "request": 0}}},
                timeout=(5, 20) if actions_fast_fail() else (10, 45), stream=True)
            if response.status_code == 429:
                _check_daily_quota(response)
                _remember_rate_limited_model(model)
            if response.status_code != 200:
                failures.append(f"{model}: HTTP {response.status_code}")
                response.close()
                continue
            # Some endpoints send keepalive bytes indefinitely. Read complete
            # HTTP chunks under a wall-clock budget, not just a socket timeout.
            chunks = []
            size = 0
            try:
                for chunk in response.iter_content(chunk_size=None):
                    if time.monotonic() >= deadline:
                        raise requests.Timeout("JSON deadline exceeded")
                    size += len(chunk)
                    if size > 2_000_000:
                        raise ValueError("JSON response exceeds limit")
                    chunks.append(chunk)
            finally:
                response.close()
            data = json.loads(b"".join(chunks))
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                failures.append(f"{model}: truncated JSON")
                continue
            raw = choice["message"]["content"]
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
            result = json.loads(raw)
            actual_model = data.get("model") or model
            if isinstance(result, dict) and model_identity(actual_model) not in excluded:
                provider_served("openrouter", actual_model)
                return {**result, "_review_model": actual_model} if include_model else result
            failures.append(f"{model}: non-object or excluded-model response")
        except (requests.ConnectionError, requests.Timeout) as exc:
            provider_attempt("openrouter", model, type(exc).__name__)
            if actions_fast_fail():
                actions_provider_unavailable("openrouter", type(exc).__name__, modality="text")
            failures.append(f"{model}: transport unavailable")
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
            failures.append(f"{model}: unusable JSON response")
    raise RuntimeError("JSON generation failed: " + "; ".join(failures))


def _filter_rate_limited_models(models: list[str]) -> list[str]:
    cache = _read_rate_limit_cache()
    now = time.time()
    filtered = [model for model in models if float(cache.get(model, 0) or 0) <= now]
    return filtered or models


def _is_model_rate_limited(model: str) -> bool:
    return float(_read_rate_limit_cache().get(model, 0) or 0) > time.time()


def _remember_rate_limited_model(model: str) -> None:
    cache = _read_rate_limit_cache()
    cache[model] = time.time() + _RATE_LIMIT_COOLDOWN_SECONDS
    _write_rate_limit_cache(cache)


def _read_rate_limit_cache() -> dict[str, float]:
    try:
        payload = json.loads(_RATE_LIMIT_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    now = time.time()
    cleaned: dict[str, float] = {}
    for model, until in payload.items():
        try:
            until_float = float(until)
        except (TypeError, ValueError):
            continue
        if until_float > now:
            cleaned[str(model)] = until_float
    return cleaned


def _write_rate_limit_cache(cache: dict[str, float]) -> None:
    try:
        _RATE_LIMIT_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _RATE_LIMIT_CACHE_PATH.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    except OSError:
        pass

# ── CLI test ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Guerra dei chip Cina USA"
    print(f"\nGenerando copy (OpenRouter) per: '{topic}'\n")
    result = generate_copy_openrouter(
        topic=topic,
        category="tech",
        tone="analitico",
        article_context="Scontro tecnologico tra Washington e Pechino per il controllo dei semiconduttori avanzati."
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))

"""Bounded JSON completions on an independently configured Groq Free account."""
from __future__ import annotations

import json
import os
import time

import requests

URL = "https://api.groq.com/openai/v1/chat/completions"
FREE_MODELS = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")


def generate_json(*, system: str, user: str, max_tokens: int = 6000, exclude_models=(), include_model=False) -> dict:
    from tools.openrouter_client import actions_fast_fail, actions_provider_unavailable

    fast = actions_fast_fail()
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Groq fallback needs GROQ_API_KEY from a Free-plan account")
    preferred = os.getenv("GROQ_JSON_MODEL", FREE_MODELS[0]).strip()
    if preferred not in FREE_MODELS:
        raise RuntimeError("Groq fallback model must be in the supported Free-plan model list")
    models = [preferred, *[m for m in FREE_MODELS if m != preferred]]
    excluded = {str(model).removeprefix("groq/") for model in exclude_models}
    models = [model for model in models if model not in excluded]
    deadline, failures = time.monotonic() + 150, []
    for model in models:
        for attempt in range(2):
            if time.monotonic() >= deadline:
                raise RuntimeError("Groq JSON request deadline exceeded")
            print(f"   Groq Free JSON request: {model}", flush=True)
            payload = {"model": model, "messages": [
                {"role": "system", "content": system + "\nReturn only a JSON object."},
                {"role": "user", "content": user}], "temperature": 0.2,
                "response_format": {"type": "json_object"}, "max_completion_tokens": max_tokens,
                "reasoning_effort": "low" if model.startswith("openai/") else "none",
                "include_reasoning": False}
            try:
                with requests.post(URL, headers={"Authorization": f"Bearer {key}"}, json=payload,
                                   timeout=(5, 20) if fast else (10, 45), stream=True) as response:
                    if response.status_code in {401, 403}:
                        raise RuntimeError(f"Groq credentials rejected (HTTP {response.status_code}); check GROQ_API_KEY")
                    if response.status_code in {408, 425, 429, 500, 502, 503, 504}:
                        try:
                            wait = float(response.headers.get("retry-after", "8"))
                        except (ValueError, TypeError):
                            wait = 8
                        remaining = response.headers.get("x-ratelimit-remaining-requests")
                        if response.status_code == 429 and remaining == "0":
                            from tools.review_retry_state import remember_provider
                            # Groq's remaining-request header identifies daily
                            # exhaustion; an absent reset gets a bounded hold.
                            reset = response.headers.get("x-ratelimit-reset-requests", "")
                            import re
                            hours = re.search(r"(\d+)h", reset)
                            minutes = re.search(r"(\d+)m", reset)
                            seconds = re.search(r"(\d+)s", reset)
                            delay = (int(hours[1]) * 3600 if hours else 0) + (int(minutes[1]) * 60 if minutes else 0) + (int(seconds[1]) if seconds else 0)
                            if delay:
                                remember_provider("groq", time.time() + delay)
                        if fast:
                            actions_provider_unavailable("groq", f"HTTP {response.status_code}",
                                                         response.headers.get("retry-after"), "text")
                        if attempt == 0 and remaining != "0" and 0 < wait <= 45 and time.monotonic() + wait + 5 < deadline:
                            print(f"   Groq temporary HTTP {response.status_code}; retrying in {wait:.1f}s", flush=True)
                            time.sleep(wait)
                            continue
                    if response.status_code != 200:
                        failures.append(f"{model}: HTTP {response.status_code}")
                        break
                    chunks, size = [], 0
                    for chunk in response.iter_content(chunk_size=None):
                        size += len(chunk)
                        if time.monotonic() >= deadline or size > 2_000_000:
                            raise ValueError("Groq response exceeds time/size limit")
                        chunks.append(chunk)
                    choice = json.loads(b"".join(chunks))["choices"][0]
                    if choice.get("finish_reason") == "length":
                        raise ValueError("Truncated Groq JSON")
                    result = json.loads(choice["message"]["content"])
                    if not isinstance(result, dict):
                        raise ValueError("Groq JSON is not an object")
                    return {**result, "_review_model": "groq/" + model} if include_model else result
            except (requests.ConnectionError, requests.Timeout) as exc:
                if fast:
                    actions_provider_unavailable("groq", type(exc).__name__, modality="text")
                if attempt == 0 and time.monotonic() + 13 < deadline:
                    print("   Groq temporary connection failure; retrying in 8s", flush=True)
                    time.sleep(8)
                    continue
                failures.append(f"{model}: transport unavailable")
                break
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
                failures.append(f"{model}: unusable JSON response")
                break
    raise RuntimeError("Groq Free fallback unavailable: " + "; ".join(failures))

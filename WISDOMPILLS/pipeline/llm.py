"""Pluggable LLM client: Ollama local (default, $0) + OpenRouter API (optional)."""

from __future__ import annotations

import os
import re
from typing import Any

import requests


def strip_think_tags(text: str) -> str:
    """Remove Qwen3 / reasoning <think>...</think> blocks cleanly."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def extract_json_block(text: str) -> str:
    """Extract JSON payload even if wrapped in markdown fences."""
    cleaned = strip_think_tags(text)
    fenced = re.search(r"```(?:json)?\s*(\{.*\}|\[.*\])\s*```", cleaned, flags=re.DOTALL)
    if fenced:
        return fenced.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1].strip()
    return cleaned.strip()


def call_llm(
    prompt: str,
    system_prompt: str,
    provider: str = "ollama",
    model: str | None = None,
    ollama_url: str = "http://127.0.0.1:11434",
    temperature: float = 0.35,
    timeout: int = 180,
) -> dict[str, Any]:
    provider = provider.lower().strip()
    if provider == "openrouter":
        api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is not set. Export it or use --llm ollama for free local inference."
            )
        chosen_model = model or "meta-llama/llama-3.3-70b-instruct:free"
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://local.cronisphere.pipeline",
                "X-Title": "Cronisphere Reel Pipeline",
            },
            json={
                "model": chosen_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                "temperature": temperature,
                "frequency_penalty": 0.3,
                "presence_penalty": 0.3,
                "response_format": {"type": "json_object"},
            },
            timeout=timeout,
        )
        r.raise_for_status()
        data = r.json()
        raw = data["choices"][0]["message"]["content"]
        return {
            "provider": "openrouter",
            "model": chosen_model,
            "raw_response": raw,
            "clean_json_text": extract_json_block(raw),
            "usage": data.get("usage", {}),
        }

    if provider == "ollama":
        chosen_model = model or "llama3.1:latest"
        r = requests.post(
            f"{ollama_url.rstrip('/')}/api/chat",
            json={
                "model": chosen_model,
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": temperature,
                    "num_ctx": 8192,
                },
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=timeout,
        )
        r.raise_for_status()
        data = r.json()
        raw = data.get("message", {}).get("content", "")
        return {
            "provider": "ollama",
            "model": chosen_model,
            "raw_response": raw,
            "clean_json_text": extract_json_block(raw),
            "usage": {
                "prompt_eval_count": data.get("prompt_eval_count"),
                "eval_count": data.get("eval_count"),
                "total_duration_ms": round(data.get("total_duration", 0) / 1e6, 1)
                if data.get("total_duration")
                else None,
            },
        }

    raise ValueError(f"Unsupported LLM provider: {provider}")

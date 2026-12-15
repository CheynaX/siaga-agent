"""Minimal OpenAI-compatible chat client (stdlib only).

Works with Ollama (default, open-weight, no key), or any hosted
OpenAI-compatible endpoint via env:
  LLM_BASE_URL  default http://localhost:11434/v1
  LLM_MODEL     default qwen2.5:3b
  LLM_API_KEY   optional
Token usage is read from the API response when present; otherwise it is
estimated at ~4 chars/token and flagged as estimated in the trace.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request


class LLMError(RuntimeError):
    pass


def chat(messages: list[dict], tools: list[dict] | None = None,
         temperature: float = 0.2, max_tokens: int = 700) -> dict:
    base = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "qwen2.5:3b")
    payload = {"model": model, "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    headers = {"Content-Type": "application/json", "User-Agent": "siaga-agent/1.0"}
    if os.environ.get("LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['LLM_API_KEY']}"
    req = urllib.request.Request(f"{base}/chat/completions",
                                 data=json.dumps(payload).encode(), headers=headers)
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise LLMError(f"{type(exc).__name__}: {exc}") from exc
    latency_ms = round((time.time() - started) * 1000, 1)
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"unexpected LLM response shape: {str(data)[:300]}") from exc
    usage = data.get("usage") or {}
    estimated = not usage
    if estimated:
        usage = {
            "prompt_tokens": max(1, len(json.dumps(messages)) // 4),
            "completion_tokens": max(1, len(json.dumps(message)) // 4),
        }
    return {"message": message, "model": data.get("model", model),
            "usage": usage, "usage_estimated": estimated, "latency_ms": latency_ms}

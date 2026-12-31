"""MiMo (Xiaomi Token Plan) client: OpenAI-compatible chat completions.

Uses the existing Token Plan quota only. The API key is never logged.
Handles rate limiting, retries with exponential backoff, and usage accounting.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .config import (
    MAX_ATTEMPTS,
    MIN_REQUEST_INTERVAL_S,
    REQUEST_TIMEOUT_S,
    resolve_api_key,
    resolve_base_url,
)


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    requests: int = 0

    def add(self, raw: dict) -> None:
        self.requests += 1
        self.prompt_tokens += int(raw.get("prompt_tokens") or 0)
        self.completion_tokens += int(raw.get("completion_tokens") or 0)
        det = raw.get("completion_tokens_details") or {}
        self.reasoning_tokens += int(det.get("reasoning_tokens") or 0)
        pdet = raw.get("prompt_tokens_details") or {}
        self.cached_tokens += int(pdet.get("cached_tokens") or 0)

    def as_dict(self) -> dict:
        return {
            "requests": self.requests,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "cached_tokens": self.cached_tokens,
        }


class TruncationError(RuntimeError):
    """finish_reason=length — deterministic, never retried."""


class RateLimiter:
    """Thread-safe minimum-interval limiter."""

    def __init__(self, min_interval: float = MIN_REQUEST_INTERVAL_S):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next_at = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next_at - now
            self._next_at = max(now, self._next_at) + self.min_interval
        if delay > 0:
            time.sleep(delay)


class MimoClient:
    def __init__(
        self,
        model: str,
        base_url: str | None = None,
        api_key: str | None = None,
        min_interval: float = MIN_REQUEST_INTERVAL_S,
        reasoning_effort: str | None = None,
    ):
        self.model = model
        self.base_url = (base_url or resolve_base_url()).rstrip("/")
        self._key = api_key or resolve_api_key()
        self.limiter = RateLimiter(min_interval)
        self.usage = Usage()
        # None = provider default (thinking on); 'none'|'low'|'medium'|'high'
        self.reasoning_effort = reasoning_effort

    def chat_json(
        self,
        messages: list[dict],
        max_tokens: int,
        temperature: float = 0.0,
    ) -> tuple[dict, dict, int]:
        """One chat completion. Returns (parsed_json, raw_usage, latency_ms).

        Retries 429/5xx/timeouts with exponential backoff. Raises after
        MAX_ATTEMPTS; the caller marks the job failed and resumes later.
        """
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                **({"reasoning_effort": self.reasoning_effort}
                   if self.reasoning_effort else {}),
            },
            ensure_ascii=False,
        ).encode("utf-8")

        last_err: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self.limiter.wait()
            t0 = time.monotonic()
            req = urllib.request.Request(
                self.base_url + "/chat/completions",
                data=payload,
                headers={
                    "Authorization": "Bearer " + self._key,
                    "Content-Type": "application/json",
                    "User-Agent": "cookwhat-i18n-batch/1.0",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                latency_ms = int((time.monotonic() - t0) * 1000)
                raw_usage = body.get("usage") or {}
                self.usage.add(raw_usage)
                choice = (body.get("choices") or [{}])[0]
                if choice.get("finish_reason") == "length":
                    # deterministic — retrying with identical params cannot help
                    raise TruncationError("response truncated (finish_reason=length)")
                content = (choice.get("message") or {}).get("content") or ""
                return _extract_json(content), raw_usage, latency_ms
            except TruncationError:
                raise
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    detail = e.read(300).decode("utf-8", "replace")
                except Exception:
                    pass
                last_err = RuntimeError(f"HTTP {e.code}: {detail[:200]}")
                if e.code not in (408, 429, 500, 502, 503, 504):
                    break  # non-retryable
            except Exception as e:  # timeout, connection, bad JSON
                last_err = e
            if attempt < MAX_ATTEMPTS:
                time.sleep(min(60.0, 2.0 ** attempt))
        raise RuntimeError(f"MiMo call failed after {MAX_ATTEMPTS} attempts: {last_err}")


def _extract_json(text: str) -> dict:
    """Parse a JSON object from model output (tolerates code fences)."""
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.startswith("json"):
            t = t[4:]
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"no JSON object in model output: {text[:120]!r}")
    return json.loads(t[start : end + 1])

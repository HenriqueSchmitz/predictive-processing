"""Shared HTTP retry/backoff and RPM pacing helpers for REST model providers."""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx

logger = logging.getLogger("aeb.http")


class RateLimiter:
    """Thread-safe minimum-interval RPM pacer."""

    def __init__(self, rpm: Optional[int]) -> None:
        self._interval = (60.0 / float(rpm)) if (rpm and rpm > 0) else 0.0
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        if self._interval <= 0.0:
            return
        with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                sleep_for = self._next_allowed - now
                self._next_allowed += self._interval
            else:
                sleep_for = 0.0
                self._next_allowed = now + self._interval
        if sleep_for > 0.0:
            time.sleep(sleep_for)


def require_api_key(env_var: str) -> str:
    """Read a required API key from the environment."""
    api_key = os.environ.get(env_var)
    if not api_key:
        raise RuntimeError(f"Missing required API key environment variable: {env_var}")
    return api_key


def resolve_vertex_token(token_file: Optional[str] = None) -> str:
    """Resolve an OAuth bearer token for Vertex AI from env or token file."""
    direct = os.environ.get("CLOUDSDK_AUTH_ACCESS_TOKEN") or os.environ.get("VERTEX_ACCESS_TOKEN")
    if direct:
        return direct.strip()
    candidate = (
        token_file
        or os.environ.get("CLOUDSDK_AUTH_ACCESS_TOKEN_FILE")
        or "/opt/antigravity/tokens/google-cloud-agy-remote-beta/access_token"
    )
    p = Path(candidate)
    if p.is_file():
        tok = p.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    raise RuntimeError(
        "Missing Vertex AI OAuth access token (set CLOUDSDK_AUTH_ACCESS_TOKEN, "
        "CLOUDSDK_AUTH_ACCESS_TOKEN_FILE, or token_file)."
    )


def post_with_retry(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    *,
    timeout_s: float = 60.0,
    max_retries: int = 12,
    rate_limiter: Optional[RateLimiter] = None,
) -> dict[str, Any]:
    """HTTP POST with optional RPM pacing and 429/5xx exponential backoff with jitter."""
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        if rate_limiter is not None:
            rate_limiter.wait()
        try:
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                retry_after = resp.headers.get("retry-after")
                if retry_after and retry_after.replace(".", "", 1).isdigit():
                    backoff = float(retry_after) + random.uniform(0.5, 2.0)
                elif resp.status_code == 429:
                    backoff = min(120.0, 10.0 * (2.0**attempt)) + random.uniform(0.5, 3.0)
                else:
                    backoff = min(60.0, 2.0**attempt) + random.uniform(0.05, 0.45)
                logger.warning(
                    "HTTP %s from %s; waiting %.1fs before retry %d/%d",
                    resp.status_code,
                    url,
                    backoff,
                    attempt + 1,
                    max_retries,
                )
                time.sleep(backoff)
                continue
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        except (httpx.HTTPError, httpx.TimeoutException) as exc:
            last_exc = exc
            if attempt < max_retries:
                backoff = min(60.0, 3.0 * (2.0**attempt)) + random.uniform(0.2, 1.0)
                logger.warning(
                    "HTTP error (%s) from %s; waiting %.1fs before retry %d/%d",
                    type(exc).__name__,
                    url,
                    backoff,
                    attempt + 1,
                    max_retries,
                )
                time.sleep(backoff)
                continue
            break
    raise RuntimeError(f"HTTP request to {url} failed after {max_retries + 1} attempts: {last_exc}")

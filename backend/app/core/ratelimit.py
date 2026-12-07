"""A very small in-memory rate limiter.

Good enough for one server process in this prototype. A production system with several
servers would keep the counters in a shared store such as Redis.
"""

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.core.config import get_settings


class RateLimiter:
    def __init__(self, max_calls: int, window_seconds: int) -> None:
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > self.window_seconds:
            hits.popleft()
        if len(hits) >= self.max_calls:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Please wait a few minutes and try again.",
            )
        hits.append(now)

    def reset(self) -> None:
        self._hits.clear()


login_limiter = RateLimiter(
    max_calls=get_settings().login_attempts_per_window,
    window_seconds=get_settings().login_window_seconds,
)
refresh_limiter = RateLimiter(max_calls=60, window_seconds=300)


def client_ip(request: Request) -> str:
    # Behind Caddy, uvicorn runs with --proxy-headers so this is the real browser address,
    # not the proxy container. Without it every user would share one rate-limit bucket.
    return request.client.host if request.client else "unknown"


def limit_login(request: Request) -> None:
    login_limiter.check(client_ip(request))


def limit_refresh(request: Request) -> None:
    refresh_limiter.check(client_ip(request))

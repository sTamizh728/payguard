"""Wake the US Gemini helper when someone is using the app.

Render's free plan gives 750 hours a month for the whole account, so the
helper cannot stay awake all month next to the main server. Instead, any
request from the app (not the keep-awake pings to / and /health) quietly
pings the helper, at most once every few minutes, so it is ready by the time
the user starts Live mode. With no one using the app, the helper sleeps.
"""
import asyncio
import time

import httpx

from app.agents import intent

WAKE_EVERY_SECONDS = 5 * 60
_SKIP_PATHS = {"/", "/health"}
_last_wake = 0.0
_tasks: set = set()


def _helper_health_url():
    base_url = (intent._ENV.get("GEMINI_BASE_URL") or "").strip().rstrip("/")
    return f"{base_url}/health" if base_url else None


async def _ping(url):
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            await client.get(url)
    except httpx.HTTPError:
        pass  # the helper being slow or down must never break the app


def wake_helper_if_due(path):
    """Start a background ping to the helper if one is due. Never waits."""
    global _last_wake
    if path in _SKIP_PATHS:
        return None
    url = _helper_health_url()
    if not url:
        return None
    now = time.monotonic()
    if _last_wake and now - _last_wake < WAKE_EVERY_SECONDS:
        return None
    _last_wake = now
    task = asyncio.get_running_loop().create_task(_ping(url))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


class WakeHelperMiddleware:
    """Plain ASGI middleware, so it sees both normal requests and the Live socket."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            wake_helper_if_due(scope.get("path", ""))
        await self.app(scope, receive, send)

"""App activity wakes the US helper; keep-awake pings and repeats do not."""
import asyncio

from app.core import helper_wake


def _setup(monkeypatch, env):
    monkeypatch.setattr(helper_wake.intent, "_ENV", env)
    monkeypatch.setattr(helper_wake, "_last_wake", 0.0)
    pinged = []

    async def fake_ping(url):
        pinged.append(url)

    monkeypatch.setattr(helper_wake, "_ping", fake_ping)
    return pinged


def _run(paths):
    async def go():
        tasks = [helper_wake.wake_helper_if_due(p) for p in paths]
        await asyncio.gather(*[t for t in tasks if t])
    asyncio.run(go())


def test_app_request_wakes_helper_once(monkeypatch):
    pinged = _setup(monkeypatch, {"GEMINI_BASE_URL": "https://helper.example.com/"})
    _run(["/auth/login", "/chat", "/live/ws"])
    assert pinged == ["https://helper.example.com/health"]


def test_keep_awake_pings_do_not_wake_helper(monkeypatch):
    pinged = _setup(monkeypatch, {"GEMINI_BASE_URL": "https://helper.example.com"})
    _run(["/health", "/"])
    assert pinged == []


def test_no_helper_set_means_no_ping(monkeypatch):
    pinged = _setup(monkeypatch, {})
    _run(["/chat"])
    assert pinged == []


def test_wakes_again_after_the_wait(monkeypatch):
    pinged = _setup(monkeypatch, {"GEMINI_BASE_URL": "https://helper.example.com"})
    _run(["/chat"])
    monkeypatch.setattr(helper_wake, "_last_wake",
                        helper_wake._last_wake - helper_wake.WAKE_EVERY_SECONDS - 1)
    _run(["/chat"])
    assert len(pinged) == 2

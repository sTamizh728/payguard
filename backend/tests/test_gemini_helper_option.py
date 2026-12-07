"""Gemini traffic goes through the US helper only when GEMINI_BASE_URL is set."""
from app.agents import intent


def test_no_helper_keeps_google_defaults(monkeypatch):
    monkeypatch.setattr(intent, "_ENV", {})
    assert intent.gemini_http_options() is None
    options = intent.gemini_http_options(timeout=20_000)
    assert options.timeout == 20_000
    assert options.base_url is None


def test_helper_address_and_secret_are_used(monkeypatch):
    monkeypatch.setattr(intent, "_ENV", {
        "GEMINI_BASE_URL": " https://helper.example.com/ ",
        "GEMINI_PROXY_TOKEN": "s3cret",
    })
    options = intent.gemini_http_options(timeout=20_000)
    assert options.base_url == "https://helper.example.com"
    assert options.headers == {"x-proxy-token": "s3cret"}
    assert options.timeout == 20_000

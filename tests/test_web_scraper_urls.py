import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import toolz


def test_normalize_search_url():
    assert toolz._normalize_search_url("/go/v1/abc123") == "https://www.mojeek.com/go/v1/abc123"
    assert toolz._normalize_search_url("//example.com/page") == "https://example.com/page"
    assert toolz._normalize_search_url("  https://example.com/a  ") == "https://example.com/a"
    assert toolz._normalize_search_url("/relative/path") == ""
    assert toolz._normalize_search_url("") == ""
    assert toolz._normalize_search_url(None) == ""


def test_interactive_web_search_normalizes_and_aligns_indices():
    fake_ddgs_mod = ModuleType("ddgs")
    fake_ddgs_instance = MagicMock()
    fake_ddgs_instance.text.return_value = [
        {"title": "Mojeek Redirect", "href": "/go/v1/token123", "body": "snippet 1"},
        {"title": "Bad Relative", "href": "/broken/path", "body": "snippet 2"},
        {"title": "Normal Link", "href": "https://example.org/docs", "body": "snippet 3"},
    ]
    fake_ddgs_mod.DDGS = MagicMock(return_value=fake_ddgs_instance)

    with patch.dict(sys.modules, {"ddgs": fake_ddgs_mod}):
        output = toolz.interactive_web_search("test query")

    assert toolz.LAST_SEARCH_RESULTS == [
        "https://www.mojeek.com/go/v1/token123",
        "https://example.org/docs",
    ]
    assert "[0] Mojeek Redirect - https://www.mojeek.com/go/v1/token123" in output
    assert "[1] Normal Link - https://example.org/docs" in output
    assert "Bad Relative" not in output


def test_simple_web_search_normalizes_urls():
    fake_ddgs_mod = ModuleType("ddgs")
    fake_ddgs_instance = MagicMock()
    fake_ddgs_instance.text.return_value = [
        {"title": "Mojeek Redirect", "href": "/go/v1/token456", "body": "snippet"},
        {"title": "Bad Relative", "href": "/not-valid", "body": "snippet"},
    ]
    fake_ddgs_mod.DDGS = MagicMock(return_value=fake_ddgs_instance)

    with patch.dict(sys.modules, {"ddgs": fake_ddgs_mod}):
        raw = toolz.simple_web_search("test query")

    parsed = json.loads(raw)
    assert len(parsed) == 1
    assert parsed[0]["href"] == "https://www.mojeek.com/go/v1/token456"


def test_simple_web_scraper_rejects_invalid_relative_url():
    res = json.loads(toolz.simple_web_scraper("/not-a-valid-url"))
    assert res["title"] == "Error"
    assert "Invalid URL" in res["html"]


def test_simple_web_scraper_resolves_mojeek_redirect_before_retrieve():
    mock_browser = MagicMock()
    mock_browser.retrieve.return_value = {"title": "OK", "href": "https://example.com", "html": "hello"}
    fake_auto_browser = SimpleNamespace(web_manager=SimpleNamespace(Browser=MagicMock(return_value=mock_browser)))
    fake_pkg = ModuleType("automata_browser")
    fake_pkg.auto_browser = fake_auto_browser

    with patch.dict(sys.modules, {"automata_browser": fake_pkg}):
        res = json.loads(toolz.simple_web_scraper("/go/v1/xyz"))

    mock_browser.retrieve.assert_called_once_with("https://www.mojeek.com/go/v1/xyz")
    assert res["html"] == "hello"

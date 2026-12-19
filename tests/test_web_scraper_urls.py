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


def test_default_search_backends_passed_to_ddgs():
    assert toolz.DEFAULT_SEARCH_BACKENDS == "duckduckgo,google,yahoo"

    fake_ddgs_mod = ModuleType("ddgs")
    fake_ddgs_instance = MagicMock()
    fake_ddgs_instance.text.return_value = [
        {"title": "Example", "href": "https://example.com", "body": "Snippet"},
    ]
    fake_ddgs_mod.DDGS = MagicMock(return_value=fake_ddgs_instance)

    with patch.dict(sys.modules, {"ddgs": fake_ddgs_mod}):
        results = toolz._ddgs_text_search("test query", page=2, max_results=5)

    assert len(results) == 1
    fake_ddgs_instance.text.assert_called_once_with(
        "test query",
        safesearch="off",
        page=2,
        max_results=5,
        backend="duckduckgo,google,yahoo",
    )


def test_is_error_or_404_page():
    mojeek_404 = (
        "Web Images News Emotionsdemo\n404\n"
        "We can't seem to find the page you are looking for.\n"
        "Ironic, we know...\nLets try and find something else!\nGO TO HOMEPAGE"
    )
    assert toolz._is_error_or_404_page(mojeek_404) is True
    assert toolz._is_error_or_404_page("Error: timeout") is True
    assert toolz._is_error_or_404_page("   ") is True
    assert toolz._is_error_or_404_page("404 Page Not Found") is True
    assert toolz._is_error_or_404_page("Full article body with plenty of real content.") is False


def test_scrape_indexed_urls_falls_back_to_snippet_on_404_and_includes_snippet_on_success():
    toolz.LAST_SEARCH_RESULTS = ["https://example.com/404", "https://example.com/ok"]
    toolz.LAST_SEARCH_METADATA = [
        {"title": "Missing Page", "href": "https://example.com/404", "body": "Useful snippet 404"},
        {"title": "Good Page", "href": "https://example.com/ok", "body": "Useful snippet ok"},
    ]

    def fake_scraper(url, max_data=5000):
        if "404" in url:
            return json.dumps({
                "title": "404",
                "href": url,
                "html": "Web Images News Emotionsdemo\n404\nWe can't seem to find the page you are looking for.",
            })
        return json.dumps({"title": "Good", "href": url, "html": "Full scraped article text."})

    with patch.object(toolz, "simple_web_scraper", side_effect=fake_scraper):
        out = json.loads(toolz.scrape_indexed_urls([0, 1]))

    assert "falling back" not in out["[0] https://example.com/404"]  # exact phrasing check
    assert "using search snippet" in out["[0] https://example.com/404"]
    assert "Useful snippet 404" in out["[0] https://example.com/404"]
    assert "[Search Snippet]" in out["[1] https://example.com/ok"]
    assert "Useful snippet ok" in out["[1] https://example.com/ok"]
    assert "Full scraped article text." in out["[1] https://example.com/ok"]


def test_interactive_web_search_error_encourages_retry():
    with patch.object(toolz, "_ddgs_text_search", side_effect=RuntimeError("No results found")):
        out = toolz.interactive_web_search("test query")

    assert "Error executing web search: No results found" in out
    assert "interactive_web_search" in out
    assert "again" in out.lower()

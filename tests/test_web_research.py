"""Tests para app/web/research.py — ResearchAgent autónomo.

Todos los tests usan mocks para no hacer llamadas reales a la red.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.web.fetch import FetchResult
from app.web.research import ResearchResult, research
from app.web.search import WebResult, WebSearchResult


class TestResearch:
    """Tests para research() con mocks."""

    def test_research_unavailable_search(self):
        with patch("app.web.research.web_search") as mock_search:
            mock_search.return_value = WebSearchResult(
                query="test",
                available=False,
                error="DuckDuckGo no disponible",
            )
            result = research("test")

        assert not result.available
        assert "DuckDuckGo" in result.error

    def test_research_no_results(self):
        with patch("app.web.research.web_search") as mock_search:
            mock_search.return_value = WebSearchResult(query="xyz", results=[])
            result = research("xyz")

        assert result.available
        assert "No se encontraron" in result.summary

    def test_research_full_flow(self):
        search_results = WebSearchResult(
            query="python",
            results=[
                WebResult(title="Python.org", url="https://python.org", snippet="Home of Python"),
                WebResult(title="PyPI", url="https://pypi.org", snippet="Package index"),
            ],
        )

        fetch_results = {
            "https://python.org": FetchResult(
                url="https://python.org",
                title="Welcome to Python.org",
                text="Python is a programming language.",
                status_code=200,
            ),
            "https://pypi.org": FetchResult(
                url="https://pypi.org",
                title="PyPI",
                text="The Python Package Index.",
                status_code=200,
            ),
        }

        def mock_fetch(url, **kw):
            return fetch_results.get(url, FetchResult(url=url, title="", text="", available=False, error="not mocked"))

        with patch("app.web.research.web_search", return_value=search_results), \
             patch("app.web.research.fetch_url", side_effect=mock_fetch):
            result = research("python programming", max_fetches=2)

        assert result.available
        assert len(result.sources) == 2
        assert "python.org" in result.summary
        assert "pypi.org" in result.summary

    def test_research_respects_max_fetches(self):
        search_results = WebSearchResult(
            query="test",
            results=[
                WebResult(title=f"R{i}", url=f"https://r{i}.com", snippet="") for i in range(6)
            ],
        )

        with patch("app.web.research.web_search", return_value=search_results), \
             patch("app.web.research.fetch_url", return_value=FetchResult(
                 url="mock", title="Mock", text="content", status_code=200)):
            result = research("test", max_fetches=2)

        assert len(result.sources) == 2

    def test_research_min_trust_filter(self):
        search_results = WebSearchResult(
            query="test",
            results=[
                WebResult(title="Gov", url="https://www.government.gov/info", snippet="official"),
                WebResult(title="Blog", url="https://random-blog.com/post", snippet="opinion"),
            ],
        )

        with patch("app.web.research.web_search", return_value=search_results), \
             patch("app.web.research.fetch_url", return_value=FetchResult(
                 url="mock", title="Mock", text="content", status_code=200)):
            result = research("test", max_fetches=5, min_trust=0.7)

        # Only the gov site should pass min_trust=0.7
        assert len(result.sources) == 1
        assert "government.gov" in result.sources[0].url

    def test_research_fetch_failure(self):
        search_results = WebSearchResult(
            query="test",
            results=[WebResult(title="Fail", url="https://fail.com", snippet="")],
        )

        with patch("app.web.research.web_search", return_value=search_results), \
             patch("app.web.research.fetch_url", return_value=FetchResult(
                 url="https://fail.com", title="", text="",
                 available=False, error="Connection refused")):
            result = research("test", max_fetches=1)

        assert result.available
        assert len(result.sources) == 1
        assert result.sources[0].error == "Connection refused"

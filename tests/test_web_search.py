"""Tests para app/web/search.py — búsqueda web con DuckDuckGo.

Todos los tests usan mocks para no hacer llamadas reales a la red.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.web.search import WebSearchResult, web_search


class TestWebSearch:
    """Tests para web_search() con mocks."""

    def test_empty_query(self):
        result = web_search("")
        assert not result.available
        assert "vacía" in result.error

    def test_whitespace_query(self):
        result = web_search("   ")
        assert not result.available

    def test_search_returns_results(self):
        mock_results = [
            {"title": "Python.org", "href": "https://python.org", "body": "Python language"},
            {"title": "PyPI", "href": "https://pypi.org", "body": "Python packages"},
        ]
        with patch("app.web.search._HAS_DDG", True), \
             patch("app.web.search.DDGS") as MockDDGS:
            mock_ctx = MagicMock()
            mock_ctx.text.return_value = mock_results
            mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
            mock_ctx.__exit__ = MagicMock(return_value=False)
            MockDDGS.return_value = mock_ctx

            result = web_search("python programming")

        assert result.available
        assert len(result.results) == 2
        assert result.results[0].title == "Python.org"
        assert result.results[0].url == "https://python.org"
        assert result.results[0].snippet == "Python language"
        assert result.query == "python programming"

    def test_search_filters_empty_urls(self):
        mock_results = [
            {"title": "Good", "href": "https://good.com", "body": "content"},
            {"title": "No URL", "body": "no href"},
            {"title": "Also good", "link": "https://also.com", "snippet": "here"},
        ]
        with patch("app.web.search._HAS_DDG", True), \
             patch("app.web.search.DDGS") as MockDDGS:
            mock_ctx = MagicMock()
            mock_ctx.text.return_value = mock_results
            mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
            mock_ctx.__exit__ = MagicMock(return_value=False)
            MockDDGS.return_value = mock_ctx

            result = web_search("test")

        assert len(result.results) == 2

    def test_search_handles_ddg_exception(self):
        with patch("app.web.search._HAS_DDG", True), \
             patch("app.web.search.DDGS") as MockDDGS:
            mock_ctx = MagicMock()
            mock_ctx.text.side_effect = Exception("network error")
            mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
            mock_ctx.__exit__ = MagicMock(return_value=False)
            MockDDGS.return_value = mock_ctx

            result = web_search("test")

        assert not result.available
        assert "network error" in result.error

    def test_search_without_ddg(self):
        with patch("app.web.search._HAS_DDG", False):
            result = web_search("test")
        assert not result.available
        assert "Búsqueda web no disponible" in result.error

    def test_search_respects_max_results(self):
        mock_results = [{"title": f"R{i}", "href": f"https://r{i}.com", "body": ""} for i in range(5)]
        with patch("app.web.search._HAS_DDG", True), \
             patch("app.web.search.DDGS") as MockDDGS:
            mock_ctx = MagicMock()
            mock_ctx.text.return_value = mock_results
            mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
            mock_ctx.__exit__ = MagicMock(return_value=False)
            MockDDGS.return_value = mock_ctx

            result = web_search("test", max_results=5)

        assert len(result.results) == 5

    def test_search_empty_results(self):
        with patch("app.web.search._HAS_DDG", True), \
             patch("app.web.search.DDGS") as MockDDGS:
            mock_ctx = MagicMock()
            mock_ctx.text.return_value = []
            mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
            mock_ctx.__exit__ = MagicMock(return_value=False)
            MockDDGS.return_value = mock_ctx

            result = web_search("nonexistent query xyz")

        assert result.available
        assert len(result.results) == 0

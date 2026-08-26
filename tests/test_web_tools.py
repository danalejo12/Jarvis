"""Tests para app/tools/web_research.py — tools de web research.

Tests unitarios con mocks (sin llamadas reales a la red).
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.tools.web_research import ResearchTool, WebFetchTool, WebSearchTool
from app.web.fetch import FetchResult
from app.web.research import ResearchResult, ResearchSource
from app.web.search import WebResult, WebSearchResult


# ---------------------------------------------------------------------------
# WebSearchTool
# ---------------------------------------------------------------------------


class TestWebSearchTool:
    @pytest.fixture()
    def tool(self):
        return WebSearchTool()

    def test_metadata(self, tool):
        assert tool.name == "buscar_web"
        assert tool.risk_level.value == 0  # SAFE
        assert "query" in tool.input_schema["required"]

    @pytest.mark.asyncio
    async def test_empty_query(self, tool):
        result = await tool.execute(query="")
        assert not result.success
        assert "requiere" in result.error

    @pytest.mark.asyncio
    async def test_search_success(self, tool):
        mock_result = WebSearchResult(
            query="python",
            results=[
                WebResult(title="Python.org", url="https://python.org", snippet="Home"),
                WebResult(title="PyPI", url="https://pypi.org", snippet="Packages"),
            ],
        )
        with patch("app.tools.web_research.web_search", return_value=mock_result):
            result = await tool.execute(query="python")

        assert result.success
        assert "Python.org" in result.output
        assert "python.org" in result.output

    @pytest.mark.asyncio
    async def test_search_unavailable(self, tool):
        mock_result = WebSearchResult(query="test", available=False, error="no DDG")
        with patch("app.tools.web_research.web_search", return_value=mock_result):
            result = await tool.execute(query="test")

        assert not result.success
        assert "no DDG" in result.error

    @pytest.mark.asyncio
    async def test_search_no_results(self, tool):
        mock_result = WebSearchResult(query="xyz", results=[])
        with patch("app.tools.web_research.web_search", return_value=mock_result):
            result = await tool.execute(query="xyz")

        assert result.success
        assert "No se encontraron" in result.output


# ---------------------------------------------------------------------------
# WebFetchTool
# ---------------------------------------------------------------------------


class TestWebFetchTool:
    @pytest.fixture()
    def tool(self):
        return WebFetchTool()

    def test_metadata(self, tool):
        assert tool.name == "fetch_url"
        assert tool.risk_level.value == 0  # SAFE
        assert "url" in tool.input_schema["required"]

    @pytest.mark.asyncio
    async def test_empty_url(self, tool):
        result = await tool.execute(url="")
        assert not result.success
        assert "requiere" in result.error

    @pytest.mark.asyncio
    async def test_fetch_success(self, tool):
        mock_result = FetchResult(
            url="https://example.com",
            title="Example Domain",
            text="This domain is for use in examples.",
            status_code=200,
        )
        with patch("app.tools.web_research.fetch_url", return_value=mock_result):
            result = await tool.execute(url="https://example.com")

        assert result.success
        assert "Example Domain" in result.output
        assert "examples" in result.output

    @pytest.mark.asyncio
    async def test_fetch_failure(self, tool):
        mock_result = FetchResult(
            url="https://fail.com", title="", text="",
            available=False, error="Timeout",
        )
        with patch("app.tools.web_research.fetch_url", return_value=mock_result):
            result = await tool.execute(url="https://fail.com")

        assert not result.success
        assert "Timeout" in result.error


# ---------------------------------------------------------------------------
# ResearchTool
# ---------------------------------------------------------------------------


class TestResearchTool:
    @pytest.fixture()
    def tool(self):
        return ResearchTool()

    def test_metadata(self, tool):
        assert tool.name == "investigar"
        assert tool.risk_level.value == 1  # LOW
        assert "query" in tool.input_schema["required"]

    @pytest.mark.asyncio
    async def test_empty_query(self, tool):
        result = await tool.execute(query="")
        assert not result.success
        assert "requiere" in result.error

    @pytest.mark.asyncio
    async def test_research_success(self, tool):
        mock_result = ResearchResult(
            query="python",
            sources=[
                ResearchSource(
                    url="https://python.org",
                    title="Python.org",
                    snippet="Home",
                    fetched_text="Python is a language.",
                    trust_score=0.8,
                ),
            ],
            summary="## Research: python\nFound 1 source.",
        )
        with patch("app.tools.web_research.research", return_value=mock_result):
            result = await tool.execute(query="python")

        assert result.success
        assert "Research: python" in result.output

    @pytest.mark.asyncio
    async def test_research_unavailable(self, tool):
        mock_result = ResearchResult(
            query="test", available=False, error="No network",
        )
        with patch("app.tools.web_research.research", return_value=mock_result):
            result = await tool.execute(query="test")

        assert not result.success
        assert "No network" in result.error

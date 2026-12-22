"""Ramas restantes de app/web/* y app/tools/web_research.py. Sin red."""

from __future__ import annotations

import importlib.util
import sys

import app.web.research as research_mod
from pathlib import Path

import pytest

from app.tools import web_research as wr
from app.web import fetch as fetch_mod
from app.web import ranker
from app.web.fetch import FetchResult
from app.web.research import ResearchResult, ResearchSource, _build_summary
from app.web.search import WebResult, WebSearchResult

_ROOT = Path(__file__).resolve().parent.parent


def _load_isolated(rel: str, alias: str, monkeypatch, blocked: str):
    """Carga una copia aislada del módulo con una dependencia bloqueada,
    sin tocar el módulo real ya importado por el resto de los tests."""
    monkeypatch.setitem(sys.modules, blocked, None)
    spec = importlib.util.spec_from_file_location(alias, _ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, alias, module)
    spec.loader.exec_module(module)
    return module


def test_fetch_sin_httpx_degrada(monkeypatch):
    mod = _load_isolated("app/web/fetch.py", "_fetch_sin_httpx", monkeypatch, "httpx")
    assert mod._HAS_HTTPX is False
    r = mod.fetch_url("https://example.com")
    assert r.available is False and "httpx no disponible" in r.error


def test_search_sin_duckduckgo_degrada(monkeypatch):
    monkeypatch.setitem(sys.modules, "ddgs", None)
    mod = _load_isolated("app/web/search.py", "_search_sin_ddg", monkeypatch, "duckduckgo_search")
    assert mod._HAS_DDG is False
    r = mod.web_search("python")
    assert r.available is False and r.error


def test_html_to_text_tolera_parser_que_falla(monkeypatch):
    class _Roto(fetch_mod._HTMLTextExtractor):
        def feed(self, data: str) -> None:
            self._parts.append("parcial")
            raise ValueError("html roto")

    monkeypatch.setattr(fetch_mod, "_HTMLTextExtractor", _Roto)
    assert fetch_mod._html_to_text("<p>x</p>") == "parcial"


def test_fetch_error_generico_se_reporta(monkeypatch):
    def _client(**kw):
        raise RuntimeError("socket cerrado")

    monkeypatch.setattr(fetch_mod.httpx, "Client", _client)
    r = fetch_mod.fetch_url("https://example.com")
    assert r.available is False and r.error == "Error al fetchear https://example.com: socket cerrado"


def test_extract_domain_url_imparseable(monkeypatch):
    def _boom(url):
        raise ValueError("mala")

    monkeypatch.setattr(ranker, "urlparse", _boom)
    assert ranker._extract_domain("http://x") == ""


def test_build_summary_preview_truncado_y_snippet():
    fuentes = [
        ResearchSource(url="https://a", title="A", snippet="", fetched_text="x" * (research_mod._PREVIEW_CHARS + 100), trust_score=0.95),
        ResearchSource(url="https://b", title="B", snippet="solo snippet", fetched_text="", trust_score=0.75),
        ResearchSource(url="https://c", title="C", snippet="", fetched_text="", trust_score=0.1),
    ]
    texto = _build_summary("q", fuentes, [])
    n = research_mod._PREVIEW_CHARS
    assert "x" * n + "..." in texto and "x" * (n + 1) not in texto
    assert "[alta] A" in texto and "[media] B" in texto and "[baja] C" in texto
    assert "\nsolo snippet\n" in texto


# ---------------------------------------------------------- web_research tools


async def test_web_search_tool_resultado_sin_snippet_y_truncado(monkeypatch):
    resultados = [WebResult(title=f"T{i}", url=f"https://s/{i}", snippet="") for i in range(3)]
    resultados.append(WebResult(title="Largo", url="https://l", snippet="z" * 300))
    resultados += [WebResult(title="y" * 3000, url="https://y", snippet="w" * 150) for _ in range(12)]
    monkeypatch.setattr(wr, "web_search", lambda q, max_results: WebSearchResult(query=q, results=resultados))
    r = await wr.WebSearchTool().execute(query="q", max_results=20)
    assert r.success is True
    assert "1. T0\n   https://s/0\n\n2." in r.output  # sin snippet: no agrega línea
    assert "z" * 200 in r.output and "z" * 201 not in r.output
    assert r.output.endswith("[...truncado...]")
    assert len(r.output) == wr._MAX_OUTPUT_CHARS + len("\n\n[...truncado...]")


async def test_web_fetch_tool_trunca(monkeypatch):
    monkeypatch.setattr(
        wr, "fetch_url",
        lambda url, max_chars: FetchResult(url=url, title="T", text="a" * (wr._MAX_OUTPUT_CHARS + 1000)),
    )
    r = await wr.WebFetchTool().execute(url="https://example.com")
    assert r.success is True and r.output.startswith("# T\n")
    assert r.output.endswith("[...truncado...]")


async def test_research_tool_trunca(monkeypatch):
    monkeypatch.setattr(
        wr, "research", lambda q, max_fetches: ResearchResult(query=q, summary="r" * (wr._MAX_OUTPUT_CHARS + 1000))
    )
    r = await wr.ResearchTool().execute(query="tema", max_fetches=50)
    assert r.output == "r" * wr._MAX_OUTPUT_CHARS + "\n\n[...truncado...]"

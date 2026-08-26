"""Búsqueda web con DuckDuckGo (sin API key).

Degradación graciosa: si `duckduckgo_search` no está instalado,
`web_search()` devuelve un `WebSearchResult` vacío con `available=False`
y un mensaje explicativo. Nunca levanta excepción al caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.logging_setup import get_logger

log = get_logger("web.search")

# Intento de import; si falla, available=False y todo degrada.
try:
    from duckduckgo_search import DDGS  # type: ignore[import-untyped]

    _HAS_DDG = True
except ImportError:
    _HAS_DDG = False


@dataclass(frozen=True)
class WebResult:
    """Un resultado individual de búsqueda web."""

    title: str
    url: str
    snippet: str


@dataclass
class WebSearchResult:
    """Resultado de una búsqueda web. Los campos vacíos indican degradación."""

    query: str
    results: list[WebResult] = field(default_factory=list)
    available: bool = True
    error: str | None = None


def web_search(
    query: str,
    max_results: int = 8,
    region: str = "wt-wt",
) -> WebSearchResult:
    """Busca en la web usando DuckDuckGo.

    Args:
        query: Texto de búsqueda.
        max_results: Cantidad máxima de resultados (default 8).
        region: Región de búsqueda (default "wt-wt" = worldwide).

    Returns:
        WebSearchResult con los resultados o degradación.
    """
    if not _HAS_DDG:
        return WebSearchResult(
            query=query,
            available=False,
            error=(
                "DuckDuckGo no disponible. Instalar con: "
                "pip install duckduckgo-search"
            ),
        )

    if not query or not query.strip():
        return WebSearchResult(query=query, available=False, error="Query vacía.")

    try:
        with DDGS() as ddgs:
            raw = list(ddgs.text(query, region=region, max_results=max_results))

        results = [
            WebResult(
                title=r.get("title", ""),
                url=r.get("href", r.get("link", "")),
                snippet=r.get("body", r.get("snippet", "")),
            )
            for r in raw
            if r.get("href") or r.get("link")
        ]

        log.info("Búsqueda '%s': %d resultados", query, len(results))
        return WebSearchResult(query=query, results=results)

    except Exception as exc:
        log.warning("Error en búsqueda web '%s': %s", query, exc)
        return WebSearchResult(
            query=query,
            available=False,
            error=f"Error de búsqueda: {exc}",
        )

"""ResearchAgent: orquestador de research web autónomo.

Realiza múltiples pasadas de búsqueda → fetch → síntesis para
responder preguntas que requieren información de la web. Degradación
graciosa: si los módulos web no están disponibles, devuelve un
resultado con la explicación.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.core.logging_setup import get_logger
from app.web.fetch import FetchResult, fetch_url
from app.web.ranker import rank_source
from app.web.search import WebResult, WebSearchResult, web_search

log = get_logger("web.research")


@dataclass(frozen=True)
class ResearchSource:
    """Una fuente consultada durante el research."""

    url: str
    title: str
    snippet: str
    fetched_text: str
    trust_score: float
    error: str | None = None


@dataclass
class ResearchResult:
    """Resultado de una sesión de research."""

    query: str
    sources: list[ResearchSource] = field(default_factory=list)
    summary: str = ""
    available: bool = True
    error: str | None = None


def _build_summary(
    query: str,
    sources: list[ResearchSource],
    fetched: list[FetchResult],
) -> str:
    """Arma un resumen de las fuentes encontradas, listo para el LLM."""
    lines = [f"## Research: {query}\n"]
    lines.append(f"Se consultaron {len(sources)} fuentes.\n")

    for i, src in enumerate(sources, 1):
        trust = "alta" if src.trust_score >= 0.9 else "media" if src.trust_score >= 0.7 else "baja"
        lines.append(f"### {i}. [{trust}] {src.title}")
        lines.append(f"Fuente: {src.url}")
        if src.error:
            lines.append(f"Error: {src.error}")
        elif src.fetched_text:
            # Primeros 800 chars del contenido
            preview = src.fetched_text[:800]
            if len(src.fetched_text) > 800:
                preview += "..."
            lines.append(f"\n{preview}\n")
        elif src.snippet:
            lines.append(f"\n{src.snippet}\n")
        lines.append("")

    return "\n".join(lines)


def research(
    query: str,
    max_search_results: int = 6,
    max_fetches: int = 4,
    min_trust: float = 0.0,
) -> ResearchResult:
    """Research web autónomo: búsqueda → fetch → ranking → resumen.

    Args:
        query: Pregunta o tema a investigar.
        max_search_results: Máximo de resultados de búsqueda.
        max_fetches: Máximo de URLs a fetchear.
        min_trust: Score mínimo de confiabilidad para incluir (0.0–1.0).

    Returns:
        ResearchResult con fuentes rankeadas y resumen.
    """
    log.info("Research: '%s' (max_fetches=%d)", query, max_fetches)

    # Paso 1: Búsqueda
    search_result: WebSearchResult = web_search(query, max_results=max_search_results)
    if not search_result.available:
        return ResearchResult(
            query=query,
            available=False,
            error=search_result.error,
        )

    if not search_result.results:
        return ResearchResult(
            query=query,
            summary=f"No se encontraron resultados para: {query}",
        )

    # Paso 2: Ranking por confiabilidad
    ranked = sorted(
        search_result.results,
        key=lambda r: rank_source(r.url),
        reverse=True,
    )

    # Paso 3: Fetch de las top URLs
    sources: list[ResearchSource] = []
    fetched: list[FetchResult] = []
    fetch_count = 0

    for result in ranked:
        if fetch_count >= max_fetches:
            break

        trust = rank_source(result.url)
        if trust < min_trust:
            continue

        fetch_result = fetch_url(result.url)
        fetched.append(fetch_result)
        fetch_count += 1

        sources.append(ResearchSource(
            url=result.url,
            title=result.title,
            snippet=result.snippet,
            fetched_text=fetch_result.text if fetch_result.available else "",
            trust_score=trust,
            error=fetch_result.error,
        ))

    # Paso 4: Resumen
    summary = _build_summary(query, sources, fetched)

    log.info(
        "Research '%s': %d fuentes, %d fetches exitosos",
        query, len(sources),
        sum(1 for s in sources if not s.error),
    )

    return ResearchResult(
        query=query,
        sources=sources,
        summary=summary,
    )

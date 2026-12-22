"""ResearchAgent: orquestador de research web autónomo.

Realiza múltiples pasadas de búsqueda → fetch → síntesis para
responder preguntas que requieren información de la web. Degradación
graciosa: si los módulos web no están disponibles, devuelve un
resultado con la explicación.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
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


# Caracteres de cada página leída que llegan al LLM. Con 800 el modelo casi
# no veía contenido real y "se quedaba corto".
_PREVIEW_CHARS = 2500
_FETCH_WORKERS = 6


def _build_summary(
    query: str,
    sources: list[ResearchSource],
    fetched: list[FetchResult],
    extra: list[WebResult] | None = None,
) -> str:
    """Arma un resumen de las fuentes encontradas, listo para el LLM."""
    lines = [f"## Research: {query}\n"]
    lines.append(f"Se consultaron {len(sources)} fuentes.\n")

    for i, src in enumerate(sources, 1):
        trust = "alta" if src.trust_score >= 0.9 else "media" if src.trust_score >= 0.7 else "baja"
        lines.append(f"### {i}. [{trust}] {src.title}")
        lines.append(f"Fuente: {src.url}")
        if src.fetched_text:
            if src.snippet:
                lines.append(f"Resumen del buscador (no verificado independientemente): {src.snippet[:600]}")
            preview = src.fetched_text[:_PREVIEW_CHARS]
            if len(src.fetched_text) > _PREVIEW_CHARS:
                preview += "..."
            lines.append(f"\n{preview}\n")
        elif src.snippet:
            # Si la página no se pudo leer, el snippet del buscador sigue
            # siendo información útil — antes se descartaba.
            lines.append(f"\n{src.snippet}\n")
        if src.error:
            lines.append(f"(No se pudo leer la página completa: {src.error})")
        lines.append("")

    if extra:
        lines.append("### Otros resultados (solo resumen del buscador)")
        for r in extra:
            lines.append(f"- {r.title} — {r.url}\n  {r.snippet[:300]}")

    return "\n".join(lines)


def research(
    query: str,
    max_search_results: int = 10,
    max_fetches: int = 5,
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

    # Paso 3: Fetch de las top URLs — en paralelo (antes era una por una y
    # cada página lenta sumaba hasta 10s al turno).
    candidates = [r for r in ranked if rank_source(r.url) >= min_trust][:max_fetches]
    workers = max(1, min(_FETCH_WORKERS, len(candidates)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fetched: list[FetchResult] = list(pool.map(lambda r: fetch_url(r.url), candidates))

    sources: list[ResearchSource] = [
        ResearchSource(
            url=result.url,
            title=result.title,
            snippet=result.snippet,
            fetched_text=fetch_result.text if fetch_result.available else "",
            trust_score=rank_source(result.url),
            error=fetch_result.error,
        )
        for result, fetch_result in zip(candidates, fetched)
    ]

    # Paso 4: Resumen (+ snippets del resto de resultados no leídos)
    used = {r.url for r in candidates}
    extra = [r for r in ranked if r.url not in used and rank_source(r.url) >= min_trust]
    summary = _build_summary(query, sources, fetched, extra)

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

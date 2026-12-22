"""Búsqueda web sin API key vía `ddgs` (metabuscador: Bing, Brave, DuckDuckGo...).

`duckduckgo_search` quedó obsoleto (renombrado a `ddgs`) y en la práctica
devolvía 0 resultados sin error, así que JARVIS "nunca encontraba nada".
Ahora se usa `ddgs` y, si un motor no trae resultados, se prueba el
siguiente de `_BACKENDS` antes de rendirse.

Degradación graciosa: si ninguna librería está instalada, `web_search()`
devuelve un `WebSearchResult` vacío con `available=False` y un mensaje
explicativo. Nunca levanta excepción al caller.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Any

from app.core.logging_setup import get_logger

log = get_logger("web.search")

# Intento de import; si falla, available=False y todo degrada.
try:
    from ddgs import DDGS  # type: ignore[import-untyped]

    _HAS_DDG = True
    _LEGACY_DDG = False
except ImportError:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from duckduckgo_search import DDGS  # type: ignore[import-untyped]
        _HAS_DDG = True
        _LEGACY_DDG = True
    except ImportError:
        _HAS_DDG = False
        _LEGACY_DDG = False

# Orden de motores a probar. "auto" deja que ddgs elija; los siguientes son
# respaldos explícitos cuando el anterior no trae nada o falla.
_BACKENDS: tuple[str, ...] = ("auto", "bing", "brave", "duckduckgo")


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
            error="Búsqueda web no disponible. Instalar con: pip install ddgs",
        )

    if not query or not query.strip():
        return WebSearchResult(query=query, available=False, error="Query vacía.")

    last_error: Exception | None = None
    backends = ("",) if _LEGACY_DDG else _BACKENDS
    for backend in backends:
        try:
            raw = _search_backend(query, region, max_results, backend)
        except Exception as exc:  # noqa: BLE001 — se prueba el siguiente motor
            last_error = exc
            log.info("Búsqueda '%s' con backend %s falló: %s", query, backend or "legacy", exc)
            continue
        results = _to_results(raw)
        if results:
            log.info("Búsqueda '%s' (%s): %d resultados", query, backend or "legacy", len(results))
            return WebSearchResult(query=query, results=results)

    if last_error is not None:
        log.warning("Error en búsqueda web '%s': %s", query, last_error)
        return WebSearchResult(
            query=query,
            available=False,
            error=f"Error de búsqueda: {last_error}",
        )
    log.info("Búsqueda '%s': 0 resultados en todos los motores", query)
    return WebSearchResult(query=query)


def _search_backend(query: str, region: str, max_results: int, backend: str) -> list[dict[str, Any]]:
    kwargs: dict[str, Any] = {"region": region, "max_results": max_results}
    if backend:
        kwargs["backend"] = backend
    with DDGS() as ddgs:
        return list(ddgs.text(query, **kwargs) or [])


def _to_results(raw: list[dict[str, Any]]) -> list[WebResult]:
    results: list[WebResult] = []
    seen: set[str] = set()
    for r in raw:
        url = r.get("href") or r.get("link") or r.get("url") or ""
        if not url or url in seen:
            continue
        seen.add(url)
        results.append(
            WebResult(
                title=r.get("title", ""),
                url=url,
                snippet=r.get("body", r.get("snippet", "")),
            )
        )
    return results

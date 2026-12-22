"""Tools de Web Research para JARVIS (Fase 4).

Tres herramientas registradas en el `build_tool_registry()`:

- `buscar_web`: búsqueda segura (SAFE) — solo lee, no tiene side effects.
- `fetch_url`: fetch de contenido (SAFE) — solo lee una URL.
- `investigar`: research autónomo (LOW) — hace múltiples búsquedas y fetches.

La dependencia de `httpx` y `ddgs` es opcional. Si no están
instaladas, las tools no se registran y el resto de JARVIS sigue
funcionando sin internet. Degradación honesta: nunca fabrican resultados.
"""

from __future__ import annotations

import asyncio

from typing import Any

from app.core.logging_setup import get_logger
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.web.fetch import fetch_url
from app.web.ranker import format_source_rank
from app.web.research import research
from app.web.search import web_search

log = get_logger("web_tools")

# 4000 recortaba casi todo el contenido leído; el LLM "se quedaba corto".
_MAX_OUTPUT_CHARS = 16000


class WebSearchTool(Tool):
    """Busca en la web usando DuckDuckGo."""

    name = "buscar_web"
    description = (
        "Busca información en internet. Devuelve títulos, URLs y snippets "
        "de los resultados más relevantes. Usala cuando el usuario pregunte "
        "algo que requiera información actualizada o que no tengas en memoria."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Texto de búsqueda.",
            },
            "max_results": {
                "type": "integer",
                "description": "Cantidad máxima de resultados (default 8, máximo 15).",
            },
        },
        "required": ["query"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        query = str(kwargs.get("query", "")).strip()
        if not query:
            return ToolResult(success=False, error="Se requiere un texto de búsqueda.")

        max_results = max(1, min(int(kwargs.get("max_results", 8)), 15))
        result = await asyncio.to_thread(web_search, query, max_results=max_results)

        if not result.available:
            return ToolResult(success=False, error=result.error)

        if not result.results:
            return ToolResult(success=True, output=f"No se encontraron resultados para: {query}")

        lines = [f"Resultados para: {query}\n"]
        for i, r in enumerate(result.results, 1):
            lines.append(f"{i}. {r.title}")
            lines.append(f"   {r.url}")
            if r.snippet:
                lines.append(f"   {r.snippet[:200]}")
            lines.append("")

        output = "\n".join(lines)
        if len(output) > _MAX_OUTPUT_CHARS:
            output = output[:_MAX_OUTPUT_CHARS] + "\n\n[...truncado...]"

        return ToolResult(success=True, output=output)


class WebFetchTool(Tool):
    """Fetch de contenido web y extracción de texto plano."""

    name = "fetch_url"
    description = (
        "Abre una página web y extrae su contenido en texto plano. "
        "Úsala para leer artículos, documentación, o cualquier página "
        "que el usuario mencione o que aparezca en una búsqueda."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "URL completa de la página a fetchear (debe empezar con http:// o https://).",
            },
            "max_chars": {
                "type": "integer",
                "description": "Máximo de caracteres a extraer (default 12000).",
            },
        },
        "required": ["url"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        url = str(kwargs.get("url", "")).strip()
        if not url:
            return ToolResult(success=False, error="Se requiere una URL.")

        max_chars = max(1, min(int(kwargs.get("max_chars", 12000)), _MAX_OUTPUT_CHARS))
        result = await asyncio.to_thread(fetch_url, url, max_chars=max_chars)

        if not result.available:
            return ToolResult(success=False, error=result.error)

        output_parts = [f"# {result.title}\n"]
        output_parts.append(f"Fuente: {format_source_rank(result.url, result.title)}\n")
        output_parts.append(result.text)

        output = "\n".join(output_parts)
        if len(output) > _MAX_OUTPUT_CHARS:
            output = output[:_MAX_OUTPUT_CHARS] + "\n\n[...truncado...]"

        return ToolResult(success=True, output=output)


class ResearchTool(Tool):
    """Research web autónomo: búsqueda → fetch → ranking → resumen."""

    name = "investigar"
    description = (
        "Investiga un tema en la web de forma autónoma: busca, fetcha las "
        "mejores fuentes, las rankea por confiabilidad y devuelve un resumen "
        "estructurado con las fuentes consultadas. Usala para preguntas "
        "complexas que requieran múltiples fuentes o análisis profundo."
    )
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Pregunta o tema a investigar.",
            },
            "max_fetches": {
                "type": "integer",
                "description": "Máximo de páginas a leer (default 5, máximo 10).",
            },
        },
        "required": ["query"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        query = str(kwargs.get("query", "")).strip()
        if not query:
            return ToolResult(success=False, error="Se requiere un tema o pregunta.")

        max_fetches = max(1, min(int(kwargs.get("max_fetches", 5)), 10))
        # research() es bloqueante (red): en un hilo para no congelar el
        # event loop (Telegram/GUI dejan de responder mientras busca).
        result = await asyncio.to_thread(research, query, max_fetches=max_fetches)

        if not result.available:
            return ToolResult(success=False, error=result.error)

        output = result.summary
        if len(output) > _MAX_OUTPUT_CHARS:
            output = output[:_MAX_OUTPUT_CHARS] + "\n\n[...truncado...]"

        return ToolResult(success=True, output=output)

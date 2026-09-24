from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from app.agents.catalog import SPECIALIST_TOOLS, AgentCatalog
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.interfaces.llm_provider import LLMProvider
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.permissions import PermissionManager

_DESCRIPTION_CHARS = 220


class SearchSpecialistTool(Tool):
    """Busca en el catálogo de especialistas (`AgentCatalog`). Existe para
    no meter ~200 descripciones en el prompt de cada turno: el modelo busca
    solo cuando le hace falta un experto."""

    name = "buscar_especialista"
    description = (
        "Busca en el catálogo de agentes especialistas (más de 200: marketing, ventas, "
        "finanzas, legal, seguridad, ingeniería, diseño, juegos, datos, etc.) los más "
        "adecuados para una tarea. Devuelve su id y qué hacen. Después usa "
        "consultar_especialista con el id elegido."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "tema": {
                "type": "string",
                "description": "Palabras clave de la especialidad buscada, idealmente en inglés "
                "(ej. 'seo', 'security audit', 'financial model').",
            }
        },
        "required": ["tema"],
    }

    def __init__(self, catalog: AgentCatalog) -> None:
        self._catalog = catalog

    async def execute(self, **kwargs: Any) -> ToolResult:
        encontrados = await asyncio.to_thread(self._catalog.search, kwargs["tema"])
        if not encontrados:
            return ToolResult(
                success=True,
                output="Ningún especialista coincide. Prueba con otras palabras clave (en inglés funciona mejor).",
            )
        lineas = []
        for agente in encontrados:
            desc = agente.description
            if len(desc) > _DESCRIPTION_CHARS:
                desc = desc[:_DESCRIPTION_CHARS].rstrip() + "…"
            lineas.append(f"- {agente.id}: {desc}")
        return ToolResult(success=True, output="\n".join(lineas))


class ConsultSpecialistTool(Tool):
    """Le pasa una tarea a un especialista del catálogo: un `JarvisCore`
    aislado con el prompt del especialista y solo tools de lectura e
    investigación (`SPECIALIST_TOOLS`). Mismo patrón que `delegar_tarea`
    (mismo provider y mismo PermissionManager: no hay atajo de permisos)."""

    name = "consultar_especialista"
    description = (
        "Le encarga una tarea a un especialista del catálogo (id obtenido con "
        "buscar_especialista) y devuelve su respuesta. El especialista no ve esta "
        "conversación: describe la tarea completa y con todo el contexto necesario. "
        "Solo puede leer e investigar (web, memoria, notas, archivos); no ejecuta "
        "acciones."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "especialista": {"type": "string", "description": "Id del especialista (de buscar_especialista)."},
            "tarea": {"type": "string", "description": "Tarea clara y autocontenida."},
        },
        "required": ["especialista", "tarea"],
    }

    def __init__(
        self,
        catalog: AgentCatalog,
        provider: LLMProvider,
        database_path: Path,
        tools: dict[str, Tool],
        permission_manager: PermissionManager | None = None,
    ) -> None:
        self._catalog = catalog
        self._provider = provider
        self._database_path = database_path
        self._tools = tools
        self._permissions = permission_manager

    async def execute(self, **kwargs: Any) -> ToolResult:
        agente = await asyncio.to_thread(self._catalog.get, kwargs["especialista"])
        if agente is None:
            return ToolResult(
                success=False,
                error=f"No existe el especialista '{kwargs['especialista']}'. Usa buscar_especialista.",
            )

        permitidas = {n: t for n, t in self._tools.items() if n in SPECIALIST_TOOLS}
        sub_core = JarvisCore(
            self._provider,
            ConversationContext(self._database_path),
            tools=permitidas,
            permission_manager=self._permissions,
        )
        disponibles = ", ".join(sorted(permitidas)) or "ninguna"
        entrada = (
            f"{agente.prompt}\n\n---\n"
            "Contexto: trabajas como especialista dentro de JARVIS, el asistente del usuario. "
            f"Solo tienes estas herramientas: {disponibles}. Si tus instrucciones mencionan "
            "otras (editar archivos, ejecutar comandos, publicar), no las tienes: entrega el "
            "resultado como texto para que JARVIS o el usuario decidan. Responde en el idioma "
            "de la tarea.\n\n"
            f"Tarea encomendada por JARVIS: {kwargs['tarea']}"
        )
        respuesta = await sub_core.think(entrada)
        return ToolResult(success=True, output=f"[{agente.id}] {respuesta}")

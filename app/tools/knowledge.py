"""Tools del Second Brain.

Cuatro herramientas, con el mismo contrato que todas las demás
(`app/interfaces/tool.py`), así que heredan gratis permisos, confirmación,
timeout, auditoría y eventos del `ToolRouter`. No hay ninguna vía paralela
para llegar al conocimiento: si una acción sobre la memoria no pasa por acá,
no ocurre.

Sobre los niveles de riesgo:

- `consultar_memoria`, `explorar_grafo` y `ver_fuentes` son `SAFE`: leen lo
  que el propio usuario ya guardó.
- `ingerir_documento` es `MEDIUM`: lee archivos del disco y escribe en la
  base. Además pasa por `FileAccessPolicy`, la misma allow-list que usan las
  tools de archivos — indexar es leer, y leer fuera de los directorios
  permitidos sigue estando prohibido aunque el destino sea la memoria.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.knowledge.schema import EntityType
from app.knowledge.services import KnowledgeServices
from app.security.file_policy import FileAccessPolicy

log = get_logger("knowledge_tools")

_MAX_OUTPUT_CHARS = 4000


class IngestDocumentTool(Tool):
    """Ingiere un archivo o una carpeta al Second Brain."""

    name = "ingerir_documento"
    description = (
        "Lee un archivo o una carpeta del disco y lo incorpora a la memoria de JARVIS: "
        "lo fragmenta, lo indexa y extrae entidades y relaciones al grafo de conocimiento. "
        "Soporta txt, md, pdf, docx, xlsx, csv, json y código fuente. "
        "Usala cuando el usuario pida 'aprendé este documento', 'indexá esta carpeta' o "
        "'leé este archivo y recordalo'."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "ruta": {
                "type": "string",
                "description": "Ruta del archivo o carpeta a ingerir.",
            },
            "recursivo": {
                "type": "boolean",
                "description": "Si la ruta es una carpeta, recorrer subcarpetas. Por defecto true.",
            },
            "forzar": {
                "type": "boolean",
                "description": (
                    "Reingerir aunque el contenido no haya cambiado. Por defecto false: "
                    "un archivo sin cambios se saltea."
                ),
            },
        },
        "required": ["ruta"],
    }

    def __init__(self, services: KnowledgeServices, file_policy: FileAccessPolicy) -> None:
        self._services = services
        self._policy = file_policy

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        ruta = parameters.get("ruta", "?")
        return f"Se va a leer e indexar: {ruta}\nEl contenido se guarda en la memoria local de JARVIS."

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            ruta = self._policy.resolve(str(kwargs["ruta"]))
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        except (KeyError, OSError) as exc:
            return ToolResult(success=False, error=f"Ruta inválida: {exc}")

        recursivo = bool(kwargs.get("recursivo", True))
        forzar = bool(kwargs.get("forzar", False))

        # La ingestión hace E/S y cálculo pesado (embeddings): a un hilo, para
        # no bloquear el event loop mientras corre.
        if ruta.is_dir():
            reporte = await asyncio.to_thread(
                self._services.pipeline.ingest_directory, ruta, recursive=recursivo, force=forzar
            )
            # Second Brain (Fase 2): enriquecer cada documento ingerido con
            # extracción LLM si está disponible. Los documentos fallidos o
            # saltados se omiten.
            llm_stats = {"entities": 0, "relations": 0}
            if self._services.llm_extractor is not None:
                for resultado in reporte.ingested:
                    # Re-parseamos el documento para obtener el SourceDocument
                    # completo (necesario para la extracción LLM).
                    try:
                        from app.knowledge.parsers import ParserRegistry
                        parsers = ParserRegistry()
                        doc = parsers.parse(Path(resultado.locator))
                        enhance = await self._services.pipeline.enhance_document_with_llm(doc)
                        llm_stats["entities"] += enhance["entities"]
                        llm_stats["relations"] += enhance["relations"]
                    except Exception:  # noqa: BLE001
                        pass  # La extracción LLM es best-effort

            detalle = "\n".join(r.summary() for r in reporte.results[:40])
            resumen = f"{reporte.summary()}\n\n{detalle}"
            if llm_stats["entities"] > 0:
                resumen += f"\n\nExtracción LLM: +{llm_stats['entities']} entidades, +{llm_stats['relations']} relaciones"
            # Un lote con TODOS los archivos fallidos es un fallo real, no un
            # éxito parcial: decir "listo" ahí sería exactamente el tipo de
            # reporte sin respaldo que el proyecto prohíbe.
            exito = bool(reporte.ingested or reporte.skipped)
            return ToolResult(
                success=exito,
                output=self._truncate(resumen) if exito else None,
                error=None if exito else self._truncate(resumen),
            )

        resultado = await asyncio.to_thread(
            self._services.pipeline.ingest_file, ruta, force=forzar
        )
        if not resultado.ok:
            return ToolResult(success=False, error=resultado.error)

        # Second Brain (Fase 2): enriquecer con extracción LLM si disponible.
        llm_msg = ""
        if self._services.llm_extractor is not None and resultado.chunks > 0:
            try:
                from app.knowledge.parsers import ParserRegistry
                parsers = ParserRegistry()
                doc = parsers.parse(ruta)
                enhance = await self._services.pipeline.enhance_document_with_llm(doc)
                if enhance["entities"] > 0:
                    llm_msg = (
                        f"\n\nExtracción LLM: +{enhance['entities']} entidades, "
                        f"+{enhance['relations']} relaciones"
                    )
            except Exception:  # noqa: BLE001
                pass  # La extracción LLM es best-effort

        aviso = ""
        if resultado.chunks and not resultado.embedded:
            aviso = (
                "\n\nNota: se indexó sin vectores (búsqueda por palabra clave y grafo). "
                "Para búsqueda semántica: MEMORY_SEMANTIC_ENABLED=true y "
                "pip install sentence-transformers"
            )
        return ToolResult(success=True, output=self._truncate(resultado.summary() + aviso + llm_msg))

    @staticmethod
    def _truncate(texto: str) -> str:
        return texto if len(texto) <= _MAX_OUTPUT_CHARS else f"{texto[:_MAX_OUTPUT_CHARS]}\n[…]"


class SearchKnowledgeTool(Tool):
    """Consulta la memoria y devuelve evidencia citada."""

    name = "consultar_memoria"
    description = (
        "Busca en la memoria de JARVIS (documentos indexados, grafo de conocimiento y notas) "
        "y devuelve los pasajes relevantes CON SUS FUENTES. "
        "Usala SIEMPRE antes de responder algo sobre los proyectos, documentos, decisiones o "
        "datos personales del usuario, en vez de responder de memoria propia. "
        "Si no devuelve nada, decí que no hay información en la memoria en vez de inventarla."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "consulta": {"type": "string", "description": "Qué se quiere saber, en lenguaje natural."},
            "resultados": {
                "type": "integer",
                "description": "Cuántos pasajes traer (por defecto 5, máximo 10).",
            },
            "expandir_grafo": {
                "type": "boolean",
                "description": (
                    "Incluir también las entidades relacionadas en el grafo. "
                    "Útil para 'mostrame todo lo relacionado con X'."
                ),
            },
        },
        "required": ["consulta"],
    }

    def __init__(self, services: KnowledgeServices) -> None:
        self._services = services

    async def execute(self, **kwargs: Any) -> ToolResult:
        consulta = str(kwargs["consulta"]).strip()
        if not consulta:
            return ToolResult(success=False, error="La consulta está vacía.")

        top_k = max(1, min(int(kwargs.get("resultados", 5) or 5), 10))
        expandir = bool(kwargs.get("expandir_grafo", False))

        conjunto = await asyncio.to_thread(
            self._services.retriever.retrieve, consulta, top_k=top_k, expand_graph=expandir
        )
        # Se registra SIEMPRE, incluso vacío: "no encontré nada" también es
        # una respuesta cuya procedencia el usuario puede querer revisar.
        self._services.citations.record(conjunto)

        if conjunto.is_empty:
            estado = self._services.status()
            return ToolResult(
                success=True,
                output=(
                    f"No hay nada en la memoria sobre «{consulta}».\n"
                    f"(Memoria actual: {estado['documents']} documentos, "
                    f"{estado['chunks']} fragmentos, {estado['nodes']} entidades.)\n"
                    "Respondé con tu conocimiento general y aclará que no viene de la memoria del usuario."
                ),
            )

        partes = [conjunto.format_for_llm()]
        if not conjunto.vector_search_available:
            partes.append(
                "\n(Búsqueda vectorial no disponible: estos resultados vienen de palabra clave y grafo.)"
            )
        return ToolResult(success=True, output="\n".join(partes))


class ExploreGraphTool(Tool):
    """Recorre el grafo de conocimiento alrededor de una entidad."""

    name = "explorar_grafo"
    description = (
        "Muestra el grafo de conocimiento: las entidades relacionadas con algo y cómo se "
        "relacionan. Usala para 'mostrame las conexiones de X', '¿qué depende de Y?' o "
        "'¿qué sé sobre este proyecto?'. Sin parámetro 'entidad', devuelve un panorama "
        "general de la memoria."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "entidad": {"type": "string", "description": "Nombre de la entidad a explorar."},
            "profundidad": {
                "type": "integer",
                "description": "Saltos a recorrer desde la entidad (1 o 2; por defecto 1).",
            },
        },
    }

    def __init__(self, services: KnowledgeServices) -> None:
        self._services = services

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = str(kwargs.get("entidad", "") or "").strip()
        if not nombre:
            return ToolResult(success=True, output=self._overview())

        profundidad = max(1, min(int(kwargs.get("profundidad", 1) or 1), 2))
        nodos = await asyncio.to_thread(self._services.graph.search_text, nombre, 5)
        if not nodos:
            return ToolResult(
                success=True,
                output=f"No hay ninguna entidad llamada «{nombre}» en el grafo.\n\n{self._overview()}",
            )

        nodo = nodos[0]
        lineas = [
            f"## {nodo.name}  ({nodo.entity_type.value})",
            "",
            f"Confianza: {nodo.effective_confidence:.0%} · Fuente: {nodo.provenance.describe()}",
        ]
        if nodo.content:
            lineas.append(f"\n{nodo.content[:500]}")

        relaciones = self._services.graph.relations_for(nodo.node_id)
        if relaciones:
            lineas.append("\n### Relaciones")
            for relacion in relaciones[:25]:
                saliente = relacion.source_id == nodo.node_id
                otro_id = relacion.target_id if saliente else relacion.source_id
                otro = self._services.graph.get_node(otro_id)
                if otro is None:
                    continue
                flecha = "→" if saliente else "←"
                lineas.append(
                    f"- {flecha} {relacion.type.value} {flecha} {otro.name} ({otro.entity_type.value})"
                )
        else:
            lineas.append("\nSin relaciones registradas todavía.")

        if profundidad > 1:
            vecinos = self._services.graph.neighbors(nodo.node_id, depth=2)
            if vecinos:
                lineas.append("\n### A dos saltos")
                lineas.append(", ".join(sorted({v.name for v in vecinos})[:30]))

        return ToolResult(success=True, output="\n".join(lineas))

    def _overview(self) -> str:
        estado = self._services.status()
        proyectos = self._services.projects.list_projects()
        tecnologias = [
            n.name for n in self._services.graph.list_nodes(entity_type=EntityType.TECHNOLOGY, limit=25)
        ]
        lineas = [
            "## Memoria de JARVIS",
            "",
            f"- Documentos indexados: {estado['documents']}",
            f"- Fragmentos: {estado['chunks']} ({estado['embedded_chunks']} con vector)",
            f"- Entidades en el grafo: {estado['nodes']}",
            f"- Relaciones: {estado['relations']}",
            f"- Búsqueda vectorial: {'disponible' if estado['vector_search_available'] else 'no disponible'}",
        ]
        if "embeddings_reason" in estado:
            lineas.append(f"  ({estado['embeddings_reason']})")
        if proyectos:
            lineas.append(f"\n**Proyectos:** {', '.join(proyectos)}")
        if tecnologias:
            lineas.append(f"\n**Tecnologías conocidas:** {', '.join(sorted(tecnologias))}")
        return "\n".join(lineas)


class SourcesTool(Tool):
    """Devuelve la evidencia real que sostuvo la última consulta."""

    name = "ver_fuentes"
    description = (
        "Muestra de dónde salió la información de la última consulta a la memoria: archivo, "
        "sección, fragmento citado y confianza. Usala cuando el usuario pregunte "
        "'¿de dónde sacaste eso?', '¿cuál es la fuente?' o '¿cómo lo sabés?'."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "consulta": {
                "type": "string",
                "description": (
                    "Opcional: fuentes de una consulta anterior concreta. "
                    "Sin esto, muestra las de la última."
                ),
            }
        },
    }

    def __init__(self, services: KnowledgeServices) -> None:
        self._services = services

    async def execute(self, **kwargs: Any) -> ToolResult:
        consulta = str(kwargs.get("consulta", "") or "").strip()
        if consulta:
            conjunto = self._services.citations.find_for(consulta)
            if conjunto is None:
                return ToolResult(
                    success=True,
                    output=f"No tengo registro de haber consultado la memoria por «{consulta}» en esta sesión.",
                )
            return ToolResult(success=True, output=conjunto.sources_block())

        return ToolResult(success=True, output=self._services.citations.explain_last())


def build_knowledge_tools(
    services: KnowledgeServices, file_policy: FileAccessPolicy
) -> tuple[Tool, ...]:
    return (
        IngestDocumentTool(services, file_policy),
        SearchKnowledgeTool(services),
        ExploreGraphTool(services),
        SourcesTool(services),
    )

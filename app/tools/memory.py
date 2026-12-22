from __future__ import annotations

import asyncio
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.vault import CATEGORIES, ObsidianVault
from app.security.secrets import SecretScanner

_RESULTADO_MAX_CHARS = 300


class SaveNoteTool(Tool):
    name = "guardar_nota"
    description = (
        "Guarda o actualiza una nota en la memoria de JARVIS (vault de Obsidian). "
        "Úsala para recordar información relevante entre conversaciones: "
        "preferencias del usuario, datos de proyectos, tareas, ideas, etc."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "categoria": {"type": "string", "enum": list(CATEGORIES)},
            "titulo": {
                "type": "string",
                "description": "Título de la nota (se usa como nombre de archivo).",
            },
            "contenido": {"type": "string", "description": "Contenido en Markdown de la nota."},
        },
        "required": ["categoria", "titulo", "contenido"],
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        try:
            path = self._vault.note_path(parameters.get("categoria", ""), parameters.get("titulo", ""))
            return RiskLevel.HIGH if path.exists() else RiskLevel.MEDIUM
        except ValueError:
            return RiskLevel.HIGH

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            ruta = await asyncio.to_thread(
                self._vault.save_note, kwargs["categoria"], kwargs["titulo"], kwargs["contenido"]
            )
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Nota guardada en '{ruta}'.")


class ReadNoteTool(Tool):
    name = "leer_nota"
    description = "Lee el contenido completo de una nota específica de la memoria de JARVIS."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "categoria": {"type": "string", "enum": list(CATEGORIES)},
            "titulo": {"type": "string"},
        },
        "required": ["categoria", "titulo"],
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            nota = await asyncio.to_thread(self._vault.read_note, kwargs["categoria"], kwargs["titulo"])
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        if nota is None:
            return ToolResult(
                success=False,
                error=f"No existe la nota '{kwargs['titulo']}' en '{kwargs['categoria']}'.",
            )
        if SecretScanner().contains_secret(nota.content):
            return ToolResult(False, error="La nota contiene secretos y no se enviará al modelo.")
        return ToolResult(success=True, output=nota.content)


class ListNotesTool(Tool):
    name = "listar_notas"
    description = "Lista las notas guardadas en la memoria de JARVIS, opcionalmente filtradas por categoría."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "categoria": {
                "type": "string",
                "enum": list(CATEGORIES),
                "description": "Opcional: filtra por categoría. Si se omite, lista todas.",
            },
        },
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            notas = await asyncio.to_thread(self._vault.list_notes, kwargs.get("categoria"))
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output="\n".join(notas) if notas else "No hay notas guardadas todavía.")


class SearchNotesTool(Tool):
    name = "buscar_notas"
    description = "Busca en la memoria de JARVIS notas cuyo título o contenido coincida con un texto."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"texto": {"type": "string", "description": "Texto a buscar."}},
        "required": ["texto"],
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        resultados = await asyncio.to_thread(self._vault.search_notes, kwargs["texto"])
        resultados = [note for note in resultados if not SecretScanner().contains_secret(note.content)]
        if not resultados:
            return ToolResult(success=True, output="No se encontraron notas.")
        resumen = "\n\n".join(
            f"### {nota.category}/{nota.title}\n{nota.content[:_RESULTADO_MAX_CHARS]}" for nota in resultados
        )
        return ToolResult(success=True, output=resumen)


class DeleteNoteTool(Tool):
    name = "borrar_nota"
    description = "Borra una nota del vault de Obsidian por categoría y título, con confirmación."
    risk_level = RiskLevel.HIGH
    input_schema = {"type": "object", "properties": {
        "categoria": {"type": "string", "enum": list(CATEGORIES)},
        "titulo": {"type": "string"}}, "required": ["categoria", "titulo"]}

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            deleted = await asyncio.to_thread(self._vault.delete_note, kwargs["categoria"], kwargs["titulo"])
            return ToolResult(deleted, output="Nota borrada." if deleted else None,
                              error=None if deleted else "La nota no existe.")
        except (ValueError, OSError) as exc:
            return ToolResult(False, error=str(exc))

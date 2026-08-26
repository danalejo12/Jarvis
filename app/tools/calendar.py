from __future__ import annotations

import asyncio
import datetime as dt
from typing import Any

from app.integrations.google_auth import GoogleAuthError, GoogleServiceMixin
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class ListEventsTool(Tool, GoogleServiceMixin):
    name = "listar_eventos"
    description = (
        "Lista próximos eventos de tu Google Calendar, opcionalmente "
        "filtrando por texto libre o por un rango de fechas."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "consulta": {"type": "string", "description": "Texto libre para filtrar eventos (opcional)."},
            "desde": {
                "type": "string",
                "description": "Fecha/hora ISO 8601 desde la que buscar (default: ahora).",
            },
            "hasta": {"type": "string", "description": "Fecha/hora ISO 8601 hasta la que buscar (opcional)."},
            "max_resultados": {"type": "integer", "description": "Máximo de eventos a devolver (default 10)."},
        },
        "required": [],
    }
    _api_name = "calendar"
    _api_version = "v3"

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._list_sync, kwargs)
        except GoogleAuthError as exc:
            return ToolResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001 — errores reales de la API de Calendar, se muestran tal cual
            return ToolResult(success=False, error=f"Error consultando Calendar: {exc}")

    def _list_sync(self, params: dict[str, Any]) -> ToolResult:
        service = self._get_service()
        time_min = params.get("desde") or dt.datetime.now(dt.timezone.utc).isoformat()
        list_kwargs: dict[str, Any] = dict(
            calendarId="primary",
            timeMin=time_min,
            maxResults=int(params.get("max_resultados") or 10),
            singleEvents=True,
            orderBy="startTime",
        )
        if params.get("hasta"):
            list_kwargs["timeMax"] = params["hasta"]
        if params.get("consulta"):
            list_kwargs["q"] = params["consulta"]

        resultado = service.events().list(**list_kwargs).execute()
        items = resultado.get("items", [])
        if not items:
            return ToolResult(success=True, output="Sin eventos.")

        lineas = []
        for ev in items:
            inicio = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date", "?")
            lineas.append(f"[{ev.get('id')}] {ev.get('summary', '(sin título)')} — {inicio}")
        return ToolResult(success=True, output="\n".join(lineas))


class CreateEventTool(Tool, GoogleServiceMixin):
    name = "crear_evento"
    description = "Crea un evento nuevo en tu Google Calendar."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "titulo": {"type": "string"},
            "inicio": {"type": "string", "description": "Fecha/hora ISO 8601 de inicio."},
            "fin": {"type": "string", "description": "Fecha/hora ISO 8601 de fin."},
            "descripcion": {"type": "string", "description": "Descripción opcional del evento."},
        },
        "required": ["titulo", "inicio", "fin"],
    }
    _api_name = "calendar"
    _api_version = "v3"

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Titulo: {parameters.get('titulo', '')}\n"
            f"Inicio: {parameters.get('inicio', '')}\n"
            f"Fin: {parameters.get('fin', '')}\n"
            "Operacion: CREAR EVENTO"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._create_sync, kwargs)
        except GoogleAuthError as exc:
            return ToolResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"No se pudo crear el evento: {exc}")

    def _create_sync(self, params: dict[str, Any]) -> ToolResult:
        service = self._get_service()
        body: dict[str, Any] = {
            "summary": params["titulo"],
            "start": {"dateTime": params["inicio"]},
            "end": {"dateTime": params["fin"]},
        }
        if params.get("descripcion"):
            body["description"] = params["descripcion"]
        creado = service.events().insert(calendarId="primary", body=body).execute()
        return ToolResult(
            success=True,
            output=f"Evento creado: '{creado.get('summary')}' (id={creado.get('id')}) — {creado.get('htmlLink', '')}",
        )


class DeleteEventTool(Tool, GoogleServiceMixin):
    name = "borrar_evento"
    description = "Elimina un evento de tu Google Calendar por su ID."
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "id_evento": {"type": "string", "description": "ID del evento, de 'listar_eventos'."},
            "confirmar": {"type": "boolean", "description": "Debe ser true para confirmar la eliminación."},
        },
        "required": ["id_evento", "confirmar"],
    }
    _api_name = "calendar"
    _api_version = "v3"

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return f"Evento: {parameters.get('id_evento', '')}\nOperacion: ELIMINAR PERMANENTEMENTE"

    async def execute(self, **kwargs: Any) -> ToolResult:
        if not kwargs.get("confirmar"):
            return ToolResult(success=False, error="Debes pasar confirmar=true para eliminar un evento.")
        try:
            return await asyncio.to_thread(self._delete_sync, kwargs["id_evento"])
        except GoogleAuthError as exc:
            return ToolResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"No se pudo eliminar el evento: {exc}")

    def _delete_sync(self, id_evento: str) -> ToolResult:
        service = self._get_service()
        service.events().delete(calendarId="primary", eventId=id_evento).execute()
        return ToolResult(success=True, output=f"Evento eliminado: '{id_evento}'.")

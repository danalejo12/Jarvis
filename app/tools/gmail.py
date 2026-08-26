from __future__ import annotations

import asyncio
import base64
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from app.integrations.google_auth import GoogleAuthError, GoogleServiceMixin
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.secrets import SecretScanner


def _headers_of(payload: dict[str, Any]) -> dict[str, str]:
    return {h["name"]: h["value"] for h in payload.get("headers", [])}


def _extract_body(payload: dict[str, Any]) -> str:
    """Camina la estructura MIME (potencialmente multipart/anidada) de un
    mensaje de Gmail y devuelve la primera parte de texto plano legible."""
    body = payload.get("body", {})
    if payload.get("mimeType") == "text/plain" and body.get("data"):
        return base64.urlsafe_b64decode(body["data"]).decode("utf-8", errors="replace")
    for part in payload.get("parts", []) or []:
        texto = _extract_body(part)
        if texto:
            return texto
    return ""


class SearchEmailTool(Tool, GoogleServiceMixin):
    name = "buscar_correo"
    description = (
        "Busca correos en Gmail con la sintaxis de búsqueda de Gmail "
        "(from:, subject:, after:, is:unread, etc.) y devuelve remitente, "
        "asunto, fecha y un fragmento de cada resultado, con el ID de cada "
        "uno para leerlo completo con 'leer_correo'."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "consulta": {
                "type": "string",
                "description": "Búsqueda estilo Gmail, ej. 'from:banco after:2026/08/01 is:unread'.",
            },
            "max_resultados": {
                "type": "integer",
                "description": "Máximo de correos a devolver (default 10).",
            },
        },
        "required": ["consulta"],
    }
    _api_name = "gmail"
    _api_version = "v1"

    async def execute(self, **kwargs: Any) -> ToolResult:
        consulta = kwargs["consulta"]
        max_resultados = int(kwargs.get("max_resultados") or 10)
        try:
            return await asyncio.to_thread(self._search_sync, consulta, max_resultados)
        except GoogleAuthError as exc:
            return ToolResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001 — errores reales de la API de Gmail, se muestran tal cual
            return ToolResult(success=False, error=f"Error consultando Gmail: {exc}")

    def _search_sync(self, consulta: str, max_resultados: int) -> ToolResult:
        service = self._get_service()
        resultado = service.users().messages().list(userId="me", q=consulta, maxResults=max_resultados).execute()
        mensajes = resultado.get("messages", [])
        if not mensajes:
            return ToolResult(success=True, output="Sin resultados.")

        lineas = []
        for m in mensajes:
            detalle = (
                service.users()
                .messages()
                .get(userId="me", id=m["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"])
                .execute()
            )
            headers = _headers_of(detalle.get("payload", {}))
            lineas.append(
                f"[{m['id']}] De: {headers.get('From', '?')} — "
                f"Asunto: {headers.get('Subject', '(sin asunto)')} — {headers.get('Date', '')}\n"
                f"  {detalle.get('snippet', '')}"
            )
        return ToolResult(success=True, output="\n".join(lineas))


class ReadEmailTool(Tool, GoogleServiceMixin):
    name = "leer_correo"
    description = "Lee el cuerpo completo de un correo de Gmail por su ID (el que devuelve 'buscar_correo')."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"id_correo": {"type": "string", "description": "ID del mensaje, de 'buscar_correo'."}},
        "required": ["id_correo"],
    }
    _api_name = "gmail"
    _api_version = "v1"

    def __init__(
        self,
        credentials_path: Path,
        token_path: Path,
        service: Any | None = None,
        scanner: SecretScanner | None = None,
    ) -> None:
        super().__init__(credentials_path, token_path, service)
        self._scanner = scanner or SecretScanner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._read_sync, kwargs["id_correo"])
        except GoogleAuthError as exc:
            return ToolResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"No se pudo leer el correo: {exc}")

    def _read_sync(self, id_correo: str) -> ToolResult:
        service = self._get_service()
        mensaje = service.users().messages().get(userId="me", id=id_correo, format="full").execute()
        payload = mensaje.get("payload", {})
        headers = _headers_of(payload)
        cuerpo = _extract_body(payload) or "(sin contenido de texto plano)"
        if self._scanner.contains_secret(cuerpo):
            return ToolResult(
                success=False,
                error="El correo contiene información potencialmente sensible y no se enviará a un proveedor de IA remoto.",
            )
        texto = (
            f"De: {headers.get('From', '?')}\n"
            f"Para: {headers.get('To', '?')}\n"
            f"Asunto: {headers.get('Subject', '(sin asunto)')}\n"
            f"Fecha: {headers.get('Date', '')}\n\n"
            f"{cuerpo}"
        )
        return ToolResult(success=True, output=texto)


class SendEmailTool(Tool, GoogleServiceMixin):
    name = "enviar_correo"
    description = "Envía un correo real desde tu cuenta de Gmail."
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "para": {"type": "string", "description": "Destinatario(s), separados por coma."},
            "asunto": {"type": "string"},
            "cuerpo": {"type": "string", "description": "Texto plano del mensaje."},
        },
        "required": ["para", "asunto", "cuerpo"],
    }
    _api_name = "gmail"
    _api_version = "v1"

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Para: {parameters.get('para', '')}\n"
            f"Asunto: {parameters.get('asunto', '')}\n"
            "Operacion: ENVIAR CORREO REAL"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._send_sync, kwargs["para"], kwargs["asunto"], kwargs["cuerpo"])
        except GoogleAuthError as exc:
            return ToolResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"No se pudo enviar el correo: {exc}")

    def _send_sync(self, para: str, asunto: str, cuerpo: str) -> ToolResult:
        service = self._get_service()
        mensaje = MIMEText(cuerpo)
        mensaje["to"] = para
        mensaje["subject"] = asunto
        raw = base64.urlsafe_b64encode(mensaje.as_bytes()).decode("ascii")
        enviado = service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return ToolResult(success=True, output=f"Correo enviado a {para} (id={enviado.get('id')}).")

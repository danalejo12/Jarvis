"""Gmail draft CRUD and reversible mailbox operations through the real API."""
from __future__ import annotations

import asyncio
import base64
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from app.integrations.google_auth import GMAIL_SCOPES, GoogleServiceMixin, load_credentials
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.file_policy import FileAccessPolicy
from app.security.secrets import SecretScanner
from app.tools.gmail import _extract_body, _headers_of

MANAGE_SCOPES = tuple(GMAIL_SCOPES) + ("https://www.googleapis.com/auth/gmail.modify",)


def build_message(parameters: dict[str, Any], policy: FileAccessPolicy) -> dict[str, str]:
    message = EmailMessage()
    for header, key in (("To", "para"), ("Subject", "asunto"), ("Cc", "cc")):
        value = str(parameters.get(key, ""))
        if "\n" in value or "\r" in value:
            raise ValueError("Cabecera de correo inválida.")
        if value:
            message[header] = value
    message.set_content(str(parameters.get("cuerpo", "")))
    attachments = parameters.get("adjuntos", [])
    if not isinstance(attachments, list) or len(attachments) > 10:
        raise ValueError("Adjuntos debe ser una lista de hasta 10 rutas.")
    total = 0
    for raw_path in attachments:
        path = policy.resolve(str(raw_path))
        if not path.is_file():
            raise ValueError("El adjunto no existe.")
        total += path.stat().st_size
        if total > 18 * 1024 * 1024:
            raise ValueError("Los adjuntos superan 18 MB (límite antes de codificar MIME).")
        message.add_attachment(path.read_bytes(), maintype="application", subtype="octet-stream", filename=path.name)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    result = {"raw": raw}
    if parameters.get("id_hilo"):
        result["threadId"] = str(parameters["id_hilo"])
    return result


class GmailDraftTool(Tool, GoogleServiceMixin):
    name = "gestionar_borrador_correo"
    description = "CRUD de borradores de Gmail: listar, leer, crear, actualizar, borrar o enviar. Soporta adjuntos de archivos permitidos. IDs de borrador e IDs de mensaje son distintos. Enviar requiere aprobación."
    risk_level = RiskLevel.SAFE
    _api_name = "gmail"
    _api_version = "v1"
    _required_scopes = MANAGE_SCOPES
    input_schema = {"type": "object", "properties": {
        "accion": {"type": "string", "enum": ["listar", "leer", "crear", "actualizar", "borrar", "enviar"]},
        "id_borrador": {"type": "string"}, "para": {"type": "string"}, "cc": {"type": "string"},
        "asunto": {"type": "string"}, "cuerpo": {"type": "string"}, "id_hilo": {"type": "string"},
        "adjuntos": {"type": "array", "items": {"type": "string"}},
        "limite": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["accion"]}

    def __init__(self, credentials_path: Path, token_path: Path, service: Any = None,
                 policy: FileAccessPolicy | None = None) -> None:
        super().__init__(credentials_path, token_path, service)
        self._policy = policy or FileAccessPolicy((Path.cwd(),))

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        return RiskLevel.SAFE if parameters.get("accion") in {"listar", "leer"} else RiskLevel.HIGH

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (f"Gmail: {parameters.get('accion')}\nBorrador: {parameters.get('id_borrador', '')}\n"
                f"Para: {parameters.get('para', '')}\nAsunto: {parameters.get('asunto', '')}\n"
                f"Texto: {parameters.get('cuerpo', '')}\nAdjuntos: {parameters.get('adjuntos', [])}")

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._execute_sync, kwargs)
        except Exception as exc:
            # API exceptions may include content: return only actionable auth errors.
            from app.integrations.google_auth import GoogleAuthError
            error = str(exc) if isinstance(exc, (GoogleAuthError, ValueError, PermissionError)) else f"Gmail falló ({type(exc).__name__}); verifica conexión, cuenta y permisos."
            return ToolResult(False, error=error)

    def _execute_sync(self, parameters: dict[str, Any]) -> ToolResult:
        action = parameters["accion"]
        if action not in {"listar", "leer", "crear", "actualizar", "borrar", "enviar"}:
            raise ValueError("Acción de borrador inválida.")
        draft_id = str(parameters.get("id_borrador", "")).strip()
        if action not in {"listar", "crear"} and not draft_id:
            raise ValueError("Falta id_borrador.")
        body = None
        if action in {"crear", "actualizar"}:
            if not all(key in parameters for key in ("para", "asunto", "cuerpo")):
                raise ValueError("Crear/actualizar requiere para, asunto y cuerpo completos.")
            body = {"message": build_message(parameters, self._policy)}
        limit = int(parameters.get("limite", 20))
        if not 1 <= limit <= 100:
            raise ValueError("Límite fuera de 1 a 100.")
        drafts = self._get_service().users().drafts()
        if action == "listar":
            return ToolResult(True, output=drafts.list(userId="me", maxResults=limit).execute())
        if action == "leer":
            result = drafts.get(userId="me", id=draft_id, format="full").execute()
            payload = result.get("message", {}).get("payload", {})
            output = {"id_borrador": result.get("id"), "cabeceras": _headers_of(payload), "cuerpo": _extract_body(payload)}
            if SecretScanner().contains_secret(str(output)):
                return ToolResult(False, error="El borrador contiene secretos y no se enviará al modelo.")
            return ToolResult(True, output=output)
        if action == "crear":
            result = drafts.create(userId="me", body=body).execute()
        elif action == "actualizar":
            result = drafts.update(userId="me", id=draft_id, body=body).execute()
        elif action == "borrar":
            drafts.delete(userId="me", id=draft_id).execute()
            return ToolResult(True, output=f"Borrador {draft_id} borrado.")
        else:
            result = drafts.send(userId="me", body={"id": draft_id}).execute()
        if not result.get("id"):
            return ToolResult(False, error="Gmail no confirmó un ID de resultado.")
        return ToolResult(True, output={"accion": action, "id": result["id"], "message": result.get("message", {})})


class GmailMailboxTool(Tool, GoogleServiceMixin):
    name = "organizar_correo"
    description = "Archiva, marca leído/no leído, destaca, mueve a papelera o restaura un correo de Gmail por ID. Borrar usa papelera; no elimina permanentemente."
    risk_level = RiskLevel.HIGH
    _api_name = "gmail"
    _api_version = "v1"
    _required_scopes = MANAGE_SCOPES
    input_schema = {"type": "object", "properties": {
        "id_correo": {"type": "string"}, "accion": {"type": "string", "enum": ["archivar", "leido", "no_leido", "destacar", "quitar_destacado", "papelera", "restaurar"]}}, "required": ["id_correo", "accion"]}

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._execute_sync, kwargs)
        except Exception as exc:
            from app.integrations.google_auth import GoogleAuthError
            return ToolResult(False, error=str(exc) if isinstance(exc, (ValueError, GoogleAuthError)) else f"Gmail falló ({type(exc).__name__}).")

    def _execute_sync(self, parameters: dict[str, Any]) -> ToolResult:
        actions = {"archivar": ([], ["INBOX"]), "leido": ([], ["UNREAD"]),
                   "no_leido": (["UNREAD"], []), "destacar": (["STARRED"], []),
                   "quitar_destacado": ([], ["STARRED"])}
        action, identifier = parameters["accion"], str(parameters["id_correo"]).strip()
        if action not in {*actions, "papelera", "restaurar"} or not identifier:
            raise ValueError("Acción o ID de correo inválido.")
        messages = self._get_service().users().messages()
        if action == "papelera":
            result = messages.trash(userId="me", id=identifier).execute()
        elif action == "restaurar":
            result = messages.untrash(userId="me", id=identifier).execute()
        else:
            add, remove = actions[action]
            result = messages.modify(userId="me", id=identifier, body={"addLabelIds": add, "removeLabelIds": remove}).execute()
        if not result.get("id"):
            return ToolResult(False, error="Gmail no confirmó la operación.")
        return ToolResult(True, output={"accion": action, "id": result["id"], "etiquetas": result.get("labelIds", [])})


class AuthorizeGmailTool(Tool, GoogleServiceMixin):
    name = "autorizar_gmail"
    description = "Abre el consentimiento OAuth oficial de Google para conectar Gmail y autorizar borradores/organización. Requiere credentials.json de una aplicación Desktop. Conserva el token anterior hasta completar el consentimiento."
    risk_level = RiskLevel.HIGH
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            await asyncio.to_thread(load_credentials, self._credentials_path, self._token_path,
                                    scopes=list(MANAGE_SCOPES), reauthorize=True)
            return ToolResult(True, output="Gmail autorizado. Usa buscar_correo para verificar la cuenta y consultar mensajes.")
        except Exception as exc:
            from app.integrations.google_auth import GoogleAuthError
            return ToolResult(False, error=str(exc) if isinstance(exc, GoogleAuthError) else f"No se completó OAuth ({type(exc).__name__}).")

"""Tools de WhatsApp real para JARVIS (Etapa 3 — Second Brain 5.0).

Mismo criterio que Gmail/Calendar: se registran siempre, pero la
disponibilidad real del bridge se resuelve en cada `execute()` — si falta
node, `whatsapp/bridge.js` o `npm install`, la tool informa exactamente qué
falta en vez de fingir. Enviar mensajes a un contacto real es HIGH
(siempre pide confirmación explícita con destinatario y texto); leer estado
y mensajes entrantes son SAFE.
"""
from __future__ import annotations

from typing import Any
import asyncio
import base64
import mimetypes
import uuid
from pathlib import Path

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.whatsapp.client import WhatsAppBridgeError
from app.whatsapp.service import WhatsAppBridgeService
from app.security.file_policy import FileAccessPolicy
from app.security.secrets import SecretScanner


def _not_running_message(result: Any) -> str:
    return f"No se pudo preparar WhatsApp: {result.message}"


class WhatsAppStatusTool(Tool):
    """Consulta el estado del puente de WhatsApp (corriendo, vinculado, QR)."""

    name = "estado_whatsapp"
    description = (
        "Muestra el estado de WhatsApp: si el bridge de Node está corriendo, "
        "si la sesión está vinculada con un teléfono y con qué número, o si "
        "falta escanear el QR todavía."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, service: WhatsAppBridgeService) -> None:
        self._service = service

    async def execute(self, **kwargs: Any) -> ToolResult:
        del kwargs
        if not self._service.bridge_available():
            return ToolResult(
                success=False,
                error="WHATSAPP_BRIDGE_NOT_AVAILABLE: falta `whatsapp/bridge.js` o node "
                "(ejecutá `npm install` dentro de `whatsapp/`).",
            )
        result = await self._service.ensure_running()
        if not result.success:
            return ToolResult(success=False, error=result.message)
        status = await self._service.status()
        stage = status.get("stage", "?")
        phone_number = status.get("phone")
        if stage == "connected":
            extra = f"vinculado con {phone_number}" if phone_number else "vinculado (sin número visible)"
            return ToolResult(success=True, output=f"WhatsApp: conectado — {extra}.")
        if stage == "waiting_for_scan":
            return ToolResult(
                success=True,
                output="WhatsApp: bridge corriendo pero aún sin vincular — pedí el código QR "
                "con la tool de vincular WhatsApp y escanealo con el teléfono.",
            )
        return ToolResult(success=True, output=f"WhatsApp: estado actual del bridge: {stage!s}.")


class WhatsAppQrTool(Tool):
    """Expone el QR para vincular la sesión de WhatsApp con el teléfono."""

    name = "vincular_whatsapp"
    description = (
        "Arranca el bridge si hace falta y muestra el código QR para vincular "
        "la sesión de WhatsApp Web con el teléfono. Se escanea una sola vez; "
        "después JARVIS queda conectado."
    )
    # MEDIUM: arranca un proceso (node) y cambia un estado persistente (la
    # sesión del teléfono se asocia a este WhatsApp Web). Pide confirmación.
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, service: WhatsAppBridgeService, workspace: Path | None = None,
                 policy: FileAccessPolicy | None = None) -> None:
        self._service = service
        self._workspace = workspace or Path.cwd()
        self._policy = policy or FileAccessPolicy((self._workspace,))

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        del parameters
        return "Operación: abrir el QR de WhatsApp Web para vincular esta sesión con el teléfono."

    async def execute(self, **kwargs: Any) -> ToolResult:
        del kwargs
        result = await self._service.ensure_running()
        if not result.success:
            return ToolResult(success=False, error=result.message)
        data = await self._service.qr()
        stage = data.get("stage", "?")
        qr = data.get("qr")
        if stage == "connected":
            phone_number = (await self._service.status()).get("phone")
            extra = f" — {phone_number}" if phone_number else ""
            return ToolResult(success=True, output=f"WhatsApp ya está vinculado{extra}: no hace falta escanear el QR.")
        if not qr:
            return ToolResult(
                success=False,
                error=f"El bridge todavía no generó el QR (estado: {stage}). " "Intentá de nuevo en unos segundos.",
            )
        try:
            destination = self._policy.resolve(str(self._workspace / "imagenes" / f"whatsapp-qr-{uuid.uuid4().hex}.png"))
            def save_qr() -> None:
                import qrcode
                destination.parent.mkdir(parents=True, exist_ok=True)
                qrcode.make(qr).save(destination)
            await asyncio.to_thread(save_qr)
        except (ImportError, OSError, ValueError) as exc:
            return ToolResult(False, error=f"No se pudo generar el QR local ({type(exc).__name__}). Instala qrcode; el QR no se envió a terceros.")
        return ToolResult(
            success=True,
            output=(
                "Escaneá este QR con WhatsApp → Dispositivos vinculados → Vincular un dispositivo:\n"
                f"Imagen local: {destination}\n"
                "El QR se generó localmente, sin servicios externos. Avisame cuando lo hayas escaneado "
                "y verifico la conexión con 'estado_whatsapp'."
            ),
        )


class WhatsAppSendMessageTool(Tool):
    """Envía un mensaje de texto real por WhatsApp."""

    name = "enviar_mensaje_whatsapp"
    description = (
        "Envía un mensaje de texto real por WhatsApp al destinatario indicado "
        "(número con código de país, o contacto con @). El bridge debe estar "
        "corriendo y vinculado."
    )
    # HIGH: mensaje real hacia afuera, sin vuelta atrás — mismo criterio que
    # enviar_correo.
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "destinatario": {
                "type": "string",
                "description": "Número internacional, ej. '573001234567', o JID observado en consultar_mensajes_whatsapp.",
            },
            "texto": {"type": "string", "description": "Texto del mensaje a enviar."},
        },
        "required": ["destinatario", "texto"],
    }

    def __init__(self, service: WhatsAppBridgeService) -> None:
        self._service = service

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Destinatario: {parameters.get('destinatario', '')}\n"
            f"Texto: {parameters.get('texto', '')}\n"
            "Operación: ENVIAR MENSAJE DE WHATSAPP REAL"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        destinatario = kwargs.get("destinatario", "")
        texto = kwargs.get("texto", "")
        if not destinatario.strip() or not texto.strip():
            return ToolResult(success=False, error="Faltan 'destinatario' o 'texto'.")
        result = await self._service.ensure_running()
        if not result.success:
            return ToolResult(success=False, error=_not_running_message(result))
        try:
            data = await self._service.send(destinatario, texto)
        except WhatsAppBridgeError as exc:
            return ToolResult(success=False, error=str(exc))
        message_id = data.get("id", "")
        if not message_id:
            return ToolResult(False, error="WhatsApp no confirmó un ID de envío.")
        return ToolResult(
            success=True,
            output=f"Mensaje enviado a {destinatario} (id={message_id}).",
        )


class WhatsAppMessagesTool(Tool):
    """Lee los mensajes entrantes recientes desde el bridge."""

    name = "consultar_mensajes_whatsapp"
    description = (
        "Muestra los mensajes de WhatsApp entrantes recientes (buffer del "
        "bridge). Con 'limite' se acota cuántos devolver."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "limite": {"type": "integer", "description": "Máximo de mensajes a mostrar (default 10)."},
            "contacto": {"type": "string", "description": "JID exacto del chat (opcional)."},
            "texto": {"type": "string", "description": "Filtro de texto en el buffer observado."},
        },
    }

    def __init__(self, service: WhatsAppBridgeService) -> None:
        self._service = service

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            limite = int(kwargs.get("limite") or 10)
            if not 1 <= limite <= 200:
                raise ValueError
        except (TypeError, ValueError):
            return ToolResult(False, error="Limite debe estar entre 1 y 200.")
        result = await self._service.ensure_running()
        if not result.success:
            return ToolResult(success=False, error=result.message)
        try:
            data = await self._service.messages()
        except WhatsAppBridgeError as exc:
            return ToolResult(success=False, error=str(exc))
        mensajes = data.get("messages", [])
        if kwargs.get("contacto"):
            mensajes = [m for m in mensajes if m.get("from") == kwargs["contacto"]]
        if kwargs.get("texto"):
            mensajes = [m for m in mensajes if str(kwargs["texto"]).casefold() in str(m.get("text", "")).casefold()]
        mensajes = mensajes[-limite:]
        mensajes = [m for m in mensajes if not SecretScanner().contains_secret(str(m))]
        if not mensajes:
            return ToolResult(success=True, output="Sin mensajes entrantes recientes.")
        lineas = ["=== Mensajes de WhatsApp recientes ==="]
        for msg in mensajes:
            direccion = "→" if msg.get("fromMe") else "←"
            lineas.append(f"[{msg.get('id', '?')}] {direccion} {msg.get('from', '?')}: {msg.get('text', '')}")
        return ToolResult(success=True, output="\n".join(lineas))


class WhatsAppMessageActionTool(Tool):
    name = "gestionar_mensaje_whatsapp"
    description = "Edita o solicita eliminar un mensaje PROPIO conocido por ID y chat, o marca leído uno recibido. Requiere sesión vinculada; WhatsApp puede rechazar por plazo/permisos. No opera mensajes ajenos ni inventa historial."
    risk_level = RiskLevel.HIGH
    input_schema = {"type": "object", "properties": {
        "accion": {"type": "string", "enum": ["editar", "borrar", "leido"]},
        "destinatario": {"type": "string"}, "id_mensaje": {"type": "string"}, "texto": {"type": "string"}},
        "required": ["accion", "destinatario", "id_mensaje"]}

    def __init__(self, service: WhatsAppBridgeService) -> None:
        self.service = service

    async def execute(self, **kwargs: Any) -> ToolResult:
        actions = {"editar": "edit", "borrar": "delete", "leido": "read"}
        action = actions.get(kwargs.get("accion"))
        if not action or not kwargs.get("destinatario") or not kwargs.get("id_mensaje") or (action == "edit" and not str(kwargs.get("texto", "")).strip()):
            return ToolResult(False, error="Acción o parámetros de mensaje inválidos.")
        start = await self.service.ensure_running()
        if not start.success:
            return ToolResult(False, error=start.message)
        try:
            result = await self.service.message_action(kwargs["destinatario"], kwargs["id_mensaje"], action, kwargs.get("texto", ""))
            if not result.get("id"):
                return ToolResult(False, error="WhatsApp no confirmó la operación.")
            return ToolResult(True, output=result)
        except WhatsAppBridgeError as exc:
            return ToolResult(False, error=str(exc))


class WhatsAppSendFileTool(Tool):
    name = "enviar_archivo_whatsapp"
    description = "Envía por WhatsApp un archivo local permitido de hasta 18 MB como documento, con destinatario y texto explícitos. Requiere confirmación y sesión vinculada."
    risk_level = RiskLevel.HIGH
    input_schema = {"type": "object", "properties": {
        "destinatario": {"type": "string"}, "ruta": {"type": "string"}, "texto": {"type": "string"}}, "required": ["destinatario", "ruta"]}

    def __init__(self, service: WhatsAppBridgeService, policy: FileAccessPolicy) -> None:
        self.service, self.policy = service, policy

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            path = self.policy.resolve(str(kwargs["ruta"]))
            if not path.is_file() or not 0 < path.stat().st_size <= 18 * 1024 * 1024:
                raise ValueError("Archivo inexistente, vacío o superior a 18 MB.")
            if not str(kwargs.get("destinatario", "")).strip():
                raise ValueError("Falta destinatario.")
            data = base64.b64encode(await asyncio.to_thread(path.read_bytes)).decode("ascii")
            start = await self.service.ensure_running()
            if not start.success:
                return ToolResult(False, error=start.message)
            result = await self.service.send_file(kwargs["destinatario"], data, path.name,
                            mimetypes.guess_type(path.name)[0] or "application/octet-stream", kwargs.get("texto", ""))
            if not result.get("id"):
                return ToolResult(False, error="WhatsApp no confirmó un ID de envío.")
            return ToolResult(True, output=f"Archivo enviado: {path.name}; id={result['id']}.")
        except (ValueError, OSError, WhatsAppBridgeError) as exc:
            return ToolResult(False, error=str(exc))


def build_whatsapp_tools(service: WhatsAppBridgeService, policy: FileAccessPolicy | None = None,
                         workspace: Path | None = None) -> tuple[Tool, ...]:
    """Construye las tools de WhatsApp para un service dado (mismo patrón
    que `build_knowledge_tools`/`_google_tools`)."""
    return (
        WhatsAppStatusTool(service),
        WhatsAppQrTool(service, workspace, policy),
        WhatsAppSendMessageTool(service),
        WhatsAppMessagesTool(service),
        WhatsAppMessageActionTool(service),
        WhatsAppSendFileTool(service, policy or FileAccessPolicy((workspace or Path.cwd(),))),
    )

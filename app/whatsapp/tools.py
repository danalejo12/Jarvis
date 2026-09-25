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
from urllib.parse import quote

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.whatsapp.client import WhatsAppBridgeError
from app.whatsapp.service import WhatsAppBridgeService

_QR_RENDER_URL = "https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={qr}"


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

    def __init__(self, service: WhatsAppBridgeService) -> None:
        self._service = service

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
        return ToolResult(
            success=True,
            output=(
                "Escaneá este QR con WhatsApp → Dispositivos vinculados → Vincular un dispositivo:\n"
                f"🔗 {_QR_RENDER_URL.format(qr=quote(qr))}\n"
                "También podés usar el QR crudo. Avisame cuando lo hayas escaneado "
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
                "description": "Número con código de país, ej. '5491122334455', o 'alias@s.whatsapp.net'.",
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
        },
    }

    def __init__(self, service: WhatsAppBridgeService) -> None:
        self._service = service

    async def execute(self, **kwargs: Any) -> ToolResult:
        limite = int(kwargs.get("limite") or 10)
        result = await self._service.ensure_running()
        if not result.success:
            return ToolResult(success=False, error=result.message)
        try:
            data = await self._service.messages()
        except WhatsAppBridgeError as exc:
            return ToolResult(success=False, error=str(exc))
        mensajes = data.get("messages", [])[-limite:]
        if not mensajes:
            return ToolResult(success=True, output="Sin mensajes entrantes recientes.")
        lineas = ["=== Mensajes de WhatsApp recientes ==="]
        for msg in mensajes:
            direccion = "→" if msg.get("fromMe") else "←"
            lineas.append(f"{direccion} {msg.get('from', '?')}: {msg.get('text', '')}")
        return ToolResult(success=True, output="\n".join(lineas))


def build_whatsapp_tools(service: WhatsAppBridgeService) -> tuple[Tool, ...]:
    """Construye las tools de WhatsApp para un service dado (mismo patrón
    que `build_knowledge_tools`/`_google_tools`)."""
    return (
        WhatsAppStatusTool(service),
        WhatsAppQrTool(service),
        WhatsAppSendMessageTool(service),
        WhatsAppMessagesTool(service),
    )
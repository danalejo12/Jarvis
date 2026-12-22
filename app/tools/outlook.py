from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.integrations.outlook import OutlookClient, OutlookError
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.secrets import SecretScanner


class OutlookLinkTool(Tool):
    name = "vincular_outlook"
    description = "Inicia el consentimiento oficial de Microsoft para conectar Outlook/Hotmail. Devuelve URL y código; luego usa comprobar_outlook. Requiere OUTLOOK_CLIENT_ID."
    risk_level = RiskLevel.HIGH
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, client: OutlookClient) -> None:
        self.client = client

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return ToolResult(True, output=await self.client.begin_login())
        except (OutlookError, OSError, ValueError) as exc:
            return ToolResult(False, error=str(exc))


class OutlookCheckTool(OutlookLinkTool):
    name = "comprobar_outlook"
    description = "Comprueba el consentimiento de Microsoft y muestra la identidad de la cuenta vinculada. No lee el buzón."
    risk_level = RiskLevel.SAFE

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return ToolResult(True, output=await self.client.finish_login())
        except (OutlookError, OSError, ValueError) as exc:
            return ToolResult(False, error=str(exc))


class OutlookMailTool(OutlookLinkTool):
    name = "gestionar_correo_outlook"
    description = "Opera la cuenta Outlook/Hotmail vinculada: buscar, leer, crear/actualizar/borrar borrador, enviar borrador, archivar, papelera, restaurar y marcar leído/no leído. No puede reescribir correos enviados. IDs solo de Microsoft Graph."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {
        "accion": {"type": "string", "enum": ["buscar", "leer", "crear_borrador", "actualizar_borrador", "borrar_borrador", "enviar_borrador", "archivar", "papelera", "restaurar", "leido", "no_leido"]},
        "id_correo": {"type": "string"}, "consulta": {"type": "string"},
        "para": {"type": "array", "items": {"type": "string"}},
        "asunto": {"type": "string"}, "cuerpo": {"type": "string"},
        "limite": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["accion"]}

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        return RiskLevel.SAFE if parameters.get("accion") in {"buscar", "leer"} else RiskLevel.HIGH

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            action = kwargs["accion"]
            if action not in self.input_schema["properties"]["accion"]["enum"]:
                raise ValueError("Acción de Outlook inválida.")
            identifier = str(kwargs.get("id_correo", "")).strip()
            if action not in {"buscar", "crear_borrador"} and not identifier:
                raise ValueError("Falta id_correo.")
            path = "/me/messages/" + quote(identifier, safe="")
            if action == "buscar":
                limit = int(kwargs.get("limite", 20))
                if not 1 <= limit <= 100:
                    raise ValueError("Límite fuera de 1 a 100.")
                query = {"$top": str(limit), "$select": "id,subject,from,receivedDateTime,isRead,isDraft,bodyPreview"}
                if kwargs.get("consulta"):
                    # Graph search is a literal query string, never an arbitrary URL.
                    query["$search"] = '"' + str(kwargs["consulta"]).replace('"', '').replace('\\', '')[:1000] + '"'
                output = await self.client.request("GET", "/me/messages", query=query)
            elif action == "leer":
                output = await self.client.request("GET", path)
            elif action in {"crear_borrador", "actualizar_borrador"}:
                if not all(key in kwargs for key in ("para", "asunto", "cuerpo")):
                    raise ValueError("Crear/actualizar requiere para (lista), asunto y cuerpo completos.")
                recipients = kwargs["para"]
                if not isinstance(recipients, list) or not 1 <= len(recipients) <= 50:
                    raise ValueError("Para debe contener entre 1 y 50 direcciones.")
                if any("@" not in str(p) or "\n" in str(p) or "\r" in str(p) for p in recipients):
                    raise ValueError("Destinatario inválido.")
                body = {"subject": str(kwargs["asunto"]), "body": {"contentType": "Text", "content": str(kwargs["cuerpo"])},
                        "toRecipients": [{"emailAddress": {"address": p}} for p in recipients]}
                if action == "actualizar_borrador":
                    await self._require_draft(path)
                output = await self.client.request("POST" if action == "crear_borrador" else "PATCH",
                                                   "/me/messages" if action == "crear_borrador" else path, body=body)
            elif action in {"borrar_borrador", "enviar_borrador"}:
                await self._require_draft(path)
                if action == "borrar_borrador":
                    await self.client.request("DELETE", path)
                    output = {"accion": action, "id": identifier}
                else:
                    await self.client.request("POST", path + "/send")
                    output = {"accion": action, "id": identifier, "estado": "Aceptado por Microsoft para envío; no confirma entrega."}
            elif action in {"archivar", "papelera", "restaurar"}:
                folder = {"archivar": "archive", "papelera": "deleteditems", "restaurar": "inbox"}[action]
                output = await self.client.request("POST", path + "/move", body={"destinationId": folder})
            else:
                output = await self.client.request("PATCH", path, body={"isRead": action == "leido"})
            if SecretScanner().contains_secret(str(output)):
                return ToolResult(False, error="El correo contiene secretos y no se enviará al modelo.")
            return ToolResult(True, output=output)
        except (OutlookError, ValueError, OSError) as exc:
            return ToolResult(False, error=str(exc))

    async def _require_draft(self, path: str) -> None:
        message = await self.client.request("GET", path, query={"$select": "isDraft"})
        if message.get("isDraft") is not True:
            raise ValueError("La operación requiere un borrador; no se modificará un correo enviado o recibido.")


def build_outlook_tools(client: OutlookClient) -> tuple[Tool, ...]:
    return OutlookLinkTool(client), OutlookCheckTool(client), OutlookMailTool(client)

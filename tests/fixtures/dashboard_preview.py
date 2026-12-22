"""Local UI fixture; no model, account, microphone or automation calls.

Run with .venv/Scripts/python.exe tests/fixtures/dashboard_preview.py.
The provider label explicitly identifies this as a preview, not the real chat.
"""
from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.application.controller import ApplicationController
from app.application.events import EventBus
from app.core.config import load_settings
from app.interfaces.tool import RiskLevel
from app.memory.brain import ObsidianBrain
from app.memory.vault import ObsidianVault
from app.server.app import WebServer
from app.server.hub import BrowserConfirmationProvider, WebHub
from app.tools.integrations import IntegrationStatusTool


class PreviewCore:
    tools = {}

    def __init__(self, confirmation):
        self.confirmation = confirmation

    def new_chat(self):
        pass

    async def think(self, text, images=None):
        if "confirmación" in text.lower():
            approved = await self.confirmation.confirm_tool(
                tool_name="borrador_de_prueba", description="Preparar un borrador de prueba",
                risk_level=RiskLevel.HIGH, risk_label="RIESGO ALTO",
                details="Vista de prueba. No se leerá ni modificará ningún buzón.",
                parameters={"asunto": "Prueba de interfaz", "destino": "Borrador local simulado"},
            )
            return "Prueba de confirmación " + ("autorizada." if approved else "cancelada.")
        if "larga" in text.lower():
            await asyncio.sleep(30)
        else:
            await asyncio.sleep(0.3)
        return (
            "## Tu espacio está preparado\n\n"
            "Esta es una **vista de prueba local**, sin llamadas a modelos ni cuentas.\n\n"
            "- Conversación con formato legible.\n- Archivos que revisas antes de enviar.\n"
            "- Conexiones y actividad accesibles desde el móvil.\n\n"
            "| Elemento | Estado |\n| --- | --- |\n| Documento | Listo para revisar |\n"
            "| Memoria | Consulta local |\n\n"
            "```python\nprint('Hola, JARVIS')\n```\n\n"
            "Texto de prueba sin ejecutar: <img src=x onerror=alert(1)>\n\n"
            "[Enlace seguro](https://example.com) · [Enlace bloqueado](javascript:alert)"
        )

    async def think_with_image(self, text, image):
        return await self.think(text)


class PreviewVoice:
    async def synthesize(self, text):
        raise RuntimeError("Voz desactivada en la vista de prueba")

    async def transcribe_bytes(self, data):
        return "Transcripción de prueba local"


async def main():
    settings = replace(load_settings(), server_host="127.0.0.1", server_port=8766)
    bus, hub = EventBus(), WebHub()
    confirmation = BrowserConfirmationProvider(hub)
    core = PreviewCore(confirmation)
    controller = ApplicationController(core, event_bus=bus, confirmation=confirmation)
    brain = ObsidianBrain(ObsidianVault(settings.obsidian_vault_path))
    status = IntegrationStatusTool(settings.workspace_path, brain, settings.google_credentials_path, settings.google_token_path)
    server = WebServer(
        settings=settings, controller=controller, hub=hub, voice=PreviewVoice(), event_bus=bus,
        hello_config={"provider": "Vista de prueba", "model": "Sin llamadas externas", "tools": 10, "costMode": "local"},
        provider_status=lambda: [], capabilities=lambda: {"hands": status.snapshot(), "cameraEnabled": False},
    )
    await server.start()
    print("Vista de prueba local: http://127.0.0.1:8766", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await server.stop()


if __name__ == "__main__":
    asyncio.run(main())

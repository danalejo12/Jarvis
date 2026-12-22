"""Offline readiness checks: configuration never masquerades as a connection."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.brain import ObsidianBrain
from app.tools.image_edit import image_ai_configured


class IntegrationStatusTool(Tool):
    name = "diagnosticar_integraciones"
    description = "Comprueba localmente qué falta para Gmail, Hotmail/Outlook, WhatsApp, documentos, fotos y Obsidian. No inicia conexiones ni lee mensajes. Configurado no significa autenticado/verificado."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, workspace: Path, brain: ObsidianBrain,
                 credentials: Path, google_token: Path) -> None:
        self.workspace, self.brain = workspace, brain
        self.credentials, self.google_token = credentials, google_token

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(True, output=self.snapshot())

    def snapshot(self) -> dict[str, Any]:
        bridge_dir = Path(__file__).resolve().parents[2] / "whatsapp"
        image_ai = image_ai_configured()
        token_scopes: list[str] = []
        if self.google_token.is_file():
            try:
                stored_scopes = json.loads(self.google_token.read_text("utf-8")).get("scopes", [])
                token_scopes = stored_scopes if isinstance(stored_scopes, list) else []
            except (OSError, ValueError, AttributeError):
                pass
        return {
            "gmail": {"oauth_cliente_presente": self.credentials.is_file(),
                      "token_presente": self.google_token.is_file(),
                      "permiso_gestion_presente": "https://www.googleapis.com/auth/gmail.modify" in token_scopes,
                      "conexion": "sin verificar", "vincular": "autorizar_gmail"},
            "outlook": {"cliente_configurado": bool(os.getenv("OUTLOOK_CLIENT_ID")),
                        "token_presente": (self.workspace / "data" / ".credentials" / "outlook_token.json").is_file(),
                        "conexion": "sin verificar", "vincular": "vincular_outlook"},
            "whatsapp": {"node_disponible": bool(shutil.which("node")),
                         "dependencias_instaladas": (bridge_dir / "node_modules" / "@whiskeysockets" / "baileys").is_dir(),
                         "sesion_guardada": (bridge_dir / "auth" / "creds.json").is_file(),
                         "conexion": "sin verificar", "vincular": "vincular_whatsapp"},
            "documentos": {p: importlib.util.find_spec(p) is not None for p in ("docx", "openpyxl", "fpdf", "pypdf")},
            "fotos": {"local": True, "ia_clave_configurada": image_ai,
                      "ia_modelo": os.getenv("IMAGE_EDIT_MODEL", "gpt-image-2.5-sunburst") if image_ai else None,
                      "ia_acceso": "sin verificar" if image_ai else "no disponible", "ia_calidad_default": "high"},
            "cerebro": {"vault": str(self.brain.root), "panel": str(self.brain.dashboard_path),
                       "obsidian_uri": self.brain.uri,
                       "vault_registrado": self.brain.registered_in_obsidian(),
                       "abrir": "abrir_cerebro"},
        }

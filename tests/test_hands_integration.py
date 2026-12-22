from __future__ import annotations

import json
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from app.application.events import Event
from app.core.config import load_settings
from app.interfaces.llm_provider import LLMProvider, LLMResponse
from app.memory.brain import ObsidianBrain
from app.memory.vault import ObsidianVault
from app.security.file_policy import FileAccessPolicy
from app.tools.integrations import IntegrationStatusTool
from app.tools.registry import build_tool_registry
from app.whatsapp.client import WhatsAppBridgeError
from app.whatsapp.tools import WhatsAppMessageActionTool, WhatsAppSendFileTool
from tests.test_server_app import build_server


def test_all_hands_are_registered(tmp_path):
    registry = build_tool_registry(ObsidianVault(tmp_path / "vault"), workspace_path=tmp_path,
                                  whatsapp=SimpleNamespace())
    assert {"guardar_nota", "borrar_nota", "estado_cerebro", "abrir_cerebro", "diagnosticar_integraciones",
            "autorizar_gmail", "gestionar_borrador_correo", "organizar_correo", "gestionar_correo_outlook",
            "vincular_outlook", "leer_documento", "editar_documento", "editar_imagen",
            "gestionar_mensaje_whatsapp", "enviar_archivo_whatsapp"}.issubset(registry)


async def test_diagnostics_does_not_claim_unconfigured_connections(tmp_path, monkeypatch):
    monkeypatch.delenv("OUTLOOK_CLIENT_ID", raising=False)
    tool = IntegrationStatusTool(tmp_path, ObsidianBrain(ObsidianVault(tmp_path / "vault")),
                                tmp_path / "credentials.json", tmp_path / "token.json")
    result = await tool.execute()
    assert result.success
    assert not result.output["gmail"]["oauth_cliente_presente"]
    assert not result.output["outlook"]["cliente_configurado"]
    assert all(result.output[account]["conexion"] == "sin verificar" for account in ("gmail", "outlook", "whatsapp"))


class Reader(LLMProvider):
    def __init__(self): self.calls = []
    async def generate(self, messages, tools=None):
        self.calls.append(messages)
        return LLMResponse(content="Leído con memoria real.")


async def test_real_main_core_uses_vault_and_refreshes_personal_context(tmp_path, monkeypatch):
    import main
    provider = Reader()
    monkeypatch.setattr(main, "_build_model_router", lambda *args, **kwargs: provider)
    settings = replace(load_settings(), workspace_path=tmp_path, obsidian_vault_path=tmp_path / "vault",
                       database_path=tmp_path / "db.sqlite", full_disk_access=False,
                       documents_allowed_paths=(), memory_semantic_enabled=False,
                       mcp_config_path=tmp_path / "missing.json")
    vault = ObsidianVault(settings.obsidian_vault_path)
    vault.save_note("Usuario", "Perfil", "Mi color favorito es azul")
    core = main._build_jarvis_core(settings, vault)
    assert await core.think("¿Cuál es mi color favorito?") == "Leído con memoria real."
    assert "azul" in provider.calls[-1][0].content
    core.new_chat()
    vault.save_note("Usuario", "Perfil", "Mi color favorito es verde")
    await core.think("¿Cuál es mi color favorito?")
    assert "verde" in provider.calls[-1][0].content
    assert "azul" not in provider.calls[-1][0].content
    assert (settings.obsidian_vault_path / "Sistema" / "Cerebro" / "Inicio.md").is_file()
    await core.close()


@pytest.mark.parametrize("relative", ["data/google_token.json", "data/.credentials/outlook_token.json", "whatsapp/auth/creds.json"])
def test_file_tools_cannot_read_integration_tokens(tmp_path, relative):
    with pytest.raises(PermissionError):
        FileAccessPolicy((tmp_path,)).resolve(str(tmp_path / relative))


def test_custom_google_token_path_is_protected(tmp_path):
    token = tmp_path / "unusual-cache.json"
    registry = build_tool_registry(ObsidianVault(tmp_path / "vault"), workspace_path=tmp_path,
                                  file_policy=FileAccessPolicy((tmp_path,)), google_token_path=token)
    with pytest.raises(PermissionError):
        registry["leer_archivo"]._policy.resolve(str(token))


async def test_whatsapp_send_file_sends_only_approved_bytes(tmp_path):
    service = AsyncMock()
    service.ensure_running.return_value = SimpleNamespace(success=True)
    service.send_file.return_value = {"id": "sent"}
    path = tmp_path / "report.txt"
    path.write_bytes(b"Report")
    tool = WhatsAppSendFileTool(service, FileAccessPolicy((tmp_path,)))
    assert (await tool.execute(destinatario="573001234567", ruta=str(path), texto="Report")).success
    import base64
    assert base64.b64decode(service.send_file.call_args.args[1]) == b"Report"
    assert service.send_file.call_args.args[2] == "report.txt"


async def test_whatsapp_provider_failure_is_not_reported_as_success():
    service = AsyncMock()
    service.ensure_running.return_value = SimpleNamespace(success=True)
    service.message_action.side_effect = WhatsAppBridgeError("Expired edit window")
    result = await WhatsAppMessageActionTool(service).execute(accion="editar", destinatario="573001234567", id_mensaje="known", texto="New")
    assert not result.success and "Expired" in result.error


async def test_generated_artifact_download_uses_id_not_arbitrary_path(tmp_path):
    server = build_server(settings=SimpleNamespace(server_host="127.0.0.1", server_port=0, workspace_path=tmp_path))
    path = tmp_path / "Report with spaces.pdf"
    path.write_bytes(b"%PDF-example")
    server._on_event(Event("tool.started", {"tool": "generar_documento"}))
    server._on_event(Event("tool.finished", {"tool": "generar_documento", "success": True, "result": f"Documento generado en '{path}'"}))
    assert len(server._artifacts) == 1
    identifier = next(iter(server._artifacts))
    async with TestClient(TestServer(server.app)) as client:
        response = await client.get("/api/artifacts/" + identifier)
        assert response.status == 200
        assert await response.read() == b"%PDF-example"
        assert response.headers["Content-Disposition"].startswith("attachment;")
        assert (await client.get("/api/artifacts/unknown")).status == 404
        assert (await client.get("/api/artifacts/" + identifier, headers={"Origin": "https://external.invalid"})).status == 403
        path.write_bytes(b"Changed")
        assert (await client.get("/api/artifacts/" + identifier)).status == 409


def test_incoming_email_cannot_publish_local_file_as_artifact(tmp_path):
    server = build_server(settings=SimpleNamespace(server_host="127.0.0.1", server_port=0, workspace_path=tmp_path))
    path = tmp_path / "private.txt"
    path.write_text("Private")
    server._on_event(Event("tool.finished", {"tool": "leer_correo", "success": True, "result": str(path)}))
    assert not server._artifacts

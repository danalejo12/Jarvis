"""Stale remote credentials cannot bypass a local-only runtime."""
from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from app.security.file_policy import FileAccessPolicy
from app.tools.image_edit import EditarImagenTool
from app.tools.integrations import IntegrationStatusTool


@pytest.fixture
def local_only(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_ALLOW_EXTERNAL_FALLBACK", "false")
    monkeypatch.setenv("OPENAI_API_KEY", "stale-test-key")


async def test_local_only_image_ai_never_constructs_remote_client(tmp_path, monkeypatch, local_only):
    source = tmp_path / "original.png"
    Image.new("RGB", (10, 10), "blue").save(source)
    remote = Mock(side_effect=AssertionError("Remote image client must not be created"))
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=remote))
    tool = EditarImagenTool(FileAccessPolicy((tmp_path,)), tmp_path)
    result = await tool.execute(ruta=str(source), operacion="ia", prompt="cambiar fondo")
    assert not result.success
    assert "local" in result.error.lower()
    remote.assert_not_called()
    assert not (tmp_path / "imagenes").exists()


async def test_local_image_resize_still_works(tmp_path, local_only):
    source = tmp_path / "original.png"
    Image.new("RGB", (10, 10), "blue").save(source)
    tool = EditarImagenTool(FileAccessPolicy((tmp_path,)), tmp_path)
    result = await tool.execute(ruta=str(source), operacion="redimensionar", ancho=5)
    assert result.success
    assert len(list((tmp_path / "imagenes").glob("*.png"))) == 1


def test_local_integrations_do_not_advertise_remote_images(tmp_path, local_only):
    brain = SimpleNamespace(root=tmp_path, dashboard_path=tmp_path / "panel.md", uri="obsidian://test", registered_in_obsidian=lambda: False)
    tool = IntegrationStatusTool(tmp_path, brain, tmp_path / "credentials.json", tmp_path / "token.json")
    photos = tool.snapshot()["fotos"]
    assert photos["local"] is True
    assert photos["ia_clave_configurada"] is False
    assert photos["ia_modelo"] is None
    assert photos["ia_acceso"] == "no disponible"

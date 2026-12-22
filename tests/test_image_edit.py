from __future__ import annotations

import base64
import io
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools.image_edit import EditarImagenTool


@pytest.fixture
def edit(tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (100, 60), "blue").save(source)
    return EditarImagenTool(FileAccessPolicy((tmp_path,)), tmp_path), source


@pytest.mark.parametrize("params,size", [({"operacion": "redimensionar", "ancho": 50}, (50, 30)), ({"operacion": "rotar", "grados": 90}, (60, 100)), ({"operacion": "recortar", "recorte": [0, 0, 40, 20]}, (40, 20)), ({"operacion": "ajustar", "brillo": 1.5}, (100, 60))])
async def test_local_edit_keeps_original(edit, tmp_path, params, size):
    tool, source = edit
    original = source.read_bytes()
    result = await tool.execute(ruta=str(source), **params)
    assert result.success and source.read_bytes() == original
    generated = list((tmp_path / "imagenes").glob("*.png"))
    assert len(generated) == 1
    with Image.open(generated[0]) as image:
        assert image.size == size


async def test_invalid_edit_does_not_write(edit, tmp_path):
    tool, source = edit
    for params in [{"operacion": "redimensionar", "ancho": -1}, {"operacion": "recortar", "recorte": [0, 0, 1000, 1000]}, {"operacion": "ajustar", "brillo": 50}]:
        assert not (await tool.execute(ruta=str(source), **params)).success
    assert not (tmp_path / "imagenes").exists()


async def test_ai_requires_configuration_and_high_risk(edit, monkeypatch):
    tool, source = edit
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert tool.risk_for({"operacion": "ia"}) is RiskLevel.HIGH
    assert "cargos" in tool.confirmation_details({"operacion": "ia"})
    result = await tool.execute(ruta=str(source), operacion="ia", prompt="change")
    assert not result.success and "OPENAI_API_KEY" in result.error


async def test_ai_edit_uses_actual_returned_image(edit, monkeypatch, tmp_path):
    tool, source = edit
    buffer = io.BytesIO()
    Image.new("RGB", (20, 30), "red").save(buffer, format="PNG")
    edit_api = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(buffer.getvalue()).decode())]))
    class Client:
        images = SimpleNamespace(edit=edit_api)
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=lambda **kw: Client()))
    result = await tool.execute(ruta=str(source), operacion="ia", prompt="red")
    assert result.success
    with Image.open(next((tmp_path / "imagenes").glob("*.png"))) as image:
        assert image.size == (20, 30)
    edit_api.assert_awaited_once()
    assert edit_api.call_args.kwargs["quality"] == "high"
    assert edit_api.call_args.kwargs["output_format"] == "png"


async def test_ai_high_fidelity_for_legacy_models_and_mask(edit, monkeypatch, tmp_path):
    tool, source = edit
    mask = tmp_path / "mask.png"
    Image.new("RGBA", (100, 60), (0, 0, 0, 0)).save(mask)
    buffer = io.BytesIO()
    Image.new("RGB", (100, 60), "green").save(buffer, format="PNG")
    edit_api = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(buffer.getvalue()).decode())]))
    class Client:
        images = SimpleNamespace(edit=edit_api)
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("IMAGE_EDIT_MODEL", "gpt-image-1.5")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=lambda **kw: Client()))
    assert (await tool.execute(ruta=str(source), operacion="ia", prompt="Retouch", mascara=str(mask), tamano="1536x1024")).success
    assert edit_api.call_args.kwargs["input_fidelity"] == "high"
    assert edit_api.call_args.kwargs["size"] == "1536x1024"
    assert edit_api.call_args.kwargs["mask"][0] == "mask.png"


async def test_advanced_adjustment_preserves_transparency_and_recipe(tmp_path):
    import json
    source = tmp_path / "source.png"
    Image.new("RGBA", (20, 10), (60, 120, 180, 100)).save(source)
    tool = EditarImagenTool(FileAccessPolicy((tmp_path,)), tmp_path)
    result = await tool.execute(ruta=str(source), operacion="ajustar", exposicion=0.5, saturacion=0.8, nitidez=1.3, temperatura=25)
    assert result.success
    with Image.open(next((tmp_path / "imagenes").glob("*.png"))) as edited:
        assert edited.getpixel((0, 0))[3] == 100
        assert edited.getpixel((0, 0))[:3] != (60, 120, 180)
    recipe = json.loads(next((tmp_path / "imagenes").glob("*.json")).read_text("utf-8"))
    assert recipe["parametros"]["exposicion"] == 0.5
    assert recipe["original_sha256"] != recipe["resultado_sha256"]


@pytest.mark.parametrize("parameters", [{"exposicion": 4}, {"saturacion": -1}, {"temperatura": 101}, {"nitidez": 4}, {"exposicion": float("nan")}])
async def test_advanced_adjustment_rejects_invalid_values(edit, tmp_path, parameters):
    tool, source = edit
    assert not (await tool.execute(ruta=str(source), operacion="ajustar", **parameters)).success
    assert not (tmp_path / "imagenes").exists()

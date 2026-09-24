from __future__ import annotations

import sys
import types

import pytest

from app.interfaces.tool import RiskLevel
from app.tools.vision import ReadTextTool
from app.vision.ocr import LocalOCR, OCRUnavailableError, TextLine

_BOX = [[0, 0], [10, 0], [10, 5], [0, 5]]


class _FakeOutput:
    def __init__(self, txts, scores, boxes) -> None:
        self.txts = txts
        self.scores = scores
        self.boxes = boxes


def _install_fake_rapidocr(monkeypatch, output: _FakeOutput) -> dict:
    stats = {"inits": 0, "images": []}

    class _FakeRapidOCR:
        def __init__(self) -> None:
            stats["inits"] += 1

        def __call__(self, image):
            stats["images"].append(image)
            return output

    fake = types.ModuleType("rapidocr")
    fake.RapidOCR = _FakeRapidOCR
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    return stats


async def test_read_returns_lines_above_min_score_and_reuses_the_engine(monkeypatch):
    stats = _install_fake_rapidocr(
        monkeypatch,
        _FakeOutput(txts=("Hola", "ruido", "  "), scores=(0.98, 0.2, 0.9), boxes=(_BOX, _BOX, _BOX)),
    )
    ocr = LocalOCR(min_score=0.5)

    primera = await ocr.read(b"img1")
    await ocr.read(b"img2")

    assert primera == [TextLine(text="Hola", score=0.98, box=((0, 0), (10, 0), (10, 5), (0, 5)))]
    assert stats["inits"] == 1
    assert stats["images"] == [b"img1", b"img2"]


async def test_read_returns_empty_list_when_no_text_detected(monkeypatch):
    _install_fake_rapidocr(monkeypatch, _FakeOutput(txts=None, scores=None, boxes=None))

    assert await LocalOCR().read(b"img") == []


async def test_read_says_how_to_install_rapidocr_when_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "rapidocr", None)

    with pytest.raises(OCRUnavailableError, match=r"pip install -e \"\.\[vision\]\""):
        await LocalOCR().read(b"img")


class _FakeScreen:
    async def capture_screen(self) -> bytes:
        return b"pantalla"


class _FakeCamera:
    async def capture_frame(self) -> bytes:
        return b"camara"


class _FakeOCR:
    def __init__(self, lines: list[TextLine] | None = None, error: Exception | None = None) -> None:
        self._lines = lines or []
        self._error = error
        self.images: list[bytes] = []

    async def read(self, image: bytes) -> list[TextLine]:
        self.images.append(image)
        if self._error is not None:
            raise self._error
        return self._lines


def _line(text: str) -> TextLine:
    return TextLine(text=text, score=0.99, box=())


async def test_read_text_tool_reads_the_screen_by_default():
    ocr = _FakeOCR([_line("Error 404"), _line("Not Found")])
    tool = ReadTextTool(screen_capture=_FakeScreen(), ocr=ocr)

    resultado = await tool.execute()

    assert resultado.success
    assert resultado.output == "Error 404\nNot Found"
    assert ocr.images == [b"pantalla"]
    assert tool.risk_for({}) == RiskLevel.MEDIUM


async def test_read_text_tool_reads_the_camera_with_high_risk():
    ocr = _FakeOCR([_line("Factura 123")])
    tool = ReadTextTool(screen_capture=_FakeScreen(), ocr=ocr, camera=_FakeCamera())

    resultado = await tool.execute(fuente="camara")

    assert resultado.output == "Factura 123"
    assert ocr.images == [b"camara"]
    assert tool.risk_for({"fuente": "camara"}) == RiskLevel.HIGH
    assert tool.input_schema["properties"]["fuente"]["enum"] == ["pantalla", "camara"]


async def test_read_text_tool_refuses_camera_when_disabled():
    tool = ReadTextTool(screen_capture=_FakeScreen(), ocr=_FakeOCR())

    resultado = await tool.execute(fuente="camara")

    assert not resultado.success
    assert "CAMERA_ENABLED=false" in resultado.error
    assert tool.input_schema["properties"]["fuente"]["enum"] == ["pantalla"]


async def test_read_text_tool_reports_when_no_text_found():
    tool = ReadTextTool(screen_capture=_FakeScreen(), ocr=_FakeOCR([]))

    resultado = await tool.execute()

    assert resultado.success
    assert "No se detectó texto" in resultado.output


async def test_read_text_tool_hides_secrets():
    tool = ReadTextTool(screen_capture=_FakeScreen(), ocr=_FakeOCR([_line("ghp_" + "a" * 36)]))

    resultado = await tool.execute()

    assert not resultado.success
    assert "sensible" in resultado.error


async def test_read_text_tool_reports_ocr_errors():
    tool = ReadTextTool(
        screen_capture=_FakeScreen(), ocr=_FakeOCR(error=OCRUnavailableError("Falta RapidOCR"))
    )

    resultado = await tool.execute()

    assert not resultado.success
    assert "Falta RapidOCR" in resultado.error

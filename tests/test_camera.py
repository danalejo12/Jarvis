from __future__ import annotations

import sys
import types

import pytest

from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message
from app.interfaces.tool import RiskLevel
from app.tools.vision import CameraAnalysisTool
from app.vision.camera import CameraCapture, CameraUnavailableError


class _FakeEncoded:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def tobytes(self) -> bytes:
        return self._data


class _FakeVideoCapture:
    def __init__(self, opened: bool, frame: object | None) -> None:
        self._opened = opened
        self._frame = frame
        self.reads = 0
        self.released = False

    def isOpened(self) -> bool:  # noqa: N802 — coincide con la API de OpenCV
        return self._opened

    def read(self):
        self.reads += 1
        return (self._frame is not None, self._frame)

    def release(self) -> None:
        self.released = True


def _install_fake_cv2(monkeypatch, capture: _FakeVideoCapture, encode_ok: bool = True) -> types.ModuleType:
    fake = types.ModuleType("cv2")
    fake.CAP_DSHOW = 700
    fake.CAP_ANY = 0
    fake.opened_with = None

    def video_capture(index, backend):
        fake.opened_with = (index, backend)
        return capture

    fake.VideoCapture = video_capture
    fake.imencode = lambda ext, frame: (encode_ok, _FakeEncoded(b"\x89PNG-camara"))
    monkeypatch.setitem(sys.modules, "cv2", fake)
    return fake


async def test_capture_frame_returns_png_and_releases_the_camera(monkeypatch):
    capture = _FakeVideoCapture(opened=True, frame=object())
    fake = _install_fake_cv2(monkeypatch, capture)

    resultado = await CameraCapture(device_index=1).capture_frame()

    assert resultado == b"\x89PNG-camara"
    assert fake.opened_with[0] == 1
    assert capture.reads == CameraCapture._WARMUP_FRAMES
    assert capture.released


async def test_capture_frame_fails_clearly_when_camera_cannot_open(monkeypatch):
    capture = _FakeVideoCapture(opened=False, frame=None)
    _install_fake_cv2(monkeypatch, capture)

    with pytest.raises(CameraUnavailableError, match="No se pudo abrir la cámara 0"):
        await CameraCapture().capture_frame()
    assert capture.released


async def test_capture_frame_falls_back_to_the_default_windows_backend(monkeypatch):
    first = _FakeVideoCapture(opened=False, frame=None)
    second = _FakeVideoCapture(opened=True, frame=object())
    fake = _install_fake_cv2(monkeypatch, first)
    attempts = []

    def video_capture(index, backend):
        attempts.append((index, backend))
        return first if backend == fake.CAP_DSHOW else second

    fake.VideoCapture = video_capture

    resultado = await CameraCapture().capture_frame()

    assert resultado == b"\x89PNG-camara"
    assert attempts == [(0, fake.CAP_DSHOW), (0, fake.CAP_ANY)]
    assert first.released and second.released


async def test_capture_frame_fails_when_camera_returns_no_image(monkeypatch):
    capture = _FakeVideoCapture(opened=True, frame=None)
    _install_fake_cv2(monkeypatch, capture)

    with pytest.raises(CameraUnavailableError, match="no entregó imagen"):
        await CameraCapture().capture_frame()
    assert capture.released


async def test_capture_frame_says_how_to_install_opencv_when_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "cv2", None)  # fuerza ImportError

    with pytest.raises(CameraUnavailableError, match=r"pip install -e \"\.\[vision\]\""):
        await CameraCapture().capture_frame()


class _FakeCamera:
    def __init__(self, image: bytes = b"foto", error: Exception | None = None) -> None:
        self._image = image
        self._error = error

    async def capture_frame(self) -> bytes:
        if self._error is not None:
            raise self._error
        return self._image


class _FakeVisionProvider(LLMProvider):
    def __init__(self, content: str) -> None:
        self._content = content
        self.received_messages: list[Message] = []

    async def generate(self, messages, tools=None) -> LLMResponse:
        self.received_messages = messages
        return LLMResponse(content=self._content)


def test_camera_tool_is_high_risk_and_mentions_the_camera_in_confirmation():
    tool = CameraAnalysisTool(camera=_FakeCamera(), vision_provider=_FakeVisionProvider(""))

    assert tool.name == "analizar_camara"
    assert tool.risk_level == RiskLevel.HIGH
    assert "cámara" in tool.confirmation_details({"pregunta": "qué tengo en la mano"})


async def test_camera_tool_sends_the_photo_to_the_vision_provider():
    provider = _FakeVisionProvider("Tienes una taza azul en la mano.")
    tool = CameraAnalysisTool(camera=_FakeCamera(image=b"png-foto"), vision_provider=provider)

    resultado = await tool.execute(pregunta="qué tengo en la mano")

    assert resultado.success
    assert resultado.output == "Tienes una taza azul en la mano."
    assert provider.received_messages[0].images == [b"png-foto"]


async def test_camera_tool_reports_capture_errors():
    tool = CameraAnalysisTool(
        camera=_FakeCamera(error=CameraUnavailableError("No se pudo abrir la cámara 0.")),
        vision_provider=_FakeVisionProvider(""),
    )

    resultado = await tool.execute(pregunta="mira")

    assert not resultado.success
    assert "No se pudo capturar la cámara" in resultado.error
    assert "No se pudo abrir la cámara 0" in resultado.error

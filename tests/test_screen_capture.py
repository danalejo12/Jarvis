from __future__ import annotations

from app.interfaces.vision_provider import VisionProvider
from app.vision import capture as capture_module
from app.vision.capture import ScreenCapture


def test_screen_capture_implements_the_vision_provider_interface():
    assert isinstance(ScreenCapture(), VisionProvider)


class _FakeImage:
    def __init__(self, saved_marker: bytes) -> None:
        self._saved_marker = saved_marker

    def save(self, buffer, format: str) -> None:  # noqa: A002 — coincide con la firma de PIL
        assert format == "PNG"
        buffer.write(self._saved_marker)


async def test_capture_screen_returns_png_bytes_from_image_grab(monkeypatch):
    fake_bytes = b"\x89PNG\r\n\x1a\nfalso"
    monkeypatch.setattr(capture_module.ImageGrab, "grab", lambda: _FakeImage(fake_bytes))

    resultado = await ScreenCapture().capture_screen()

    assert resultado == fake_bytes


async def test_capture_screen_propagates_errors_from_image_grab(monkeypatch):
    def _boom():
        raise RuntimeError("no se pudo acceder a la pantalla")

    monkeypatch.setattr(capture_module.ImageGrab, "grab", _boom)

    try:
        await ScreenCapture().capture_screen()
        assert False, "debía lanzar"
    except RuntimeError as exc:
        assert "no se pudo acceder" in str(exc)

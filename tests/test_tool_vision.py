from __future__ import annotations

from typing import Any

from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message
from app.security.secrets import SecretScanner
from app.tools.vision import ScreenAnalysisTool


class _FakeScreenCapture:
    def __init__(self, image: bytes | None = b"fake-png-bytes", error: Exception | None = None) -> None:
        self._image = image
        self._error = error
        self.calls = 0

    async def capture_screen(self) -> bytes:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._image


class _FakeVisionProvider(LLMProvider):
    def __init__(self, response: LLMResponse | None = None, error: Exception | None = None) -> None:
        self._response = response
        self._error = error
        self.received_messages: list[Message] = []

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        self.received_messages = messages
        if self._error is not None:
            raise self._error
        return self._response


async def test_execute_captures_and_analyzes_the_screen():
    capture = _FakeScreenCapture(image=b"png-real")
    provider = _FakeVisionProvider(response=LLMResponse(content="Veo un editor de código abierto."))
    tool = ScreenAnalysisTool(screen_capture=capture, vision_provider=provider)

    result = await tool.execute(pregunta="¿qué hay en pantalla?")

    assert result.success is True
    assert result.output == "Veo un editor de código abierto."
    assert capture.calls == 1
    assert provider.received_messages[0].images == [b"png-real"]
    assert provider.received_messages[0].content == "¿qué hay en pantalla?"


async def test_execute_reports_capture_failure():
    capture = _FakeScreenCapture(error=RuntimeError("sin acceso a la pantalla"))
    provider = _FakeVisionProvider(response=LLMResponse(content="no debería llegar"))
    tool = ScreenAnalysisTool(screen_capture=capture, vision_provider=provider)

    result = await tool.execute(pregunta="¿qué hay en pantalla?")

    assert result.success is False
    assert "sin acceso a la pantalla" in result.error


async def test_execute_reports_provider_failure():
    capture = _FakeScreenCapture()
    provider = _FakeVisionProvider(error=RuntimeError("proveedor caído"))
    tool = ScreenAnalysisTool(screen_capture=capture, vision_provider=provider)

    result = await tool.execute(pregunta="¿qué hay en pantalla?")

    assert result.success is False
    assert "proveedor caído" in result.error


async def test_execute_blocks_output_containing_a_secret():
    capture = _FakeScreenCapture()
    provider = _FakeVisionProvider(response=LLMResponse(content="API_KEY=sk_live_abcdefghijklmnop1234"))
    tool = ScreenAnalysisTool(screen_capture=capture, vision_provider=provider, scanner=SecretScanner())

    result = await tool.execute(pregunta="lee la clave en pantalla")

    assert result.success is False
    assert "sensible" in result.error


async def test_confirmation_details_mentions_the_question():
    tool = ScreenAnalysisTool(screen_capture=_FakeScreenCapture(), vision_provider=_FakeVisionProvider())

    detalle = tool.confirmation_details({"pregunta": "¿qué ventana está abierta?"})

    assert "¿qué ventana está abierta?" in detalle
    assert "IA" in detalle

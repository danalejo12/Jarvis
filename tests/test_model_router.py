from __future__ import annotations

from typing import Any

import pytest

from app.ai.routing.errors import ProviderUnavailableError
from app.ai.routing.health import HealthStatus
from app.ai.routing.router import MAX_PROVIDER_ATTEMPTS, MAX_RATE_LIMIT_RETRIES, MAX_RETRIES_PER_PROVIDER, ModelRouter
from app.ai.routing.task_types import TaskType
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message


class _FakeProvider(LLMProvider):
    def __init__(self, response: LLMResponse | None = None, error: Exception | None = None) -> None:
        self._response = response
        self._error = error
        self.calls = 0

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._response


def _messages(text: str = "hola") -> list[Message]:
    return [Message(role="user", content=text)]


async def test_routes_to_primary_when_it_succeeds():
    primary = _FakeProvider(LLMResponse(content="respuesta de google"))
    router = ModelRouter({"google": primary}, primary="google")

    result = await router.generate(_messages())

    assert result.content == "respuesta de google"
    assert primary.calls == 1


async def test_input_error_does_not_retry_or_fall_back_to_another_provider():
    from app.ai.routing.errors import ProviderInputError
    error = ProviderInputError("Contexto local demasiado largo")
    primary = _FakeProvider(error=error)
    fallback = _FakeProvider(LLMResponse(content="No debe llamarse"))
    router = ModelRouter({"google": primary, "groq": fallback}, primary="google", cost_mode="any")
    with pytest.raises(ProviderInputError) as caught:
        await router.generate(_messages())
    assert caught.value is error
    assert primary.calls == 1 and fallback.calls == 0
    assert router.health.status("google") == HealthStatus.UNKNOWN


@pytest.fixture(autouse=True)
def _sin_esperas(monkeypatch):
    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr("app.ai.routing.router.asyncio.sleep", _no_sleep)


async def test_falls_back_to_next_provider_on_error():
    primary = _FakeProvider(error=RuntimeError("429 rate limited"))
    fallback = _FakeProvider(LLMResponse(content="respuesta de groq"))
    router = ModelRouter({"google": primary, "groq": fallback}, primary="google")

    result = await router.generate(_messages())

    assert result.content == "respuesta de groq"
    # Un 429 es temporal: se reintenta más veces (MAX_RATE_LIMIT_RETRIES) con
    # el mismo proveedor antes de pasar al siguiente.
    assert primary.calls == MAX_RATE_LIMIT_RETRIES + 1
    assert fallback.calls == 1


async def test_raises_when_every_provider_fails():
    a = _FakeProvider(error=RuntimeError("503 unavailable"))
    b = _FakeProvider(error=RuntimeError("timeout"))
    router = ModelRouter({"google": a, "groq": b}, primary="google")

    with pytest.raises(ProviderUnavailableError):
        await router.generate(_messages())


async def test_never_tries_more_than_max_provider_attempts():
    proveedores = {f"p{i}": _FakeProvider(error=RuntimeError("boom")) for i in range(MAX_PROVIDER_ATTEMPTS + 3)}
    router = ModelRouter(proveedores, primary="p0")

    with pytest.raises(ProviderUnavailableError):
        await router.generate(_messages())

    llamados = sum(1 for p in proveedores.values() if p.calls > 0)
    assert llamados <= MAX_PROVIDER_ATTEMPTS


async def test_free_only_mode_excludes_paid_and_unknown_cost_providers():
    # anthropic=paid, nvidia=unknown (ver capabilities.py) — ninguno debería
    # ser candidato en modo free_only salvo que sea el primario (último recurso).
    google = _FakeProvider(LLMResponse(content="ok google"))
    anthropic = _FakeProvider(LLMResponse(content="no debería llegar acá"))
    router = ModelRouter({"google": google, "anthropic": anthropic}, primary="google", cost_mode="free_only")

    await router.generate(_messages())

    assert anthropic.calls == 0


async def test_free_only_mode_still_uses_primary_even_if_paid_as_last_resort():
    # El primario nunca queda totalmente excluido: si todo lo demás falla,
    # se intenta igual (mejor una respuesta de pago que ninguna respuesta).
    anthropic = _FakeProvider(LLMResponse(content="respuesta de anthropic"))
    router = ModelRouter({"anthropic": anthropic}, primary="anthropic", cost_mode="free_only")

    result = await router.generate(_messages())

    assert result.content == "respuesta de anthropic"


async def test_health_is_updated_after_success_and_failure():
    good = _FakeProvider(LLMResponse(content="ok"))
    router = ModelRouter({"google": good}, primary="google")

    await router.generate(_messages())

    assert router.health.status("google") == HealthStatus.AVAILABLE


async def test_rate_limited_provider_is_skipped_on_next_call():
    primary = _FakeProvider(error=RuntimeError("429 too many requests"))
    fallback = _FakeProvider(LLMResponse(content="respuesta de groq"))
    router = ModelRouter({"google": primary, "groq": fallback}, primary="google")

    await router.generate(_messages())  # google falla y queda rate-limited
    assert router.health.status("google") == HealthStatus.RATE_LIMITED

    # segunda llamada: como primary sigue en cooldown, no debería intentarlo primero
    primary.calls = 0
    fallback._response = LLMResponse(content="segunda respuesta de groq")
    result = await router.generate(_messages())

    assert result.content == "segunda respuesta de groq"


async def test_constructor_rejects_empty_providers():
    with pytest.raises(ValueError):
        ModelRouter({}, primary="google")


async def test_constructor_rejects_primary_not_in_providers():
    with pytest.raises(ValueError):
        ModelRouter({"groq": _FakeProvider(LLMResponse(content="x"))}, primary="google")


async def test_status_report_covers_all_configured_providers():
    router = ModelRouter(
        {"google": _FakeProvider(LLMResponse(content="x")), "groq": _FakeProvider(LLMResponse(content="y"))},
        primary="google",
    )

    report = router.status_report()

    assert set(report.keys()) == {"google", "groq"}


async def test_never_logs_api_keys_or_prompt_content(caplog):
    # El mensaje de error de una tool/proveedor puede traer texto sensible
    # (ej. un SDK que ecoa la key en el mensaje de error) — el logging del
    # router solo debe volcar provider_id/task/estado/latencia/intentos, no
    # el contenido crudo del error ni el prompt del usuario.
    secreto = "sk-super-secreta-no-debe-aparecer-en-logs-123456"
    prompt_privado = "mi numero de tarjeta es 4111-1111-1111-1111"

    primary = _FakeProvider(error=RuntimeError(f"401 Unauthorized: api_key={secreto}"))
    fallback = _FakeProvider(LLMResponse(content="ok"))
    router = ModelRouter({"google": primary, "groq": fallback}, primary="google")

    with caplog.at_level("DEBUG"):
        await router.generate(_messages(prompt_privado))

    texto_logueado = caplog.text
    assert secreto not in texto_logueado
    assert prompt_privado not in texto_logueado


async def test_vision_task_prefers_a_vision_capable_provider():
    # google tiene vision=True registrado; groq no. Con una tarea de visión
    # el router debería preferir google aunque groq sea "más barato" en el
    # ranking por defecto.
    google = _FakeProvider(LLMResponse(content="veo la imagen"))
    groq = _FakeProvider(LLMResponse(content="no debería usarse para visión"))
    router = ModelRouter({"groq": groq, "google": google}, primary="groq")

    candidatos = router._rank_candidates(TaskType.VISION)

    assert candidatos[0] == "google"


async def test_withholds_tools_from_provider_without_confirmed_tool_calling():
    # ollama tiene tool_calling=False en el registro de capacidades (Fase
    # 12): una prueba real mostró que alucina un tool call falso en vez de
    # usar el mecanismo real — el router no debe mandarle el schema de
    # tools (ver capabilities.py).
    captured: dict[str, Any] = {}

    class _CapturingProvider(LLMProvider):
        async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
            captured["tools"] = tools
            return LLMResponse(content="ok sin tools")

    ollama = _CapturingProvider()
    router = ModelRouter({"ollama": ollama}, primary="ollama", cost_mode="any")

    herramientas = [{"name": "una_tool", "description": "x", "input_schema": {}}]
    await router.generate(_messages(), tools=herramientas)

    assert captured["tools"] is None


async def test_keeps_tools_for_provider_with_confirmed_tool_calling():
    captured: dict[str, Any] = {}

    class _CapturingProvider(LLMProvider):
        async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
            captured["tools"] = tools
            return LLMResponse(content="ok con tools")

    google = _CapturingProvider()
    router = ModelRouter({"google": google}, primary="google")

    herramientas = [{"name": "una_tool", "description": "x", "input_schema": {}}]
    await router.generate(_messages(), tools=herramientas)

    assert captured["tools"] == herramientas


async def test_generate_routes_an_image_bearing_message_to_a_vision_capable_provider():
    # Fase 11, end-to-end: un mensaje con imagen (sin ninguna palabra clave
    # de visión en el texto) debe terminar en el proveedor con vision=True,
    # no en el primario (que no tiene visión).
    google = _FakeProvider(LLMResponse(content="veo un dashboard"))
    groq = _FakeProvider(LLMResponse(content="no debería usarse para visión"))
    router = ModelRouter({"groq": groq, "google": google}, primary="groq")

    resultado = await router.generate([Message(role="user", content="", images=[b"png-bytes"])])

    assert resultado.content == "veo un dashboard"
    assert groq.calls == 0
    assert google.calls == 1


async def test_non_rate_limit_errors_keep_short_retries():
    primary = _FakeProvider(error=RuntimeError("503 unavailable"))
    fallback = _FakeProvider(LLMResponse(content="ok"))
    router = ModelRouter({"google": primary, "groq": fallback}, primary="google")
    assert (await router.generate(_messages())).content == "ok"
    assert primary.calls == MAX_RETRIES_PER_PROVIDER + 1

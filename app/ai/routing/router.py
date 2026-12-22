from __future__ import annotations

import asyncio
import random
import time
from typing import Any

from app.ai.routing.capabilities import ModelCapability, get_capability
from app.ai.routing.errors import ProviderInputError, ProviderRateLimitError, ProviderUnavailableError, normalize_provider_error
from app.ai.routing.health import HealthStatus, ProviderHealthTracker
from app.ai.routing.task_types import TaskType, classify_task_from_messages
from app.core.logging_setup import get_logger
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message

log = get_logger("model_router")

MAX_PROVIDER_ATTEMPTS = 4
MAX_RETRIES_PER_PROVIDER = 2
# Un 429 es temporal (cuota por minuto): esperar unos segundos casi siempre
# alcanza, y es mejor que abandonar una tarea larga a mitad.
MAX_RATE_LIMIT_RETRIES = 5
_RATE_LIMIT_BACKOFF_S = 2.0
_BASE_BACKOFF_S = 0.5
_MAX_BACKOFF_S = 16.0


class ModelRouter(LLMProvider):
    """Implementa `LLMProvider` — para `JarvisCore` no hay diferencia entre
    hablar con un único proveedor o con el router (Dependency Inversion, ver
    `docs/ARCHITECTURE.md` sección 2): `JarvisCore` no cambió una sola línea
    para soportar esto.

    Internamente, elige entre los proveedores configurados (los que tienen
    API key) según el tipo de tarea detectado, la capacidad registrada de
    cada uno, su salud reciente, y `AI_COST_MODE` — y hace fallback a la
    siguiente opción compatible si el elegido falla, hasta
    `MAX_PROVIDER_ATTEMPTS` proveedores distintos (sin reintento infinito:
    `MAX_RETRIES_PER_PROVIDER` intentos por proveedor antes de pasar al
    siguiente).
    """

    def __init__(
        self,
        providers: dict[str, LLMProvider],
        primary: str,
        cost_mode: str = "free_only",
        health: ProviderHealthTracker | None = None,
        allow_external_fallback: bool = False,
    ) -> None:
        if not providers:
            raise ValueError("ModelRouter necesita al menos un proveedor configurado.")
        if primary not in providers:
            raise ValueError(
                f"El proveedor primario '{primary}' no está entre los configurados: {list(providers)}"
            )
        self._providers = providers
        self._primary = primary
        self._cost_mode = cost_mode
        self.health = health or ProviderHealthTracker()
        self._allow_external_fallback = allow_external_fallback
        self.last_provider: str | None = None

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        task_type = classify_task_from_messages(messages, tools_available=bool(tools))
        candidatos = self._rank_candidates(task_type)

        errores: list[str] = []
        intentos = 0
        for provider_id in candidatos:
            if intentos >= MAX_PROVIDER_ATTEMPTS:
                break
            intentos += 1

            respuesta, error = await self._try_provider(provider_id, messages, tools, task_type, intentos)
            if error is None:
                self.last_provider = provider_id
                return respuesta
            errores.append(f"{provider_id}: {error}")

        raise ProviderUnavailableError(
            f"Ningún proveedor pudo responder (task={task_type.value}, intentos={intentos}): "
            + "; ".join(errores)
        )

    async def _try_provider(
        self,
        provider_id: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        task_type: TaskType,
        intento: int,
    ) -> tuple[LLMResponse | None, Exception | None]:
        provider = self._providers[provider_id]
        ultimo_error: Exception | None = None

        # No mandarle `tools` a un proveedor sin tool_calling confirmado
        # (ej. Ollama con el modelo local instalado, Fase 12): sin esto, el
        # modelo alucina un bloque de texto con forma de tool call en vez de
        # usar el mecanismo real — mejor una respuesta de texto limpia que
        # una alucinación con forma de tool call sin ejecutar nada.
        capability = get_capability(provider_id)
        supports_tools = getattr(provider, "supports_tools", capability is None or capability.tool_calling)
        tools_efectivas = tools if supports_tools else None

        reintento = -1
        while True:
            reintento += 1
            limite = MAX_RATE_LIMIT_RETRIES if isinstance(ultimo_error, ProviderRateLimitError) else MAX_RETRIES_PER_PROVIDER
            if getattr(provider, "handles_retries", False):
                limite = 0
            if reintento > limite:
                break
            if reintento > 0:
                base = _RATE_LIMIT_BACKOFF_S if isinstance(ultimo_error, ProviderRateLimitError) else _BASE_BACKOFF_S
                backoff = min(base * (2 ** (reintento - 1)), _MAX_BACKOFF_S)
                jitter = random.uniform(0, backoff * 0.5)
                wait = backoff + jitter
                log.info(
                    "[AI] task=%s provider=%s backoff=%.1fs (retry %d/%d)",
                    task_type.value, provider_id, wait, reintento, limite,
                )
                await asyncio.sleep(wait)

            inicio = time.monotonic()
            try:
                respuesta = await provider.generate(messages, tools_efectivas)
            except Exception as exc:  # noqa: BLE001 — se normaliza abajo, nunca se oculta
                error = normalize_provider_error(exc)
                if isinstance(error, ProviderInputError):
                    # Retrying another provider cannot repair this request;
                    # do not mark a healthy provider unavailable or route it elsewhere.
                    raise error
                latencia = time.monotonic() - inicio
                if isinstance(error, ProviderRateLimitError):
                    self.health.record_rate_limited(provider_id)
                else:
                    self.health.record_unavailable(provider_id)
                log.warning(
                    "[AI] task=%s provider=%s status=error latency=%.2fs attempt=%d retry=%d error=%s cause=%s http_status=%s",
                    task_type.value, provider_id, latencia, intento, reintento, type(error).__name__,
                    type(exc).__name__, getattr(getattr(exc, "response", None), "status_code", None),
                )
                ultimo_error = error
                continue

            latencia = time.monotonic() - inicio
            self.health.record_success(provider_id)
            log.info(
                "[AI] task=%s provider=%s status=success latency=%.2fs attempt=%d",
                task_type.value, provider_id, latencia, intento,
            )
            return respuesta, None

        return None, ultimo_error

    def _rank_candidates(self, task_type: TaskType) -> list[str]:
        if self._primary == "ollama" and not self._allow_external_fallback:
            return ["ollama"]
        elegibles: list[tuple[float, str]] = []
        for provider_id in self._providers:
            capability = get_capability(provider_id)
            if self._cost_mode == "free_only" and not self._is_known_free(capability):
                continue
            if self.health.is_blocked(provider_id):
                continue
            elegibles.append((self._score(provider_id, capability, task_type), provider_id))

        elegibles.sort(key=lambda par: par[0], reverse=True)
        ids = [provider_id for _, provider_id in elegibles]

        # El primario siempre entra como último recurso, aunque haya quedado
        # afuera por salud o costo transitorio — nunca dejar el router sin
        # ninguna opción si hay al menos un proveedor configurado.
        if self._primary not in ids:
            ids.append(self._primary)
        return ids

    @staticmethod
    def _is_known_free(capability: ModelCapability | None) -> bool:
        # Sin capacidad registrada, se trata como costo desconocido —
        # conservador: no se usa automáticamente en modo free_only.
        return capability is not None and capability.cost_status == "free"

    def _score(self, provider_id: str, capability: ModelCapability | None, task_type: TaskType) -> float:
        score = 10.0 if provider_id == self._primary else 5.0
        if capability is None:
            return score

        if task_type == TaskType.VISION:
            score += 5.0 if capability.vision else -100.0
        if task_type == TaskType.CODING and capability.coding:
            score += 3.0
        if task_type == TaskType.REASONING and capability.reasoning:
            score += 3.0
        if task_type in (TaskType.TOOL_USE, TaskType.AGENTIC) and capability.tool_calling:
            score += 2.0
        return score

    def status_report(self) -> dict[str, HealthStatus]:
        """Estado de salud de cada proveedor configurado — usado por el CLI
        de diagnóstico (`main.py --providers`)."""
        return {provider_id: self.health.status(provider_id) for provider_id in self._providers}

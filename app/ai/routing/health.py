from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum


class HealthStatus(str, Enum):
    AVAILABLE = "available"
    DEGRADED = "degraded"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"
    UNKNOWN = "unknown"
    # Presentación únicamente (Fase 12 Definitiva, panel de proveedores de
    # la GUI): nunca la fija ProviderHealthTracker — la calcula
    # app/ui/provider_status.py para un proveedor configurado que todavía
    # nunca respondió a una llamada real (ej. NVIDIA, ver
    # docs/NVIDIA_EVALUATION.md), para distinguir "nunca probado en vivo"
    # de un UNKNOWN genérico.
    PENDING_VALIDATION = "pending_validation"


_RATE_LIMIT_COOLDOWN = timedelta(seconds=60)
_UNAVAILABLE_COOLDOWN = timedelta(seconds=30)


@dataclass
class _ProviderState:
    consecutive_failures: int = 0
    cooldown_until: datetime | None = None
    last_status: HealthStatus = HealthStatus.UNKNOWN


class ProviderHealthTracker:
    """Registra la salud de cada proveedor a partir de resultados reales de
    llamadas — nunca hace requests solo para "chequear salud" (eso sería
    tráfico innecesario). Un proveedor rate-limited o caído queda en
    cooldown un rato antes de que el router lo vuelva a intentar como
    primera opción, en vez de reintentarlo en cada turno mientras sigue
    limitado."""

    def __init__(self, clock: callable = datetime.now) -> None:
        self._clock = clock
        self._state: dict[str, _ProviderState] = {}

    def status(self, provider_id: str) -> HealthStatus:
        state = self._state.get(provider_id)
        if state is None:
            return HealthStatus.UNKNOWN
        if state.cooldown_until is not None and self._clock() < state.cooldown_until:
            return state.last_status
        return HealthStatus.AVAILABLE if state.consecutive_failures == 0 else HealthStatus.DEGRADED

    def record_success(self, provider_id: str) -> None:
        self._state[provider_id] = _ProviderState(last_status=HealthStatus.AVAILABLE)

    def record_rate_limited(self, provider_id: str) -> None:
        state = self._state.setdefault(provider_id, _ProviderState())
        state.consecutive_failures += 1
        state.cooldown_until = self._clock() + _RATE_LIMIT_COOLDOWN
        state.last_status = HealthStatus.RATE_LIMITED

    def record_unavailable(self, provider_id: str) -> None:
        state = self._state.setdefault(provider_id, _ProviderState())
        state.consecutive_failures += 1
        state.cooldown_until = self._clock() + _UNAVAILABLE_COOLDOWN
        state.last_status = HealthStatus.UNAVAILABLE

    def is_blocked(self, provider_id: str) -> bool:
        return self.status(provider_id) in (HealthStatus.RATE_LIMITED, HealthStatus.UNAVAILABLE)

    def snapshot(self) -> dict[str, HealthStatus]:
        return {provider_id: self.status(provider_id) for provider_id in self._state}

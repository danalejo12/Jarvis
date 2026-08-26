from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# Precios estimados por 1M tokens (USD) — solo para estimación
_PRICING: dict[str, dict[str, float]] = {
    "google": {"input": 0.075, "output": 0.30},
    "groq": {"input": 0.05, "output": 0.10},
    "openrouter": {"input": 0.10, "output": 0.30},
    "anthropic": {"input": 3.00, "output": 15.00},
    "openai": {"input": 0.15, "output": 0.60},
    "nvidia": {"input": 0.05, "output": 0.15},
    "ollama": {"input": 0.0, "output": 0.0},
}


@dataclass
class ProviderUsage:
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0
    errors: int = 0
    total_latency_s: float = 0.0
    estimated_cost_usd: float = 0.0


@dataclass
class CostTracker:
    """Rastrea uso de tokens, latencia y costos estimados por proveedor.

    Acumula datos en memoria durante la sesión y opcionalmente persiste
    a un archivo JSON para historial entre sesiones.
    """

    _providers: dict[str, ProviderUsage] = field(default_factory=dict)
    _session_start: float = field(default_factory=time.monotonic)
    _persist_path: Path | None = None

    def __post_init__(self) -> None:
        self._persist_path = Path("data") / "cost_history.json"
        self._load_history()

    def record_request(
        self,
        provider: str,
        input_tokens: int,
        output_tokens: int,
        latency_s: float,
        is_error: bool = False,
    ) -> None:
        if provider not in self._providers:
            self._providers[provider] = ProviderUsage(provider=provider)

        usage = self._providers[provider]
        usage.input_tokens += input_tokens
        usage.output_tokens += output_tokens
        usage.requests += 1
        usage.total_latency_s += latency_s
        if is_error:
            usage.errors += 1

        pricing = _PRICING.get(provider, {"input": 0.0, "output": 0.0})
        usage.estimated_cost_usd += (
            input_tokens * pricing["input"] + output_tokens * pricing["output"]
        ) / 1_000_000

    def get_usage(self, provider: str | None = None) -> dict[str, ProviderUsage]:
        if provider:
            usage = self._providers.get(provider)
            return {provider: usage} if usage else {}
        return dict(self._providers)

    def summary(self) -> str:
        lines = ["Proveedor | Tokens In | Tokens Out | Requests | Errores | Costo Est. | Latencia Prom"]
        lines.append("-" * 90)
        for provider, usage in sorted(self._providers.items()):
            avg_latency = usage.total_latency_s / max(usage.requests, 1)
            lines.append(
                f"{provider:10s} | {usage.input_tokens:>9d} | {usage.output_tokens:>10d} | "
                f"{usage.requests:>8d} | {usage.errors:>7d} | "
                f"${usage.estimated_cost_usd:>8.4f} | {avg_latency:.2f}s"
            )
        total_cost = sum(u.estimated_cost_usd for u in self._providers.values())
        total_requests = sum(u.requests for u in self._providers.values())
        lines.append(f"\nTotal: {total_requests} requests, ${total_cost:.4f} estimado")
        return "\n".join(lines)

    def persist(self) -> None:
        if self._persist_path is None:
            return
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            provider: {
                "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens,
                "requests": u.requests,
                "errors": u.errors,
                "estimated_cost_usd": u.estimated_cost_usd,
            }
            for provider, u in self._providers.items()
        }
        self._persist_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _load_history(self) -> None:
        if self._persist_path is None or not self._persist_path.exists():
            return
        try:
            data = json.loads(self._persist_path.read_text(encoding="utf-8"))
            for provider, stats in data.items():
                self._providers[provider] = ProviderUsage(
                    provider=provider,
                    input_tokens=stats.get("input_tokens", 0),
                    output_tokens=stats.get("output_tokens", 0),
                    requests=stats.get("requests", 0),
                    errors=stats.get("errors", 0),
                    estimated_cost_usd=stats.get("estimated_cost_usd", 0.0),
                )
        except (json.JSONDecodeError, KeyError):
            pass

from __future__ import annotations

import urllib.request

from app.ai.routing.health import HealthStatus
from app.ai.routing.router import ModelRouter
from app.core.config import Settings
from app.core.local_model_health import local_model_problem

# Movido acá desde main.py (antes `_ALL_PROVIDER_IDS`, privado) para que el
# panel de proveedores de la GUI y el diagnóstico `--providers` de main.py
# compartan una única fuente de verdad en vez de arriesgarse a divergir.
ALL_PROVIDER_IDS = ("google", "groq", "openrouter", "anthropic", "openai", "nvidia", "ollama")

_LABELS = {
    "google": "Google Gemini",
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "nvidia": "NVIDIA NIM",
    "ollama": "Ollama (LOCAL)",
}

_GENERIC_TEXT = {
    HealthStatus.AVAILABLE: "CONECTADO",
    HealthStatus.DEGRADED: "DEGRADADO",
    HealthStatus.RATE_LIMITED: "LIMITADO (rate limit)",
    HealthStatus.UNAVAILABLE: "NO DISPONIBLE",
    HealthStatus.NOT_CONFIGURED: "NO CONFIGURADO",
    HealthStatus.UNKNOWN: "SIN PROBAR AÚN",
    HealthStatus.PENDING_VALIDATION: "PENDIENTE DE VALIDACIÓN",
}

_OLLAMA_PROBE_TIMEOUT_S = 0.3


def build_provider_status(settings: Settings, router: ModelRouter | None) -> list[dict]:
    """Estado de cada proveedor para el panel de la GUI — reusa
    `build_all_configured_providers` (misma fuente que `main.py
    --providers`) y `ModelRouter.status_report()` (Fase 10, solo salud real
    de llamadas ya hechas, nunca un health-check proactivo) salvo por el
    único probe explícitamente aprobado: un GET local a Ollama, y solo
    cuando su estado en el router sigue siendo UNKNOWN (nunca se lo llamó
    todavía). Nunca toca ni expone ninguna API key."""
    from app.ai.providers.factory import build_all_configured_providers
    configurados = build_all_configured_providers(settings)
    reporte = router.status_report() if router is not None else {}

    filas: list[dict] = []
    ids = ("ollama",) if settings.llm_provider == "ollama" and not settings.ollama_allow_external_fallback else ALL_PROVIDER_IDS
    for provider_id in ids:
        if provider_id not in configurados:
            filas.append(
                {
                    "id": provider_id,
                    "label": _LABELS[provider_id],
                    "status": HealthStatus.NOT_CONFIGURED.value,
                    "text": _GENERIC_TEXT[HealthStatus.NOT_CONFIGURED],
                }
            )
            continue

        status = reporte.get(provider_id, HealthStatus.UNKNOWN)
        if provider_id == "nvidia" and status == HealthStatus.UNKNOWN:
            # Configurado pero nunca llamado en vivo — ver
            # docs/NVIDIA_EVALUATION.md: tool_calling confirmado solo por
            # documentación oficial, no por una llamada real todavía.
            status = HealthStatus.PENDING_VALIDATION
            texto = _GENERIC_TEXT[HealthStatus.PENDING_VALIDATION]
        elif provider_id == "ollama":
            # El supervisor prueba una generación real; /api/tags puede
            # responder aunque ningún modelo consiga arrancar.
            problema = local_model_problem()
            if problema:
                status = HealthStatus.DEGRADED
            texto = f"DEGRADADO: {problema}" if problema else _ollama_status_text(settings, status)
        else:
            texto = _GENERIC_TEXT[status]

        filas.append({"id": provider_id, "label": _LABELS[provider_id], "status": status.value, "text": texto})

    return filas


def _ollama_status_text(settings: Settings, status: HealthStatus) -> str:
    if status != HealthStatus.UNKNOWN:
        return _GENERIC_TEXT[status]
    # Único probe de red proactivo permitido: local, acotado, y solo para
    # Ollama (nunca sale de localhost) — el resto de proveedores respeta
    # estrictamente "sin health-check propio" (ver docs/MULTI_MODEL_ARCHITECTURE.md).
    base = settings.ollama_base_url.rsplit("/v1", 1)[0]
    try:
        urllib.request.urlopen(f"{base}/api/tags", timeout=_OLLAMA_PROBE_TIMEOUT_S)
        return "EN LÍNEA (LOCAL)"
    except Exception:
        return "SIN CONEXIÓN (LOCAL)"

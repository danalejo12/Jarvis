"""Estado del modelo local, compartido entre el supervisor y JARVIS.

El supervisor es el único que prueba el modelo y escribe este archivo; el
servidor web, el panel y el chat solo lo leen. Se guardan códigos cerrados,
nunca el texto de error de Ollama (incluye rutas del equipo).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT

HEALTH_PATH = PROJECT_ROOT / "logs" / "ollama-health.json"
# El supervisor refresca el archivo cada minuto; más viejo que esto significa
# que ya no hay supervisor y el dato no se puede dar por bueno.
STALE_SECONDS = 300

MISSING_BINARY = "binario_ausente"
UPDATING = "actualizando"
SERVER_DOWN = "sin_servidor"
MODEL_MISSING = "modelo_no_instalado"
TIMEOUT = "timeout"
GENERATION_FAILED = "generacion_fallida"

_MESSAGES = {
    MISSING_BINARY: "La instalación de Ollama está incompleta (falta llama-server.exe). Hay que reinstalar Ollama.",
    UPDATING: "Ollama se está actualizando. El modelo volverá cuando termine.",
    SERVER_DOWN: "Ollama no está en marcha. Se intentará arrancar automáticamente.",
    MODEL_MISSING: "El modelo {model} no está instalado en Ollama.",
    TIMEOUT: "El modelo {model} tarda demasiado en responder.",
    GENERATION_FAILED: "Ollama está en marcha, pero el modelo {model} no consigue generar respuestas.",
}
_STATES = {"ok", "degraded", "starting"}


def write_health(state: str, reason: str | None, model: str, *, path: Path | None = None,
                 checked_at: float | None = None, now: float | None = None) -> None:
    path = path or HEALTH_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"state": state, "reason": reason, "model": model, "checked_at": checked_at,
            "updated_at": time.time() if now is None else now}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temporary, path)


def read_health(path: Path | None = None, *, now: float | None = None) -> dict[str, Any]:
    """Último estado conocido; `unknown` si falta, es ilegible o está viejo."""
    unknown = {"state": "unknown", "reason": None, "model": None, "message": None, "checked_at": None}
    try:
        data = json.loads((path or HEALTH_PATH).read_text(encoding="utf-8"))
        age = (time.time() if now is None else now) - float(data["updated_at"])
        state, reason = data["state"], data["reason"]
        model = str(data["model"])
    except (OSError, ValueError, KeyError, TypeError):
        return unknown
    if state not in _STATES or age > STALE_SECONDS:
        return unknown
    message = _MESSAGES[reason].format(model=model) if reason in _MESSAGES else None
    return {"state": state, "reason": reason, "model": model, "message": message,
            "checked_at": data.get("checked_at")}


def local_model_problem(path: Path | None = None) -> str | None:
    """Explicación para el usuario, solo si el modelo local está degradado."""
    current = read_health(path)
    return current["message"] if current["state"] == "degraded" else None

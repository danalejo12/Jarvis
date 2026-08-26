"""Dials de personalidad — parámetros ajustables del estilo de JARVIS.

Cada dial es un valor numérico continuo entre 0.0 y 1.0 con un default,
un nombre legible y una descripción. Los dials se persisten en un JSON
simple en el vault del usuario y se inyectan en el system prompt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger

log = get_logger("personality.dials")

_DIALS_FILE = "jarvis_personality.json"


@dataclass
class Dial:
    """Un parámetro de personalidad ajustable."""

    name: str
    label: str
    description: str
    default: float = 0.5
    min_val: float = 0.0
    max_val: float = 1.0

    def clamp(self, value: float) -> float:
        return max(self.min_val, min(self.max_val, value))


# Dials predefinidos — el usuario puede agregar más vía configuración
# pero estos son los que JARVIS entiende por defecto.
DEFAULT_DIALS: list[Dial] = [
    Dial(
        name="humor",
        label="Humor",
        description="Cantidad de humor en las respuestas. 0=sin humor, 1=muy gracioso.",
        default=0.4,
    ),
    Dial(
        name="formalidad",
        label="Formalidad",
        description="Nivel de formalidad. 0=casual/coloquial, 1=muy formal/profesional.",
        default=0.6,
    ),
    Dial(
        name="brevedad",
        label="Brevedad",
        description="Qué tan concisas son las respuestas. 0=detallado, 1=muy breve.",
        default=0.5,
    ),
    Dial(
        name="proactividad",
        label="Proactividad",
        description="Cuánto sugiere acciones sin que se le pida. 0=solo responde, 1=muy proactivo.",
        default=0.5,
    ),
    Dial(
        name="empatia",
        label="Empatía",
        description="Nivel de empatía y calidez. 0=directo/quirúrgico, 1=muy empático.",
        default=0.5,
    ),
]

_DIAL_MAP: dict[str, Dial] = {d.name: d for d in DEFAULT_DIALS}


def get_dial(name: str) -> Dial | None:
    return _DIAL_MAP.get(name)


def all_dials() -> list[Dial]:
    return list(DEFAULT_DIALS)


def load_dials(vault_path: Path) -> dict[str, float]:
    """Carga los valores de dials desde el vault. Si no existe, devuelve defaults."""
    dials_file = vault_path / _DIALS_FILE
    if not dials_file.exists():
        return {d.name: d.default for d in DEFAULT_DIALS}

    try:
        import json
        data = json.loads(dials_file.read_text(encoding="utf-8"))
        result = {}
        for d in DEFAULT_DIALS:
            val = data.get(d.name, d.default)
            result[d.name] = d.clamp(float(val))
        return result
    except Exception as exc:
        log.warning("Error leyendo dials de personalidad: %s", exc)
        return {d.name: d.default for d in DEFAULT_DIALS}


def save_dials(vault_path: Path, values: dict[str, float]) -> None:
    """Persiste los valores de dials en el vault."""
    import json

    dials_file = vault_path / _DIALS_FILE
    try:
        # Validar y clampar todos los valores
        validated: dict[str, float] = {}
        for d in DEFAULT_DIALS:
            val = values.get(d.name, d.default)
            validated[d.name] = d.clamp(float(val))

        dials_file.write_text(
            json.dumps(validated, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        log.info("Dials guardados en %s", dials_file)
    except Exception as exc:
        log.warning("Error guardando dials: %s", exc)


def dials_to_prompt(values: dict[str, float]) -> str:
    """Convierte los valores de dials a una instrucción para el system prompt."""
    lines = ["Ajustes de personalidad activos:"]
    for d in DEFAULT_DIALS:
        val = values.get(d.name, d.default)
        # Traducir valor numérico a descriptor legible
        if val <= 0.2:
            level = "muy bajo"
        elif val <= 0.4:
            level = "bajo"
        elif val <= 0.6:
            level = "moderado"
        elif val <= 0.8:
            level = "alto"
        else:
            level = "muy alto"
        lines.append(f"- {d.label}: {level} ({val:.1f}) — {d.description}")

    return "\n".join(lines)

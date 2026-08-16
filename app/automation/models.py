from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Automation:
    """Una automatización: trigger (cuándo) + prompt (qué hacer, en lenguaje
    natural — incluye cualquier condición: "Solo si es día de semana...").

    El trigger es siempre uno de:
    - `daily@HH:MM`      — todos los días a esa hora.
    - `every:Nm` / `every:Nh` — cada N minutos / horas.
    - `once:YYYY-MM-DDTHH:MM` — una sola vez, en esa fecha/hora exacta.
    """

    name: str
    trigger: str
    prompt: str
    enabled: bool = True
    last_run: str | None = None  # ISO 8601, None si nunca corrió

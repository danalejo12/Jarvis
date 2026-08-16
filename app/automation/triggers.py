from __future__ import annotations

import re
from datetime import datetime, timedelta

_DAILY = re.compile(r"^daily@([01]\d|2[0-3]):([0-5]\d)$")
_EVERY = re.compile(r"^every:(\d+)(m|h)$")
_ONCE = re.compile(r"^once:(.+)$")


def validate_trigger(trigger: str) -> None:
    """Lanza `ValueError` si el trigger no tiene un formato reconocido."""
    if _DAILY.match(trigger) or _EVERY.match(trigger):
        return
    match = _ONCE.match(trigger)
    if match:
        try:
            datetime.fromisoformat(match.group(1))
        except ValueError as exc:
            raise ValueError(
                f"Trigger 'once:' con fecha inválida: '{match.group(1)}' (usa formato ISO, ej. 2026-08-20T10:00)"
            ) from exc
        return
    raise ValueError(
        f"Trigger desconocido: '{trigger}'. Usa 'daily@HH:MM', 'every:Nm'/'every:Nh', o 'once:YYYY-MM-DDTHH:MM'."
    )


def is_due(
    trigger: str, last_run: datetime | None, now: datetime, *, run_on_first_check: bool = True
) -> bool:
    """Decide si un trigger debería dispararse en este momento (`now`), dado
    cuándo corrió por última vez (`last_run`, `None` si nunca).

    `run_on_first_check` decide qué pasa la primera vez que se evalúa una
    automatización que nunca corrió (`last_run is None`): con `True`
    (default) corre apenas se cumple la condición de horario/intervalo,
    aunque eso sea "ahora mismo" — ej. un `every:30m` recién creado, o un
    `daily@08:00` que JARVIS no vio porque estaba cerrado se "pone al día"
    apenas arranca. Con `False`, espera a la PRÓXIMA ocurrencia en vez de
    ponerse al día la primera vez. No aplica a `once:`: no tiene una
    "próxima ocurrencia" a la que esperar (esperar significaría no correr
    nunca), así que siempre respeta su fecha/hora exacta.
    """
    match = _DAILY.match(trigger)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        scheduled_today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if now < scheduled_today:
            return False
        if last_run is None:
            return run_on_first_check
        return last_run < scheduled_today

    match = _EVERY.match(trigger)
    if match:
        amount, unit = int(match.group(1)), match.group(2)
        delta = timedelta(minutes=amount) if unit == "m" else timedelta(hours=amount)
        if last_run is None:
            return run_on_first_check
        return now - last_run >= delta

    match = _ONCE.match(trigger)
    if match:
        if last_run is not None:
            return False  # "once" ya corrió — no se repite aunque se rehabilite
        target = datetime.fromisoformat(match.group(1))
        return now >= target

    raise ValueError(f"Trigger desconocido: '{trigger}'.")

from __future__ import annotations

import asyncio


class ConsoleConfirmationProvider:
    """Pide confirmación al usuario por consola (texto), en modo texto o voz.

    Se usa texto en ambos modos a propósito: reconocer "sí"/"no" por voz es
    ambiguo, y push-to-talk ya obliga al usuario a estar frente al teclado.
    """

    async def confirm(self, message: str) -> bool:
        try:
            respuesta = await asyncio.to_thread(input, f"\n{message}\n¿Autorizas esta acción? (s/n): ")
        except (EOFError, KeyboardInterrupt):
            return False
        return respuesta.strip().lower() in {"s", "si", "sí", "y", "yes"}


class AutoDenyConfirmationProvider:
    """Usada por las automatizaciones (Fase 8): no hay nadie frente a la
    pantalla para hacer clic en "autorizar", así que cualquier tool que
    requiera confirmación se niega automáticamente en vez de bloquearse para
    siempre esperando una respuesta que nunca va a llegar. Las tools
    SAFE/LOW igual se ejecutan directo — esto solo afecta MEDIUM/HIGH/BLOCKED."""

    async def confirm(self, message: str) -> bool:
        return False

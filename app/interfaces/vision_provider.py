from __future__ import annotations

from abc import ABC, abstractmethod


class VisionProvider(ABC):
    """Contrato de la visión de JARVIS. Implementado en Fase 10."""

    @abstractmethod
    async def capture_screen(self) -> bytes:
        ...

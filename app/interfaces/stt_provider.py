from __future__ import annotations

from abc import ABC, abstractmethod


class SpeechToTextProvider(ABC):
    """Contrato de los oídos de JARVIS. Implementado en Fase 3."""

    @abstractmethod
    async def listen(self) -> str:
        ...

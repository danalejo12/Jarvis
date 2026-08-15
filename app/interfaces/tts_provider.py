from __future__ import annotations

from abc import ABC, abstractmethod


class TextToSpeechProvider(ABC):
    """Contrato de la voz de JARVIS. Implementado en Fase 3."""

    @abstractmethod
    async def speak(self, text: str) -> None:
        ...

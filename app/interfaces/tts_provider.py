from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable


class TextToSpeechProvider(ABC):
    """Contrato de la voz de JARVIS. Implementado en Fase 3.

    `on_word`, agregado en la Fase 12 Definitiva (Desktop), es opcional y
    por defecto `None` — cuando se pasa, cada implementación lo llama con
    cada palabra a medida que la va reproduciendo (no es amplitud de audio
    real, es un pulso por palabra sincronizado con la reproducción real).
    Pensado para que una UI anime su núcleo mientras JARVIS habla, sin que
    esta interfaz central se entere de que existe una GUI.
    """

    @abstractmethod
    async def speak(self, text: str, on_word: Callable[[str], None] | None = None) -> None:
        ...

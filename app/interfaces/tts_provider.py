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

    `stop()`, agregado en Fase 5 (Voice Intelligence), permite al usuario
    interrumpir a JARVIS mientras habla (barge-in). Llamar `stop()` detiene
    la reproducción actual; si no hay nada sonando, es un no-op.
    """

    @abstractmethod
    async def speak(self, text: str, on_word: Callable[[str], None] | None = None) -> None:
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Detiene la reproducción de voz actual. Si no hay nada sonando,
        es un no-op. Seguro de llamar múltiples veces."""
        ...

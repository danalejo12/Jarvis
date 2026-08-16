from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000  # Whisper espera audio a 16 kHz mono.
DEFAULT_SILENCE_THRESHOLD = 0.02
DEFAULT_SILENCE_DURATION = 1.0
DEFAULT_MAX_UTTERANCE_SECONDS = 15.0
_POLL_INTERVAL = 0.1


class ContinuousListener:
    """Escucha el micrófono sin necesitar una tecla: usa un umbral de
    energía simple como detector de actividad de voz (VAD). Pensada para
    activación por palabra clave ("jarvis") — graba una frase completa (voz
    seguida de silencio) y la devuelve para transcribir.

    No es un VAD sofisticado (no filtra ruido de fondo constante ni ecos);
    para el caso de uso — un usuario hablándole a su propio micrófono en un
    cuarto razonablemente silencioso — un umbral de energía es suficiente y
    no agrega ninguna dependencia nueva.
    """

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        silence_threshold: float = DEFAULT_SILENCE_THRESHOLD,
        silence_duration: float = DEFAULT_SILENCE_DURATION,
        max_utterance_seconds: float = DEFAULT_MAX_UTTERANCE_SECONDS,
    ) -> None:
        self._sample_rate = sample_rate
        self._silence_threshold = silence_threshold
        self._silence_duration = silence_duration
        self._max_utterance_seconds = max_utterance_seconds

    def record_utterance(
        self,
        stop_event: threading.Event,
        on_speech_start: Callable[[], None] | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> np.ndarray:
        """Bloquea hasta grabar una frase completa (voz seguida de
        `silence_duration` segundos de silencio) o hasta que `stop_event` se
        active desde otro hilo (ej. el usuario apagó el micrófono desde la
        UI). Llama a `on_speech_start()` (si se pasa) apenas detecta que
        alguien empezó a hablar — pensado para que el caller (la UI) pueda
        reaccionar visualmente sin tener que hacer polling. `on_level`, si se
        pasa, se llama en cada frame con el nivel RMS (0..1 aprox.),
        independientemente de si se considera voz o silencio — pensado para
        animar un waveform en tiempo real (Fase 12 Definitiva).

        Devuelve un array vacío si se canceló antes de detectar voz.
        Bloqueante — llamar desde un hilo aparte (ej. `asyncio.to_thread`).
        """
        frames: list[np.ndarray] = []
        done = threading.Event()
        state: dict[str, object] = {"speaking": False, "silence_since": None, "start": None}

        def on_audio(indata: np.ndarray, frame_count: int, time_info: object, status: object) -> None:
            if done.is_set():
                return
            energy = float(np.sqrt(np.mean(np.square(indata))))
            if on_level is not None:
                on_level(energy)
            now = time.monotonic()

            if energy > self._silence_threshold:
                if not state["speaking"]:
                    state["speaking"] = True
                    state["start"] = now
                    if on_speech_start is not None:
                        on_speech_start()
                state["silence_since"] = None
                frames.append(indata.copy())
            elif state["speaking"]:
                frames.append(indata.copy())
                if state["silence_since"] is None:
                    state["silence_since"] = now
                elif now - state["silence_since"] >= self._silence_duration:
                    done.set()

            if state["speaking"] and now - state["start"] >= self._max_utterance_seconds:
                done.set()

        with sd.InputStream(
            samplerate=self._sample_rate, channels=1, dtype="float32", callback=on_audio
        ):
            while not done.is_set() and not stop_event.is_set():
                done.wait(timeout=_POLL_INTERVAL)

        if stop_event.is_set() or not frames:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(frames, axis=0).flatten()

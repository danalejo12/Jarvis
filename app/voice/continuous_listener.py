from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd

from app.core.logging_setup import get_logger

log = get_logger("jarvis.voice.mic")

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
        try:
            device_info = sd.query_devices(kind="input")
            log.info(
                "MIC: escuchando desde '%s' @ %dHz (umbral=%.3f)",
                device_info.get("name", "?"), self._sample_rate, self._silence_threshold,
            )
        except Exception:
            log.warning("MIC: no se pudo consultar el dispositivo de entrada por defecto", exc_info=True)

        frames: list[np.ndarray] = []
        done = threading.Event()
        state: dict[str, object] = {"speaking": False, "silence_since": None, "start": None}
        peak_energy_seen = 0.0

        def on_audio(indata: np.ndarray, frame_count: int, time_info: object, status: object) -> None:
            nonlocal peak_energy_seen
            if done.is_set():
                return
            energy = float(np.sqrt(np.mean(np.square(indata))))
            peak_energy_seen = max(peak_energy_seen, energy)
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

        if not frames:
            if stop_event.is_set():
                log.info("MIC: escucha detenida por el usuario antes de detectar voz, peak_visto=%.4f", peak_energy_seen)
            else:
                log.info(
                    "MIC: sin voz detectada (peak_visto=%.4f, umbral=%.3f) — %s",
                    peak_energy_seen, self._silence_threshold,
                    "hubo algo de audio pero por debajo del umbral" if peak_energy_seen > 0.005 else "silencio total, revisa que el mic no esté muteado",
                )
            return np.zeros(0, dtype=np.float32)
        if stop_event.is_set():
            # El usuario apagó el toggle a mitad de una frase (típicamente
            # porque no estaba seguro de si lo estaba escuchando y volvió a
            # clickear el micrófono) — verificado en vivo: esto NO debe
            # descartar lo ya capturado, porque casi siempre había una
            # oración real en curso, no un "cancelar" intencional.
            log.info("MIC: toggle apagado a mitad de frase, se transcribe igual lo ya capturado")
        audio = np.concatenate(frames, axis=0).flatten()
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        log.info("MIC: frase capturada — %.2fs, peak=%.4f", audio.size / self._sample_rate, peak)
        return audio

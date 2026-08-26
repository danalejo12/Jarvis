from __future__ import annotations

import threading
from typing import Callable

import numpy as np
import sounddevice as sd
from pynput import keyboard

from app.core.logging_setup import get_logger

log = get_logger("jarvis.voice.mic")

SAMPLE_RATE = 16000  # Whisper espera audio a 16 kHz mono.


class PushToTalkRecorder:
    """Graba audio del micrófono mientras se mantiene presionada una tecla.

    `hotkey` es el nombre de una tecla de `pynput.keyboard.Key` (ej. "f9",
    "space") o un solo carácter para teclas normales (ej. "j").
    """

    def __init__(self, hotkey: str = "f9", sample_rate: int = SAMPLE_RATE) -> None:
        self._hotkey = self._parse_key(hotkey)
        self._hotkey_label = hotkey
        self._sample_rate = sample_rate

    @property
    def hotkey_label(self) -> str:
        return self._hotkey_label

    @staticmethod
    def _parse_key(hotkey: str) -> keyboard.Key | keyboard.KeyCode:
        key = getattr(keyboard.Key, hotkey.lower(), None)
        if key is not None:
            return key
        if len(hotkey) == 1:
            return keyboard.KeyCode.from_char(hotkey)
        raise ValueError(f"Tecla push-to-talk desconocida: '{hotkey}'")

    def record(self) -> np.ndarray:
        """Bloquea hasta que se presiona la tecla configurada, graba audio
        mientras siga presionada, y devuelve el audio capturado como un
        array float32 mono a `sample_rate` Hz. Bloqueante — llamar desde un
        hilo aparte (ej. `asyncio.to_thread`) si se usa desde código async.
        """
        self.wait_for_key_press()
        return self.record_while_held()

    def wait_for_key_press(self) -> None:
        """Bloquea hasta que se presiona la tecla configurada (sin grabar
        todavía). Separado de `record_while_held` para que un caller (ej. la
        UI gráfica) pueda distinguir "esperando la tecla" de "grabando"."""
        key_pressed = threading.Event()

        def on_press(key: keyboard.Key | keyboard.KeyCode) -> bool | None:
            if key == self._hotkey:
                key_pressed.set()
                return False  # detiene el listener de teclado
            return None

        with keyboard.Listener(on_press=on_press) as listener:
            key_pressed.wait()
            listener.join()

    def record_while_held(self, on_level: Callable[[float], None] | None = None) -> np.ndarray:
        """Graba desde el micrófono hasta que se suelta la tecla configurada.
        Asume que ya está presionada (llamar después de `wait_for_key_press`).

        `on_level`, si se pasa, se llama en cada frame de audio con el nivel
        RMS (0..1 aprox.) — pensado para que una UI anime un waveform en
        tiempo real mientras se graba (Fase 12 Definitiva)."""
        frames: list[np.ndarray] = []
        stop_recording = threading.Event()

        def on_audio(indata: np.ndarray, frame_count: int, time_info: object, status: object) -> None:
            frames.append(indata.copy())
            if on_level is not None:
                on_level(float(np.sqrt(np.mean(np.square(indata)))))

        def on_release(key: keyboard.Key | keyboard.KeyCode) -> bool | None:
            if key == self._hotkey:
                stop_recording.set()
                return False  # detiene el listener de teclado
            return None

        try:
            device_info = sd.query_devices(kind="input")
            log.info("MIC: grabando desde '%s' @ %dHz", device_info.get("name", "?"), self._sample_rate)
        except Exception:
            log.warning("MIC: no se pudo consultar el dispositivo de entrada por defecto", exc_info=True)

        with sd.InputStream(
            samplerate=self._sample_rate, channels=1, dtype="float32", callback=on_audio
        ):
            with keyboard.Listener(on_release=on_release) as listener:
                stop_recording.wait()
                listener.join()

        if not frames:
            log.warning("MIC: grabación vacía (0 frames capturados)")
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(frames, axis=0).flatten()
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        log.info("MIC: grabación terminada — %.2fs, peak=%.4f", audio.size / self._sample_rate, peak)
        return audio

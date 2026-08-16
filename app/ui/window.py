from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any

import numpy as np
import webview

from app.ai.jarvis_core import JarvisCore
from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.core.logging_setup import get_logger
from app.interfaces.stt_provider import SpeechToTextProvider
from app.interfaces.tts_provider import TextToSpeechProvider
from app.ui.gui_confirmation import GuiConfirmationProvider
from app.voice.continuous_listener import ContinuousListener
from app.voice.wake_word import extract_command, is_greeting_only

STATIC_DIR = Path(__file__).parent / "static"

log = get_logger("ui")


class JarvisWindow:
    """Orquesta la ventana gráfica de JARVIS: arma el puente Python↔JS de
    pywebview, corre un loop de asyncio persistente en un hilo de fondo
    (donde vive `JarvisCore`), traduce eventos de la UI en llamadas a
    `JarvisCore`/STT/TTS, y empuja cambios de estado de vuelta a la UI.
    """

    def __init__(
        self,
        core: JarvisCore,
        stt: SpeechToTextProvider | None,
        tts: TextToSpeechProvider | None,
        push_to_talk_key: str,
        confirmation: GuiConfirmationProvider | None = None,
        settings_summary: list[dict[str, Any]] | None = None,
        debug: bool = False,
        automation_engine: AutomationEngine | None = None,
        continuous_listener: ContinuousListener | None = None,
        wake_word: str = "jarvis",
    ) -> None:
        self._core = core
        self._stt = stt
        self._tts = tts
        self._push_to_talk_key = push_to_talk_key
        self._confirmation = confirmation
        self._settings_summary = settings_summary or []
        self._debug = debug
        self._automation_engine = automation_engine
        if self._automation_engine is not None:
            self._automation_engine.on_result = self._handle_automation_result
        self._continuous_listener = continuous_listener
        self._wake_word = wake_word
        self._listening_enabled = False
        self._listen_stop_event = threading.Event()
        # Evita que el push-to-talk (tecla) y la escucha continua (botón de
        # micrófono) graben del micrófono al mismo tiempo si el usuario usa
        # ambos modos — el micrófono es un recurso compartido.
        self._mic_lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._window: webview.Window | None = None

    def run(self) -> None:
        api = _Api(self)
        self._window = webview.create_window(
            "JARVIS",
            url=(STATIC_DIR / "index.html").as_uri(),
            js_api=api,
            width=1150,
            height=780,
            min_size=(860, 580),
            background_color="#05070b",
        )
        webview.start(self._start_backend, debug=self._debug)

    # --- ciclo de vida del backend (hilo de fondo que arranca pywebview) ---

    def _start_backend(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        if self._confirmation is not None:
            self._confirmation.attach(self._window, self._loop)

        self._push(
            "ready",
            {
                "pushToTalkKey": self._push_to_talk_key,
                "voiceEnabled": self._stt is not None and self._tts is not None,
                "wakeWordEnabled": self._continuous_listener is not None and self._stt is not None,
                "wakeWord": self._wake_word,
                "settings": self._settings_summary,
            },
        )
        if self._stt is not None:
            self._loop.create_task(self._voice_loop())
        if self._continuous_listener is not None and self._stt is not None:
            self._loop.create_task(self._wake_word_loop())
        if self._automation_engine is not None:
            self._loop.create_task(self._automation_engine.run_forever())

        self._loop.run_forever()

    # --- helpers para hablar con la UI ---

    def _push(self, event: str, payload: Any = None) -> None:
        if self._window is None:
            return
        script = f"window.jarvisUI.dispatch({json.dumps(event)}, {json.dumps(payload)})"
        try:
            self._window.evaluate_js(script)
        except Exception:
            log.debug("No se pudo actualizar la UI (¿ventana cerrada?)", exc_info=True)

    def _set_state(self, state: str) -> None:
        self._push("state", state)

    def _add_message(self, role: str, text: str) -> None:
        self._push("message", {"role": role, "text": text})

    # --- entrada de texto ---

    def submit_text(self, text: str) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._handle_text(text), self._loop)

    async def _handle_text(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self._add_message("user", text)
        await self._think_and_respond(text, speak=False)

    async def _think_and_respond(self, text: str, *, speak: bool) -> None:
        self._set_state("thinking")
        try:
            respuesta = await self._core.think(text)
        except Exception as exc:  # noqa: BLE001 — se le muestra el error al usuario, no se lo traga
            log.exception("Error procesando el mensaje")
            self._add_message("system", f"Ocurrió un error: {exc}")
            self._set_state("idle")
            return

        self._add_message("assistant", respuesta)
        if speak and self._tts is not None:
            self._set_state("speaking")
            try:
                await self._tts.speak(respuesta)
            except Exception:
                log.exception("Error reproduciendo la respuesta por voz")
        self._set_state("idle")

    # --- bucle de voz (push-to-talk); solo corre si hay STT configurado ---

    async def _voice_loop(self) -> None:
        assert self._stt is not None
        recorder = getattr(self._stt, "recorder", None)

        while True:
            self._set_state("ready")
            if recorder is not None:
                await asyncio.to_thread(recorder.wait_for_key_press)
                self._set_state("listening")
                async with self._mic_lock:
                    audio = await asyncio.to_thread(recorder.record_while_held)
                transcript = await self._stt.transcribe(audio)
            else:
                self._set_state("listening")
                transcript = await self._stt.listen()

            transcript = transcript.strip()
            if not transcript:
                continue
            self._add_message("user", transcript)
            await self._think_and_respond(transcript, speak=True)

    # --- activación por voz ("jarvis"); botón de micrófono en la UI ------

    def toggle_listening(self, enabled: bool | None = None) -> None:
        """Prende/apaga la escucha continua (botón de micrófono de la UI).
        Alternativa al push-to-talk para cuando la tecla configurada no
        funciona (hooks de teclado global bloqueados, tecla en conflicto con
        otra app, etc.) — no depende de capturar ninguna tecla."""
        if enabled is None:
            enabled = not self._listening_enabled
        self._listening_enabled = enabled
        if not enabled:
            self._listen_stop_event.set()
        self._push("listeningMode", enabled)

    async def _wake_word_loop(self) -> None:
        assert self._continuous_listener is not None and self._stt is not None

        while True:
            if not self._listening_enabled:
                await asyncio.sleep(0.2)
                continue

            self._set_state("ready")
            audio = await self._listen_for_utterance()
            if audio.size == 0:
                # Escucha apagada a mitad de la grabación, o el micrófono no
                # devolvió nada (ej. dispositivo desconectado): una pequeña
                # pausa evita un bucle apretado reintentando sin parar.
                await asyncio.sleep(0.1)
                continue

            transcript = (await self._stt.transcribe(audio)).strip()
            resto = extract_command(transcript, self._wake_word)
            if resto is None:
                continue  # no dijo la wake word: ignorar y seguir escuchando

            if is_greeting_only(resto):
                if self._tts is not None:
                    self._set_state("speaking")
                    try:
                        await self._tts.speak("Hola, te escucho.")
                    except Exception:
                        log.exception("Error saludando por voz")
                self._set_state("ready")
                audio = await self._listen_for_utterance()
                if audio.size == 0:
                    await asyncio.sleep(0.1)
                    continue
                comando = (await self._stt.transcribe(audio)).strip()
                if not comando:
                    continue
            else:
                comando = resto

            self._add_message("user", comando)
            await self._think_and_respond(comando, speak=True)

    async def _listen_for_utterance(self) -> np.ndarray:
        assert self._continuous_listener is not None
        self._listen_stop_event.clear()
        loop = self._loop
        assert loop is not None
        async with self._mic_lock:
            audio = await asyncio.to_thread(
                self._continuous_listener.record_utterance,
                self._listen_stop_event,
                lambda: loop.call_soon_threadsafe(self._set_state, "listening"),
            )
        if not self._listening_enabled:
            return np.zeros(0, dtype=np.float32)
        return audio

    # --- confirmaciones (Fase 5) pedidas desde la UI ---

    def respond_confirmation(self, request_id: str, answer: bool) -> None:
        if self._confirmation is not None:
            self._confirmation.resolve(request_id, answer)

    # --- automatizaciones (Fase 8) ---

    async def _handle_automation_result(self, automation: Automation, resultado: str) -> None:
        self._push("message", {"role": "automation", "text": resultado, "name": automation.name})
        if self._tts is not None:
            try:
                await self._tts.speak(resultado)
            except Exception:
                log.exception("Error reproduciendo el resultado de una automatización por voz")


class _Api:
    """Clase expuesta a JavaScript vía `window.pywebview.api` (ver static/app.js)."""

    def __init__(self, window: JarvisWindow) -> None:
        self._window = window

    def submit_text(self, text: str) -> None:
        self._window.submit_text(text)

    def respond_confirmation(self, request_id: str, answer: bool) -> None:
        self._window.respond_confirmation(request_id, answer)

    def toggle_listening(self, enabled: bool | None = None) -> None:
        self._window.toggle_listening(enabled)

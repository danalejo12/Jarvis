from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from app.ai.jarvis_core import JarvisCore
from app.application.events import Event, EventBus
from app.application.state import JarvisState, JarvisStatus, StateMachine
from app.core.logging_setup import get_logger

log = get_logger("jarvis.controller")

SpeakFn = Callable[[str, Callable[[str], None] | None], Awaitable[None]]


class ApplicationController:
    """Puerta única de la GUI de escritorio hacia JARVIS: la GUI (`JarvisWindow`,
    la bandeja, el hotkey, el autostart) nunca llama a `JarvisCore` ni a los
    servicios de voz/visión directamente — todo pasa por acá, y todo lo que
    pasa acá se publica en `EventBus` para que cualquier consumidor (hoy la
    GUI, mañana otro) se entere sin que este controller conozca su existencia.

    No duplica lógica de `JarvisCore`: `send_message` delega el turno
    completo a `core.think()`; la ejecución de tools sigue pasando por el
    `PermissionManager`/audit log de siempre (`JarvisCore._execute_tool`),
    este controller solo escucha `on_tool_start`/`on_tool_finished` para
    republicarlos como eventos.

    Lo que este controller NO posee (a propósito, son detalles de
    hardware/UI, no de negocio): la grabación de audio en sí (recorder de
    push-to-talk / escucha continua), la ventana pywebview, el ícono de
    bandeja, el listener de hotkey. Esos siguen viviendo en `JarvisWindow`/
    `app/ui/tray.py`/`app/ui/hotkey.py`, pero ya no deciden estado ni llaman
    al core directamente — solo invocan métodos de este controller y
    reaccionan a sus eventos.
    """

    def __init__(
        self,
        core: JarvisCore,
        event_bus: EventBus | None = None,
        provider_status: Callable[[], object] | None = None,
        confirmation: Any | None = None,
        speak: SpeakFn | None = None,
    ) -> None:
        self._core = core
        self.events = event_bus or EventBus()
        self._state = StateMachine()
        self._provider_status = provider_status
        self._confirmation = confirmation
        self._speak = speak
        self._turn_lock = asyncio.Lock()
        self._active_task: asyncio.Task | None = None
        self._conversation: list[dict[str, str]] = []
        self._core.on_tool_start = self._on_tool_start
        self._core.on_tool_finished = self._on_tool_finished

        # Ganchos que la GUI registra para las pocas cosas que este
        # controller coordina pero no posee (recurso de hardware o de la
        # ventana misma) — mismo patrón de callback público que
        # `AutomationEngine.on_result`/`JarvisCore.on_tool_start`, no una
        # abstracción nueva.
        self.on_toggle_listening_mode: Callable[[bool | None], None] | None = None
        self.on_open_window: Callable[[], None] | None = None

        # Fase E (Desktop Access): API de ciclo de vida de escritorio —
        # tray/hotkey/instancia-única/quick-command llaman SIEMPRE a estos
        # métodos, nunca a pywebview ni a AgentRuntime directamente. Cada
        # uno reenvía a un hook que `JarvisWindow` registra (mismo patrón
        # que `on_open_window`, arriba) porque la ventana real, el
        # AgentRuntime y el proceso en sí son detalles que este controller
        # no posee — solo centraliza el punto de entrada.
        self.on_show_window: Callable[[], None] | None = None
        self.on_hide_window: Callable[[], None] | None = None
        self.on_toggle_window: Callable[[], None] | None = None
        self.on_focus_window: Callable[[], None] | None = None
        self.on_open_settings: Callable[[], None] | None = None
        self.on_new_chat: Callable[[], None] | None = None
        self.on_start_task: Callable[[str], dict[str, Any]] | None = None
        self.on_cancel_task: Callable[[], bool] | None = None
        self.on_get_current_task: Callable[[], dict[str, Any] | None] | None = None
        self.on_restart: Callable[[], None] | None = None

    @property
    def core(self) -> JarvisCore:
        """Acceso de solo lectura al core, para paneles puramente
        informativos (herramientas, memoria, automatizaciones, agentes,
        estado del sistema) que solo listan datos — no ejecutan nada ni
        deciden estado. La GUI ya no guarda una referencia a `JarvisCore`
        por su cuenta; pasa siempre por acá."""
        return self._core

    def get_state(self) -> JarvisStatus:
        return self._state.status

    def get_provider_status(self) -> list[dict]:
        return list(self._provider_status()) if self._provider_status else []

    def _set(self, state: JarvisState, event: str, **payload: Any) -> None:
        status = self._state.transition(state, **payload)
        self.events.publish(Event("state.changed", {"status": status}))
        self.events.publish(Event(event, dict(payload)))

    async def start(self) -> None:
        self._set(JarvisState.IDLE, "jarvis.started")

    async def stop(self) -> None:
        self._set(JarvisState.OFFLINE, "jarvis.stopped")

    async def start_listening(self) -> None:
        self._set(JarvisState.LISTENING, "voice.listening_started")

    async def stop_listening(self) -> None:
        self._set(JarvisState.IDLE, "voice.listening_stopped")

    # --- sub-estados de voz (Fase G: Voice UX / STT Feedback) ---------------
    # Deliberadamente NO viven en `JarvisState`/`StateMachine`: son
    # sub-fases informativas dentro de LISTENING (igual que `TaskStatus` es
    # un eje separado de `JarvisState` para las tareas de agente), sin
    # reglas de transición que hagan falta validar — solo le dicen a la GUI
    # qué está pasando de verdad con el micrófono en este instante, nunca
    # inventan una transcripción ni fuerzan un estado global.

    def report_audio_detected(self) -> None:
        """El VAD (`ContinuousListener`) detectó energía real por encima del
        umbral — no es una suposición, es la señal real de `on_speech_start`."""
        self.events.publish(Event("voice.audio_detected", {}))

    def report_transcribing(self) -> None:
        self.events.publish(Event("voice.transcribing", {}))

    def report_transcription_empty(self) -> None:
        """Whisper no devolvió texto utilizable (silencio, ruido, audio
        demasiado corto). A propósito NO se envía nada a `send_message()`
        desde acá — este método es solo la señal hacia la GUI, quien decide
        no enviar nada sigue siendo el loop de voz en `JarvisWindow`."""
        self.events.publish(Event("voice.transcription_empty", {}))

    def report_transcription_ready(self, text: str) -> None:
        self.events.publish(Event("voice.transcription_ready", {"text": text}))

    def toggle_listening_mode(self, enabled: bool | None = None) -> None:
        """Prende/apaga la escucha continua en segundo plano (botón de
        micrófono / bandeja / hotkey) — distinto de start_listening/
        stop_listening, que son la transición momentánea mientras se graba
        una frase. Delega a la GUI vía `on_toggle_listening_mode` porque
        maneja un recurso de hardware (el micrófono), no lógica de negocio."""
        if self.on_toggle_listening_mode is not None:
            self.on_toggle_listening_mode(enabled)

    def open_window(self) -> None:
        if self.on_open_window is not None:
            self.on_open_window()

    # --- ciclo de vida de escritorio (Fase E) -------------------------------
    # Único punto de entrada real para tray/hotkey/instancia-única/quick
    # command — todos publican en `EventBus` para que cualquier suscriptor
    # (hoy solo la GUI) se entere de qué disparó qué, sin acoplarse entre sí.

    def show_window(self) -> None:
        if self.on_show_window is not None:
            self.on_show_window()
        self.events.publish(Event("desktop.window_shown", {}))

    def hide_window(self) -> None:
        if self.on_hide_window is not None:
            self.on_hide_window()
        self.events.publish(Event("desktop.window_hidden", {}))

    def toggle_window(self) -> None:
        if self.on_toggle_window is not None:
            self.on_toggle_window()

    def focus_window(self) -> None:
        if self.on_focus_window is not None:
            self.on_focus_window()

    def open_settings(self) -> None:
        if self.on_open_settings is not None:
            self.on_open_settings()

    def new_chat(self) -> None:
        """Vacía la conversación activa (`JarvisCore.new_chat()`) y avisa
        para que la GUI limpie la consola — no toca tools/permisos/proveedor."""
        if self.busy:
            raise RuntimeError("Hay una tarea en curso. Cancélala antes de iniciar otra conversación.")
        self._core.new_chat()
        self._conversation.clear()
        self.events.publish(Event("conversation.reset", {}))
        if self.on_new_chat is not None:
            self.on_new_chat()
        self.events.publish(Event("message.system", {"text": "Nueva conversación iniciada."}))

    def start_task(self, description: str) -> dict[str, Any]:
        """Lanza una `Task` de agente. El `AgentRuntime` real sigue viviendo
        donde ya vivía (`JarvisWindow`, construido en `main.py`) — este
        método es solo el punto de entrada único, para que tray/quick-command
        nunca necesiten tocar `AgentRuntime` directamente."""
        if self.on_start_task is None:
            return {"error": "El motor de agente no está disponible."}
        return self.on_start_task(description)

    def cancel_task(self) -> bool:
        if self.on_cancel_task is None:
            return False
        return self.on_cancel_task()

    def get_current_task(self) -> dict[str, Any] | None:
        if self.on_get_current_task is None:
            return None
        return self.on_get_current_task()

    def restart(self) -> None:
        if self.on_restart is not None:
            self.on_restart()

    async def send_message(self, text: str, *, speak: bool = False) -> str:
        async with self._turn_lock:
            self._active_task = asyncio.current_task()
            try:
                return await self._send_message(text, speak=speak)
            except asyncio.CancelledError:
                self._set(JarvisState.IDLE, "thinking.cancelled")
                raise
            finally:
                self._active_task = None

    @property
    def busy(self) -> bool:
        return self._turn_lock.locked()

    @property
    def active_task(self) -> asyncio.Task | None:
        return self._active_task

    @property
    def conversation(self) -> list[dict[str, str]]:
        return [dict(m) for m in self._conversation[-80:]]

    def _remember(self, role: str, text: str) -> None:
        self._conversation.append({"role": role, "text": text})
        self._conversation = self._conversation[-80:]

    async def _send_message(self, text: str, *, speak: bool = False) -> str:
        log.info("INTENT: JarvisCore.think(%r)", text)
        self._remember("user", text)
        self.events.publish(Event("message.user", {"text": text}))
        self._set(JarvisState.THINKING, "thinking.started")
        try:
            reply = await self._core.think(text)
        except Exception as exc:  # noqa: BLE001 — se publica y se re-lanza; el caller decide cómo mostrarlo
            log.exception("INTENT: JarvisCore.think() lanzó una excepción")
            self._set(JarvisState.ERROR, "error.occurred", error=str(exc))
            self.events.publish(Event("message.system", {"text": f"Ocurrió un error: {exc}"}))
            raise

        log.info("RESPUESTA: %r", reply)
        self._remember("assistant", reply)
        self.events.publish(Event("message.assistant", {"text": reply}))

        if speak and self._speak is not None:
            log.info("TTS: iniciando speak() (%d caracteres)", len(reply))
            self._set(JarvisState.SPEAKING, "speaking.started")
            try:
                await self._speak(reply, self._on_tts_word)
                log.info("TTS: speak() terminó sin excepción")
            except Exception:  # noqa: BLE001 — un fallo de audio no debe tirar abajo el turno
                log.exception("TTS: speak() lanzó una excepción")
                self.events.publish(Event("speaking.failed", {}))
            self.events.publish(Event("speaking.finished", {}))

        self._set(JarvisState.IDLE, "thinking.finished")
        return reply

    async def send_image_message(self, text: str, image: bytes) -> str:
        async with self._turn_lock:
            self._active_task = asyncio.current_task()
            try:
                return await self._send_image_message(text, image)
            except asyncio.CancelledError:
                self._set(JarvisState.IDLE, "thinking.cancelled")
                raise
            finally:
                self._active_task = None

    async def _send_image_message(self, text: str, image: bytes) -> str:
        """Analiza una imagen recibida por un canal sin evadir JarvisCore."""
        if not image:
            raise ValueError("La imagen está vacía.")
        log.info("INTENT: JarvisCore.think() con una imagen (%d bytes)", len(image))
        self._remember("user", text)
        self.events.publish(Event("message.user", {"text": text, "has_image": True}))
        self._set(JarvisState.THINKING, "thinking.started")
        try:
            reply = await self._core.think(text, images=[image])
        except Exception:
            self._set(JarvisState.ERROR, "error.occurred", error="No se pudo analizar la imagen.")
            raise
        self._remember("assistant", reply)
        self.events.publish(Event("message.assistant", {"text": reply}))
        self._set(JarvisState.IDLE, "thinking.finished")
        return reply

    def _on_tts_word(self, word: str) -> None:
        self.events.publish(Event("speaking.word", {"word": word}))

    async def speak_only(self, text: str) -> None:
        """Habla sin pasar por `core.think()` — para utterances que no son
        turnos de conversación real (el saludo de la wake word, un
        resultado de automatización). Sigue pasando por este controller
        (estado + eventos) en vez de que la GUI le hable directo al
        `TextToSpeechProvider`."""
        if self._speak is None:
            return
        self._set(JarvisState.SPEAKING, "speaking.started")
        try:
            await self._speak(text, self._on_tts_word)
        except Exception:  # noqa: BLE001
            self.events.publish(Event("speaking.failed", {}))
        self._set(JarvisState.IDLE, "speaking.finished")

    async def barge_in(self) -> bool:
        """Interrumpe a JARVIS mientras habla (barge-in).

        Si JARVIS está en SPEAKING, detiene el TTS, transiciona a
        INTERRUPTED y retorna True. Si no está hablando, es un no-op
        y retorna False.

        La GUI o el voice loop llaman esto cuando detectan que el usuario
        empezó a hablar mientras JARVIS estaba reproduciendo audio.
        """
        if self._state.status.state != JarvisState.SPEAKING:
            return False

        log.info("BARGE-IN: interrumpiendo TTS")
        self._set(JarvisState.INTERRUPTED, "speaking.interrupted")
        return True

    def confirm_action(self, request_id: str) -> None:
        if self._confirmation is not None:
            self._confirmation.resolve(request_id, True)

    def cancel_action(self, request_id: str) -> None:
        if self._confirmation is not None:
            self._confirmation.resolve(request_id, False)

    async def _on_tool_start(self, name: str, parameters: dict) -> None:
        state = JarvisState.VISION if name == "analizar_pantalla" else JarvisState.EXECUTING_TOOL
        event = "vision.started" if name == "analizar_pantalla" else "tool.started"
        self._set(state, event, tool=name, parameters=parameters)

    async def _on_tool_finished(self, name: str, success: bool, result: str) -> None:
        event = "vision.finished" if name == "analizar_pantalla" else "tool.finished"
        # `_on_tool_start` mueve el estado a EXECUTING_TOOL/VISION pero nada
        # lo devolvía a THINKING — `send_message` se queda ahí atrapado
        # (executing_tool -> speaking no es una transición válida) y
        # explota al intentar hablar la respuesta. Verificado en vivo: todo
        # turno de voz que usara una tool (abrir una app, analizar_pantalla)
        # crasheaba acá y JARVIS nunca hablaba ni volvía a IDLE.
        self._set(JarvisState.THINKING, "tool.returned_to_thinking", tool=name)
        self.events.publish(Event(event, {"tool": name, "success": success, "result": result}))

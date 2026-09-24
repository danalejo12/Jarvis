from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import webview

import psutil

from app.agent.planner import is_build_request, is_debug_request
from app.agent.runtime import AgentRuntime
from app.agent.task import Task, TaskStatus
from app.agents.specs import AGENT_SPECS
from app.application.controller import ApplicationController
from app.application.events import Event
from app.application.state import JarvisState
from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.automation.storage import list_automations
from app.core.startup_service import StartupService
from app.core.config import Settings
from app.core.logging_setup import get_logger
from app.interfaces.stt_provider import SpeechToTextProvider
from app.knowledge.galaxy import GalaxyBuilder

#: Tipos de procedencia que corresponden a un archivo real del disco. Un nodo
#: que salió de una conversación o de una inferencia no tiene nada que abrir.
_OPENABLE_SOURCE_TYPES = frozenset({"document", "code", "vault_note"})

#: Extensiones que la galaxia puede abrir. Es una allow-list, no una
#: deny-list: `os.startfile` sobre un ejecutable lo corre, y enumerar lo
#: peligroso siempre deja algo afuera.
_OPENABLE_SUFFIXES = frozenset({
    ".md", ".markdown", ".mdx", ".txt", ".text", ".log", ".rst",
    ".json", ".jsonl", ".csv", ".tsv", ".pdf", ".docx", ".xlsx", ".xlsm",
    ".py", ".js", ".ts", ".java", ".go", ".rs", ".c", ".cpp", ".cs",
    ".rb", ".php", ".sql", ".html", ".css", ".yml", ".yaml", ".toml",
})
from app.interfaces.tts_provider import TextToSpeechProvider
from app.knowledge.services import KnowledgeServices
from app.memory.vault import ObsidianVault
from app.opencode.manager import OpenCodeManager
from app.security.file_policy import FileAccessPolicy
from app.ui.gui_confirmation import GuiConfirmationProvider
from app.ui.hotkey import DEFAULT_COMBO, GlobalHotkeyListener
from app.ui.tray import JarvisTray
from app.voice.wake_word import is_greeting_only
from app.workflows.history import WorkflowHistory
from app.workflows.storage import WorkflowStore

STATIC_DIR = Path(__file__).parent / "static"

log = get_logger("ui")

# Traduce JarvisState (app/application/state.py, dueño único del estado
# real) al vocabulario que ya entiende el frontend — la GUI nunca decide ni
# valida un estado por su cuenta, solo lo traduce para mostrarlo.
_STATE_MAP = {
    JarvisState.IDLE: "idle",
    JarvisState.LISTENING: "listening",
    JarvisState.THINKING: "thinking",
    JarvisState.EXECUTING_TOOL: "executing",
    JarvisState.VISION: "vision",
    JarvisState.SPEAKING: "speaking",
    JarvisState.ERROR: "error",
    JarvisState.OFFLINE: "offline",
    JarvisState.WAKE_DETECTED: "listening",
    JarvisState.INTERRUPTED: "listening",
}

_LEVEL_PUSH_INTERVAL_S = 0.05  # ~20fps — de sobra para una animación de waveform
_MIC_LEVEL_GAIN = 4.0  # heurística: el RMS de una voz normal rara vez pasa ~0.25

# Fase Mission Control: todos los eventos que AgentRuntime publica de
# verdad (ver app/agent/runtime.py::_publish) — se suscribe uno por uno en
# vez de un wildcard "*" para no capturar por accidente eventos de chat
# ajenos a una tarea (EventBus solo soporta "*" exacto, no prefijos).
_TASK_EVENT_TYPES = (
    "task.created",
    "task.started",
    "task.state_changed",
    "task.tool_started",
    "task.tool_finished",
    "task.confirmation_pending",
    "task.confirmation_resolved",
    "task.loop_detected",
    "task.retrying",
    "task.timeout",
    "task.cancelled",
    "task.completed",
    "task.failed",
    # Sprint de Reliability: WAITING_INPUT — pregunta real pausando la tarea
    # y respuesta real retomándola (ver AgentRuntime.provide_input).
    "task.waiting_input",
    "task.input_received",
    # Fase Autonomous Engineering Loop: Planner/ErrorAnalyzer/RecoveryEngine/
    # VerificationEngine, mismo criterio — cada uno es una señal real ya
    # publicada por AgentRuntime, nunca inventada acá.
    "plan.created",
    "plan.updated",
    "plan.step_started",
    "plan.step_completed",
    "plan.step_failed",
    "error.detected",
    "error.analyzed",
    "recovery.started",
    "recovery.attempted",
    "recovery.completed",
    "verification.started",
    "verification.completed",
)

_ACTIVITY_LIMIT = 200

# Mismos valores que TaskStatus (app/agent/task.py) salvo los tres estados
# terminales — usado por la bandeja para saber si "Pausar/detener tarea"
# debe estar habilitado.
_ACTIVE_TASK_STATUSES = {
    "pending", "analyzing", "planning", "executing",
    "testing", "debugging", "verifying", "waiting_confirmation", "waiting_input",
}


class JarvisWindow:
    """Capa de vista/presentación de la GUI de escritorio (Fase 12
    Definitiva): arma el puente Python↔JS de pywebview, corre un loop de
    asyncio persistente en un hilo de fondo, y traduce eventos de la UI en
    llamadas a `ApplicationController` — nunca llama a `JarvisCore`, a
    Voice o a Vision directamente. Todo cambio de estado o mensaje que
    llega a la UI viene de suscribirse a `ApplicationController.events`
    (`EventBus`), no de que esta clase decida el estado por su cuenta.

    Lo que sigue viviendo acá (a propósito, son detalles de hardware/UI que
    el controller no debe poseer): la grabación de audio en sí
    (push-to-talk / escucha continua), la ventana pywebview, el ícono de
    bandeja, el listener de hotkey.
    """

    def __init__(
        self,
        controller: ApplicationController,
        stt: SpeechToTextProvider | None,
        tts: TextToSpeechProvider | None,
        push_to_talk_key: str,
        confirmation: GuiConfirmationProvider | None = None,
        settings_summary: list[dict[str, Any]] | None = None,
        debug: bool = False,
        automation_engine: AutomationEngine | None = None,
        continuous_listener: ContinuousListener | None = None,
        wake_word: str = "jarvis",
        settings: Settings | None = None,
        vault: ObsidianVault | None = None,
        minimize_to_tray: bool = True,
        global_hotkey: str = DEFAULT_COMBO,
        agent_runtime: AgentRuntime | None = None,
        start_hidden: bool = False,
        startup_service: StartupService | None = None,
        knowledge: KnowledgeServices | None = None,
        opencode_manager: OpenCodeManager | None = None,
    ) -> None:
        self._controller = controller
        self._controller.on_toggle_listening_mode = self.toggle_listening
        self._controller.on_open_window = self._activate_window
        # Fase E (Desktop Access): ApplicationController es el único punto
        # de entrada real para tray/hotkey/instancia-única/quick-command —
        # todos estos hooks apuntan al mismo puñado de métodos concretos de
        # acá abajo, sin lógica duplicada entre ellos.
        self._controller.on_show_window = self._activate_window
        self._controller.on_hide_window = self._hide_window
        self._controller.on_toggle_window = self._toggle_window
        self._controller.on_focus_window = self._activate_window
        self._controller.on_open_settings = lambda: self._show_panel_from_tray("config")
        self._controller.on_new_chat = self._on_new_chat
        self._controller.on_start_task = self.start_task
        self._controller.on_cancel_task = self.cancel_current_task
        self._controller.on_get_current_task = self.get_current_task
        self._controller.on_restart = self.restart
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
        # Fase 12 Definitiva: settings/vault opcionales, solo para alimentar
        # los paneles informativos (proveedores, memoria, hardware) — nunca
        # afectan el ciclo cerebro/voz, que sigue funcionando igual sin
        # ninguno de los dos (ej. en los tests existentes).
        self._settings = settings
        self._vault = vault
        self._net_sample: tuple[float, int] | None = None
        self._listening_enabled = False
        self._listen_stop_event = threading.Event()
        # Evita que el push-to-talk (tecla) y la escucha continua (botón de
        # micrófono) graben del micrófono al mismo tiempo si el usuario usa
        # ambos modos — el micrófono es un recurso compartido.
        self._mic_lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._window: webview.Window | None = None
        self._window_loaded_once = False
        self._last_level_push = 0.0
        self._background_tasks: list[asyncio.Task] = []
        self._minimize_to_tray = minimize_to_tray
        self._global_hotkey = global_hotkey
        self._tray: JarvisTray | None = None
        self._hotkeys: GlobalHotkeyListener | None = None
        # Sprint de Reliability (HIDE != EXIT): distingue "el usuario clickeó
        # la X / pidió minimizar" (debe ocultar) de "estamos cerrando JARVIS
        # de verdad" (debe dejar pasar el cierre nativo). Sin esto, `Salir`
        # de la bandeja llamaba a `window.destroy()`, que dispara el MISMO
        # evento nativo `closing` que intercepta un click en la X —
        # `_on_window_closing` cancelaba el cierre real (`minimize_to_tray`
        # seguía en `True`) y `webview.start()` nunca retornaba: el proceso
        # quedaba colgado, sin ventana, sin bandeja, sin hotkey, sin loop —
        # un "zombie" invisible en vez de terminar. Reproducido en vivo
        # contra una ventana pywebview real antes de este fix.
        self._exiting = False
        # Sprint de Reliability: único punto real de "inicio con Windows" —
        # GUI y voz (`is_debug_request`-style routing en los loops de voz,
        # ver `configurar_inicio_automatico`) pasan ambos por acá, nunca por
        # `app.core.autostart`/el registro directamente.
        self._startup_service = startup_service or StartupService()
        # Knowledge Galaxy (Fase 3). Opcional, igual que `vault`/`settings`:
        # sin capa de conocimiento el panel se muestra vacío y explica por
        # qué, en vez de que la ventana entera se niegue a arrancar.
        self._knowledge = knowledge
        self._galaxy = (
            GalaxyBuilder(knowledge.graph, embeddings=knowledge.embeddings)
            if knowledge is not None
            else None
        )
        # OpenCode Autonomous Worker (Fase 13): UNA sola instancia
        # compartida entre la tool de chat (`OpenCodeStartTool`, armada con
        # este mismo manager en `main.py`) y el panel de la GUI — antes
        # `oc_start_session`/`oc_cancel_session`/etc. instanciaban un
        # `OpenCodeManager()` nuevo en cada llamada, así que la bandeja
        # `_processes` (los `Popen` reales) nunca coincidía entre una
        # llamada y la siguiente y "Detener" nunca mataba nada de verdad.
        self._opencode_manager = opencode_manager
        # Fase E (Desktop Access): "iniciar en segundo plano" — si está
        # activo, la ventana se queda oculta incluso después de cargar
        # (tray + servicios arrancan igual) hasta que el usuario la pide
        # desde la bandeja/hotkey/instancia-única. Fase G: la ventana
        # ahora SIEMPRE se crea oculta (ver `run()`/`_on_window_loaded`),
        # así que arranca en `False` sin importar `start_hidden` — se
        # vuelve `True` recién cuando `_activate_window()` la muestra de
        # verdad, nunca antes de que la página haya cargado.
        self._start_hidden = start_hidden
        self._window_visible = False

        # Mission Control (Fase GUI): AgentRuntime es opcional a propósito
        # (tests existentes construyen JarvisWindow sin él) — sin runtime,
        # start_task/cancel_current_task/get_current_task/get_recent_tasks
        # devuelven estados vacíos/honestos en vez de fallar.
        self._agent_runtime = agent_runtime
        self._current_task_id: str | None = None
        # Feed acotado (Home/Terminal): nunca crece sin límite — se recorta
        # al insertar, no se re-renderiza todo el historial en cada evento.
        self._activity: list[dict[str, Any]] = []

        # Única fuente de cambios de estado/mensajes hacia la UI: reaccionar
        # a lo que publica el controller, nunca decidirlo acá.
        self._controller.events.subscribe("state.changed", self._on_state_changed)
        self._controller.events.subscribe("message.user", self._on_message_user)
        self._controller.events.subscribe("message.assistant", self._on_message_assistant)
        self._controller.events.subscribe("message.system", self._on_message_system)
        self._controller.events.subscribe("message.automation", self._on_message_automation)
        self._controller.events.subscribe("speaking.word", self._on_speaking_word)
        # tool.*/vision.* (Fase Mission Control): ApplicationController ya
        # los publicaba desde la migración a Desktop Architecture — acá se
        # traducen a burbuja de chat (rol "tool") + entrada de actividad,
        # sin agregar nada nuevo del lado del backend.
        self._controller.events.subscribe("tool.started", self._on_tool_event)
        self._controller.events.subscribe("tool.finished", self._on_tool_event)
        self._controller.events.subscribe("vision.started", self._on_tool_event)
        self._controller.events.subscribe("vision.finished", self._on_tool_event)
        for _tipo in _TASK_EVENT_TYPES:
            self._controller.events.subscribe(_tipo, self._on_task_event)
        # Sub-estados de voz (Fase G): traducen 1:1 a un único push
        # "voiceStage" — nunca se inventa texto acá, `text` (si viene) es
        # siempre lo que Whisper transcribió de verdad.
        self._controller.events.subscribe("voice.audio_detected", self._on_voice_stage)
        self._controller.events.subscribe("voice.transcribing", self._on_voice_stage)
        self._controller.events.subscribe("voice.transcription_empty", self._on_voice_stage)
        self._controller.events.subscribe("voice.transcription_ready", self._on_voice_stage)
        # OpenCode (Fase 13): publicado por `OpenCodeManager` en cada
        # cambio de estado de una sesión — ver `_on_opencode_status`.
        self._controller.events.subscribe("opencode.session_status", self._on_opencode_status)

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
            # Fase G (Voice UX / STT Feedback — diagnóstico de "se traba"):
            # SIEMPRE se crea oculta, sin importar `_start_hidden`. Medido
            # en vivo con CDP real: WebView2 puede tardar bastantes segundos
            # en volverse interactivo DESPUÉS de que la ventana ya se ve
            # completa en pantalla — mostrarla antes de tiempo hace que un
            # clic real no haga nada, sensación de "congelado". Se muestra
            # recién en `_on_window_loaded` (evento nativo `events.loaded`
            # de pywebview), nunca antes.
            hidden=True,
        )
        self._window.events.loaded += self._on_window_loaded
        # Minimizar en vez de cerrar (Fase 12 Definitiva): un handler que
        # devuelve False cancela el cierre real de pywebview — se oculta la
        # ventana y JARVIS sigue corriendo en la bandeja. Si el usuario
        # desactivó "minimizar a bandeja", se deja pasar el cierre normal.
        self._window.events.closing += self._on_window_closing
        try:
            self._tray = JarvisTray(
                on_open=self._activate_window,
                on_new_chat=self._controller.new_chat,
                on_start_agent_task=self._start_agent_task_from_tray,
                on_cancel_task=self._controller.cancel_task,
                is_task_active=self._has_active_task,
                on_toggle_listen=self._toggle_listening_from_tray,
                is_listening=lambda: self._listening_enabled,
                on_show_status=lambda: self._show_panel_from_tray("status"),
                on_open_settings=self._controller.open_settings,
                on_restart=self.restart,
                on_exit=self._exit_from_tray,
            )
            self._tray.run_detached()
        except Exception:
            log.warning("No se pudo iniciar el ícono de bandeja — JARVIS sigue funcionando sin él.", exc_info=True)
            self._tray = None

        try:
            self._hotkeys = GlobalHotkeyListener(self._global_hotkey, self._trigger_hotkey)
            self._hotkeys.start()
        except Exception:
            log.warning("No se pudo registrar el hotkey global '%s'.", self._global_hotkey, exc_info=True)
            self._hotkeys = None

        webview.start(self._start_backend, debug=self._debug)

    # --- ciclo de vida del backend (hilo de fondo que arranca pywebview) ---

    def _start_backend(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        if self._confirmation is not None:
            self._confirmation.attach(self._window, self._loop)

        # Los pushes iniciales ("ready"/"promptAutostart") y mostrar la
        # ventana NO pasan por acá — `webview.start(func, ...)` arranca
        # `func` (este método) en paralelo a la creación real de la
        # ventana, antes de que la página haya cargado. Empujar UI en ese
        # momento puede perderse en silencio. Todo eso vive en
        # `_on_window_loaded`, atado al evento nativo `events.loaded`.

        self._background_tasks.append(self._loop.create_task(self._controller.start()))
        if self._stt is not None:
            self._background_tasks.append(self._loop.create_task(self._voice_loop()))
        if self._continuous_listener is not None and self._stt is not None:
            self._background_tasks.append(self._loop.create_task(self._wake_word_loop()))
        if self._automation_engine is not None:
            self._background_tasks.append(self._loop.create_task(self._automation_engine.run_forever()))

        self._loop.run_forever()

    def _on_window_loaded(self) -> None:
        """Se dispara una sola vez, cuando WebView2 terminó de cargar la
        página de verdad (`events.loaded`, nativo de pywebview) — recién acá
        es seguro empujar estado inicial y mostrar la ventana. Medido en
        vivo con CDP real (Fase G, diagnóstico de "se traba"): mostrar la
        ventana antes de este punto deja una ventana visualmente completa
        pero que no reacciona a clics reales todavía — hasta ~17s de
        diferencia bajo carga en esta máquina — exactamente la sensación de
        "congelado" reportada.

        `_window_loaded_once` (verificado en vivo): `events.loaded` de
        pywebview no está garantizado a disparar una sola vez por proceso —
        si dispara de nuevo, este método se reejecutaba entero, incluido el
        push de `promptAutostart`, reabriendo ese modal sobre una sesión ya
        en uso y bloqueando cualquier confirmación real detrás suyo (mismo
        z-index, pero más abajo en el DOM → gana el pointer-events). Un
        guard simple evita que el prompt de autostart se muestre más de una
        vez por proceso pase lo que pase con el evento nativo."""
        if self._window_loaded_once:
            return
        self._window_loaded_once = True
        self._push(
            "ready",
            {
                "pushToTalkKey": self._push_to_talk_key,
                "voiceEnabled": self._stt is not None and self._tts is not None,
                "wakeWordEnabled": self._continuous_listener is not None and self._stt is not None,
                "wakeWord": self._wake_word,
                "settings": self._settings_summary,
                "globalHotkey": self._global_hotkey,
            },
        )
        if not self._ui_state().get("autostart_prompted", False):
            self._push("promptAutostart")
        if not self._start_hidden:
            self._activate_window()

    def start_voice_loops(self) -> None:
        """Arranca los loops de voz (push-to-talk + wake word) una vez que
        los proveedores de voz terminan de cargar en segundo plano (ver
        `main._init_voice_providers`, que corre en un hilo separado para no
        bloquear el arranque de la GUI — Whisper tarda ~10-20s).

        Verificado en vivo: `_start_backend` evalúa `self._stt`/
        `self._continuous_listener` UNA sola vez, al arrancar la ventana —
        en ese momento todavía son `None` porque la carga en background
        recién termina segundos después. Sin este método, los loops de voz
        nunca se agendaban y la voz quedaba muerta toda la sesión aunque
        los proveedores terminaran de cargar bien. Se llama desde el hilo
        de `_init_voice_providers`, así que agenda en el loop real vía
        `call_soon_threadsafe` en vez de crear las tasks directo."""
        if self._loop is None:
            return

        def _schedule() -> None:
            if self._stt is not None:
                self._background_tasks.append(self._loop.create_task(self._voice_loop()))
            if self._continuous_listener is not None and self._stt is not None:
                self._background_tasks.append(self._loop.create_task(self._wake_word_loop()))

        self._loop.call_soon_threadsafe(_schedule)

        self._push(
            "voiceReady",
            {
                "voiceEnabled": self._stt is not None and self._tts is not None,
                "wakeWordEnabled": self._continuous_listener is not None and self._stt is not None,
            },
        )
        # Voice Intelligence: si el usuario pidió escucha continua desde el
        # arranque (VOICE_AUTO_LISTEN=true), la prendemos apenas la voz está
        # lista — sin esto, tendría que hacer clic en el micrófono a mano
        # cada sesión para tener una conversación fluida sin repetir la wake
        # word en cada turno (ver _wake_word_loop).
        if self._settings is not None and self._settings.voice_auto_listen and self._continuous_listener is not None:
            self.toggle_listening(True)

    def shutdown(self) -> None:
        """Cierre ordenado: cancela toda tarea de fondo (voz, wake word,
        motor de automatizaciones), para el hotkey global y el ícono de
        bandeja, y detiene el loop. Llamado desde el cierre real de la
        ventana o "Salir" en la bandeja — antes de esto, cerrar la ventana
        simplemente abandonaba estas tareas sin cancelarlas.

        Marca `_exiting = True` — es la ÚNICA señal real de "esto es un
        cierre intencional", para que `_on_window_closing` no vuelva a
        interceptarlo como si fuera un click en la X (ver comentario en
        `__init__`)."""
        self._exiting = True
        if self._hotkeys is not None:
            self._hotkeys.stop()
        if self._tray is not None:
            self._tray.stop()
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(self._controller.stop()))
        for task in self._background_tasks:
            self._loop.call_soon_threadsafe(task.cancel)
        self._loop.call_soon_threadsafe(self._loop.stop)

    # --- bandeja del sistema y hotkey global (Fase E: Desktop Access) ------
    # Estos callbacks corren en el hilo de pystray/pynput/el socket de
    # instancia única, no en el loop de asyncio — por eso todo lo que toca
    # `_loop` pasa por call_soon_threadsafe, mismo patrón que el resto del
    # archivo. Todos pasan por el controller, nunca ejecutan lógica de
    # negocio acá. `_activate_window`/`_hide_window`/`_toggle_window` son
    # la ÚNICA implementación real de mostrar/ocultar/enfocar la ventana —
    # tray, hotkey, instancia única y `ApplicationController.show_window()`
    # apuntan todos acá, ninguno la reimplementa por su cuenta.

    def _on_window_closing(self) -> bool | None:
        if self._exiting:
            # Cierre intencional (`shutdown()` ya corrió — Salir de la
            # bandeja, o este mismo handler cerrando de verdad más abajo) —
            # nunca lo volvemos a interceptar como si fuera un click en la X.
            return None
        if self._minimize_to_tray and self._window is not None:
            self._hide_window()
            return False  # cancela el cierre real de pywebview
        self.shutdown()
        return None  # deja pasar el cierre normal

    def _activate_window(self) -> None:
        """Restaura (si estaba minimizada), muestra y enfoca la ventana
        real. `Window.show()` de pywebview por sí solo NO alcanza para
        des-minimizar (verificado en vivo: deja la ventana con
        WindowState=Minimized aunque Show()+Activate() se hayan llamado) —
        `Window.restore()` (WindowState=Normal, vía Invoke al hilo de UI
        correcto) es lo que de verdad la recupera."""
        if self._window is None:
            return
        try:
            self._window.restore()
        except Exception:
            log.debug("No se pudo restaurar la ventana (¿no estaba minimizada?).", exc_info=True)
        try:
            self._window.show()
        except Exception:
            log.debug("No se pudo mostrar/enfocar la ventana.", exc_info=True)
        self._window_visible = True

    def _hide_window(self) -> None:
        if self._window is not None:
            try:
                self._window.hide()
            except Exception:
                log.debug("No se pudo ocultar la ventana.", exc_info=True)
        self._window_visible = False

    def _toggle_window(self) -> None:
        """Único llamante real: `_trigger_hotkey` (vía
        `ApplicationController.toggle_window`) — el hotkey global es la
        forma de traer JARVIS al frente sin importar qué app tenga el foco,
        así que al mostrar la ventana prende también la escucha continua de
        una: si el usuario ya se tomó el trabajo de invocar el hotkey, es
        porque quiere hablarle, no clickear el micrófono aparte."""
        if self._window_visible:
            self._hide_window()
        else:
            self._activate_window()
            if self._continuous_listener is not None and self._stt is not None:
                self.toggle_listening(True)

    def _show_panel_from_tray(self, panel: str) -> None:
        self._activate_window()
        self._push("showPanel", panel)

    def _start_agent_task_from_tray(self) -> None:
        """"Iniciar tarea de agente" de la bandeja no puede escribir la
        descripción por el usuario — lo real que puede hacer es llevarlo al
        chat con el modo Agente ya activado y el campo de texto listo, en
        vez de inventar una tarea vacía."""
        self._activate_window()
        self._push("showPanel", "chat")
        self._push("activateAgentComposer")

    def _toggle_listening_from_tray(self) -> None:
        self._controller.toggle_listening_mode(None)

    def _exit_from_tray(self) -> None:
        self.shutdown()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                log.debug("La ventana ya estaba cerrada al salir desde la bandeja.", exc_info=True)

    def _trigger_hotkey(self) -> None:
        self._controller.toggle_window()

    def _on_new_chat(self) -> None:
        self._push("clearChat")

    def _has_active_task(self) -> bool:
        task = self.get_current_task()
        return task is not None and task["status"] in _ACTIVE_TASK_STATUSES

    def restart(self) -> None:
        """Relanza JARVIS con el mismo comando de arranque (empaquetado:
        JARVIS.exe; en desarrollo: el mismo intérprete + main.py --gui) y
        cierra esta instancia — el nuevo proceso adquiere la instancia
        única apenas ésta libera el puerto en `shutdown()`."""
        import subprocess

        try:
            subprocess.Popen(self._restart_argv())
        except Exception:
            log.exception("No se pudo lanzar el nuevo proceso de JARVIS para reiniciar.")
            return
        self._exit_from_tray()

    @staticmethod
    def _restart_argv() -> list[str]:
        if getattr(sys, "frozen", False):
            return [sys.executable]
        main_py = Path(__file__).resolve().parents[2] / "main.py"
        return [sys.executable, str(main_py), "--gui"]

    # --- helpers para hablar con la UI ---

    def _push(self, event: str, payload: Any = None) -> None:
        if self._window is None:
            return
        script = f"window.jarvisUI.dispatch({json.dumps(event)}, {json.dumps(payload)})"
        try:
            self._window.evaluate_js(script)
        except Exception:
            log.debug("No se pudo actualizar la UI (¿ventana cerrada?)", exc_info=True)

    def _add_message(self, role: str, text: str, name: str | None = None) -> None:
        payload: dict[str, Any] = {"role": role, "text": text}
        if name is not None:
            payload["name"] = name
        self._push("message", payload)

    # --- suscriptor de ApplicationController.events: única fuente de
    # cambios de estado/mensajes que le llegan a la UI ----------------------

    def _on_state_changed(self, event: Event) -> None:
        status = event.payload["status"]
        name = _STATE_MAP.get(status.state, "idle")
        detail = None
        if status.state in (JarvisState.EXECUTING_TOOL, JarvisState.VISION):
            detail = status.metadata.get("tool")
        elif status.state == JarvisState.ERROR:
            detail = status.metadata.get("error")
        self._push("state", {"name": name, "detail": detail})

    def _on_message_user(self, event: Event) -> None:
        self._add_message("user", event.payload["text"])

    def _on_message_assistant(self, event: Event) -> None:
        self._add_message("assistant", event.payload["text"])

    def _on_message_system(self, event: Event) -> None:
        self._add_message("system", event.payload["text"])

    def _on_message_automation(self, event: Event) -> None:
        self._add_message("automation", event.payload["text"], name=event.payload.get("name"))

    def _on_speaking_word(self, event: Event) -> None:
        self._push("ttsWord", {"word": event.payload["word"]})

    def _on_voice_stage(self, event: Event) -> None:
        payload: dict[str, Any] = {"stage": event.type.removeprefix("voice.")}
        text = event.payload.get("text")
        if text is not None:
            payload["text"] = text
        self._push("voiceStage", payload)

    def _on_tool_event(self, event: Event) -> None:
        payload = event.payload
        tool_name = payload.get("tool", "?")
        entry: dict[str, Any] = {"ts": event.timestamp.isoformat(), "type": event.type, "tool": tool_name}
        if event.type.endswith(".started"):
            entry["parameters"] = payload.get("parameters", {})
        else:
            entry["success"] = payload.get("success")
            entry["result"] = payload.get("result")
            estado = "OK" if payload.get("success") else "ERROR"
            self._add_message("tool", f"{tool_name} → {estado}: {payload.get('result', '')}", name=tool_name)
        self._record_activity(entry)

    def _on_task_event(self, event: Event) -> None:
        payload = event.payload
        task_id = payload.get("task_id")
        entry: dict[str, Any] = {"ts": event.timestamp.isoformat(), "type": event.type, **payload}
        self._record_activity(entry)
        if self._agent_runtime is None or task_id != self._current_task_id:
            return
        task = self._agent_runtime.get_task(task_id)
        if task is not None:
            self._push("task", task.to_dict())

    def _record_activity(self, entry: dict[str, Any]) -> None:
        self._activity.append(entry)
        if len(self._activity) > _ACTIVITY_LIMIT:
            del self._activity[: len(self._activity) - _ACTIVITY_LIMIT]
        self._push("activity", entry)

    def _on_mic_level(self, rms: float) -> None:
        # Se llama desde el hilo de audio de sounddevice (~cada 10-30ms) —
        # se autolimita con un chequeo simple de tiempo (sin locks: en el
        # peor caso se pierde/duplica un push, es puramente cosmético) y se
        # traslada al loop de asyncio con call_soon_threadsafe. Esto NO pasa
        # por el controller: es telemetría cruda de hardware, no estado de
        # negocio.
        now = time.monotonic()
        if now - self._last_level_push < _LEVEL_PUSH_INTERVAL_S:
            return
        self._last_level_push = now
        level = min(rms * _MIC_LEVEL_GAIN, 1.0)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._push, "micLevel", {"rms": level})

    # --- entrada de texto ---

    def submit_text(self, text: str) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._handle_text(text), self._loop)

    async def _handle_text(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        try:
            await self._controller.send_message(text, speak=False)
        except Exception:
            log.exception("Error procesando el mensaje")

    # --- quick command (Fase E: Desktop Access) -----------------------------
    # Overlay liviano dentro de la MISMA ventana (Ctrl+K, ver app.js) en vez
    # de una segunda ventana pywebview con su propio bridge — evita
    # "múltiples listeners de hotkey" (el hotkey global ya está tomado por
    # mostrar/ocultar la ventana, ver GLOBAL HOTKEY) y evita duplicar la
    # lógica de envío: un comando rápido es, ni más ni menos, un mensaje
    # normal enviado a `ApplicationController.send_message()` — la MISMA
    # abstracción que usa el compositor principal.

    def quick_command(self, text: str) -> None:
        if self._loop is None:
            return
        self._controller.events.publish(Event("desktop.quick_command", {"text": text}))
        asyncio.run_coroutine_threadsafe(self._handle_text(text), self._loop)

    # --- bucle de voz (push-to-talk); solo corre si hay STT configurado ---

    async def _voice_loop(self) -> None:
        assert self._stt is not None
        recorder = getattr(self._stt, "recorder", None)

        while True:
            if recorder is not None:
                await asyncio.to_thread(recorder.wait_for_key_press)
                # BARGE-IN (Fase 5): si el usuario apretó la tecla mientras
                # JARVIS hablaba, interrumpir el TTS antes de grabar.
                if self._controller.get_state().state == JarvisState.SPEAKING:
                    log.info("VOZ (push-to-talk): barge-in detectado")
                    await self._controller.barge_in()
                    if self._tts is not None:
                        await self._tts.stop()
                await self._controller.start_listening()
                async with self._mic_lock:
                    audio = await asyncio.to_thread(recorder.record_while_held, on_level=self._on_mic_level)
                self._controller.report_transcribing()
                transcript = await self._stt.transcribe(audio)
            else:
                await self._controller.start_listening()
                transcript = await self._stt.listen()

            transcript = transcript.strip()
            if not transcript:
                # Fase G: silencio/ruido/audio no utilizable NUNCA se manda
                # al LLM ni se agrega como mensaje de usuario — solo se
                # avisa a la GUI que no se entendió nada, y se vuelve a
                # escuchar (mismo comportamiento de antes, con la señal que
                # antes faltaba).
                log.info("VOZ (push-to-talk): transcripcion vacia")
                self._controller.report_transcription_empty()
                await self._controller.stop_listening()
                continue
            log.info("VOZ (push-to-talk): transcripcion=%r", transcript)
            self._controller.report_transcription_ready(transcript)
            if self._current_task_is_waiting_input():
                self.provide_task_input(transcript)
                continue
            if self._agent_runtime is not None and self._is_engineering_request(transcript):
                log.info("VOZ: detectado como tarea de ingenieria, despachando a AgentRuntime")
                self._dispatch_voice_task(transcript)
                continue
            try:
                log.info("VOZ: enviando a JarvisCore.think()")
                await self._controller.send_message(transcript, speak=True)
            except Exception:
                log.exception("Error procesando el mensaje de voz")

    # --- activación por voz ("jarvis"); botón de micrófono en la UI ------

    def toggle_listening(self, enabled: bool | None = None) -> None:
        """Prende/apaga la escucha continua (botón de micrófono de la UI).
        Alternativa al push-to-talk para cuando la tecla configurada no
        funciona (hooks de teclado global bloqueados, tecla en conflicto con
        otra app, etc.) — no depende de capturar ninguna tecla.

        Es el hook que `ApplicationController.toggle_listening_mode()`
        invoca — la bandeja y el hotkey global llaman al controller, nunca
        a este método directamente."""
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

            audio = await self._listen_for_utterance()
            if audio.size == 0:
                # Escucha apagada a mitad de la grabación, o el micrófono no
                # devolvió nada (ej. dispositivo desconectado): una pequeña
                # pausa evita un bucle apretado reintentando sin parar.
                await asyncio.sleep(0.1)
                continue

            # BARGE-IN (Fase 5): si el usuario habló mientras JARVIS estaba
            # hablando, interrumpir el TTS antes de procesar lo que dijo.
            if self._controller.get_state().state == JarvisState.SPEAKING:
                log.info("VOZ (wake): barge-in detectado — interrumpiendo TTS")
                await self._controller.barge_in()
                if self._tts is not None:
                    await self._tts.stop()

            self._controller.report_transcribing()
            transcript = (await self._stt.transcribe(audio)).strip()
            log.info("VOZ (mic manual): transcripcion=%r", transcript)
            if not transcript:
                log.info("VOZ (mic manual): transcripcion vacia")
                self._controller.report_transcription_empty()
                continue

            # El usuario ya prendió la escucha a propósito (click en el
            # micrófono / hotkey / bandeja) — es una acción explícita, no
            # escucha pasiva de fondo, así que TODO lo que diga acá va
            # dirigido a JARVIS. Antes se exigía además decir la wake word
            # ("jarvis") dentro de la frase, pero Whisper la transcribe mal
            # con frecuencia ("yarbis", "charbís", etc. — verificado en
            # vivo) y eso hacía que frases reales se descartaran en
            # silencio. `extract_command`/`is_greeting_only` siguen
            # existiendo para un futuro modo de escucha pasiva real.
            # Decir solo la wake word ("jarvis") también cuenta como saludo
            # -- is_greeting_only() por sí sola no lo cubre porque ya no se
            # le pasa "lo que sigue a la wake word" (ver comentario arriba),
            # sino la frase completa, y "jarvis" no está en su lista de
            # muletillas.
            if is_greeting_only(transcript) or transcript.strip(" ,.:;!¿?¡").lower() == self._wake_word.lower():
                log.info("VOZ (mic manual): saludo detectado, esperando comando real")
                await self._controller.stop_listening()
                await self._controller.speak_only("Hola, te escucho.")
                audio = await self._listen_for_utterance()
                if audio.size == 0:
                    await asyncio.sleep(0.1)
                    continue
                self._controller.report_transcribing()
                comando = (await self._stt.transcribe(audio)).strip()
                log.info("VOZ (mic manual): comando tras saludo=%r", comando)
                if not comando:
                    self._controller.report_transcription_empty()
                    continue
            else:
                comando = transcript

            log.info("VOZ (mic manual): comando final=%r", comando)
            self._controller.report_transcription_ready(comando)
            if self._current_task_is_waiting_input():
                self.provide_task_input(comando)
                continue
            if self._agent_runtime is not None and self._is_engineering_request(comando):
                log.info("VOZ: detectado como tarea de ingenieria, despachando a AgentRuntime")
                self._dispatch_voice_task(comando)
                continue
            try:
                log.info("VOZ: enviando a JarvisCore.think()")
                await self._controller.send_message(comando, speak=True)
            except Exception:
                log.exception("Error procesando el comando por voz")

    async def _listen_for_utterance(self) -> np.ndarray:
        assert self._continuous_listener is not None
        self._listen_stop_event.clear()
        loop = self._loop
        assert loop is not None

        def _on_speech_start() -> None:
            loop.call_soon_threadsafe(lambda: loop.create_task(self._controller.start_listening()))
            # Señal real del VAD (ContinuousListener), no una suposición —
            # se llama desde el hilo de audio de sounddevice, por eso no
            # pasa por call_soon_threadsafe (publish() de EventBus ya es
            # thread-safe, mismo motivo que _on_mic_level no lo necesita).
            self._controller.report_audio_detected()

        async with self._mic_lock:
            audio = await asyncio.to_thread(
                self._continuous_listener.record_utterance,
                self._listen_stop_event,
                _on_speech_start,
                self._on_mic_level,
            )
        return audio

    # --- confirmaciones (Fase 5) pedidas desde la UI ---

    def respond_confirmation(self, request_id: str, answer: bool) -> None:
        if answer:
            self._controller.confirm_action(request_id)
        else:
            self._controller.cancel_action(request_id)

    def cancel_confirmation(self, request_id: str) -> None:
        """Tercer botón del modal (CANCEL, Fase Mission Control): a
        diferencia de DENY (negar solo esta acción y seguir), esto niega la
        confirmación en curso Y además corta la tarea de agente activa si
        hay una — "pará todo" en vez de "seguí sin esto". Composición de
        dos llamadas que ya existían, no requiere tocar ApplicationController."""
        self._controller.cancel_action(request_id)
        self.cancel_current_task()

    # --- tareas de agente (Fase Mission Control) — AgentRuntime/ToolRouter
    # existían desde fases anteriores pero nunca estaban conectados a
    # ninguna superficie de usuario; esto es lo que los conecta. -----------

    def start_task(self, description: str) -> dict[str, Any]:
        description = description.strip()
        if self._agent_runtime is None or self._loop is None:
            return {"error": "El motor de agente no está disponible."}
        if not description:
            return {"error": "La descripción de la tarea no puede estar vacía."}
        task = self._agent_runtime.create_task(description)
        self._current_task_id = task.task_id
        self._loop.call_soon_threadsafe(self._spawn_task_run, task)
        return task.to_dict()

    def _spawn_task_run(self, task: Task) -> None:
        assert self._agent_runtime is not None and self._loop is not None
        run = self._loop.create_task(self._agent_runtime.run_task(task))
        self._background_tasks.append(run)

    # --- lanzar tareas de agente por voz (Fase Autonomous Engineering Loop) -
    # "Corregí los errores de mi proyecto" dicho en voz alta usa el MISMO
    # camino voz→ApplicationController→AgentRuntime que ya existía para
    # texto (`start_task`) — la única diferencia real es que acá SÍ se
    # espera el resultado real de la tarea para poder anunciarlo por voz
    # (mismo patrón que `_handle_automation_result`), en vez de dispararla
    # y olvidarse. La voz nunca decide plan/recuperación/verificación —
    # solo dispara la Task real y lee su resultado real al terminar.

    @staticmethod
    def _is_engineering_request(text: str) -> bool:
        """"¿Esto pide una tarea de ingeniería real?" — corregir errores
        (`is_debug_request`) O construir algo nuevo (`is_build_request`,
        Fase 7: "Créame una función..."). Conversación básica ("¿Estás
        ahí?", "¿Qué puedes hacer?") no matchea ninguna de las dos y sigue
        yendo por el chat normal, nunca crea una Task de agente."""
        return is_debug_request(text) or is_build_request(text)

    def _dispatch_voice_task(self, description: str) -> None:
        assert self._agent_runtime is not None and self._loop is not None
        task = self._agent_runtime.create_task(description)
        self._current_task_id = task.task_id
        run = self._loop.create_task(self._run_voice_task(task))
        self._background_tasks.append(run)

    async def _run_voice_task(self, task: Task) -> None:
        assert self._agent_runtime is not None
        try:
            result = await self._agent_runtime.run_task(task)
        except asyncio.CancelledError:
            return
        resumen = self._task_voice_summary(result)
        try:
            # SPEAKING no es alcanzable desde LISTENING en el StateMachine
            # (mismo motivo que el saludo de la wake word) — la tarea puede
            # terminar mientras el loop de voz ya está escuchando la
            # próxima frase.
            await self._controller.stop_listening()
            await self._controller.speak_only(resumen)
        except Exception:
            log.exception("Error anunciando el resultado de una tarea de agente por voz")

    @staticmethod
    def _task_voice_summary(task: Task) -> str:
        if task.status == TaskStatus.COMPLETED:
            if task.verification is not None:
                return f"Listo. {task.verification.get('reason', 'La tarea se completó y quedó verificada.')}"
            return "Listo, la tarea se completó."
        if task.status == TaskStatus.FAILED:
            if task.verification is not None and not task.verification.get("verified"):
                motivo = task.verification.get("reason", "no pude completarla.")
            else:
                motivo = task.errors[-1] if task.errors else "no pude completarla."
            return f"No pude terminar la tarea: {motivo}"
        if task.status == TaskStatus.CANCELLED:
            return "Cancelé la tarea."
        return "La tarea quedó en un estado inesperado."

    def cancel_current_task(self) -> bool:
        if self._agent_runtime is None or self._current_task_id is None or self._loop is None:
            return False
        self._loop.call_soon_threadsafe(self._agent_runtime.cancel_task, self._current_task_id)
        return True

    def provide_task_input(self, text: str) -> bool:
        """Retoma la tarea actual desde `WAITING_INPUT` con la respuesta
        real que el usuario escribió/dijo — único punto de entrada real
        (mismo criterio que `cancel_current_task`: siempre sobre
        `self._current_task_id`, nunca un segundo camino paralelo)."""
        if self._agent_runtime is None or self._current_task_id is None or self._loop is None:
            return False
        self._loop.call_soon_threadsafe(self._agent_runtime.provide_input, self._current_task_id, text)
        return True

    def _current_task_is_waiting_input(self) -> bool:
        """Real (no especulativo): si la tarea actual está de verdad en
        `WAITING_INPUT`, el próximo turno de voz/texto es la respuesta a
        esa pregunta, no un mensaje de chat nuevo ni una tarea nueva."""
        if self._agent_runtime is None or self._current_task_id is None:
            return False
        task = self._agent_runtime.get_task(self._current_task_id)
        return task is not None and task.status == TaskStatus.WAITING_INPUT

    def get_current_task(self) -> dict[str, Any] | None:
        if self._agent_runtime is None or self._current_task_id is None:
            return None
        task = self._agent_runtime.get_task(self._current_task_id)
        return task.to_dict() if task is not None else None

    def get_recent_tasks(self) -> list[dict[str, Any]]:
        if self._agent_runtime is None:
            return []
        return [task.to_dict() for task in reversed(self._agent_runtime.list_tasks())][:20]

    def get_recent_activity(self) -> list[dict[str, Any]]:
        return list(self._activity)

    def list_workspace_files(self, path: str = "") -> dict[str, Any]:
        """Explorador de archivos real y de solo lectura (Fase Mission
        Control): reusa la MISMA configuración de `FileAccessPolicy` que
        `ListDirectoryTool` ya usa en `_build_jarvis_core` (main.py) — no
        inventa una segunda política con reglas distintas. Sin `settings`
        (ej. tests), devuelve un estado vacío honesto en vez de fallar."""
        if self._settings is None:
            return {"path": path, "entries": [], "error": "El explorador de archivos no está disponible."}
        policy = FileAccessPolicy.from_settings(self._settings)
        objetivo = path or str(self._settings.workspace_path)
        try:
            resuelto = policy.resolve(objetivo)
        except PermissionError as exc:
            return {"path": path, "entries": [], "error": str(exc)}
        if not resuelto.is_dir():
            return {"path": str(resuelto), "entries": [], "error": f"'{resuelto}' no es una carpeta válida."}
        try:
            entradas = sorted(resuelto.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as exc:
            return {"path": str(resuelto), "entries": [], "error": str(exc)}
        return {
            "path": str(resuelto),
            "parent": str(resuelto.parent) if resuelto.parent != resuelto else None,
            "entries": [{"name": p.name, "is_dir": p.is_dir()} for p in entradas],
        }

    def set_tool_enabled(self, name: str, enabled: bool) -> None:
        router = self._controller.core.tool_router
        if enabled:
            router.enable(name)
        else:
            router.disable(name)

    # --- automatizaciones (Fase 8) ---

    async def _handle_automation_result(self, automation: Automation, resultado: str) -> None:
        self._controller.events.publish(
            Event("message.automation", {"text": resultado, "name": automation.name})
        )
        try:
            await self._controller.speak_only(resultado)
        except Exception:
            log.exception("Error reproduciendo el resultado de una automatización por voz")

    # --- OpenCode Autonomous Worker (Fase 13) ---------------------------

    def _on_opencode_status(self, event: Event) -> None:
        """Avisa cuando una sesión opencode termina — todo el sentido de
        dejarla "trabajando sola por horas" es no tener que ir a
        preguntarle a JARVIS si ya terminó. Solo los estados TERMINALES
        generan aviso: "running"/"created" ya se confirman al toque en el
        ToolResult de `opencode_iniciar` o en el panel de la GUI, así que
        repetirlos acá sería ruido.

        Corre en el mismo loop que publica el evento (`OpenCodeManager`
        agenda su monitor con `call_soon_threadsafe` sobre `self._loop`, ver
        `oc_start_session`), así que programar `_speak_opencode_result` acá
        con `create_task` no cruza threads."""
        data = event.payload
        estado = data.get("status")
        if estado not in ("completed", "failed", "cancelled"):
            return
        etiqueta = {"completed": "terminó", "failed": "falló", "cancelled": "fue cancelada"}[estado]
        tarea = (data.get("task") or "")[:120]
        detalle = data.get("result_summary") or data.get("error") or "(sin más detalle)"
        texto = f"opencode {etiqueta} — sesión {data.get('session_id', '?')}: {tarea}\n{detalle}"
        self._controller.events.publish(Event("message.automation", {"text": texto, "name": "opencode"}))
        if self._loop is not None:
            self._loop.create_task(self._speak_opencode_result(texto))

    async def _speak_opencode_result(self, texto: str) -> None:
        try:
            await self._controller.speak_only(texto)
        except Exception:
            log.exception("Error reproduciendo por voz el resultado de una sesión opencode")

    # --- paneles informativos (Fase 12 Definitiva): _Api.get_*() los llama
    # bajo demanda desde JS (setInterval o al abrir la sección del sidebar).
    # Todos reusan servicios ya existentes vía `self._controller.core`
    # (acceso de solo lectura, ver ApplicationController.core) — nada de
    # datos inventados: si algo no se puede obtener honestamente, se
    # devuelve vacío/"N/A".

    def get_provider_status(self) -> list[dict]:
        return self._controller.get_provider_status()

    def get_system_status(self) -> list[dict]:
        core = self._controller.core
        return [
            {"label": "Core", "ok": core is not None},
            {"label": "Voz", "ok": self._stt is not None and self._tts is not None},
            {"label": "Visión", "ok": "analizar_pantalla" in core.tools},
            {"label": "Memoria", "ok": self._vault is not None},
            {"label": "Herramientas", "ok": len(core.tools) > 0, "detail": str(len(core.tools))},
            {"label": "Automatización", "ok": self._automation_engine is not None},
            {"label": "Seguridad", "ok": core.has_permission_manager},
        ]

    def get_hardware_metrics(self) -> dict[str, Any]:
        # cpu_percent(interval=None) no bloquea (a diferencia del interval=0.5
        # que usa SystemInfoTool para una lectura puntual) — apropiado acá
        # porque este método se llama repetidamente cada pocos segundos desde
        # la UI, y bloquear el hilo del bridge en cada poll sería costoso.
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        net_kbps = self._sample_network_kbps()
        return {
            "cpu_percent": cpu,
            "ram_percent": mem.percent,
            "gpu_percent": None,  # sin API confiable multi-vendor sin dependencias nuevas — ver docs
            "net_kbps": net_kbps,
        }

    def _sample_network_kbps(self) -> float | None:
        try:
            counters = psutil.net_io_counters()
        except Exception:
            # Sprint de Reliability (Fase 9, crash resilience): "no ocultes
            # excepciones silenciosamente" — antes esto se tragaba sin
            # registrar nada. Métrica de hardware no crítica (panel de
            # System), así que se degrada a None en vez de tirar abajo el
            # panel, pero ahora sí queda registrado.
            log.debug("No se pudo leer psutil.net_io_counters().", exc_info=True)
            return None
        now = time.monotonic()
        total_bytes = counters.bytes_sent + counters.bytes_recv
        if self._net_sample is None:
            self._net_sample = (now, total_bytes)
            return None
        last_time, last_bytes = self._net_sample
        elapsed = now - last_time
        self._net_sample = (now, total_bytes)
        if elapsed <= 0:
            return None
        return round((total_bytes - last_bytes) / elapsed / 1024, 1)

    def get_tools(self) -> list[dict]:
        router = self._controller.core.tool_router
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "risk": tool.risk_level.name,
                "enabled": router.is_enabled(tool.name),
            }
            for tool in self._controller.core.tools.values()
        ]

    def get_memory_summary(self) -> dict[str, list[str]]:
        if self._vault is None:
            return {}
        return {categoria: self._vault.list_notes(categoria) for categoria in self._vault_categories()}

    def _vault_categories(self) -> tuple[str, ...]:
        from app.memory.vault import CATEGORIES

        return CATEGORIES

    def get_automations(self) -> list[dict]:
        if self._vault is None:
            return []
        return [
            {
                "name": automation.name,
                "trigger": automation.trigger,
                "enabled": automation.enabled,
                "last_run": automation.last_run,
            }
            for automation in list_automations(self._vault)
        ]

    async def toggle_automation(self, nombre: str, habilitada: bool) -> str:
        tool = self._controller.core.tools.get("activar_desactivar_automatizacion")
        if tool is None:
            return "La tool de automatizaciones no está disponible."
        result = await tool.execute(nombre=nombre, habilitada=habilitada)
        return str(result.output) if result.success else str(result.error)

    def get_workflows(self) -> list[dict]:
        if self._settings is None:
            return []
        history = WorkflowHistory(self._settings.database_path)
        filas = []
        for workflow in WorkflowStore(self._settings.database_path).list():
            ultima = history.recent(workflow.name, limit=1)
            filas.append(
                {
                    "name": workflow.name,
                    "description": workflow.description,
                    "trigger": workflow.trigger,
                    "enabled": workflow.enabled,
                    "steps": len(workflow.steps),
                    "last_status": ultima[0].status if ultima else None,
                    "last_run": ultima[0].started_at if ultima else None,
                }
            )
        return filas

    async def run_workflow(self, nombre: str) -> None:
        """Botón "Ejecutar" del panel. Va por la tool `ejecutar_workflow`
        del core de la sesión, así que los pasos de riesgo y las
        aprobaciones abren el mismo modal de confirmación que el chat. El
        resultado llega por el canal de avisos de automatizaciones."""
        tool = self._controller.core.tools.get("ejecutar_workflow")
        if tool is None:
            texto = "La tool de workflows no está disponible."
        else:
            result = await tool.execute(nombre=nombre)
            texto = str(result.output or result.error)
        await self._handle_automation_result(Automation(name=f"Workflow {nombre}", trigger="", prompt=""), texto)

    def get_agents(self) -> list[dict]:
        return [
            {"id": spec.id, "name": spec.name, "description": spec.description}
            for spec in AGENT_SPECS.values()
        ]

    # --- autostart (Fase 12 Definitiva) -------------------------------------

    def enable_autostart(self) -> dict[str, Any]:
        return self._startup_service.enable_startup().to_dict()

    def disable_autostart(self) -> dict[str, Any]:
        return self._startup_service.disable_startup().to_dict()

    def is_autostart_enabled(self) -> bool:
        return self._startup_service.is_startup_enabled()

    def _ui_state_path(self) -> Path | None:
        if self._settings is None:
            return None
        return self._settings.log_dir.parent / "ui_state.json"

    def _ui_state(self) -> dict[str, Any]:
        ruta = self._ui_state_path()
        if ruta is None or not ruta.exists():
            return {}
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except Exception:
            log.warning("ui_state.json corrupto, se ignora.", exc_info=True)
            return {}

    # --- Knowledge Galaxy (Fase 3) --------------------------------------

    def get_galaxy(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        """Snapshot del grafo para la vista 3D.

        Sin capa de conocimiento devuelve un payload vacío **explicando por
        qué**: una galaxia en blanco sin motivo se lee como un bug, y el
        usuario no tiene forma de saber que le falta ingerir documentos."""
        if self._galaxy is None:
            return {
                "nodes": [], "edges": [],
                "stats": {"shown": 0, "totalNodes": 0, "totalEdges": 0,
                          "shownEdges": 0, "clusters": 0, "truncated": False, "hidden": 0},
                "filters": {}, "availableTypes": [], "empty": True,
                "unavailable": "La capa de conocimiento no está disponible en esta sesión.",
            }

        opciones = filters or {}
        try:
            snapshot = self._galaxy.build(
                entity_types=opciones.get("types") or None,
                query=str(opciones.get("query", "") or ""),
                focus_id=str(opciones.get("focusId", "") or ""),
                project=str(opciones.get("project", "") or ""),
                since=str(opciones.get("since", "") or ""),
                until=str(opciones.get("until", "") or ""),
                depth=int(opciones.get("depth", 2) or 2),
                min_confidence=float(opciones.get("minConfidence", 0.0) or 0.0),
                max_nodes=int(opciones.get("maxNodes", 300) or 300),
            )
        except (TypeError, ValueError) as exc:
            # La vista puede mandar un filtro viejo tras un cambio de
            # esquema: eso devuelve un error legible, no tumba el panel.
            log.warning("Filtros de galaxia inválidos: %s", exc)
            return {"nodes": [], "edges": [], "stats": {}, "filters": {},
                    "availableTypes": [], "empty": True, "error": f"Filtros inválidos: {exc}"}

        payload = snapshot.to_dict()
        if snapshot.is_empty and not self._knowledge_has_content():
            payload["hint"] = (
                "Todavía no hay nada en el grafo. Pedile a JARVIS que ingiera "
                "un documento o una carpeta para empezar a poblarlo."
            )
        return payload

    def get_galaxy_node(self, node_id: str) -> dict[str, Any] | None:
        if self._galaxy is None:
            return None
        return self._galaxy.node_detail(str(node_id))

    def search_galaxy(self, query: str) -> list[dict[str, Any]]:
        if self._galaxy is None:
            return []
        return self._galaxy.search(str(query))

    def get_similar_nodes(self, node_id: str) -> dict[str, Any]:
        if self._galaxy is None:
            return {"available": False, "reason": "La capa de conocimiento no está disponible.", "results": []}
        return self._galaxy.similar_nodes(str(node_id))

    def open_source_document(self, node_id: str) -> dict[str, Any]:
        """Abre el archivo del que salió un nodo, con la aplicación por
        defecto del sistema.

        Tres controles, y ninguno es opcional:

        1. **`FileAccessPolicy`** — la MISMA allow-list que usan las tools de
           archivos y la ingestión. Un nodo cuya procedencia apunte fuera de
           los directorios permitidos no se abre.
        2. **Extensiones permitidas** — solo los formatos que la ingestión
           sabe leer. `os.startfile` sobre un `.exe`, `.bat` o `.ps1` lo
           EJECUTA: abrir "el documento de origen" nunca puede convertirse en
           un vector de ejecución, por más que el nodo haya llegado ahí desde
           una ingestión legítima.
        3. **Procedencia de archivo** — un nodo cuya fuente es una
           conversación o una inferencia no tiene archivo que abrir, y se
           dice en vez de fallar de forma críptica.
        """
        if self._galaxy is None:
            return {"ok": False, "error": "La capa de conocimiento no está disponible."}
        if self._settings is None:
            return {"ok": False, "error": "Sin configuración cargada no puedo resolver rutas."}

        detalle = self._galaxy.node_detail(str(node_id))
        if detalle is None:
            return {"ok": False, "error": "Ese nodo ya no existe en el grafo."}

        localizador = (detalle.get("sourceLocator") or "").strip()
        if not localizador:
            return {"ok": False, "error": "El nodo no tiene una fuente registrada."}

        if detalle.get("sourceType") not in _OPENABLE_SOURCE_TYPES:
            return {
                "ok": False,
                "error": (
                    f"La fuente de este nodo es «{detalle.get('source')}», "
                    "que no es un archivo del disco."
                ),
            }

        policy = FileAccessPolicy.from_settings(self._settings)
        try:
            ruta = policy.resolve(localizador)
        except PermissionError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError as exc:
            return {"ok": False, "error": f"Ruta inválida: {exc}"}

        if not ruta.exists():
            return {"ok": False, "error": f"El archivo ya no está en {ruta}."}
        if ruta.suffix.lower() not in _OPENABLE_SUFFIXES:
            return {
                "ok": False,
                "error": f"No abro archivos '{ruta.suffix}' desde la galaxia por seguridad.",
            }

        try:
            self._open_with_system(ruta)
        except OSError as exc:
            log.warning("No se pudo abrir '%s': %s", ruta, exc)
            return {"ok": False, "error": f"El sistema no pudo abrirlo: {exc}"}

        log.info("[Galaxy] Documento abierto desde la galaxia: %s", ruta)
        return {"ok": True, "path": str(ruta)}

    @staticmethod
    def _open_with_system(path: Path) -> None:
        """Abre con la aplicación por defecto.

        `os.startfile` solo existe en Windows, que es la plataforma objetivo;
        el resto queda cubierto para que la GUI siga siendo ejecutable en
        desarrollo sobre otro sistema."""
        import subprocess

        if hasattr(os, "startfile"):
            os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606 — solo Windows
            return
        comando = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([comando, str(path)])

    def _knowledge_has_content(self) -> bool:
        if self._knowledge is None:
            return False
        try:
            return self._knowledge.graph.count_nodes() > 0
        except Exception:  # noqa: BLE001 — el panel nunca debe caerse por una consulta de estado
            log.debug("No se pudo consultar el tamaño del grafo.", exc_info=True)
            return False

    def mark_autostart_prompted(self) -> None:
        """Llamado desde la UI apenas el usuario responde (Sí o Ahora no) al
        prompt de autostart del primer arranque — se persiste la respuesta
        haya sido cual haya sido, para no volver a preguntar."""
        ruta = self._ui_state_path()
        if ruta is None:
            return
        estado = self._ui_state()
        estado["autostart_prompted"] = True
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(json.dumps(estado), encoding="utf-8")
        except Exception:
            log.warning("No se pudo guardar ui_state.json.", exc_info=True)

    # --- OpenCode Autonomous Worker -------------------------------------
    # Las cuatro tools de acá abajo comparten `self._opencode_manager` — la
    # MISMA instancia que usa `OpenCodeStartTool` en el chat (armada una
    # sola vez en `main.py` y pasada acá) — nunca `OpenCodeManager()` suelto
    # por llamada: un manager nuevo por request tiene la bandeja de
    # procesos reales (`_processes`) siempre vacía, así que "Detener" nunca
    # llegaba a matar el subproceso de verdad, solo a marcar el estado.

    def oc_start_session(self, project_path: str, task: str) -> dict[str, Any]:
        """Inicia una sesión de opencode en background — sin bloquear el
        puente de la GUI, que congelaría toda la ventana por la duración
        entera de la sesión (potencialmente horas) si esperara acá."""
        if self._opencode_manager is None:
            return {"success": False, "error": "OpenCode no está disponible en esta sesión."}
        if self._loop is None:
            return {"success": False, "error": "JARVIS todavía está arrancando — probá de nuevo en un momento."}
        session = self._opencode_manager.create_session(project_path, task)
        started = self._opencode_manager.start_session(session.session_id, self._loop)
        if not started:
            return {"success": False, "error": session.error, "session_id": session.session_id}
        return {
            "success": True,
            "session_id": session.session_id,
            "status": session.status.value,
        }

    def oc_get_sessions(self) -> list[dict[str, Any]]:
        """Lista todas las sesiones de opencode."""
        if self._opencode_manager is None:
            return []
        return [s.to_dict() for s in self._opencode_manager.list_sessions()]

    def oc_cancel_session(self, session_id: str) -> bool:
        """Cancela una sesión de opencode — mata el proceso real."""
        if self._opencode_manager is None:
            return False
        return self._opencode_manager.cancel_session(session_id)

    def oc_get_log(self, session_id: str, tail: int = 50) -> str:
        """Obtiene el log de una sesión."""
        if self._opencode_manager is None:
            return ""
        return self._opencode_manager.get_session_log(session_id, tail=tail)

    def oc_browse_folder(self) -> str | None:
        """Abre un diálogo nativo de selección de carpeta."""
        if self._window is None:
            return None
        try:
            import webview
            result = self._window.create_file_dialog(
                webview.FOLDER_DIALOG,
                allow_multiple=False,
            )
            if result and len(result) > 0:
                return result[0] if isinstance(result[0], str) else str(result[0])
        except Exception:
            log.warning("No se pudo abrir diálogo de carpetas.", exc_info=True)
        return None


class _Api:
    """Clase expuesta a JavaScript vía `window.pywebview.api` (ver static/app.js)."""

    def __init__(self, window: JarvisWindow) -> None:
        self._window = window

    def submit_text(self, text: str) -> None:
        self._window.submit_text(text)

    def quick_command(self, text: str) -> None:
        self._window.quick_command(text)

    def respond_confirmation(self, request_id: str, answer: bool) -> None:
        self._window.respond_confirmation(request_id, answer)

    def cancel_confirmation(self, request_id: str) -> None:
        self._window.cancel_confirmation(request_id)

    def toggle_listening(self, enabled: bool | None = None) -> None:
        self._window._controller.toggle_listening_mode(enabled)

    def new_chat(self) -> None:
        self._window._controller.new_chat()

    def get_provider_status(self) -> list[dict]:
        return self._window.get_provider_status()

    def get_system_status(self) -> list[dict]:
        return self._window.get_system_status()

    def get_hardware_metrics(self) -> dict[str, Any]:
        return self._window.get_hardware_metrics()

    def get_tools(self) -> list[dict]:
        return self._window.get_tools()

    def get_memory_summary(self) -> dict[str, list[str]]:
        return self._window.get_memory_summary()

    def get_automations(self) -> list[dict]:
        return self._window.get_automations()

    def toggle_automation(self, nombre: str, habilitada: bool) -> None:
        if self._window._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._window.toggle_automation(nombre, habilitada), self._window._loop)

    def get_workflows(self) -> list[dict]:
        return self._window.get_workflows()

    def run_workflow(self, nombre: str) -> None:
        if self._window._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._window.run_workflow(nombre), self._window._loop)

    def get_agents(self) -> list[dict]:
        return self._window.get_agents()

    # Devuelven el resultado real de StartupService: antes se descartaba y
    # el panel nunca se enteraba de que activar/desactivar había fallado.
    def enable_autostart(self) -> dict[str, Any]:
        return self._window.enable_autostart()

    def disable_autostart(self) -> dict[str, Any]:
        return self._window.disable_autostart()

    def is_autostart_enabled(self) -> bool:
        return self._window.is_autostart_enabled()

    def mark_autostart_prompted(self) -> None:
        self._window.mark_autostart_prompted()

    def get_galaxy(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._window.get_galaxy(filters)

    def get_galaxy_node(self, node_id: str) -> dict[str, Any] | None:
        return self._window.get_galaxy_node(node_id)

    def search_galaxy(self, query: str) -> list[dict[str, Any]]:
        return self._window.search_galaxy(query)

    def open_source_document(self, node_id: str) -> dict[str, Any]:
        return self._window.open_source_document(node_id)

    def get_similar_nodes(self, node_id: str) -> dict[str, Any]:
        return self._window.get_similar_nodes(node_id)

    def start_task(self, description: str) -> dict[str, Any]:
        return self._window.start_task(description)

    def cancel_current_task(self) -> bool:
        return self._window.cancel_current_task()

    def provide_task_input(self, text: str) -> bool:
        return self._window.provide_task_input(text)

    def get_current_task(self) -> dict[str, Any] | None:
        return self._window.get_current_task()

    def get_recent_tasks(self) -> list[dict[str, Any]]:
        return self._window.get_recent_tasks()

    def get_recent_activity(self) -> list[dict[str, Any]]:
        return self._window.get_recent_activity()

    def list_workspace_files(self, path: str = "") -> dict[str, Any]:
        return self._window.list_workspace_files(path)

    def set_tool_enabled(self, name: str, enabled: bool) -> None:
        self._window.set_tool_enabled(name, enabled)

    # --- OpenCode Autonomous Worker -----------------------------------

    def oc_start_session(self, project_path: str, task: str) -> dict[str, Any]:
        """Inicia una sesión de opencode en background."""
        return self._window.oc_start_session(project_path, task)

    def oc_get_sessions(self) -> list[dict[str, Any]]:
        """Lista todas las sesiones de opencode."""
        return self._window.oc_get_sessions()

    def oc_cancel_session(self, session_id: str) -> bool:
        """Cancela una sesión de opencode."""
        return self._window.oc_cancel_session(session_id)

    def oc_get_log(self, session_id: str, tail: int = 50) -> str:
        """Obtiene el log de una sesión."""
        return self._window.oc_get_log(session_id, tail)

    def oc_browse_folder(self) -> str | None:
        """Abre un diálogo de selección de carpeta."""
        return self._window.oc_browse_folder()

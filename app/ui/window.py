from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import webview

import psutil

from app.agents.specs import AGENT_SPECS
from app.ai.jarvis_core import JarvisCore
from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.automation.storage import list_automations
from app.core.autostart import disable_autostart, enable_autostart, is_autostart_enabled
from app.core.config import Settings
from app.core.logging_setup import get_logger
from app.interfaces.stt_provider import SpeechToTextProvider
from app.interfaces.tts_provider import TextToSpeechProvider
from app.memory.vault import ObsidianVault
from app.ui.gui_confirmation import GuiConfirmationProvider
from app.ui.hotkey import DEFAULT_COMBO, GlobalHotkeyListener
from app.ui.provider_status import build_provider_status
from app.ui.tray import JarvisTray
from app.voice.continuous_listener import ContinuousListener
from app.voice.wake_word import extract_command, is_greeting_only

STATIC_DIR = Path(__file__).parent / "static"

log = get_logger("ui")

# Estados válidos del núcleo (Fase 12 Definitiva). "executing"/"vision"
# llevan un `detail` (nombre de la tool); el resto no.
_VALID_STATES = frozenset(
    {"init", "idle", "ready", "listening", "thinking", "executing", "vision", "speaking", "error"}
)

_LEVEL_PUSH_INTERVAL_S = 0.05  # ~20fps — de sobra para una animación de waveform
_MIC_LEVEL_GAIN = 4.0  # heurística: el RMS de una voz normal rara vez pasa ~0.25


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
        settings: Settings | None = None,
        vault: ObsidianVault | None = None,
        minimize_to_tray: bool = True,
        global_hotkey: str = DEFAULT_COMBO,
    ) -> None:
        self._core = core
        self._core.on_tool_start = self._handle_tool_start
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
        self._last_level_push = 0.0
        self._background_tasks: list[asyncio.Task] = []
        self._minimize_to_tray = minimize_to_tray
        self._global_hotkey = global_hotkey
        self._tray: JarvisTray | None = None
        self._hotkeys: GlobalHotkeyListener | None = None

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
        # Minimizar en vez de cerrar (Fase 12 Definitiva): un handler que
        # devuelve False cancela el cierre real de pywebview — se oculta la
        # ventana y JARVIS sigue corriendo en la bandeja. Si el usuario
        # desactivó "minimizar a bandeja", se deja pasar el cierre normal.
        self._window.events.closing += self._on_window_closing
        try:
            self._tray = JarvisTray(
                on_open=self._show_from_tray,
                on_toggle_listen=self._toggle_listening_from_tray,
                on_show_status=lambda: self._show_panel_from_tray("status"),
                on_open_settings=lambda: self._show_panel_from_tray("config"),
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
        if self._stt is not None:
            self._background_tasks.append(self._loop.create_task(self._voice_loop()))
        if self._continuous_listener is not None and self._stt is not None:
            self._background_tasks.append(self._loop.create_task(self._wake_word_loop()))
        if self._automation_engine is not None:
            self._background_tasks.append(self._loop.create_task(self._automation_engine.run_forever()))

        self._loop.run_forever()

    def shutdown(self) -> None:
        """Cierre ordenado: cancela toda tarea de fondo (voz, wake word,
        motor de automatizaciones), para el hotkey global y el ícono de
        bandeja, y detiene el loop. Llamado desde el cierre real de la
        ventana o "Salir" en la bandeja — antes de esto, cerrar la ventana
        simplemente abandonaba estas tareas sin cancelarlas."""
        if self._hotkeys is not None:
            self._hotkeys.stop()
        if self._tray is not None:
            self._tray.stop()
        if self._loop is None:
            return
        for task in self._background_tasks:
            self._loop.call_soon_threadsafe(task.cancel)
        self._loop.call_soon_threadsafe(self._loop.stop)

    # --- bandeja del sistema y hotkey global (Fase 12 Definitiva) ----------
    # Estos callbacks corren en el hilo de pystray/pynput, no en el loop de
    # asyncio — por eso todo lo que toca `_loop` pasa por
    # call_soon_threadsafe, mismo patrón que el resto del archivo.

    def _on_window_closing(self) -> bool | None:
        if self._minimize_to_tray and self._window is not None:
            self._window.hide()
            return False  # cancela el cierre real de pywebview
        self.shutdown()
        return None  # deja pasar el cierre normal

    def _show_from_tray(self) -> None:
        if self._window is not None:
            self._window.show()

    def _show_panel_from_tray(self, panel: str) -> None:
        if self._window is not None:
            self._window.show()
        self._push("showPanel", panel)

    def _toggle_listening_from_tray(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self.toggle_listening, None)

    def _exit_from_tray(self) -> None:
        self.shutdown()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                log.debug("La ventana ya estaba cerrada al salir desde la bandeja.", exc_info=True)

    def _trigger_hotkey(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self.toggle_listening, True)

    # --- helpers para hablar con la UI ---

    def _push(self, event: str, payload: Any = None) -> None:
        if self._window is None:
            return
        script = f"window.jarvisUI.dispatch({json.dumps(event)}, {json.dumps(payload)})"
        try:
            self._window.evaluate_js(script)
        except Exception:
            log.debug("No se pudo actualizar la UI (¿ventana cerrada?)", exc_info=True)

    def _set_state(self, name: str, detail: str | None = None) -> None:
        assert name in _VALID_STATES, f"Estado desconocido: {name}"
        self._push("state", {"name": name, "detail": detail})

    def _add_message(self, role: str, text: str) -> None:
        self._push("message", {"role": role, "text": text})

    async def _handle_tool_start(self, tool_name: str, parameters: dict[str, Any]) -> None:
        # El estado VISION se deriva del nombre de la tool en el lado del
        # cliente — JarvisCore no conoce nada de visión ni de GUI, solo
        # avisa "voy a ejecutar X" (ver JarvisCore.on_tool_start).
        if tool_name == "analizar_pantalla":
            self._set_state("vision", tool_name)
        else:
            self._set_state("executing", tool_name)

    def _on_mic_level(self, rms: float) -> None:
        # Se llama desde el hilo de audio de sounddevice (~cada 10-30ms) —
        # se autolimita con un chequeo simple de tiempo (sin locks: en el
        # peor caso se pierde/duplica un push, es puramente cosmético) y se
        # traslada al loop de asyncio con call_soon_threadsafe.
        now = time.monotonic()
        if now - self._last_level_push < _LEVEL_PUSH_INTERVAL_S:
            return
        self._last_level_push = now
        level = min(rms * _MIC_LEVEL_GAIN, 1.0)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._push, "micLevel", {"rms": level})

    def _on_tts_word(self, word: str) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._push, "ttsWord", {"word": word})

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
            self._set_state("error", str(exc))
            return

        self._add_message("assistant", respuesta)
        if speak and self._tts is not None:
            self._set_state("speaking")
            try:
                await self._tts.speak(respuesta, on_word=self._on_tts_word)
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
                    audio = await asyncio.to_thread(recorder.record_while_held, on_level=self._on_mic_level)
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
                        await self._tts.speak("Hola, te escucho.", on_word=self._on_tts_word)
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
                self._on_mic_level,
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
                await self._tts.speak(resultado, on_word=self._on_tts_word)
            except Exception:
                log.exception("Error reproduciendo el resultado de una automatización por voz")

    # --- paneles informativos (Fase 12 Definitiva): _Api.get_*() los llama
    # bajo demanda desde JS (setInterval o al abrir la sección del sidebar).
    # Todos reusan servicios ya existentes — nada de datos inventados: si
    # algo no se puede obtener honestamente, se devuelve vacío/"N/A".

    def get_provider_status(self) -> list[dict]:
        if self._settings is None:
            return []
        router = self._core.provider
        if not hasattr(router, "status_report"):
            router = None
        return build_provider_status(self._settings, router)

    def get_system_status(self) -> list[dict]:
        return [
            {"label": "Core", "ok": self._core is not None},
            {"label": "Voz", "ok": self._stt is not None and self._tts is not None},
            {"label": "Visión", "ok": "analizar_pantalla" in self._core.tools},
            {"label": "Memoria", "ok": self._vault is not None},
            {"label": "Herramientas", "ok": len(self._core.tools) > 0, "detail": str(len(self._core.tools))},
            {"label": "Automatización", "ok": self._automation_engine is not None},
            {"label": "Seguridad", "ok": self._core.has_permission_manager},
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
        return [
            {"name": tool.name, "description": tool.description, "risk": tool.risk_level.name}
            for tool in self._core.tools.values()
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
        tool = self._core.tools.get("activar_desactivar_automatizacion")
        if tool is None:
            return "La tool de automatizaciones no está disponible."
        result = await tool.execute(nombre=nombre, habilitada=habilitada)
        return str(result.output) if result.success else str(result.error)

    def get_agents(self) -> list[dict]:
        return [
            {"id": spec.id, "name": spec.name, "description": spec.description}
            for spec in AGENT_SPECS.values()
        ]

    # --- autostart (Fase 12 Definitiva) -------------------------------------

    @staticmethod
    def _autostart_exe_path() -> str:
        if getattr(sys, "frozen", False):
            return sys.executable  # empaquetado: JARVIS.exe se lanza solo
        # En desarrollo, "abrir JARVIS" es "python main.py --gui" — hace
        # falta el intérprete Y el script, ambos entre comillas por si la
        # ruta tiene espacios.
        main_py = Path(__file__).resolve().parents[2] / "main.py"
        return f'"{sys.executable}" "{main_py}" --gui'

    def enable_autostart(self) -> None:
        enable_autostart(self._autostart_exe_path())

    def disable_autostart(self) -> None:
        disable_autostart()

    def is_autostart_enabled(self) -> bool:
        return is_autostart_enabled()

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

    def get_agents(self) -> list[dict]:
        return self._window.get_agents()

    def enable_autostart(self) -> None:
        self._window.enable_autostart()

    def disable_autostart(self) -> None:
        self._window.disable_autostart()

    def is_autostart_enabled(self) -> bool:
        return self._window.is_autostart_enabled()

    def mark_autostart_prompted(self) -> None:
        self._window.mark_autostart_prompted()

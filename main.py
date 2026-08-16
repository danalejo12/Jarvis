from __future__ import annotations

import asyncio
import contextlib
import sys
from typing import Any, Callable

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.ai.providers.factory import create_llm_provider, get_api_key
from app.automation.engine import AutomationEngine
from app.automation.factory import build_automation_engine
from app.automation.models import Automation
from app.core.config import Settings, load_settings
from app.core.logging_setup import get_logger, setup_logging
from app.database.db import init_db
from app.interfaces.stt_provider import SpeechToTextProvider
from app.interfaces.tts_provider import TextToSpeechProvider
from app.memory.vault import ObsidianVault
from app.security.confirmation import AutoDenyConfirmationProvider
from app.security.factory import ConfirmationProvider, build_permission_manager
from app.tools.agents import DelegateToAgentTool
from app.tools.registry import build_tool_registry
from app.voice.continuous_listener import ContinuousListener
from app.voice.factory import create_stt_provider, create_tts_provider

BASE_SYSTEM_PROMPT = (
    "Eres JARVIS, un asistente de IA personal para Windows. Respondes de forma "
    "clara, concisa y directa. Tienes acceso a herramientas para abrir/cerrar "
    "aplicaciones, controlar ventanas, leer/escribir archivos y consultar el "
    "estado del sistema — úsalas cuando el usuario lo pida en vez de decir que "
    "no puedes hacerlo. Algunas acciones te van a pedir confirmación al "
    "usuario antes de ejecutarse; si el usuario la niega, respeta esa "
    "decisión y no insistas.\n\n"
    "También tienes memoria persistente en un vault de Obsidian: guarda ahí "
    "información que el usuario te pida recordar, o que compartas y sea "
    "relevante para el futuro (preferencias, contexto de proyectos, tareas). "
    "Antes de guardar algo que ya podría existir, considera buscarlo primero "
    "para actualizar la nota en vez de duplicarla.\n\n"
    "También puedes crear automatizaciones: tareas que corren solas según un "
    "horario, sin que el usuario tenga que pedirlas cada vez (ej. 'todos los "
    "días a las 8am dime el clima'). Cuando ejecutes una automatización, vas "
    "a recibir la fecha/hora actual y la instrucción original — actúa según "
    "corresponda.\n\n"
    "Para tareas que encajan claramente en una especialidad (programación, "
    "investigación en tu memoria/archivos, gestión de archivos, control del "
    "sistema), considera usar 'delegar_tarea' en vez de resolverlas vos "
    "mismo con herramientas generales — el agente especializado suele dar "
    "mejores resultados en su dominio."
)


def _build_system_prompt(vault: ObsidianVault) -> str:
    contexto = vault.load_user_context()
    if not contexto:
        return BASE_SYSTEM_PROMPT
    return f"{BASE_SYSTEM_PROMPT}\n\n## Lo que ya sabes del usuario (memoria)\n\n{contexto}"


async def _chat_loop(core: JarvisCore) -> None:
    print("Escribe tu mensaje ('salir' para terminar).")
    while True:
        try:
            user_input = (await asyncio.to_thread(input, "Tú: ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not user_input:
            continue
        if user_input.lower() in {"salir", "exit", "quit"}:
            break

        respuesta = await core.think(user_input)
        print(f"JARVIS: {respuesta}")


async def _voice_loop(
    core: JarvisCore, stt: SpeechToTextProvider, tts: TextToSpeechProvider, hotkey_label: str
) -> None:
    print(f"Modo voz activo. Mantén presionada '{hotkey_label}' para hablar (di 'salir' para terminar).")
    await tts.speak("Hola, soy JARVIS. Te escucho.")
    while True:
        try:
            transcript = await stt.listen()
        except KeyboardInterrupt:
            break

        if not transcript:
            continue

        print(f"Tú: {transcript}")
        if transcript.strip().lower() in {"salir", "exit", "quit"}:
            break

        respuesta = await core.think(transcript)
        print(f"JARVIS: {respuesta}")
        await tts.speak(respuesta)


async def _run_with_automation_engine(engine: AutomationEngine, main_coro: Any) -> None:
    """Corre `engine.run_forever()` en paralelo a `main_coro`, cancelándolo
    limpiamente cuando `main_coro` termina (el usuario sale del chat, etc.)."""
    engine_task = asyncio.create_task(engine.run_forever())
    try:
        await main_coro
    finally:
        engine_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await engine_task


def _build_jarvis_core(
    settings: Settings, vault: ObsidianVault, confirmation: ConfirmationProvider | None = None
) -> JarvisCore:
    provider = create_llm_provider(settings, system_prompt=_build_system_prompt(vault))
    context = ConversationContext(settings.database_path)
    tools = build_tool_registry(vault, include_blocked=settings.enable_blocked_tools)
    permissions = build_permission_manager(settings, confirmation=confirmation)
    # delegar_tarea (Fase 9) no vive en build_tool_registry(): a diferencia
    # del resto de las tools, depende del provider y del permission_manager
    # de este mismo core, no solo del vault — cada agente delegado reutiliza
    # ambos en vez de tener los suyos propios.
    delegate = DelegateToAgentTool(
        provider=provider,
        database_path=settings.database_path,
        tools=tools,
        permission_manager=permissions,
    )
    tools = {**tools, delegate.name: delegate}
    return JarvisCore(provider, context, tools=tools, permission_manager=permissions)


def _automation_core_factory(settings: Settings, vault: ObsidianVault) -> Callable[[], JarvisCore]:
    """Cada automatización corre con su propio `JarvisCore` (contexto
    aislado) y `AutoDenyConfirmationProvider`: no hay nadie presente para
    autorizar nada, así que cualquier tool que lo requiera se niega sola en
    vez de bloquear el engine para siempre."""
    return lambda: _build_jarvis_core(settings, vault, confirmation=AutoDenyConfirmationProvider())


async def _print_automation_result(automation: Automation, resultado: str) -> None:
    print(f"\n🔔 [{automation.name}] {resultado}\nTú: ", end="", flush=True)


def _speaking_automation_result(tts: TextToSpeechProvider) -> Callable[[Automation, str], Any]:
    async def _on_result(automation: Automation, resultado: str) -> None:
        print(f"\n🔔 [{automation.name}] {resultado}")
        await tts.speak(resultado)

    return _on_result


def _on_off(value: bool) -> tuple[str, str]:
    return ("Sí", "on") if value else ("No", "off")


def _build_settings_summary(settings: Settings, tool_count: int) -> list[dict[str, Any]]:
    confirm_value, confirm_tone = _on_off(settings.confirm_medium_risk)
    blocked_value, blocked_tone = _on_off(settings.enable_blocked_tools)

    return [
        {
            "title": "CEREBRO",
            "rows": [
                {"label": "Proveedor", "value": settings.llm_provider},
                {"label": "Modelo", "value": settings.model},
            ],
        },
        {
            "title": "HERRAMIENTAS",
            "rows": [
                {"label": "Tools activas", "value": str(tool_count)},
                {"label": "Confirmar riesgo medio", "value": confirm_value, "tone": confirm_tone},
                {"label": "Tools bloqueadas", "value": blocked_value, "tone": blocked_tone},
            ],
        },
        {
            "title": "VOZ",
            "rows": [
                {"label": "Modelo Whisper", "value": settings.stt_model},
                {"label": "Idioma", "value": settings.stt_language},
                {"label": "Voz (TTS)", "value": f"{settings.tts_provider}: {settings.tts_voice}"},
                {"label": "Push-to-talk", "value": settings.push_to_talk_key.upper()},
                {"label": "Palabra de activación", "value": f'"{settings.wake_word}"'},
            ],
        },
        {
            "title": "MEMORIA",
            "rows": [{"label": "Vault", "value": str(settings.obsidian_vault_path)}],
        },
        {
            "title": "AUTOMATIZACIÓN",
            "rows": [
                {"label": "Revisión cada", "value": f"{settings.automation_check_interval_seconds}s"},
            ],
        },
    ]


def _run_gui(settings: Settings, vault: ObsidianVault, tool_count: int) -> None:
    from app.ui.gui_confirmation import GuiConfirmationProvider
    from app.ui.window import JarvisWindow

    confirmation = GuiConfirmationProvider()
    core = _build_jarvis_core(settings, vault, confirmation=confirmation)
    stt = create_stt_provider(settings)
    tts = create_tts_provider(settings)
    continuous_listener = ContinuousListener()
    summary = _build_settings_summary(settings, tool_count)
    engine = build_automation_engine(settings, vault, _automation_core_factory(settings, vault))

    window = JarvisWindow(
        core,
        stt,
        tts,
        settings.push_to_talk_key,
        confirmation=confirmation,
        settings_summary=summary,
        debug=settings.debug,
        automation_engine=engine,
        continuous_listener=continuous_listener,
        wake_word=settings.wake_word,
    )
    window.run()


def main() -> None:
    # La consola de Windows no siempre usa UTF-8 por defecto; sin esto,
    # acentos/ñ/em-dash se corrompen en cmd.exe/PowerShell.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    gui_mode = "--gui" in sys.argv
    voice_mode = "--voice" in sys.argv

    settings = load_settings()
    setup_logging(settings)
    log = get_logger("main")

    log.info("Iniciando JARVIS — Fase 9 (Agentes especializados)")

    init_db(settings.database_path)
    log.info("Base de datos lista en %s", settings.database_path)

    vault = ObsidianVault(settings.obsidian_vault_path)
    log.info("Vault de memoria configurado en %s", settings.obsidian_vault_path)
    log.info("Proveedor LLM configurado: %s (modelo: %s)", settings.llm_provider, settings.model)

    # +1: delegar_tarea (Fase 9), que se agrega en _build_jarvis_core() y no
    # forma parte de build_tool_registry() — ver el comentario ahí.
    tool_count = len(build_tool_registry(vault, include_blocked=settings.enable_blocked_tools)) + 1

    modo = "gráfica" if gui_mode else ("voz" if voice_mode else "texto")
    print("=" * 42)
    print(" JARVIS — Agentes especializados")
    print("=" * 42)
    print(f" Base de datos : {settings.database_path}")
    print(f" Vault         : {settings.obsidian_vault_path}")
    print(f" Logs          : {settings.log_dir}")
    print(f" LLM provider  : {settings.llm_provider} ({settings.model})")
    print(f" Tools activas : {tool_count}")
    print(f" Confirmar riesgo medio : {settings.confirm_medium_risk}")
    print(f" Tools bloqueadas habilitadas : {settings.enable_blocked_tools}")
    print(f" Revisión de automatizaciones : cada {settings.automation_check_interval_seconds}s")
    print(f" Modo          : {modo}")
    print(f" Debug         : {settings.debug}")
    print("=" * 42)

    if not get_api_key(settings):
        log.warning("No hay API key configurada para '%s'.", settings.llm_provider)
        print(f" Falta la API key de '{settings.llm_provider}' en .env — el chat no está disponible.")
        return

    if gui_mode:
        log.info("Iniciando interfaz gráfica")
        _run_gui(settings, vault, tool_count)
        return

    core = _build_jarvis_core(settings, vault)
    engine = build_automation_engine(settings, vault, _automation_core_factory(settings, vault))

    if voice_mode:
        log.info("Iniciando modo voz (push-to-talk: '%s')", settings.push_to_talk_key)
        stt = create_stt_provider(settings)
        tts = create_tts_provider(settings)
        engine.on_result = _speaking_automation_result(tts)
        asyncio.run(
            _run_with_automation_engine(engine, _voice_loop(core, stt, tts, settings.push_to_talk_key))
        )
    else:
        engine.on_result = _print_automation_result
        asyncio.run(_run_with_automation_engine(engine, _chat_loop(core)))


if __name__ == "__main__":
    main()

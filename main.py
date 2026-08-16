from __future__ import annotations

import asyncio
import contextlib
import sys
from typing import Any, Callable

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.ai.providers.factory import build_all_configured_providers, get_api_key
from app.ai.routing.health import HealthStatus
from app.ai.routing.router import ModelRouter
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
from app.security.file_policy import FileAccessPolicy
from app.tools.agents import DelegateToAgentTool
from app.tools.registry import build_tool_registry
from app.tools.vision import ScreenAnalysisTool
from app.ui.provider_status import ALL_PROVIDER_IDS
from app.vision.capture import ScreenCapture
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
    "mejores resultados en su dominio.\n\n"
    "También podés ver la pantalla: si el usuario pregunta qué hay en "
    "pantalla, pide leer texto de una ventana, o identificar algo visual, "
    "usa 'analizar_pantalla' en vez de decir que no podés verla — se "
    "captura y analiza automáticamente, no hace falta que el usuario "
    "adjunte nada."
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


def _build_model_router(settings: Settings, vault: ObsidianVault) -> ModelRouter:
    """Arma el `ModelRouter` (Fase 10): un `LLMProvider` más desde el punto
    de vista de `JarvisCore` (Dependency Inversion, ARCHITECTURE.md sección
    2) que internamente elige/hace fallback entre todos los proveedores que
    tengan API key configurada, según el tipo de tarea, la capacidad
    registrada y la salud reciente de cada uno."""
    providers = build_all_configured_providers(settings, system_prompt=_build_system_prompt(vault))
    return ModelRouter(providers, primary=settings.llm_provider, cost_mode=settings.ai_cost_mode)


def _build_jarvis_core(
    settings: Settings, vault: ObsidianVault, confirmation: ConfirmationProvider | None = None
) -> JarvisCore:
    provider = _build_model_router(settings, vault)
    context = ConversationContext(settings.database_path)
    file_policy = FileAccessPolicy((settings.workspace_path, settings.obsidian_vault_path, *settings.documents_allowed_paths))
    tools = build_tool_registry(vault, include_blocked=settings.enable_blocked_tools, file_policy=file_policy)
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
    # analizar_pantalla (Fase 11) tampoco vive en build_tool_registry() por
    # la misma razón que delegar_tarea: depende del provider (necesita un
    # proveedor con visión, vía el mismo ModelRouter), no solo del vault.
    screen_analysis = ScreenAnalysisTool(screen_capture=ScreenCapture(), vision_provider=provider)
    tools = {**tools, delegate.name: delegate, screen_analysis.name: screen_analysis}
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
    configurados = ", ".join(sorted(build_all_configured_providers(settings))) or "ninguno"

    return [
        {
            "title": "CEREBRO",
            "rows": [
                {"label": "Proveedor primario", "value": settings.llm_provider},
                {"label": "Modelo", "value": settings.model},
                {"label": "Modo de costo", "value": settings.ai_cost_mode},
                {"label": "Proveedores configurados", "value": configurados},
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


def _print_provider_diagnostics(settings: Settings) -> None:
    """`python main.py --providers`: muestra qué proveedores están
    configurados y su estado, sin hacer ninguna llamada de red (no es un
    health check en vivo — Fase 10.7 pide moderación con los health checks,
    no generar tráfico solo para armar este reporte). Nunca imprime API
    keys.
    """
    configurados = build_all_configured_providers(settings)
    print(f"{'Provider':<14} {'Configurado':<14} {'Estado':<20}")
    print("-" * 48)
    for provider_id in ALL_PROVIDER_IDS:
        esta_configurado = provider_id in configurados
        if esta_configurado:
            estado = f"{HealthStatus.UNKNOWN.value.upper()} (sin probar aún)"
        else:
            estado = HealthStatus.NOT_CONFIGURED.value.upper()
        primario = " (primario)" if provider_id == settings.llm_provider else ""
        print(f"{provider_id:<14} {('YES' if esta_configurado else 'NO'):<14} {estado:<20}{primario}")
    print()
    print(f"Modo de costo (AI_COST_MODE): {settings.ai_cost_mode}")
    if not configurados:
        print("Ningún proveedor configurado — agrega al menos una API key en .env.")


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
        settings=settings,
        vault=vault,
        minimize_to_tray=settings.minimize_to_tray,
        global_hotkey=settings.global_hotkey,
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
    providers_mode = "--providers" in sys.argv

    settings = load_settings()

    if providers_mode:
        # Diagnóstico puro: no inicializa logging/DB/vault, no hace ninguna
        # llamada de red — solo lee la configuración.
        _print_provider_diagnostics(settings)
        return

    setup_logging(settings)
    log = get_logger("main")

    log.info("Iniciando JARVIS — Fase 12 (Offline)")

    init_db(settings.database_path)
    log.info("Base de datos lista en %s", settings.database_path)

    vault = ObsidianVault(settings.obsidian_vault_path)
    log.info("Vault de memoria configurado en %s", settings.obsidian_vault_path)
    log.info("Proveedor LLM configurado: %s (modelo: %s)", settings.llm_provider, settings.model)

    # +2: delegar_tarea (Fase 9) y analizar_pantalla (Fase 11), que se
    # agregan en _build_jarvis_core() y no forman parte de
    # build_tool_registry() — ver los comentarios ahí.
    file_policy = FileAccessPolicy((settings.workspace_path, settings.obsidian_vault_path, *settings.documents_allowed_paths))
    tool_count = len(build_tool_registry(vault, include_blocked=settings.enable_blocked_tools, file_policy=file_policy)) + 2

    modo = "gráfica" if gui_mode else ("voz" if voice_mode else "texto")
    configurados = ", ".join(sorted(build_all_configured_providers(settings)))
    print("=" * 42)
    print(" JARVIS — Multi-Model Intelligence")
    print("=" * 42)
    print(f" Base de datos : {settings.database_path}")
    print(f" Vault         : {settings.obsidian_vault_path}")
    print(f" Logs          : {settings.log_dir}")
    print(f" LLM primario  : {settings.llm_provider} ({settings.model})")
    print(f" Proveedores configurados : {configurados or 'ninguno'}")
    print(f" Modo de costo (AI_COST_MODE) : {settings.ai_cost_mode}")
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

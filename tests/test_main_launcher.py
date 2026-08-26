from __future__ import annotations

import sys

import main as main_module
from app.core.config import Settings
from app.core.single_instance import SingleInstanceGuard


def _settings(tmp_path, *, port: int) -> Settings:
    return Settings(
        llm_provider="google", model="m", google_api_key="", groq_api_key="",
        openrouter_api_key="", anthropic_api_key="", openai_api_key="", openai_model="gpt-4o-mini", nvidia_api_key="",
        nvidia_model="m", nvidia_base_url="u", ollama_enabled=False,
        ollama_model="m", ollama_base_url="u", ai_cost_mode="free_only",
        obsidian_vault_path=tmp_path, workspace_path=tmp_path, documents_allowed_paths=(),
        stt_provider="local", tts_provider="local", tts_voice="v", wake_word="jarvis",
        push_to_talk_key="f9", stt_model="base", stt_language="es",
        confirm_medium_risk=True, enable_blocked_tools=False,
        automation_check_interval_seconds=30, timezone="UTC", automation_run_on_first_check=False,
        debug=False, database_path=tmp_path / "db.sqlite", log_dir=tmp_path / "logs", log_level="INFO",
        minimize_to_tray=True, global_hotkey="<ctrl>+<alt>+j",
        desktop_ipc_port=port, start_minimized=False,
    )


def test_main_short_circuits_without_starting_a_second_gui_when_already_running(tmp_path, monkeypatch):
    """Simula exactamente el escenario del pedido: "double-click JARVIS.exe
    con JARVIS ya corriendo" — un guard real, ya dueño del puerto (como lo
    estaría una instancia real corriendo), hace que `main()` ni siquiera
    llegue a construir `_run_gui`."""
    port = 48890
    already_running = SingleInstanceGuard(port)
    assert already_running.acquire() is True
    try:
        monkeypatch.setattr(sys, "argv", ["main.py", "--gui"])
        monkeypatch.setattr(main_module, "load_settings", lambda: _settings(tmp_path, port=port))

        run_gui_calls: list[object] = []
        monkeypatch.setattr(main_module, "_run_gui", lambda *a, **k: run_gui_calls.append((a, k)))

        main_module.main()  # no debe lanzar, y no debe llegar a _run_gui

        assert run_gui_calls == []
    finally:
        already_running.release()


def test_main_notifies_the_running_instance_to_show_itself(tmp_path, monkeypatch):
    port = 48891
    activated: list[bool] = []
    already_running = SingleInstanceGuard(port, on_activation_requested=lambda: activated.append(True))
    assert already_running.acquire() is True
    try:
        monkeypatch.setattr(sys, "argv", ["main.py", "--gui"])
        monkeypatch.setattr(main_module, "load_settings", lambda: _settings(tmp_path, port=port))
        monkeypatch.setattr(main_module, "_run_gui", lambda *a, **k: None)

        main_module.main()

        import time

        deadline = time.monotonic() + 2.0
        while not activated and time.monotonic() < deadline:
            time.sleep(0.02)
        assert activated == [True]
    finally:
        already_running.release()

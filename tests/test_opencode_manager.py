from __future__ import annotations

import asyncio
import json

import pytest

from app.application.events import Event, EventBus
from app.opencode import manager as manager_module
from app.opencode.manager import OpenCodeManager, SessionStatus


class _FakePopen:
    """Simula un subprocess.Popen real sin lanzar opencode de verdad.

    `poll()` devuelve `None` (sigue corriendo) hasta la segunda llamada,
    donde "termina" con `returncode` — así `_monitor_process` (que hace
    polling real) ve al menos una vuelta de `en ejecución` antes de
    resolver, igual que pasaría con un proceso real."""

    def __init__(self, cmd, **kwargs) -> None:
        self.cmd = cmd
        self.kwargs = kwargs
        self.pid = 4242
        self.returncode: int | None = None
        self._polls = 0
        self.terminated = False
        self.killed = False

    def poll(self):
        self._polls += 1
        if self._polls >= 2:
            self.returncode = 0
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


def _manager(tmp_path, monkeypatch, **kwargs) -> OpenCodeManager:
    # Nunca tocar el ~/.config/opencode real del equipo que corre los tests.
    monkeypatch.setattr(manager_module, "_ensure_global_agent", lambda: None)
    opencode_bin = tmp_path / "fake_opencode.exe"
    opencode_bin.write_text("", encoding="utf-8")
    return OpenCodeManager(
        opencode_bin=opencode_bin,
        sessions_dir=tmp_path / "sessions",
        queue_file=tmp_path / "queue.json",
        **kwargs,
    )


def test_create_session_generates_id_and_persists_to_queue_file(tmp_path, monkeypatch):
    project = tmp_path / "proyecto"
    project.mkdir()
    mgr = _manager(tmp_path, monkeypatch)

    session = mgr.create_session(str(project), "hacer algo")

    assert session.session_id.startswith("oc_")
    assert session.status == SessionStatus.CREATED
    queue_data = json.loads((tmp_path / "queue.json").read_text(encoding="utf-8"))
    assert session.session_id in queue_data


def test_load_sessions_reads_an_existing_queue_file(tmp_path, monkeypatch):
    (tmp_path / "sessions").mkdir()
    queue_file = tmp_path / "queue.json"
    queue_file.write_text(
        json.dumps(
            {
                "oc_abc123": {
                    "session_id": "oc_abc123",
                    "project_path": str(tmp_path),
                    "task": "tarea vieja",
                    "status": "completed",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "started_at": "",
                    "completed_at": "",
                    "log_file": "",
                    "error": "",
                    "exit_code": 0,
                    "result_summary": "",
                    "tags": [],
                }
            }
        ),
        encoding="utf-8",
    )
    mgr = _manager(tmp_path, monkeypatch)

    sesiones = mgr.list_sessions()

    assert len(sesiones) == 1
    assert sesiones[0].session_id == "oc_abc123"
    assert sesiones[0].status == SessionStatus.COMPLETED


def test_start_session_fails_honestly_when_binary_missing(tmp_path, monkeypatch):
    project = tmp_path / "proyecto"
    project.mkdir()
    mgr = _manager(tmp_path, monkeypatch)
    mgr._bin = tmp_path / "no-existe.exe"
    session = mgr.create_session(str(project), "tarea")
    loop = asyncio.new_event_loop()

    try:
        started = mgr.start_session(session.session_id, loop)
    finally:
        loop.close()

    assert started is False
    assert mgr.get_session(session.session_id).status == SessionStatus.FAILED


def test_start_session_fails_honestly_when_project_missing(tmp_path, monkeypatch):
    mgr = _manager(tmp_path, monkeypatch)
    session = mgr.create_session(str(tmp_path / "no-existe"), "tarea")
    loop = asyncio.new_event_loop()

    try:
        started = mgr.start_session(session.session_id, loop)
    finally:
        loop.close()

    assert started is False
    assert mgr.get_session(session.session_id).status == SessionStatus.FAILED


async def test_start_session_does_not_block_the_caller(tmp_path, monkeypatch):
    """El bug real que motivó `start_session`: `oc_start_session`/
    `OpenCodeStartTool` no pueden esperar horas a que opencode termine —
    acá se verifica que `start_session` devuelve el control apenas el
    Popen arranca, sin esperar a que el proceso (falso) termine."""
    project = tmp_path / "proyecto"
    project.mkdir()
    monkeypatch.setattr(manager_module.subprocess, "Popen", _FakePopen)
    mgr = _manager(tmp_path, monkeypatch)
    session = mgr.create_session(str(project), "tarea larga")

    loop = asyncio.get_running_loop()
    started = mgr.start_session(session.session_id, loop)

    assert started is True
    assert mgr.get_session(session.session_id).status == SessionStatus.RUNNING
    # Todavía no terminó — el monitor recién se agendó, no se esperó.
    assert session.session_id in mgr._processes


async def test_monitor_process_marks_completion_and_publishes_event(tmp_path, monkeypatch):
    project = tmp_path / "proyecto"
    project.mkdir()
    monkeypatch.setattr(manager_module.subprocess, "Popen", _FakePopen)
    bus = EventBus()
    eventos: list[Event] = []
    bus.subscribe("opencode.session_status", eventos.append)
    mgr = _manager(tmp_path, monkeypatch, event_bus=bus)
    session = mgr.create_session(str(project), "tarea corta")

    loop = asyncio.get_running_loop()
    mgr.start_session(session.session_id, loop)
    # Le da tiempo al monitor (agendado con call_soon_threadsafe + poll cada
    # 2s) a correr al menos dos vueltas y resolver con el `_FakePopen`.
    for _ in range(20):
        await asyncio.sleep(0.15)
        if mgr.get_session(session.session_id).status != SessionStatus.RUNNING:
            break

    assert mgr.get_session(session.session_id).status == SessionStatus.COMPLETED
    assert session.session_id not in mgr._processes
    estados = [e.payload["status"] for e in eventos]
    assert "running" in estados
    assert "completed" in estados


def test_cancel_session_terminates_the_real_process(tmp_path, monkeypatch):
    """Antes de este fix, cada llamada de la GUI creaba un `OpenCodeManager`
    nuevo con `_processes` vacío — cancelar solo marcaba el estado, nunca
    mataba el subproceso real. Acá se verifica contra el MISMO manager que
    arrancó la sesión, que es la corrección real (compartir la instancia)."""
    project = tmp_path / "proyecto"
    project.mkdir()
    monkeypatch.setattr(manager_module.subprocess, "Popen", _FakePopen)
    mgr = _manager(tmp_path, monkeypatch)
    session = mgr.create_session(str(project), "tarea")
    loop = asyncio.new_event_loop()
    try:
        mgr.start_session(session.session_id, loop)
        fake_proc = mgr._processes[session.session_id]

        cancelled = mgr.cancel_session(session.session_id)
    finally:
        loop.close()

    assert cancelled is True
    assert fake_proc.terminated is True
    assert mgr.get_session(session.session_id).status == SessionStatus.CANCELLED


def test_notify_status_is_a_noop_without_an_event_bus(tmp_path, monkeypatch):
    project = tmp_path / "proyecto"
    project.mkdir()
    mgr = _manager(tmp_path, monkeypatch)  # sin event_bus
    session = mgr.create_session(str(project), "tarea")

    mgr.cancel_session(session.session_id)  # no debe lanzar sin bus


def test_build_env_returns_heredada_env_when_no_dotenv_file(tmp_path, monkeypatch):
    from pathlib import Path

    m = _manager(tmp_path, monkeypatch)
    real_exists = Path.exists
    monkeypatch.setattr(
        manager_module.Path,
        "exists",
        lambda self: False if self.name == ".env" else real_exists(self),
    )

    env = m._build_env()
    assert "PATH" in env


def test_build_env_parses_dotenv_and_ignores_noise_lines(tmp_path, monkeypatch):
    from pathlib import Path

    m = _manager(tmp_path, monkeypatch)
    real_exists = Path.exists

    def fake_exists(self) -> bool:
        return True if self.name == ".env" else real_exists(self)

    def fake_read_text(self, encoding="utf-8"):
        del encoding
        return "# comentario\nKEY=valore\nSIN_IGUAL\n=\nOTRA=2\n"

    monkeypatch.setattr(manager_module.Path, "exists", fake_exists)
    monkeypatch.setattr(manager_module.Path, "read_text", fake_read_text)

    env = m._build_env()
    assert env["KEY"] == "valore"
    assert env["OTRA"] == "2"
    assert "SIN_IGUAL" not in env


def test_ensure_global_agent_copies_project_definition_when_missing(tmp_path, monkeypatch):
    proyecto_agent = tmp_path / "jarvis-autonomous.md"
    proyecto_agent.write_text("contenido del agente", encoding="utf-8")
    destino_dir = tmp_path / "global" / "agent"
    monkeypatch.setattr(manager_module, "_PROJECT_AGENT_FILE", proyecto_agent)
    monkeypatch.setattr(manager_module, "_GLOBAL_AGENT_DIR", destino_dir)

    manager_module._ensure_global_agent()

    copia = destino_dir / "jarvis-autonomous.md"
    assert copia.read_text(encoding="utf-8") == "contenido del agente"


def test_ensure_global_agent_updates_a_stale_global_copy(tmp_path, monkeypatch):
    proyecto_agent = tmp_path / "jarvis-autonomous.md"
    proyecto_agent.write_text("version nueva", encoding="utf-8")
    destino_dir = tmp_path / "global" / "agent"
    destino_dir.mkdir(parents=True)
    (destino_dir / "jarvis-autonomous.md").write_text("version vieja", encoding="utf-8")
    monkeypatch.setattr(manager_module, "_PROJECT_AGENT_FILE", proyecto_agent)
    monkeypatch.setattr(manager_module, "_GLOBAL_AGENT_DIR", destino_dir)

    manager_module._ensure_global_agent()

    assert (destino_dir / "jarvis-autonomous.md").read_text(encoding="utf-8") == "version nueva"


def test_ensure_global_agent_does_nothing_without_a_project_file(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_module, "_PROJECT_AGENT_FILE", tmp_path / "no-existe.md")
    monkeypatch.setattr(manager_module, "_GLOBAL_AGENT_DIR", tmp_path / "global" / "agent")

    manager_module._ensure_global_agent()  # no debe lanzar

    assert not (tmp_path / "global").exists()

"""Cobertura complementaria de `app.opencode.manager` y
`app.tools.opencode_bridge`. Nunca lanza procesos reales: `subprocess.Popen`
se reemplaza por dobles y todo el estado vive en `tmp_path`."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.opencode import manager as manager_module
from app.opencode.manager import OpenCodeManager, OpenCodeSession, SessionStatus
from app.tools.opencode_bridge import OpenCodeStartTool, OpenCodeStatusTool
from tests.test_opencode_manager import _manager


class _WritingPopen:
    """Popen falso que escribe en el log (stdout) y termina con `rc`."""

    rc = 0
    lines = ["linea 1", "linea 2"]
    instances: list["_WritingPopen"] = []

    def __init__(self, cmd, **kwargs) -> None:
        self.cmd = cmd
        self.kwargs = kwargs
        self.pid = 99
        self.returncode = None
        fh = kwargs["stdout"]
        fh.write("\n".join(self.lines) + "\n")
        fh.flush()
        _WritingPopen.instances.append(self)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = self.rc
        return self.returncode


def _raising_popen(*a, **k):
    raise OSError("no se pudo lanzar")


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proyecto"
    p.mkdir()
    return p


# --- _build_env ---------------------------------------------------------


def test_build_env_loads_dotenv_without_overriding_existing(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "app" / "opencode").mkdir(parents=True)
    (root / ".env").write_text(
        "\n".join([
            "",
            "# comentario=ignorado",
            "SIN_IGUAL",
            'OC_TEST_KEY = "valor con comillas"',
            "OC_TEST_SINGLE='simple'",
            "OC_TEST_EXISTING=del_env_file",
            "OC_TEST_EMPTY=",
            "=sin_clave",
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(manager_module, "__file__", str(root / "app" / "opencode" / "manager.py"))
    monkeypatch.setenv("OC_TEST_EXISTING", "del_proceso")
    monkeypatch.delenv("OC_TEST_KEY", raising=False)
    monkeypatch.delenv("OC_TEST_EMPTY", raising=False)

    env = _manager(tmp_path, monkeypatch)._env

    assert env["OC_TEST_KEY"] == "valor con comillas"
    assert env["OC_TEST_SINGLE"] == "simple"
    assert env["OC_TEST_EXISTING"] == "del_proceso"
    assert "OC_TEST_EMPTY" not in env
    assert "SIN_IGUAL" not in env and "" not in env
    assert "OC_TEST_KEY" not in os.environ  # no contamina el proceso


# --- start_session (async) ---------------------------------------------


def test_start_session_rejects_unknown_or_already_started(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    assert mgr.start_session("oc_nope", loop=None) is False
    s = mgr.create_session(str(project), "t")
    s.status = SessionStatus.RUNNING
    assert mgr.start_session(s.session_id, loop=None) is False


def test_start_session_marks_failed_when_popen_raises(tmp_path, monkeypatch, project):
    monkeypatch.setattr(manager_module.subprocess, "Popen", _raising_popen)
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    assert mgr.start_session(s.session_id, loop=None) is False
    assert s.status == SessionStatus.FAILED
    assert s.error == "no se pudo lanzar"
    saved = json.loads((tmp_path / "queue.json").read_text(encoding="utf-8"))
    assert saved[s.session_id]["status"] == "failed"


# --- start_session_sync / run_task -------------------------------------


def test_start_session_sync_rejects_unknown_and_non_created(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    assert mgr.start_session_sync("oc_nope") is False
    s = mgr.create_session(str(project), "t")
    s.status = SessionStatus.COMPLETED
    assert mgr.start_session_sync(s.session_id) is False


def test_start_session_sync_fails_when_binary_missing(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    mgr._bin = tmp_path / "no_existe.exe"
    s = mgr.create_session(str(project), "t")
    assert mgr.start_session_sync(s.session_id) is False
    assert s.status == SessionStatus.FAILED
    assert "Binario de opencode no encontrado" in s.error


def test_start_session_sync_fails_when_project_missing(tmp_path, monkeypatch):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(tmp_path / "fantasma"), "t")
    assert mgr.start_session_sync(s.session_id) is False
    assert s.status == SessionStatus.FAILED
    assert "no existe" in s.error


def test_run_task_completes_and_summarizes_log(tmp_path, monkeypatch, project):
    monkeypatch.setattr(manager_module.subprocess, "Popen", _WritingPopen)
    monkeypatch.setattr(_WritingPopen, "rc", 0)
    monkeypatch.setattr(_WritingPopen, "instances", [])
    statuses = []
    mgr = _manager(tmp_path, monkeypatch, on_status_change=lambda sid, st: statuses.append(st))

    s = mgr.run_task(str(project), "arreglá el bug", tags=["x"])

    proc = _WritingPopen.instances[0]
    assert proc.cmd[-1] == "arreglá el bug"
    assert "--agent" in proc.cmd and proc.kwargs["cwd"] == str(project)
    assert s.status == SessionStatus.COMPLETED and s.exit_code == 0
    assert s.result_summary == "linea 1\nlinea 2"
    assert s.completed_at and s.tags == ["x"]
    assert statuses == [SessionStatus.RUNNING, SessionStatus.COMPLETED]
    assert s.session_id not in mgr._processes


def test_start_session_sync_nonzero_exit_marks_failed(tmp_path, monkeypatch, project):
    monkeypatch.setattr(manager_module.subprocess, "Popen", _WritingPopen)
    monkeypatch.setattr(_WritingPopen, "rc", 3)
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    assert mgr.start_session_sync(s.session_id) is True
    assert s.status == SessionStatus.FAILED
    assert s.error == "opencode terminó con código 3"


def test_start_session_sync_exception_marks_failed(tmp_path, monkeypatch, project):
    monkeypatch.setattr(manager_module.subprocess, "Popen", _raising_popen)
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    assert mgr.start_session_sync(s.session_id) is False
    assert s.status == SessionStatus.FAILED
    assert s.error == "no se pudo lanzar" and s.completed_at


# --- cancel_session ----------------------------------------------------


class _StubbornProc:
    def __init__(self, finished: bool = False) -> None:
        self.finished = finished
        self.terminated = self.killed = False

    def poll(self):
        return 0 if self.finished else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("opencode", timeout)

    def kill(self):
        self.killed = True


def test_cancel_unknown_session_returns_false(tmp_path, monkeypatch):
    assert _manager(tmp_path, monkeypatch).cancel_session("oc_nope") is False


def test_cancel_kills_process_that_ignores_terminate(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    proc = _StubbornProc()
    mgr._processes[s.session_id] = proc
    assert mgr.cancel_session(s.session_id) is True
    assert proc.terminated and proc.killed
    assert s.status == SessionStatus.CANCELLED
    assert s.session_id not in mgr._processes


def test_cancel_does_not_signal_already_finished_process(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    proc = _StubbornProc(finished=True)
    mgr._processes[s.session_id] = proc
    assert mgr.cancel_session(s.session_id) is True
    assert not proc.terminated and not proc.killed
    assert s.status == SessionStatus.CANCELLED


# --- consultas ---------------------------------------------------------


def test_list_and_running_sessions_filter_by_status(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    a = mgr.create_session(str(project), "a")
    b = mgr.create_session(str(project), "b")
    b.status = SessionStatus.RUNNING
    assert mgr.get_running_sessions() == [b]
    assert mgr.list_sessions(SessionStatus.CREATED) == [a]
    assert set(s.session_id for s in mgr.list_sessions()) == {a.session_id, b.session_id}


def test_get_session_log_tails_and_handles_missing(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    assert mgr.get_session_log("oc_nope") == ""
    s = mgr.create_session(str(project), "t")
    assert mgr.get_session_log(s.session_id) == ""  # log aún no existe
    Path(s.log_file).write_text("\n".join(f"l{i}" for i in range(10)), encoding="utf-8")
    assert mgr.get_session_log(s.session_id, tail=3) == "l7\nl8\nl9"


def test_cleanup_completed_removes_only_old_terminal_sessions(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    old = datetime.now(timezone.utc) - timedelta(days=40)
    recent = datetime.now(timezone.utc) - timedelta(days=1)

    viejo = mgr.create_session(str(project), "viejo")
    viejo.status, viejo.completed_at = SessionStatus.COMPLETED, old.isoformat()
    nuevo = mgr.create_session(str(project), "nuevo")
    nuevo.status, nuevo.completed_at = SessionStatus.FAILED, recent.isoformat()
    sin_fecha = mgr.create_session(str(project), "sin fecha")
    sin_fecha.status = SessionStatus.CANCELLED
    roto = mgr.create_session(str(project), "roto")
    roto.status, roto.completed_at = SessionStatus.CANCELLED, "no-es-fecha"
    corriendo = mgr.create_session(str(project), "corriendo")
    corriendo.status, corriendo.completed_at = SessionStatus.RUNNING, old.isoformat()

    assert mgr.cleanup_completed(max_age_days=30) == 1
    assert mgr.get_session(viejo.session_id) is None
    saved = json.loads((tmp_path / "queue.json").read_text(encoding="utf-8"))
    assert viejo.session_id not in saved and len(saved) == 4
    # Segunda pasada: nada que borrar.
    assert mgr.cleanup_completed(max_age_days=30) == 0


# --- _monitor_process --------------------------------------------------


class _DoneProc:
    def __init__(self, rc: int) -> None:
        self.returncode = rc

    def poll(self):
        return self.returncode


async def test_monitor_process_without_process_is_noop(tmp_path, monkeypatch):
    mgr = _manager(tmp_path, monkeypatch)
    assert await mgr._monitor_process("oc_nope") is None


async def test_monitor_process_with_forgotten_session_is_noop(tmp_path, monkeypatch):
    mgr = _manager(tmp_path, monkeypatch)
    mgr._processes["oc_x"] = _DoneProc(0)
    await mgr._monitor_process("oc_x")
    assert "oc_x" in mgr._processes  # no tocó nada


async def test_monitor_process_nonzero_exit_marks_failed(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    mgr._processes[s.session_id] = _DoneProc(2)
    await mgr._monitor_process(s.session_id)
    assert s.status == SessionStatus.FAILED and s.exit_code == 2
    assert s.error == "opencode terminó con código 2"
    assert s.result_summary == ""  # sin log, sin resumen


# --- _generate_summary -------------------------------------------------


def test_generate_summary_keeps_last_20_lines(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    Path(s.log_file).write_text("\n".join(str(i) for i in range(30)), encoding="utf-8")
    mgr._generate_summary(s)
    assert s.result_summary.splitlines() == [str(i) for i in range(10, 30)]


def test_generate_summary_handles_unreadable_log(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    Path(s.log_file).mkdir()  # existe pero no se puede leer como texto
    mgr._generate_summary(s)
    assert s.result_summary == "(No se pudo generar resumen)"


# --- _notify_status ----------------------------------------------------


class _BrokenBus:
    def publish(self, event):
        raise RuntimeError("bus caído")


def test_notify_status_swallows_callback_and_bus_errors(tmp_path, monkeypatch, project):
    calls = []

    def bad_cb(sid, st):
        calls.append((sid, st))
        raise RuntimeError("callback roto")

    mgr = _manager(tmp_path, monkeypatch, on_status_change=bad_cb, event_bus=_BrokenBus())
    s = mgr.create_session(str(project), "t")
    mgr._notify_status(s)  # no debe propagar
    assert calls == [(s.session_id, SessionStatus.CREATED)]


# --- persistencia ------------------------------------------------------


def test_save_sessions_failure_is_logged_not_raised(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    warnings = []
    monkeypatch.setattr(manager_module.log, "warning", lambda msg, *a: warnings.append(msg))
    mgr._queue_file = tmp_path / "queue_dir"
    mgr._queue_file.mkdir()
    mgr.create_session(str(project), "t")
    assert any("No se pudieron guardar" in w for w in warnings)


def test_load_sessions_skips_corrupt_entries(tmp_path, monkeypatch):
    good = OpenCodeSession(session_id="oc_ok", project_path="p", task="t").to_dict()
    (tmp_path / "queue.json").write_text(
        json.dumps({"oc_ok": good, "oc_bad": {"status": "running"}, "oc_bad2": {"status": "zzz"}}),
        encoding="utf-8",
    )
    mgr = _manager(tmp_path, monkeypatch)
    assert list(mgr._sessions) == ["oc_ok"]


def test_load_sessions_survives_invalid_json(tmp_path, monkeypatch):
    (tmp_path / "queue.json").write_text("{no es json", encoding="utf-8")
    warnings = []
    monkeypatch.setattr(manager_module.log, "warning", lambda msg, *a: warnings.append(msg))
    mgr = _manager(tmp_path, monkeypatch)
    assert mgr._sessions == {}
    assert any("No se pudieron cargar" in w for w in warnings)


# --- _ensure_global_agent ----------------------------------------------


def test_ensure_global_agent_skips_identical_copy(tmp_path, monkeypatch):
    src = tmp_path / "src" / "jarvis-autonomous.md"
    src.parent.mkdir()
    src.write_text("agente", encoding="utf-8")
    dst_dir = tmp_path / "global"
    dst_dir.mkdir()
    dst = dst_dir / "jarvis-autonomous.md"
    dst.write_text("agente", encoding="utf-8")
    os.utime(dst, (1, 1))
    monkeypatch.setattr(manager_module, "_PROJECT_AGENT_FILE", src)
    monkeypatch.setattr(manager_module, "_GLOBAL_AGENT_DIR", dst_dir)
    manager_module._ensure_global_agent()
    assert dst.stat().st_mtime == 1  # no se reescribió


def test_ensure_global_agent_tolerates_os_errors(tmp_path, monkeypatch):
    src = tmp_path / "jarvis-autonomous.md"
    src.write_text("agente", encoding="utf-8")
    blocker = tmp_path / "es_un_archivo"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(manager_module, "_PROJECT_AGENT_FILE", src)
    monkeypatch.setattr(manager_module, "_GLOBAL_AGENT_DIR", blocker)
    warnings = []
    monkeypatch.setattr(manager_module.log, "warning", lambda msg, *a: warnings.append(msg))
    manager_module._ensure_global_agent()  # no debe lanzar
    assert blocker.read_text(encoding="utf-8") == "x"
    assert any("No se pudo instalar" in w for w in warnings)


# --- opencode_bridge ---------------------------------------------------


def test_start_tool_confirmation_details_truncates_long_tasks(tmp_path, monkeypatch):
    tool = OpenCodeStartTool(_manager(tmp_path, monkeypatch))
    corto = tool.confirmation_details({"ruta_proyecto": "C:/p", "tarea": "hacer x"})
    assert "Proyecto: C:/p" in corto and "Tarea: hacer x\n" in corto
    largo = tool.confirmation_details({"ruta_proyecto": "C:/p", "tarea": "y" * 250})
    assert f"Tarea: {'y' * 200}...\n" in largo
    assert "acceso completo" in tool.confirmation_details({})


async def test_status_tool_formats_all_optional_fields(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    s.started_at, s.completed_at = "2026-01-01T00:00", "2026-01-01T01:00"
    s.error, s.exit_code, s.status = "falló", 1, SessionStatus.FAILED
    res = await OpenCodeStatusTool(mgr).execute(session_id=s.session_id, ver_log=True)
    assert res.success
    for frag in ("Estado: failed", "Iniciada: 2026-01-01T00:00", "Completada: 2026-01-01T01:00",
                 "Error: falló", "Exit code: 1"):
        assert frag in res.output
    assert "Log reciente" not in res.output  # log vacío: no se agrega sección


async def test_status_tool_omits_optional_fields_when_empty(tmp_path, monkeypatch, project):
    mgr = _manager(tmp_path, monkeypatch)
    s = mgr.create_session(str(project), "t")
    res = await OpenCodeStatusTool(mgr).execute(session_id=s.session_id)
    assert "Iniciada" not in res.output and "Exit code" not in res.output
    assert "Error:" not in res.output and "Completada" not in res.output


async def test_status_tool_with_no_sessions_at_all(tmp_path, monkeypatch):
    res = await OpenCodeStatusTool(_manager(tmp_path, monkeypatch)).execute()
    assert res.success
    assert res.output == "=== Sesiones opencode ===\n\nNo hay sesiones en ejecución."

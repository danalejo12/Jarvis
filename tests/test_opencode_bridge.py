from __future__ import annotations

import asyncio
from typing import Any

from app.interfaces.tool import RiskLevel
from app.opencode.manager import OpenCodeSession, SessionStatus
from app.tools.opencode_bridge import (
    OpenCodeCancelTool,
    OpenCodeLogTool,
    OpenCodeStartTool,
    OpenCodeStatusTool,
)


class _FakeManager:
    """Doble de `OpenCodeManager` — a las tools no les importa CÓMO se
    lanza opencode, solo que llamen a los métodos correctos con los
    argumentos correctos. Sin esto, probar `OpenCodeStartTool` de verdad
    lanzaría el binario real de opencode."""

    def __init__(self) -> None:
        self.sessions: dict[str, OpenCodeSession] = {}
        self.start_calls: list[tuple[str, Any]] = []
        self.cancel_calls: list[str] = []
        self.start_should_succeed = True

    def create_session(self, project_path: str, task: str, tags=None) -> OpenCodeSession:
        session = OpenCodeSession(
            session_id="oc_test0001",
            project_path=project_path,
            task=task,
            tags=tags or [],
        )
        self.sessions[session.session_id] = session
        return session

    def start_session(self, session_id: str, loop) -> bool:
        self.start_calls.append((session_id, loop))
        session = self.sessions[session_id]
        if self.start_should_succeed:
            session.status = SessionStatus.RUNNING
            return True
        session.status = SessionStatus.FAILED
        session.error = "boom"
        return False

    def get_session(self, session_id: str) -> OpenCodeSession | None:
        return self.sessions.get(session_id)

    def get_session_log(self, session_id: str, tail: int = 100) -> str:
        return self._log if session_id in self.sessions else ""

    _log = ""

    def get_running_sessions(self) -> list[OpenCodeSession]:
        return [s for s in self.sessions.values() if s.status == SessionStatus.RUNNING]

    def list_sessions(self, status=None) -> list[OpenCodeSession]:
        sessions = list(self.sessions.values())
        return [s for s in sessions if status is None or s.status == status]

    def cancel_session(self, session_id: str) -> bool:
        self.cancel_calls.append(session_id)
        return session_id in self.sessions


def test_opencode_start_tool_is_high_risk():
    assert OpenCodeStartTool(_FakeManager()).risk_level == RiskLevel.HIGH


async def test_opencode_start_tool_rejects_a_nonexistent_path(tmp_path):
    tool = OpenCodeStartTool(_FakeManager())

    result = await tool.execute(ruta_proyecto=str(tmp_path / "no-existe"), tarea="hacer algo")

    assert result.success is False
    assert "no existe" in result.error.lower()


async def test_opencode_start_tool_rejects_a_file_as_project(tmp_path):
    archivo = tmp_path / "archivo.txt"
    archivo.write_text("x", encoding="utf-8")
    tool = OpenCodeStartTool(_FakeManager())

    result = await tool.execute(ruta_proyecto=str(archivo), tarea="hacer algo")

    assert result.success is False
    assert "directorio" in result.error.lower()


async def test_opencode_start_tool_starts_in_background_and_returns_immediately(tmp_path):
    manager = _FakeManager()
    tool = OpenCodeStartTool(manager)

    result = await tool.execute(ruta_proyecto=str(tmp_path), tarea="implementar X")

    assert result.success is True
    assert "segundo plano" in result.output.lower()
    assert "oc_test0001" in result.output
    # Nunca `start_session_sync`: la tool no debe bloquear esperando a que
    # opencode termine, así que el manager falso solo ve `start_session`.
    assert len(manager.start_calls) == 1
    session_id, loop = manager.start_calls[0]
    assert session_id == "oc_test0001"
    assert loop is asyncio.get_running_loop()


async def test_opencode_start_tool_reports_the_manager_error_when_start_fails(tmp_path):
    manager = _FakeManager()
    manager.start_should_succeed = False
    tool = OpenCodeStartTool(manager)

    result = await tool.execute(ruta_proyecto=str(tmp_path), tarea="tarea")

    assert result.success is False
    assert "boom" in result.error


async def test_opencode_status_tool_reports_unknown_session():
    tool = OpenCodeStatusTool(_FakeManager())

    result = await tool.execute(session_id="oc_no_existe")

    assert result.success is False
    assert "no encontrada" in result.error.lower()


async def test_opencode_status_tool_formats_a_known_session(tmp_path):
    manager = _FakeManager()
    manager.create_session(str(tmp_path), "una tarea")
    tool = OpenCodeStatusTool(manager)

    result = await tool.execute(session_id="oc_test0001")

    assert result.success is True
    assert "oc_test0001" in result.output
    assert "una tarea" in result.output


async def test_opencode_status_tool_includes_log_tail_when_requested(tmp_path):
    manager = _FakeManager()
    manager.create_session(str(tmp_path), "una tarea")
    manager._log = "línea de log reciente"
    tool = OpenCodeStatusTool(manager)

    result = await tool.execute(session_id="oc_test0001", ver_log=True)

    assert "línea de log reciente" in result.output


async def test_opencode_status_tool_summarizes_all_sessions_without_a_session_id(tmp_path):
    manager = _FakeManager()
    manager.create_session(str(tmp_path), "tarea en curso")
    manager.sessions["oc_test0001"].status = SessionStatus.RUNNING
    tool = OpenCodeStatusTool(manager)

    result = await tool.execute()

    assert result.success is True
    assert "En ejecución: 1" in result.output


async def test_opencode_cancel_tool_reports_success():
    manager = _FakeManager()
    manager.create_session("/tmp/proyecto", "tarea")
    tool = OpenCodeCancelTool(manager)

    result = await tool.execute(session_id="oc_test0001")

    assert result.success is True
    assert manager.cancel_calls == ["oc_test0001"]


async def test_opencode_cancel_tool_reports_failure_for_unknown_session():
    tool = OpenCodeCancelTool(_FakeManager())

    result = await tool.execute(session_id="oc_no_existe")

    assert result.success is False


async def test_opencode_log_tool_reports_unknown_session():
    tool = OpenCodeLogTool(_FakeManager())

    result = await tool.execute(session_id="oc_no_existe")

    assert result.success is False


async def test_opencode_log_tool_reports_an_empty_log_honestly(tmp_path):
    manager = _FakeManager()
    manager.create_session(str(tmp_path), "tarea")
    tool = OpenCodeLogTool(manager)

    result = await tool.execute(session_id="oc_test0001")

    assert result.success is True
    assert "vacío" in result.output.lower()


async def test_opencode_log_tool_returns_the_log_content(tmp_path):
    manager = _FakeManager()
    manager.create_session(str(tmp_path), "tarea")
    manager._log = "contenido real del log"
    tool = OpenCodeLogTool(manager)

    result = await tool.execute(session_id="oc_test0001")

    assert result.output == "contenido real del log"

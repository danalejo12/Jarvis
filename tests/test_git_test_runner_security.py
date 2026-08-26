from __future__ import annotations

import subprocess
from pathlib import Path

from app.application.events import Event, EventBus
from app.database.db import connect, init_db
from app.security.audit import AuditLogger
from app.security.confirmation import AutoDenyConfirmationProvider
from app.security.file_policy import FileAccessPolicy
from app.security.permissions import PermissionManager
from app.tools.git import GitTool
from app.tools.router import ToolRouter
from app.tools.test_runner import TestRunnerTool


def _run(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _init_repo(path: Path) -> None:
    _run("init", cwd=path)
    _run("config", "user.email", "test@example.com", cwd=path)
    _run("config", "user.name", "Test User", cwd=path)
    _run("config", "commit.gpgsign", "false", cwd=path)


def _fake_confirmation(answer: bool):
    class _Confirmation:
        def __init__(self) -> None:
            self.asked = False

        async def confirm(self, message: str) -> bool:
            self.asked = True
            return answer

    return _Confirmation()


def _permission_manager(tmp_path: Path, *, answer: bool) -> tuple[PermissionManager, object, Path]:
    confirmation = _fake_confirmation(answer)
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    audit = AuditLogger(db_path)
    return PermissionManager(confirmation, audit, confirm_medium_risk=True), confirmation, db_path


def _audit_rows(db_path: Path, tool_name: str) -> list:
    with connect(db_path) as conn:
        cursor = conn.execute("SELECT * FROM audit_log WHERE tool_name = ? ORDER BY id", (tool_name,))
        return cursor.fetchall()


# --- GitTool a través de ToolRouter: PermissionManager sigue siendo autoritativo ---


async def test_git_commit_through_tool_router_requires_confirmation(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "f.txt").write_text("x", encoding="utf-8")

    permissions, confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((repo,))
    router = ToolRouter(permission_manager=permissions)
    router.register(GitTool(policy, repo))

    await router.execute("git", {"operacion": "add_all"})
    result = await router.execute("git", {"operacion": "commit", "mensaje": "via router"})

    assert confirmation.asked is True  # PermissionManager sí pidió confirmación (MEDIUM)
    assert result.success is True


async def test_git_commit_through_tool_router_is_denied_when_confirmation_is_denied(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "f.txt").write_text("x", encoding="utf-8")

    permissions, confirmation, _db = _permission_manager(tmp_path, answer=False)
    policy = FileAccessPolicy((repo,))
    router = ToolRouter(permission_manager=permissions)
    router.register(GitTool(policy, repo))

    await router.execute("git", {"operacion": "add_all"})
    result = await router.execute("git", {"operacion": "commit", "mensaje": "no debería aplicarse"})

    assert confirmation.asked is True
    assert result.success is False
    assert result.metadata["error_type"] == "permission_denied"

    # el commit NUNCA se aplicó de verdad — no solo el ToolResult dice que falló
    log = subprocess.run(
        ["git", "log", "--oneline"], cwd=repo, capture_output=True, text=True
    )
    assert log.returncode != 0 or "no debería aplicarse" not in log.stdout


async def test_git_commit_denied_by_default_auto_deny_confirmation(tmp_path):
    """Sin nadie mirando la pantalla (ej. una automatización), commit se
    niega solo — mismo comportamiento que cualquier otra tool MEDIUM+."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "f.txt").write_text("x", encoding="utf-8")
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    audit = AuditLogger(db_path)
    permissions = PermissionManager(AutoDenyConfirmationProvider(), audit)
    policy = FileAccessPolicy((repo,))
    router = ToolRouter(permission_manager=permissions)
    router.register(GitTool(policy, repo))

    await router.execute("git", {"operacion": "add_all"})
    result = await router.execute("git", {"operacion": "commit", "mensaje": "x"})

    assert result.success is False
    assert result.metadata["error_type"] == "permission_denied"


async def test_git_read_operations_through_tool_router_never_ask_for_confirmation(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "f.txt").write_text("x", encoding="utf-8")

    permissions, confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((repo,))
    router = ToolRouter(permission_manager=permissions)
    router.register(GitTool(policy, repo))

    result = await router.execute("git", {"operacion": "repository_status"})

    assert result.success is True
    assert confirmation.asked is False


async def test_git_mutating_operations_are_audited(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "f.txt").write_text("x", encoding="utf-8")

    permissions, _confirmation, db_path = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((repo,))
    router = ToolRouter(permission_manager=permissions)
    router.register(GitTool(policy, repo))

    await router.execute("git", {"operacion": "add_all"})
    await router.execute("git", {"operacion": "commit", "mensaje": "auditado"})

    rows = _audit_rows(db_path, "git")
    acciones_autorizadas = [r for r in rows if r["authorized"] == 1]
    assert len(acciones_autorizadas) >= 2  # add_all + commit, ambas MEDIUM, ambas auditadas
    assert all(r["risk_level"] == 2 for r in acciones_autorizadas)  # RiskLevel.MEDIUM


async def test_git_dangerous_operations_are_not_reachable_even_through_the_router(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)

    permissions, _confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((repo,))
    router = ToolRouter(permission_manager=permissions)
    router.register(GitTool(policy, repo))

    # "reset_hard" no es una operación real de GitTool — ni siquiera existe
    # como para intentar bypassear el permiso: falla como operación inválida.
    result = await router.execute("git", {"operacion": "reset_hard"})

    assert result.success is False


async def test_git_events_never_leak_commit_message_or_parameters(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "f.txt").write_text("x", encoding="utf-8")

    permissions, _confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((repo,))
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    router = ToolRouter(permission_manager=permissions, event_bus=bus)
    router.register(GitTool(policy, repo, event_bus=bus))

    await router.execute("git", {"operacion": "add_all"})
    await router.execute("git", {"operacion": "commit", "mensaje": "mensaje-secreto-de-prueba"})

    generic_tool_events = [e for e in seen if e.type in ("tool.started", "tool.finished")]
    assert generic_tool_events  # sí hubo eventos genéricos
    for event in generic_tool_events:
        assert "mensaje-secreto-de-prueba" not in str(event.payload)
        assert "parameters" not in event.payload
        assert "output" not in event.payload
    # git.commit_created SÍ lleva el mensaje — es información de dominio real
    # (no un secreto filtrado), a propósito, para que un consumidor futuro
    # (ej. Mission Control) pueda mostrar "se creó el commit: <mensaje>".
    commit_events = [e for e in seen if e.type == "git.commit_created"]
    assert len(commit_events) == 1
    assert commit_events[0].payload["message"] == "mensaje-secreto-de-prueba"


# --- TestRunnerTool a través de ToolRouter -----------------------------------


async def test_test_runner_run_through_tool_router_requires_confirmation(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    permissions, confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((tmp_path,))
    router = ToolRouter(permission_manager=permissions)
    router.register(TestRunnerTool(policy, tmp_path))

    result = await router.execute("ejecutar_tests", {"operacion": "run", "framework": "pytest"})

    assert confirmation.asked is True
    assert result.success is True


async def test_test_runner_discover_through_tool_router_never_asks_for_confirmation(tmp_path):
    permissions, confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((tmp_path,))
    router = ToolRouter(permission_manager=permissions)
    router.register(TestRunnerTool(policy, tmp_path))

    result = await router.execute("ejecutar_tests", {"operacion": "discover"})

    assert result.success is True
    assert confirmation.asked is False


async def test_test_runner_run_denied_by_default_auto_deny_confirmation(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    audit = AuditLogger(db_path)
    permissions = PermissionManager(AutoDenyConfirmationProvider(), audit)
    policy = FileAccessPolicy((tmp_path,))
    router = ToolRouter(permission_manager=permissions)
    router.register(TestRunnerTool(policy, tmp_path))

    result = await router.execute("ejecutar_tests", {"operacion": "run", "framework": "pytest"})

    assert result.success is False
    assert result.metadata["error_type"] == "permission_denied"


async def test_test_runner_run_is_audited(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    permissions, _confirmation, db_path = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((tmp_path,))
    router = ToolRouter(permission_manager=permissions)
    router.register(TestRunnerTool(policy, tmp_path))

    await router.execute("ejecutar_tests", {"operacion": "run", "framework": "pytest"})

    rows = _audit_rows(db_path, "ejecutar_tests")
    assert any(r["authorized"] == 1 for r in rows)


async def test_test_runner_cannot_smuggle_a_raw_shell_command_through_the_router(tmp_path):
    marker = tmp_path / "pwned.txt"
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    permissions, _confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((tmp_path,))
    router = ToolRouter(permission_manager=permissions)
    router.register(TestRunnerTool(policy, tmp_path))

    await router.execute(
        "ejecutar_tests",
        {"operacion": "run", "framework": "pytest", "argumentos": [f"; New-Item {marker}"]},
    )

    assert not marker.exists()


async def test_test_runner_events_never_leak_raw_output(tmp_path):
    (tmp_path / "test_ok.py").write_text(
        "def test_ok():\n    assert 'clave-secreta-de-prueba' or True\n", encoding="utf-8"
    )

    permissions, _confirmation, _db = _permission_manager(tmp_path, answer=True)
    policy = FileAccessPolicy((tmp_path,))
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    router = ToolRouter(permission_manager=permissions, event_bus=bus)
    router.register(TestRunnerTool(policy, tmp_path, event_bus=bus))

    await router.execute("ejecutar_tests", {"operacion": "run", "framework": "pytest"})

    generic_tool_events = [e for e in seen if e.type in ("tool.started", "tool.finished")]
    for event in generic_tool_events:
        assert "parameters" not in event.payload
        assert "output" not in event.payload

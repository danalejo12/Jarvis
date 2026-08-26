from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from app.application.events import Event, EventBus
from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools.git import GitTool


def _run(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _init_repo(path: Path) -> None:
    _run("init", cwd=path)
    _run("config", "user.email", "test@example.com", cwd=path)
    _run("config", "user.name", "Test User", cwd=path)
    _run("config", "commit.gpgsign", "false", cwd=path)


def _tool_for(root: Path, *, event_bus: EventBus | None = None) -> GitTool:
    policy = FileAccessPolicy((root,))
    return GitTool(policy, root, event_bus=event_bus, timeout_seconds=15)


def _data(result) -> dict:
    assert result.success is True, result.error
    return json.loads(result.output)


def _error_data(result) -> dict:
    assert result.success is False
    return json.loads(result.error)


# --- detección de repositorio -----------------------------------------------


async def test_repository_status_on_non_git_directory_returns_structured_error(tmp_path, monkeypatch):
    tool = _tool_for(tmp_path)

    import app.tools.git as git_module

    async def _no_repo(*args, **kwargs):
        from app.tools.process_utils import ProcessResult
        return ProcessResult(returncode=128, stdout="", stderr="fatal: not a git repository", timed_out=False)

    monkeypatch.setattr(git_module, "run_subprocess", _no_repo)

    result = await tool.execute(operacion="repository_status")

    data = _error_data(result)
    assert data == {"success": False, "repository": False, "error": "NOT_A_GIT_REPOSITORY"}


async def test_does_not_crash_and_does_not_auto_initialize_a_repository(tmp_path):
    tool = _tool_for(tmp_path)

    await tool.execute(operacion="repository_status")

    assert not (tmp_path / ".git").exists()  # nunca se inicializa un repo solo


# --- ciclo de vida real completo (init -> status -> add -> commit -> diff -> commit) ---


async def test_full_real_git_lifecycle(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)

    (tmp_path / "archivo.txt").write_text("contenido inicial\n", encoding="utf-8")

    status = _data(await tool.execute(operacion="repository_status"))
    assert status["repository"] is True
    assert "archivo.txt" in status["untracked_files"]
    assert status["clean"] is False

    add_result = _data(await tool.execute(operacion="add", archivos=["archivo.txt"]))
    assert add_result["staged"] == ["archivo.txt"]

    status_after_add = _data(await tool.execute(operacion="repository_status"))
    assert "archivo.txt" in status_after_add["staged_files"]
    assert "archivo.txt" not in status_after_add["untracked_files"]

    commit_result = _data(await tool.execute(operacion="commit", mensaje="primer commit real"))
    assert commit_result["message"] == "primer commit real"
    assert commit_result["commit_hash"]
    assert len(commit_result["commit_hash"]) == 40  # hash real de git (sha1)

    real_hash = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
    ).stdout.strip()
    assert commit_result["commit_hash"] == real_hash

    status_after_commit = _data(await tool.execute(operacion="repository_status"))
    assert status_after_commit["clean"] is True

    (tmp_path / "archivo.txt").write_text("contenido inicial\nuna linea nueva\n", encoding="utf-8")

    diff_result = _data(await tool.execute(operacion="diff"))
    assert diff_result["files_changed"] == [{"path": "archivo.txt", "additions": 1, "deletions": 0}]
    assert "una linea nueva" in diff_result["patch"]
    assert diff_result["truncated"] is False

    await tool.execute(operacion="add", archivos=["archivo.txt"])

    staged_diff_result = _data(await tool.execute(operacion="staged_diff"))
    assert staged_diff_result["files_changed"] == [{"path": "archivo.txt", "additions": 1, "deletions": 0}]

    second_commit = _data(await tool.execute(operacion="commit", mensaje="segundo commit real"))
    assert second_commit["commit_hash"] != commit_result["commit_hash"]

    log_result = _data(await tool.execute(operacion="log"))
    subjects = [c["subject"] for c in log_result["commits"]]
    assert subjects == ["segundo commit real", "primer commit real"]
    assert log_result["commits"][0]["hash"] == second_commit["commit_hash"]


# --- status estructurado -----------------------------------------------------


async def test_status_reports_modified_and_deleted_files(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="base")

    (tmp_path / "a.txt").write_text("a modificado", encoding="utf-8")
    (tmp_path / "b.txt").unlink()

    status = _data(await tool.execute(operacion="repository_status"))
    assert "a.txt" in status["modified_files"]
    assert "b.txt" in status["deleted_files"]
    assert status["clean"] is False


# --- rama actual / listado de ramas ------------------------------------------


async def test_current_branch_returns_the_real_branch_name(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="init")

    real_branch = subprocess.run(
        ["git", "branch", "--show-current"], cwd=tmp_path, check=True, capture_output=True, text=True
    ).stdout.strip()

    result = _data(await tool.execute(operacion="current_branch"))
    assert result["branch"] == real_branch
    assert result["detached"] is False


async def test_list_branches_lists_real_branches_and_marks_the_current_one(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="init")
    _run("branch", "una-rama-nueva", cwd=tmp_path)

    result = _data(await tool.execute(operacion="list_branches"))
    names = {b["name"] for b in result["branches"]}
    assert "una-rama-nueva" in names
    current = [b for b in result["branches"] if b["current"]]
    assert len(current) == 1


# --- switch --------------------------------------------------------------


async def test_switch_moves_to_a_real_existing_branch(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="init")
    _run("branch", "otra-rama", cwd=tmp_path)

    result = _data(await tool.execute(operacion="switch", rama="otra-rama"))
    assert result["branch"] == "otra-rama"

    real_branch = subprocess.run(
        ["git", "branch", "--show-current"], cwd=tmp_path, check=True, capture_output=True, text=True
    ).stdout.strip()
    assert real_branch == "otra-rama"


async def test_switch_to_nonexistent_branch_returns_structured_error(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="init")

    result = await tool.execute(operacion="switch", rama="no-existe-esta-rama")

    data = _error_data(result)
    assert data["error"] == "GIT_SWITCH_FAILED"


async def test_checkout_operation_also_switches_branches(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="init")
    _run("branch", "rama-checkout", cwd=tmp_path)

    result = _data(await tool.execute(operacion="checkout", rama="rama-checkout"))
    assert result["branch"] == "rama-checkout"


# --- add / commit: validaciones reales ---------------------------------------


async def test_add_without_files_returns_structured_error(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="add")

    assert _error_data(result)["error"] == "NO_FILES_SPECIFIED"


async def test_add_only_stages_the_explicitly_requested_file(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")

    await tool.execute(operacion="add", archivos=["a.txt"])

    status = _data(await tool.execute(operacion="repository_status"))
    assert status["staged_files"] == ["a.txt"]
    assert "b.txt" in status["untracked_files"]


async def test_commit_with_empty_message_returns_structured_error(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")

    result = await tool.execute(operacion="commit", mensaje="   ")

    assert _error_data(result)["error"] == "EMPTY_COMMIT_MESSAGE"


async def test_commit_without_staged_changes_returns_nothing_to_commit(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="commit", mensaje="no debería aplicar")

    assert _error_data(result)["error"] == "NOTHING_TO_COMMIT"


# --- diff: truncamiento y secretos --------------------------------------------


async def test_diff_reports_truncated_for_a_huge_patch(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    archivo = tmp_path / "grande.txt"
    archivo.write_text("linea\n" * 10, encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="base")

    archivo.write_text("linea nueva muy larga " * 2000, encoding="utf-8")

    result = _data(await tool.execute(operacion="diff"))
    assert result["truncated"] is True
    assert len(result["patch"]) <= 20_000


async def test_diff_blocks_output_that_looks_like_a_secret(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    archivo = tmp_path / "config.txt"
    archivo.write_text("nada especial\n", encoding="utf-8")
    await tool.execute(operacion="add_all")
    await tool.execute(operacion="commit", mensaje="base")

    archivo.write_text("api_key: sk_test_secretoDeVerdadParaLaPrueba123\n", encoding="utf-8")

    result = await tool.execute(operacion="diff")

    assert _error_data(result)["error"] == "DIFF_CONTAINS_POSSIBLE_SECRET"


# --- log: límites --------------------------------------------------------------


async def test_log_returns_structured_commits(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    for i in range(3):
        (tmp_path / f"f{i}.txt").write_text(str(i), encoding="utf-8")
        await tool.execute(operacion="add_all")
        await tool.execute(operacion="commit", mensaje=f"commit {i}")

    result = _data(await tool.execute(operacion="log"))
    assert len(result["commits"]) == 3
    assert all({"hash", "author", "date", "subject"} <= c.keys() for c in result["commits"])
    assert result["commits"][0]["subject"] == "commit 2"  # más reciente primero


async def test_log_respects_limit_and_reports_truncated(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)
    for i in range(5):
        (tmp_path / f"f{i}.txt").write_text(str(i), encoding="utf-8")
        await tool.execute(operacion="add_all")
        await tool.execute(operacion="commit", mensaje=f"commit {i}")

    result = _data(await tool.execute(operacion="log", limite=2))
    assert len(result["commits"]) == 2
    assert result["truncated"] is True


async def test_log_before_any_commit_returns_structured_error(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="log")

    assert _error_data(result)["error"] == "NO_COMMITS_YET"


# --- seguridad: FileAccessPolicy, permisos, eventos, operaciones peligrosas ---


async def test_directory_outside_allowed_roots_is_denied(tmp_path):
    otro_dir = tmp_path / "otro"
    otro_dir.mkdir()
    _init_repo(otro_dir)
    allowed_root = tmp_path / "permitido"
    allowed_root.mkdir()
    tool = _tool_for(allowed_root)

    result = await tool.execute(operacion="repository_status", directorio=str(otro_dir))

    # Nunca opera silenciosamente fuera de los directorios permitidos — el
    # motivo exacto lo decide FileAccessPolicy (ya probado aparte), acá solo
    # importa que GitTool respete la negativa en vez de ignorarla.
    assert result.success is False


async def test_git_not_installed_returns_structured_error(tmp_path, monkeypatch):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path)

    async def _raise_not_found(*args, **kwargs):
        raise FileNotFoundError("git no encontrado")

    import app.tools.git as git_module

    monkeypatch.setattr(git_module, "run_subprocess", _raise_not_found)

    result = await tool.execute(operacion="repository_status")

    assert _error_data(result)["error"] == "GIT_NOT_INSTALLED"


def test_dangerous_operations_are_not_exposed_in_the_schema():
    dangerous = {"reset", "reset_hard", "clean", "push", "push_force", "branch_delete", "rebase"}
    allowed = set(GitTool.input_schema["properties"]["operacion"]["enum"])

    assert allowed.isdisjoint(dangerous)


def test_read_operations_are_safe_risk():
    tool = _tool_for(Path("."))
    for op in ("repository_status", "current_branch", "list_branches", "diff", "staged_diff", "log"):
        assert tool.risk_for({"operacion": op}) == RiskLevel.SAFE


def test_write_operations_require_medium_risk_confirmation():
    tool = _tool_for(Path("."))
    for op in ("add", "add_all", "commit", "checkout", "switch"):
        assert tool.risk_for({"operacion": op}) == RiskLevel.MEDIUM


async def test_commit_publishes_git_commit_created_event(tmp_path):
    _init_repo(tmp_path)
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe("git.commit_created", seen.append)
    tool = _tool_for(tmp_path, event_bus=bus)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")

    result = _data(await tool.execute(operacion="commit", mensaje="con evento"))

    assert len(seen) == 1
    assert seen[0].payload["commit_hash"] == result["commit_hash"]
    assert seen[0].payload["message"] == "con evento"


async def test_read_operations_never_publish_commit_created_event(tmp_path):
    _init_repo(tmp_path)
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe("git.commit_created", seen.append)
    tool = _tool_for(tmp_path, event_bus=bus)

    await tool.execute(operacion="repository_status")

    assert seen == []


async def test_without_event_bus_commit_still_works(tmp_path):
    _init_repo(tmp_path)
    tool = _tool_for(tmp_path, event_bus=None)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    await tool.execute(operacion="add_all")

    result = await tool.execute(operacion="commit", mensaje="sin bus")

    assert result.success is True

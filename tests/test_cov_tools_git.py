"""Ramas de error de app/tools/git.py.

Los caminos felices ya se prueban contra `git` real en test_tool_git.py.
Acá se usan dos técnicas: (1) repos reales desechables en tmp_path para
estados alcanzables de verdad (rename, HEAD desprendido, repo vacío), y
(2) un `_git` guionado para fallos que git real no produce de forma
determinista (p. ej. `status` que falla después de `rev-parse` exitoso)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from app.application.events import EventBus
from app.security.file_policy import FileAccessPolicy
from app.tools.git import GitTool
from app.tools.process_utils import ProcessResult

SECRETO = "sk_" + "a" * 24


def _ok(stdout: str = "") -> ProcessResult:
    return ProcessResult(returncode=0, stdout=stdout, stderr="", timed_out=False)


def _fail(stderr: str = "fatal") -> ProcessResult:
    return ProcessResult(returncode=1, stdout="", stderr=stderr, timed_out=False)


def _tool_guionado(tmp_path: Path, respuestas: dict[tuple[str, ...], ProcessResult], **kw: Any) -> tuple[GitTool, list]:
    """GitTool cuyo `_git` responde según el prefijo de args más largo que coincida."""
    tool = GitTool(FileAccessPolicy((tmp_path,)), tmp_path, **kw)
    llamadas: list[tuple[str, ...]] = []
    base = {("rev-parse", "--show-toplevel"): _ok(str(tmp_path))}
    base.update(respuestas)

    async def _git(directorio: Path, *args: str) -> ProcessResult:
        llamadas.append(args)
        for n in range(len(args), 0, -1):
            if args[:n] in base:
                return base[args[:n]]
        return _ok()

    tool._git = _git  # type: ignore[method-assign]
    return tool, llamadas


def _err(result) -> dict:
    assert result.success is False
    return json.loads(result.error)


def _out(result) -> dict:
    assert result.success is True, result.error
    return json.loads(result.output)


def _git_real(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
        env={"GIT_CONFIG_NOSYSTEM": "1", "HOME": str(cwd), "USERPROFILE": str(cwd),
             "PATH": __import__("os").environ["PATH"], "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
    ).stdout


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    _git_real(r, "init", "-q", "-b", "main")
    _git_real(r, "config", "user.email", "t@t")
    _git_real(r, "config", "user.name", "T")
    _git_real(r, "config", "commit.gpgsign", "false")
    return r


# ------------------------------------------------------------ confirmación


def test_confirmation_details_add_y_switch(tmp_path):
    tool = GitTool(FileAccessPolicy((tmp_path,)), tmp_path)
    assert tool.confirmation_details({"operacion": "add", "archivos": ["a.py", "b.py"]}).endswith("Archivos: a.py, b.py")
    assert tool.confirmation_details({"operacion": "add"}).endswith("Archivos: ")
    assert tool.confirmation_details({"operacion": "switch", "rama": "dev"}).endswith("Rama: dev")
    assert tool.confirmation_details({"operacion": "log"}) == f"Operación: log\nDirectorio: {tmp_path}"


# ---------------------------------------------------------- git real en tmp


async def test_status_real_con_rename_y_estados_mixtos(repo):
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    _git_real(repo, "add", "-A")
    _git_real(repo, "commit", "-q", "-m", "init")
    _git_real(repo, "mv", "a.txt", "c.txt")
    (repo / "b.txt").write_text("b2\n", encoding="utf-8")
    tool = GitTool(FileAccessPolicy((repo.parent,)), repo)
    data = _out(await tool.execute(operacion="repository_status"))
    assert data["renamed_files"] == ["a.txt -> c.txt"]
    assert data["staged_files"] == ["c.txt"]
    assert data["modified_files"] == ["b.txt"]
    assert data["clean"] is False


async def test_current_branch_real_detached_y_sin_commits(repo):
    tool = GitTool(FileAccessPolicy((repo.parent,)), repo)
    # HEAD desprendido real: `branch --show-current` sale vacío.
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    _git_real(repo, "add", "-A")
    _git_real(repo, "commit", "-q", "-m", "init")
    corto = _git_real(repo, "rev-parse", "--short", "HEAD").strip()
    _git_real(repo, "switch", "-q", "--detach", "HEAD")
    data = _out(await tool.execute(operacion="current_branch"))
    assert data == {"success": True, "repository": True, "branch": None, "detached": True, "commit": corto}


# ------------------------------------------------------------ no-repo en todas


@pytest.mark.parametrize("operacion,extra", [
    ("current_branch", {}), ("list_branches", {}), ("diff", {}), ("log", {}),
    ("add", {"archivos": ["x"]}), ("add_all", {}), ("commit", {"mensaje": "m"}), ("switch", {"rama": "x"}),
])
async def test_todas_las_operaciones_detectan_no_repo(tmp_path, operacion, extra):
    tool, _ = _tool_guionado(tmp_path, {("rev-parse", "--show-toplevel"): _fail("not a git repository")})
    assert _err(await tool.execute(operacion=operacion, **extra))["error"] == "NOT_A_GIT_REPOSITORY"


# ------------------------------------------------------------ fallos guionados


async def test_status_falla_y_sanitiza_secretos(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {("status",): _fail(f"error con {SECRETO}")})
    data = _err(await tool.execute(operacion="repository_status"))
    assert data["error"] == "GIT_STATUS_FAILED"
    assert SECRETO not in data["detail"] and "información sensible" in data["detail"]


async def test_status_lineas_vacias_rama_fallida_y_codigos_sin_cambio_en_arbol(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {
        ("branch", "--show-current"): _fail(),
        ("status",): _ok("\nA  nuevo.py\n T tipo.sh\n"),
    })
    data = _out(await tool.execute(operacion="repository_status"))
    assert data["branch"] is None
    assert data["staged_files"] == ["nuevo.py"]
    assert data["modified_files"] == [] and data["deleted_files"] == []


async def test_current_branch_sin_commits(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {
        ("branch", "--show-current"): _ok(""),
        ("rev-parse", "--short", "HEAD"): _fail(),
    })
    assert _err(await tool.execute(operacion="current_branch"))["error"] == "NO_COMMITS_YET"


async def test_list_branches_falla_y_saltea_lineas_vacias(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {("branch",): _fail("boom")})
    assert _err(await tool.execute(operacion="list_branches")) == {
        "success": False, "error": "GIT_BRANCH_LIST_FAILED", "detail": "boom"
    }
    tool, _ = _tool_guionado(tmp_path, {("branch",): _ok("main\x1f*\n  \ndev\x1f \n")})
    assert _out(await tool.execute(operacion="list_branches"))["branches"] == [
        {"name": "main", "current": True}, {"name": "dev", "current": False}
    ]


async def test_diff_falla(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {("diff", "--cached", "--numstat"): _fail()})
    assert _err(await tool.execute(operacion="staged_diff"))["error"] == "GIT_DIFF_FAILED"


async def test_diff_numstat_ignora_lineas_vacias_y_malformadas(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {("diff", "--numstat"): _ok("\n1\t2\ta.py\nbasura\n-\t-\timg.png\n")})
    data = _out(await tool.execute(operacion="diff"))
    assert data["files_changed"] == [
        {"path": "a.py", "additions": 1, "deletions": 2},
        {"path": "img.png", "additions": None, "deletions": None},
    ]


async def test_log_limite_invalido_lineas_raras_y_total_no_numerico(tmp_path):
    tool, llamadas = _tool_guionado(tmp_path, {
        ("log",): _ok("h1\x1fAna\x1f2026\x1funo\n\nmal\x1fformada\n"),
        ("rev-list",): _ok("no-numero"),
    })
    data = _out(await tool.execute(operacion="log", limite="muchos"))
    assert data["limit"] == 20 and data["truncated"] is False
    assert data["commits"] == [{"hash": "h1", "author": "Ana", "date": "2026", "subject": "uno"}]
    assert ("log", "-n20", "--pretty=format:%H\x1f%an\x1f%aI\x1f%s") in llamadas


async def test_log_sin_commits(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {("log",): _fail()})
    assert _err(await tool.execute(operacion="log"))["error"] == "NO_COMMITS_YET"


async def test_add_y_add_all_fallan(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {("add",): _fail("pathspec")})
    assert _err(await tool.execute(operacion="add", archivos=["x"]))["error"] == "GIT_ADD_FAILED"
    assert _err(await tool.execute(operacion="add_all"))["detail"] == "pathspec"


async def test_commit_mensaje_vacio_y_commit_fallido(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {
        ("diff", "--cached", "--quiet"): _fail(),  # hay algo staged
        ("commit",): _fail("hook rechazó"),
    })
    assert _err(await tool.execute(operacion="commit", mensaje="  "))["error"] == "EMPTY_COMMIT_MESSAGE"
    assert _err(await tool.execute(operacion="commit", mensaje="m")) == {
        "success": False, "error": "GIT_COMMIT_FAILED", "detail": "hook rechazó"
    }


async def test_commit_sin_hash_no_publica_evento(tmp_path):
    bus = EventBus()
    eventos: list = []
    bus.subscribe("git.commit_created", eventos.append)
    tool, _ = _tool_guionado(tmp_path, {
        ("diff", "--cached", "--quiet"): _fail(),
        ("rev-parse", "HEAD"): _fail(),
        ("branch", "--show-current"): _ok("main"),
    }, event_bus=bus)
    data = _out(await tool.execute(operacion="commit", mensaje="m"))
    assert data == {"success": True, "commit_hash": None, "branch": "main", "message": "m"}
    assert eventos == []


async def test_commit_sin_event_bus(tmp_path):
    tool, _ = _tool_guionado(tmp_path, {
        ("diff", "--cached", "--quiet"): _fail(),
        ("rev-parse", "HEAD"): _ok("abc123"),
    })
    assert _out(await tool.execute(operacion="commit", mensaje="m"))["commit_hash"] == "abc123"


async def test_switch_sin_rama(tmp_path):
    tool, llamadas = _tool_guionado(tmp_path, {})
    assert _err(await tool.execute(operacion="checkout", rama=" "))["error"] == "NO_BRANCH_SPECIFIED"
    assert not any(a[0] == "switch" for a in llamadas)

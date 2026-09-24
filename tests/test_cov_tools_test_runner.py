"""Ramas restantes de app/tools/test_runner.py. `run_subprocess` se
reemplaza por un doble: nunca se lanza npm/npx/pytest real acá."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from app.security.file_policy import FileAccessPolicy
from app.tools import test_runner as tr
from app.tools.process_utils import ProcessResult
from app.tools.test_runner import MAX_OUTPUT_CHARS, TestRunnerTool


@pytest.fixture
def tool(tmp_path) -> TestRunnerTool:
    return TestRunnerTool(FileAccessPolicy((tmp_path,)), tmp_path)


@pytest.fixture
def fake_run(monkeypatch):
    llamadas: list[dict[str, Any]] = []
    salida = {"result": ProcessResult(returncode=0, stdout="", stderr="", timed_out=False)}

    async def _run(*cmd: str, cwd: Path, timeout_seconds: float, env: Any = None) -> ProcessResult:
        llamadas.append({"cmd": list(cmd), "timeout": timeout_seconds, "env": env})
        return salida["result"]

    monkeypatch.setattr(tr, "run_subprocess", _run)
    monkeypatch.setattr(tr.shutil, "which", lambda n: f"C:/bin/{n}.cmd")
    return llamadas, salida


async def test_operacion_desconocida(tool):
    r = await tool.execute(operacion="borrar")
    assert r.success is False and r.error == "Operación desconocida: 'borrar'."


# ----------------------------------------------------------------- discover


async def test_discover_detecta_todos_los_indicios(tool, tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "tox.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "setup.cfg").write_text("[tool:pytest]\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (tmp_path / "jest.config.js").write_text("", encoding="utf-8")
    (tmp_path / "vitest.config.ts").write_text("", encoding="utf-8")
    (tmp_path / "playwright.config.ts").write_text("", encoding="utf-8")
    (tmp_path / "package.json").write_text(json.dumps({
        "scripts": {"test": "jest"},
        "dependencies": {"jest": "1"},
        "devDependencies": {"vitest": "1", "@playwright/test": "1"},
    }), encoding="utf-8")
    data = json.loads((await tool.execute(operacion="discover")).output)
    por_nombre = {f["name"]: f for f in data["frameworks"]}
    assert por_nombre["pytest"]["reason"] == (
        "pytest.ini, tox.ini [pytest], setup.cfg [tool:pytest], pyproject.toml [tool.pytest.ini_options]"
    )
    for fw, conf in (("jest", "jest.config.*"), ("vitest", "vitest.config.*"), ("playwright", "playwright.config.*")):
        assert por_nombre[fw]["reason"] == f"{conf}, package.json dependencies"
    assert por_nombre["npm"]["detected"] is True


async def test_discover_package_json_invalido_se_ignora(tool, tmp_path):
    (tmp_path / "package.json").write_text("{no es json", encoding="utf-8")
    data = json.loads((await tool.execute(operacion="discover")).output)
    assert not any(f["detected"] for f in data["frameworks"])


def test_package_json_sin_dependencias_relevantes(tool, tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert tool._detect_jest(tmp_path)["detected"] is False
    assert tool._detect_vitest(tmp_path)["detected"] is False
    assert tool._detect_playwright(tmp_path)["detected"] is False


# ------------------------------------------------------------ build_command


def test_build_command_todos_los_frameworks(tool, monkeypatch):
    monkeypatch.setattr(tr.shutil, "which", lambda n: None)  # sin resolver: queda el nombre tal cual
    py = sys.executable
    assert tool._build_command("unittest", None, []) == [py, "-m", "unittest", "discover"]
    assert tool._build_command("unittest", "pkg.test_x", ["-v"]) == [py, "-m", "unittest", "pkg.test_x", "-v"]
    assert tool._build_command("npm", None, []) == ["npm", "test"]
    assert tool._build_command("npm", "a.test.js", ["--ci"]) == ["npm", "test", "--", "a.test.js", "--ci"]
    assert tool._build_command("npm", None, ["--ci"]) == ["npm", "test", "--", "--ci"]
    assert tool._build_command("jest", "a", ["-b"]) == ["npx", "jest", "a", "-b"]
    assert tool._build_command("vitest", None, []) == ["npx", "vitest", "run"]
    assert tool._build_command("vitest", "a", []) == ["npx", "vitest", "run", "a"]
    assert tool._build_command("playwright", None, []) == ["npx", "playwright", "test"]
    assert tool._build_command("playwright", "e2e", ["--headed"]) == ["npx", "playwright", "test", "e2e", "--headed"]
    assert tool._build_command("mocha", None, []) is None


# ---------------------------------------------------------------------- run


async def test_run_argumento_invalido(tool, fake_run):
    r = await tool.execute(operacion="run", framework="pytest", argumentos=["ok", "a\x00b"])
    data = json.loads(r.error)
    assert data["error"] == "INVALID_ARGUMENTS" and "a\\x00b" in data["detail"]
    assert fake_run[0] == []


async def test_run_timeout_invalido_usa_el_default(tool, fake_run):
    llamadas, _ = fake_run
    r = await tool.execute(operacion="run", framework="npm", timeout="pronto")
    assert r.success is True
    assert llamadas[0]["timeout"] == tr.DEFAULT_TIMEOUT_SECONDS
    assert llamadas[0]["env"] is None
    assert llamadas[0]["cmd"] == ["C:/bin/npm.cmd", "test"]


async def test_run_jest_parsea_resumen_y_trunca_salida(tool, fake_run):
    _, salida = fake_run
    stdout = "x" * (MAX_OUTPUT_CHARS + 10) + "\nTests:       2 failed, 3 passed, 1 skipped, 6 total\n"
    salida["result"] = ProcessResult(returncode=1, stdout=stdout, stderr="", timed_out=False)
    data = json.loads((await tool.execute(operacion="run", framework="jest")).output)
    assert (data["passed"], data["failed"], data["skipped"]) == (3, 2, 1)
    assert data["parse_status"] == "ok" and data["success"] is False
    assert data["output"].endswith("\n... (salida truncada)")
    assert len(data["output"]) == MAX_OUTPUT_CHARS + len("\n... (salida truncada)")


def test_parse_jest_like_sin_resumen_o_sin_conteos():
    assert TestRunnerTool._parse_jest_like("nada")["parse_status"] == "partial"
    r = TestRunnerTool._parse_jest_like("Tests:  0 total\n")
    assert r["parse_status"] == "partial" and r["passed"] is None


def test_parse_output_vitest_usa_parser_jest(tool):
    r = tool._parse_output("vitest", "Tests  4 passed (4)\nTests: 4 passed\n", "")
    assert r["passed"] == 4


# ------------------------------------------------------------ parse pytest


def test_parse_pytest_bloque_sin_lineas_E_y_failed_sin_detalle():
    texto = (
        "___________ test_a ___________\n"
        "    def test_a():\n"
        ">       assert False\n"
        "=========== short test summary info ===========\n"
        "FAILED t.py::test_a - assert False\n"
        "FAILED t.py::test_b - boom\n"
        "FAILED t.py - error de módulo\n"
        "=========== 3 failed in 0.1s ===========\n"
    )
    r = TestRunnerTool._parse_pytest(texto)
    assert r["failures"] == [
        {"test": "test_a", "file": "t.py", "message": "assert False"},
        {"test": "test_b", "file": "t.py", "message": "boom"},
        {"test": "t.py", "file": "t.py", "message": "error de módulo"},
    ]


def test_parse_pytest_failed_sin_mensaje():
    r = TestRunnerTool._parse_pytest("FAILED t.py::test_x\n1 failed\n")
    assert r["failures"] == [{"test": "t.py::test_x", "file": "t.py", "message": None}]
    assert r["failed"] == 1


def test_parse_pytest_error_de_coleccion_suma_un_fallo():
    texto = (
        "____________ ERROR collecting tests/test_a.py ____________\n"
        "ImportError while importing test module\n"
        "E   ModuleNotFoundError: No module named 'foo'\n"
        "=========== short test summary info ===========\n"
        "1 passed, 1 error in 0.2s\n"
    )
    r = TestRunnerTool._parse_pytest(texto)
    assert (r["passed"], r["failed"]) == (1, 1)
    assert r["failures"] == [
        {"test": None, "file": "tests/test_a.py", "message": "ModuleNotFoundError: No module named 'foo'"}
    ]


def test_parse_pytest_error_de_coleccion_sin_linea_E():
    texto = "____ ERROR collecting t.py ____\nalgo raro\n=========== 1 error ===========\n"
    r = TestRunnerTool._parse_pytest(texto)
    assert r["failures"] == [{"test": None, "file": "t.py", "message": "Error de colección (import/sintaxis)."}]
    assert r["failed"] == 1


def test_parse_pytest_counts_every_consecutive_collection_error():
    texto = (
        "==================================== ERRORS ====================================\n"
        "_________________________ ERROR collecting tests/test_a.py _________________________\n"
        "ImportError while importing test module 'tests/test_a.py'.\n"
        "E   ModuleNotFoundError: No module named 'foo'\n"
        "_________________________ ERROR collecting tests/test_b.py _________________________\n"
        "tests/test_b.py:3: in <module>\n"
        "E   SyntaxError: invalid syntax\n"
        "=========================== short test summary info ============================\n"
        "ERROR tests/test_a.py\nERROR tests/test_b.py\n"
        "!!!!!!!!!!!!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!!!!!!!!!!!!!\n"
    )

    r = TestRunnerTool._parse_pytest(texto)

    assert r["failed"] == 2
    assert [(f["file"], f["message"]) for f in r["failures"]] == [
        ("tests/test_a.py", "ModuleNotFoundError: No module named 'foo'"),
        ("tests/test_b.py", "SyntaxError: invalid syntax"),
    ]


async def test_run_reports_framework_unavailable_if_no_command_can_be_built(tool, fake_run, monkeypatch):
    # Guarda defensiva: un framework aceptado por la validación pero sin
    # comando en _build_command no debe ejecutar nada.
    monkeypatch.setattr(tool, "_build_command", lambda framework, target, argumentos: None)

    r = await tool.execute(operacion="run", framework="pytest")

    assert not r.success
    assert json.loads(r.error)["error"] == "FRAMEWORK_UNAVAILABLE"
    llamadas, _ = fake_run
    assert llamadas == []  # no se ejecutó ningún proceso

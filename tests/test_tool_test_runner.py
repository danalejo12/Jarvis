from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.application.events import Event, EventBus
from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools.test_runner import TestRunnerTool


def _tool_for(root: Path, *, event_bus: EventBus | None = None, default_timeout: float = 30) -> TestRunnerTool:
    policy = FileAccessPolicy((root,))
    return TestRunnerTool(policy, root, event_bus=event_bus, default_timeout_seconds=default_timeout)


def _data(result) -> dict:
    assert result.success is True, result.error
    return json.loads(result.output)


def _error_data(result) -> dict:
    assert result.success is False
    return json.loads(result.error)


def _write_pytest_project(root: Path) -> None:
    (root / "tests").mkdir()
    (root / "tests" / "test_pass.py").write_text(
        "def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8"
    )
    (root / "tests" / "test_fail.py").write_text(
        "def test_broken():\n    assert 1 == 2\n", encoding="utf-8"
    )


# --- discover: nunca ejecuta nada --------------------------------------------


async def test_discover_detects_pytest_from_real_test_files(tmp_path):
    _write_pytest_project(tmp_path)
    tool = _tool_for(tmp_path)

    result = _data(await tool.execute(operacion="discover"))

    pytest_entry = next(f for f in result["frameworks"] if f["name"] == "pytest")
    assert pytest_entry["detected"] is True


async def test_discover_reports_undetected_frameworks_honestly(tmp_path):
    tool = _tool_for(tmp_path)  # directorio vacío, sin ningún indicio

    result = _data(await tool.execute(operacion="discover"))

    for entry in result["frameworks"]:
        assert entry["detected"] is False
        assert entry["reason"] is None


async def test_discover_does_not_execute_anything(tmp_path):
    _write_pytest_project(tmp_path)
    marker = tmp_path / "no_deberia_existir.txt"
    (tmp_path / "conftest.py").write_text(
        f"import pathlib\npathlib.Path(r'{marker}').write_text('tests corrieron')\n", encoding="utf-8"
    )
    tool = _tool_for(tmp_path)

    await tool.execute(operacion="discover")

    assert not marker.exists()  # discover jamás corre pytest de verdad


async def test_discover_detects_npm_test_script(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "x", "scripts": {"test": "echo hola"}}), encoding="utf-8"
    )
    tool = _tool_for(tmp_path)

    result = _data(await tool.execute(operacion="discover"))

    npm_entry = next(f for f in result["frameworks"] if f["name"] == "npm")
    assert npm_entry["detected"] is True


async def test_discover_detects_jest_from_package_json_dependencies(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "x", "devDependencies": {"jest": "^29.0.0"}}), encoding="utf-8"
    )
    tool = _tool_for(tmp_path)

    result = _data(await tool.execute(operacion="discover"))

    jest_entry = next(f for f in result["frameworks"] if f["name"] == "jest")
    assert jest_entry["detected"] is True


# --- run: ejecución real de pytest -------------------------------------------


async def test_run_pytest_detects_real_passing_tests(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    tool = _tool_for(tmp_path)

    result = _data(await tool.execute(operacion="run", framework="pytest"))

    assert result["success"] is True
    assert result["exit_code"] == 0
    assert result["passed"] == 1
    assert result["failed"] in (0, None)
    assert result["framework"] == "pytest"
    assert result["duration"] > 0


async def test_run_pytest_detects_real_failing_tests(tmp_path):
    _write_pytest_project(tmp_path)
    tool = _tool_for(tmp_path)

    result = _data(await tool.execute(operacion="run", framework="pytest", target="tests"))

    assert result["success"] is False  # el veredicto de negocio SÍ refleja el fallo real
    assert result["exit_code"] != 0
    assert result["passed"] == 1
    assert result["failed"] == 1
    assert any(f["file"].endswith("test_fail.py") for f in result["failures"])


async def test_run_pytest_tool_result_succeeds_even_when_tests_fail(tmp_path):
    """`ToolResult.success` es sobre si la herramienta corrió bien, no sobre
    el veredicto de los tests — un test roto no es un malfuncionamiento."""
    _write_pytest_project(tmp_path)
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="run", framework="pytest", target="tests")

    assert result.success is True  # ToolResult a nivel herramienta
    data = json.loads(result.output)
    assert data["success"] is False  # veredicto real de negocio, adentro del payload


async def test_run_pytest_specific_test_target(tmp_path):
    _write_pytest_project(tmp_path)
    tool = _tool_for(tmp_path)

    result = _data(await tool.execute(operacion="run", framework="pytest", target="tests/test_pass.py"))

    assert result["passed"] == 1
    assert result["failed"] in (0, None)


async def test_run_pytest_specific_test_function_target(tmp_path):
    _write_pytest_project(tmp_path)
    tool = _tool_for(tmp_path)

    result = _data(
        await tool.execute(operacion="run", framework="pytest", target="tests/test_fail.py::test_broken")
    )

    assert result["failed"] == 1
    assert result["passed"] in (0, None)


async def test_fix_the_failing_test_and_rerun_shows_pass(tmp_path):
    """Verificación explícita del pedido: modificar el test roto y re-correr
    debe reflejar el cambio real, no un resultado cacheado/inventado."""
    _write_pytest_project(tmp_path)
    tool = _tool_for(tmp_path)

    before = _data(await tool.execute(operacion="run", framework="pytest", target="tests"))
    assert before["failed"] == 1

    (tmp_path / "tests" / "test_fail.py").write_text(
        "def test_broken():\n    assert 1 == 1\n", encoding="utf-8"
    )

    after = _data(await tool.execute(operacion="run", framework="pytest", target="tests"))
    assert after["failed"] in (0, None)
    assert after["passed"] == 2
    assert after["success"] is True


async def test_pytest_never_uses_stale_cached_bytecode_across_runs(tmp_path):
    """Regresión explícita: reescribir un archivo de test con contenido del
    MISMO tamaño en sucesión rápida puede colisionar con la resolución de
    mtime que usa el import de Python, sirviendo bytecode/assert-rewrite
    cacheado de la corrida anterior (el mensaje de assert queda viejo
    aunque la línea de código mostrada ya sea la nueva) — un resultado
    stale real, no una corrida fresca. `TestRunnerTool` fuerza
    `PYTHONDONTWRITEBYTECODE=1` para pytest/unittest específicamente para
    que esto nunca pueda pasar."""
    (tmp_path / "test_toggle.py").write_text("def test_x():\n    assert 1 == 2\n", encoding="utf-8")
    tool = _tool_for(tmp_path)

    first = _data(await tool.execute(operacion="run", framework="pytest"))
    assert first["failed"] == 1

    # Mismo tamaño de archivo que la versión anterior, a propósito — es
    # justo el caso que dispara la colisión si no se evita el cacheo.
    (tmp_path / "test_toggle.py").write_text("def test_x():\n    assert 1 == 1\n", encoding="utf-8")

    second = _data(await tool.execute(operacion="run", framework="pytest"))
    assert second["failed"] in (0, None)
    assert second["passed"] == 1
    assert second["success"] is True
    assert not (tmp_path / "__pycache__").exists()  # nunca se escribió bytecode


# --- run: timeout / cancelación reales ----------------------------------------


async def test_run_real_timeout_kills_the_real_process(tmp_path):
    marker = tmp_path / "no_deberia_existir.txt"
    (tmp_path / "test_lento.py").write_text(
        "import time, pathlib\n"
        "def test_lento():\n"
        "    time.sleep(5)\n"
        f"    pathlib.Path(r'{marker}').write_text('no debería llegar')\n",
        encoding="utf-8",
    )
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="run", framework="pytest", timeout=0.5)

    data = _error_data(result)
    assert data["timed_out"] is True
    import asyncio

    await asyncio.sleep(5.5)
    assert not marker.exists()


async def test_run_cancellation_kills_the_real_process(tmp_path):
    marker = tmp_path / "no_deberia_existir_cancel.txt"
    (tmp_path / "test_lento.py").write_text(
        "import time, pathlib\n"
        "def test_lento():\n"
        "    time.sleep(5)\n"
        f"    pathlib.Path(r'{marker}').write_text('no debería llegar')\n",
        encoding="utf-8",
    )
    tool = _tool_for(tmp_path)

    import asyncio

    task = asyncio.ensure_future(tool.execute(operacion="run", framework="pytest", timeout=30))
    await asyncio.sleep(1.0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    await asyncio.sleep(5.5)
    assert not marker.exists()


async def test_never_reports_success_after_timeout(tmp_path):
    (tmp_path / "test_lento.py").write_text(
        "import time\ndef test_lento():\n    time.sleep(5)\n", encoding="utf-8"
    )
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="run", framework="pytest", timeout=0.3)

    assert result.success is False


# --- run: npm test real (proceso real, sin depender de paquetes instalados) --


@pytest.mark.skipif(shutil.which("npm") is None, reason="npm no disponible en esta máquina")
async def test_run_npm_test_executes_a_real_process_and_detects_success(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "x", "version": "1.0.0", "scripts": {"test": f"{sys.executable.replace(chr(92), '/')} -c \"exit(0)\""}}),
        encoding="utf-8",
    )
    tool = _tool_for(tmp_path, default_timeout=30)

    result = _data(await tool.execute(operacion="run", framework="npm"))

    assert result["exit_code"] == 0
    assert result["success"] is True


@pytest.mark.skipif(shutil.which("npm") is None, reason="npm no disponible en esta máquina")
async def test_run_npm_test_executes_a_real_process_and_detects_failure(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "x", "version": "1.0.0", "scripts": {"test": f"{sys.executable.replace(chr(92), '/')} -c \"exit(1)\""}}),
        encoding="utf-8",
    )
    tool = _tool_for(tmp_path, default_timeout=30)

    result = _data(await tool.execute(operacion="run", framework="npm"))

    assert result["exit_code"] != 0
    assert result["success"] is False


# --- validaciones / errores estructurados -------------------------------------


async def test_run_unsupported_framework_returns_structured_error(tmp_path):
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="run", framework="mocha")

    assert _error_data(result)["error"] == "UNSUPPORTED_FRAMEWORK"


async def test_run_too_many_arguments_returns_structured_error(tmp_path):
    tool = _tool_for(tmp_path)

    result = await tool.execute(operacion="run", framework="pytest", argumentos=[f"-k{i}" for i in range(20)])

    assert _error_data(result)["error"] == "INVALID_ARGUMENTS"


async def test_run_framework_unavailable_does_not_crash(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"test": "echo x"}}), encoding="utf-8")
    tool = _tool_for(tmp_path)

    # "npx" casi siempre existe si node está instalado, así que forzamos un
    # framework cuyo binario no existe simulando un PATH vacío.
    import os

    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = ""
    try:
        result = await tool.execute(operacion="run", framework="jest")
    finally:
        os.environ["PATH"] = original_path

    data = _error_data(result)
    assert data["error"] == "FRAMEWORK_UNAVAILABLE"


async def test_directory_outside_allowed_roots_is_denied(tmp_path):
    otro = tmp_path / "otro"
    otro.mkdir()
    allowed = tmp_path / "permitido"
    allowed.mkdir()
    tool = _tool_for(allowed)

    result = await tool.execute(operacion="discover", directorio=str(otro))

    assert result.success is False


# --- riesgo / eventos ----------------------------------------------------------


def test_discover_is_safe_risk():
    tool = _tool_for(Path("."))
    assert tool.risk_for({"operacion": "discover"}) == RiskLevel.SAFE


def test_run_requires_medium_risk_confirmation():
    tool = _tool_for(Path("."))
    assert tool.risk_for({"operacion": "run"}) == RiskLevel.MEDIUM


async def test_run_publishes_test_finished_event_with_real_counts(tmp_path):
    _write_pytest_project(tmp_path)
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe("test.finished", seen.append)
    tool = _tool_for(tmp_path, event_bus=bus)

    await tool.execute(operacion="run", framework="pytest", target="tests")

    assert len(seen) == 1
    assert seen[0].payload["framework"] == "pytest"
    assert seen[0].payload["passed"] == 1
    assert seen[0].payload["failed"] == 1
    assert seen[0].payload["success"] is False


async def test_discover_never_publishes_test_finished_event(tmp_path):
    _write_pytest_project(tmp_path)
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe("test.finished", seen.append)
    tool = _tool_for(tmp_path, event_bus=bus)

    await tool.execute(operacion="discover")

    assert seen == []


async def test_without_event_bus_run_still_works(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    tool = _tool_for(tmp_path, event_bus=None)

    result = await tool.execute(operacion="run", framework="pytest")

    assert result.success is True


# --- no es "ejecutar comando arbitrario" --------------------------------------


async def test_run_never_uses_argumentos_as_a_raw_shell_command(tmp_path):
    marker = tmp_path / "pwned.txt"
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    tool = _tool_for(tmp_path)

    # Un intento de "inyección" vía argumentos — como se ejecuta con exec
    # (nunca shell), esto llega como un argumento LITERAL a pytest (que lo
    # va a rechazar como opción desconocida), nunca como un comando aparte.
    await tool.execute(
        operacion="run", framework="pytest",
        argumentos=[f"; echo pwned > {marker}"],
    )

    assert not marker.exists()

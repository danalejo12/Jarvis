"""ejecutar_codigo / mostrar_preview / detener_preview."""

from __future__ import annotations

import urllib.request

import pytest

import app.tools.code_runner as cr
from app.interfaces.tool import RiskLevel


@pytest.fixture
def tools(tmp_path, monkeypatch):
    async def fake_capture(url, destino, width=1280, height=900):
        destino.write_bytes(b"png")
        return destino

    monkeypatch.setattr(cr, "capture_screenshot", fake_capture)
    run, prev, stop = cr.build_code_tools(tmp_path)
    yield run, prev, stop
    prev._previews.stop_all()


async def test_python_runs_and_reports_generated_files(tools, tmp_path):
    run, _, _ = tools
    codigo = "print(6 * 7)\nopen('datos.csv', 'w').write('a,b')\n"
    r = await run.execute(lenguaje="python", codigo=codigo, proyecto="Mi Demo")
    assert r.success
    assert "42" in r.output
    proyecto = (tmp_path / "jarvis_code" / "mi-demo").resolve()
    assert str(proyecto / "datos.csv") in r.output
    assert (proyecto / "main.py").exists()


async def test_python_error_and_timeout_are_failures(tools):
    run, _, _ = tools
    r = await run.execute(lenguaje="python", codigo="raise SystemExit(3)")
    assert not r.success and "Código de salida: 3" in r.error
    r = await run.execute(lenguaje="python", codigo="import time\ntime.sleep(5)", timeout=1)
    assert not r.success and "timeout" in r.error


async def test_html_is_served_with_screenshot(tools):
    run, prev, _ = tools
    r = await run.execute(lenguaje="html", codigo="<h1>hola</h1>", proyecto="web")
    assert r.success and "Captura:" in r.output
    port = prev._previews.active()["web"]
    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=5).read()
    assert b"hola" in body


async def test_unsupported_language_and_bad_project_name(tools):
    run, _, _ = tools
    r = await run.execute(lenguaje="ruby", codigo="puts 1")
    assert not r.success
    # "../" se normaliza a un slug: nunca sale de jarvis_code.
    r = await run.execute(lenguaje="python", codigo="print(1)", proyecto="../../fuera")
    assert r.success and "jarvis_code" in r.output


def test_preview_risk_depends_on_command(tools):
    _, prev, _ = tools
    assert prev.risk_for({"proyecto": "x"}) is RiskLevel.LOW
    assert prev.risk_for({"proyecto": "x", "comando": "python app.py"}) is RiskLevel.HIGH
    assert tools[0].risk_level is RiskLevel.HIGH


async def test_preview_command_uses_port_from_command(tools, monkeypatch):
    _, prev, stop = tools
    llamadas = {}

    async def fake_start(nombre, directorio, comando, port, wait_seconds=25):
        llamadas["port"] = port
        return True, ""

    monkeypatch.setattr(prev._previews, "start_command", fake_start)
    monkeypatch.setattr(cr, "_port_open", lambda port: False)
    r = await prev.execute(proyecto="app", comando="python -m http.server 8765")
    assert r.success and llamadas["port"] == 8765
    assert "localhost:8765" in r.output
    r = await stop.execute(proyecto="nada")
    assert "no tenía preview" in r.output


def test_execution_does_not_inherit_bot_credentials(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "private-token")
    monkeypatch.setenv("OPENAI_API_KEY", "private-key")
    env = cr._execution_environment()
    assert "TELEGRAM_BOT_TOKEN" not in env
    assert "OPENAI_API_KEY" not in env
    assert env["MPLBACKEND"] == "Agg"


async def test_runs_inside_existing_workspace_folder(tools, tmp_path):
    run, _, _ = tools
    proyecto = tmp_path / "mi_proyecto"
    proyecto.mkdir()
    (proyecto / "datos.csv").write_text("a\n1\n2\n", encoding="utf-8")
    codigo = "print(sum(int(x) for x in open('datos.csv').read().split()[1:]))\nopen('total.txt','w').write('3')"
    r = await run.execute(lenguaje="python", codigo=codigo, carpeta="mi_proyecto")
    assert r.success and "3" in r.output
    assert (proyecto / "total.txt").read_text() == "3"


async def test_folder_outside_workspace_is_rejected(tools, tmp_path):
    run, _, _ = tools
    r = await run.execute(lenguaje="python", codigo="print(1)", carpeta=str(tmp_path.parent))
    assert not r.success and "dentro del workspace" in r.error
    r = await run.execute(lenguaje="python", codigo="print(1)", carpeta="no_existe")
    assert not r.success and "no existe" in r.error

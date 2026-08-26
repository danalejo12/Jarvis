from __future__ import annotations

import asyncio

from app.tools.terminal import RunCommandTool


async def test_run_command_returns_stdout():
    result = await RunCommandTool().execute(comando="Write-Output 'hola jarvis'")

    assert result.success is True
    assert "hola jarvis" in result.output


async def test_run_command_reports_error_on_failure():
    result = await RunCommandTool().execute(comando="Get-Item -Path 'C:\\ruta-que-no-existe-xyz'")

    assert result.success is False
    assert result.error


async def test_run_command_times_out():
    tool = RunCommandTool(timeout_seconds=1)

    result = await tool.execute(comando="Start-Sleep -Seconds 5")

    assert result.success is False
    assert "timeout" in result.error.lower()


async def test_cancelling_the_execute_call_kills_the_real_process(tmp_path):
    # Agent Runtime Foundation: verifica el proceso REAL (no un mock) —
    # el comando duerme y solo DESPUÉS escribe un archivo marcador; si el
    # proceso sigue vivo tras cancelar, el marcador va a aparecer igual.
    marker = tmp_path / "marker.txt"
    tool = RunCommandTool(timeout_seconds=30)
    comando = f"Start-Sleep -Seconds 5; Set-Content -Path '{marker}' -Value 'deberia-no-existir'"

    task = asyncio.ensure_future(tool.execute(comando=comando))
    await asyncio.sleep(0.5)  # deja que powershell.exe realmente arranque
    task.cancel()

    raised = False
    try:
        await task
    except asyncio.CancelledError:
        raised = True

    assert raised, "execute() debe propagar la cancelación, no tragarla"

    # Si el proceso siguiera vivo, en ~4.5s más escribiría el marcador.
    await asyncio.sleep(5)
    assert not marker.exists(), "el proceso de PowerShell debía haber sido matado al cancelar"

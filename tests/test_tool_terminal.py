from __future__ import annotations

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

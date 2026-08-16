from __future__ import annotations

from app.tools.system import SystemInfoTool


async def test_system_info_reports_cpu_and_memory():
    result = await SystemInfoTool().execute()

    assert result.success is True
    assert "CPU:" in result.output
    assert "Memoria:" in result.output
    assert "Disco C:" in result.output

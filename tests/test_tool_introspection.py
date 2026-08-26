from __future__ import annotations

from app.tools.introspection import JarvisStatusTool


async def test_reports_real_tool_count_and_names():
    tool = JarvisStatusTool(tool_names=lambda: ["leer_archivo", "git", "estado_jarvis"])

    result = await tool.execute()

    assert result.success is True
    assert "Herramientas registradas: 3." in result.output


async def test_derives_capabilities_from_real_registered_tools_only():
    tool = JarvisStatusTool(tool_names=lambda: ["git", "ejecutar_tests"])

    result = await tool.execute()

    assert "Git" in result.output
    assert "Ejecutar tests reales" in result.output
    assert "Ver la pantalla" not in result.output  # analizar_pantalla no está registrada
    assert "Delegar a agentes especializados" not in result.output


async def test_reports_no_extra_capabilities_when_only_base_chat_exists():
    tool = JarvisStatusTool(tool_names=lambda: [])

    result = await tool.execute()

    assert "Sin capacidades adicionales registradas" in result.output


async def test_voice_status_none_reports_not_applicable():
    tool = JarvisStatusTool(tool_names=lambda: [])

    result = await tool.execute()

    assert "Voz: no aplica en este modo." in result.output


async def test_voice_status_true_reports_available():
    tool = JarvisStatusTool(tool_names=lambda: [], voice_status=lambda: True)

    result = await tool.execute()

    assert "Voz: disponible." in result.output


async def test_voice_status_false_honestly_reports_unavailable():
    tool = JarvisStatusTool(tool_names=lambda: [], voice_status=lambda: False)

    result = await tool.execute()

    assert "Voz: no configurada." in result.output


async def test_gui_status_none_reports_not_applicable():
    tool = JarvisStatusTool(tool_names=lambda: [])

    result = await tool.execute()

    assert "Interfaz gráfica: no aplica en este modo." in result.output


async def test_gui_status_true_reports_connected():
    tool = JarvisStatusTool(tool_names=lambda: [], gui_status=lambda: True)

    result = await tool.execute()

    assert "Interfaz gráfica: conectada." in result.output


async def test_current_task_none_reports_no_task_in_progress():
    tool = JarvisStatusTool(tool_names=lambda: [], current_task=lambda: None)

    result = await tool.execute()

    assert "Tarea de agente: ninguna en curso." in result.output


async def test_current_task_reports_real_description_and_status():
    tool = JarvisStatusTool(
        tool_names=lambda: [], current_task=lambda: {"description": "corrige los errores", "status": "executing"}
    )

    result = await tool.execute()

    assert "corrige los errores" in result.output
    assert "executing" in result.output


async def test_current_task_none_callable_reports_not_applicable():
    tool = JarvisStatusTool(tool_names=lambda: [])

    result = await tool.execute()

    assert "Tarea de agente: no aplica en este modo." in result.output


async def test_tool_names_is_resolved_lazily_reflecting_live_changes():
    """Habilitar/deshabilitar una tool en vivo (ToolRouter.enable/disable)
    debe reflejarse sin reconstruir la tool — el callable se resuelve en
    cada ejecución, no al construirla."""
    registro = ["leer_archivo"]
    tool = JarvisStatusTool(tool_names=lambda: list(registro))

    primero = await tool.execute()
    registro.append("git")
    segundo = await tool.execute()

    assert "Herramientas registradas: 1." in primero.output
    assert "Herramientas registradas: 2." in segundo.output
    assert "Git" in segundo.output

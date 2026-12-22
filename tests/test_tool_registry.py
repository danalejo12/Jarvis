from __future__ import annotations

from app.interfaces.tool import RiskLevel
from app.memory.vault import ObsidianVault
from app.tools.registry import build_tool_registry
from app.tools.terminal import RunCommandTool


def _vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


def test_blocked_tools_are_excluded_by_default(tmp_path):
    registry = build_tool_registry(_vault(tmp_path))

    assert RunCommandTool.name not in registry
    assert all(tool.risk_level != RiskLevel.BLOCKED for tool in registry.values())


def test_registry_includes_the_non_blocked_tools(tmp_path):
    registry = build_tool_registry(_vault(tmp_path))

    esperadas = {
        "abrir_aplicacion",
        "cerrar_aplicacion",
        "listar_aplicaciones",
        "listar_ventanas",
        "controlar_ventana",
        "leer_archivo",
        "escribir_archivo",
        "listar_carpeta",
        "info_sistema",
        "guardar_nota",
        "leer_nota",
        "listar_notas",
        "buscar_notas",
        "crear_automatizacion",
        "listar_automatizaciones",
        "activar_desactivar_automatizacion",
    }
    assert esperadas.issubset(registry.keys())




def test_registry_includes_postgresql_install_tool(tmp_path):
    registry = build_tool_registry(_vault(tmp_path))

    assert "instalar_postgresql" in registry
    tool = registry["instalar_postgresql"]
    assert tool.__class__.__name__ == "InstallPostgreSQLTool"
    assert tool.risk_level != RiskLevel.BLOCKED

def test_include_blocked_true_adds_blocked_tools(tmp_path):
    registry = build_tool_registry(_vault(tmp_path), include_blocked=True)

    assert RunCommandTool.name in registry


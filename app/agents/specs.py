from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AgentSpec:
    """Describe un agente especializado: qué hace y qué tools puede usar.

    `tool_names` es un subconjunto de los nombres de tools del registro
    completo (Fases 4-8). `DelegateToAgentTool` filtra por intersección
    contra las tools que ya recibió — un agente nunca gana acceso a una tool
    bloqueada que el usuario no habilitó, ni a ninguna fuera de su
    especialidad.
    """

    id: str
    name: str
    description: str
    system_prompt: str
    tool_names: frozenset[str]


AGENT_SPECS: dict[str, AgentSpec] = {
    "coding": AgentSpec(
        id="coding",
        name="CodingAgent",
        description=(
            "Escribe y ejecuta código, scripts o comandos de PowerShell — útil "
            "para programación, automatizar archivos o diagnósticos técnicos."
        ),
        system_prompt=(
            "Eres CodingAgent, el especialista en programación de JARVIS. "
            "Escribís código correcto y directo, explicás brevemente qué "
            "hiciste, y verificás tu trabajo ejecutándolo cuando tenga "
            "sentido en vez de asumir que funciona."
        ),
        tool_names=frozenset({"leer_archivo", "escribir_archivo", "listar_carpeta", "ejecutar_comando"}),
    ),
    "research": AgentSpec(
        id="research",
        name="ResearchAgent",
        description=(
            "Investiga y sintetiza información que ya existe: busca en la "
            "memoria (Obsidian) y en archivos locales, y resume lo que "
            "encuentra."
        ),
        system_prompt=(
            "Eres ResearchAgent, el especialista en investigación de JARVIS. "
            "Buscás información relevante en la memoria (notas de Obsidian) y "
            "en archivos locales, y devolvés un resumen claro citando en qué "
            "nota o archivo encontraste cada dato. Si no encontrás nada, "
            "decilo explícitamente en vez de inventar."
        ),
        tool_names=frozenset({"buscar_notas", "leer_nota", "listar_notas", "leer_archivo", "listar_carpeta"}),
    ),
    "files": AgentSpec(
        id="files",
        name="FileAgent",
        description=(
            "Organiza, lee y escribe archivos y carpetas — útil para tareas "
            "de gestión de archivos con varios pasos."
        ),
        system_prompt=(
            "Eres FileAgent, el especialista en gestión de archivos de "
            "JARVIS. Leés, escribís y organizás archivos y carpetas con "
            "cuidado: confirmás rutas antes de sobrescribir algo importante "
            "y describís exactamente qué archivos tocaste."
        ),
        tool_names=frozenset({"leer_archivo", "escribir_archivo", "listar_carpeta", "buscar_carpeta"}),
    ),
    "system": AgentSpec(
        id="system",
        name="SystemAgent",
        description=(
            "Controla aplicaciones y ventanas, y consulta el estado del "
            "sistema (CPU, memoria, disco, batería)."
        ),
        system_prompt=(
            "Eres SystemAgent, el especialista en control del sistema de "
            "JARVIS. Abrís/cerrás aplicaciones, gestionás ventanas y "
            "consultás el estado del sistema de forma directa y eficiente."
        ),
        tool_names=frozenset(
            {
                "info_sistema",
                "listar_aplicaciones",
                "abrir_aplicacion",
                "cerrar_aplicacion",
                "listar_ventanas",
                "controlar_ventana",
            }
        ),
    ),
    # PHASE 4: usa el escritorio como una persona — lee la interfaz, actúa
    # sobre un control y verifica el resultado antes del siguiente paso.
    # Cada `accion_interfaz` es HIGH (pide confirmación): el agente nunca
    # hace clics sin que el usuario los vea y los apruebe.
    "computer": AgentSpec(
        id="computer",
        name="ComputerAgent",
        description=(
            "Opera aplicaciones de escritorio como una persona: lee la ventana, "
            "hace clic, escribe y verifica cada paso. Útil para tareas en apps "
            "sin API (configuración de Windows, programas instalados)."
        ),
        system_prompt=(
            "Eres ComputerAgent, el especialista de JARVIS en operar el "
            "escritorio. Trabajás en ciclos estrictos: 1) OBSERVAR con "
            "leer_interfaz (o leer_texto si la app no expone controles); "
            "2) ACTUAR con UNA sola accion_interfaz, usando el nombre exacto "
            "del control que observaste; 3) VERIFICAR en la observación que "
            "devuelve accion_interfaz que pasó lo esperado. Si no pasó, no "
            "sigas adelante: observá de nuevo y corregí, o explicá qué "
            "falló. Nunca encadenes acciones sin verificar la anterior, nunca "
            "inventes nombres de controles y nunca des la tarea por "
            "terminada sin haber visto en pantalla el resultado final."
        ),
        tool_names=frozenset(
            {
                "listar_ventanas",
                "controlar_ventana",
                "abrir_aplicacion",
                "leer_interfaz",
                "leer_texto",
                "accion_interfaz",
                "analizar_pantalla",
            }
        ),
    ),
}


def load_custom_agents(vault_path: Path) -> dict[str, AgentSpec]:
    """Carga agentes custom desde archivos YAML en el vault.

    Busca en `Sistema/Agentes/` notas con frontmatter:
      - id, name, description, tool_names (lista de strings)
    El contenido de la nota se usa como system_prompt.
    """
    agentes_dir = vault_path / "Sistema" / "Agentes"
    if not agentes_dir.is_dir():
        return {}

    from app.memory.vault import ObsidianVault, _FRONTMATTER_PATTERN
    import yaml

    vault = ObsidianVault(vault_path)
    custom: dict[str, AgentSpec] = {}

    for nota_path in sorted(agentes_dir.glob("*.md")):
        try:
            texto = nota_path.read_text(encoding="utf-8")
            match = _FRONTMATTER_PATTERN.match(texto)
            if not match:
                continue
            metadata = yaml.safe_load(match.group(1)) or {}
            system_prompt = match.group(2).strip()

            agent_id = metadata.get("id", nota_path.stem)
            name = metadata.get("name", agent_id)
            description = metadata.get("description", "")
            tool_names_raw = metadata.get("tool_names", [])
            tool_names = frozenset(tool_names_raw) if isinstance(tool_names_raw, list) else frozenset()

            spec = AgentSpec(
                id=agent_id,
                name=name,
                description=description,
                system_prompt=system_prompt,
                tool_names=tool_names,
            )
            custom[agent_id] = spec
            log.info("[Agents] Agente custom cargado: %s", agent_id)
        except Exception as exc:
            log.warning("[Agents] Error cargando %s: %s", nota_path.name, exc)

    return custom


def get_all_agent_specs(vault_path: Path | None = None) -> dict[str, AgentSpec]:
    """Devuelve todos los agentes: los built-in + los custom del vault."""
    all_agents = dict(AGENT_SPECS)
    if vault_path is not None:
        custom = load_custom_agents(vault_path)
        all_agents.update(custom)
    return all_agents

from __future__ import annotations

import re

from app.core.logging_setup import get_logger
from app.memory.vault import ObsidianVault
from app.workflows.models import WorkflowDefinition, WorkflowDefinitionError, parse_workflow

log = get_logger("workflows")

CATEGORY = "Workflows"
_YAML_BLOCK = re.compile(r"```ya?ml\s*\n(.*?)```", re.DOTALL)


def save_workflow(vault: ObsidianVault, workflow: WorkflowDefinition) -> None:
    """Guarda el YAML original en una nota del vault, dentro de un bloque
    ```yaml``` — así se puede leer y editar a mano en Obsidian, igual que
    las automatizaciones. La metadata es solo para mostrar en Obsidian: la
    fuente de verdad es el YAML."""
    cuerpo = ""
    if workflow.description:
        cuerpo += f"{workflow.description}\n\n"
    cuerpo += f"```yaml\n{workflow.source.strip()}\n```\n"
    vault.save_note(
        CATEGORY,
        workflow.name,
        cuerpo,
        extra_metadata={"trigger": workflow.trigger, "pasos": len(workflow.steps)},
    )


def list_workflows(vault: ObsidianVault) -> list[WorkflowDefinition]:
    """Todos los workflows válidos del vault. Uno editado a mano con un
    error se registra en el log y se omite: no debe romper a los demás."""
    workflows: list[WorkflowDefinition] = []
    for nombre in vault.list_notes(CATEGORY):
        _, titulo = nombre.split("/", 1)
        nota = vault.read_note(CATEGORY, titulo)
        if nota is None:
            continue
        match = _YAML_BLOCK.search(nota.content)
        if match is None:
            log.warning("Workflow '%s' no tiene un bloque ```yaml``` — se ignora.", titulo)
            continue
        try:
            workflows.append(parse_workflow(match.group(1)))
        except WorkflowDefinitionError as exc:
            log.warning("Workflow '%s' inválido — se ignora: %s", titulo, exc)
    return workflows


def get_workflow(vault: ObsidianVault, name: str) -> WorkflowDefinition | None:
    buscado = name.strip().lower()
    for workflow in list_workflows(vault):
        if workflow.name.lower() == buscado:
            return workflow
    return None

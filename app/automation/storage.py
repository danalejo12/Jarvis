from __future__ import annotations

from app.automation.models import Automation
from app.memory.vault import Note, ObsidianVault

CATEGORY = "Automatizaciones"


def list_automations(vault: ObsidianVault) -> list[Automation]:
    """Todas las automatizaciones guardadas, habilitadas o no."""
    automations: list[Automation] = []
    for nombre in vault.list_notes(CATEGORY):
        _, titulo = nombre.split("/", 1)
        nota = vault.read_note(CATEGORY, titulo)
        if nota is not None:
            automations.append(_from_note(nota))
    return automations


def save_automation(vault: ObsidianVault, automation: Automation) -> None:
    """Crea o actualiza (por nombre) una automatización en el vault."""
    vault.save_note(
        CATEGORY,
        automation.name,
        automation.prompt,
        extra_metadata={
            "trigger": automation.trigger,
            "habilitada": automation.enabled,
            "ultima_ejecucion": automation.last_run,
        },
    )


def _from_note(nota: Note) -> Automation:
    return Automation(
        name=nota.title,
        trigger=str(nota.metadata.get("trigger", "")),
        prompt=nota.content,
        enabled=bool(nota.metadata.get("habilitada", True)),
        last_run=nota.metadata.get("ultima_ejecucion"),
    )

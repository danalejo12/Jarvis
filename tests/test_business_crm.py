from __future__ import annotations

import pytest

from app.business.crm import CRMStore, Lead, LeadStage
from app.database.db import schema_version


@pytest.fixture
def store(tmp_path):
    return CRMStore(tmp_path / "jarvis.db")


def test_crea_y_recupera_lead_con_campos_de_pipeline(store):
    created = store.save(Lead(
        organization="Panadería Central", contact_name="Ana", source="referido",
        opportunity_id="opp-1", estimated_value=1200.0, next_action="Preparar propuesta",
        next_action_at="2026-10-01T09:00:00+00:00",
    ))

    loaded = store.get(created.lead_id)

    assert loaded is not None
    assert loaded.organization == "Panadería Central"
    assert loaded.stage is LeadStage.NEW
    assert loaded.next_action == "Preparar propuesta"
    assert loaded.estimated_value == 1200.0
    assert schema_version(store._database_path) >= 9


def test_mueve_pipeline_y_un_lead_cerrado_limpia_proxima_accion(store):
    lead = store.save(Lead(organization="Acme", next_action="Revisar alcance"))

    proposal = store.move_stage(lead.lead_id, LeadStage.PROPOSAL)
    closed = store.move_stage(lead.lead_id, "won")

    assert proposal.stage is LeadStage.PROPOSAL
    assert closed.stage is LeadStage.WON
    assert closed.is_closed is True
    assert closed.next_action == ""
    assert closed.next_action_at is None
    with pytest.raises(ValueError, match="cerrado"):
        store.set_next_action(lead.lead_id, "Enviar correo")


def test_notas_son_persistentes_y_no_hay_envio_automatico(store):
    lead = store.save(Lead(organization="Taller Norte"))
    first = store.add_note(lead.lead_id, "Solicitó una demostración; pendiente de decisión humana.")
    second = store.add_note(lead.lead_id, "No se envió ningún mensaje desde el CRM.")

    loaded = store.get(lead.lead_id)

    assert loaded is not None
    assert [note.note_id for note in loaded.notes] == [first.note_id, second.note_id]
    assert [note.content for note in loaded.notes] == [first.content, second.content]
    assert not hasattr(store, "send_message")
    assert not hasattr(store, "contact")


def test_lista_y_filtra_por_estado_y_oportunidad(store):
    qualified = store.save(Lead(organization="Uno", opportunity_id="opp-a", stage=LeadStage.QUALIFIED))
    store.save(Lead(organization="Dos", opportunity_id="opp-b", stage=LeadStage.NEW))
    store.save(Lead(organization="Tres", opportunity_id="opp-a", stage=LeadStage.NEW))

    assert [lead.lead_id for lead in store.list(stage="qualified")] == [qualified.lead_id]
    assert {lead.organization for lead in store.list(opportunity_id="opp-a")} == {"Uno", "Tres"}


def test_validaciones_de_datos_y_estados(store):
    with pytest.raises(ValueError, match="requiere"):
        Lead(organization="   ")
    with pytest.raises(ValueError, match="negativo"):
        Lead(organization="Acme", estimated_value=-1)
    with pytest.raises(ValueError, match="vacía"):
        store.add_note("missing", "   ")
    with pytest.raises(KeyError, match="No existe"):
        store.move_stage("missing", LeadStage.NEW)
    with pytest.raises(ValueError):
        store.list(stage="not-a-stage")

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.knowledge.schema import (
    ConflictReport,
    EntityType,
    KnowledgeNode,
    MemoryKind,
    MemoryLayer,
    Provenance,
    RelationType,
    Relationship,
    SourceType,
)


def _prov(source: SourceType = SourceType.USER, locator: str = "chat") -> Provenance:
    return Provenance(type=source, locator=locator)


def _node(**kwargs) -> KnowledgeNode:
    base = {
        "name": "JARVIS",
        "entity_type": EntityType.PROJECT,
        "provenance": _prov(),
        "content": "Asistente personal",
    }
    base.update(kwargs)
    return KnowledgeNode(**base)


class TestProvenance:
    def test_locator_vacio_es_rechazado(self):
        with pytest.raises(ValueError):
            Provenance(type=SourceType.USER, locator="   ")

    def test_trust_refleja_la_jerarquia_de_fuentes(self):
        assert _prov(SourceType.USER).trust > _prov(SourceType.WEB_OFFICIAL_DOCS).trust
        assert _prov(SourceType.WEB_OFFICIAL_DOCS).trust > _prov(SourceType.WEB_FORUM).trust
        assert _prov(SourceType.WEB_FORUM).trust > _prov(SourceType.WEB_SOCIAL).trust

    def test_describe_usa_label_si_existe(self):
        p = Provenance(type=SourceType.DOCUMENT, locator="/x/y.pdf", label="Arquitectura")
        assert "Arquitectura" in p.describe()

    def test_roundtrip(self):
        p = _prov(SourceType.WEB_ACADEMIC, "https://arxiv.org/abs/1")
        assert Provenance.from_dict(p.to_dict()) == p

    def test_normaliza_un_tipo_pasado_como_texto(self):
        assert Provenance(type="user", locator="chat").type is SourceType.USER

    def test_un_tipo_invalido_falla_al_construir_no_al_citar(self):
        """Sin esto el error aparecía recién al formatear la cita, muy lejos
        de donde se construyó la procedencia."""
        with pytest.raises(ValueError, match="type inválido"):
            Provenance(type="/x/a.md", locator="chat")


class TestKnowledgeNode:
    def test_nombre_vacio_es_rechazado(self):
        with pytest.raises(ValueError):
            _node(name="  ")

    @pytest.mark.parametrize("campo", ["confidence", "importance"])
    @pytest.mark.parametrize("valor", [-0.1, 1.5])
    def test_confianza_e_importancia_estan_acotadas(self, campo, valor):
        with pytest.raises(ValueError):
            _node(**{campo: valor})

    def test_key_normaliza_mayusculas_y_espacios(self):
        assert _node(name="  JaRvIs ").key == _node(name="jarvis").key

    def test_la_confianza_efectiva_nunca_supera_la_de_la_fuente(self):
        """Un dato de un foro declarado casi seguro sigue valiendo lo que
        vale un foro — es lo que evita que el sistema se auto-convenza."""
        nodo = _node(provenance=_prov(SourceType.WEB_FORUM), confidence=0.99)
        assert nodo.effective_confidence == pytest.approx(_prov(SourceType.WEB_FORUM).trust)
        assert nodo.effective_confidence < 0.99

    def test_la_confianza_efectiva_no_infla_una_confianza_baja(self):
        nodo = _node(provenance=_prov(SourceType.USER), confidence=0.2)
        assert nodo.effective_confidence == pytest.approx(0.2)

    def test_with_update_preserva_identidad_y_mueve_updated_at(self):
        nodo = _node()
        actualizado = nodo.with_update(content="otra cosa")
        assert actualizado.node_id == nodo.node_id
        assert actualizado.created_at == nodo.created_at
        assert actualizado.content == "otra cosa"
        assert actualizado.updated_at >= nodo.updated_at

    def test_el_nodo_es_inmutable(self):
        with pytest.raises(Exception):
            _node().content = "mutado"  # type: ignore[misc]

    def test_verified_now_marca_last_verified(self):
        nodo = _node()
        assert nodo.last_verified is None
        assert nodo.verified_now().last_verified is not None

    def test_is_stale_por_antiguedad(self):
        viejo = datetime.now(timezone.utc) - timedelta(days=40)
        nodo = _node(created_at=viejo, updated_at=viejo)
        assert nodo.is_stale(max_age_days=30)
        assert not nodo.verified_now().is_stale(max_age_days=30)

    def test_embedding_ausente_es_none_no_ceros(self):
        """Un vector inventado contamina la búsqueda por similitud; `None`
        honesto no."""
        assert _node().embedding is None

    def test_roundtrip_completo(self):
        nodo = _node(
            kind=MemoryKind.DECISION,
            layer=MemoryLayer.PROJECT,
            embedding=(0.1, 0.2),
            metadata={"k": "v"},
        ).verified_now()
        reconstruido = KnowledgeNode.from_dict(nodo.to_dict())
        assert reconstruido.node_id == nodo.node_id
        assert reconstruido.kind is MemoryKind.DECISION
        assert reconstruido.layer is MemoryLayer.PROJECT
        assert reconstruido.embedding == (0.1, 0.2)
        assert reconstruido.metadata == {"k": "v"}
        assert reconstruido.last_verified is not None

    def test_cite_incluye_fuente_y_confianza(self):
        cita = _node().cite()
        assert "JARVIS" in cita and "user" in cita and "%" in cita


class TestRelationship:
    def test_no_permite_auto_relacion(self):
        with pytest.raises(ValueError):
            Relationship(
                source_id="a", target_id="a", type=RelationType.USES, provenance=_prov()
            )

    def test_confianza_acotada(self):
        with pytest.raises(ValueError):
            Relationship(
                source_id="a", target_id="b", type=RelationType.USES,
                provenance=_prov(), confidence=2.0,
            )

    def test_confianza_efectiva_limitada_por_la_fuente(self):
        rel = Relationship(
            source_id="a", target_id="b", type=RelationType.RELATED_TO,
            provenance=_prov(SourceType.INFERENCE), confidence=1.0,
        )
        assert rel.effective_confidence == pytest.approx(0.5)

    def test_roundtrip(self):
        rel = Relationship(
            source_id="a", target_id="b", type=RelationType.DEPENDS_ON, provenance=_prov()
        )
        assert Relationship.from_dict(rel.to_dict()).relation_id == rel.relation_id


class TestConflictReport:
    def test_gana_la_mayor_confianza_efectiva(self):
        existente = _node(content="PostgreSQL", provenance=_prov(SourceType.WEB_FORUM))
        entrante = _node(content="MongoDB", provenance=_prov(SourceType.USER), confidence=1.0)
        reporte = ConflictReport(existing=existente, incoming=entrante)
        assert reporte.suggested is entrante

    def test_a_igual_confianza_gana_el_mas_reciente(self):
        viejo = datetime.now(timezone.utc) - timedelta(days=10)
        existente = _node(content="A", updated_at=viejo)
        entrante = _node(content="B")
        reporte = ConflictReport(existing=existente, incoming=entrante)
        assert reporte.suggested is entrante

    def test_describe_muestra_ambos_lados_y_pregunta(self):
        texto = ConflictReport(
            existing=_node(content="PostgreSQL"), incoming=_node(content="MongoDB")
        ).describe()
        assert "PostgreSQL" in texto and "MongoDB" in texto and "autoritativo" in texto

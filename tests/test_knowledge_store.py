from __future__ import annotations

import pytest

from app.database.db import init_db
from app.knowledge.schema import (
    EntityType,
    KnowledgeNode,
    MemoryLayer,
    Provenance,
    RelationType,
    Relationship,
    SourceType,
)
from app.knowledge.store import KnowledgeStore


@pytest.fixture
def store(tmp_path) -> KnowledgeStore:
    db = tmp_path / "jarvis.db"
    init_db(db)
    return KnowledgeStore(db)


def _prov(source: SourceType = SourceType.USER, locator: str = "chat") -> Provenance:
    return Provenance(type=source, locator=locator)


def _node(name: str, entity_type: EntityType = EntityType.CONCEPT, **kwargs) -> KnowledgeNode:
    return KnowledgeNode(name=name, entity_type=entity_type, provenance=_prov(), **kwargs)


class TestNodos:
    def test_guardar_y_recuperar(self, store):
        nodo = _node("JARVIS", EntityType.PROJECT, content="asistente")
        store.upsert_node(nodo)
        recuperado = store.get_node(nodo.node_id)
        assert recuperado is not None
        assert recuperado.name == "JARVIS"
        assert recuperado.content == "asistente"
        assert recuperado.entity_type is EntityType.PROJECT

    def test_get_de_un_id_inexistente_devuelve_none(self, store):
        assert store.get_node("no-existe") is None

    def test_upsert_actualiza_en_vez_de_duplicar(self, store):
        nodo = _node("JARVIS", EntityType.PROJECT, content="v1")
        store.upsert_node(nodo)
        store.upsert_node(nodo.with_update(content="v2"))
        assert store.count_nodes() == 1
        assert store.get_node(nodo.node_id).content == "v2"

    def test_find_by_key_ignora_mayusculas_y_espacios(self, store):
        store.upsert_node(_node("PostgreSQL", EntityType.TECHNOLOGY))
        assert len(store.find_by_key(EntityType.TECHNOLOGY, "  postgresql ")) == 1

    def test_find_by_key_distingue_el_tipo(self, store):
        store.upsert_node(_node("Python", EntityType.TECHNOLOGY))
        assert store.find_by_key(EntityType.CONCEPT, "Python") == []

    def test_metadata_y_embedding_sobreviven_al_roundtrip(self, store):
        nodo = _node("X", embedding=(0.5, -0.25), metadata={"lang": "es"})
        store.upsert_node(nodo)
        recuperado = store.get_node(nodo.node_id)
        assert recuperado.embedding == (0.5, -0.25)
        assert recuperado.metadata == {"lang": "es"}

    def test_list_nodes_filtra_por_tipo_y_capa(self, store):
        store.upsert_node(_node("A", EntityType.PROJECT, layer=MemoryLayer.PROJECT))
        store.upsert_node(_node("B", EntityType.TECHNOLOGY, layer=MemoryLayer.SEMANTIC))
        assert [n.name for n in store.list_nodes(entity_type=EntityType.PROJECT)] == ["A"]
        assert [n.name for n in store.list_nodes(layer=MemoryLayer.SEMANTIC)] == ["B"]

    def test_list_nodes_ordena_por_importancia(self, store):
        store.upsert_node(_node("poco", importance=0.1))
        store.upsert_node(_node("mucho", importance=0.9))
        assert [n.name for n in store.list_nodes()][0] == "mucho"

    def test_search_text_busca_en_nombre_y_contenido_sin_case(self, store):
        store.upsert_node(_node("Arquitectura", content="usamos SQLite para el grafo"))
        assert len(store.search_text("arquitect")) == 1
        assert len(store.search_text("SQLITE")) == 1
        assert store.search_text("kafka") == []


class TestConflictos:
    def test_detecta_contenido_distinto_para_el_mismo_sujeto(self, store):
        store.upsert_node(_node("Base de datos", content="PostgreSQL"))
        conflicto = store.detect_conflict(_node("Base de datos", content="MongoDB"))
        assert conflicto is not None
        assert conflicto.existing.content == "PostgreSQL"
        assert conflicto.incoming.content == "MongoDB"

    def test_no_hay_conflicto_si_dice_lo_mismo(self, store):
        store.upsert_node(_node("Base de datos", content="PostgreSQL"))
        assert store.detect_conflict(_node("Base de datos", content="  postgresql  ")) is None

    def test_no_hay_conflicto_con_un_sujeto_nuevo(self, store):
        assert store.detect_conflict(_node("Nuevo", content="algo")) is None

    def test_un_nodo_no_entra_en_conflicto_consigo_mismo(self, store):
        nodo = _node("X", content="v1")
        store.upsert_node(nodo)
        assert store.detect_conflict(nodo.with_update(content="v2")) is None


class TestRelaciones:
    def test_agregar_y_leer(self, store):
        a, b = _node("JARVIS", EntityType.PROJECT), _node("Python", EntityType.TECHNOLOGY)
        store.upsert_node(a)
        store.upsert_node(b)
        store.add_relation(
            Relationship(source_id=a.node_id, target_id=b.node_id, type=RelationType.USES, provenance=_prov())
        )
        salientes = store.relations_for(a.node_id, direction="out")
        assert len(salientes) == 1
        assert salientes[0].type is RelationType.USES

    def test_es_idempotente_por_origen_destino_y_tipo(self, store):
        a, b = _node("A"), _node("B")
        store.upsert_node(a)
        store.upsert_node(b)
        for _ in range(3):
            store.add_relation(
                Relationship(source_id=a.node_id, target_id=b.node_id, type=RelationType.USES, provenance=_prov())
            )
        assert store.count_relations() == 1

    def test_distingue_direccion(self, store):
        a, b = _node("A"), _node("B")
        store.upsert_node(a)
        store.upsert_node(b)
        store.add_relation(
            Relationship(source_id=a.node_id, target_id=b.node_id, type=RelationType.USES, provenance=_prov())
        )
        assert store.relations_for(a.node_id, direction="in") == []
        assert len(store.relations_for(b.node_id, direction="in")) == 1
        assert len(store.relations_for(b.node_id, direction="both")) == 1

    def test_direccion_invalida_es_rechazada(self, store):
        with pytest.raises(ValueError):
            store.relations_for("x", direction="diagonal")

    def test_filtra_por_tipo(self, store):
        a, b = _node("A"), _node("B")
        store.upsert_node(a)
        store.upsert_node(b)
        store.add_relation(Relationship(source_id=a.node_id, target_id=b.node_id, type=RelationType.USES, provenance=_prov()))
        store.add_relation(Relationship(source_id=a.node_id, target_id=b.node_id, type=RelationType.BLOCKS, provenance=_prov()))
        assert len(store.relations_for(a.node_id, type=RelationType.BLOCKS)) == 1


class TestVecindad:
    @pytest.fixture
    def cadena(self, store):
        """A -> B -> C"""
        a, b, c = _node("A"), _node("B"), _node("C")
        for n in (a, b, c):
            store.upsert_node(n)
        store.add_relation(Relationship(source_id=a.node_id, target_id=b.node_id, type=RelationType.USES, provenance=_prov()))
        store.add_relation(Relationship(source_id=b.node_id, target_id=c.node_id, type=RelationType.USES, provenance=_prov()))
        return a, b, c

    def test_un_salto(self, store, cadena):
        a, b, _ = cadena
        assert [n.name for n in store.neighbors(a.node_id, depth=1)] == ["B"]

    def test_dos_saltos(self, store, cadena):
        a, _, _ = cadena
        assert sorted(n.name for n in store.neighbors(a.node_id, depth=2)) == ["B", "C"]

    def test_nunca_incluye_el_nodo_de_origen(self, store, cadena):
        a, _, _ = cadena
        assert a.node_id not in {n.node_id for n in store.neighbors(a.node_id, depth=5)}

    def test_no_se_cuelga_con_ciclos(self, store, cadena):
        a, b, c = cadena
        store.add_relation(Relationship(source_id=c.node_id, target_id=a.node_id, type=RelationType.USES, provenance=_prov()))
        assert len(store.neighbors(a.node_id, depth=10)) == 2

    def test_depth_invalido_es_rechazado(self, store):
        with pytest.raises(ValueError):
            store.neighbors("x", depth=0)

    def test_nodo_aislado_no_tiene_vecinos(self, store):
        solo = _node("Solo")
        store.upsert_node(solo)
        assert store.neighbors(solo.node_id) == []

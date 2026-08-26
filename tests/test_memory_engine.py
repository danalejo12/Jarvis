from __future__ import annotations

from dataclasses import dataclass

import pytest

from app.database.db import init_db
from app.knowledge.schema import EntityType, MemoryKind, RelationType, SourceType
from app.knowledge.store import KnowledgeStore
from app.memory.engine import MemoryEngine, MemoryHit, MemoryOrigin
from app.memory.vault import Note, ObsidianVault


@pytest.fixture
def engine(tmp_path) -> MemoryEngine:
    db = tmp_path / "jarvis.db"
    init_db(db)
    vault = ObsidianVault(tmp_path / "vault")
    return MemoryEngine(vault, KnowledgeStore(db))


@dataclass
class _FakeResult:
    note: Note
    score: float


class _FakeSemanticIndex:
    """Doble de `SemanticIndex` sin `sentence-transformers`: replica el
    contrato (`available`, `search`) sin cargar un modelo de cientos de MB.
    Los tests del carril semántico verifican la *fusión*, no el modelo."""

    def __init__(self, resultados: list[_FakeResult], available: bool = True) -> None:
        self._resultados = resultados
        self.available = available

    def search(self, query: str, top_k: int = 5):
        return self._resultados[:top_k]


def _nota(titulo: str, contenido: str, categoria: str = "Conocimiento") -> Note:
    return Note(category=categoria, title=titulo, content=contenido)


class TestEstado:
    def test_sin_indice_la_busqueda_semantica_no_esta_disponible(self, engine):
        assert engine.semantic_available is False

    def test_un_indice_no_disponible_no_se_reporta_como_disponible(self, tmp_path, engine):
        engine._semantic = _FakeSemanticIndex([], available=False)
        assert engine.semantic_available is False

    def test_stats_refleja_el_contenido_real(self, engine):
        engine.remember("JARVIS", "asistente", entity_type=EntityType.PROJECT)
        stats = engine.stats()
        assert stats.nodes == 1
        assert stats.relations == 0
        assert stats.semantic_available is False


class TestBusqueda:
    def test_query_vacia_devuelve_vacio(self, engine):
        assert engine.search("   ") == []

    def test_encuentra_en_el_grafo(self, engine):
        engine.remember("SQLite", "elegido para el grafo de conocimiento")
        hits = engine.search("grafo")
        assert len(hits) == 1
        assert hits[0].origin is MemoryOrigin.KEYWORD_GRAPH
        assert hits[0].title == "SQLite"

    def test_encuentra_en_el_vault(self, engine):
        engine.vault.save_note("Conocimiento", "Elasticsearch", "motor de búsqueda distribuido")
        hits = engine.search("distribuido")
        assert len(hits) == 1
        assert hits[0].origin is MemoryOrigin.KEYWORD_VAULT

    def test_fusiona_ambos_carriles(self, engine):
        engine.vault.save_note("Conocimiento", "Nota de memoria", "sobre memoria semántica")
        engine.remember("Memoria episódica", "registro de eventos vividos")
        titulos = {h.title for h in engine.search("memoria", top_k=10)}
        assert "Conocimiento/Nota de memoria" in titulos
        assert "Memoria episódica" in titulos

    def test_respeta_top_k(self, engine):
        for i in range(6):
            engine.remember(f"Concepto {i}", "sobre memoria")
        assert len(engine.search("memoria", top_k=3)) == 3

    def test_usa_el_indice_semantico_cuando_esta_disponible(self, engine):
        engine._semantic = _FakeSemanticIndex(
            [_FakeResult(note=_nota("Wake word", "activación por voz"), score=0.92)]
        )
        hits = engine.search("cómo se activa por voz")
        assert any(h.origin is MemoryOrigin.SEMANTIC for h in hits)

    def test_use_semantic_false_apaga_ese_carril(self, engine):
        engine._semantic = _FakeSemanticIndex(
            [_FakeResult(note=_nota("Wake word", "activación por voz"), score=0.92)]
        )
        assert engine.search("voz", use_semantic=False) == []

    def test_deduplica_quedandose_con_el_mejor_puntaje(self, engine):
        """La misma nota puede llegar por keyword y por semántica: debe
        aparecer una sola vez, con el puntaje más alto."""
        nota = _nota("Barge in", "interrumpir a JARVIS mientras habla")
        engine.vault.save_note(nota.category, nota.title, nota.content)
        engine._semantic = _FakeSemanticIndex([_FakeResult(note=nota, score=0.97)])
        hits = engine.search("interrumpir", top_k=10)
        assert len(hits) == 1
        assert hits[0].origin is MemoryOrigin.SEMANTIC
        assert hits[0].score == pytest.approx(0.97)

    def test_una_fuente_confiable_le_gana_a_una_dudosa_con_igual_match(self, engine):
        engine.remember("Rumor", "dato sobre routing", source=SourceType.WEB_SOCIAL, confidence=0.9)
        engine.remember("Oficial", "dato sobre routing", source=SourceType.USER, confidence=0.9)
        assert engine.search("routing", top_k=2)[0].title == "Oficial"

    def test_expand_graph_trae_los_vecinos(self, engine):
        proyecto, _ = engine.remember("InterSoft", "plataforma SaaS", entity_type=EntityType.PROJECT)
        django, _ = engine.remember("Django", "framework web", entity_type=EntityType.TECHNOLOGY)
        engine.link(proyecto, django, RelationType.USES)

        sin_expandir = {h.title for h in engine.search("SaaS", top_k=10)}
        con_expandir = {h.title for h in engine.search("SaaS", top_k=10, expand_graph=True)}
        assert "Django" not in sin_expandir
        assert "Django" in con_expandir


class TestFuentes:
    def test_todo_hit_es_citable(self, engine):
        engine.remember("PostgreSQL", "base de datos relacional")
        hit = engine.search("relacional")[0]
        cita = hit.cite()
        assert "PostgreSQL" in cita and "confianza" in cita and "vía" in cita

    def test_sources_for_responde_de_donde_salio(self, engine):
        engine.remember("Whisper", "STT local")
        fuentes = engine.sources_for("STT")
        assert len(fuentes) == 1 and "Whisper" in fuentes[0]

    def test_un_hit_no_puede_existir_sin_procedencia(self):
        with pytest.raises(TypeError):
            MemoryHit(title="x", content="y", score=1.0, origin=MemoryOrigin.SEMANTIC)  # type: ignore[call-arg]


class TestEscritura:
    def test_remember_persiste_en_el_grafo(self, engine):
        nodo, conflicto = engine.remember("MARK1", "proyecto anterior", entity_type=EntityType.PROJECT)
        assert conflicto is None
        assert engine.store.get_node(nodo.node_id) is not None

    def test_remember_devuelve_el_conflicto_sin_perder_el_dato_nuevo(self, engine):
        """Un conflicto no puede costar información: el dato nuevo se
        guarda igual y el conflicto se reporta para que decida el usuario."""
        engine.remember("Base de datos del grafo", "PostgreSQL")
        nodo, conflicto = engine.remember("Base de datos del grafo", "SQLite")
        assert conflicto is not None
        assert conflicto.existing.content == "PostgreSQL"
        assert engine.store.get_node(nodo.node_id).content == "SQLite"

    def test_link_crea_la_relacion(self, engine):
        a, _ = engine.remember("A", "")
        b, _ = engine.remember("B", "")
        engine.link(a, b, RelationType.DEPENDS_ON)
        assert engine.store.count_relations() == 1

    def test_related_devuelve_la_vecindad(self, engine):
        proyecto, _ = engine.remember("JARVIS", "asistente", entity_type=EntityType.PROJECT)
        tech, _ = engine.remember("Python", "", entity_type=EntityType.TECHNOLOGY)
        engine.link(proyecto, tech, RelationType.USES)
        assert [n.name for n in engine.related("jarvis", EntityType.PROJECT)] == ["Python"]

    def test_related_de_un_sujeto_inexistente_es_vacio(self, engine):
        assert engine.related("NoExiste", EntityType.PROJECT) == []

    def test_el_kind_se_conserva(self, engine):
        nodo, _ = engine.remember("Usar SQLite", "menos dependencias", kind=MemoryKind.DECISION)
        assert engine.store.get_node(nodo.node_id).kind is MemoryKind.DECISION

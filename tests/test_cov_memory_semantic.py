"""Cobertura de `app/memory/semantic.py`, del carril semántico de
`MemoryEngine` y de los bordes de vault/factory/projects.

`sentence_transformers` se reemplaza por un módulo falso en `sys.modules`:
nunca se descarga un modelo."""

from __future__ import annotations

import sys
import types

import numpy as np
import pytest

from app.database.db import init_db
from app.knowledge.schema import (
    EntityType,
    KnowledgeNode,
    Provenance,
    RelationType,
    Relationship,
    SourceType,
)
from app.knowledge.store import KnowledgeStore
from app.memory import semantic as semantic_mod
from app.memory.engine import MemoryEngine, MemoryHit, MemoryOrigin
from app.memory.semantic import SearchResult, SemanticIndex, build_semantic_index
from app.memory.vault import Note, ObsidianVault

_VOCAB = ("python", "sqlite", "jardin", "flores", "musica", "guitarra")


class _FakeModel:
    """Bag-of-words sobre un vocabulario fijo: determinista y sin red."""

    instancias: list["_FakeModel"] = []

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[list[str]] = []
        _FakeModel.instancias.append(self)

    def encode(self, texts, show_progress_bar: bool = True):
        self.calls.append(list(texts))
        filas = []
        for t in texts:
            bajo = t.lower()
            fila = [float(bajo.count(p)) for p in _VOCAB]
            fila.append(0.01)  # evita la norma cero
            filas.append(fila)
        return np.array(filas)


@pytest.fixture
def fake_st(monkeypatch):
    modulo = types.ModuleType("sentence_transformers")
    modulo.SentenceTransformer = _FakeModel
    monkeypatch.setitem(sys.modules, "sentence_transformers", modulo)
    _FakeModel.instancias.clear()
    return modulo


def _nota(titulo, contenido, cat="Conocimiento"):
    return Note(category=cat, title=titulo, content=contenido)


# --- SemanticIndex -----------------------------------------------------------


class TestSemanticIndex:
    def test_con_modelo_disponible_rankea_por_coseno(self, fake_st):
        indice = SemanticIndex()
        assert indice.available is True
        assert _FakeModel.instancias[0].name == semantic_mod._EMBEDDING_MODEL

        notas = [
            _nota("Stack", "python y sqlite"),
            _nota("Casa", "jardin con flores"),
            _nota("Hobby", "musica y guitarra"),
        ]
        indice.build(notas)

        resultados = indice.search("python sqlite", top_k=5)
        # Solo las notas con similitud > 0.1 sobreviven al umbral.
        assert [r.note.title for r in resultados] == ["Stack"]
        assert resultados[0].score == pytest.approx(1.0, abs=1e-3)

        dos = indice.search("flores guitarra", top_k=1)
        assert len(dos) == 1 and dos[0].note.title in {"Casa", "Hobby"}

    def test_sin_notas_no_llama_al_modelo(self, fake_st):
        indice = SemanticIndex()
        indice.build([])
        assert indice._embeddings is None
        assert indice.search("python") == []
        assert _FakeModel.instancias[0].calls == []

    def test_sin_libreria_cae_a_substring(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "sentence_transformers", None)
        indice = SemanticIndex()
        assert indice.available is False
        indice.build([_nota("Uno", "Contenido con PYTHON"), _nota("Dos", "otra cosa"), _nota("Python", "x")])
        resultados = indice.search("python", top_k=1)
        assert resultados == [SearchResult(note=_nota("Uno", "Contenido con PYTHON"), score=1.0)]
        assert len(indice.search("python", top_k=5)) == 2

    def test_error_cargando_modelo_degrada(self, monkeypatch):
        modulo = types.ModuleType("sentence_transformers")

        def _explota(_name):
            raise RuntimeError("sin disco")

        modulo.SentenceTransformer = _explota
        monkeypatch.setitem(sys.modules, "sentence_transformers", modulo)
        indice = SemanticIndex()
        assert indice.available is False
        assert indice._model is None

    def test_build_semantic_index_lee_todas_las_categorias(self, fake_st, tmp_path):
        vault = ObsidianVault(tmp_path / "vault")
        vault.save_note("Conocimiento", "Stack", "python y sqlite")
        vault.save_note("Ideas", "Jardin", "flores")
        # Nota cuyo título no sobrevive a slugify: list_notes la ve pero
        # read_note no la encuentra (se ignora).
        (tmp_path / "vault" / "Tareas").mkdir(parents=True)
        (tmp_path / "vault" / "Tareas" / " fantasma.md").write_text("x", encoding="utf-8")

        indice = build_semantic_index(tmp_path / "vault")
        assert sorted(n.title for n in indice._notes) == ["Jardin", "Stack"]
        assert indice.search("python")[0].note.title == "Stack"


# --- MemoryEngine: carril semántico y bordes ---------------------------------


@pytest.fixture
def engine(tmp_path) -> MemoryEngine:
    db = tmp_path / "jarvis.db"
    init_db(db)
    return MemoryEngine(ObsidianVault(tmp_path / "vault"), KnowledgeStore(db))


class TestEngineSemantico:
    def test_enable_semantic_construye_indice_con_notas_del_vault(self, fake_st, engine, tmp_path):
        engine.vault.save_note("Conocimiento", "Stack", "python y sqlite")
        engine.vault.save_note("Ideas", "Jardin", "flores")
        (tmp_path / "vault" / "Tareas").mkdir(parents=True)
        (tmp_path / "vault" / "Tareas" / " fantasma.md").write_text("x", encoding="utf-8")

        assert engine.enable_semantic() is True
        assert engine.semantic_available is True
        assert engine.stats().semantic_available is True

        hits = engine.search("python sqlite", top_k=5)
        semanticos = [h for h in hits if h.origin is MemoryOrigin.SEMANTIC]
        # El vault también la encuentra por palabra clave: se deduplica por
        # título y queda el de mayor puntaje.
        titulos = [h.title for h in hits]
        assert titulos.count("Conocimiento/Stack") == 1
        assert semanticos or any(h.origin is MemoryOrigin.KEYWORD_VAULT for h in hits)

    def test_enable_semantic_sin_libreria_devuelve_false(self, monkeypatch, engine):
        monkeypatch.setitem(sys.modules, "sentence_transformers", None)
        assert engine.enable_semantic() is False
        assert engine.semantic_available is False

    def test_rank_se_queda_con_el_mejor_puntaje(self):
        prov = Provenance(type=SourceType.USER, locator="x")
        alto = MemoryHit("Tema", "a", 0.9, MemoryOrigin.SEMANTIC, prov)
        bajo = MemoryHit(" tema ", "b", 0.2, MemoryOrigin.KEYWORD_VAULT, prov)
        assert MemoryEngine._rank([alto, bajo]) == [alto]
        assert MemoryEngine._rank([bajo, alto]) == [alto]

    def test_expand_neighbors_ignora_hits_sin_nodo(self, engine):
        a = KnowledgeNode(name="Alfa", entity_type=EntityType.CONCEPT,
                          provenance=Provenance(type=SourceType.USER, locator="c"), content="alfa zeta")
        b = KnowledgeNode(name="Beta", entity_type=EntityType.CONCEPT,
                          provenance=Provenance(type=SourceType.USER, locator="c"), content="otro")
        engine.store.upsert_node(a)
        engine.store.upsert_node(b)
        engine.store.add_relation(Relationship(
            source_id=a.node_id, target_id=b.node_id, type=RelationType.RELATED_TO,
            provenance=Provenance(type=SourceType.USER, locator="c"),
        ))
        engine.vault.save_note("Conocimiento", "Nota zeta", "zeta en el vault")

        hits = engine.search("zeta", top_k=10, expand_graph=True)
        origenes = {h.title: h.origin for h in hits}
        assert origenes["Conocimiento/Nota zeta"] is MemoryOrigin.KEYWORD_VAULT
        assert origenes["Alfa"] is MemoryOrigin.KEYWORD_GRAPH
        assert origenes["Beta"] is MemoryOrigin.GRAPH_NEIGHBOR


# --- factory -----------------------------------------------------------------


def test_factory_con_semantica_disponible(fake_st, tmp_path):
    from tests.test_memory_factory import _settings
    from app.memory.factory import build_memory_engine

    engine = build_memory_engine(
        _settings(tmp_path, memory_semantic_enabled=True), ObsidianVault(tmp_path / "vault")
    )
    assert engine.semantic_available is True


# --- vault -------------------------------------------------------------------


class TestVaultBordes:
    def test_nota_sin_frontmatter_se_lee_entera(self, tmp_path):
        carpeta = tmp_path / "vault" / "Ideas"
        carpeta.mkdir(parents=True)
        (carpeta / "Libre.md").write_text("# Libre\n\ntexto suelto\n", encoding="utf-8")
        nota = ObsidianVault(tmp_path / "vault").read_note("Ideas", "Libre")
        assert nota == Note(category="Ideas", title="Libre", content="# Libre\n\ntexto suelto", metadata={})

    def test_contexto_de_usuario_ignora_notas_ilegibles_por_titulo(self, tmp_path):
        vault = ObsidianVault(tmp_path / "vault")
        vault.save_note("Usuario", "Nombre", "Me llamo Dan")
        (tmp_path / "vault" / "Usuario" / " rara.md").write_text("oculta", encoding="utf-8")
        contexto = vault.load_user_context()
        assert "Me llamo Dan" in contexto
        assert "oculta" not in contexto

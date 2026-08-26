from __future__ import annotations

import pytest

from app.database.db import init_db
from app.knowledge.schema import EntityType, SourceType
from app.knowledge.store import KnowledgeStore
from app.memory.projects import PROJECT_CATEGORY, ProjectContext, ProjectMemory
from app.memory.vault import ObsidianVault


@pytest.fixture
def memory(tmp_path) -> ProjectMemory:
    db = tmp_path / "jarvis.db"
    init_db(db)
    return ProjectMemory(ObsidianVault(tmp_path / "vault"), KnowledgeStore(db))


class TestRegistro:
    def test_crea_el_proyecto(self, memory):
        nodo = memory.ensure_project("InterSoft", "Plataforma SaaS multi-tenant")
        assert nodo.entity_type is EntityType.PROJECT
        assert memory.list_projects() == ["InterSoft"]

    def test_es_idempotente(self, memory):
        memory.ensure_project("InterSoft", "Plataforma SaaS")
        memory.ensure_project("InterSoft", "Plataforma SaaS")
        assert len(memory.list_projects()) == 1

    def test_actualiza_la_descripcion_conservando_identidad(self, memory):
        primero = memory.ensure_project("InterSoft", "v1")
        segundo = memory.ensure_project("InterSoft", "v2")
        assert segundo.node_id == primero.node_id
        assert segundo.content == "v2"

    def test_llamarla_sin_descripcion_no_borra_la_existente(self, memory):
        memory.ensure_project("InterSoft", "Plataforma SaaS")
        assert memory.ensure_project("InterSoft").content == "Plataforma SaaS"

    def test_espeja_una_nota_en_el_vault(self, memory):
        memory.ensure_project("InterSoft", "Plataforma SaaS")
        assert f"{PROJECT_CATEGORY}/InterSoft" in memory._vault.list_notes(PROJECT_CATEGORY)

    def test_un_vault_que_falla_no_tumba_el_registro(self, memory, monkeypatch):
        """El grafo es la fuente de verdad; el espejo en el vault es
        best-effort y su fallo no puede costar el dato."""
        def _explota(*args, **kwargs):
            raise OSError("disco lleno")

        monkeypatch.setattr(memory._vault, "save_note", _explota)
        nodo = memory.ensure_project("Resiliente", "descripción")
        assert memory._store.get_node(nodo.node_id) is not None


class TestContexto:
    def test_proyecto_inexistente_devuelve_none(self, memory):
        assert memory.get_context("Fantasma") is None

    def test_reune_tecnologias_decisiones_y_tareas(self, memory):
        memory.ensure_project("JARVIS", "Asistente personal de escritorio")
        memory.add_technology("JARVIS", "Python")
        memory.add_technology("JARVIS", "SQLite")
        memory.record_decision("JARVIS", "Usar SQLite para el grafo", "evita instalar un servicio")
        memory.record_task("JARVIS", "Implementar barge-in")

        ctx = memory.get_context("JARVIS")
        assert ctx is not None
        assert ctx.technologies == ("Python", "SQLite")
        assert ctx.decisions == ("Usar SQLite para el grafo — evita instalar un servicio",)
        assert ctx.tasks == ("Implementar barge-in",)

    def test_no_duplica_una_tecnologia_repetida(self, memory):
        memory.ensure_project("JARVIS")
        memory.add_technology("JARVIS", "Python")
        memory.add_technology("JARVIS", "Python")
        assert memory.get_context("JARVIS").technologies == ("Python",)

    def test_separa_repositorios_y_documentos(self, memory):
        memory.ensure_project("JARVIS")
        memory.add_repository("JARVIS", "github.com/dani/jarvis")
        memory.add_document("JARVIS", "ARCHITECTURE.md")
        ctx = memory.get_context("JARVIS")
        assert ctx.repositories == ("github.com/dani/jarvis",)
        assert ctx.documents == ("ARCHITECTURE.md",)

    def test_los_proyectos_no_se_mezclan(self, memory):
        memory.add_technology("JARVIS", "Python")
        memory.add_technology("InterSoft", "Django")
        assert memory.get_context("JARVIS").technologies == ("Python",)
        assert memory.get_context("InterSoft").technologies == ("Django",)

    def test_busca_sin_importar_mayusculas(self, memory):
        memory.ensure_project("InterSoft", "SaaS")
        assert memory.get_context("intersoft") is not None


class TestPromptBlock:
    def test_un_proyecto_vacio_no_genera_bloque(self, memory):
        """Inyectar encabezados vacíos gasta tokens y le sugiere al modelo
        que hay información donde no la hay."""
        memory.ensure_project("Vacío")
        assert memory.context_prompt("Vacío") == ""

    def test_incluye_todo_lo_conocido(self, memory):
        memory.ensure_project("JARVIS", "Asistente personal")
        memory.add_technology("JARVIS", "Python")
        memory.record_decision("JARVIS", "Usar SQLite")
        memory.record_task("JARVIS", "Barge-in")

        bloque = memory.context_prompt("JARVIS")
        assert "JARVIS" in bloque
        assert "Asistente personal" in bloque
        assert "Python" in bloque
        assert "Usar SQLite" in bloque
        assert "Barge-in" in bloque

    def test_proyecto_inexistente_devuelve_string_vacio(self, memory):
        assert memory.context_prompt("Fantasma") == ""

    def test_is_empty_detecta_el_caso_sin_contenido(self):
        assert ProjectContext(name="X").is_empty
        assert not ProjectContext(name="X", description="algo").is_empty


class TestProcedencia:
    def test_el_proyecto_conserva_su_fuente(self, memory):
        nodo = memory.ensure_project("JARVIS", "asistente", source=SourceType.USER, locator="chat")
        assert nodo.provenance.type is SourceType.USER
        assert nodo.provenance.locator == "chat"

    def test_un_documento_se_registra_como_fuente_documental(self, memory):
        memory.add_document("JARVIS", "spec.pdf")
        doc = memory._store.find_by_key(EntityType.DOCUMENT, "spec.pdf")[0]
        assert doc.provenance.type is SourceType.DOCUMENT

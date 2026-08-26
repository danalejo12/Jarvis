from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.interfaces.tool import RiskLevel
from app.knowledge.services import build_knowledge_services
from app.memory.vault import ObsidianVault
from app.security.file_policy import FileAccessPolicy
from app.tools.knowledge import (
    ExploreGraphTool,
    IngestDocumentTool,
    SearchKnowledgeTool,
    SourcesTool,
    build_knowledge_tools,
)

ARQUITECTURA = """# Arquitectura de JARVIS

JARVIS usa Python y SQLite para el grafo de conocimiento.

## Seguridad

Toda tool pasa por PermissionManager antes de ejecutarse. Las de riesgo alto piden confirmación.
"""


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        llm_provider="google", model="m", google_api_key="", groq_api_key="",
        openrouter_api_key="", anthropic_api_key="", openai_api_key="",
        openai_model="x", nvidia_api_key="", nvidia_model="m", nvidia_base_url="u",
        ollama_enabled=False, ollama_model="m", ollama_base_url="u", ai_cost_mode="free_only",
        obsidian_vault_path=tmp_path / "vault", workspace_path=tmp_path,
        documents_allowed_paths=(), stt_provider="local", tts_provider="local",
        tts_voice="v", wake_word="jarvis", push_to_talk_key="f9", stt_model="base",
        stt_language="es", confirm_medium_risk=True, enable_blocked_tools=False,
        automation_check_interval_seconds=30, timezone="UTC",
        automation_run_on_first_check=False, debug=False,
        database_path=tmp_path / "data" / "jarvis.db", log_dir=tmp_path / "logs",
        log_level="INFO", minimize_to_tray=True, global_hotkey="h",
        desktop_ipc_port=48765, start_minimized=False,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def entorno(tmp_path):
    settings = _settings(tmp_path)
    vault = ObsidianVault(settings.obsidian_vault_path)
    servicios = build_knowledge_services(settings, vault)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
    politica = FileAccessPolicy((tmp_path,))
    return servicios, politica, docs, tmp_path


class TestRiesgos:
    def test_leer_la_memoria_es_seguro(self, entorno):
        servicios, politica, _, _ = entorno
        tools = {t.name: t for t in build_knowledge_tools(servicios, politica)}
        assert tools["consultar_memoria"].risk_level is RiskLevel.SAFE
        assert tools["explorar_grafo"].risk_level is RiskLevel.SAFE
        assert tools["ver_fuentes"].risk_level is RiskLevel.SAFE

    def test_ingerir_es_riesgo_medio(self, entorno):
        """Lee archivos del disco y escribe en la base: pasa por confirmación."""
        servicios, politica, _, _ = entorno
        assert IngestDocumentTool(servicios, politica).risk_level is RiskLevel.MEDIUM

    def test_la_confirmacion_dice_que_se_va_a_leer(self, entorno):
        servicios, politica, docs, _ = entorno
        detalle = IngestDocumentTool(servicios, politica).confirmation_details({"ruta": str(docs)})
        assert str(docs) in detalle


class TestIngestion:
    @pytest.mark.asyncio
    async def test_ingiere_un_archivo(self, entorno):
        servicios, politica, docs, _ = entorno
        resultado = await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        assert resultado.success
        assert servicios.vectors.count_chunks() > 0

    @pytest.mark.asyncio
    async def test_ingiere_una_carpeta(self, entorno):
        servicios, politica, docs, _ = entorno
        (docs / "otro.md").write_text("# Otro\n\nUsamos Redis.\n", encoding="utf-8")
        resultado = await IngestDocumentTool(servicios, politica).execute(ruta=str(docs))
        assert resultado.success
        assert servicios.vectors.count_documents() == 2

    @pytest.mark.asyncio
    async def test_respeta_la_allow_list_de_archivos(self, entorno, tmp_path):
        """Indexar es leer: leer fuera de los directorios permitidos sigue
        prohibido aunque el destino sea la memoria."""
        servicios, politica, _, _ = entorno
        resultado = await IngestDocumentTool(servicios, politica).execute(ruta="/etc/passwd")
        assert not resultado.success
        assert "permitidos" in resultado.error or "sensible" in resultado.error

    @pytest.mark.asyncio
    async def test_avisa_cuando_no_hay_vectores(self, entorno):
        servicios, politica, docs, _ = entorno
        resultado = await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        assert "sin vectores" in resultado.output

    @pytest.mark.asyncio
    async def test_un_archivo_ilegible_devuelve_error(self, entorno):
        servicios, politica, docs, _ = entorno
        (docs / "roto.json").write_text("{roto}", encoding="utf-8")
        resultado = await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "roto.json"))
        assert not resultado.success

    @pytest.mark.asyncio
    async def test_una_carpeta_donde_todo_falla_no_se_reporta_como_exito(self, entorno, tmp_path):
        """Decir 'listo' ahí sería exactamente el reporte sin respaldo que el
        proyecto prohíbe."""
        servicios, politica, _, _ = entorno
        rotos = tmp_path / "rotos"
        rotos.mkdir()
        (rotos / "a.json").write_text("{roto}", encoding="utf-8")
        (rotos / "b.json").write_text("{tambien roto}", encoding="utf-8")
        resultado = await IngestDocumentTool(servicios, politica).execute(ruta=str(rotos))
        assert not resultado.success

    @pytest.mark.asyncio
    async def test_reingerir_sin_cambios_se_saltea(self, entorno):
        servicios, politica, docs, _ = entorno
        tool = IngestDocumentTool(servicios, politica)
        await tool.execute(ruta=str(docs / "arq.md"))
        segundo = await tool.execute(ruta=str(docs / "arq.md"))
        assert "sin cambios" in segundo.output


class TestConsulta:
    @pytest.fixture
    async def con_datos(self, entorno):
        servicios, politica, docs, _ = entorno
        await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        return servicios

    @pytest.mark.asyncio
    async def test_devuelve_evidencia_citada(self, con_datos):
        servicios = con_datos
        resultado = await SearchKnowledgeTool(servicios).execute(consulta="PermissionManager")
        assert resultado.success
        assert "arq.md" in resultado.output and "[1]" in resultado.output

    @pytest.mark.asyncio
    async def test_sin_resultados_lo_dice_en_vez_de_inventar(self, con_datos):
        servicios = con_datos
        resultado = await SearchKnowledgeTool(servicios).execute(consulta="receta de souffle")
        assert resultado.success
        assert "No hay nada en la memoria" in resultado.output
        assert "no viene de la memoria del usuario" in resultado.output

    @pytest.mark.asyncio
    async def test_consulta_vacia_es_un_error(self, con_datos):
        servicios = con_datos
        assert not (await SearchKnowledgeTool(servicios).execute(consulta="   ")).success

    @pytest.mark.asyncio
    async def test_acota_la_cantidad_de_resultados(self, con_datos):
        servicios = con_datos
        resultado = await SearchKnowledgeTool(servicios).execute(consulta="JARVIS", resultados=99)
        assert resultado.success

    @pytest.mark.asyncio
    async def test_avisa_que_no_hay_busqueda_vectorial(self, con_datos):
        servicios = con_datos
        resultado = await SearchKnowledgeTool(servicios).execute(consulta="PermissionManager")
        assert "vectorial no disponible" in resultado.output

    @pytest.mark.asyncio
    async def test_registra_la_consulta_para_poder_citarla(self, con_datos):
        servicios = con_datos
        await SearchKnowledgeTool(servicios).execute(consulta="PermissionManager")
        assert servicios.citations.last is not None


class TestFuentes:
    @pytest.mark.asyncio
    async def test_sin_consultas_previas_lo_dice(self, entorno):
        servicios, _, _, _ = entorno
        resultado = await SourcesTool(servicios).execute()
        assert "Todavía no consulté" in resultado.output

    @pytest.mark.asyncio
    async def test_muestra_la_evidencia_real_de_la_ultima_consulta(self, entorno):
        servicios, politica, docs, _ = entorno
        await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        await SearchKnowledgeTool(servicios).execute(consulta="PermissionManager")
        resultado = await SourcesTool(servicios).execute()
        assert "arq.md" in resultado.output and "Confianza global" in resultado.output

    @pytest.mark.asyncio
    async def test_busca_las_fuentes_de_una_consulta_anterior(self, entorno):
        servicios, politica, docs, _ = entorno
        await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        busqueda = SearchKnowledgeTool(servicios)
        await busqueda.execute(consulta="PermissionManager")
        await busqueda.execute(consulta="SQLite")
        resultado = await SourcesTool(servicios).execute(consulta="PermissionManager")
        assert "PermissionManager" in resultado.output

    @pytest.mark.asyncio
    async def test_una_consulta_que_nunca_se_hizo(self, entorno):
        servicios, _, _, _ = entorno
        resultado = await SourcesTool(servicios).execute(consulta="jamás preguntado")
        assert "No tengo registro" in resultado.output


class TestGrafo:
    @pytest.mark.asyncio
    async def test_sin_entidad_devuelve_un_panorama(self, entorno):
        servicios, politica, docs, _ = entorno
        await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        resultado = await ExploreGraphTool(servicios).execute()
        assert "Documentos indexados" in resultado.output
        assert "Tecnologías conocidas" in resultado.output

    @pytest.mark.asyncio
    async def test_muestra_las_relaciones_de_una_entidad(self, entorno):
        servicios, politica, docs, _ = entorno
        await IngestDocumentTool(servicios, politica).execute(ruta=str(docs / "arq.md"))
        resultado = await ExploreGraphTool(servicios).execute(entidad="Python")
        assert "Python" in resultado.output
        assert "Relaciones" in resultado.output or "Sin relaciones" in resultado.output

    @pytest.mark.asyncio
    async def test_entidad_inexistente_no_inventa(self, entorno):
        servicios, _, _, _ = entorno
        resultado = await ExploreGraphTool(servicios).execute(entidad="Kubernetes")
        assert "No hay ninguna entidad" in resultado.output

    @pytest.mark.asyncio
    async def test_el_panorama_declara_si_hay_busqueda_vectorial(self, entorno):
        servicios, _, _, _ = entorno
        resultado = await ExploreGraphTool(servicios).execute()
        assert "Búsqueda vectorial: no disponible" in resultado.output


class TestServicios:
    def test_status_reporta_numeros_reales(self, entorno):
        servicios, _, _, _ = entorno
        estado = servicios.status()
        assert estado["documents"] == 0
        assert estado["vector_search_available"] is False
        assert "embeddings_reason" in estado

    def test_comparten_la_misma_base(self, entorno):
        servicios, _, _, _ = entorno
        servicios.projects.ensure_project("JARVIS", "asistente")
        assert servicios.graph.count_nodes() == 1
        assert servicios.memory.stats().nodes == 1

    def test_los_proyectos_conocidos_alimentan_al_extractor(self, tmp_path):
        """Sin esto, 'InterSoft usa Django' se pierde porque InterSoft no está
        en el léxico de tecnologías."""
        settings = _settings(tmp_path)
        vault = ObsidianVault(settings.obsidian_vault_path)
        primero = build_knowledge_services(settings, vault)
        primero.projects.ensure_project("InterSoft", "SaaS")

        segundo = build_knowledge_services(settings, vault)
        docs = tmp_path / "d"
        docs.mkdir()
        (docs / "i.md").write_text("# I\n\nInterSoft usa Django.\n", encoding="utf-8")
        segundo.pipeline.ingest_file(docs / "i.md")

        from app.knowledge.schema import EntityType

        nodos = segundo.graph.find_by_key(EntityType.PROJECT, "InterSoft")
        assert nodos
        assert "Django" in {n.name for n in segundo.graph.neighbors(nodos[0].node_id)}

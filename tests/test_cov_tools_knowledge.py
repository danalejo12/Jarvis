"""Ramas restantes de app/tools/knowledge.py con servicios falsos controlados."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.security.file_policy import FileAccessPolicy
from app.tools.knowledge import ExploreGraphTool, IngestDocumentTool, SearchKnowledgeTool


class _Resultado:
    def __init__(self, locator: str = "", ok: bool = True, chunks: int = 2, embedded: bool = True) -> None:
        self.locator, self.ok, self.chunks, self.embedded = locator, ok, chunks, embedded
        self.error = None if ok else "falló"

    def summary(self) -> str:
        return f"ingerido {self.locator}"


class _Reporte:
    def __init__(self, ingested: list[_Resultado]) -> None:
        self.ingested = ingested
        self.skipped: list = []
        self.results = ingested

    def summary(self) -> str:
        return f"{len(self.ingested)} ingeridos"


class _Pipeline:
    def __init__(self, reporte: _Reporte | None = None, file_result: _Resultado | None = None,
                 enhance: dict | None = None) -> None:
        self.reporte = reporte
        self.file_result = file_result
        self.enhance = enhance or {"entities": 3, "relations": 2}
        self.enhanced: list[Any] = []

    def ingest_directory(self, ruta, recursive, force):
        return self.reporte

    def ingest_file(self, ruta, force):
        return self.file_result

    async def enhance_document_with_llm(self, doc):
        self.enhanced.append(doc)
        return self.enhance


def _services(pipeline: _Pipeline, llm: bool = True) -> SimpleNamespace:
    return SimpleNamespace(pipeline=pipeline, llm_extractor=object() if llm else None)


@pytest.fixture
def docs(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    (d / "a.md").write_text("# A\n\nJARVIS usa Python.\n", encoding="utf-8")
    return d


async def test_ingest_sin_ruta_es_ruta_invalida(tmp_path):
    tool = IngestDocumentTool(_services(_Pipeline()), FileAccessPolicy((tmp_path,)))
    r = await tool.execute()
    assert r.success is False and r.error.startswith("Ruta inválida")


async def test_ingest_directorio_con_extraccion_llm(docs, tmp_path):
    reporte = _Reporte([_Resultado(str(docs / "a.md")), _Resultado(str(docs / "no_existe.md"))])
    pipeline = _Pipeline(reporte=reporte)
    tool = IngestDocumentTool(_services(pipeline), FileAccessPolicy((tmp_path,)))
    r = await tool.execute(ruta=str(docs))
    assert r.success is True
    # El archivo inexistente falla al parsear y se ignora (best-effort): solo suma uno.
    assert len(pipeline.enhanced) == 1
    assert "Extracción LLM: +3 entidades, +2 relaciones" in r.output


async def test_ingest_archivo_con_extraccion_llm(docs, tmp_path):
    pipeline = _Pipeline(file_result=_Resultado(str(docs / "a.md")))
    tool = IngestDocumentTool(_services(pipeline), FileAccessPolicy((tmp_path,)))
    r = await tool.execute(ruta=str(docs / "a.md"))
    assert r.success is True
    assert r.output.endswith("Extracción LLM: +3 entidades, +2 relaciones")


async def test_ingest_archivo_llm_sin_entidades_no_agrega_mensaje(docs, tmp_path):
    pipeline = _Pipeline(file_result=_Resultado(str(docs / "a.md")), enhance={"entities": 0, "relations": 0})
    tool = IngestDocumentTool(_services(pipeline), FileAccessPolicy((tmp_path,)))
    r = await tool.execute(ruta=str(docs / "a.md"))
    assert r.success is True and "Extracción LLM" not in r.output
    assert len(pipeline.enhanced) == 1


async def test_ingest_archivo_llm_que_falla_es_best_effort(docs, tmp_path):
    class _PipelineRoto(_Pipeline):
        async def enhance_document_with_llm(self, doc):
            raise RuntimeError("LLM caído")

    pipeline = _PipelineRoto(file_result=_Resultado(str(docs / "a.md")))
    tool = IngestDocumentTool(_services(pipeline), FileAccessPolicy((tmp_path,)))
    r = await tool.execute(ruta=str(docs / "a.md"))
    assert (r.success, r.output) == (True, f"ingerido {docs / 'a.md'}")


# ------------------------------------------------------------- consultar


async def test_search_con_vectores_no_agrega_aviso():
    conjunto = SimpleNamespace(is_empty=False, vector_search_available=True, format_for_llm=lambda: "EVIDENCIA")
    registrados: list = []
    services = SimpleNamespace(
        retriever=SimpleNamespace(retrieve=lambda q, top_k, expand_graph: conjunto),
        citations=SimpleNamespace(record=registrados.append),
    )
    r = await SearchKnowledgeTool(services).execute(consulta="x")
    assert r.output == "EVIDENCIA"
    assert registrados == [conjunto]


# ---------------------------------------------------------------- grafo


def _nodo(node_id: str, name: str, content: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        node_id=node_id, name=name, content=content, effective_confidence=0.8,
        entity_type=SimpleNamespace(value="technology"),
        provenance=SimpleNamespace(describe=lambda: "manual"),
    )


class _Graph:
    def __init__(self, nodos, relaciones, vecinos) -> None:
        self._nodos = {n.node_id: n for n in nodos}
        self._relaciones = relaciones
        self._vecinos = vecinos

    def search_text(self, nombre, limit):
        return [self._nodos["n1"]]

    def relations_for(self, node_id):
        return self._relaciones

    def get_node(self, node_id):
        return self._nodos.get(node_id)

    def neighbors(self, node_id, depth):
        return self._vecinos

    def list_nodes(self, entity_type, limit):
        return []


def _rel(src: str, dst: str) -> SimpleNamespace:
    return SimpleNamespace(source_id=src, target_id=dst, type=SimpleNamespace(value="uses"))


async def test_explore_relaciones_entrantes_salientes_y_huerfanas():
    nodos = [_nodo("n1", "JARVIS"), _nodo("n2", "Python"), _nodo("n3", "Usuario")]
    rels = [_rel("n1", "n2"), _rel("n3", "n1"), _rel("n1", "borrado")]
    services = SimpleNamespace(graph=_Graph(nodos, rels, [nodos[1], nodos[2]]))
    r = await ExploreGraphTool(services).execute(entidad="JARVIS", profundidad=2)
    out = r.output
    # Sin `content`, la cabecera pasa directo a las relaciones.
    assert "Fuente: manual\n\n### Relaciones" in out
    assert "- → uses → Python (technology)" in out
    assert "- ← uses ← Usuario (technology)" in out
    assert "borrado" not in out
    assert "### A dos saltos\nPython, Usuario" in out


async def test_explore_sin_relaciones_y_sin_vecinos():
    services = SimpleNamespace(graph=_Graph([_nodo("n1", "JARVIS", content="Asistente")], [], []))
    r = await ExploreGraphTool(services).execute(entidad="JARVIS", profundidad=2)
    assert "\nAsistente" in r.output
    assert "Sin relaciones registradas todavía." in r.output
    assert "A dos saltos" not in r.output


async def test_overview_con_proyectos_y_sin_razon_de_embeddings():
    estado = {"documents": 1, "chunks": 2, "embedded_chunks": 2, "nodes": 3, "relations": 4,
              "vector_search_available": True}
    services = SimpleNamespace(
        status=lambda: estado,
        projects=SimpleNamespace(list_projects=lambda: ["JARVIS", "Web"]),
        graph=SimpleNamespace(list_nodes=lambda entity_type, limit: []),
    )
    r = await ExploreGraphTool(services).execute()
    assert "**Proyectos:** JARVIS, Web" in r.output
    assert "Búsqueda vectorial: disponible" in r.output
    assert "Tecnologías" not in r.output
    assert "  (" not in r.output

from __future__ import annotations

import pytest

from app.database.db import init_db
from app.knowledge.galaxy import GalaxyBuilder, _UnionFind
from app.knowledge.schema import (
    EntityType,
    KnowledgeNode,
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


@pytest.fixture
def builder(store) -> GalaxyBuilder:
    return GalaxyBuilder(store)


def _prov(tipo: SourceType = SourceType.DOCUMENT, locator: str = "/docs/arq.md") -> Provenance:
    return Provenance(type=tipo, locator=locator, label=locator.split("/")[-1])


def _node(store, name: str, tipo: EntityType = EntityType.TECHNOLOGY, **kwargs) -> KnowledgeNode:
    nodo = KnowledgeNode(name=name, entity_type=tipo, provenance=_prov(), **kwargs)
    store.upsert_node(nodo)
    return nodo


def _link(store, a, b, tipo: RelationType = RelationType.USES, confidence: float = 0.8):
    store.add_relation(
        Relationship(
            source_id=a.node_id, target_id=b.node_id, type=tipo,
            provenance=_prov(), confidence=confidence,
        )
    )


@pytest.fixture
def grafo(store):
    """Dos componentes conexas separadas, más un nodo aislado."""
    jarvis = _node(store, "JARVIS", EntityType.PROJECT, importance=0.9)
    python = _node(store, "Python")
    sqlite = _node(store, "SQLite")
    inter = _node(store, "InterSoft", EntityType.PROJECT, importance=0.8)
    django = _node(store, "Django")
    suelto = _node(store, "Kafka")

    _link(store, jarvis, python)
    _link(store, jarvis, sqlite)
    _link(store, inter, django)
    return {
        "jarvis": jarvis, "python": python, "sqlite": sqlite,
        "inter": inter, "django": django, "suelto": suelto,
    }


class TestUnionFind:
    def test_agrupa_lo_conectado(self):
        uf = _UnionFind(["a", "b", "c"])
        uf.union("a", "b")
        grupos = uf.groups()
        assert grupos["a"] == grupos["b"] != grupos["c"]

    def test_la_numeracion_es_estable(self):
        """Dos snapshots iguales deben dar los mismos colores: si el grupo
        cambiara de número entre cargas, la galaxia se repintaría sola."""
        def construir():
            uf = _UnionFind(["x", "y", "z"])
            uf.union("y", "z")
            return uf.groups()

        assert construir() == construir()

    def test_el_grupo_mas_grande_va_primero(self):
        uf = _UnionFind(["a", "b", "c", "d"])
        uf.union("a", "b")
        uf.union("b", "c")
        grupos = uf.groups()
        assert grupos["a"] == 0 and grupos["d"] == 1


class TestSnapshot:
    def test_grafo_vacio(self, builder):
        snapshot = builder.build()
        assert snapshot.is_empty
        assert snapshot.to_dict()["stats"]["shown"] == 0

    def test_incluye_nodos_y_aristas(self, builder, grafo):
        snapshot = builder.build()
        assert len(snapshot.nodes) == 6
        assert len(snapshot.edges) == 3

    def test_solo_incluye_aristas_entre_nodos_visibles(self, builder, grafo):
        """Una arista con un extremo fuera de la vista dibujaría una línea
        que sale hacia la nada."""
        snapshot = builder.build(entity_types=["project"])
        visibles = {n.id for n in snapshot.nodes}
        assert all(e.source in visibles and e.target in visibles for e in snapshot.edges)

    def test_reporta_los_totales_reales_del_grafo(self, builder, grafo):
        snapshot = builder.build(entity_types=["project"])
        assert len(snapshot.nodes) == 2
        assert snapshot.total_nodes == 6

    def test_el_grado_se_calcula_sobre_lo_visible(self, builder, grafo):
        snapshot = builder.build()
        jarvis = next(n for n in snapshot.nodes if n.label == "JARVIS")
        suelto = next(n for n in snapshot.nodes if n.label == "Kafka")
        assert jarvis.degree == 2
        assert suelto.degree == 0

    def test_el_payload_es_serializable(self, builder, grafo):
        import json

        json.dumps(builder.build().to_dict())


class TestClusters:
    def test_las_componentes_conexas_son_clusters_distintos(self, builder, grafo):
        """Dos nodos comparten color porque hay un camino real entre ellos,
        no por una similitud inventada."""
        snapshot = builder.build()
        por_nombre = {n.label: n.cluster for n in snapshot.nodes}
        assert por_nombre["JARVIS"] == por_nombre["Python"] == por_nombre["SQLite"]
        assert por_nombre["InterSoft"] == por_nombre["Django"]
        assert por_nombre["JARVIS"] != por_nombre["InterSoft"]

    def test_un_nodo_aislado_es_su_propio_cluster(self, builder, grafo):
        snapshot = builder.build()
        por_nombre = {n.label: n.cluster for n in snapshot.nodes}
        assert por_nombre["Kafka"] not in {por_nombre["JARVIS"], por_nombre["InterSoft"]}

    def test_cuenta_los_clusters(self, builder, grafo):
        assert builder.build().clusters == 3


class TestFiltros:
    def test_filtra_por_tipo(self, builder, grafo):
        snapshot = builder.build(entity_types=["project"])
        assert {n.label for n in snapshot.nodes} == {"JARVIS", "InterSoft"}

    def test_acepta_varios_tipos(self, builder, grafo):
        snapshot = builder.build(entity_types=["project", "technology"])
        assert len(snapshot.nodes) == 6

    def test_un_tipo_inexistente_se_descarta_sin_romper(self, builder, grafo):
        """La vista puede mandar un filtro viejo tras un cambio de esquema:
        eso no debe tumbar la galaxia entera."""
        snapshot = builder.build(entity_types=["no_existe", "project"])
        assert snapshot.filters["types"] == ["project"]

    def test_filtra_por_confianza_minima(self, store, builder):
        _node(store, "Confiable", confidence=0.95)
        _node(store, "Dudosa", confidence=0.2)
        etiquetas = {n.label for n in builder.build(min_confidence=0.5).nodes}
        assert "Confiable" in etiquetas and "Dudosa" not in etiquetas

    def test_solo_ofrece_tipos_con_nodos_reales(self, builder, grafo):
        """Ofrecer los 16 tipos del esquema cuando 13 están vacíos hace que
        el usuario los pruebe y no pase nada."""
        assert set(builder.available_types()) == {"project", "technology"}

    def test_los_filtros_aplicados_vuelven_en_el_payload(self, builder, grafo):
        snapshot = builder.build(entity_types=["project"], min_confidence=0.3)
        assert snapshot.filters["types"] == ["project"]
        assert snapshot.filters["minConfidence"] == 0.3


class TestTruncado:
    def test_recorta_y_lo_declara(self, store, builder):
        """Mostrar 300 de 5000 sin avisar le hace creer al usuario que eso es
        todo lo que JARVIS sabe."""
        for i in range(30):
            _node(store, f"Nodo {i}", importance=i / 30)
        snapshot = builder.build(max_nodes=10)
        assert len(snapshot.nodes) == 10
        assert snapshot.truncated is True
        assert snapshot.to_dict()["stats"]["hidden"] == 20

    def test_sin_recorte_no_lo_declara(self, builder, grafo):
        assert builder.build(max_nodes=100).truncated is False

    def test_el_recorte_prioriza_importancia(self, store, builder):
        _node(store, "Clave", importance=1.0)
        for i in range(10):
            _node(store, f"Menor {i}", importance=0.1)
        assert "Clave" in {n.label for n in builder.build(max_nodes=3).nodes}

    def test_el_recorte_prioriza_conectividad(self, store, builder):
        """Un nodo con muchas relaciones explica más de la galaxia que uno
        aislado, aunque el aislado sea 'importante' en abstracto."""
        hub = _node(store, "Hub", importance=0.5)
        for i in range(6):
            otro = _node(store, f"Satelite {i}", importance=0.5)
            _link(store, hub, otro)
        for i in range(6):
            _node(store, f"Aislado {i}", importance=0.5)
        assert "Hub" in {n.label for n in builder.build(max_nodes=4).nodes}


class TestFoco:
    def test_muestra_solo_la_vecindad(self, builder, grafo):
        snapshot = builder.build(focus_id=grafo["jarvis"].node_id, depth=1)
        assert {n.label for n in snapshot.nodes} == {"JARVIS", "Python", "SQLite"}

    def test_dos_saltos_alcanzan_mas_lejos(self, store, builder, grafo):
        lejano = _node(store, "Lejano")
        _link(store, grafo["python"], lejano)
        un_salto = {n.label for n in builder.build(focus_id=grafo["jarvis"].node_id, depth=1).nodes}
        dos_saltos = {n.label for n in builder.build(focus_id=grafo["jarvis"].node_id, depth=2).nodes}
        assert "Lejano" not in un_salto
        assert "Lejano" in dos_saltos

    def test_un_nodo_inexistente_devuelve_vacio_sin_romper(self, builder, grafo):
        assert builder.build(focus_id="fantasma").is_empty

    def test_la_profundidad_esta_acotada(self, builder, grafo):
        """Sin tope, un `depth` grande recorrería el grafo entero y el foco
        dejaría de ser foco."""
        assert not builder.build(focus_id=grafo["jarvis"].node_id, depth=99).is_empty


class TestBusquedaEnGrafo:
    def test_query_vacia(self, builder, grafo):
        assert builder.search("   ") == []

    def test_encuentra_por_nombre(self, builder, grafo):
        assert "Django" in {r["label"] for r in builder.search("djan")}

    def test_prioriza_coincidencias_de_nombre(self, store, builder):
        """En el RAG buscar en el contenido es correcto; en un buscador es
        desconcertante que aparezcan nodos cuyo nombre no coincide."""
        _node(store, "PostgreSQL")
        _node(store, "Otro", content="usamos PostgreSQL en producción")
        resultados = builder.search("PostgreSQL")
        assert resultados[0]["label"] == "PostgreSQL"
        assert resultados[0]["matchesName"] is True

    def test_sin_coincidencias(self, builder, grafo):
        assert builder.search("kubernetes-inexistente") == []

    def test_la_busqueda_incluye_la_vecindad_para_dar_contexto(self, builder, grafo):
        """Sin vecinos, un resultado aparece como un punto suelto y la
        galaxia no explica nada."""
        snapshot = builder.build(query="JARVIS")
        assert {"Python", "SQLite"} <= {n.label for n in snapshot.nodes}


class TestDetalleDeNodo:
    def test_nodo_inexistente(self, builder):
        assert builder.node_detail("fantasma") is None

    def test_incluye_lo_que_pide_la_especificacion(self, builder, grafo):
        detalle = builder.node_detail(grafo["jarvis"].node_id)
        for campo in ("label", "type", "summary", "confidence", "source", "updatedAt", "citation"):
            assert campo in detalle

    def test_separa_relaciones_entrantes_y_salientes(self, builder, grafo):
        detalle = builder.node_detail(grafo["python"].node_id)
        assert [e["label"] for e in detalle["incoming"]] == ["JARVIS"]
        assert detalle["outgoing"] == []

    def test_los_documentos_que_lo_mencionan_van_aparte(self, store, builder):
        """Un documento que MENCIONA el nodo es su procedencia, no una
        relación conceptual."""
        tech = _node(store, "Redis")
        doc = _node(store, "notas.md", EntityType.DOCUMENT)
        _link(store, doc, tech, RelationType.MENTIONS)
        detalle = builder.node_detail(tech.node_id)
        assert [d["label"] for d in detalle["documents"]] == ["notas.md"]
        assert detalle["incoming"] == []

    def test_marca_un_nodo_sin_reverificar(self, store, builder):
        from datetime import datetime, timedelta, timezone

        viejo = datetime.now(timezone.utc) - timedelta(days=200)
        nodo = KnowledgeNode(
            name="Viejo", entity_type=EntityType.CONCEPT, provenance=_prov(),
            created_at=viejo, updated_at=viejo,
        )
        store.upsert_node(nodo)
        assert builder.node_detail(nodo.node_id)["stale"] is True

    def test_expone_confianza_declarada_y_efectiva(self, store, builder):
        """El techo por confiabilidad de fuente tiene que ser visible: si
        solo se mostrara la efectiva, el usuario no sabría por qué bajó."""
        nodo = KnowledgeNode(
            name="DeForo", entity_type=EntityType.CONCEPT,
            provenance=_prov(SourceType.WEB_FORUM, "/x/foro"), confidence=0.99,
        )
        store.upsert_node(nodo)
        detalle = builder.node_detail(nodo.node_id)
        assert detalle["declaredConfidence"] == 0.99
        assert detalle["confidence"] < 0.99

    def test_una_relacion_hacia_un_nodo_borrado_se_ignora(self, store, builder, grafo):
        store.add_relation(
            Relationship(
                source_id=grafo["jarvis"].node_id, target_id="inexistente",
                type=RelationType.USES, provenance=_prov(),
            )
        )
        detalle = builder.node_detail(grafo["jarvis"].node_id)
        assert all(e["label"] for e in detalle["outgoing"])


# ======================================================================
# Cierre de Phase 3: timeline, proyecto, similitud semántica
# ======================================================================


class TestTimeline:
    def test_grafo_vacio_no_inventa_rango(self, builder):
        tl = builder.timeline()
        assert tl["min"] == "" and tl["buckets"] == []

    def test_reporta_el_span_real(self, store, builder):
        from datetime import datetime, timedelta, timezone

        ahora = datetime.now(timezone.utc)
        for dias in (0, 10, 20):
            store.upsert_node(
                KnowledgeNode(
                    name=f"N{dias}", entity_type=EntityType.CONCEPT, provenance=_prov(),
                    created_at=ahora - timedelta(days=dias), updated_at=ahora - timedelta(days=dias),
                )
            )
        assert builder.timeline()["span_days"] == pytest.approx(20, abs=0.1)

    def test_todo_ingerido_a_la_vez_da_un_solo_tramo(self, store, builder):
        """Caso real y frecuente (una primera ingestión masiva): un
        histograma de un solo punto es la verdad, no un caso degenerado."""
        from datetime import datetime, timezone

        instante = datetime.now(timezone.utc)
        for i in range(3):
            store.upsert_node(
                KnowledgeNode(
                    name=f"N{i}", entity_type=EntityType.CONCEPT, provenance=_prov(),
                    created_at=instante, updated_at=instante,
                )
            )
        tl = builder.timeline()
        assert len(tl["buckets"]) == 1
        assert tl["buckets"][0]["count"] == 3

    def test_los_conteos_suman_todos_los_nodos(self, store, builder):
        from datetime import datetime, timedelta, timezone

        ahora = datetime.now(timezone.utc)
        for i in range(12):
            store.upsert_node(
                KnowledgeNode(
                    name=f"N{i}", entity_type=EntityType.CONCEPT, provenance=_prov(),
                    created_at=ahora - timedelta(days=i), updated_at=ahora - timedelta(days=i),
                )
            )
        assert sum(b["count"] for b in builder.timeline()["buckets"]) == 12

    def test_el_eje_no_se_mueve_con_los_filtros(self, store, builder, grafo):
        """Si el eje se recalculara con cada filtro, el control se movería
        bajo el cursor mientras el usuario lo arrastra."""
        completo = builder.build().timeline
        filtrado = builder.build(entity_types=["project"]).timeline
        assert completo["min"] == filtrado["min"] and completo["max"] == filtrado["max"]


class TestFiltroTemporal:
    @pytest.fixture
    def fechado(self, store):
        from datetime import datetime, timedelta, timezone

        ahora = datetime.now(timezone.utc)
        for nombre, dias in (("Viejo", 30), ("Medio", 15), ("Nuevo", 1)):
            store.upsert_node(
                KnowledgeNode(
                    name=nombre, entity_type=EntityType.CONCEPT, provenance=_prov(),
                    created_at=ahora - timedelta(days=dias), updated_at=ahora - timedelta(days=dias),
                )
            )
        return ahora

    def test_since_deja_solo_lo_reciente(self, builder, fechado):
        from datetime import timedelta

        corte = (fechado - timedelta(days=10)).isoformat()
        assert {n.label for n in builder.build(since=corte).nodes} == {"Nuevo"}

    def test_until_deja_solo_lo_anterior(self, builder, fechado):
        from datetime import timedelta

        corte = (fechado - timedelta(days=10)).isoformat()
        assert {n.label for n in builder.build(until=corte).nodes} == {"Viejo", "Medio"}

    def test_un_rango_invertido_se_corrige(self, builder, fechado):
        """Devolver vacío se vería idéntico a 'no hay nada en ese período'."""
        from datetime import timedelta

        desde = (fechado - timedelta(days=10)).isoformat()
        assert {n.label for n in builder.build(since=fechado.isoformat(), until=desde).nodes} == {"Nuevo"}

    def test_una_fecha_ilegible_se_ignora(self, builder, fechado):
        """El control puede mandar un valor a medio escribir mientras el
        usuario tipea: eso no debería vaciar la galaxia."""
        assert len(builder.build(since="no-soy-una-fecha").nodes) == 3

    def test_una_fecha_sin_zona_no_explota(self, builder, fechado):
        """Comparar una datetime naive con una aware lanza TypeError."""
        from datetime import timedelta

        naive = (fechado - timedelta(days=10)).replace(tzinfo=None).isoformat()
        assert {n.label for n in builder.build(since=naive).nodes} == {"Nuevo"}

    def test_el_rango_aplicado_vuelve_en_el_payload(self, builder, fechado):
        from datetime import timedelta

        corte = (fechado - timedelta(days=10)).isoformat()
        assert builder.build(since=corte).filters["since"]


class TestFiltroPorProyecto:
    def test_muestra_el_proyecto_y_su_vecindad(self, builder, grafo):
        assert {n.label for n in builder.build(project="InterSoft").nodes} == {"InterSoft", "Django"}

    def test_no_mezcla_proyectos(self, builder, grafo):
        assert "JARVIS" not in {n.label for n in builder.build(project="InterSoft").nodes}

    def test_un_proyecto_inexistente_devuelve_vacio(self, builder, grafo):
        """Nunca 'lo más parecido': dibujaría el grafo de otro proyecto sin
        avisar."""
        assert builder.build(project="Fantasma").is_empty

    def test_ignora_mayusculas_y_espacios(self, builder, grafo):
        assert not builder.build(project="  intersoft ").is_empty

    def test_se_combina_con_el_filtro_de_tipo(self, builder, grafo):
        etiquetas = {n.label for n in builder.build(project="InterSoft", entity_types=["technology"]).nodes}
        assert etiquetas == {"Django"}

    def test_solo_ofrece_proyectos_que_existen_como_nodo(self, builder, grafo):
        """Un proyecto registrado pero sin nodo aparecería en el selector y
        no dibujaría nada."""
        assert builder.available_projects() == ["InterSoft", "JARVIS"]

    def test_el_foco_tiene_precedencia_sobre_el_proyecto(self, builder, grafo):
        snapshot = builder.build(focus_id=grafo["jarvis"].node_id, project="InterSoft", depth=1)
        assert "JARVIS" in {n.label for n in snapshot.nodes}


class TestSimilitudSemantica:
    @pytest.fixture
    def con_vectores(self, store):
        from tests.knowledge_doubles import DeterministicEmbeddingProvider

        proveedor = DeterministicEmbeddingProvider()
        textos = {
            "PostgreSQL": "base de datos relacional con transacciones",
            "MySQL": "base de datos relacional con transacciones",
            "Whisper": "transcripción de audio a texto en local",
        }
        vectores = proveedor.embed([f"{k}. {v}" for k, v in textos.items()])
        nodos = {}
        for (nombre, contenido), vector in zip(textos.items(), vectores):
            nodo = KnowledgeNode(
                name=nombre, entity_type=EntityType.TECHNOLOGY, provenance=_prov(),
                content=contenido, embedding=tuple(vector),
            )
            store.upsert_node(nodo)
            nodos[nombre] = nodo
        return GalaxyBuilder(store, embeddings=proveedor), nodos

    def test_encuentra_lo_parecido(self, con_vectores):
        builder, nodos = con_vectores
        resultado = builder.similar_nodes(nodos["PostgreSQL"].node_id)
        assert resultado["available"] is True
        assert resultado["results"][0]["label"] == "MySQL"

    def test_no_se_devuelve_a_si_mismo(self, con_vectores):
        builder, nodos = con_vectores
        etiquetas = {r["label"] for r in builder.similar_nodes(nodos["PostgreSQL"].node_id)["results"]}
        assert "PostgreSQL" not in etiquetas

    def test_lo_no_relacionado_queda_fuera_por_el_umbral(self, con_vectores):
        builder, nodos = con_vectores
        etiquetas = {r["label"] for r in builder.similar_nodes(nodos["PostgreSQL"].node_id)["results"]}
        assert "Whisper" not in etiquetas

    def test_marca_lo_parecido_pero_no_conectado(self, con_vectores):
        """Es la señal interesante: una relación que probablemente falte
        registrar en el grafo."""
        builder, nodos = con_vectores
        mysql = next(
            r for r in builder.similar_nodes(nodos["PostgreSQL"].node_id)["results"]
            if r["label"] == "MySQL"
        )
        assert mysql["connected"] is False

    def test_marca_lo_que_ya_esta_conectado(self, store, con_vectores):
        builder, nodos = con_vectores
        _link(store, nodos["PostgreSQL"], nodos["MySQL"], RelationType.RELATED_TO)
        mysql = next(
            r for r in builder.similar_nodes(nodos["PostgreSQL"].node_id)["results"]
            if r["label"] == "MySQL"
        )
        assert mysql["connected"] is True

    def test_los_resultados_vienen_ordenados(self, con_vectores):
        builder, nodos = con_vectores
        puntajes = [r["score"] for r in builder.similar_nodes(nodos["PostgreSQL"].node_id, min_score=0.0)["results"]]
        assert puntajes == sorted(puntajes, reverse=True)

    def test_un_nodo_sin_vector_lo_dice(self, store, builder):
        """'No hay' y 'no puedo calcularlo' son cosas distintas."""
        nodo = _node(store, "SinVector")
        resultado = builder.similar_nodes(nodo.node_id)
        assert resultado["available"] is False
        assert resultado["results"] == []
        assert resultado["reason"]

    def test_sin_proveedor_el_motivo_lo_explica(self, store):
        nodo = _node(store, "SinVector")
        resultado = GalaxyBuilder(store).similar_nodes(nodo.node_id)
        assert "deshabilitada" in resultado["reason"]

    def test_un_nodo_inexistente(self, builder):
        assert builder.similar_nodes("fantasma")["available"] is False

    def test_ignora_vectores_de_otra_dimension(self, store, con_vectores):
        """Un vector de otro modelo daría un número sin sentido, no un
        parecido bajo."""
        builder, nodos = con_vectores
        store.upsert_node(
            KnowledgeNode(
                name="OtroModelo", entity_type=EntityType.CONCEPT,
                provenance=_prov(), embedding=(1.0, 0.0),
            )
        )
        etiquetas = {r["label"] for r in builder.similar_nodes(nodos["PostgreSQL"].node_id, min_score=0.0)["results"]}
        assert "OtroModelo" not in etiquetas

    def test_un_vector_cero_no_rompe_el_coseno(self, store, con_vectores):
        builder, nodos = con_vectores
        dimension = len(nodos["PostgreSQL"].embedding)
        store.upsert_node(
            KnowledgeNode(
                name="Cero", entity_type=EntityType.CONCEPT,
                provenance=_prov(), embedding=tuple([0.0] * dimension),
            )
        )
        assert builder.similar_nodes(nodos["PostgreSQL"].node_id, min_score=0.0)["available"] is True

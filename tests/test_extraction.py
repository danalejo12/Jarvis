from __future__ import annotations

import pytest

from app.knowledge.extraction import (
    ExtractedEntity,
    ExtractedRelation,
    ExtractionResult,
    LLMEntityExtractor,
    RuleBasedExtractor,
)
from app.knowledge.schema import EntityType, Provenance, RelationType, SourceType


@pytest.fixture
def prov() -> Provenance:
    return Provenance(type=SourceType.DOCUMENT, locator="/docs/arq.md", label="arq.md")


@pytest.fixture
def extractor() -> RuleBasedExtractor:
    return RuleBasedExtractor(
        extra_entities={"JARVIS": EntityType.PROJECT, "InterSoft": EntityType.PROJECT}
    )


def _nombres(resultado: ExtractionResult, tipo: EntityType) -> set[str]:
    return {e.name for e in resultado.entities if e.entity_type is tipo}


def _relaciones(resultado: ExtractionResult) -> set[tuple[str, str, str]]:
    return {(r.source_name, r.relation_type.value, r.target_name) for r in resultado.relations}


class TestEntidades:
    def test_texto_vacio(self, extractor, prov):
        assert extractor.extract("   ", prov).is_empty

    def test_reconoce_tecnologias_del_lexico(self, extractor, prov):
        resultado = extractor.extract("Usamos PostgreSQL y Redis en producción.", prov)
        assert _nombres(resultado, EntityType.TECHNOLOGY) == {"PostgreSQL", "Redis"}

    def test_normaliza_al_nombre_canonico(self, extractor, prov):
        """`postgresql` en minúscula y `PostgreSQL` son el mismo sujeto."""
        resultado = extractor.extract("corremos postgresql", prov)
        assert _nombres(resultado, EntityType.TECHNOLOGY) == {"PostgreSQL"}

    def test_reconoce_entidades_extra_con_su_tipo(self, extractor, prov):
        resultado = extractor.extract("JARVIS y InterSoft avanzan.", prov)
        assert _nombres(resultado, EntityType.PROJECT) == {"JARVIS", "InterSoft"}

    def test_no_inventa_entidades_por_mayusculas(self, extractor, prov):
        """Un extractor optimista llena el grafo de basura ('Sin', 'Para',
        'Nota') que después hay que limpiar a mano."""
        resultado = extractor.extract("Para Nota Sin Embargo Este Sistema.", prov)
        assert resultado.entities == []

    def test_no_confunde_subcadenas(self, extractor, prov):
        """`Gol` no debe disparar `Go`."""
        resultado = extractor.extract("El Golang no está, pero Goliat sí.", prov)
        assert "Go" not in _nombres(resultado, EntityType.TECHNOLOGY)

    def test_reconoce_nombres_con_simbolos(self, extractor, prov):
        resultado = extractor.extract("Next.js sobre Node.js, con C# de fondo.", prov)
        assert {"Next.js", "Node.js", "C#"} <= _nombres(resultado, EntityType.TECHNOLOGY)

    def test_no_duplica_menciones_repetidas(self, extractor, prov):
        resultado = extractor.extract("Python, Python y más Python.", prov)
        assert len(_nombres(resultado, EntityType.TECHNOLOGY)) == 1

    def test_cada_entidad_trae_la_evidencia_que_la_justifica(self, extractor, prov):
        """Una entidad sin evidencia no se puede auditar."""
        resultado = extractor.extract("El backend corre sobre PostgreSQL desde 2024.", prov)
        entidad = next(e for e in resultado.entities if e.name == "PostgreSQL")
        assert "PostgreSQL" in entidad.evidence

    def test_la_confianza_no_es_absoluta(self, extractor, prov):
        """Detectar la mención es seguro; el sentido no: el texto podría
        decir 'evaluamos PostgreSQL y lo descartamos'."""
        resultado = extractor.extract("Evaluamos PostgreSQL.", prov)
        assert all(e.confidence < 1.0 for e in resultado.entities)


class TestDecisiones:
    @pytest.mark.parametrize(
        "texto",
        [
            "Se decidió usar SQLite en vez de Neo4j.",
            "Decidimos migrar a FastAPI el mes que viene.",
            "Elegimos Django por el ORM.",
            "We decided to keep the graph in SQLite.",
        ],
    )
    def test_detecta_marcas_de_decision(self, extractor, prov, texto):
        assert _nombres(extractor.extract(texto, prov), EntityType.DECISION)

    def test_una_frase_comun_no_es_una_decision(self, extractor, prov):
        assert not _nombres(extractor.extract("Hoy llovió mucho.", prov), EntityType.DECISION)


class TestRelaciones:
    def test_detecta_uso(self, extractor, prov):
        resultado = extractor.extract("JARVIS usa Python.", prov)
        assert ("JARVIS", "uses", "Python") in _relaciones(resultado)

    def test_detecta_varios_objetos_coordinados(self, extractor, prov):
        """'usa Python y SQLite' son dos relaciones reales, no una."""
        resultado = extractor.extract("JARVIS usa Python y SQLite.", prov)
        assert {("JARVIS", "uses", "Python"), ("JARVIS", "uses", "SQLite")} <= _relaciones(resultado)

    def test_no_cruza_el_fin_de_oracion(self, extractor, prov):
        """El patrón es codicioso: sin corte, enlazaría con el sujeto de la
        oración siguiente."""
        resultado = extractor.extract("JARVIS usa Python. InterSoft usa Django.", prov)
        relaciones = _relaciones(resultado)
        assert ("JARVIS", "uses", "InterSoft") not in relaciones
        assert ("InterSoft", "uses", "Django") in relaciones

    def test_resuelve_el_sujeto_aunque_tenga_palabras_delante(self, extractor, prov):
        resultado = extractor.extract("El proyecto JARVIS requiere Docker.", prov)
        assert ("JARVIS", "requires", "Docker") in _relaciones(resultado)

    def test_detecta_el_objeto_al_final_de_la_frase(self, extractor, prov):
        """Regresión: el objeto llegaba como 'PostgreSQL.' con el punto
        pegado y no coincidía con nada del léxico."""
        resultado = extractor.extract("InterSoft depende de PostgreSQL.", prov)
        assert ("InterSoft", "depends_on", "PostgreSQL") in _relaciones(resultado)

    @pytest.mark.parametrize(
        "texto, esperado",
        [
            ("JARVIS depende de SQLite", "depends_on"),
            ("JARVIS requiere Docker", "requires"),
            ("JARVIS implementa REST", "implements"),
            ("Redis bloquea Celery", "blocks"),
            ("MongoDB reemplaza a PostgreSQL", "contradicts"),
            ("Django es parte de InterSoft", "part_of"),
            ("InterSoft está construido con Django", "uses"),
            ("Next.js corre sobre Node.js", "uses"),
        ],
    )
    def test_tipos_de_relacion(self, extractor, prov, texto, esperado):
        assert any(r.relation_type.value == esperado for r in extractor.extract(texto, prov).relations)

    def test_ignora_frases_sin_entidades_reales(self, extractor, prov):
        """Sin esta condición, 'el sistema usa mucha memoria' crea un nodo
        'el sistema' y otro 'mucha memoria'."""
        assert extractor.extract("El sistema usa mucha memoria disponible.", prov).relations == []

    def test_no_crea_relaciones_reflexivas(self, extractor, prov):
        assert all(
            r.source_name != r.target_name for r in extractor.extract("Python usa Python.", prov).relations
        )

    def test_no_duplica_la_misma_relacion(self, extractor, prov):
        resultado = extractor.extract("JARVIS usa Python. JARVIS usa Python.", prov)
        assert len(_relaciones(resultado)) == len(resultado.relations)


class TestMerge:
    def test_se_queda_con_la_entidad_mas_confiable(self):
        baja = ExtractionResult(entities=[ExtractedEntity("Redis", EntityType.TECHNOLOGY, 0.4)])
        alta = ExtractionResult(entities=[ExtractedEntity("Redis", EntityType.TECHNOLOGY, 0.9)])
        fusion = baja.merge(alta)
        assert len(fusion.entities) == 1
        assert fusion.entities[0].confidence == 0.9

    def test_deduplica_relaciones_equivalentes(self):
        rel = ExtractedRelation("A", "B", RelationType.USES, 0.7)
        fusion = ExtractionResult(relations=[rel]).merge(ExtractionResult(relations=[rel]))
        assert len(fusion.relations) == 1


class TestLLMExtractor:
    def test_la_interfaz_sincrona_se_declara_no_soportada(self):
        """Mejor que bloquear el event loop a escondidas con asyncio.run()."""
        with pytest.raises(NotImplementedError):
            LLMEntityExtractor(provider=None).extract("x", None)

    def test_respuesta_sin_json_no_rompe(self):
        assert LLMEntityExtractor._parse("lo siento, no puedo", "x").is_empty

    def test_json_invalido_no_rompe(self):
        """Un LLM devuelve JSON roto de vez en cuando; eso no puede cancelar
        una ingestión de 200 archivos."""
        assert LLMEntityExtractor._parse('{"entities": [', "x").is_empty

    def test_extrae_json_envuelto_en_fences(self):
        crudo = '```json\n{"entities":[{"name":"Redis","type":"technology","confidence":0.9}],"relations":[]}\n```'
        resultado = LLMEntityExtractor._parse(crudo, "usamos Redis")
        assert [e.name for e in resultado.entities] == ["Redis"]

    def test_la_confianza_del_llm_tiene_techo(self):
        """Lo que dice un LLM sobre un texto es una lectura, no el texto: no
        puede pesar como una afirmación directa del usuario."""
        crudo = '{"entities":[{"name":"Redis","type":"technology","confidence":1.0}],"relations":[]}'
        assert LLMEntityExtractor._parse(crudo, "x").entities[0].confidence <= 0.75

    def test_descarta_items_mal_formados_y_conserva_el_resto(self):
        crudo = (
            '{"entities":[{"name":"Redis","type":"technology"},'
            '{"type":"technology"},'
            '{"name":"X","type":"tipo_inexistente"}],"relations":[]}'
        )
        assert [e.name for e in LLMEntityExtractor._parse(crudo, "x").entities] == ["Redis"]

    def test_parsea_relaciones(self):
        crudo = '{"entities":[],"relations":[{"source":"A","target":"B","type":"uses","confidence":0.5}]}'
        relaciones = LLMEntityExtractor._parse(crudo, "x").relations
        assert relaciones[0].relation_type is RelationType.USES

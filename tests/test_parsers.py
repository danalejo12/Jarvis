from __future__ import annotations

import pytest

from app.knowledge.parsers import (
    CodeParser,
    CsvParser,
    JsonParser,
    MarkdownParser,
    MissingDependencyError,
    ParserError,
    ParserRegistry,
    TextParser,
)
from app.knowledge.schema import SourceType


@pytest.fixture
def registry() -> ParserRegistry:
    return ParserRegistry()


def _write(tmp_path, nombre: str, contenido: str, encoding: str = "utf-8"):
    ruta = tmp_path / nombre
    ruta.write_text(contenido, encoding=encoding)
    return ruta


class TestTexto:
    def test_lee_texto_plano(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "notas.txt", "una nota cualquiera"))
        assert doc.text == "una nota cualquiera"
        assert doc.title == "notas"

    def test_tolera_encoding_no_utf8(self, registry, tmp_path):
        """Archivos viejos de Windows en cp1252: acentos rotos es mucho mejor
        que ningún documento."""
        ruta = tmp_path / "viejo.txt"
        ruta.write_bytes("café con leche".encode("latin-1"))
        assert "con leche" in registry.parse(ruta).text


class TestMarkdown:
    def test_detecta_encabezados_como_secciones(self, registry, tmp_path):
        doc = registry.parse(
            _write(tmp_path, "arq.md", "# Arquitectura\n\ncuerpo\n\n## Seguridad\n\notro cuerpo")
        )
        assert [s.title for s in doc.sections] == ["Arquitectura", "Seguridad"]
        assert [s.level for s in doc.sections] == [1, 2]

    def test_usa_el_h1_como_titulo(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "x.md", "# Título Real\n\ncuerpo"))
        assert doc.title == "Título Real"

    def test_descarta_el_frontmatter(self, registry, tmp_path):
        """Indexar `tipo: proyecto` mete claves sueltas en los resultados."""
        doc = registry.parse(
            _write(tmp_path, "n.md", "---\ntipo: proyecto\ncreado: 2026-01-01\n---\n\n# T\n\ncuerpo")
        )
        assert "tipo: proyecto" not in doc.text
        assert "cuerpo" in doc.text

    def test_sin_encabezados_no_inventa_secciones(self, registry, tmp_path):
        assert registry.parse(_write(tmp_path, "p.md", "solo texto")).sections == ()


class TestJson:
    def test_aplana_a_clave_valor(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "cfg.json", '{"database": {"engine": "postgres"}}'))
        assert doc.text == "database.engine: postgres"

    def test_aplana_listas_con_indice(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "l.json", '{"tags": ["a", "b"]}'))
        assert "tags[0]: a" in doc.text and "tags[1]: b" in doc.text

    def test_json_invalido_falla_con_mensaje_claro(self, registry, tmp_path):
        with pytest.raises(ParserError, match="JSON inválido"):
            registry.parse(_write(tmp_path, "malo.json", "{no soy json}"))


class TestCsv:
    def test_emite_columna_valor_por_fila(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "gente.csv", "nombre,rol\nDani,dev\nAna,pm\n"))
        assert "nombre: Dani · rol: dev" in doc.text
        assert doc.metadata["columns"] == ["nombre", "rol"]

    def test_soporta_tsv(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "g.tsv", "a\tb\n1\t2\n"))
        assert "a: 1 · b: 2" in doc.text


class TestCodigo:
    def test_detecta_definiciones_como_secciones(self, registry, tmp_path):
        doc = registry.parse(
            _write(tmp_path, "svc.py", "class UserService:\n    pass\n\ndef login():\n    pass\n")
        )
        assert [s.title for s in doc.sections] == ["UserService", "login"]
        assert doc.metadata["language"] == "py"

    def test_el_codigo_se_marca_como_fuente_de_codigo(self, registry, tmp_path):
        doc = registry.parse(_write(tmp_path, "m.py", "x = 1\n"))
        assert doc.provenance.type is SourceType.CODE


class TestRegistro:
    def test_archivo_inexistente(self, registry, tmp_path):
        with pytest.raises(ParserError, match="No existe"):
            registry.parse(tmp_path / "fantasma.md")

    def test_un_directorio_no_es_un_archivo(self, registry, tmp_path):
        with pytest.raises(ParserError, match="No es un archivo"):
            registry.parse(tmp_path)

    def test_extension_sin_parser_lista_los_formatos(self, registry, tmp_path):
        with pytest.raises(ParserError, match="No hay parser"):
            registry.parse(_write(tmp_path, "x.zip", "contenido"))

    def test_respeta_el_limite_de_tamano(self, registry, tmp_path):
        ruta = _write(tmp_path, "grande.txt", "x" * 2000)
        with pytest.raises(ParserError, match="límite"):
            registry.parse(ruta, max_bytes=1000)

    def test_un_archivo_sin_texto_falla_en_vez_de_indexar_vacio(self, registry, tmp_path):
        """Un documento vacío indexado se cita después como si tuviera
        contenido."""
        with pytest.raises(ParserError, match="no tiene texto indexable"):
            registry.parse(_write(tmp_path, "vacio.txt", "   \n  "))

    def test_elige_el_parser_correcto_por_extension(self, registry, tmp_path):
        assert isinstance(registry.parser_for(tmp_path / "a.md"), MarkdownParser)
        assert isinstance(registry.parser_for(tmp_path / "a.json"), JsonParser)
        assert isinstance(registry.parser_for(tmp_path / "a.csv"), CsvParser)
        assert isinstance(registry.parser_for(tmp_path / "a.txt"), TextParser)
        assert isinstance(registry.parser_for(tmp_path / "a.py"), CodeParser)

    def test_los_formatos_soportados_incluyen_los_opcionales(self, registry):
        soportados = registry.supported_suffixes()
        assert {".md", ".txt", ".json", ".csv", ".py", ".pdf", ".docx", ".xlsx"} <= set(soportados)


class TestDependenciasOpcionales:
    def test_el_error_dice_exactamente_que_instalar(self):
        error = MissingDependencyError("PDF", "pypdf")
        assert "pip install pypdf" in str(error)

    @pytest.mark.parametrize(
        "modulo, formato, paquete",
        [("pypdf", "PDF", "pypdf"), ("docx", "DOCX", "python-docx"), ("openpyxl", "XLSX", "openpyxl")],
    )
    def test_sin_la_libreria_falla_de_forma_accionable(
        self, registry, tmp_path, monkeypatch, modulo, formato, paquete
    ):
        """Nunca devuelve un documento vacío haciendo de cuenta que pudo leer:
        eso indexaría una mentira que después se cita con confianza."""
        import builtins

        real_import = builtins.__import__

        def _sin_modulo(name, *args, **kwargs):
            if name == modulo:
                raise ImportError(f"No module named '{modulo}'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _sin_modulo)

        extension = {"PDF": ".pdf", "DOCX": ".docx", "XLSX": ".xlsx"}[formato]
        ruta = tmp_path / f"archivo{extension}"
        ruta.write_bytes(b"contenido binario")

        with pytest.raises(MissingDependencyError) as exc:
            registry.parse(ruta)
        assert paquete in str(exc.value)

"""Cobertura de los parsers binarios (PDF, DOCX, XLSX) y de los bordes de CSV.

Los fixtures se generan en `tmp_path` con las propias librerías (o a mano, en
el caso del PDF con texto), así que se ejercita el camino real instalado y
también el de la dependencia ausente."""

from __future__ import annotations

import sys

import pytest

from app.knowledge.parsers import (
    CsvParser,
    DocxParser,
    MissingDependencyError,
    ParserError,
    ParserRegistry,
    PdfParser,
    XlsxParser,
)
from app.knowledge.schema import SourceType


# --- helpers -----------------------------------------------------------------


def _pdf_con_texto(ruta, paginas: list[str]) -> None:
    """PDF mínimo válido con una página por texto (vacío = página sin texto)."""
    objetos: list[bytes] = []
    n = len(paginas)
    # 1: catálogo, 2: páginas, 3: fuente, luego (página, contenido) por cada una.
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objetos.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objetos.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objetos.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, texto in enumerate(paginas):
        contenido_id = 5 + 2 * i
        objetos.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {contenido_id} 0 R >>"
            ).encode()
        )
        stream = f"BT /F1 12 Tf 20 100 Td ({texto}) Tj ET".encode() if texto else b""
        objetos.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")

    salida = bytearray(b"%PDF-1.4\n")
    offsets = []
    for numero, cuerpo in enumerate(objetos, start=1):
        offsets.append(len(salida))
        salida += f"{numero} 0 obj\n".encode() + cuerpo + b"\nendobj\n"
    xref = len(salida)
    salida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        salida += f"{off:010d} 00000 n \n".encode()
    salida += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    ruta.write_bytes(bytes(salida))


@pytest.fixture
def registry() -> ParserRegistry:
    return ParserRegistry()


# --- PDF ---------------------------------------------------------------------


class TestPdf:
    def test_extrae_texto_por_pagina_con_secciones(self, registry, tmp_path):
        ruta = tmp_path / "manual.pdf"
        _pdf_con_texto(ruta, ["Hola mundo PDF", "", "Segunda pagina"])

        doc = registry.parse(ruta)

        assert doc.media_type == "application/pdf"
        assert doc.title == "manual"
        assert "Hola mundo PDF" in doc.text and "Segunda pagina" in doc.text
        assert doc.metadata == {"filename": "manual.pdf", "pages": 3, "pages_with_text": 2}
        # La página vacía no genera sección; la numeración respeta la real.
        assert [s.title for s in doc.sections] == ["Página 1", "Página 3"]
        assert doc.sections[0].start == 0
        assert doc.sections[1].start == len("Hola mundo PDF\n\n")
        assert doc.provenance.type is SourceType.DOCUMENT

    def test_pdf_sin_texto_pide_ocr(self, tmp_path):
        from pypdf import PdfWriter

        ruta = tmp_path / "escaneado.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.add_blank_page(width=100, height=100)
        with ruta.open("wb") as fh:
            writer.write(fh)

        with pytest.raises(ParserError, match="OCR") as exc:
            PdfParser().parse(ruta)
        assert "2 páginas" in str(exc.value)

    def test_pdf_corrupto_es_parser_error(self, tmp_path):
        ruta = tmp_path / "roto.pdf"
        ruta.write_bytes(b"esto no es un pdf")
        with pytest.raises(ParserError, match="No se pudo leer el PDF roto.pdf"):
            PdfParser().parse(ruta)

    def test_sin_pypdf(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "pypdf", None)
        ruta = tmp_path / "a.pdf"
        _pdf_con_texto(ruta, ["x"])
        with pytest.raises(MissingDependencyError) as exc:
            PdfParser().parse(ruta)
        assert exc.value.paquete == "pypdf" and exc.value.formato == "PDF"


# --- DOCX --------------------------------------------------------------------


class TestDocx:
    def _crear(self, ruta):
        import docx

        documento = docx.Document()
        documento.add_heading("Arquitectura", level=1)
        documento.add_paragraph("Usamos SQLite para todo.")
        documento.add_paragraph("   ")  # vacío: se ignora
        documento.add_heading("Detalles", level=2)
        documento.add_paragraph("Sin estilo de título", style="Title")
        tabla = documento.add_table(rows=2, cols=2)
        tabla.cell(0, 0).text = "Clave"
        tabla.cell(0, 1).text = "Valor"
        # Segunda fila vacía: no debe producir línea.
        documento.save(str(ruta))

    def test_encabezados_parrafos_y_tablas(self, registry, tmp_path):
        ruta = tmp_path / "notas.docx"
        self._crear(ruta)

        doc = registry.parse(ruta)

        assert doc.media_type.endswith("wordprocessingml.document")
        lineas = doc.text.split("\n")
        assert lineas == [
            "Arquitectura",
            "Usamos SQLite para todo.",
            "Detalles",
            "Sin estilo de título",
            "Clave · Valor",
        ]
        assert [(s.title, s.level) for s in doc.sections] == [("Arquitectura", 1), ("Detalles", 2)]
        assert doc.sections[1].start == len("Arquitectura\nUsamos SQLite para todo.\n")
        assert doc.metadata["tables"] == 1
        assert doc.metadata["paragraphs"] == 5

    def test_heading_sin_numero_es_nivel_1_y_estilo_ausente(self, tmp_path, monkeypatch):
        import docx

        class _Estilo:
            def __init__(self, name):
                self.name = name

        class _Parrafo:
            def __init__(self, text, style):
                self.text = text
                self.style = style

        class _Doc:
            paragraphs = [
                _Parrafo("Titulo raro", _Estilo("Heading")),
                _Parrafo("sin estilo", None),
                _Parrafo("estilo sin nombre", _Estilo(None)),
            ]
            tables = []

        monkeypatch.setattr(docx, "Document", lambda _ruta: _Doc())
        ruta = tmp_path / "x.docx"
        ruta.write_bytes(b"irrelevante")

        doc = DocxParser().parse(ruta)
        assert [(s.title, s.level) for s in doc.sections] == [("Titulo raro", 1)]
        assert doc.text == "Titulo raro\nsin estilo\nestilo sin nombre"

    def test_docx_corrupto(self, tmp_path):
        ruta = tmp_path / "roto.docx"
        ruta.write_bytes(b"no es un zip")
        with pytest.raises(ParserError, match="No se pudo leer el DOCX roto.docx"):
            DocxParser().parse(ruta)

    def test_sin_python_docx(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "docx", None)
        ruta = tmp_path / "a.docx"
        ruta.write_bytes(b"x")
        with pytest.raises(MissingDependencyError, match="python-docx"):
            DocxParser().parse(ruta)


# --- XLSX --------------------------------------------------------------------


class TestXlsx:
    def test_hojas_como_secciones(self, registry, tmp_path):
        from openpyxl import Workbook

        libro = Workbook()
        hoja = libro.active
        hoja.title = "Equipo"
        hoja.append(["Nombre", "Rol", None])
        hoja.append([None, None, None])  # fila vacía: se salta
        hoja.append(["Ana", "Backend", "extra sin encabezado"])
        hoja.append(["Luis", None, None])
        hoja.append([None, "", "   "])  # todo vacío
        vacia = libro.create_sheet("SoloEncabezado")
        vacia.append(["A", "B"])
        otra = libro.create_sheet("Numeros")
        otra.append(["x", "y"])
        otra.append([1, 2.5])
        ruta = tmp_path / "datos.xlsx"
        libro.save(str(ruta))

        doc = registry.parse(ruta)

        assert doc.metadata == {"filename": "datos.xlsx", "sheets": ["Equipo", "Numeros"]}
        assert doc.sections[0].body == "Nombre: Ana · Rol: Backend\nNombre: Luis"
        assert doc.sections[1].body == "x: 1 · y: 2.5"
        assert doc.sections[1].start == len(doc.sections[0].body) + 2
        assert doc.text == "Nombre: Ana · Rol: Backend\nNombre: Luis\n\nx: 1 · y: 2.5"

    def test_fila_con_datos_pero_sin_pares(self, tmp_path):
        from openpyxl import Workbook

        libro = Workbook()
        hoja = libro.active
        hoja.append(["A", None])
        hoja.append([None, "huérfano"])  # tiene valor pero sin encabezado
        ruta = tmp_path / "h.xlsx"
        libro.save(str(ruta))
        doc = XlsxParser().parse(ruta)
        assert doc.sections == ()
        assert doc.text == ""

    def test_limite_de_filas_por_hoja(self, tmp_path, monkeypatch):
        from openpyxl import Workbook

        monkeypatch.setattr(XlsxParser, "MAX_ROWS_PER_SHEET", 3)
        libro = Workbook()
        hoja = libro.active
        hoja.append(["n"])
        for i in range(10):
            hoja.append([f"fila{i}"])
        ruta = tmp_path / "grande.xlsx"
        libro.save(str(ruta))

        doc = XlsxParser().parse(ruta)
        assert doc.text == "n: fila0\nn: fila1"

    def test_xlsx_corrupto(self, tmp_path):
        ruta = tmp_path / "roto.xlsx"
        ruta.write_bytes(b"no es un zip")
        with pytest.raises(ParserError, match="No se pudo leer el XLSX roto.xlsx"):
            XlsxParser().parse(ruta)

    def test_sin_openpyxl(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "openpyxl", None)
        ruta = tmp_path / "a.xlsx"
        ruta.write_bytes(b"x")
        with pytest.raises(MissingDependencyError, match="openpyxl"):
            XlsxParser().parse(ruta)


# --- CSV -------------------------------------------------------------------------


class TestCsvBordes:
    def test_trunca_y_omite_filas_vacias(self, tmp_path, monkeypatch):
        monkeypatch.setattr(CsvParser, "MAX_ROWS", 2)
        ruta = tmp_path / "t.tsv"
        ruta.write_text("a\tb\n\t\n1\t2\n3\t4\n", encoding="utf-8")

        doc = CsvParser().parse(ruta)

        # La fila vacía cuenta para el límite pero no produce texto.
        assert doc.text == "a: 1 · b: 2"
        assert doc.metadata["truncated"] is True
        assert doc.metadata["rows"] == 1
        assert doc.metadata["columns"] == ["a", "b"]

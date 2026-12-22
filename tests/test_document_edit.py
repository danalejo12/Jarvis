from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools.document_edit import EditDocumentTool, ReadDocumentTool
from app.tools.documents import GenerarDocumentoTool


@pytest.fixture
def policy(tmp_path):
    return FileAccessPolicy((tmp_path,))


async def test_word_replacement_preserves_styles_tables_and_original(tmp_path, policy):
    source = tmp_path / "contract.docx"
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("Cliente: ").bold = True
    paragraph.add_run("Ana ").italic = True
    paragraph.add_run("López")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "Ana López"
    document.save(source)
    original = source.read_bytes()
    result = await EditDocumentTool(policy).execute(ruta=str(source),
        reemplazos=[{"buscar": "Ana López", "reemplazar": "María Pérez"}], parrafos=["Aprobado"])
    assert result.success, result.error
    assert result.output["cambios"] == 3
    assert source.read_bytes() == original
    edited = Document(result.output["ruta"])
    assert edited.paragraphs[0].text == "Cliente: María Pérez"
    assert edited.paragraphs[0].runs[0].bold
    assert edited.paragraphs[0].runs[1].italic
    assert edited.tables[0].cell(0, 0).text == "María Pérez"
    assert edited.paragraphs[-1].text == "Aprobado"


async def test_failed_replacement_does_not_write(tmp_path, policy):
    source, destination = tmp_path / "input.docx", tmp_path / "output.docx"
    document = Document()
    document.add_paragraph("Keep")
    document.save(source)
    result = await EditDocumentTool(policy).execute(ruta=str(source), destino=str(destination),
        reemplazos=[{"buscar": "Missing", "reemplazar": "New"}])
    assert not result.success
    assert not destination.exists()
    assert Document(source).paragraphs[0].text == "Keep"


async def test_excel_preserves_formulas_formatting_and_other_sheets(tmp_path, policy):
    source = tmp_path / "budget.xlsx"
    workbook = Workbook()
    workbook.active.title = "Presupuesto"
    workbook.active["A1"] = 10
    workbook.active["B1"] = "=A1*2"
    workbook.active["A1"].number_format = "0.00"
    workbook.create_sheet("Resumen")["A1"] = "Keep"
    workbook.save(source)
    result = await EditDocumentTool(policy).execute(ruta=str(source), hoja="Presupuesto", celdas={"A1": 25}, filas=[[5, "=A2*2"]])
    assert result.success, result.error
    edited = load_workbook(result.output["ruta"])
    assert edited["Presupuesto"]["A1"].value == 25
    assert edited["Presupuesto"]["B1"].value == "=A1*2"
    assert edited["Presupuesto"]["A1"].number_format == "0.00"
    assert edited["Resumen"]["A1"].value == "Keep"
    assert load_workbook(source)["Presupuesto"]["A1"].value == 10


@pytest.mark.parametrize("cells", [{"XFE1": 1}, {"A1048577": 1}, {"../A1": 1}, {"A1": [1, 2]}])
async def test_invalid_excel_edits_do_not_write(tmp_path, policy, cells):
    source, destination = tmp_path / "input.xlsx", tmp_path / "output.xlsx"
    Workbook().save(source)
    result = await EditDocumentTool(policy).execute(ruta=str(source), destino=str(destination), celdas=cells)
    assert not result.success
    assert not destination.exists()


async def test_hash_mismatch_prevents_overwrite(tmp_path, policy):
    source = tmp_path / "input.docx"
    document = Document()
    document.add_paragraph("Current")
    document.save(source)
    original = source.read_bytes()
    result = await EditDocumentTool(policy).execute(ruta=str(source), destino=str(source),
                                                    sha256_esperado="stale", parrafos=["New"])
    assert not result.success and source.read_bytes() == original
    assert EditDocumentTool(policy).risk_for({"destino": str(source)}) == RiskLevel.HIGH


async def test_document_read_returns_real_content_and_hash(tmp_path, policy):
    source = tmp_path / "input.docx"
    document = Document()
    document.add_heading("Informe", 1)
    document.add_paragraph("Contenido verificado")
    document.save(source)
    result = await ReadDocumentTool(policy).execute(ruta=str(source))
    assert result.success
    assert "Contenido verificado" in result.output["texto"]
    assert result.output["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()


async def test_document_generator_checks_final_extension_and_creates_parents(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    final = tmp_path / "report.pdf"
    final.write_bytes(b"existing")
    assert tool.risk_for({"ruta": str(tmp_path / "report.txt"), "tipo": "pdf"}) == RiskLevel.HIGH
    result = await tool.execute(ruta=str(tmp_path / "nested" / "report.txt"), tipo="docx", contenido="New")
    assert result.success
    assert (tmp_path / "nested" / "report.docx").is_file()

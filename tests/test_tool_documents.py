from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools import documents as documents_module
from app.tools.documents import (
    POLLINATIONS_BASE_URL,
    GenerarDocumentoTool,
    GenerarImagenTool,
    _descargar,
    _html_escape,
    _latin1,
    _slug,
)


@pytest.fixture
def policy(tmp_path):
    return FileAccessPolicy((Path.cwd(), tmp_path))


# --- helpers de bajo nivel --------------------------------------------------


def test_latin1_preserva_espanol_y_reemplaza_fuera():
    assert _latin1("áéíóú ñ ¿¡ é") == "áéíóú ñ ¿¡ é"
    assert _latin1("hola 😀") == "hola ?"


def test_html_escape():
    assert _html_escape("<b>&") == "&lt;b&gt;&amp;"


def test_slug_normaliza_y_no_vacio():
    assert _slug("Dos Palabras!") == "dos_palabras"
    assert _slug("!!!") == "imagen"


def test_escribir_pdf_genera_archivo_valido(tmp_path):
    ruta = tmp_path / "doc.pdf"
    documents_module._escribir_pdf(ruta, "Título", "Párrafo uno\nPárrafo dos")
    assert ruta.exists() and ruta.stat().st_size > 0
    assert ruta.read_bytes().startswith(b"%PDF")


def test_escribir_pdf_fallback_sin_arial(tmp_path, monkeypatch):
    monkeypatch.setattr(documents_module, "_FONT_DIR", tmp_path / "fonts_inexistentes")
    ruta = tmp_path / "fallback.pdf"
    documents_module._escribir_pdf(ruta, "Titulo", "Parrafo uno")
    assert ruta.exists() and ruta.stat().st_size > 0


def test_escribir_word_con_titulos(tmp_path):
    ruta = tmp_path / "doc.docx"
    documents_module._escribir_word(ruta, "# Titulo\n## Subtitulo\nCuerpo")
    doc = Document(ruta)
    estilos = [p.style.name for p in doc.paragraphs]
    assert estilos[0] == "Heading 1"
    assert estilos[1] == "Heading 2"
    assert doc.paragraphs[1].text == "Subtitulo"
    assert doc.paragraphs[2].text == "Cuerpo"


def test_escribir_excel_con_encabezado_bold(tmp_path):
    ruta = tmp_path / "datos.xlsx"
    documents_module._escribir_excel(ruta, [["Nombre", "Edad"], ["Ana", 30], [None, ""]])
    wb = load_workbook(ruta)
    ws = wb.active
    assert ws["A1"].value == "Nombre"
    assert ws["A2"].value == "Ana"
    assert ws["B2"].value == "30"
    assert ws.max_row == 3
    assert ws["A1"].font.bold is True
    assert ws["A2"].font.bold is not True


def test_escribir_excel_vacio(tmp_path):
    ruta = tmp_path / "vacio.xlsx"
    documents_module._escribir_excel(ruta, [])
    assert load_workbook(ruta).active.max_row == 1


def test_escribir_html_con_titulos_y_escape(tmp_path):
    ruta = tmp_path / "pagina.html"
    documents_module._escribir_html(ruta, "Mi página", "# H1\n## H2\n<a> & texto\n\nfin")
    html = ruta.read_text(encoding="utf-8")
    assert "<title>Mi página</title>" in html
    assert "<h1>H1</h1>" in html
    assert "<h2>H2</h2>" in html
    assert "&lt;a&gt; &amp; texto" in html
    assert "<p>&nbsp;</p>" in html
    assert html.startswith("<!doctype html>")


# --- GenerarDocumentoTool ---------------------------------------------------


def test_generar_documento_risk_for(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    assert tool.risk_for({"tipo": "pdf", "ruta": str(tmp_path / "nuevo.pdf")}) == RiskLevel.MEDIUM
    (tmp_path / "existente.pdf").write_bytes(b"%PDF")
    assert tool.risk_for({"tipo": "pdf", "ruta": str(tmp_path / "existente.pdf")}) == RiskLevel.HIGH
    assert tool.risk_for({"tipo": "pdf", "ruta": "C:/Windows/System32/x.pdf"}) == RiskLevel.HIGH


def test_generar_documento_confirmation_details(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    detalle = tool.confirmation_details({"tipo": "pdf", "ruta": str(tmp_path / "nuevo.pdf")})
    assert "Formato: pdf" in detalle and "CREAR" in detalle
    (tmp_path / "nuevo.pdf").touch()
    assert "SOBRESCRIBIR" in tool.confirmation_details({"tipo": "pdf", "ruta": str(tmp_path / "nuevo.pdf")})
    assert "RUTA NO AUTORIZADA" in tool.confirmation_details({"tipo": "pdf", "ruta": "C:/Windows/System32/x.pdf"})


async def test_generar_pdf_exitoso(tmp_path, policy):
    (tmp_path / "informes").mkdir()
    tool = GenerarDocumentoTool(policy, tmp_path)
    result = await tool.execute(
        tipo="pdf", ruta=str(tmp_path / "informes" / "reporte_extra.txt"),
        titulo="Resumen", contenido="Hola mundo",
    )
    assert result.success is True
    ruta = tmp_path / "informes" / "reporte_extra.pdf"
    assert ruta.exists()
    assert str(ruta) in result.output


async def test_generar_pdf_sin_titulo(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    result = await tool.execute(tipo="pdf", ruta=str(tmp_path / "solo_cuerpo.pdf"), contenido="Texto sin título")
    assert result.success is True
    assert (tmp_path / "solo_cuerpo.pdf").exists()


async def test_generar_docx_usa_contenido(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    result = await tool.execute(tipo="docx", ruta=str(tmp_path / "x.docx"), contenido="# Titulo\nTexto")
    assert result.success is True
    assert Document(tmp_path / "x.docx").paragraphs[0].style.name == "Heading 1"


async def test_generar_excel_exitoso(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    result = await tool.execute(tipo="xlsx", ruta=str(tmp_path / "planilla.xlsx"), filas=[["a", "b"], [1, 2]])
    assert result.success is True
    ws = load_workbook(tmp_path / "planilla.xlsx").active
    assert ws["B2"].value == "2"


async def test_generar_html_exitoso(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    result = await tool.execute(tipo="html", ruta=str(tmp_path / "pag.html"), titulo="T", contenido="# Bienvenido")
    assert result.success is True
    assert "<h1>Bienvenido</h1>" in (tmp_path / "pag.html").read_text("utf-8")


async def test_generar_documento_errores(tmp_path, policy):
    tool = GenerarDocumentoTool(policy, tmp_path)
    ruta = tmp_path / "x"
    assert "no soportado" in (await tool.execute(tipo="ppt", ruta=str(ruta), contenido="c")).error
    assert "hay que pasar 'filas'" in (await tool.execute(tipo="xlsx", ruta=str(ruta))).error
    assert "hay que pasar 'contenido'" in (await tool.execute(tipo="pdf", ruta=str(ruta), contenido="   ")).error


async def test_generar_documento_ruta_no_autorizada(policy):
    tool = GenerarDocumentoTool(policy, policy.allowed_roots[0])
    result = await tool.execute(tipo="pdf", ruta="C:/Windows/System32/foo.pdf", contenido="x")
    assert result.success is False and result.error


async def test_generar_documento_fallo_de_escritura(tmp_path, policy, monkeypatch):
    def romper(ruta, titulo, texto):  # noqa: ARG001 — firma del helper
        raise OSError("disco lleno")

    monkeypatch.setattr(documents_module, "_escribir_pdf", romper)
    tool = GenerarDocumentoTool(policy, tmp_path)
    result = await tool.execute(tipo="pdf", ruta=str(tmp_path / "x.pdf"), contenido="c")
    assert result.success is False
    assert "disco lleno" in result.error


# --- GenerarImagenTool ------------------------------------------------------


def _png_bytes():
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def test_generar_imagen_risk_for(tmp_path, policy):
    tool = GenerarImagenTool(policy, tmp_path)
    assert tool.risk_for({"prompt": "p"}) == RiskLevel.MEDIUM
    assert tool.risk_for({"prompt": "p", "ruta": str(tmp_path / "img.png")}) == RiskLevel.MEDIUM
    (tmp_path / "img.png").write_bytes(_png_bytes())
    assert tool.risk_for({"prompt": "p", "ruta": str(tmp_path / "img.png")}) == RiskLevel.HIGH
    assert tool.risk_for({"prompt": "p", "ruta": "C:/Windows/System32/x.png"}) == RiskLevel.HIGH


def test_generar_imagen_confirmation_details(policy):
    tool = GenerarImagenTool(policy, Path())
    detalle = tool.confirmation_details({"prompt": "un gato"})
    assert "Prompt: un gato" in detalle
    assert "imagenes/un_gato.png" in detalle


async def test_generar_imagen_exitosa(tmp_path, policy, monkeypatch):
    monkeypatch.setattr(documents_module, "_descargar", lambda url: _png_bytes())
    tool = GenerarImagenTool(policy, tmp_path)
    result = await tool.execute(prompt="Un gato al atardecer!")
    assert result.success is True
    assert (tmp_path / "imagenes" / "un_gato_al_atardecer.png").exists()
    assert "bytes" in result.output


async def test_generar_imagen_ruta_y_tamano(tmp_path, policy, monkeypatch):
    urls = []
    monkeypatch.setattr(documents_module, "_descargar", lambda url: urls.append(url) or _png_bytes())
    tool = GenerarImagenTool(policy, tmp_path, base_url="http://base/prompt/")
    result = await tool.execute(prompt="vacaciones", ruta=str(tmp_path / "foto.txt"), ancho=-3, alto=0)
    assert result.success is True
    assert (tmp_path / "foto.png").exists()
    assert urls[0] == "http://base/prompt/vacaciones?width=1&height=512&nologo=true"


async def test_generar_imagen_prompt_vacio(policy):
    tool = GenerarImagenTool(policy, Path())
    result = await tool.execute(prompt="   ")
    assert result.success is False
    assert "prompt" in result.error


async def test_generar_imagen_fallo_descarga(tmp_path, policy, monkeypatch):
    def falla(url):
        raise urllib.request.URLError("red caida")

    monkeypatch.setattr(documents_module, "_descargar", falla)
    tool = GenerarImagenTool(policy, tmp_path)
    result = await tool.execute(prompt="algo")
    assert result.success is False
    assert "descargando" in result.error


async def test_generar_imagen_ruta_no_autorizada(policy):
    tool = GenerarImagenTool(policy, policy.allowed_roots[0])
    result = await tool.execute(prompt="algo", ruta="C:/Windows/System32/x.png")
    assert result.success is False and result.error


async def test_generar_imagen_fallo_guardado(tmp_path, policy, monkeypatch):
    monkeypatch.setattr(documents_module, "_descargar", lambda url: _png_bytes())

    class DiscoRoto(OSError):
        pass

    class RutaRota(Path):
        def write_bytes(self, *args, **kwargs):
            raise DiscoRoto("sin espacio")

    destino = RutaRota(tmp_path / "imagenes" / "x.png")
    tool = GenerarImagenTool(policy, tmp_path)
    monkeypatch.setattr(tool._policy, "resolve", lambda ruta: destino)
    result = await tool.execute(prompt="algo")
    assert result.success is False
    assert "guardar" in result.error


def test_descargar_con_urlopen(monkeypatch):
    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"datos"

    class FakeUrlopen:
        def __init__(self):
            self.url = None

        def __call__(self, url, timeout=60):
            self.url = url
            return Respuesta()

    fake = FakeUrlopen()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert _descargar("http://x") == b"datos"
    assert fake.url == "http://x"
    assert POLLINATIONS_BASE_URL  # el default está definido
from __future__ import annotations

from app.tools.files import ListDirectoryTool, ReadFileTool, WriteFileTool


async def test_write_then_read_file_round_trip(tmp_path):
    ruta = tmp_path / "notas" / "saludo.txt"

    write_result = await WriteFileTool().execute(ruta=str(ruta), contenido="Hola JARVIS")
    assert write_result.success is True
    assert ruta.read_text(encoding="utf-8") == "Hola JARVIS"

    read_result = await ReadFileTool().execute(ruta=str(ruta))
    assert read_result.success is True
    assert read_result.output == "Hola JARVIS"


async def test_write_overwrites_existing_file(tmp_path):
    ruta = tmp_path / "archivo.txt"
    ruta.write_text("viejo", encoding="utf-8")

    result = await WriteFileTool().execute(ruta=str(ruta), contenido="nuevo")

    assert result.success is True
    assert ruta.read_text(encoding="utf-8") == "nuevo"


async def test_read_reports_missing_file(tmp_path):
    result = await ReadFileTool().execute(ruta=str(tmp_path / "no-existe.txt"))

    assert result.success is False
    assert "no existe" in result.error.lower()


async def test_read_reports_directory_instead_of_file(tmp_path):
    result = await ReadFileTool().execute(ruta=str(tmp_path))

    assert result.success is False


async def test_list_directory_returns_sorted_entries(tmp_path):
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "subcarpeta").mkdir()

    result = await ListDirectoryTool().execute(ruta=str(tmp_path))

    assert result.success is True
    assert result.output == "a.txt\nb.txt\nsubcarpeta/"


async def test_list_directory_reports_when_not_a_directory(tmp_path):
    archivo = tmp_path / "archivo.txt"
    archivo.write_text("x", encoding="utf-8")

    result = await ListDirectoryTool().execute(ruta=str(archivo))

    assert result.success is False


async def test_list_directory_reports_empty_folder(tmp_path):
    vacia = tmp_path / "vacia"
    vacia.mkdir()

    result = await ListDirectoryTool().execute(ruta=str(vacia))

    assert result.success is True
    assert result.output == "(carpeta vacía)"

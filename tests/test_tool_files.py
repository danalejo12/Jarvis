from __future__ import annotations

from pathlib import Path

from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools import files as files_module
from app.tools.files import (
    CreateDirectoryTool,
    DeleteDirectoryTool,
    FindFolderTool,
    ListDirectoryTool,
    MoveFileTool,
    ReadFileTool,
    WriteFileTool,
)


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


async def test_create_directory_creates_nested_folders(tmp_path):
    ruta = tmp_path / "proyecto" / "src" / "app"

    result = await CreateDirectoryTool().execute(ruta=str(ruta))

    assert result.success is True
    assert ruta.is_dir()


async def test_create_directory_is_idempotent(tmp_path):
    ruta = tmp_path / "existente"
    ruta.mkdir()

    result = await CreateDirectoryTool().execute(ruta=str(ruta))

    assert result.success is True


async def test_create_directory_rejects_existing_file(tmp_path):
    ruta = tmp_path / "archivo.txt"
    ruta.write_text("x", encoding="utf-8")

    result = await CreateDirectoryTool().execute(ruta=str(ruta))

    assert result.success is False


async def test_delete_directory_requires_confirmar(tmp_path):
    carpeta = tmp_path / "borrame"
    carpeta.mkdir()

    result = await DeleteDirectoryTool().execute(ruta=str(carpeta), confirmar=False)

    assert result.success is False
    assert "confirmar=true" in result.error
    assert carpeta.exists()


async def test_delete_directory_removes_folder_and_contents(tmp_path):
    carpeta = tmp_path / "borrame"
    (carpeta / "sub").mkdir(parents=True)
    (carpeta / "archivo.txt").write_text("x", encoding="utf-8")

    result = await DeleteDirectoryTool().execute(ruta=str(carpeta), confirmar=True)

    assert result.success is True
    assert not carpeta.exists()


async def test_delete_directory_rejects_files(tmp_path):
    archivo = tmp_path / "archivo.txt"
    archivo.write_text("x", encoding="utf-8")

    result = await DeleteDirectoryTool().execute(ruta=str(archivo), confirmar=True)

    assert result.success is False


async def test_delete_directory_refuses_to_remove_allowed_root(tmp_path):
    policy = FileAccessPolicy((tmp_path,))

    result = await DeleteDirectoryTool(policy).execute(ruta=str(tmp_path), confirmar=True)

    assert result.success is False
    assert tmp_path.exists()


async def test_move_file_renames_within_same_folder(tmp_path):
    origen = tmp_path / "viejo.txt"
    origen.write_text("contenido", encoding="utf-8")

    result = await MoveFileTool().execute(origen=str(origen), destino=str(tmp_path / "nuevo.txt"))

    assert result.success is True
    assert not origen.exists()
    assert (tmp_path / "nuevo.txt").read_text(encoding="utf-8") == "contenido"


async def test_move_file_into_existing_directory_keeps_name(tmp_path):
    origen = tmp_path / "archivo.txt"
    origen.write_text("x", encoding="utf-8")
    destino_dir = tmp_path / "carpeta"
    destino_dir.mkdir()

    result = await MoveFileTool().execute(origen=str(origen), destino=str(destino_dir))

    assert result.success is True
    assert (destino_dir / "archivo.txt").exists()


async def test_move_file_reports_missing_origin(tmp_path):
    result = await MoveFileTool().execute(
        origen=str(tmp_path / "no-existe.txt"), destino=str(tmp_path / "destino.txt")
    )

    assert result.success is False


async def test_move_file_risk_is_high_when_destination_exists(tmp_path):
    origen = tmp_path / "a.txt"
    origen.write_text("a", encoding="utf-8")
    destino = tmp_path / "b.txt"
    destino.write_text("b", encoding="utf-8")

    risk = MoveFileTool().risk_for({"origen": str(origen), "destino": str(destino)})

    assert risk == RiskLevel.HIGH


async def test_move_file_refuses_to_move_allowed_root(tmp_path):
    policy = FileAccessPolicy((tmp_path,))

    result = await MoveFileTool(policy).execute(origen=str(tmp_path), destino=str(tmp_path / "renombrada"))

    assert result.success is False
    assert tmp_path.exists()


async def test_find_folder_matches_by_case_insensitive_substring(tmp_path):
    (tmp_path / "proyectos" / "Jarvis-Assistant").mkdir(parents=True)
    policy = FileAccessPolicy((tmp_path,))

    result = await FindFolderTool(policy).execute(nombre="jarvis")

    assert result.success is True
    assert str(tmp_path / "proyectos" / "Jarvis-Assistant") in result.output


async def test_find_folder_reports_no_matches_honestly(tmp_path):
    policy = FileAccessPolicy((tmp_path,))

    result = await FindFolderTool(policy).execute(nombre="no-existe-esta-carpeta")

    assert result.success is True
    assert "no se encontró" in result.output.lower()


async def test_find_folder_requires_a_name(tmp_path):
    result = await FindFolderTool(FileAccessPolicy((tmp_path,))).execute(nombre="  ")

    assert result.success is False


async def test_find_folder_never_descends_into_a_sensitive_branch(tmp_path):
    # La carpeta "jarvis" está DENTRO de "AppData" — nunca debería aparecer,
    # ni siquiera con FULL_DISK_ACCESS, porque la poda ni siquiera baja ahí.
    (tmp_path / "AppData" / "jarvis").mkdir(parents=True)
    (tmp_path / "Documentos" / "jarvis").mkdir(parents=True)
    policy = FileAccessPolicy((tmp_path,))

    result = await FindFolderTool(policy).execute(nombre="jarvis")

    assert result.success is True
    assert str(tmp_path / "AppData" / "jarvis") not in result.output
    assert str(tmp_path / "Documentos" / "jarvis") in result.output


async def test_find_folder_caps_the_number_of_results(tmp_path):
    for i in range(5):
        (tmp_path / f"jarvis-{i}").mkdir()
    policy = FileAccessPolicy((tmp_path,))
    tool = FindFolderTool(policy)
    tool._MAX_RESULTS = 2

    result = await tool.execute(nombre="jarvis")

    assert result.success is True
    assert len(result.output.splitlines()) == 2


async def test_find_folder_searches_home_directory_first(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "jarvis").mkdir(parents=True)
    (tmp_path / "otra-raiz" / "jarvis-tardio").mkdir(parents=True)
    monkeypatch.setattr(files_module.Path, "home", classmethod(lambda cls: home))
    policy = FileAccessPolicy((tmp_path,))
    tool = FindFolderTool(policy)
    tool._MAX_RESULTS = 1

    result = await tool.execute(nombre="jarvis")

    assert result.output.strip() == str(home / "jarvis")

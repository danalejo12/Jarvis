"""Ramas restantes de app/tools/files.py — todo dentro de tmp_path."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools import files as files_mod
from app.tools.files import (
    CreateDirectoryTool,
    DeleteDirectoryTool,
    DeleteFileTool,
    FindFolderTool,
    ListDirectoryTool,
    MoveFileTool,
    ReadFileTool,
    WriteFileTool,
    _is_relative_to,
)


@pytest.fixture
def root(tmp_path) -> Path:
    r = tmp_path / "root"
    r.mkdir()
    return r.resolve()


@pytest.fixture
def policy(root) -> FileAccessPolicy:
    return FileAccessPolicy((root,))


@pytest.fixture
def afuera(tmp_path) -> str:
    return str(tmp_path / "afuera.txt")


def _oserror(*args, **kwargs):
    raise OSError("disco lleno")


# ------------------------------------------------------------------- leer


async def test_read_confirmacion_y_errores(policy, root, afuera):
    tool = ReadFileTool(policy)
    assert tool.confirmation_details({"ruta": "x.txt"}) == "Archivo: x.txt\nOperacion: LEER"
    assert (await tool.execute(ruta=afuera)).success is False
    (root / "bin.dat").write_bytes(b"\xff\xfe\xfa")
    r = await tool.execute(ruta=str(root / "bin.dat"))
    assert "no es un archivo de texto legible" in r.error
    (root / "secreto.txt").write_text("token sk_" + "a" * 24, encoding="utf-8")
    r = await tool.execute(ruta=str(root / "secreto.txt"))
    assert r.success is False and "sensible" in r.error


# ---------------------------------------------------------------- escribir


def test_write_riesgo_y_confirmacion(policy, root, afuera):
    tool = WriteFileTool(policy)
    (root / "existe.txt").write_text("x", encoding="utf-8")
    assert tool.risk_for({"ruta": str(root / "existe.txt")}) is RiskLevel.HIGH
    assert tool.risk_for({"ruta": str(root / "nuevo.txt")}) is RiskLevel.MEDIUM
    assert tool.risk_for({"ruta": afuera}) is RiskLevel.HIGH
    assert tool.risk_for({}) is RiskLevel.HIGH
    assert "Operacion: SOBRESCRIBIR" in tool.confirmation_details({"ruta": str(root / "existe.txt"), "contenido": "abc"})
    nuevo = tool.confirmation_details({"ruta": str(root / "nuevo.txt"), "contenido": "abc"})
    assert "Operacion: CREAR" in nuevo and "Tamano: 3 caracteres" in nuevo
    assert tool.confirmation_details({"ruta": afuera}) == (
        f"Archivo: {afuera}\nOperacion: RUTA NO AUTORIZADA\nTamano: 0 caracteres"
    )


async def test_write_rechazos_y_oserror(policy, root, afuera, monkeypatch):
    tool = WriteFileTool(policy)
    assert (await tool.execute(ruta=afuera, contenido="x")).success is False
    monkeypatch.setattr(WriteFileTool, "_write", staticmethod(_oserror))
    r = await tool.execute(ruta=str(root / "a.txt"), contenido="x")
    assert (r.success, r.error) == (False, "disco lleno")
    assert not (root / "a.txt").exists()


# ------------------------------------------------------------ borrar archivo


async def test_delete_file_todas_las_ramas(policy, root, afuera, monkeypatch):
    tool = DeleteFileTool(policy)
    assert tool.confirmation_details({"ruta": afuera}).startswith(f"Archivo: {afuera}\n")
    assert tool.confirmation_details({}) == "Archivo: RUTA NO AUTORIZADA\nOperacion: ELIMINAR PERMANENTEMENTE"
    f = root / "a.txt"
    f.write_text("x", encoding="utf-8")
    assert f"Archivo: {f}" in tool.confirmation_details({"ruta": str(f)})

    assert "confirmar=true" in (await tool.execute(ruta=str(f))).error
    assert (await tool.execute(ruta=afuera, confirmar=True)).success is False
    assert "No existe" in (await tool.execute(ruta=str(root / "no.txt"), confirmar=True)).error
    (root / "dir").mkdir()
    assert "es una carpeta" in (await tool.execute(ruta=str(root / "dir"), confirmar=True)).error

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", _oserror)
        r = await tool.execute(ruta=str(f), confirmar=True)
        assert r.error == "disco lleno" and f.exists()

    r = await tool.execute(ruta=str(f), confirmar=True)
    assert r.success is True and not f.exists()


# ------------------------------------------------------------- crear carpeta


async def test_create_directory_ramas(policy, root, afuera, monkeypatch):
    tool = CreateDirectoryTool(policy)
    assert tool.confirmation_details({"ruta": str(root / "d")}) == f"Carpeta: {root / 'd'}\nOperacion: CREAR"
    assert tool.confirmation_details({}) == "Carpeta: RUTA NO AUTORIZADA\nOperacion: CREAR"
    assert (await tool.execute(ruta=afuera)).success is False
    (root / "f.txt").write_text("x", encoding="utf-8")
    assert "no es una carpeta" in (await tool.execute(ruta=str(root / "f.txt"))).error
    monkeypatch.setattr(Path, "mkdir", _oserror)
    r = await tool.execute(ruta=str(root / "nueva"))
    assert r.error == "disco lleno"


# ------------------------------------------------------------ borrar carpeta


async def test_delete_directory_ramas(policy, root, afuera, monkeypatch):
    tool = DeleteDirectoryTool(policy)
    assert tool.confirmation_details({"ruta": str(root / "d")}).startswith(f"Carpeta: {root / 'd'}\n")
    assert tool.confirmation_details({}).startswith("Carpeta: RUTA NO AUTORIZADA\n")
    assert (await tool.execute(ruta=afuera, confirmar=True)).success is False
    assert "No existe la carpeta" in (await tool.execute(ruta=str(root / "no"), confirmar=True)).error
    (root / "d").mkdir()
    monkeypatch.setattr(files_mod.shutil, "rmtree", _oserror)
    r = await tool.execute(ruta=str(root / "d"), confirmar=True)
    assert r.error == "disco lleno" and (root / "d").exists()


# -------------------------------------------------------------------- mover


def test_move_riesgo_y_confirmacion(policy, root, afuera):
    tool = MoveFileTool(policy)
    (root / "a.txt").write_text("x", encoding="utf-8")
    (root / "dest").mkdir()
    (root / "dest" / "a.txt").write_text("y", encoding="utf-8")
    params_pisa = {"origen": str(root / "a.txt"), "destino": str(root / "dest")}
    params_ok = {"origen": str(root / "a.txt"), "destino": str(root / "b.txt")}
    assert tool.risk_for(params_pisa) is RiskLevel.HIGH
    assert tool.risk_for(params_ok) is RiskLevel.MEDIUM
    assert tool.risk_for({"origen": afuera, "destino": "x"}) is RiskLevel.HIGH
    assert "SOBRESCRIBIR DESTINO" in tool.confirmation_details(params_pisa)
    assert "Operacion: MOVER" in tool.confirmation_details(params_ok)
    assert tool.confirmation_details({"origen": afuera}) == (
        f"Origen: {afuera}\nDestino: \nOperacion: RUTA NO AUTORIZADA"
    )


async def test_move_rechazos_y_oserror(policy, root, afuera, monkeypatch):
    tool = MoveFileTool(policy)
    assert (await tool.execute(origen=afuera, destino=str(root / "x"))).success is False
    (root / "a.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(files_mod.shutil, "move", _oserror)
    r = await tool.execute(origen=str(root / "a.txt"), destino=str(root / "b.txt"))
    assert r.error == "disco lleno" and (root / "a.txt").exists()


# --------------------------------------------------------------- listar


async def test_list_directory_fuera_de_la_politica(policy, afuera):
    assert (await ListDirectoryTool(policy).execute(ruta=afuera)).success is False


# --------------------------------------------------------------- buscar


def test_find_folder_saltea_raices_que_no_son_carpeta(tmp_path, monkeypatch):
    raiz_inexistente = tmp_path / "no_existe"
    raiz = tmp_path / "r"
    (raiz / "Proyecto").mkdir(parents=True)
    tool = FindFolderTool(FileAccessPolicy((raiz_inexistente, raiz)))
    monkeypatch.setattr(files_mod.Path, "home", classmethod(lambda cls: tmp_path / "home_inexistente"))
    assert tool._buscar("proyecto") == [raiz.resolve() / "Proyecto"]


def test_find_folder_prioriza_home_si_esta_dentro_de_una_raiz(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    tool = FindFolderTool(FileAccessPolicy((tmp_path,)))
    monkeypatch.setattr(files_mod.Path, "home", classmethod(lambda cls: home.resolve()))
    assert tool._orden_de_busqueda() == [home.resolve(), tmp_path.resolve()]


def test_find_folder_corta_por_tiempo(tmp_path):
    for nombre in ("a/x1", "b/x2"):
        (tmp_path / nombre).mkdir(parents=True)
    tool = FindFolderTool(FileAccessPolicy((tmp_path,)))
    tool._MAX_SECONDS = -1.0  # el límite ya pasó: devuelve lo del primer nivel y corta
    assert tool._buscar("zzz") == []


def test_is_relative_to():
    assert _is_relative_to(Path("C:/a/b"), Path("C:/a")) is True
    assert _is_relative_to(Path("C:/x"), Path("C:/a")) is False

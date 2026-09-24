from __future__ import annotations

from pathlib import Path

import pytest

from app.security import file_policy as file_policy_module
from app.security.file_policy import FileAccessPolicy


def test_resolve_allows_paths_inside_the_allowed_root(tmp_path):
    policy = FileAccessPolicy((tmp_path,))

    resuelto = policy.resolve(str(tmp_path / "notas" / "a.txt"))

    assert resuelto == (tmp_path / "notas" / "a.txt").resolve()


def test_resolve_rejects_paths_outside_every_allowed_root(tmp_path):
    policy = FileAccessPolicy((tmp_path / "permitida",))

    with pytest.raises(PermissionError):
        policy.resolve(str(tmp_path / "otra-carpeta" / "a.txt"))


def test_resolve_allows_a_root_whose_own_ancestors_look_sensitive(tmp_path):
    # Instalación empaquetada típica: el workspace vive bajo "Program Files"
    # — eso no debe bloquear nada DENTRO del workspace, solo lo que aparezca
    # por debajo de la raíz permitida.
    raiz = tmp_path / "Program Files" / "JARVIS"
    policy = FileAccessPolicy((raiz,))

    resuelto = policy.resolve(str(raiz / "notas.txt"))

    assert resuelto == (raiz / "notas.txt").resolve()


def test_resolve_blocks_sensitive_subfolder_even_inside_an_allowed_root(tmp_path):
    # A diferencia de la raíz permitida en sí, una subcarpeta sensible que
    # aparece POR DEBAJO de esa raíz se bloquea siempre — sobre todo
    # relevante en full_disk(), donde la raíz es la unidad entera.
    policy = FileAccessPolicy((tmp_path,))

    with pytest.raises(PermissionError):
        policy.resolve(str(tmp_path / ".ssh" / "id_rsa"))
    with pytest.raises(PermissionError):
        policy.resolve(str(tmp_path / "AppData" / "secreto.txt"))


def test_resolve_blocks_sensitive_filenames_anywhere(tmp_path):
    policy = FileAccessPolicy((tmp_path,))

    with pytest.raises(PermissionError):
        policy.resolve(str(tmp_path / ".env"))


def test_full_disk_uses_local_mounted_drives(monkeypatch, tmp_path):
    class _FakePartition:
        def __init__(self, mountpoint: str) -> None:
            self.mountpoint = mountpoint

    monkeypatch.setattr(
        file_policy_module.psutil,
        "disk_partitions",
        lambda all=False: [_FakePartition(str(tmp_path))],
    )

    policy = FileAccessPolicy.full_disk()

    assert policy.allowed_roots == (tmp_path.resolve(),)
    resuelto = policy.resolve(str(tmp_path / "cualquier-carpeta" / "archivo.txt"))
    assert resuelto == (tmp_path / "cualquier-carpeta" / "archivo.txt").resolve()


def test_from_settings_uses_full_disk_when_enabled(monkeypatch, tmp_path):
    class _FakePartition:
        def __init__(self, mountpoint: str) -> None:
            self.mountpoint = mountpoint

    monkeypatch.setattr(
        file_policy_module.psutil,
        "disk_partitions",
        lambda all=False: [_FakePartition(str(tmp_path))],
    )
    settings = _fake_settings(tmp_path, full_disk_access=True)

    policy = FileAccessPolicy.from_settings(settings)

    assert policy.allowed_roots == (tmp_path.resolve(),)


def test_from_settings_uses_sandboxed_roots_by_default(tmp_path):
    workspace = tmp_path / "workspace"
    vault = tmp_path / "vault"
    workspace.mkdir()
    vault.mkdir()
    settings = _fake_settings(tmp_path, full_disk_access=False, workspace=workspace, vault=vault)

    policy = FileAccessPolicy.from_settings(settings)

    assert set(policy.allowed_roots) == {workspace.resolve(), vault.resolve()}


class _FakeSettings:
    def __init__(
        self, *, full_disk_access: bool, workspace_path: Path, obsidian_vault_path: Path, documents_allowed_paths: tuple[Path, ...]
    ) -> None:
        self.full_disk_access = full_disk_access
        self.workspace_path = workspace_path
        self.obsidian_vault_path = obsidian_vault_path
        self.documents_allowed_paths = documents_allowed_paths


def _fake_settings(tmp_path: Path, *, full_disk_access: bool, workspace: Path | None = None, vault: Path | None = None):
    return _FakeSettings(
        full_disk_access=full_disk_access,
        workspace_path=workspace or tmp_path,
        obsidian_vault_path=vault or tmp_path,
        documents_allowed_paths=(),
    )

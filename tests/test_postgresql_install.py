from __future__ import annotations

from pathlib import Path

import pytest

from app.tools.postgresql_install import (
    DEFAULT_WINGET_TIMEOUT_SECONDS,
    POSTGRESQL_DOWNLOAD_PAGE,
    InstallerCandidate,
    InstallPostgreSQLTool,
)


class _FakeResult:
    def __init__(self, *, returncode: int = 0, stdout: str = "", stderr: str = "", timed_out: bool = False) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out


@pytest.mark.asyncio
async def test_try_winget_retries_until_success(monkeypatch):
    tool = InstallPostgreSQLTool()
    calls: list[tuple[tuple[str, ...], float | None]] = []
    outcomes = [
        _FakeResult(returncode=1, stderr="primero falla"),
        _FakeResult(returncode=0, stdout="ok"),
    ]

    async def fake_run_subprocess(*args: str, **kwargs):
        calls.append((args, kwargs.get("timeout_seconds")))
        return outcomes.pop(0)

    monkeypatch.setattr("app.tools.postgresql_install.run_subprocess", fake_run_subprocess)

    result = await tool._try_winget(123)

    assert result["status"] == "success"
    assert result["attempt"] == 2
    assert len(calls) == 2
    assert calls[0][0][:3] == ("winget", "install", "--id")
    assert "PostgreSQL.PostgreSQL.18" in calls[0][0]


@pytest.mark.asyncio
async def test_find_downloaded_installer_prefers_postgresql_files(tmp_path: Path):
    tool = InstallPostgreSQLTool()
    candidate = tmp_path / "postgresql-18-windows-x64.exe"
    candidate.write_text("stub", encoding="utf-8")

    found = tool._find_downloaded_installer(tmp_path)

    assert found is not None
    assert found.path == candidate
    assert found.source == "downloads"


@pytest.mark.asyncio
async def test_execute_launches_installer_when_found(monkeypatch, tmp_path: Path):
    tool = InstallPostgreSQLTool()
    installer = tmp_path / "postgresql-18-setup.exe"
    installer.write_text("stub", encoding="utf-8")

    async def fake_winget(timeout: float):
        return {
            "status": "failed",
            "success": False,
            "command": "winget install --id PostgreSQL.PostgreSQL.18",
            "returncode": 1,
            "stdout": "",
            "stderr": "no",
            "attempt": 2,
        }

    launched: list[str] = []

    async def fake_launch(candidate: InstallerCandidate):
        launched.append(str(candidate.path))
        return {"status": "installer_launched", "success": True, "installer": str(candidate.path)}

    monkeypatch.setattr(tool, "_try_winget", fake_winget)
    monkeypatch.setattr(tool, "_launch_installer", fake_launch)
    monkeypatch.setattr(tool, "_find_downloaded_installer", lambda downloads_dir: InstallerCandidate(installer, "downloads"))

    result = await tool.execute(downloads_dir=str(tmp_path))

    assert result.success is True
    assert launched == [str(installer)]
    assert "installer_launched" in result.output
    assert str(installer) in result.output


@pytest.mark.asyncio
async def test_execute_opens_official_page_when_no_installer(monkeypatch, tmp_path: Path):
    tool = InstallPostgreSQLTool()

    async def fake_winget(timeout: float):
        return {"status": "timeout", "success": False, "command": "winget install --id PostgreSQL.PostgreSQL.18", "timeout": timeout, "attempt": 2}

    opened: list[str] = []

    async def fake_open(url: str):
        opened.append(url)
        return True

    monkeypatch.setattr(tool, "_try_winget", fake_winget)
    monkeypatch.setattr(tool, "_find_downloaded_installer", lambda downloads_dir: None)
    monkeypatch.setattr(tool, "_open_official_page", fake_open)

    result = await tool.execute(downloads_dir=str(tmp_path))

    assert result.success is True
    assert opened == [POSTGRESQL_DOWNLOAD_PAGE]
    assert POSTGRESQL_DOWNLOAD_PAGE in result.output
    assert "official_page_opened" in result.output
    assert "Siguiente paso" in result.output


def test_confirmation_details_mentions_official_page():
    tool = InstallPostgreSQLTool()
    details = tool.confirmation_details({})

    assert "PostgreSQL 18" in details
    assert str(DEFAULT_WINGET_TIMEOUT_SECONDS) in details
    assert POSTGRESQL_DOWNLOAD_PAGE in details

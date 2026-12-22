from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from app.tools.process_utils import run_subprocess


async def test_run_subprocess_returns_real_stdout():
    result = await run_subprocess(sys.executable, "-c", "print('hola desde un proceso real')")

    assert result.returncode == 0
    assert "hola desde un proceso real" in result.stdout
    assert result.timed_out is False


async def test_run_subprocess_returns_real_stderr_and_nonzero_exit():
    result = await run_subprocess(sys.executable, "-c", "import sys; sys.exit(3)")

    assert result.returncode == 3
    assert result.timed_out is False


async def test_run_subprocess_respects_cwd(tmp_path: Path):
    marker = tmp_path / "marker.txt"
    marker.write_text("hola", encoding="utf-8")

    result = await run_subprocess(
        sys.executable, "-c", "import pathlib; print(pathlib.Path('marker.txt').read_text())",
        cwd=tmp_path,
    )

    assert "hola" in result.stdout


async def test_run_subprocess_real_timeout_kills_the_process(tmp_path: Path):
    marker = tmp_path / "should_not_exist.txt"
    script = (
        "import time, pathlib; time.sleep(5); "
        f"pathlib.Path(r'{marker}').write_text('no deberia existir')"
    )

    result = await run_subprocess(sys.executable, "-c", script, timeout_seconds=0.3)

    assert result.timed_out is True
    assert result.returncode is None
    await asyncio.sleep(5.5)
    assert not marker.exists()  # el proceso real se mató antes de escribir


async def test_run_subprocess_cancellation_kills_the_real_process(tmp_path: Path):
    marker = tmp_path / "should_not_exist_either.txt"
    script = (
        "import time, pathlib; time.sleep(5); "
        f"pathlib.Path(r'{marker}').write_text('no deberia existir')"
    )

    task = asyncio.ensure_future(run_subprocess(sys.executable, "-c", script, timeout_seconds=30))
    await asyncio.sleep(0.3)
    task.cancel()

    import pytest

    with pytest.raises(asyncio.CancelledError):
        await task

    await asyncio.sleep(5.5)
    assert not marker.exists()


async def test_timeout_kills_spawned_child(tmp_path):
    marker = tmp_path / "child.txt"
    child_script = f"import time,pathlib; time.sleep(2); pathlib.Path({str(marker)!r}).write_text('orphan')"
    parent_script = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child_script!r}]); time.sleep(30)"
    result = await run_subprocess(sys.executable, "-c", parent_script, timeout_seconds=0.7)
    assert result.timed_out
    await asyncio.sleep(2.5)
    assert not marker.exists()

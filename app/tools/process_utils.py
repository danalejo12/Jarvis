from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from pathlib import Path
import psutil


async def _kill_owned_process_tree(proceso: asyncio.subprocess.Process) -> None:
    """Solo el proceso creado por esta función y sus descendientes actuales."""
    with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied):
        children = psutil.Process(proceso.pid).children(recursive=True)
        for child in reversed(children):
            with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                child.kill()
    if proceso.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            proceso.kill()
    await proceso.wait()


@dataclass(frozen=True)
class ProcessResult:
    """Resultado de un subproceso real — nunca inventado. `returncode` es
    `None` únicamente cuando `timed_out` es `True` (el proceso se mató antes
    de terminar, así que Windows nunca le asignó un código de salida real)."""

    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool


async def run_subprocess(
    *args: str,
    cwd: Path | None = None,
    timeout_seconds: float | None = None,
    env: dict[str, str] | None = None,
) -> ProcessResult:
    """Corre un subproceso real (`asyncio.create_subprocess_exec` — nunca
    una shell, así que los argumentos nunca se interpretan como comando)
    con manejo de timeout/cancelación consistente: si se agota el timeout o
    quien llama a esto se cancela, el proceso real se mata y se espera a
    que termine — nunca queda huérfano.

    Extraído de `RunCommandTool` (Fase 1: Agent Runtime Foundation) para
    que `GitTool`/`TestRunnerTool` (Fase F) reusen la misma infraestructura
    de ejecución de procesos en vez de duplicarla.
    """
    proceso = await asyncio.create_subprocess_exec(
        *args,
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        if timeout_seconds is not None:
            stdout, stderr = await asyncio.wait_for(proceso.communicate(), timeout=timeout_seconds)
        else:
            stdout, stderr = await proceso.communicate()
    except TimeoutError:
        await _kill_owned_process_tree(proceso)
        return ProcessResult(returncode=None, stdout="", stderr="", timed_out=True)
    except asyncio.CancelledError:
        await _kill_owned_process_tree(proceso)
        raise

    return ProcessResult(
        returncode=proceso.returncode,
        stdout=stdout.decode("utf-8", errors="replace"),
        stderr=stderr.decode("utf-8", errors="replace"),
        timed_out=False,
    )

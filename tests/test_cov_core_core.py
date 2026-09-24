"""Cobertura de ramas residuales de app/core/*, app/security/*, app/automation/*
y app/personality/*."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from app.automation import engine as auto_engine_mod
from app.automation import storage as auto_storage
from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.automation.storage import list_automations, save_automation
from app.core import config as config_mod
from app.core import single_instance as si_mod
from app.core import validator as validator_mod
from app.core.config import load_settings
from app.core.single_instance import SingleInstanceGuard
from app.core.validator import EvidenceValidator
from app.memory.vault import ObsidianVault
from app.personality import engine as pers_engine_mod
from app.personality.dials import DEFAULT_DIALS, dials_to_prompt, save_dials
from app.personality.engine import PersonalityEngine
from app.security.file_policy import FileAccessPolicy
from tests.test_config import _ENV_VARS


# ======================================================================= config
def test_project_root_empaquetado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    exe = tmp_path / "JARVIS.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert config_mod._project_root() == tmp_path.resolve()


@pytest.mark.parametrize(
    ("var", "valor", "mensaje"),
    [
        ("LLM_PROVIDER", "mistral", "LLM_PROVIDER invalido"),
        ("AI_COST_MODE", "caro", "AI_COST_MODE invalido"),
        ("TTS_PROVIDER", "polly", "Proveedor de voz invalido"),
        ("STT_PROVIDER", "cloud", "Proveedor de voz invalido"),
        ("AUTOMATION_CHECK_INTERVAL", "0", "mayor que cero"),
        ("DEBUG", "quizas", "DEBUG debe ser true o false"),
    ],
)
def test_load_settings_rechaza_valores_invalidos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, var: str, valor: str, mensaje: str
) -> None:
    for v in _ENV_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv(var, valor)
    with pytest.raises(ValueError, match=mensaje):
        load_settings(env_file=tmp_path / "no.env")


# ======================================================================= single_instance
def test_acquire_sin_so_exclusiveaddruse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(si_mod.socket, "SO_EXCLUSIVEADDRUSE", raising=False)
    guard = SingleInstanceGuard(48871)
    try:
        assert guard.acquire() is True
    finally:
        guard.release()


class _Conn:
    def __init__(self) -> None:
        self.closed = False

    def recv(self, n: int) -> bytes:
        raise OSError("reset")

    def close(self) -> None:
        self.closed = True


class _Server:
    def __init__(self, conns: list[_Conn]) -> None:
        self._conns = list(conns)

    def accept(self) -> tuple[_Conn, Any]:
        if not self._conns:
            raise OSError("cerrado")
        return self._conns.pop(0), None

    def close(self) -> None:
        raise OSError("ya cerrado")


def test_serve_forever_tolera_recv_y_callback_fallidos() -> None:
    llamadas: list[int] = []

    def _cb() -> None:
        llamadas.append(1)
        raise RuntimeError("ventana rota")

    guard = SingleInstanceGuard(0, on_activation_requested=_cb)
    conn = _Conn()
    guard._server = _Server([conn])  # type: ignore[assignment]
    guard._serve_forever()  # termina cuando accept() lanza OSError
    assert conn.closed is True
    assert llamadas == [1]


def test_release_tolera_oserror_al_cerrar() -> None:
    guard = SingleInstanceGuard(0)
    guard._server = _Server([])  # type: ignore[assignment]
    guard.release()
    assert guard._server is None


# ======================================================================= validator
def test_validate_file_content_error_de_lectura(tmp_path: Path) -> None:
    # Un directorio existe pero no se puede abrir como archivo -> OSError.
    assert EvidenceValidator().validate_file_content(str(tmp_path), ["x"]) is False


def test_validate_git_diff_fallback_en_vivo(monkeypatch: pytest.MonkeyPatch) -> None:
    llamadas: list[list[str]] = []

    def _run_ok(cmd: list[str], **kw: Any) -> Any:
        llamadas.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="+ nueva linea\n- vieja", stderr="")

    monkeypatch.setattr(validator_mod.subprocess, "run", _run_ok)
    v = EvidenceValidator()
    assert v.validate_git_diff(["+ nueva linea"]) is True
    assert v.validate_git_diff(["no esta"]) is False
    assert llamadas[0] == ["git", "diff"]

    def _run_falla(cmd: list[str], **kw: Any) -> Any:
        raise subprocess.CalledProcessError(128, cmd)

    monkeypatch.setattr(validator_mod.subprocess, "run", _run_falla)
    assert v.validate_git_diff([]) is False


# ======================================================================= security
def test_file_policy_sin_raices() -> None:
    with pytest.raises(ValueError, match="al menos un directorio"):
        FileAccessPolicy(())


# ======================================================================= automation
class _Core:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def think(self, text: str) -> str:
        self.prompts.append(text)
        return "ok"


async def test_run_forever_revisa_y_duerme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vault = ObsidianVault(tmp_path / "v")
    engine = AutomationEngine(vault, lambda: _Core(), check_interval_seconds=0)  # type: ignore[arg-type]
    vueltas = {"n": 0}

    class _Basta(Exception):
        pass

    async def _check(now: Any = None) -> None:
        vueltas["n"] += 1
        if vueltas["n"] == 2:
            raise _Basta

    monkeypatch.setattr(engine, "check_once", _check)
    with pytest.raises(_Basta):
        await engine.run_forever()
    assert vueltas["n"] == 2


async def test_last_run_naive_se_interpreta_en_zona_del_engine(tmp_path: Path) -> None:
    vault = ObsidianVault(tmp_path / "v")
    save_automation(
        vault,
        Automation(name="Café", trigger="daily@08:00", prompt="p", last_run=datetime(2026, 8, 15, 8, 0).isoformat()),
    )
    core = _Core()
    engine = AutomationEngine(vault, lambda: core)  # type: ignore[arg-type]
    # Mismo día, ya corrió a las 08:00 (naive -> UTC): no debe volver a correr.
    await engine.check_once(now=datetime(2026, 8, 15, 9, 0, tzinfo=timezone.utc))
    assert core.prompts == []
    # Al día siguiente sí.
    await engine.check_once(now=datetime(2026, 8, 16, 8, 30, tzinfo=timezone.utc))
    assert len(core.prompts) == 1


class _SchedulerRoto:
    on_result = None

    async def check_once(self, now: datetime) -> None:
        raise RuntimeError("workflows caídos")


async def test_fallo_de_workflows_no_frena_y_notificacion_sin_on_result(tmp_path: Path) -> None:
    vault = ObsidianVault(tmp_path / "v")
    sched = _SchedulerRoto()
    engine = AutomationEngine(vault, lambda: _Core(), workflow_scheduler=sched)  # type: ignore[arg-type]
    assert sched.on_result == engine._notify_workflow_result
    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))  # no propaga
    assert engine.on_result is None
    await engine._notify_workflow_result(object())  # type: ignore[arg-type]  # sin on_result: no-op


def test_list_automations_ignora_notas_ilegibles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vault = ObsidianVault(tmp_path / "v")
    save_automation(vault, Automation(name="A", trigger="daily@08:00", prompt="p"))
    save_automation(vault, Automation(name="B", trigger="daily@09:00", prompt="p"))
    real = vault.read_note

    def _read(cat: str, titulo: str) -> Any:
        return None if titulo == "A" else real(cat, titulo)

    monkeypatch.setattr(vault, "read_note", _read)
    assert [a.name for a in list_automations(vault)] == ["B"]


# ======================================================================= personality
def test_save_dials_error_de_escritura_no_propaga(tmp_path: Path) -> None:
    inexistente = tmp_path / "no" / "existe"
    save_dials(inexistente, {"humor": 0.5})
    assert not (inexistente / "jarvis_personality.json").exists()


def test_dials_to_prompt_muy_alto() -> None:
    texto = dials_to_prompt({d.name: 0.95 for d in DEFAULT_DIALS})
    assert "muy alto (0.9)" in texto or "muy alto (1.0)" in texto
    assert "moderado" not in texto


def test_engine_dials_y_set_persona_completa_faltantes(tmp_path: Path) -> None:
    eng = PersonalityEngine(tmp_path)
    dials = eng.dials
    dials["humor"] = 99  # es una copia
    assert eng.get_dial_value("humor") != 99
    del eng._dials["humor"]
    assert eng.set_persona("tars") is True
    assert eng.get_dial_value("humor") == eng.persona.default_dials["humor"]


def test_handle_command_ramas_de_dial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eng = PersonalityEngine(tmp_path)
    antes = eng.get_dial_value("humor")
    # Número inválido ("." no es float) y sin verbo de ajuste -> no es comando.
    assert eng.handle_command("humor .") is None
    # Dial mencionado sin número ni verbo -> tampoco.
    assert eng.handle_command("el humor") is None
    assert eng.get_dial_value("humor") == antes

    # Si el registro no reconoce el dial, set_dial falla y se cae al verbo.
    monkeypatch.setattr(pers_engine_mod, "get_dial", lambda name: None)
    assert eng.handle_command("humor 0.9") is None
    assert eng.get_dial_value("humor") == antes


def test_serve_forever_termina_si_ya_se_libero() -> None:
    guard = SingleInstanceGuard(0, on_activation_requested=lambda: pytest.fail("no debe llamarse"))
    assert guard._server is None
    guard._serve_forever()  # vuelve de inmediato sin tocar ningún socket

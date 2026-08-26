"""Tests de `app/core/validator.py`.

Este módulo no tenía tests — y no podía tenerlos: hasta la Fase 1 de Second
Brain no importaba siquiera (`ImportError` por un `EvidenceType` que no
existía en `app.core.evidence`). El primer test de este archivo es el que
habría detectado ese fallo el día que se escribió."""

from __future__ import annotations

import pytest

from app.core.validator import EvidenceValidator
from app.evidence.models import EvidenceRecord, EvidenceType


def _record(evidence_type: EvidenceType, source: str = "x", **data) -> EvidenceRecord:
    return EvidenceRecord(id=f"ev-{source}-{evidence_type}", type=evidence_type, source=source, data=data)


def test_el_modulo_importa():
    """Regresión directa del bug: `import app.core.validator` reventaba."""
    import app.core.validator  # noqa: F401


class TestSinEvidencia:
    """La regla que sostiene todo: sin evidencia, la respuesta es `False`."""

    def test_test_runner_sin_corridas_es_falso(self):
        assert EvidenceValidator().validate_test_runner() is False

    def test_archivo_inexistente_es_falso(self):
        assert EvidenceValidator().validate_file_content("/no/existe.py", ["x"]) is False


class TestFileContent:
    def test_usa_la_evidencia_registrada_antes_que_el_disco(self, tmp_path):
        ruta = tmp_path / "a.py"
        ruta.write_text("contenido en disco", encoding="utf-8")
        v = EvidenceValidator([_record(EvidenceType.FILE_CONTENT, str(ruta), content="def foo(): ...")])
        assert v.validate_file_content(str(ruta), ["def foo"]) is True
        assert v.validate_file_content(str(ruta), ["contenido en disco"]) is False

    def test_cae_al_disco_si_no_hay_evidencia(self, tmp_path):
        ruta = tmp_path / "a.py"
        ruta.write_text("import os", encoding="utf-8")
        assert EvidenceValidator().validate_file_content(str(ruta), ["import os"]) is True

    def test_exige_todos_los_fragmentos(self, tmp_path):
        ruta = tmp_path / "a.py"
        ruta.write_text("import os", encoding="utf-8")
        v = EvidenceValidator()
        assert v.validate_file_content(str(ruta), ["import os", "import sys"]) is False

    def test_solo_mira_la_evidencia_de_ese_archivo(self, tmp_path):
        v = EvidenceValidator([_record(EvidenceType.FILE_CONTENT, "/otro.py", content="def foo(): ...")])
        assert v.validate_file_content(str(tmp_path / "a.py"), ["def foo"]) is False

    def test_usa_la_evidencia_mas_reciente(self, tmp_path):
        ruta = str(tmp_path / "a.py")
        v = EvidenceValidator(
            [
                _record(EvidenceType.FILE_CONTENT, ruta, content="version 1"),
                _record(EvidenceType.FILE_CONTENT, ruta, content="version 2"),
            ]
        )
        assert v.validate_file_content(ruta, ["version 2"]) is True
        assert v.validate_file_content(ruta, ["version 1"]) is False


class TestGitDiff:
    def test_valida_contra_la_evidencia_registrada(self):
        v = EvidenceValidator([_record(EvidenceType.GIT_DIFF, "git", content="+def nuevo():")])
        assert v.validate_git_diff(["+def nuevo():"]) is True
        assert v.validate_git_diff(["+def otro():"]) is False


class TestTestRunner:
    def test_una_corrida_exitosa_verifica(self):
        v = EvidenceValidator([_record(EvidenceType.TEST_RUNNER, "pytest", success=True, passed=12, failed=0)])
        assert v.validate_test_runner() is True

    def test_una_corrida_con_fallos_no_verifica(self):
        v = EvidenceValidator([_record(EvidenceType.TEST_RUNNER, "pytest", success=True, passed=12, failed=1)])
        assert v.validate_test_runner() is False

    def test_success_false_no_verifica_aunque_haya_pasados(self):
        v = EvidenceValidator([_record(EvidenceType.TEST_RUNNER, "pytest", success=False, passed=12, failed=0)])
        assert v.validate_test_runner() is False

    def test_respeta_el_minimo_de_tests_pasados(self):
        v = EvidenceValidator([_record(EvidenceType.TEST_RUNNER, "pytest", success=True, passed=2, failed=0)])
        assert v.validate_test_runner(min_passed=5) is False

    def test_puede_permitir_fallos_explicitamente(self):
        v = EvidenceValidator([_record(EvidenceType.TEST_RUNNER, "pytest", success=True, passed=10, failed=3)])
        assert v.validate_test_runner(require_zero_failed=False) is True

    def test_usa_la_corrida_mas_reciente(self):
        v = EvidenceValidator(
            [
                _record(EvidenceType.TEST_RUNNER, "pytest", success=True, passed=10, failed=0),
                _record(EvidenceType.TEST_RUNNER, "pytest", success=True, passed=10, failed=4),
            ]
        )
        assert v.validate_test_runner() is False


class TestRecordsOf:
    def test_filtra_por_tipo(self):
        v = EvidenceValidator([_record(EvidenceType.LOG), _record(EvidenceType.GIT_DIFF)])
        assert len(v.records_of(EvidenceType.LOG)) == 1

    def test_add_evidence_acumula(self):
        v = EvidenceValidator()
        v.add_evidence(_record(EvidenceType.LOG))
        assert len(v.evidence_records) == 1

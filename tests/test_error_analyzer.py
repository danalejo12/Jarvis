from __future__ import annotations

import json

from app.agent.error_analyzer import ErrorAnalyzer
from app.security.file_policy import FileAccessPolicy
from app.tools.test_runner import TestRunnerTool


# --- affected_tests: separado de affected_symbols, nunca mezclados ----------


def test_affected_tests_is_populated_from_the_test_argument():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message(
        "ModuleNotFoundError: No module named 'jwt'", archivo="x.py", test="test_login"
    )

    assert result.affected_tests == ["test_login"]
    assert result.affected_symbols == ["jwt"]  # símbolo de código real, nunca el nombre del test


def test_affected_tests_is_empty_when_no_test_context_is_given():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("ModuleNotFoundError: No module named 'jwt'")

    assert result.affected_tests == []


# --- clasificación de mensajes individuales -----------------------------------


def test_module_not_found_is_classified_as_dependency_missing():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("ModuleNotFoundError: No module named 'jwt'")

    assert result.error_type == "import_error"
    assert "jwt" in result.root_cause
    assert result.confidence == "high"
    assert "jwt" in result.affected_symbols


def test_attribute_error_suggests_model_serializer_mismatch():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("AttributeError: 'User' object has no attribute 'email'")

    assert result.error_type == "attribute_error"
    assert "User" in result.root_cause
    assert "email" in result.root_cause
    assert result.confidence == "medium"


def test_name_error_is_classified_with_high_confidence():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("NameError: name 'requests' is not defined")

    assert result.error_type == "name_error"
    assert result.confidence == "high"
    assert "requests" in result.affected_symbols


def test_syntax_error_is_classified_with_high_confidence():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("SyntaxError: invalid syntax (archivo.py, line 12)")

    assert result.error_type == "syntax_error"
    assert result.confidence == "high"


def test_key_error_is_classified():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("KeyError: 'DATABASE_URL'")

    assert result.error_type == "key_error"
    assert "DATABASE_URL" in result.root_cause


def test_unknown_pattern_returns_low_confidence_without_fabricating_root_cause():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("RuntimeError: algo raro pasó acá que no reconozco")

    assert result.confidence == "low"
    assert result.root_cause is None
    assert result.evidence == ["RuntimeError: algo raro pasó acá que no reconozco"]


def test_plain_assertion_failure_is_low_confidence():
    analyzer = ErrorAnalyzer()

    result = analyzer.classify_message("assert 2 == 3")

    assert result.error_type == "assertion_failure"
    assert result.confidence == "low"
    assert result.root_cause is not None  # explica qué significa, pero no inventa el POR QUÉ


# --- resultados reales de pytest (via TestRunnerTool real) -------------------


async def test_real_pytest_failure_is_analyzed_from_real_tool_output(tmp_path):
    (tmp_path / "test_dep.py").write_text(
        "import _modulo_que_no_existe_para_test_12345\ndef test_x():\n    assert True\n",
        encoding="utf-8",
    )
    policy = FileAccessPolicy((tmp_path,))
    tool = TestRunnerTool(policy, tmp_path)

    result = await tool.execute(operacion="run", framework="pytest")
    data = json.loads(result.output)
    assert data["success"] is False  # confirma que el test realmente falló (ImportError real)

    analyzer = ErrorAnalyzer()
    analyses = analyzer.analyze_test_result(data)

    assert len(analyses) >= 1
    assert any(a.error_type in ("import_error", "unknown") for a in analyses)


async def test_real_pytest_multiple_related_failures_are_grouped(tmp_path):
    (tmp_path / "test_multi.py").write_text(
        "def test_a():\n    import nomodule_de_prueba_xyz\n"
        "def test_b():\n    import nomodule_de_prueba_xyz\n"
        "def test_c():\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    policy = FileAccessPolicy((tmp_path,))
    tool = TestRunnerTool(policy, tmp_path)

    result = await tool.execute(operacion="run", framework="pytest")
    data = json.loads(result.output)
    assert data["failed"] == 3

    analyzer = ErrorAnalyzer()
    analyses = analyzer.analyze_test_result(data)

    # las dos fallas de import (mismo módulo faltante) deben agruparse en UNA
    import_groups = [a for a in analyses if a.error_type == "import_error"]
    assert len(import_groups) == 1
    grupo = import_groups[0]
    assert grupo.affected_symbols == ["nomodule_de_prueba_xyz"]  # el módulo real implicado
    assert grupo.affected_files == ["test_multi.py"]  # mismo archivo en ambas fallas, sin duplicar
    assert grupo.affected_tests == ["test_a", "test_b"]  # los dos tests reales que la observaron
    # el mensaje es idéntico en los dos tests reales, así que la evidencia
    # (texto) se deduplica a una sola entrada real, no dos copias iguales
    assert grupo.evidence == ["ModuleNotFoundError: No module named 'nomodule_de_prueba_xyz'"]


# --- resultado exitoso: nada que analizar -------------------------------------


def test_successful_test_result_produces_no_analysis():
    analyzer = ErrorAnalyzer()

    analyses = analyzer.analyze_test_result({"success": True, "passed": 5, "failed": 0})

    assert analyses == []


def test_timed_out_result_is_marked_unrecoverable():
    analyzer = ErrorAnalyzer()

    analyses = analyzer.analyze_test_result({"success": False, "timed_out": True})

    assert len(analyses) == 1
    assert analyses[0].error_type == "timeout"
    assert analyses[0].recoverable is False


def test_result_without_failure_detail_is_low_confidence_not_fabricated():
    analyzer = ErrorAnalyzer()

    analyses = analyzer.analyze_test_result(
        {"success": False, "exit_code": 1, "failures": [], "parse_status": "partial", "output": "algo falló"}
    )

    assert len(analyses) == 1
    assert analyses[0].confidence == "low"
    assert analyses[0].root_cause is None


# --- errores genéricos de tarea (no vienen de un test) ------------------------


def test_analyze_task_errors_classifies_each_error_string():
    analyzer = ErrorAnalyzer()

    analyses = analyzer.analyze_task_errors(
        ["ModuleNotFoundError: No module named 'requests'", "algo desconocido pasó"]
    )

    assert len(analyses) == 2
    assert analyses[0].error_type == "import_error"
    assert analyses[1].confidence == "low"


def test_analyze_task_errors_with_empty_list_returns_empty():
    analyzer = ErrorAnalyzer()

    assert analyzer.analyze_task_errors([]) == []


# --- resultado real de una tool (JSON crudo) ----------------------------------


async def test_analyze_tool_call_result_parses_real_ejecutar_tests_json(tmp_path):
    (tmp_path / "test_x.py").write_text("def test_x():\n    assert 1 == 2\n", encoding="utf-8")
    policy = FileAccessPolicy((tmp_path,))
    tool = TestRunnerTool(policy, tmp_path)
    result = await tool.execute(operacion="run", framework="pytest")

    analyzer = ErrorAnalyzer()
    analyses = analyzer.analyze_tool_call_result("ejecutar_tests", result.output)

    assert len(analyses) == 1
    assert analyses[0].error_type == "assertion_failure"


def test_analyze_tool_call_result_with_invalid_json_falls_back_to_text_classification():
    analyzer = ErrorAnalyzer()

    analyses = analyzer.analyze_tool_call_result("git", "no es json: ModuleNotFoundError: No module named 'x'")

    assert len(analyses) == 1
    assert analyses[0].error_type == "import_error"


def test_analyze_tool_call_result_for_a_generic_failed_tool_result():
    analyzer = ErrorAnalyzer()
    payload = json.dumps({"success": False, "error": "GIT_COMMIT_FAILED", "detail": "nothing to commit"})

    analyses = analyzer.analyze_tool_call_result("git", payload)

    assert len(analyses) == 1
    assert analyses[0].message == "nothing to commit"

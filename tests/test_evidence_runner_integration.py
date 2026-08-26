import subprocess
import sys
import pytest

def test_run_pytest_on_evidence_and_git_suites():
    """Ejecuta pytest programáticamente o mediante subprocess sobre los tests críticos
    de Evidence-First Architecture, Git y Test Runner para verificar integración continua.
    """
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_evidence_architecture.py",
            "tests/test_evidence_architecture_comprehensive.py",
            "tests/test_git_test_runner_security.py",
            "tests/test_verification.py",
            "tests/test_evidence_models.py",
        ],
        capture_output=True,
        text=True,
    )
    print("STDOUT:\n", result.stdout)
    print("STDERR:\n", result.stderr)
    
    assert result.returncode == 0, f"Pytest falló con código {result.returncode}. Salida:\n{result.stdout}\n{result.stderr}"

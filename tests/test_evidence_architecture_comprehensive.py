import os
import pytest
from app.core.evidence import EvidenceCollector, ReportValidator

def test_evidence_first_comprehensive_architecture():
    """Test integral y unitario que verifica todas las fases de Evidence-First Architecture:
    1. Registro y recolección de evidencias.
    2. Validación estricta de claims (FILE_CREATED, TEST_PASSED, RECOVERY_SUCCESS).
    3. Rechazo automático de claims falsos o sin soporte de evidencia empírica.
    """
    collector = EvidenceCollector()
    validator = ReportValidator(collector)

    # --- Fase 1: Rechazo de claims falsos (Sin evidencia o con evidencia fallida) ---
    # Claim FILE_CREATED con archivo inexistente
    assert validator.validate_claim("FILE_CREATED", "archivo_falso_inexistente.py", "exists") == "VERIFICATION_FAILED"
    
    # Claim TEST_PASSED sin haber ejecutado test o con exit_code != 0
    assert validator.validate_claim("TEST_PASSED", "pytest", "passed") == "VERIFICATION_FAILED"
    
    # Claim RECOVERY_SUCCESS sin un fallo previo registrado
    assert validator.validate_claim("RECOVERY_SUCCESS", "fix_bug", "success") == "VERIFICATION_FAILED"

    # Claim completamente desconocido -> UNVERIFIED
    assert validator.validate_claim("CLAIM_INVENTADO", "target", "value") == "UNVERIFIED"

    # --- Fase 2: Verificación exitosa con evidencia empírica real ---
    # A. Verificación de archivo creado
    test_filepath = "test_evidence_integration_temp.py"
    with open(test_filepath, "w", encoding="utf-8") as f:
        f.write("# Evidence-First Architecture test file")
    
    try:
        assert validator.validate_claim("FILE_CREATED", test_filepath, "exists") == "VERIFIED"
    finally:
        if os.path.exists(test_filepath):
            os.remove(test_filepath)

    # B. Verificación de test pasado mediante registro en collector
    collector.record(action="TEST_EXECUTED", tool="pytest", target="tests/", exit_code=0, stdout="All tests passed")
    assert validator.validate_claim("TEST_PASSED", "pytest", "passed") == "VERIFIED"

    # C. Verificación de recuperación (RECOVERY_SUCCESS) tras un fallo registrado y posterior éxito
    collector.record(action="TEST_EXECUTED", tool="pytest", target="test_buggy.py", exit_code=1, stderr="AssertionError")
    collector.record(action="TEST_EXECUTED", tool="pytest", target="test_fixed.py", exit_code=0, stdout="OK")
    assert validator.validate_claim("RECOVERY_SUCCESS", "fix_bug", "success") == "VERIFIED"

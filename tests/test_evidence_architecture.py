import os
import pytest
from app.core.evidence import EvidenceCollector, ReportValidator

def test_file_created_verification():
    collector = EvidenceCollector()
    validator = ReportValidator(collector)
    
    # Test 1: Archivo no existe -> VERIFICATION_FAILED
    status = validator.validate_claim("FILE_CREATED", "non_existent_file_12345.py", "exists")
    assert status == "VERIFICATION_FAILED"

    # Test 2: Archivo existe -> VERIFIED
    tmp_file = "temp_test_file.py"
    with open(tmp_file, "w") as f:
        f.write("# test")
    try:
        status2 = validator.validate_claim("FILE_CREATED", tmp_file, "exists")
        assert status2 == "VERIFIED"
    finally:
        if os.path.exists(tmp_file):
            os.remove(tmp_file)

def test_test_passed_verification():
    collector = EvidenceCollector()
    validator = ReportValidator(collector)
    
    # Test 3: Test afirma pasar pero exit_code != 0
    status = validator.validate_claim("TEST_PASSED", "pytest", "passed")
    assert status == "VERIFICATION_FAILED"

    # Test 4: Test exit_code == 0 registrado
    collector.record(action="TEST_EXECUTED", tool="pytest", target="tests/", exit_code=0, stdout="OK")
    status2 = validator.validate_claim("TEST_PASSED", "pytest", "passed")
    assert status2 == "VERIFIED"

def test_recovery_verification():
    collector = EvidenceCollector()
    validator = ReportValidator(collector)
    
    # Test 5: Sin fallo previo -> RECOVERY no verificado
    status = validator.validate_claim("RECOVERY_SUCCESS", "fix", "success")
    assert status == "VERIFICATION_FAILED"

    # Con fallo y retest exitoso
    collector.record(action="TEST_EXECUTED", tool="pytest", target="test_fail", exit_code=1, stderr="Error")
    collector.record(action="TEST_EXECUTED", tool="pytest", target="test_fix", exit_code=0, stdout="OK")
    status2 = validator.validate_claim("RECOVERY_SUCCESS", "fix", "success")
    assert status2 == "VERIFIED"

def test_unverified_claim():
    collector = EvidenceCollector()
    validator = ReportValidator(collector)
    status = validator.validate_claim("UNKNOWN_CLAIM", "something", "any")
    assert status == "UNVERIFIED"

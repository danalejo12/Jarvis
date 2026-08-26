import pytest
from datetime import datetime
from app.evidence.models import EvidenceType, EvidenceRecord

def test_evidence_type_enum():
    assert EvidenceType.LOG == "log"
    assert EvidenceType.METRIC == "metric"
    assert EvidenceType.SCREENSHOT == "screenshot"

def test_evidence_record_creation():
    record = EvidenceRecord(
        id="test-id-123",
        type=EvidenceType.LOG,
        source="unit_test",
        data={"message": "test log entry"},
        metadata={"env": "test"}
    )
    
    assert record.id == "test-id-123"
    assert record.type == EvidenceType.LOG
    assert record.source == "unit_test"
    assert record.data["message"] == "test log entry"
    assert isinstance(record.timestamp, datetime)
    assert record.metadata["env"] == "test"

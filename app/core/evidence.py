import os
import time
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional

@dataclass
class EvidenceRecord:
    evidence_id: str
    timestamp: float = field(default_factory=time.time)
    action: str = ""
    tool: str = ""
    target: str = ""
    result: Any = None
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    artifacts: List[str] = field(default_factory=list)
    hash: str = ""
    verification_status: str = "UNVERIFIED"

class EvidenceCollector:
    def __init__(self):
        self.records: Dict[str, EvidenceRecord] = {}

    def record(self, action: str, tool: str, target: str, result: Any = None, exit_code: Optional[int] = None, stdout: str = "", stderr: str = "", artifacts: List[str] = None) -> EvidenceRecord:
        ev_id = f"ev_{int(time.time() * 1000)}_{len(self.records)}"
        status = "VERIFIED" if (exit_code == 0 or (exit_code is None and result is not None)) else "FAILED"
        rec = EvidenceRecord(
            evidence_id=ev_id,
            action=action,
            tool=tool,
            target=target,
            result=result,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            artifacts=artifacts or [],
            verification_status=status
        )
        self.records[ev_id] = rec
        return rec

class ReportValidator:
    def __init__(self, collector: EvidenceCollector):
        self.collector = collector

    def validate_claim(self, claim_type: str, target: str, expected_state: Any) -> str:
        if claim_type == "FILE_CREATED":
            exists = os.path.exists(target)
            return "VERIFIED" if exists and expected_state == "exists" else "VERIFICATION_FAILED"
        elif claim_type == "FILE_MODIFIED":
            exists = os.path.exists(target)
            return "VERIFIED" if exists else "VERIFICATION_FAILED"
        elif claim_type == "TEST_PASSED":
            for rec in self.collector.records.values():
                if rec.action == "TEST_EXECUTED" and rec.exit_code == 0:
                    return "VERIFIED"
            return "VERIFICATION_FAILED"
        elif claim_type == "RECOVERY_SUCCESS":
            has_failure = any(r.exit_code not in (None, 0) for r in self.collector.records.values())
            has_success = any(r.exit_code == 0 for r in self.collector.records.values())
            return "VERIFIED" if (has_failure and has_success) else "VERIFICATION_FAILED"
        return "UNVERIFIED"

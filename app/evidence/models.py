from enum import Enum
from typing import Dict, Any, Optional
from datetime import datetime
from pydantic import BaseModel, Field

class EvidenceType(str, Enum):
    """
    FASE 2: Tipos de evidencia formales soportados por el sistema.
    """
    LOG = "log"
    METRIC = "metric"
    SCREENSHOT = "screenshot"
    CODE_SNIPPET = "code_snippet"
    FILE_DIFF = "file_diff"
    USER_NOTE = "user_note"
    SYSTEM_EVENT = "system_event"
    # Second Brain (Fase 1): tipos que `app/core/validator.py` ya asumía y
    # que no existían en ningún enum — su ausencia era la causa del
    # ImportError que dejaba a `EvidenceValidator` muerto desde que se
    # escribió. Se agregan acá, que es donde vive el enum real, en vez de
    # duplicar un segundo enum en `app/core/`.
    FILE_CONTENT = "file_content"
    GIT_DIFF = "git_diff"
    TEST_RUNNER = "test_runner"

class EvidenceRecord(BaseModel):
    """
    FASE 1: Modelo base de evidencia (EvidenceModel) que estandariza
    cualquier pieza de evidencia recolectada o generada en el sistema.
    """
    id: str = Field(..., description="Identificador único de la evidencia (UUID o hash)")
    type: EvidenceType = Field(..., description="Tipo de evidencia según EvidenceType")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="Momento exacto de captura/creación")
    source: str = Field(..., description="Origen o componente que generó la evidencia")
    data: Dict[str, Any] = Field(default_factory=dict, description="Payload estructurado con los datos de la evidencia")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Metadatos adicionales (contexto, etiquetas, etc.)")

    class Config:
        use_enum_values = True
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }

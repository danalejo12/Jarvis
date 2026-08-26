"""Esquema de conocimiento de JARVIS.

Todo lo que JARVIS "sabe" se representa como un `KnowledgeNode` conectado a
otros por `Relationship`. A diferencia de una nota del vault (texto libre en
una carpeta), un nodo es tipado, tiene procedencia verificable y una
confianza explícita — que es exactamente lo que hace falta para poder
responder "¿de dónde sacaste eso?" sin inventar.

Decisiones de diseño:

- **Inmutable por defecto.** Los nodos son `frozen`; actualizar produce un
  nodo nuevo vía `with_update()`. Un recuerdo que cambia en el lugar no
  deja rastro de qué cambió, y la trazabilidad es un requisito, no un lujo.
- **La confianza es obligatoria y acotada.** No existe un nodo "sin
  confianza": si no se sabe, se declara. `confidence=1.0` queda reservado a
  lo que el usuario afirmó directamente.
- **La procedencia es obligatoria.** Sin `Provenance` no hay nodo. Esto es
  lo que impide que el sistema acumule afirmaciones huérfanas que después
  no se pueden auditar.
- **Sin dependencias externas.** Solo stdlib: este módulo es el vocabulario
  común y no debe arrastrar a nadie a instalar nada.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

# --------------------------------------------------------------------------
# Vocabulario
# --------------------------------------------------------------------------


class EntityType(StrEnum):
    """Qué clase de cosa representa un nodo del grafo."""

    PERSON = "person"
    PROJECT = "project"
    TECHNOLOGY = "technology"
    DOCUMENT = "document"
    CONCEPT = "concept"
    TASK = "task"
    DECISION = "decision"
    CONVERSATION = "conversation"
    COMPANY = "company"
    REPOSITORY = "repository"
    FILE = "file"
    FUNCTION = "function"
    CLASS = "class"
    API = "api"
    SOURCE = "source"
    EVENT = "event"


class RelationType(StrEnum):
    """Cómo se conectan dos nodos.

    `CONTRADICTS` y `SUPPORTS` existen a propósito: el grafo tiene que poder
    representar que dos cosas que sabe se pelean entre sí, en vez de que la
    última en escribirse pise a la anterior en silencio.
    """

    USES = "uses"
    DEPENDS_ON = "depends_on"
    RELATED_TO = "related_to"
    PART_OF = "part_of"
    CREATED_BY = "created_by"
    MENTIONS = "mentions"
    DERIVED_FROM = "derived_from"
    IMPLEMENTS = "implements"
    CONTRADICTS = "contradicts"
    SUPPORTS = "supports"
    REQUIRES = "requires"
    BLOCKS = "blocks"


class MemoryKind(StrEnum):
    """Qué tipo de recuerdo es — la distinción que pide la sección 5 de la
    especificación. Es ortogonal a `EntityType`: un nodo `PROJECT` puede
    guardar un `FACT` sobre ese proyecto o una `DECISION` tomada sobre él."""

    FACT = "fact"
    PREFERENCE = "preference"
    DECISION = "decision"
    TASK = "task"
    PROJECT = "project"
    PERSON = "person"
    DOCUMENT = "document"
    CONCEPT = "concept"
    EVENT = "event"
    CONVERSATION = "conversation"
    CODE_ENTITY = "code_entity"
    SOURCE = "source"


class MemoryLayer(StrEnum):
    """Nivel de memoria al que pertenece el nodo (sección 5).

    Determina el tiempo de vida esperado y quién lo consulta, no dónde se
    guarda: `WORKING` y `CONVERSATION` viven en RAM/SQLite y son efímeros;
    `SEMANTIC`, `PROJECT` y `GRAPH` son permanentes.
    """

    WORKING = "working"
    CONVERSATION = "conversation"
    TASK = "task"
    PROJECT = "project"
    SEMANTIC = "semantic"
    EPISODIC = "episodic"
    GRAPH = "graph"
    CODE = "code"


class SourceType(StrEnum):
    """De dónde vino la información. La jerarquía de confiabilidad de la
    sección 11 se calcula sobre esto — nunca todas las fuentes valen igual."""

    USER = "user"
    VAULT_NOTE = "vault_note"
    DOCUMENT = "document"
    CODE = "code"
    CONVERSATION = "conversation"
    TOOL_OUTPUT = "tool_output"
    WEB_OFFICIAL_DOCS = "web_official_docs"
    WEB_PRIMARY = "web_primary"
    WEB_ACADEMIC = "web_academic"
    WEB_REPOSITORY = "web_repository"
    WEB_TECHNICAL = "web_technical"
    WEB_NEWS = "web_news"
    WEB_FORUM = "web_forum"
    WEB_SOCIAL = "web_social"
    INFERENCE = "inference"


#: Confiabilidad relativa de cada tipo de fuente, en [0, 1]. Se usa como
#: techo de la confianza de un nodo: nada que venga de un foro puede
#: declararse tan cierto como algo que el usuario dijo explícitamente.
SOURCE_TRUST: dict[SourceType, float] = {
    SourceType.USER: 1.00,
    SourceType.VAULT_NOTE: 0.95,
    SourceType.CODE: 0.95,
    SourceType.DOCUMENT: 0.90,
    SourceType.TOOL_OUTPUT: 0.90,
    SourceType.WEB_OFFICIAL_DOCS: 0.90,
    SourceType.WEB_PRIMARY: 0.85,
    SourceType.WEB_ACADEMIC: 0.85,
    SourceType.WEB_REPOSITORY: 0.75,
    SourceType.WEB_TECHNICAL: 0.70,
    SourceType.CONVERSATION: 0.70,
    SourceType.WEB_NEWS: 0.60,
    SourceType.WEB_FORUM: 0.45,
    SourceType.WEB_SOCIAL: 0.30,
    SourceType.INFERENCE: 0.50,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return uuid.uuid4().hex


def _check_unit_interval(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} debe estar entre 0.0 y 1.0 (recibido: {value}).")


# --------------------------------------------------------------------------
# Procedencia
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Provenance:
    """De dónde salió un nodo. Obligatorio: sin esto, el nodo no se puede
    auditar y "¿de dónde sacaste eso?" no tiene respuesta honesta.

    `locator` es lo que permite volver al original: una ruta de archivo, una
    URL, un `task_id`, un `Conversaciones/<nota>` del vault.
    """

    type: SourceType
    locator: str
    label: str = ""
    retrieved_at: datetime = field(default_factory=_now)
    excerpt: str = ""

    def __post_init__(self) -> None:
        if not self.locator.strip():
            raise ValueError("Provenance.locator no puede estar vacío.")
        # Un `type` que no sea `SourceType` (un string suelto, un valor de
        # otro enum) pasaría inadvertido hasta el momento de citar, muy lejos
        # de donde se construyó. Se normaliza acá, o se falla acá.
        if not isinstance(self.type, SourceType):
            try:
                object.__setattr__(self, "type", SourceType(self.type))
            except ValueError as exc:
                raise ValueError(
                    f"Provenance.type inválido: {self.type!r}. Usá un SourceType."
                ) from exc

    @property
    def trust(self) -> float:
        """Confiabilidad base de esta fuente, en [0, 1]."""
        return SOURCE_TRUST.get(self.type, 0.5)

    def describe(self) -> str:
        """Cita legible para mostrarle al usuario."""
        nombre = self.label or self.locator
        return f"{nombre} ({self.type.value})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type.value,
            "locator": self.locator,
            "label": self.label,
            "retrieved_at": self.retrieved_at.isoformat(),
            "excerpt": self.excerpt,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Provenance:
        return cls(
            type=SourceType(data["type"]),
            locator=data["locator"],
            label=data.get("label", ""),
            retrieved_at=datetime.fromisoformat(data["retrieved_at"])
            if data.get("retrieved_at")
            else _now(),
            excerpt=data.get("excerpt", ""),
        )


# --------------------------------------------------------------------------
# Nodo
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class KnowledgeNode:
    """Una pieza de conocimiento.

    `name` es la clave humana (ej. "JARVIS", "PostgreSQL", "usar SQLite para
    el grafo") y `content` el cuerpo. Dos nodos con el mismo
    `(entity_type, name)` normalizado se consideran **el mismo sujeto** —
    ahí es donde `KnowledgeStore` detecta conflictos en vez de duplicar.

    `embedding` queda en `None` hasta que la Fase 2 lo calcule. Nunca se
    inventa un vector: un `None` honesto es preferible a ceros que
    contaminan una búsqueda por similitud.
    """

    name: str
    entity_type: EntityType
    provenance: Provenance
    content: str = ""
    kind: MemoryKind = MemoryKind.FACT
    layer: MemoryLayer = MemoryLayer.SEMANTIC
    confidence: float = 0.7
    importance: float = 0.5
    node_id: str = field(default_factory=_new_id)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)
    last_verified: datetime | None = None
    embedding: tuple[float, ...] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("KnowledgeNode.name no puede estar vacío.")
        _check_unit_interval("confidence", self.confidence)
        _check_unit_interval("importance", self.importance)

    @property
    def key(self) -> str:
        """Clave de identidad del sujeto: `tipo:nombre` normalizado."""
        return f"{self.entity_type.value}:{self.name.strip().casefold()}"

    @property
    def effective_confidence(self) -> float:
        """Confianza real: nunca puede superar la confiabilidad de su fuente.

        Un dato de un foro declarado con `confidence=0.99` sigue valiendo
        como máximo lo que vale un foro. Esto es lo que evita que el sistema
        se auto-convenza de algo por repetirlo."""
        return min(self.confidence, self.provenance.trust)

    def with_update(self, **changes: Any) -> KnowledgeNode:
        """Devuelve una copia con los cambios aplicados y `updated_at` nuevo.
        `node_id` y `created_at` se preservan: sigue siendo el mismo nodo."""
        changes.setdefault("updated_at", _now())
        return replace(self, **changes)

    def verified_now(self) -> KnowledgeNode:
        """Marca el nodo como reverificado contra su fuente en este momento."""
        ahora = _now()
        return replace(self, last_verified=ahora, updated_at=ahora)

    def is_stale(self, max_age_days: float) -> bool:
        """`True` si nunca se verificó o si la última verificación es más
        vieja que `max_age_days`. Un Second Brain que nunca revisa lo que
        cree termina siendo un Second Brain equivocado con confianza."""
        referencia = self.last_verified or self.created_at
        return (_now() - referencia).total_seconds() > max_age_days * 86400

    def cite(self) -> str:
        """Línea de cita lista para una respuesta con fuentes."""
        return f"{self.name} — {self.provenance.describe()} · confianza {self.effective_confidence:.0%}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "name": self.name,
            "entity_type": self.entity_type.value,
            "content": self.content,
            "kind": self.kind.value,
            "layer": self.layer.value,
            "confidence": self.confidence,
            "importance": self.importance,
            "provenance": self.provenance.to_dict(),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "last_verified": self.last_verified.isoformat() if self.last_verified else None,
            "embedding": list(self.embedding) if self.embedding is not None else None,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KnowledgeNode:
        embedding = data.get("embedding")
        return cls(
            node_id=data.get("node_id") or _new_id(),
            name=data["name"],
            entity_type=EntityType(data["entity_type"]),
            content=data.get("content", ""),
            kind=MemoryKind(data.get("kind", MemoryKind.FACT.value)),
            layer=MemoryLayer(data.get("layer", MemoryLayer.SEMANTIC.value)),
            confidence=float(data.get("confidence", 0.7)),
            importance=float(data.get("importance", 0.5)),
            provenance=Provenance.from_dict(data["provenance"]),
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else _now(),
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else _now(),
            last_verified=datetime.fromisoformat(data["last_verified"])
            if data.get("last_verified")
            else None,
            embedding=tuple(embedding) if embedding else None,
            metadata=data.get("metadata", {}),
        )


# --------------------------------------------------------------------------
# Relación
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Relationship:
    """Una arista dirigida del grafo. Tiene confianza y procedencia propias:
    saber que dos cosas se relacionan es una afirmación tan auditable como
    cualquier otra, y muchas veces es *inferida* mientras los nodos que une
    fueron declarados por el usuario."""

    source_id: str
    target_id: str
    type: RelationType
    provenance: Provenance
    confidence: float = 0.7
    relation_id: str = field(default_factory=_new_id)
    created_at: datetime = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source_id == self.target_id:
            raise ValueError("Una relación no puede conectar un nodo consigo mismo.")
        _check_unit_interval("confidence", self.confidence)

    @property
    def effective_confidence(self) -> float:
        return min(self.confidence, self.provenance.trust)

    def to_dict(self) -> dict[str, Any]:
        return {
            "relation_id": self.relation_id,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "type": self.type.value,
            "confidence": self.confidence,
            "provenance": self.provenance.to_dict(),
            "created_at": self.created_at.isoformat(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Relationship:
        return cls(
            relation_id=data.get("relation_id") or _new_id(),
            source_id=data["source_id"],
            target_id=data["target_id"],
            type=RelationType(data["type"]),
            confidence=float(data.get("confidence", 0.7)),
            provenance=Provenance.from_dict(data["provenance"]),
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else _now(),
            metadata=data.get("metadata", {}),
        )


# --------------------------------------------------------------------------
# Conflictos (sección 24)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ConflictReport:
    """Dos nodos hablan del mismo sujeto y dicen cosas distintas.

    JARVIS **no resuelve el conflicto solo**: propone cuál parece más
    autoritativo (por confianza efectiva y frescura) y deja la decisión al
    usuario. Pisar en silencio un recuerdo con otro es cómo un Second Brain
    empieza a mentir."""

    existing: KnowledgeNode
    incoming: KnowledgeNode

    @property
    def subject(self) -> str:
        return self.existing.name

    @property
    def suggested(self) -> KnowledgeNode:
        """El candidato más autoritativo: gana la confianza efectiva; a
        igualdad, el más recientemente verificado/actualizado."""
        if self.incoming.effective_confidence > self.existing.effective_confidence:
            return self.incoming
        if self.incoming.effective_confidence < self.existing.effective_confidence:
            return self.existing
        ref_in = self.incoming.last_verified or self.incoming.updated_at
        ref_ex = self.existing.last_verified or self.existing.updated_at
        return self.incoming if ref_in >= ref_ex else self.existing

    def describe(self) -> str:
        return (
            f"CONFLICTO DETECTADO sobre '{self.subject}'\n\n"
            f"Actual:\n  {self.existing.content or self.existing.name}\n"
            f"  fuente: {self.existing.provenance.describe()} · "
            f"confianza {self.existing.effective_confidence:.0%}\n\n"
            f"Nuevo:\n  {self.incoming.content or self.incoming.name}\n"
            f"  fuente: {self.incoming.provenance.describe()} · "
            f"confianza {self.incoming.effective_confidence:.0%}\n\n"
            f"¿Cuál debo considerar autoritativo?"
        )

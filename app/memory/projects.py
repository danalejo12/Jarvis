"""Project Memory (sección 23 de la especificación).

Cada proyecto de Daniel —JARVIS, InterSoft, MARK1, Pet Platform— tiene su
propio contexto: arquitectura, decisiones, tecnologías, tareas, hitos. Hasta
ahora eso vivía, si acaso, como texto suelto en `JARVIS_VAULT/Proyectos/`:
JARVIS podía *leerlo* si lo buscaba, pero no tenía forma de responder "¿qué
tecnologías usa InterSoft?" sin releer y reinterpretar prosa cada vez.

`ProjectMemory` le da estructura sin abandonar el vault:

- El **vault** sigue siendo la cara humana del proyecto (un `.md` que Daniel
  puede abrir y editar en Obsidian).
- El **grafo** guarda la parte consultable: el proyecto es un nodo `PROJECT`,
  cada tecnología un nodo `TECHNOLOGY` unido por `USES`, cada decisión un
  nodo `DECISION` unido por `PART_OF`.

Ninguna de las dos representaciones es "la copia buena": el vault es para
leer, el grafo para preguntar, y `ProjectMemory` es lo único que escribe en
ambos, así que no se desincronizan por caminos distintos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.core.logging_setup import get_logger
from app.knowledge.schema import (
    EntityType,
    KnowledgeNode,
    MemoryKind,
    MemoryLayer,
    Provenance,
    RelationType,
    Relationship,
    SourceType,
)
from app.knowledge.store import KnowledgeStore
from app.memory.vault import ObsidianVault

log = get_logger("project_memory")

#: Categoría del vault donde viven las notas de proyecto. Ya existía en
#: `app/memory/vault.py::CATEGORIES` desde la Fase 1 original — se reutiliza,
#: no se inventa una carpeta nueva.
PROJECT_CATEGORY = "Proyectos"


@dataclass(frozen=True)
class ProjectContext:
    """Todo lo que JARVIS sabe de un proyecto, listo para inyectar como
    contexto. Es una vista de solo lectura construida desde el grafo — no un
    almacén paralelo."""

    name: str
    description: str = ""
    technologies: tuple[str, ...] = ()
    decisions: tuple[str, ...] = ()
    tasks: tuple[str, ...] = ()
    repositories: tuple[str, ...] = ()
    documents: tuple[str, ...] = ()
    confidence: float = 0.0
    updated_at: datetime | None = None
    node_id: str = ""

    @property
    def is_empty(self) -> bool:
        return not any((self.description, self.technologies, self.decisions, self.tasks))

    def prompt_block(self) -> str:
        """Bloque de contexto para el system prompt.

        Devuelve string vacío si no hay nada que decir: inyectar un
        encabezado con secciones vacías gasta tokens y le sugiere al modelo
        que hay información donde no la hay."""
        if self.is_empty:
            return ""

        lineas = [f"## Proyecto activo: {self.name}"]
        if self.description:
            lineas.append(self.description)
        if self.technologies:
            lineas.append(f"**Tecnologías:** {', '.join(self.technologies)}")
        if self.repositories:
            lineas.append(f"**Repositorios:** {', '.join(self.repositories)}")
        if self.decisions:
            lineas.append("**Decisiones tomadas:**")
            lineas.extend(f"- {d}" for d in self.decisions)
        if self.tasks:
            lineas.append("**Tareas pendientes:**")
            lineas.extend(f"- {t}" for t in self.tasks)
        if self.documents:
            lineas.append(f"**Documentos:** {', '.join(self.documents)}")
        return "\n\n".join(lineas)


class ProjectMemory:
    """Escritura y lectura del contexto por proyecto."""

    def __init__(self, vault: ObsidianVault, store: KnowledgeStore) -> None:
        self._vault = vault
        self._store = store

    # --- lectura -------------------------------------------------------

    def list_projects(self) -> list[str]:
        """Nombres de proyecto conocidos, de los más importantes a los menos."""
        return [n.name for n in self._store.list_nodes(entity_type=EntityType.PROJECT)]

    def get_context(self, name: str) -> ProjectContext | None:
        """Contexto completo de un proyecto, o `None` si no existe.

        Se reconstruye desde el grafo en cada llamada a propósito: un caché
        que se desactualiza es peor que una consulta barata a SQLite."""
        nodo = self._project_node(name)
        if nodo is None:
            return None

        tecnologias: list[str] = []
        repositorios: list[str] = []
        documentos: list[str] = []
        decisiones: list[str] = []
        tareas: list[str] = []

        for rel in self._store.relations_for(nodo.node_id):
            otro_id = rel.target_id if rel.source_id == nodo.node_id else rel.source_id
            otro = self._store.get_node(otro_id)
            if otro is None:
                continue
            if otro.entity_type is EntityType.TECHNOLOGY:
                tecnologias.append(otro.name)
            elif otro.entity_type is EntityType.REPOSITORY:
                repositorios.append(otro.name)
            elif otro.entity_type is EntityType.DOCUMENT:
                documentos.append(otro.name)
            elif otro.entity_type is EntityType.DECISION:
                # El título es la decisión; el contenido, su razón. Se
                # muestran juntos porque una decisión sin su porqué se
                # vuelve indiscutible dentro de seis meses.
                razon = otro.content.strip()
                decisiones.append(f"{otro.name} — {razon}" if razon else otro.name)
            elif otro.entity_type is EntityType.TASK:
                tareas.append(otro.name)

        return ProjectContext(
            name=nodo.name,
            description=nodo.content,
            technologies=tuple(sorted(set(tecnologias))),
            decisions=tuple(decisiones),
            tasks=tuple(tareas),
            repositories=tuple(sorted(set(repositorios))),
            documents=tuple(sorted(set(documentos))),
            confidence=nodo.effective_confidence,
            updated_at=nodo.updated_at,
            node_id=nodo.node_id,
        )

    def context_prompt(self, name: str) -> str:
        """Bloque listo para el system prompt. Vacío si el proyecto no
        existe o no tiene contenido — nunca un placeholder inventado."""
        contexto = self.get_context(name)
        return contexto.prompt_block() if contexto is not None else ""

    # --- escritura -----------------------------------------------------

    def ensure_project(
        self,
        name: str,
        description: str = "",
        *,
        source: SourceType = SourceType.USER,
        locator: str = "conversación",
        confidence: float = 0.95,
    ) -> KnowledgeNode:
        """Crea el proyecto si no existe; si existe, actualiza la descripción
        solo cuando se pasa una nueva. Idempotente: llamarla dos veces con lo
        mismo no duplica ni degrada lo que ya había."""
        existente = self._project_node(name)
        if existente is not None:
            if description and description != existente.content:
                actualizado = existente.with_update(content=description)
                self._store.upsert_node(actualizado)
                self._write_vault_note(actualizado)
                return actualizado
            return existente

        nodo = KnowledgeNode(
            name=name,
            entity_type=EntityType.PROJECT,
            provenance=Provenance(type=source, locator=locator, label=name),
            content=description,
            kind=MemoryKind.PROJECT,
            layer=MemoryLayer.PROJECT,
            confidence=confidence,
            importance=0.9,
        )
        self._store.upsert_node(nodo)
        self._write_vault_note(nodo)
        log.info("[Project] Proyecto registrado: %s", name)
        return nodo

    def add_technology(
        self, project: str, technology: str, *, locator: str = "conversación"
    ) -> Relationship:
        """`proyecto --USES--> tecnología`. Crea el nodo de tecnología si hace falta."""
        return self._attach(
            project,
            technology,
            entity_type=EntityType.TECHNOLOGY,
            kind=MemoryKind.CONCEPT,
            relation=RelationType.USES,
            direction="out",
            locator=locator,
        )

    def add_repository(
        self, project: str, repository: str, *, locator: str = "conversación"
    ) -> Relationship:
        return self._attach(
            project,
            repository,
            entity_type=EntityType.REPOSITORY,
            kind=MemoryKind.CODE_ENTITY,
            relation=RelationType.PART_OF,
            direction="in",
            locator=locator,
        )

    def add_document(
        self, project: str, document: str, *, locator: str = "documento"
    ) -> Relationship:
        return self._attach(
            project,
            document,
            entity_type=EntityType.DOCUMENT,
            kind=MemoryKind.DOCUMENT,
            relation=RelationType.PART_OF,
            direction="in",
            locator=locator,
            source=SourceType.DOCUMENT,
        )

    def record_decision(
        self,
        project: str,
        title: str,
        rationale: str = "",
        *,
        locator: str = "conversación",
    ) -> Relationship:
        """Registra una decisión de arquitectura como nodo propio del grafo.

        Que sea un nodo y no una línea de texto es lo que permite después
        preguntar "¿qué decidí sobre la memoria?" y obtener decisiones, no
        párrafos que las mencionan de pasada."""
        return self._attach(
            project,
            title,
            entity_type=EntityType.DECISION,
            kind=MemoryKind.DECISION,
            relation=RelationType.PART_OF,
            direction="in",
            locator=locator,
            content=rationale,
        )

    def record_task(
        self, project: str, description: str, *, locator: str = "conversación"
    ) -> Relationship:
        return self._attach(
            project,
            description,
            entity_type=EntityType.TASK,
            kind=MemoryKind.TASK,
            relation=RelationType.PART_OF,
            direction="in",
            locator=locator,
            content=description,
        )

    # --- helpers -------------------------------------------------------

    def _project_node(self, name: str) -> KnowledgeNode | None:
        nodos = self._store.find_by_key(EntityType.PROJECT, name)
        return nodos[0] if nodos else None

    def _attach(
        self,
        project: str,
        name: str,
        *,
        entity_type: EntityType,
        kind: MemoryKind,
        relation: RelationType,
        direction: str,
        locator: str,
        content: str = "",
        source: SourceType = SourceType.USER,
    ) -> Relationship:
        proyecto = self.ensure_project(project)

        existentes = self._store.find_by_key(entity_type, name)
        if existentes:
            nodo = existentes[0]
        else:
            nodo = KnowledgeNode(
                name=name,
                entity_type=entity_type,
                provenance=Provenance(type=source, locator=locator, label=name),
                content=content,
                kind=kind,
                layer=MemoryLayer.PROJECT,
                confidence=0.9,
                importance=0.6,
            )
            self._store.upsert_node(nodo)

        origen, destino = (proyecto, nodo) if direction == "out" else (nodo, proyecto)
        rel = Relationship(
            source_id=origen.node_id,
            target_id=destino.node_id,
            type=relation,
            provenance=Provenance(type=source, locator=locator),
            confidence=0.9,
        )
        return self._store.add_relation(rel)

    def _write_vault_note(self, nodo: KnowledgeNode) -> None:
        """Espeja el proyecto como nota de Obsidian.

        Best-effort a propósito: si el vault no se puede escribir (permisos,
        disco lleno), el grafo ya tiene el dato y perder la nota no debe
        tumbar la operación. Se registra el fallo, no se esconde."""
        try:
            self._vault.save_note(
                PROJECT_CATEGORY,
                nodo.name,
                nodo.content or f"Proyecto {nodo.name}.",
                extra_metadata={"node_id": nodo.node_id, "tipo": "proyecto"},
            )
        except Exception:
            log.warning("[Project] No se pudo espejar '%s' en el vault.", nodo.name, exc_info=True)

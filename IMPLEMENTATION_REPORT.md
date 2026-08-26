# IMPLEMENTATION REPORT — Phase 1: Foundation

**Alcance:** esquema de conocimiento, migraciones de base, abstracción de
memoria, Project Memory y reparación del módulo de validación de evidencia.

**Resultado:** 7 módulos nuevos, 6 archivos modificados, 120 tests nuevos,
0 regresiones.

---

## 1. Qué cambió

### Archivos nuevos (7 + 7 de test)

| Archivo | Líneas | Propósito |
|---|---:|---|
| `app/knowledge/__init__.py` | 27 | API pública de la capa de conocimiento |
| `app/knowledge/schema.py` | 448 | Vocabulario tipado: entidades, relaciones, procedencia, confianza, conflictos |
| `app/knowledge/store.py` | 320 | Persistencia del grafo sobre SQLite |
| `app/database/migrations.py` | 150 | Migraciones versionadas e idempotentes |
| `app/memory/engine.py` | 340 | `MemoryEngine`: retrieval híbrido con fuentes |
| `app/memory/projects.py` | 300 | `ProjectMemory`: contexto por proyecto |
| `app/memory/factory.py` | 60 | Construcción desde `Settings` |
| `tests/test_knowledge_schema.py` | 26 tests | |
| `tests/test_knowledge_store.py` | 24 tests | |
| `tests/test_memory_engine.py` | 22 tests | |
| `tests/test_project_memory.py` | 18 tests | |
| `tests/test_evidence_validator.py` | 17 tests | |
| `tests/test_migrations.py` | 7 tests | |
| `tests/test_memory_factory.py` | 6 tests | |

### Archivos modificados (6)

| Archivo | Cambio | Riesgo |
|---|---|---|
| `app/database/db.py` | `init_db()` delega en migraciones; se agregan `schema_version()` y `latest_schema_version()` | Ninguno — `test_database.py` pasa sin cambios |
| `app/core/config.py` | 2 campos con default: `memory_semantic_enabled`, `active_project` | Ninguno — con default, nadie que construya `Settings` a mano se rompe |
| `app/core/validator.py` | **Reescrito**: no importaba | Solo puede mejorar: antes era `ImportError` garantizado |
| `app/evidence/models.py` | +3 miembros de enum (`FILE_CONTENT`, `GIT_DIFF`, `TEST_RUNNER`) | Ninguno — agregar miembros es aditivo |
| `main.py` | `_build_system_prompt` y `_build_model_router` aceptan `ProjectMemory` (parámetro opcional) | Bajo — sin proyecto activo el prompt es byte por byte el anterior |
| `.env.example` | Documenta `MEMORY_SEMANTIC_ENABLED` y `ACTIVE_PROJECT` | Ninguno |

**Ningún módulo existente cambió de firma pública de forma incompatible.
Ningún archivo fue borrado.**

---

## 2. Bloqueadores resueltos

### 🔴 B4 — `app/core/validator.py` no importaba

```python
from app.core.evidence import EvidenceRecord, EvidenceType   # EvidenceType no existe ahí
...
if r.evidence_type == ...    # el EvidenceRecord de core/ no tiene ese campo
```

Cualquier `import` de este módulo reventaba con `ImportError`. Nadie lo
importaba, por eso la suite nunca lo delató — código muerto **y** roto.

**Corrección:** apunta al modelo formal de `app/evidence/models.py` (el
Pydantic, que sí tiene `type`, `data`, `metadata`) en vez de crear un tercer
modelo de evidencia. Los tres `EvidenceType` que el código ya asumía se
agregaron a ese enum, que es donde corresponde.

`tests/test_evidence_validator.py::test_el_modulo_importa` es la regresión
directa: es el test que habría detectado el fallo el día que se escribió.

### 🟡 B3 — Sin migraciones de esquema

`init_db()` era un `CREATE TABLE IF NOT EXISTS` suelto. Ahora hay
`schema_version` y migraciones consecutivas, con dos garantías verificadas
por tests:

- **Ninguna migración destruye datos.** Un test recorre el SQL de cada
  migración y falla si aparece `DROP TABLE`, `DELETE FROM` o `DROP COLUMN`.
- **Una base creada por la versión anterior de JARVIS se adopta sin perder
  filas.** Test que crea el esquema viejo a mano, inserta datos, corre
  `init_db()` y verifica que los datos siguen ahí y las tablas nuevas existen.

### 🟡 C4 / C7 — `SemanticIndex` escrita pero nunca conectada

`app/memory/semantic.py` tenía embeddings completos con fallback a substring
y **nadie la importaba**. En paralelo, `ObsidianVault.search_notes()` hacía
búsqueda por substring en producción: dos implementaciones del mismo
concepto — exactamente la duplicación que la regla fundamental prohíbe.

`MemoryEngine` no reemplaza a ninguna: las **compone** en un retrieval
híbrido. El código que ya estaba escrito ahora se usa.

---

## 3. Decisiones de diseño

### SQLite para el grafo, no una base de grafos

JARVIS ya tiene SQLite cableado, corre offline-first en tu máquina, y el
volumen realista de un Second Brain personal —decenas de miles de nodos—
entra sin problema en índices B-tree. Neo4j sería un servicio que instalar,
arrancar y mantener para un problema que todavía no existe. Si algún día
existe, `KnowledgeStore` es la **única** clase que hay que reimplementar:
nadie más habla SQL.

### La confianza tiene techo por fuente

```python
effective_confidence = min(node.confidence, provenance.trust)
```

Un dato sacado de un foro y declarado con `confidence=0.99` sigue valiendo
lo que vale un foro (0.45). Sin este techo, el sistema puede
auto-convencerse de cualquier cosa simplemente afirmándola con seguridad —
que es el modo de fallo característico de un asistente con memoria.

### Los conflictos se detectan, no se resuelven

`remember()` devuelve `(nodo, conflicto)`. Cuando hay conflicto:

- **el dato nuevo se guarda igual** (perder lo que el usuario acaba de decir
  sería peor que tener dos versiones), y
- **el conflicto se reporta** con `ConflictReport.describe()`, que muestra
  ambos lados con sus fuentes y pregunta cuál es autoritativo.

`suggested` propone un ganador (mayor confianza efectiva; a igualdad, el más
reciente) pero **no decide**. Pisar un recuerdo en silencio es cómo un
Second Brain empieza a mentir.

### Los nodos son inmutables

`KnowledgeNode` es `frozen`; actualizar produce un nodo nuevo vía
`with_update()`, que preserva `node_id` y `created_at`. Un recuerdo que
cambia en el lugar no deja rastro de qué cambió, y la trazabilidad es un
requisito del proyecto, no un lujo.

### La búsqueda semántica es opcional y explícita

Cargar `sentence-transformers` cuesta cientos de MB y varios segundos.
JARVIS tiene que arrancar sin eso. `MEMORY_SEMANTIC_ENABLED=false` por
defecto; si se activa sin la librería instalada, se registra en el log y se
sigue con palabra clave. **Degradar es un modo de operación legítimo, no un
fallo que deba tumbar el arranque** — y `semantic_available` lo dice, nunca
se finge.

### El vault sigue siendo la cara humana

`ProjectMemory` escribe en **ambos** lados: el grafo (consultable) y el vault
(legible y editable en Obsidian). Ninguna es "la copia buena": el vault es
para leer, el grafo para preguntar, y `ProjectMemory` es lo único que
escribe en los dos, así que no se desincronizan por caminos distintos.

Si el vault falla (permisos, disco lleno), el grafo ya tiene el dato y la
operación no se cae: el espejo es best-effort **y el fallo se registra**.

---

## 4. Integración real

El contexto del proyecto activo se inyecta en el system prompt:

```
ACTIVE_PROJECT=InterSoft
```

produce, al final del prompt base:

```
## Proyecto activo: InterSoft

Plataforma SaaS multi-tenant

**Tecnologías:** Django

**Decisiones tomadas:**

- PostgreSQL como base principal — multi-tenant por esquema
```

Con `ACTIVE_PROJECT` vacío —el default— el prompt es **byte por byte** el
mismo de antes. Verificado explícitamente en la corrida de validación: un
encabezado con secciones vacías gasta tokens y le sugiere al modelo que hay
información donde no la hay.

`build_project_memory()` llama a `init_db()` (idempotente), lo que además
garantiza que las tablas del grafo existan en **cualquier** camino de
arranque — incluidas las automatizaciones y las tareas de agente, que
construyen su propio core sin pasar por `main()`.

---

## 5. Cómo usarlo

```python
from app.memory.factory import build_memory_engine, build_project_memory

engine = build_memory_engine(settings, vault)

# Guardar con procedencia y confianza
nodo, conflicto = engine.remember(
    "Base de datos del grafo", "SQLite",
    entity_type=EntityType.DECISION, kind=MemoryKind.DECISION,
    source=SourceType.USER, confidence=0.95,
)
if conflicto:
    print(conflicto.describe())      # se le pregunta al usuario, no se decide solo

# Buscar y citar
for hit in engine.search("cómo guardo el grafo", top_k=5):
    print(hit.cite())
    # SQLite — chat (user) · confianza 95% · vía keyword_graph

# "¿De dónde sacaste eso?"
print(engine.sources_for("grafo"))

# Contexto de proyecto
proyectos = build_project_memory(settings, vault)
proyectos.ensure_project("JARVIS", "Asistente personal de escritorio")
proyectos.add_technology("JARVIS", "Python")
proyectos.record_decision("JARVIS", "SQLite para el grafo", "evita instalar un servicio")
print(proyectos.context_prompt("JARVIS"))
```

---

## 6. Limitaciones conocidas (declaradas, no escondidas)

| # | Limitación | Cuándo se resuelve |
|---|---|---|
| L1 | **Sin ingestión de documentos.** El grafo se puebla por API, no leyendo PDFs/DOCX | Fase 2 |
| L2 | **`embedding` siempre es `None`.** El campo existe, nada lo calcula todavía. Un vector inventado contaminaría la búsqueda; `None` honesto no | Fase 2 |
| L3 | **Sin extracción automática de entidades.** Nada lee una nota y deduce que menciona "Django" | Fase 2 |
| L4 | **La búsqueda semántica indexa notas enteras, sin chunking.** Es lo que `SemanticIndex` ya hacía | Fase 2 |
| L5 | **El `MemoryEngine` no está enganchado al RAG.** `JarvisCore.think()` sigue yendo directo al LLM: la etapa de retrieval es la Fase 2 | Fase 2 |
| L6 | **La detección de conflictos es por igualdad de texto normalizado.** No detecta contradicciones semánticas ("usamos Postgres" vs "migramos a Mongo" con otras palabras) | Fase 2 |
| L7 | **Sin cadena de hashes en Evidence.** SHA-256/HMAC/`previous_hash` **no existen** en el repo, pese a lo que afirma `docs/auditoria_forense_level_4.8.md`. Hay que construirlos, no ampliarlos | Fase propia |
| L8 | **Los 15 fallos preexistentes siguen ahí**, 2 de ellos reales (`headroom`) | Ver `TEST_REPORT.md` |

---

## 7. Definition of Done — Fase 1

| Criterio | Estado | Evidencia |
|---|---|---|
| implemented | ✅ | 7 módulos nuevos |
| integrated | ✅ | Cableado en `main.py`, verificado en 5 escenarios |
| tested | ✅ | 120 tests nuevos, todos verdes |
| verified | ⚠️ | Verificado en Python 3.11 (Linux). **Falta tu corrida en Windows** |
| documented | ✅ | Este reporte + docstrings con el porqué de cada decisión |
| observable | ✅ | Logging en migraciones, conflictos y degradación semántica |
| secure | ✅ | Sin superficie nueva: no hay tools nuevas, red ni ejecución |

---

## 8. Antes de la Fase 2 — dos cosas tuyas

**1. Commitear.** El árbol tiene 121 rutas modificadas o sin trackear, 80 sin
seguimiento — incluyendo `AgentRuntime`, `Planner`, `RecoveryEngine`,
Telegram y 27 archivos de tests. **Todo eso está fuera de git.** Un
`git checkout` accidental borra semanas de trabajo.

```powershell
cd C:\Users\velas\JARVIS
git checkout -b feature/second-brain
git add -A
git commit -m "feat(memory): knowledge schema, migrations, MemoryEngine y ProjectMemory"
```

**2. Correr `pytest` en Windows** y comparar con tu línea base
(`TEST_REPORT.md` tiene el comando).

Con esas dos cosas, la Fase 2 (ingestión → chunking → embeddings → grafo →
RAG → respuestas con fuentes) arranca sobre terreno firme.

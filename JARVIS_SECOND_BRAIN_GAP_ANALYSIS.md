# JARVIS SECOND BRAIN 5.0 — Gap Analysis

> Clasificación de cada capacidad de la especificación 5.0 contra el código real.
> Base: `JARVIS_CURRENT_ARCHITECTURE.md` (misma auditoría, mismo commit).

## Leyenda

| Etiqueta | Significado |
|---|---|
| `EXISTING` | Implementado, conectado y en uso real |
| `PARTIAL` | Existe una parte utilizable; falta el resto |
| `REUSABLE` | Existe para otro propósito pero sirve como base sin cambios |
| `REQUIRES_REFACTOR` | Existe, pero hay que cambiar su forma para que soporte lo nuevo |
| `DUPLICATED` | Hay más de una implementación del mismo concepto |
| `BROKEN` | Está escrito pero no funciona |
| `MISSING` | No existe |

---

## 1. Tabla maestra por sección de la especificación

| § | Capacidad | Estado | Evidencia / dónde |
|---|---|---|---|
| 4 | Arquitectura por capas | `PARTIAL` | UI/Aplicación/Dominio/Tools/Seguridad existen. Faltan Memory Engine, Research Engine, Knowledge Graph |
| 5 | Memory Layers (8 niveles) | `PARTIAL` | Working+Conversation (`ConversationContext`), Task (`TaskStore`). Faltan Project, Semantic, Episodic, Graph, Code |
| 5 | Tipos de memoria (fact/decision/…) | `MISSING` | El vault tiene 11 *categorías de carpeta*, no un modelo tipado de conocimiento |
| 6 | Ingestión de documentos | `MISSING` | Cero parsers. Ni PDF, ni DOCX, ni XLSX, ni CSV, ni repos |
| 6 | Pipeline chunk→embed→store | `PARTIAL` / `DUPLICATED` | `SemanticIndex` embebe notas enteras, **sin chunking** y **sin estar conectado** |
| 7 | Knowledge Graph | `MISSING` | 0 coincidencias de `graph` en `app/` |
| 8 | 3D Knowledge Galaxy | `MISSING` | Sin panel, sin datos que mostrar |
| 9 | RAG avanzado | `MISSING` | `JarvisCore.think()` va directo al LLM; no hay etapa de retrieval |
| 10 | Respuestas con fuentes | `MISSING` | Ninguna respuesta lleva `sources` / `confidence` |
| 11 | Live Web Research | `MISSING` | 0 tools de red. `requests`/`httpx` no son ni dependencia |
| 12 | Voice-first research | `MISSING` | Depende de §11 |
| 13 | Morning Briefing | `PARTIAL` | `AutomationEngine` + trigger `daily@HH:MM` + TTS ya existen; falta el generador de briefing |
| 14 | Wake word | `EXISTING` | `ContinuousListener` (VAD RMS) + Whisper local + `extract_command` con Levenshtein |
| 14 | Estados de voz | `PARTIAL` | Faltan `WAKE_DETECTED` e `INTERRUPTED` en `JarvisState` |
| 14 | Procesamiento local | `EXISTING` | VAD local, STT local. No se envía audio continuo a la nube |
| 15 | Barge-in | `MISSING` + `REQUIRES_REFACTOR` | `TextToSpeechProvider.speak()` **no tiene `stop()`** — hay que cambiar la interfaz |
| 16 | Voice Persona / PersonalityEngine | `MISSING` | System prompt fijo en `main.py:BASE_SYSTEM_PROMPT` |
| 17 | Humor tipo TARS (dial) | `MISSING` | — |
| 18 | Personality dials + persistencia | `MISSING` | — |
| 19 | Computer Control | `PARTIAL` | Hay `OpenApp`, `CloseApp`, `ListWindows`, `WindowAction`, `RunCommand`, archivos. **Faltan mouse, teclado, clipboard, screenshot como tool** |
| 19 | Niveles de riesgo | `EXISTING` | `RiskLevel` + `PermissionManager` + `risk_for()` dinámico |
| 20 | Computer Vision | `PARTIAL` | `ScreenCapture` + `ScreenAnalysisTool` reales. Falta el loop plan→acción→verificación sobre UI |
| 21 | Autonomous Engineering | `EXISTING` | `Planner` + `AgentRuntime` + `ErrorAnalyzer` + `RecoveryEngine` + `VerificationEngine`. **El activo más fuerte del repo** |
| 22 | Codebase Intelligence | `MISSING` | Sin AST, sin índice de símbolos, sin grafo de código |
| 23 | Project Memory | `MISSING` | El vault tiene carpeta `Proyectos/` pero sin modelo ni carga automática de contexto por proyecto |
| 24 | Memory confidence / conflictos | `MISSING` | Las notas no tienen `confidence`, `source`, `last_verified` |
| 25 | Evidence-First | `BROKEN` + `DUPLICATED` | Tres modelos incompatibles; `core/validator.py` no importa; **SHA-256/HMAC/previous_hash no existen** |
| 26 | Security Layer | `EXISTING` | `PermissionManager`, `RiskEngine` (=`RiskLevel`), `ConfirmationManager`, `AuditLogger`, `SecretScanner`, `FileAccessPolicy` — los 6 pedidos |
| 27 | Multi-Model Router | `EXISTING` | `ModelRouter` con 7 proveedores, capabilities, health, cost_mode, fallback |
| 28 | Offline-first | `PARTIAL` | Wake word/VAD/STT/memoria ya locales. Embeddings locales existen pero desconectados |
| 29 | UI principal | `PARTIAL` | 11 de 14 paneles. Faltan **Knowledge Galaxy** y **Research** |
| 30 | Comandos de voz naturales | `PARTIAL` | Funciona el canal; los comandos específicos dependen de §7/§11/§16 |
| 31 | Proactive JARVIS | `MISSING` | Sin monitoreo proactivo ni notificaciones |
| 32 | Automations | `PARTIAL` | Motor genérico real; faltan las automatizaciones concretas del catálogo |
| 33 | Testing | `EXISTING` | 80 archivos de test, `pytest` + `pytest-asyncio`, `asyncio_mode=auto` |
| 34 | Observability | `PARTIAL` | `EventBus` + audit log + logging. Sin métricas de LLM/tokens/latencia (`CostTracker` existe pero muerto) |

---

## 2. Resumen cuantitativo

```
EXISTING            ████████░░░░░░░░░░░░░░░░░░░░░░   7  (21 %)
PARTIAL             ████████████░░░░░░░░░░░░░░░░░░  11  (32 %)
MISSING             ██████████████░░░░░░░░░░░░░░░░  14  (41 %)
BROKEN              █░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   1  ( 3 %)
REQUIRES_REFACTOR   █░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   1  ( 3 %)
```

**Lectura estratégica:** el 53 % ya está construido o parcialmente construido. La brecha real no está
en el agente ni en la seguridad ni en el routing — está concentrada en **una sola área: conocimiento**
(memoria semántica, grafo, ingestión, RAG, fuentes, research). Ese es el trabajo de verdad.

---

## 3. Duplicaciones que hay que resolver antes de agregar nada

| Concepto duplicado | Implementaciones | Decisión propuesta |
|---|---|---|
| **Evidence** | `core/evidence.py` · `evidence/models.py` · `core/validator.py` | Unificar en `app/evidence/` sobre el modelo Pydantic; **borrar** `core/validator.py` (roto, sin usuarios) |
| **Búsqueda en memoria** | `ObsidianVault.search_notes()` (viva) · `SemanticIndex.search()` (muerta) | Una sola fachada `MemoryEngine` que use ambas: keyword + semántica + grafo |
| **`ToolResult`** | `interfaces/tool.py` · `interfaces/llm_provider.py` · `ToolExecutionResult` en el router | Dejar como está: son capas distintas y el propio código lo documenta. **No tocar** |
| **Verificación** | `agent/VerificationEngine` (viva) · `core/ReportValidator` (aislada) | `VerificationEngine` es la fuente de verdad; `ReportValidator` se absorbe en la capa de evidencia |

---

## 4. Bloqueadores previos a implementar

| # | Bloqueador | Por qué bloquea | Acción |
|---|---|---|---|
| B1 | **121 rutas sin commitear** | Cualquier refactor sin línea base es irreversible | `git add -A && git commit` en rama nueva `feature/second-brain` |
| B2 | **Baseline de tests desconocida** | La regla de "no romper tests" necesita saber cuántos pasan hoy | Ejecutar `pytest -q` en Windows y registrar el resultado |
| B3 | **Sin migraciones de esquema** | El Second Brain agrega tablas | `schema_version` + migraciones incrementales en `app/database/` |
| B4 | **`core/validator.py` roto** | Es una bomba: el primer `import` que lo toque revienta | Borrarlo o repararlo en Fase 1 |

---

## 5. Plan de implementación por fases

Cada fase es **aditiva** y verificable de forma independiente.

### PHASE 1 — Foundation *(siguiente)*

**Objetivo:** el esquema de conocimiento y la fachada de memoria, sin romper nada de lo existente.

| Entregable | Archivo | Tipo |
|---|---|---|
| Esquema de conocimiento tipado | `app/knowledge/schema.py` | nuevo |
| Migraciones versionadas | `app/database/migrations.py` | nuevo |
| Fachada `MemoryEngine` | `app/memory/engine.py` | nuevo |
| Project Memory | `app/memory/projects.py` | nuevo |
| Unificación de Evidence | `app/evidence/` | refactor + borrado |
| Tests | `tests/test_knowledge_schema.py`, `tests/test_memory_engine.py`, `tests/test_migrations.py`, `tests/test_project_memory.py` | nuevo |

**Contenido del esquema** (§5 y §24 de la spec):

```python
class EntityType(StrEnum):
    PERSON PROJECT TECHNOLOGY DOCUMENT CONCEPT TASK DECISION
    CONVERSATION COMPANY REPOSITORY FILE FUNCTION CLASS API SOURCE EVENT

class RelationType(StrEnum):
    USES DEPENDS_ON RELATED_TO PART_OF CREATED_BY MENTIONS
    DERIVED_FROM IMPLEMENTS CONTRADICTS SUPPORTS REQUIRES BLOCKS

@dataclass(frozen=True)
class KnowledgeNode:
    id type content source created_at updated_at
    embedding entities relationships confidence importance last_verified
```

**Criterio de aceptación:** `MemoryEngine` responde a `search()` combinando keyword + semántica,
`ProjectMemory` carga contexto por proyecto, la suite existente sigue con los mismos resultados
que la línea base, y no queda ningún import roto.

**Regla de oro de esta fase:** ningún módulo existente cambia de firma pública. Solo se agregan
módulos nuevos, se conecta `SemanticIndex` (que ya existía) y se elimina el código roto.

### PHASE 2 — Second Brain
Ingestión (TXT/MD/PDF/DOCX/XLSX/CSV/JSON/código) → chunking → embeddings → vector store →
extracción de entidades y relaciones → Knowledge Graph persistido → RAG con reranking → respuestas con fuentes.

### PHASE 3 — Knowledge Galaxy
Panel nuevo en la GUI, grafo 3D, zoom/rotate/pan, filtros, inspección de nodo, navegación por relaciones.
Se alimenta del grafo de la Fase 2 — **no antes**, o sería una galaxia de datos falsos.

### PHASE 4 — Web Research
`WebSearchTool`, `WebFetchTool`, `SourceExtractor`, `SourceRanker` (jerarquía oficial > primaria >
académica > GitHub > técnica > noticias > foros > redes), `CitationManager`, `ResearchAgent`.
Se registran en `build_tool_registry()` con su `RiskLevel` y heredan permisos/timeout/auditoría gratis.

### PHASE 5 — Voice Intelligence
`TextToSpeechProvider.stop()` + barge-in real, estados `WAKE_DETECTED`/`INTERRUPTED`,
streaming STT/TTS, research por voz.

### PHASE 6 — Personality
`PersonalityEngine`, personas, dials persistidos, comandos de ajuste por voz.
Personalidad **original** inspirada en humor seco/deadpan — sin diálogos de películas.

### PHASE 7 — Computer Control
Mouse, teclado, clipboard, screenshot como tools con su nivel de riesgo, loop de visión→acción→verificación.

### PHASE 8 — Autonomous Engineer++
Codebase Intelligence (AST, símbolos, grafo de código) alimentando al `Planner` que ya existe.

### PHASE 9 — Proactive JARVIS
Morning Briefing, monitoreo de proyectos, research digest, notificaciones.

---

## 6. Dependencias entre fases

```
PHASE 1 ──┬─→ PHASE 2 ──┬─→ PHASE 3
          │             └─→ PHASE 4 ──→ PHASE 5 (voice research)
          ├─→ PHASE 6   (independiente)
          ├─→ PHASE 7   (independiente)
          └─→ PHASE 8 ──→ PHASE 9
```

Las Fases 6 y 7 no dependen del conocimiento y podrían adelantarse si se quiere un resultado
visible rápido. **La ruta crítica real es 1 → 2**, y todo lo interesante de la spec cuelga de ahí.

---

## 7. Nuevas dependencias que exige el plan

| Fase | Paquete | Para qué | Local/Red |
|---|---|---|---|
| 1 | ninguna | El esquema es Python puro | — |
| 2 | `sentence-transformers` | Embeddings (ya referenciado por `semantic.py`) | Local |
| 2 | `pypdf`, `python-docx`, `openpyxl` | Parsers | Local |
| 2 | `networkx` *(o SQLite puro)* | Grafo | Local |
| 4 | `httpx` | Búsqueda y fetch | Red |
| 8 | `ast` (stdlib) | Codebase intelligence | Local |

Nada obliga a abandonar el enfoque offline-first: solo la Fase 4 necesita red, por definición.

---

## 8. Definition of Done aplicada

Ninguna fase se declara terminada sin las siete condiciones de la sección 36:
`implemented · integrated · tested · verified · documented · observable · secure`.

En concreto, para cada fase: tools registradas en el registry real, eventos publicados en el `EventBus`
real, riesgos declarados en `RiskLevel`, tests nuevos verdes, suite anterior sin regresiones,
e `IMPLEMENTATION_REPORT.md` + `TEST_REPORT.md` generados con resultados reales de ejecución
—nunca afirmados sin haber corrido.

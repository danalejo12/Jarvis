# JARVIS — Mapa de Arquitectura Actual

> Auditoría realizada sobre el repositorio real en `C:\Users\velas\JARVIS`.
> Rama: `master` · Último commit: `d519812 test: isolate logging configuration`
> **Estado del árbol de trabajo: 121 rutas modificadas/sin seguimiento, 80 sin trackear.**
> Fecha de auditoría: 2026-08-26

---

## 0. Resumen ejecutivo (lo importante en 10 líneas)

JARVIS **no es un prototipo**. Es una aplicación de escritorio real, con inversión de dependencias
correcta, una capa de seguridad funcional, un runtime de agente con plan/ejecución/recuperación/verificación,
routing multi-proveedor con health y fallback, y ~80 archivos de tests.

La arquitectura es **sólida y reutilizable**. El problema no es la calidad del núcleo, sino tres cosas:

1. **Hay tres sistemas de "Evidence" incompatibles entre sí**, uno de ellos roto (no importa siquiera).
2. **Existe código escrito pero nunca conectado** (embeddings semánticos, cost tracker, platform layer).
3. **La documentación existente afirma capacidades que el código no tiene** (SHA-256, HMAC, cadena de hashes).

Todo lo que pide JARVIS 5.0 (Second Brain, Knowledge Graph, Web Research, Personality, Computer Control)
se puede construir **encima** de esta base sin reescribirla. Ese es el buen resultado de esta auditoría.

---

## 1. Capas reales del sistema

```
                    ┌───────────────────────────────────────────┐
   ENTRADAS         │  main.py  (--gui | --voice | --telegram |  │
                    │            texto | --providers)           │
                    └────────────────────┬──────────────────────┘
                                         │
                    ┌────────────────────▼──────────────────────┐
   PRESENTACIÓN     │  JarvisWindow (pywebview + HTML/JS)       │
                    │  TrayIcon · GlobalHotkey · SingleInstance  │
                    │  TelegramInterface                         │
                    └────────────────────┬──────────────────────┘
                                         │  (única puerta)
                    ┌────────────────────▼──────────────────────┐
   APLICACIÓN       │  ApplicationController                     │
                    │  StateMachine (JarvisState) · EventBus     │
                    └──────────┬───────────────────┬────────────┘
                               │                   │
            ┌──────────────────▼────┐     ┌────────▼──────────────────┐
   DOMINIO  │  JarvisCore           │     │  AgentRuntime             │
            │  (loop LLM + tools)   │     │  Planner · Executor        │
            │                       │     │  ErrorAnalyzer · Recovery  │
            │                       │     │  VerificationEngine        │
            └──────────┬────────────┘     └────────┬──────────────────┘
                       │                            │
                       └────────────┬───────────────┘
                                    │
                    ┌───────────────▼───────────────────────────┐
   ORQUESTACIÓN     │  ToolRouter (registro/validación/permisos/ │
                    │  timeout/eventos/auditoría)               │
                    └───────────────┬───────────────────────────┘
                                    │
       ┌────────────────────────────┼────────────────────────────┐
       ▼                            ▼                            ▼
  ┌─────────────┐          ┌─────────────────┐         ┌──────────────────┐
  │ TOOLS (24)  │          │ SEGURIDAD       │         │ PROVEEDORES LLM  │
  │ apps files  │          │ PermissionMgr   │         │ ModelRouter      │
  │ git tests   │          │ RiskLevel       │         │ Google Anthropic │
  │ windows     │          │ FileAccessPolicy│         │ OpenAI Groq      │
  │ terminal    │          │ SecretScanner   │         │ OpenRouter       │
  │ memory      │          │ AuditLogger     │         │ NVIDIA Ollama    │
  │ automation  │          │ Confirmation    │         │ Capabilities     │
  │ vision      │          │                 │         │ HealthTracker    │
  │ agents      │          └─────────────────┘         └──────────────────┘
  └─────────────┘
                    ┌───────────────────────────────────────────┐
   PERSISTENCIA     │ SQLite (audit_log, conversations)          │
                    │ ObsidianVault (JARVIS_VAULT/*.md)          │
                    │ TaskStore (JSON por task_id)               │
                    │ ui_state.json                              │
                    └───────────────────────────────────────────┘
```

---

## 2. Entry points

| Comando | Modo | Qué arranca |
|---|---|---|
| `python main.py` | Texto (consola) | `JarvisCore` + `AutomationEngine` |
| `python main.py --gui` | Escritorio | `SingleInstanceGuard` → `_run_gui()` → todo el stack |
| `python main.py --voice` | Voz push-to-talk | STT/TTS + `_voice_loop()` |
| `python main.py --telegram` | Bot remoto | `TelegramInterface` |
| `python main.py --providers` | Diagnóstico | Solo lee config, sin red |
| `python main.py --background` | GUI oculta | Igual que `--gui` con `start_hidden=True` |

`_run_gui()` (`main.py:314`) es **el punto de cableado real** del sistema: crea un único `EventBus`,
lo comparte entre `ApplicationController`, `AgentRuntime`, `GitTool` y `TestRunnerTool`. Cualquier
subsistema nuevo debe engancharse aquí para ser observable.

---

## 3. Inventario por módulo

### 3.1 `app/core/` — infraestructura base

| Archivo | Qué hace | Estado |
|---|---|---|
| `config.py` | `Settings` congelado + `load_settings()` desde `.env`, con validación estricta | ✅ Sólido |
| `logging_setup.py` | Logger `jarvis` singleton, rotación a `logs/` | ✅ |
| `single_instance.py` | Guard por puerto loopback + activación de la instancia viva | ✅ |
| `autostart.py` | Registro de Windows (`winreg`) como única fuente de verdad | ✅ |
| `startup_service.py` | Servicio de arranque | ✅ |
| `evidence.py` | `EvidenceRecord` (dataclass) + `EvidenceCollector` + `ReportValidator` | ⚠️ Aislado |
| `validator.py` | `EvidenceValidator` | ❌ **ROTO** |

`Settings` es un `@dataclass(frozen=True)` con ~40 campos. Todo nuevo subsistema (Knowledge Graph,
Research, Personality) debe agregar sus flags aquí — es el contrato de configuración del proyecto.

### 3.2 `app/application/` — capa de aplicación

- **`events.py`** — `EventBus` síncrono, thread-safe, con `RLock`, soporta wildcard `"*"`.
  Es **la columna vertebral de observabilidad** y no depende de ningún toolkit GUI. Reutilizable tal cual.
- **`state.py`** — `JarvisState` (8 estados) + `StateMachine` con matriz de transiciones explícita.
  `ERROR` es escape universal (decisión documentada tras cuelgues reales).
- **`controller.py`** — `ApplicationController`: única puerta de la GUI hacia el dominio.
  Expone `send_message`, `start_task`, `cancel_task`, `speak_only`, `confirm_action`, `new_chat`.

**Estados actuales:** `IDLE · LISTENING · THINKING · EXECUTING_TOOL · VISION · SPEAKING · ERROR · OFFLINE`.
La especificación 5.0 pide además `WAKE_DETECTED` e `INTERRUPTED` — se agregan aquí, no en un sistema paralelo.

### 3.3 `app/ai/` — cerebro

```
JarvisCore.think(user_input)
   ↓ context.add_user_message
   ↓ _safe_messages()  → sanitize_messages + validate_messages
   ↓ compress_context() si headroom_enabled
   ↓ provider.generate(messages, tools)   ← ModelRouter, no un proveedor directo
   ↓ ¿tool_calls? → _execute_tools() → ToolRouter → resultados → repetir (máx 8)
   ↓ return respuesta
```

- **`ModelRouter`** implementa `LLMProvider` (inversión de dependencias real): `JarvisCore` no sabe
  que hay múltiples proveedores. Rankea candidatos por `TaskType` + `ModelCapability` + `HealthStatus` + `cost_mode`.
- **`task_types.py`** — `classify_task()` por heurística de texto. Es el **punto de extensión natural**
  para el `TaskType.WEB_RESEARCH` que pide la Fase 4.
- **`context.py`** — historial en memoria (máx 40 mensajes) + persistencia en SQLite `conversations`.
  El docstring dice literalmente: *"La memoria real sobre Obsidian llega en la Fase 6"*.
- **`conversation_validator.py`** — repara historiales corruptos (huérfanos de tool_call). Crítico, no tocar.
- **`headroom_compression.py`** — compresión de contexto por presupuesto de tokens.
- **`cost_tracker.py`** — ⚠️ **escrito pero jamás instanciado**.

### 3.4 `app/agent/` — agente autónomo (lo mejor del repo)

| Componente | Qué hace de verdad |
|---|---|
| `Planner` | Genera planes reales por tipo de pedido: `_debug_fix_verify_plan`, `_build_feature_plan`, `_single_step_plan`. Detecta intención con `is_debug_request` / `is_build_request` |
| `Plan` / `PlanStep` | Grafo con dependencias (`next_ready_step`), estados por paso, serialización |
| `AgentRuntime` | Ejecuta el plan paso a paso con `JarvisCore` fresco por tarea, detecta loops (`LoopDetectedError`), pausa por input (`WaitingForInputError`), publica eventos `task.*` |
| `ErrorAnalyzer` | 8 reglas regex reales sobre tracebacks (ModuleNotFound, AttributeError, NameError, KeyError, FileNotFound, Syntax, Type, Assertion) |
| `RecoveryEngine` | Decide `RecoveryAction` a partir de los análisis y genera instrucciones de arreglo |
| `VerificationEngine` | Verifica que el retest real haya pasado antes de declarar éxito |
| `TaskStore` | Un JSON por `task_id` |

**Este es el activo más valioso del repositorio.** La Fase 8 de la spec 5.0 (Autonomous Engineer)
está en gran medida **ya construida**. Lo que falta es *Codebase Intelligence* que la alimente.

### 3.5 `app/tools/` — 24 herramientas

`build_tool_registry()` arma el registro; `RunCommandTool` queda excluida por `RiskLevel.BLOCKED`
salvo `ENABLE_BLOCKED_TOOLS=true`. `delegar_tarea`, `analizar_pantalla` y `estado_jarvis` se agregan
en `_build_jarvis_core()` porque dependen del provider, no solo del vault.

Contrato `Tool`: `name`, `description`, `risk_level`, `input_schema`, `risk_for(params)`,
`confirmation_details(params)`, `async execute(**kwargs) -> ToolResult`.
**Cualquier tool nueva (web search, knowledge graph, computer control) implementa exactamente esto y nada más.**

`plugin_loader.py` ya permite cargar tools externas desde `plugins/` — extensibilidad ya resuelta.

### 3.6 `app/memory/` — memoria (el eslabón débil)

- **`vault.py`** — `ObsidianVault`: notas Markdown con frontmatter YAML en 11 categorías fijas.
  `load_user_context()` inyecta `Usuario/` + `Preferencias/` al system prompt al arrancar. **Funciona.**
- **`semantic.py`** — `SemanticIndex` con `sentence-transformers` (all-MiniLM-L6-v2), similitud coseno,
  fallback a substring. ⚠️ **Código completo, nunca importado por nadie.**

Búsqueda actual real = `search_notes()` → substring case-insensitive sobre título + contenido.
**No hay embeddings en producción, no hay chunking, no hay ingestión de documentos, no hay grafo.**

### 3.7 `app/security/` — la capa mejor diseñada

```
Tool → risk_for(params) → RiskLevel
  SAFE/LOW    → ejecuta, audita
  MEDIUM      → confirma si confirm_medium_risk
  HIGH        → siempre confirma
  BLOCKED     → solo si ENABLE_BLOCKED_TOOLS, confirma con advertencia fuerte
       ↓
PermissionManager.authorize() con timeout (120s → denegar por política)
       ↓
AuditLogger.record() → SQLite audit_log
```

Más `FileAccessPolicy` (allow-list canónica + nombres/rutas sensibles) y `SecretScanner`
(6 patrones: private keys, sk_/gsk_, gh*_, AKIA, JWT, `api_key:`).
**Esta capa cumple ya lo que pide la sección 26 de la spec 5.0.** Solo hay que registrar
las tools nuevas en ella, no rehacerla.

### 3.8 `app/voice/`

```
Micrófono → ContinuousListener (VAD por energía RMS) → WhisperProvider (faster-whisper LOCAL)
   → extract_command(transcript, "jarvis") con distancia Levenshtein → JarvisCore
   → EdgeTTS / SAPI → altavoz
```

**Importante y positivo:** el wake word ya es **offline-first**. El VAD es local (energía),
el STT es local (faster-whisper), y la detección de "jarvis" es post-transcripción con tolerancia
a errores. No se manda audio continuo a la nube. Cumple ya la sección 28 en su parte de voz.

**Lo que no hay:** el contrato `TextToSpeechProvider.speak()` no tiene `stop()` ni cancelación.
**El barge-in (sección 15) requiere modificar esta interfaz** — es la única interfaz central que
la spec 5.0 obliga a cambiar.

### 3.9 `app/ui/`

`JarvisWindow` (pywebview) + `index.html` / `app.js` / `panels.js` / `style.css`.
Paneles ya existentes: `home · chat · agent · project · tools · terminal · files · memory · automations · status · config`.
De la sección 29 faltan solo: **KNOWLEDGE GALAXY** y **RESEARCH** (voice y system ya están cubiertos por chat/status).

### 3.10 Persistencia

| Almacén | Contenido | Esquema |
|---|---|---|
| SQLite `data/jarvis.db` | `audit_log`, `conversations` | 2 tablas, sin migraciones |
| `JARVIS_VAULT/` | Notas Markdown por categoría | Frontmatter YAML |
| `data/tasks/*.json` | Tareas del agente | `Task.to_dict()` |
| `ui_state.json` | Estado de ventana | Trivial |

**No hay sistema de migraciones.** Agregar tablas (entidades, relaciones, documentos, chunks)
exige resolver esto primero, o el primer usuario con una DB vieja se rompe.

---

## 4. Flujos verificados

### 4.1 Turno de chat
```
GUI → controller.send_message(text)
    → StateMachine: IDLE → THINKING
    → core.think(text) → ModelRouter.generate(...)
    → [si tool_calls] ToolRouter.execute(...)
         → PermissionManager.authorize() → [GUI confirma] → tool.execute()
         → AuditLogger.record() → EventBus.publish("tool.finished")
    → StateMachine: THINKING → SPEAKING → IDLE
```

### 4.2 Tarea de agente
```
controller.start_task(desc) → AgentRuntime.create_task()
    → Planner.create_plan(desc) → Plan
    → por cada PlanStep listo: JarvisCore fresco → ejecuta
    → si falla: ErrorAnalyzer → RecoveryEngine → paso de fix insertado → retest
    → VerificationEngine.verify(task) → COMPLETED | FAILED
    → TaskStore.save() en cada transición · EventBus.publish("task.*")
```

### 4.3 Fallback de proveedor
```
ModelRouter.generate()
    → classify_task_from_messages() → TaskType
    → _rank_candidates(): capability + health + cost_mode
    → intenta en orden; marca health en cada fallo
    → si ninguno responde → ProviderUnavailableError
    → JarvisCore lo atrapa → MENSAJE_MODO_DEGRADADO (no crashea)
```

---

## 5. Puntos de integración para JARVIS 5.0

Estos son los **siete enganches** donde se conecta todo lo nuevo, sin tocar nada de lo existente:

| # | Punto | Archivo | Para qué |
|---|---|---|---|
| 1 | `Tool` (ABC) | `app/interfaces/tool.py` | Web search, fetch, grafo, computer control |
| 2 | `build_tool_registry()` | `app/tools/registry.py` | Registrar las tools nuevas |
| 3 | `EventBus` | `app/application/events.py` | Observabilidad de research/ingesta/grafo |
| 4 | `ToolRouter` | `app/tools/router.py` | Ya da permisos + timeout + auditoría gratis |
| 5 | `Settings` | `app/core/config.py` | Flags de todos los subsistemas nuevos |
| 6 | `_build_jarvis_core()` / `_run_gui()` | `main.py` | Cableado real |
| 7 | `TaskType` + `capabilities` | `app/ai/routing/` | Routing de modelo por tarea (research, vision) |

---

## 6. Hallazgos críticos (verificados, no supuestos)

### 🔴 C1 — `app/core/validator.py` no importa: ImportError garantizado
```python
# app/core/validator.py:6
from app.core.evidence import EvidenceRecord, EvidenceType   # ← EvidenceType NO existe ahí
```
`EvidenceType` vive en `app/evidence/models.py`. Además el código usa `r.evidence_type`, `r.content`
y `r.metadata`, campos que el `EvidenceRecord` de `core/evidence.py` **no tiene**.
Nadie importa este módulo, por eso la suite no falla — es código muerto y roto a la vez.

### 🔴 C2 — Tres modelos de "Evidence" incompatibles
| Ubicación | Tipo | Usado por |
|---|---|---|
| `app/core/evidence.py` | dataclass + Collector + ReportValidator | solo sus propios tests |
| `app/evidence/models.py` | modelo Pydantic + `EvidenceType` | solo su propio test |
| `app/core/validator.py` | `EvidenceValidator` | nadie (roto) |

Ninguno está conectado a `AgentRuntime`, `ToolRouter` ni `AuditLogger` — es decir, **el sistema
de evidencia no observa nada de lo que el agente realmente hace.**

### 🔴 C3 — La documentación afirma criptografía que no existe
`docs/auditoria_forense_level_4.8.md` declara *"respaldo empírico inmutable"*.
La spec 5.0 (sección 25) pide *"mantener y ampliar el sistema existente de SHA-256, HMAC,
previous_evidence_hash"*.

Búsqueda exhaustiva en `app/`:
```
sha256          → 0 coincidencias
hmac            → 0 coincidencias
previous_hash   → 0 coincidencias
```
El campo `EvidenceRecord.hash` existe y **siempre queda como string vacío**.
**No hay cadena de hashes. No hay firma. No hay inmutabilidad.** Hay que construirlo, no ampliarlo.

### 🟡 C4 — Código completo pero nunca conectado
| Módulo | Qué es | Importado por |
|---|---|---|
| `app/memory/semantic.py` | Embeddings + búsqueda coseno | **nadie** |
| `app/ai/cost_tracker.py` | Tracking de costo/tokens por proveedor | **nadie** |
| `app/system/platform.py` | Abstracción de plataforma (8.4 KB) | **nadie** |

### 🟡 C5 — 121 rutas sin commitear (80 sin trackear)
`AgentRuntime`, `Planner`, `RecoveryEngine`, `Telegram`, toda la capa Evidence y **27 archivos de
tests** están fuera de git. Un `git checkout` accidental borra semanas de trabajo.
**Esto se resuelve antes de tocar una línea de código.**

### 🟡 C6 — Sin migraciones de base de datos
`init_db()` es `CREATE TABLE IF NOT EXISTS` y nada más. El Second Brain agrega tablas nuevas;
sin versionado de esquema, toda instalación existente queda inconsistente.

### 🟡 C7 — Doble búsqueda de memoria, ninguna semántica
`ObsidianVault.search_notes()` (substring, en producción) vs `SemanticIndex.search()` (embeddings, muerto).
Dos implementaciones del mismo concepto — exactamente el tipo de duplicación que la regla fundamental prohíbe.

---

## 7. Qué NO hay que reconstruir

Para que quede explícito, porque la tentación al leer la spec 5.0 es reescribir de cero:

- ✅ `EventBus` — sirve tal cual para todo lo nuevo
- ✅ `ToolRouter` + `Tool` + `RiskLevel` — el contrato de tools ya es el correcto
- ✅ `PermissionManager` + `FileAccessPolicy` + `SecretScanner` + `AuditLogger` — la sección 26 ya está
- ✅ `ModelRouter` + capabilities + health — la sección 27 ya está
- ✅ `Planner` / `ErrorAnalyzer` / `RecoveryEngine` / `VerificationEngine` — la sección 21 ya está en un 80 %
- ✅ Wake word local + VAD + Whisper local — la sección 28 ya está en su parte de voz
- ✅ `ObsidianVault` — es la base correcta para el Second Brain, no un obstáculo
- ✅ `AutomationEngine` + triggers — la base del Morning Briefing ya existe

---

## 8. Métricas del repositorio

| Métrica | Valor |
|---|---|
| Módulos Python en `app/` | 71 |
| Archivos de test | 80 |
| Tools registradas | 24 |
| Proveedores LLM | 7 (Google, Anthropic, OpenAI, Groq, OpenRouter, NVIDIA, Ollama) |
| Estados de `JarvisState` | 8 |
| Estados de `TaskStatus` | 12 |
| Paneles de GUI | 11 |
| Categorías del vault | 11 |
| Tablas SQLite | 2 |
| Python requerido | ≥ 3.11 (usa `StrEnum`) |

---

*Documento generado por auditoría directa del código fuente. Cada afirmación es verificable
abriendo el archivo citado. Donde la documentación previa del proyecto contradice al código,
este documento sigue al código.*

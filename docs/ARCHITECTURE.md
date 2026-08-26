# JARVIS — Arquitectura

## 1. Visión general

JARVIS es un agente de IA personal para Windows compuesto por sistemas independientes
que se comunican a través de interfaces bien definidas. Ningún sistema conoce los
detalles internos de otro: solo conoce el contrato (interfaz) que expone.

```text
                    ┌─────────────────────┐
                    │       JARVIS        │
                    │   ORCHESTRATOR      │
                    └──────────┬──────────┘
                               │
        ┌──────────────┬───────┼────────┬──────────────┐
        ↓              ↓       ↓        ↓              ↓
     CEREBRO        MEMORIA   VOZ    INTERFAZ        TOOLS
    (LLMProvider)  (Obsidian) (STT/TTS) (UI)   (Computer Control)
```

El `Orchestrator` es el único componente que conoce a todos los demás. Cada
subsistema (cerebro, memoria, voz, tools) se expone al orquestador mediante una
interfaz abstracta (`app/interfaces/`), de forma que la implementación concreta
(Claude, Obsidian, Windows SAPI, etc.) se pueda sustituir por configuración sin
tocar el resto del sistema.

## 2. Principio de diseño

**Dependency Inversion**: `app/core` y `app/interfaces` no importan ninguna
librería de un proveedor concreto (Anthropic SDK, Whisper, pyttsx3, etc.). Esas
dependencias solo existirán dentro de implementaciones futuras en
`app/ai/providers/`, `app/voice/stt/`, `app/voice/tts/`, que se añadirán en fases
posteriores.

## 3. Estructura del proyecto (estado tras Fase 12)

```text
JARVIS/
│
├── app/
│   ├── application/                   Migración a Desktop Architecture
│   │   ├── state.py                   JarvisState, StateMachine (única fuente de estado)
│   │   ├── events.py                  Event, EventBus (síncrono, thread-safe, sin GUI)
│   │   └── controller.py              ApplicationController: puerta única GUI -> JarvisCore
│   │
│   ├── ai/
│   │   ├── jarvis_core.py             JarvisCore: ciclo LLM + contexto + tool calling
│   │   ├── context.py                 ConversationContext (historial de sesión)
│   │   ├── conversation_validator.py  sanitize_messages/validate_messages (Fase 9.5)
│   │   ├── providers/
│   │   │   ├── factory.py                    create_llm_provider / build_all_configured_providers
│   │   │   ├── anthropic_provider.py          AnthropicProvider (Anthropic/Claude)
│   │   │   ├── google_provider.py             GoogleProvider (Google Gemini)
│   │   │   └── openai_compatible_provider.py  OpenAICompatibleProvider (Groq, OpenRouter, NVIDIA, Ollama)
│   │   └── routing/                   ModelRouter y su soporte (Fase 10)
│   │       ├── router.py              ModelRouter: implementa LLMProvider, elige + fallback + retira tools sin tool_calling confirmado (Fase 12)
│   │       ├── task_types.py          TaskType, classify_task()
│   │       ├── capabilities.py        CAPABILITY_REGISTRY (solo capacidades confirmadas)
│   │       ├── health.py              ProviderHealthTracker
│   │       └── errors.py              Excepciones normalizadas + normalize_provider_error()
│   │
│   ├── core/
│   │   ├── config.py           Configuración tipada (dataclass + .env)
│   │   └── logging_setup.py    Logging estructurado (consola + archivo)
│   │
│   ├── database/
│   │   └── db.py               Conexión SQLite + inicialización de esquema
│   │
│   ├── interfaces/             Contratos abstractos
│   │   ├── llm_provider.py     LLMProvider, Message (con .images desde Fase 11), ToolCall, ToolResult (Fase 2)
│   │   ├── stt_provider.py     SpeechToTextProvider (Fase 3)
│   │   ├── tts_provider.py     TextToSpeechProvider (Fase 3)
│   │   ├── vision_provider.py  VisionProvider (Fase 1, implementada en Fase 11)
│   │   └── tool.py             Tool / ToolResult (Fase 4)
│   │
│   ├── vision/
│   │   └── capture.py          ScreenCapture(VisionProvider): captura de pantalla local (Pillow)
│   │
│   ├── voice/
│   │   ├── factory.py               Selecciona el provider según Settings.stt_provider/tts_provider
│   │   ├── push_to_talk.py          PushToTalkRecorder: graba mic mientras se mantiene una tecla
│   │   ├── continuous_listener.py   ContinuousListener: VAD por energía, sin tecla (activación por voz)
│   │   ├── wake_word.py             extract_command/is_greeting_only: detecta "jarvis" en el texto transcripto
│   │   ├── stt/
│   │   │   └── whisper_provider.py  WhisperSTTProvider (faster-whisper, local)
│   │   └── tts/
│   │       ├── sapi_provider.py     SapiTTSProvider (Windows SAPI5 vía pyttsx3, local)
│   │       └── edge_provider.py     EdgeTTSProvider (voces neuronales de Microsoft Edge, necesita internet)
│   │
│   ├── tools/
│   │   ├── registry.py         build_tool_registry(vault, ...): tools activas para JarvisCore
│   │   ├── apps.py             Abrir/cerrar apps, listar procesos (psutil)
│   │   ├── windows.py          Listar/controlar ventanas (pygetwindow)
│   │   ├── files.py            Leer/escribir/listar archivos
│   │   ├── system.py           Info de sistema: CPU, memoria, disco, batería
│   │   ├── terminal.py         RunCommandTool (PowerShell) — BLOCKED por defecto
│   │   ├── memory.py           guardar_nota/leer_nota/listar_notas/buscar_notas (usan ObsidianVault)
│   │   ├── automation.py       crear_automatizacion/listar_automatizaciones/activar_desactivar_automatizacion
│   │   ├── agents.py           DelegateToAgentTool (delegar_tarea)
│   │   └── vision.py           ScreenAnalysisTool (analizar_pantalla)
│   │
│   ├── security/
│   │   ├── factory.py          build_permission_manager(settings) -> PermissionManager
│   │   ├── permissions.py      PermissionManager: decide y audita según risk_level
│   │   ├── confirmation.py     ConsoleConfirmationProvider (sí/no por consola), AutoDenyConfirmationProvider (automatizaciones)
│   │   └── audit.py            AuditLogger: escribe en la tabla audit_log
│   │
│   ├── memory/
│   │   └── vault.py            ObsidianVault: leer/guardar/buscar notas en JARVIS_VAULT/
│   │
│   ├── automation/
│   │   ├── models.py           Automation (name, trigger, prompt, enabled, last_run)
│   │   ├── triggers.py         validate_trigger / is_due (daily@, every:, once:)
│   │   ├── storage.py          list_automations/save_automation (notas en Automatizaciones/)
│   │   ├── engine.py           AutomationEngine: revisa y dispara automatizaciones
│   │   └── factory.py          build_automation_engine(settings, vault, core_factory)
│   │
│   ├── agents/
│   │   └── specs.py            AgentSpec, AGENT_SPECS (coding/research/files/system)
│   │
│   └── ui/
│       ├── window.py            JarvisWindow: ventana pywebview + loop de asyncio de fondo
│       ├── gui_confirmation.py  GuiConfirmationProvider (modal + confirm_tool estructurado)
│       ├── provider_status.py   build_provider_status(): panel de proveedores LLM (Fase 12 Definitiva)
│       ├── tray.py              JarvisTray: ícono de bandeja (pystray, Fase 12 Definitiva)
│       ├── hotkey.py            GlobalHotkeyListener: hotkey global (pynput, Fase 12 Definitiva)
│       └── static/
│           ├── index.html       Sidebar + vistas + HUD central
│           ├── style.css        Tema visual, animaciones, glow, partículas, paneles
│           ├── app.js           Puente con pywebview, estados, audio reactivo, chat, modal
│           └── panels.js        Paneles del sidebar (proveedores/estado/memoria/tools/...)
│
│   (app/core/autostart.py — enable/disable/is_autostart_enabled vía winreg, Fase 12 Definitiva)
│
├── tests/                      pytest
├── docs/
│   ├── ARCHITECTURE.md
│   └── ROADMAP.md
├── scripts/
├── data/                       jarvis.db (SQLite, ignorado por git)
├── logs/                       jarvis.log (ignorado por git)
├── JARVIS_VAULT/               Vault de Obsidian (memoria, Fase 6)
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
└── main.py
```

Con la Fase 7, todas las carpetas de la propuesta original (`app/ai/`,
`app/voice/`, `app/tools/`, `app/security/`, `app/memory/`, `app/ui/`) ya
tienen código real detrás — ninguna quedó como carpeta vacía esperando su
fase (regla 31: no generar código/estructura innecesaria). `app/automation/`
(Fase 8) y `app/agents/` (Fase 9) son las únicas carpetas nuevas después de
eso, por el mismo motivo: no existía trabajo real para ellas hasta ahora.

## 4. Componentes de la Fase 1

### 4.1 Configuración (`app/core/config.py`)
- `Settings`: `dataclass` inmutable (`frozen=True`) con todos los valores de
  configuración tipados (proveedor LLM, ruta del vault, wake word, etc.).
- `load_settings()`: lee variables de entorno (via `.env` con `python-dotenv`),
  aplica valores por defecto seguros y devuelve un `Settings`.
- Nunca se registran secretos (API keys) en logs.

### 4.2 Logging (`app/core/logging_setup.py`)
- Logging estructurado: consola (nivel INFO+) y archivo rotativo en
  `logs/jarvis.log` (nivel DEBUG+).
- Formato: `timestamp | nivel | módulo | mensaje`.

### 4.3 Base de datos (`app/database/db.py`)
- SQLite en `data/jarvis.db`.
- Esquema inicial:
  - `audit_log`: registro de auditoría (regla 12) — timestamp, acción,
    herramienta, riesgo, resultado, autorización. Nunca contiene secretos.
  - `conversations`: historial mínimo de conversación (id, rol, contenido,
    timestamp) — base para la memoria temporal de Fase 2/4.
- `init_db()` crea el esquema si no existe (idempotente).

### 4.4 Interfaces (`app/interfaces/`)
Contratos que las fases futuras implementarán. En Fase 1 son solo definiciones
abstractas (`ABC`) sin lógica, para fijar el contrato desde el principio:

- `LLMProvider.generate(messages, tools) -> LLMResponse`
- `SpeechToTextProvider.listen() -> str`
- `TextToSpeechProvider.speak(text: str) -> None`
- `VisionProvider.capture_screen() -> bytes`
- `Tool.execute(**kwargs) -> ToolResult` (con `name`, `description`,
  `risk_level`, `input_schema`)

### 4.5 Entry point (`main.py`)
- Fase 1: carga configuración, inicializa logging y base de datos, imprime un
  resumen de estado.
- Fase 2: además, si hay API key configurada para el proveedor activo
  (`Settings.llm_provider`), instancia el `LLMProvider` correspondiente vía
  `create_llm_provider()` + `ConversationContext` + `JarvisCore` y levanta un
  chat interactivo por consola. Sin API key cae de vuelta al modo solo-estado
  de la Fase 1.
- Fase 3: `python main.py --voice` levanta el mismo `JarvisCore` pero con un
  bucle de voz (`_voice_loop`) en vez del chat de texto — instancia
  `create_stt_provider()` / `create_tts_provider()` y sustituye
  `input()`/`print()` por escuchar (push-to-talk) y hablar la respuesta. Sin
  el flag `--voice` el comportamiento es idéntico a la Fase 2.
- Fase 4: `_build_jarvis_core()` pasa `build_tool_registry()` a `JarvisCore`
  — tanto el modo texto como el modo voz tienen acceso a las mismas tools.
- Fase 5: `_build_jarvis_core()` además arma un `PermissionManager` vía
  `build_permission_manager()` y se lo pasa a `JarvisCore`, y
  `build_tool_registry(include_blocked=settings.enable_blocked_tools)`
  decide si `RunCommandTool` se expone.
- Fase 6: `main()` instancia un `ObsidianVault(settings.obsidian_vault_path)`
  una sola vez y lo comparte: se lo pasa a `build_tool_registry()` (para las
  tools de memoria) y a `_build_system_prompt()`, que le añade al prompt base
  el contenido de `vault.load_user_context()`.
- Fase 7: `python main.py --gui` es un tercer modo, además de texto y
  `--voice`. `_run_gui()` arma un `GuiConfirmationProvider` (en vez del de
  consola), construye el mismo `JarvisCore` con él, y lanza `JarvisWindow` —
  la voz queda siempre disponible dentro de la GUI (no hace falta un flag
  aparte), en paralelo al chat de texto.
- Fase 8: en los tres modos, `main()` arma un `AutomationEngine` vía
  `build_automation_engine()` y lo corre en paralelo — en texto/voz con
  `_run_with_automation_engine()` (una tarea de asyncio más, cancelada al
  salir); en `--gui`, `JarvisWindow` la arranca sola dentro de su propio loop
  de fondo. Cada automatización usa un `JarvisCore` nuevo, construido con
  `AutoDenyConfirmationProvider` en vez del proveedor de confirmación del
  modo activo.
- Fase 9: `_build_jarvis_core()` arma `DelegateToAgentTool` justo después de
  tener `provider`/`tools`/`permissions`, y la agrega al diccionario final de
  tools — los tres modos (texto, voz, GUI) y las automatizaciones ganan la
  capacidad de delegar sin código adicional, porque todos pasan por esta
  misma función.

## 4.6 Cerebro (`app/ai/`) — Fase 2

- **`app/interfaces/llm_provider.py`**: `Message` admite tanto texto plano
  (`content: str`) como turnos de tool calling (`tool_calls` en el turno del
  asistente, `tool_results` en el turno siguiente del usuario). Esto permite
  que `JarvisCore` orqueste el ciclo de tools sin conocer el formato interno
  de ningún proveedor concreto — la traducción a los bloques nativos de cada
  API (tool_use/tool_result, function_call/function_response, tool_calls de
  OpenAI...) ocurre solo dentro de cada `*Provider`.
- **Proveedores** (`app/ai/providers/`): cuatro implementaciones concretas de
  `LLMProvider`, todas intercambiables por configuración:
  - `GoogleProvider` — Google Gemini (SDK `google-genai`).
  - `OpenAICompatibleProvider` — cualquier API que hable el formato de Chat
    Completions de OpenAI; se usa tanto para Groq como para OpenRouter
    (mismo código, solo cambia `base_url`).
  - `AnthropicProvider` — Anthropic/Claude.
  - `factory.create_llm_provider(settings)` instancia la implementación que
    corresponda según `Settings.llm_provider`, sin imports condicionales
    dispersos por el resto del código (ver sección 6).
- **`ConversationContext`** (`app/ai/context.py`): historial de conversación
  en memoria (recortado a un máximo de mensajes) para dar contexto al LLM
  entre turnos. Los turnos con contenido de texto se persisten en
  `conversations` como registro histórico; los turnos de solo tool calling
  no se persisten (evita ruido en la tabla).
- **`JarvisCore`** (`app/ai/jarvis_core.py`): bucle
  `generate → ¿tool_calls? → ejecutar tools → generate → ...` hasta que el
  LLM responde sin pedir más tools o se alcanza un límite de iteraciones. Usa
  la interfaz `Tool` de la Fase 1 vía un diccionario `nombre -> Tool`; en esta
  fase (Fase 2) ese diccionario todavía se pasa vacío desde `main.py` — las
  tools reales llegan en la Fase 4 (`app/tools/`, sección 4.8).

## 4.6.1 Corrección: truncamiento seguro del historial (bug de HTTP 400)

**Síntoma**: tras varios turnos con tool calling, Gemini empezaba a
rechazar todas las conversaciones siguientes con `400 INVALID_ARGUMENT`
("function call turn debe venir después de un turno de usuario o de
respuesta de tool" / "function response turn debe venir inmediatamente
después de un function call turn") — y como el error ocurría *antes* de
poder responder, JARVIS tampoco hablaba por voz ni parecía "reconocer" lo
que se le decía.

**Causa**: `ConversationContext._append` recortaba el historial a
`max_messages` con `messages[-max:]` a lo bruto. Una ronda de tool calling
son siempre dos mensajes consecutivos —`assistant` con `tool_calls` seguido
de `user` con `tool_results`— y ese corte no respetaba esa pareja: si caía
justo en el medio, dejaba un `tool_results` huérfano al principio de la
ventana (su `tool_calls` quedaba afuera), o un `tool_calls` huérfano al
principio (sin ningún turno de usuario antes que lo justifique, aunque su
propia respuesta siguiera intacta justo después). Ambas formas violan
reglas distintas que Gemini exige para tool calling, y una vez que el
historial quedaba en ese estado, se mantenía roto el resto de la sesión.

**Solución** (`app/ai/conversation_validator.py`):

- **`sanitize_messages(messages)`**: repara el historial descartando
  mensajes desde el principio de la lista mientras sigan siendo parte de
  una ronda de tool calling (tengan `tool_calls` o `tool_results`), hasta
  llegar a un mensaje normal. Cubre las dos formas de corrupción en un solo
  bucle (la segunda cae en cascada de la primera: al descartar un
  `tool_calls` huérfano, su `tool_results` que lo seguía queda huérfano a
  su vez). `ConversationContext._append` la usa después de cada recorte —
  el fix real, en el punto donde se introducía el problema.
- **`validate_messages(messages)`**: segunda barrera, en
  `JarvisCore.think()`, justo antes de llamar al proveedor. Detecta
  `tool_calls` sin `tool_results` (o viceversa), ids que no coinciden,
  `tool_calls` como primer mensaje o precedido por otro turno del asistente
  (en vez de uno de usuario), y mensajes completamente vacíos. Si después
  de `sanitize_messages` todavía queda algo inválido —no debería pasar en
  uso normal, pero sí ante un bug distinto—, `JarvisCore` lanza
  `ConversationValidationError` con el detalle exacto en vez de mandarle el
  historial roto a un proveedor real y obtener un 400 críptico.

No se tocó `DEFAULT_MAX_MESSAGES` (sigue en 40): el problema nunca fue el
tamaño del límite, sino que el recorte no respetaba las unidades lógicas de
la conversación.

Verificado con Gemini real: conversación normal, múltiples tools distintas
en una misma conversación, y una conversación forzada a superar el límite
de historial repetidas veces (con `max_messages` chico a propósito) — cero
HTTP 400, historial siempre estructuralmente válido, y JARVIS sigue
respondiendo (por texto y por voz, con TTS real) después de cada recorte.

## 4.7 Voz (`app/voice/`) — Fase 3

- **`PushToTalkRecorder`** (`app/voice/push_to_talk.py`): graba del
  micrófono (`sounddevice`, 16 kHz mono — la tasa que espera Whisper)
  mientras se mantiene presionada una tecla (`pynput`). No depende de que la
  ventana de JARVIS tenga foco: usa un hook de teclado global.
- **`WhisperSTTProvider`** (`app/voice/stt/whisper_provider.py`): implementa
  `SpeechToTextProvider` sobre `faster-whisper` (Whisper vía CTranslate2,
  corre en CPU local). `listen()` bloquea hasta que `PushToTalkRecorder`
  captura audio, y transcribe en un hilo aparte (`asyncio.to_thread`) para no
  bloquear el loop de asyncio. El modelo se descarga una sola vez la primera
  ejecución; después funciona sin conexión.
- **`SapiTTSProvider`** (`app/voice/tts/sapi_provider.py`): implementa
  `TextToSpeechProvider` sobre Windows SAPI5 (`pyttsx3`), 100% local. Elige
  automáticamente una voz instalada que coincida con `STT_LANGUAGE` (ej.
  "Microsoft Helena" para español) si existe; si no, usa la voz por defecto
  del sistema. Crea un engine nuevo por cada `speak()` — reusar una sola
  instancia entre llamadas desde `asyncio.to_thread` es propenso a bloqueos
  con el driver SAPI5.
- **`app/voice/factory.py`**: mismo patrón que `app/ai/providers/factory.py`
  — `create_stt_provider(settings)` / `create_tts_provider(settings)`
  seleccionan la implementación según `Settings.stt_provider` /
  `Settings.tts_provider`. `create_tts_provider` soporta `"local"`
  (`SapiTTSProvider`) y `"edge"` (`EdgeTTSProvider`, default); el resto de
  la base de código nunca importa `faster_whisper`, `pyttsx3` ni `edge_tts`
  directamente.
- **`EdgeTTSProvider`** (`app/voice/tts/edge_provider.py`, agregado después
  de la Fase 3): sintetiza con las voces neuronales de Microsoft Edge
  (`edge-tts`, gratis, sin API key, necesita internet) — mucho más
  naturales que SAPI5. Reproduce el mp3 resultante con el Media Control
  Interface de Windows (`winmm` vía `ctypes`) en vez de sumar una
  dependencia de audio nueva solo para reproducir un archivo.
- **`ContinuousListener`** (`app/voice/continuous_listener.py`, agregado
  después de la Fase 3): alternativa al push-to-talk para cuando la tecla
  configurada no funciona (hooks de teclado global bloqueados, conflicto
  con otra app). Usa un umbral de energía simple como VAD (sin dependencias
  nuevas): graba una frase completa (voz seguida de silencio) sin necesitar
  ninguna tecla. `app/voice/wake_word.py` (`extract_command`,
  `is_greeting_only`) decide, sobre el texto ya transcripto por Whisper, si
  la frase contiene la wake word (`Settings.wake_word`, ya existía desde la
  Fase 3 pero no se usaba hasta ahora) y si lo que sigue es un comando real
  o solo un saludo.

## 4.8 Herramientas (`app/tools/`) — Fase 4

- **Tools concretas**: `OpenAppTool`/`CloseAppTool`/`ListRunningAppsTool`
  (`apps.py`, vía `os.startfile` y `psutil`), `ListWindowsTool`/
  `WindowActionTool` (`windows.py`, vía `pygetwindow`), `ReadFileTool`/
  `WriteFileTool`/`ListDirectoryTool` (`files.py`), `SystemInfoTool`
  (`system.py`, vía `psutil`) y `RunCommandTool` (`terminal.py`, PowerShell).
  Todas implementan `Tool` (`app/interfaces/tool.py`) con un `risk_level`
  honesto según lo que hacen.
- **`RunCommandTool` es `risk_level = RiskLevel.BLOCKED`**: ejecuta
  PowerShell arbitrario, equivalente a control total del sistema. El enum
  `RiskLevel` ya documentaba desde la Fase 1 que `BLOCKED` significa
  "bloqueada por defecto" — sin un `PermissionManager` (Fase 5) que pueda
  pedir confirmación antes de ejecutarla, no se expone al LLM todavía.
- **`registry.build_tool_registry()`**: arma el diccionario
  `nombre -> Tool` que recibe `JarvisCore`, filtrando las tools `BLOCKED`.
  Es el único punto donde se decide qué tools ve el LLM — `main.py` no
  construye la lista a mano.
- **Deliberadamente fuera de esta fase**: `DeleteFileTool` (el ejemplo
  canónico de riesgo `HIGH` en el propio enum) y cualquier confirmación
  antes de ejecutar tools MEDIUM/HIGH — ambas cosas eran trabajo de la
  Fase 5 (sección 4.9).

## 4.9 Seguridad (`app/security/`) — Fase 5

- **`PermissionManager`** (`permissions.py`): único punto de decisión sobre
  si una tool se ejecuta, según su `risk_level`. `SAFE`/`LOW` pasan directo;
  `MEDIUM` pide confirmación si `Settings.confirm_medium_risk` está activo
  (default `true`); `HIGH` siempre pide confirmación; `BLOCKED` pide
  confirmación con una advertencia más fuerte (solo llega ahí si el registro
  la incluyó explícitamente — ver más abajo).
- **`ConsoleConfirmationProvider`** (`confirmation.py`): la confirmación es
  siempre por texto en consola, en modo texto y en modo voz por igual —
  reconocer "sí"/"no" por voz es ambiguo, y push-to-talk ya obliga al usuario
  a estar frente al teclado. Cualquier fallo de entrada (Ctrl+C, EOF) se
  resuelve como "no autorizado": nunca hay un default inseguro.
- **`AuditLogger`** (`audit.py`): escribe en la tabla `audit_log` (existe
  desde la Fase 1, sin necesitar migraciones) cada intento de ejecución —
  autorizado o no, con su resultado. Se audita *toda* ejecución de tool, no
  solo las que pidieron confirmación.
- **`JarvisCore._execute_tool`**: si hay un `permission_manager` configurado,
  antes de llamar a `tool.execute()` le pregunta si está autorizada; si el
  usuario la niega, el LLM recibe un `ToolResult` de error explicando que fue
  el usuario quien la negó (el system prompt le pide no insistir). Sea cual
  sea el desenlace, se registra en el audit log.
- **Desbloqueo explícito de `RunCommandTool`**: con `PermissionManager` ya
  implementado, `build_tool_registry(include_blocked=True)` (vía
  `ENABLE_BLOCKED_TOOLS=true`) puede exponer tools `BLOCKED` al LLM — pero
  cada ejecución sigue pidiendo confirmación explícita. El default sigue
  siendo `false`: "bloqueada por defecto" (Fase 1) es el punto de partida, no
  una limitación técnica que ya no aplique.
- **`app/security/factory.py`**: mismo patrón que los demás factories —
  `build_permission_manager(settings)` arma el `PermissionManager` con sus
  dependencias concretas.

## 4.10 Memoria (`app/memory/`, `app/tools/memory.py`) — Fase 6

- **`ObsidianVault`** (`app/memory/vault.py`): motor de lectura/escritura/
  búsqueda sobre `JARVIS_VAULT/`. Cada nota es un `.md` con frontmatter YAML
  (`tipo`, `creado`, `actualizado`) organizado por las categorías fijadas en
  la Fase 1 (`CATEGORIES`). `save_note` preserva `creado` al actualizar una
  nota existente; `search_notes` es búsqueda por texto (substring,
  case-insensitive) sobre título + contenido de todas las categorías — no
  hay embeddings ni vector store, es "búsqueda" en el sentido literal del
  roadmap, no búsqueda semántica.
- **Tools de memoria** (`app/tools/memory.py`): `SaveNoteTool` (`MEDIUM`,
  mismo nivel que `WriteFileTool`), `ReadNoteTool`/`ListNotesTool`/
  `SearchNotesTool` (`SAFE`, de solo lectura). A diferencia de las tools de
  la Fase 4, estas reciben un `ObsidianVault` por constructor — no son
  stateless, dependen de dónde vive el vault configurado.
- **Memoria "inteligente"**: `ObsidianVault.load_user_context()` concatena
  las notas de `Usuario/` y `Preferencias/` (las dos categorías pensadas
  para "quién es el usuario", no para contenido de trabajo) y `main.py` las
  antepone al system prompt en cada arranque — JARVIS parte ya sabiendo
  eso, sin gastar un tool call en preguntárselo a sí mismo. El resto de
  categorías se descubren solo bajo demanda vía `buscar_notas`/`leer_nota`.
- **`app/tools/registry.py`**: `build_tool_registry()` pasó a recibir un
  `ObsidianVault` como parámetro obligatorio — es la primera dependencia de
  una tool que no es un simple booleano de configuración, así que el
  registro ya no puede construirse sin conocer dónde vive el vault.

## 4.11 Interfaz (`app/ui/`) — Fase 7

- **HUD** (`static/index.html` + `style.css` + `app.js`): interfaz gráfica
  sin frameworks — HTML/CSS/JS planos servidos vía `file://` y renderizados
  por WebView2 (Edge Chromium, incluido en Windows 10/11). Un núcleo circular
  animado con anillos, glow y un campo de partículas en `<canvas>` cambia de
  color y velocidad según el estado (`--state-color` como variable CSS,
  conmutada agregando una clase `state-X` a `<body>`); panel de "consola"
  con el historial de la conversación; panel lateral de solo lectura con la
  configuración activa; modal para las confirmaciones de la Fase 5.
- **`JarvisWindow`** (`window.py`): capa de orquestación entre la ventana de
  `pywebview` y `JarvisCore` — no reimplementa lógica de negocio, la
  reutiliza. `run()` crea la ventana y le pasa `_start_backend` a
  `webview.start()`, que pywebview ejecuta en un **hilo de fondo** mientras
  el hilo principal corre el loop nativo de la ventana. `_start_backend`
  crea ahí un `asyncio.new_event_loop()` persistente (`run_forever()`), y
  todo lo que necesita async (`JarvisCore.think()`, STT, TTS, confirmaciones)
  vive en ese loop. Los eventos de la UI (texto enviado, respuesta de un
  modal) llegan desde el hilo del bridge de pywebview y se agendan en el
  loop de fondo vía `asyncio.run_coroutine_threadsafe`; las actualizaciones
  hacia la UI (cambios de estado, mensajes nuevos) van por
  `window.evaluate_js(...)`, que empaqueta un evento como JSON y llama a
  `window.jarvisUI.dispatch(evento, payload)` en el lado JS.
- **Voz integrada, no un modo aparte**: si hay STT configurado,
  `_start_backend` lanza `_voice_loop()` como una tarea de fondo del mismo
  loop — corre en paralelo al chat de texto, no en vez de él (a diferencia
  del modo consola, donde texto y `--voice` son mutuamente excluyentes).
  Usa `PushToTalkRecorder.wait_for_key_press()` /`.record_while_held()` por
  separado (en vez de `WhisperSTTProvider.listen()`, que las combina en una
  sola llamada) para poder mostrar "esperando la tecla" (`ready`) y
  "grabando" (`listening`) como dos estados visuales distintos.
- **`GuiConfirmationProvider`** (`gui_confirmation.py`): mismo contrato
  `confirm(message) -> bool` que `ConsoleConfirmationProvider` (Fase 5), para
  que `PermissionManager` no sepa ni le importe si está hablando con una
  consola o una ventana. Se construye sin `window`/`loop` (`PermissionManager`
  se arma antes de que la ventana exista) y se conecta después vía
  `attach()`, una vez que `_start_backend` corrió. `confirm()` crea un
  `asyncio.Future`, le pide a la UI que muestre el modal, y lo espera sin
  bloquear ningún hilo; `resolve()` (invocado desde el hilo del bridge JS
  cuando el usuario hace clic) usa `call_soon_threadsafe` para completar el
  future de forma segura entre hilos.
- **`app/security/factory.py`**: `build_permission_manager()` gana un
  parámetro `confirmation` opcional — `None` usa
  `ConsoleConfirmationProvider` (consola/voz), un `GuiConfirmationProvider`
  lo sustituye para el modo `--gui`. Mismo `PermissionManager`, misma
  política de riesgo, distinta forma de preguntar.
- **Botón de micrófono / activación por voz** (agregado después de la Fase
  7): además del bucle de push-to-talk (`_voice_loop`), `JarvisWindow` corre
  un segundo bucle, `_wake_word_loop`, que solo graba cuando
  `toggle_listening()` (llamado desde el botón 🎙 de la UI, vía `_Api`) lo
  activa. Usa `ContinuousListener` en vez de `PushToTalkRecorder` — sin
  tecla, con `extract_command`/`is_greeting_only` (`app/voice/wake_word.py`)
  decidiendo si el usuario dijo "jarvis" y qué sigue. Un `asyncio.Lock`
  (`_mic_lock`) evita que push-to-talk y escucha continua graben del
  micrófono al mismo tiempo si el usuario usa ambos modos.

## 4.12 Automatización (`app/automation/`) — Fase 8

- **`Automation`** (`models.py`): `dataclass` inmutable — no tiene lógica
  propia, es el registro que el resto del subsistema lee/escribe.
- **`triggers.py`**: los triggers son strings simples, no un DSL de cron —
  `daily@HH:MM`, `every:Nm`/`every:Nh`, `once:ISO_DATETIME`.
  `validate_trigger()` rechaza formatos inválidos al crear la automatización
  (falla rápido, con un mensaje claro, en vez de fallar en silencio la
  primera vez que el motor la revisa); `is_due(trigger, last_run, now)` es
  pura (sin I/O) para que sea trivial de testear con distintos `now`
  simulados. Gana el parámetro `run_on_first_check` (default `True`,
  configurable vía `Settings.automation_run_on_first_check` /
  `AUTOMATION_RUN_ON_FIRST_CHECK`, default `false` a nivel de producto):
  decide si una automatización que nunca corrió se "pone al día" apenas se
  detecta (ej. un `every:30m` recién creado disparándose de inmediato, o un
  `daily@08:00` recuperándose apenas arranca JARVIS aunque ya haya pasado
  la hora) o si espera a su próxima ocurrencia normal. No afecta a
  `once:` — no tiene una "próxima vez" a la que esperar.
- **`storage.py`**: adapta `Automation` a/desde `Note` usando la categoría
  `Automatizaciones/` de `ObsidianVault` que ya existía desde la Fase 1 — no
  hay una tabla nueva en SQLite ni un formato de archivo propio. Esto
  significa que las automatizaciones son notas de Obsidian editables a mano
  como cualquier otra: el usuario puede abrir el vault y desactivar o borrar
  una sin pasar por JARVIS.
- **`AutomationEngine`** (`engine.py`): `run_forever()` hace polling cada
  `Settings.automation_check_interval_seconds` — no hay un scheduler de
  verdad (APScheduler, cron del sistema) porque el volumen esperado
  (automatizaciones personales, no un backend con miles de jobs) no lo
  justifica. Cada disparo:
  1. Construye un `JarvisCore` **nuevo** vía `core_factory` — aislado del
     chat en vivo y de cualquier otra automatización, así una conversación
     larga por voz no contamina (ni es contaminada por) lo que hace una
     automatización en paralelo.
  2. Le antepone al prompt original la fecha/hora/día de la semana en
     español, para que condiciones como "solo si es lunes" funcionen sin que
     el usuario tenga que decírselo cada vez.
  3. Envuelve la ejecución en un `try/except` amplio: un error (LLM caído,
     tool que lanza una excepción) se convierte en un resultado de error en
     vez de tumbar el loop — y de todas formas actualiza `last_run`, para
     que una automatización rota no reintente en bucle cerrado cada
     `AUTOMATION_CHECK_INTERVAL` segundos.
  4. Llama a `self.on_result(automation, resultado)` si está seteado —
     atributo público y mutable a propósito, para que `JarvisWindow`
     (Fase 7) pueda conectarlo después de construir el engine, el mismo
     problema de orden de construcción que ya resolvió
     `GuiConfirmationProvider.attach()`.
- **`AutoDenyConfirmationProvider`** (`app/security/confirmation.py`):
  implementa el mismo contrato `confirm(message) -> bool` que
  `ConsoleConfirmationProvider`/`GuiConfirmationProvider`, pero siempre
  devuelve `False` — no hay nadie frente a la pantalla para que una
  automatización le pida permiso. Esto no le quita capacidad real a las
  automatizaciones: tools `SAFE`/`LOW` (consultar, buscar notas, listar) se
  siguen ejecutando directo vía el mismo `PermissionManager` de la Fase 5;
  solo lo que pediría confirmación en un chat en vivo queda bloqueado aquí.
- **Tools de automatización** (`app/tools/automation.py`):
  `CreateAutomationTool` (`MEDIUM` — crear una automatización es una acción
  con efecto persistente, como `guardar_nota`), `ListAutomationsTool`
  (`SAFE`), `ToggleAutomationTool` (`LOW` — activar/desactivar no borra
  nada, es reversible). Le dan a JARVIS la capacidad de gestionar sus
  propias automatizaciones desde la conversación, reusando
  `build_tool_registry()`/`PermissionManager`/`audit_log` sin cambios
  estructurales.
- **Integración con `JarvisWindow`** (Fase 7): `automation_engine` es un
  parámetro opcional del constructor; si se pasa, se conecta
  `engine.on_result = self._handle_automation_result` de inmediato (antes de
  que exista ventana o loop, igual que `GuiConfirmationProvider`), y
  `_start_backend` agenda `engine.run_forever()` como una tarea más una vez
  que el loop de fondo existe. `_handle_automation_result` empuja el
  resultado a la UI como un mensaje de rol `"automation"` (visualmente
  distinto del chat del usuario) y lo lee por voz si hay TTS configurado.

## 4.13 Agentes especializados (`app/agents/`, `app/tools/agents.py`) — Fase 9

- **`AgentSpec`** (`specs.py`): registro estático (`AGENT_SPECS`) de cuatro
  agentes — no hay un mecanismo para registrar agentes en tiempo de
  ejecución, a propósito: son parte del diseño de JARVIS, no un plugin
  system. Cada `AgentSpec` es solo datos (`id`, `name`, `description`,
  `system_prompt`, `tool_names`) — no tiene lógica propia, la ejecuta
  `DelegateToAgentTool`.
- **Reparto de tools por especialidad**: los cuatro agentes (CodingAgent,
  ResearchAgent, FileAgent, SystemAgent) no introdujeron ninguna tool nueva
  de dominio — reparten acceso a las que ya existían desde las Fases 4, 6 y
  8 (archivos, terminal, memoria, apps/ventanas/sistema) según
  `tool_names`. Esto evita duplicar lógica de negocio: "ser CodingAgent" es
  tener acceso a `leer_archivo`/`escribir_archivo`/`listar_carpeta`/
  `ejecutar_comando` y una persona distinta, no una implementación
  independiente de "leer archivo".
- **`DelegateToAgentTool`** (`app/tools/agents.py`, tool `delegar_tarea`):
  el punto donde vive toda la lógica de la fase.
  - **Aislamiento**: cada delegación construye un `JarvisCore` nuevo con su
    propio `ConversationContext` — el agente delegado no ve el historial de
    la conversación en curso (recibe solo `system_prompt` del `AgentSpec` +
    la tarea, concatenados como un único mensaje de usuario), y lo que hace
    no contamina el contexto del agente que delegó. Mismo patrón de
    aislamiento que ya usa `AutomationEngine` (Fase 8) para cada disparo.
  - **Reutilización, no duplicación**: a diferencia de las automatizaciones
    (que usan `AutoDenyConfirmationProvider` porque no hay nadie presente),
    `DelegateToAgentTool` recibe el **mismo** `LLMProvider` y
    `PermissionManager` que ya tiene el `JarvisCore` que delega — no crea un
    cliente de API nuevo ni cambia la política de riesgo. Delegar es una
    decisión de enrutamiento (`risk_level = SAFE`); el riesgo real sigue
    evaluándose tool por tool, exactamente donde ya se evaluaba desde la
    Fase 5.
  - **Filtrado real, no solo descriptivo**: `tools_del_agente` sale de
    intersectar `self._tools` (lo que el `JarvisCore` que delega ya tiene —
    que a su vez ya respeta `ENABLE_BLOCKED_TOOLS`) con `spec.tool_names`.
    Un agente nunca puede llamar una tool fuera de esa intersección porque
    directamente no está en el diccionario que recibe su `JarvisCore` — no
    es una restricción que el LLM deba "decidir respetar".
  - **Sin delegación anidada**: ningún `AgentSpec.tool_names` incluye
    `"delegar_tarea"`, así que un agente especializado no puede a su vez
    delegar — la profundidad de la cadena está acotada a un nivel por
    construcción, no por un límite numérico que haya que mantener.
- **`main.py`**: `delegar_tarea` no vive en `build_tool_registry()` como el
  resto de las tools (esa función solo depende del `vault`) — se agrega en
  `_build_jarvis_core()`, el único lugar donde ya están disponibles
  `provider`, `tools` y `permissions` juntos.

## 4.14 Multi-Model Intelligence (`app/ai/routing/`) — Fase 10

Ver [MULTI_MODEL_ARCHITECTURE.md](MULTI_MODEL_ARCHITECTURE.md) para el
detalle completo (motivación, diagramas, configuración, troubleshooting).
Resumen:

- **`ModelRouter`** implementa `LLMProvider` — para `JarvisCore` es un
  proveedor más (Dependency Inversion, sección 2). Internamente clasifica
  la tarea (`task_types.py`, heurística por palabras clave, sin llamar a
  un LLM para clasificar), rankea los proveedores configurados por
  capacidad confirmada (`capabilities.py`) + salud reciente
  (`health.py`) + `AI_COST_MODE`, y hace fallback al siguiente si el
  elegido falla (`errors.py` normaliza las excepciones de cada SDK),
  hasta `MAX_PROVIDER_ATTEMPTS=4` proveedores distintos.
- **NVIDIA NIM** se integró como proveedor opcional tras una auditoría real
  (`NVIDIA_EVALUATION.md`) — es la misma clase `OpenAICompatibleProvider`
  que ya usan Groq/OpenRouter (la API de NVIDIA es OpenAI-compatible), con
  `cost_status="unknown"` (límites no publicados oficialmente), por lo que
  queda fuera de la selección automática en `AI_COST_MODE=free_only` salvo
  que el usuario lo ponga como primario explícitamente.
- **`main.py`**: `_build_jarvis_core()` arma el router con
  `build_all_configured_providers()` en vez de un único proveedor — todos
  los modos (texto, voz, GUI, automatizaciones, agentes delegados) lo usan
  por igual, sin código especial en ninguno. `python main.py --providers`
  es el diagnóstico de qué está configurado, sin tráfico de red.

## 4.15 Visión (`app/vision/`, `app/tools/vision.py`) — Fase 11

- **`ScreenCapture`** (`app/vision/capture.py`) implementa `VisionProvider`
  (`app/interfaces/vision_provider.py`) — definida desde la Fase 1 como
  parte del contrato original, sin implementación hasta esta fase.
  `capture_screen()` usa Pillow (`ImageGrab.grab()`), 100% local, sin
  binario externo ni dependencia de red.
- **Sin OCR tradicional, a propósito**: en vez de un motor de OCR (que solo
  reconoce caracteres, típicamente atado a un binario externo como
  Tesseract), JARVIS le manda la captura directamente a un modelo
  multimodal — entiende contexto, elementos de UI, relaciones visuales,
  además de texto. Es la misma filosofía que ya regía la búsqueda de la
  Fase 6 ("por palabra clave, no semántica, porque no hacía falta más"),
  aplicada al revés: acá sí hacía falta más que reconocer caracteres, y ya
  existía la infraestructura multi-modelo de la Fase 10 para dárselo sin
  agregar una dependencia nueva de visión por computadora.
- **`Message.images: list[bytes]`** (`app/interfaces/llm_provider.py`): la
  única extensión a la interfaz central de la Fase 2 — cada `*Provider`
  traduce las imágenes a su propio formato de wire (`types.Part.from_bytes`
  para Gemini, bloque `image` en base64 para Anthropic, `image_url` con
  data URI para el formato OpenAI-compatible), verificado contra los SDKs
  instalados en vez de asumido.
- **`ScreenAnalysisTool`** (`app/tools/vision.py`, tool `analizar_pantalla`,
  riesgo `MEDIUM`): captura, arma un `Message` con la imagen, y llama
  directo al mismo `LLMProvider` (el `ModelRouter` de la Fase 10) que ya
  tiene el `JarvisCore` que la construye — mismo patrón que
  `DelegateToAgentTool` (Fase 9): no crea un cliente de API aparte. El
  resultado pasa por `SecretScanner` (Fase 9.5) antes de devolverse.
- **El router detecta VISION por la imagen, no por texto**:
  `classify_task_from_messages()` (`app/ai/routing/task_types.py`) mira
  primero si el mensaje trae `images` — de ser así, la tarea es
  `TaskType.VISION` sin importar las palabras usadas, una señal mucho más
  confiable que cualquier heurística de palabras clave. Combinado con el
  ranking por capacidad de la Fase 10 (`vision=True` en Google, no en
  Groq/OpenRouter/NVIDIA), un pedido de análisis de pantalla llega siempre
  a un proveedor que efectivamente puede procesarlo.
- **`conversation_validator.py`**: el chequeo de "mensaje vacío" ahora
  también considera `images` — un mensaje de solo-imagen ya no se marca
  incorrectamente como inválido.

## 4.16 Offline (`app/ai/routing/router.py`, `app/ai/jarvis_core.py`) — Fase 12

- **Backend local: Ollama**, elegido explícitamente por el usuario entre
  Ollama, `llama-cpp-python` embebido, o solo modo degradado sin modelo
  local. Expone un endpoint OpenAI-compatible en `localhost:11434`, así que
  se integra reutilizando `OpenAICompatibleProvider` — sin cliente nuevo,
  igual que NVIDIA en la Fase 10. Se gatilla por `Settings.ollama_enabled`
  (booleano), no por una API key: no necesita ninguna, corre 100% local.
- **Hallazgo real, no asumido**: `GET /api/tags` de Ollama reporta
  `"capabilities": ["completion", "tools"]` para el modelo instalado
  (`mistral:latest`), pero una llamada real a `POST /v1/chat/completions`
  con un array `tools` no produjo un `tool_calls` estructurado — el modelo
  alucinó texto con forma de llamada a función en vez de usar el mecanismo
  real (`finish_reason="stop"`). `capabilities.py` registra
  `tool_calling=False` para Ollama pese a lo que dice su propio catálogo:
  la etiqueta del proveedor no es una fuente confiable sin verificarla con
  una llamada real, el mismo principio que ya regía el resto del
  `CAPABILITY_REGISTRY` desde la Fase 10.
- **El router retira `tools` de proveedores sin tool calling confirmado**:
  `ModelRouter._try_provider()` consulta `get_capability(provider_id)`
  antes de llamar a `provider.generate()` — si `tool_calling=False`, manda
  `tools=None` en vez del schema completo. Evita la alucinación de forma
  sistemática, para cualquier proveedor futuro que tenga el mismo problema,
  no solo para Ollama.
- **Modo degradado en `JarvisCore.think()`**: cuando el `ModelRouter` agota
  todos los candidatos (incluido Ollama, si está habilitado) y lanza
  `ProviderUnavailableError`, `think()` ya no deja que la excepción
  interrumpa la conversación — responde con un mensaje claro en español y
  lo persiste en el historial como cualquier otra respuesta. El catch es
  específico de `ProviderUnavailableError`; `ConversationValidationError`
  (bug real de historial corrupto, Fase 9.5) sigue propagándose sin
  cambios — modo degradado cubre "no hay proveedor disponible", no
  "silenciar cualquier error".
- **Sin cambios a la interfaz `LLMProvider`**: al igual que el `ModelRouter`
  de la Fase 10, Ollama es un `LLMProvider` más desde el punto de vista de
  `JarvisCore` — cero líneas nuevas en `jarvis_core.py` para poder *usarlo*
  (las dos líneas que sí cambiaron ahí son el catch de modo degradado, un
  comportamiento nuevo, no una adaptación a Ollama específicamente).
- Verificado en vivo contra el Ollama real instalado en esta máquina: (1)
  responde normalmente sin `tools`; (2) con un schema de `tools` de por
  medio, el router lo retira antes de llamar al proveedor y Ollama responde
  en texto plano, sin alucinar un tool call; (3) con un proveedor en la
  nube roto y Ollama como fallback, el `ModelRouter` cae a Ollama
  automáticamente; (4) sin ningún proveedor disponible, `JarvisCore.think()`
  devuelve el mensaje de modo degradado y lo deja en el historial.

## 4.17 Desktop App (`app/ui/`, `app/core/autostart.py`) — Fase 12 Definitiva

Extiende la GUI de la Fase 7 (pywebview) en vez de reemplazarla — mismo
puente Python↔JS (`_push`/`evaluate_js` y `window.pywebview.api`), mismo
loop de asyncio de fondo en `JarvisWindow`.

- **Estados como objeto, no string**: `_set_state(name, detail=None)`
  manda `{"name", "detail"}` — permite estados nuevos `executing` (con el
  nombre de la tool) y `vision` (activado por el nombre de tool
  `analizar_pantalla`, sin que `JarvisCore` sepa nada de visión) y agrega
  un estado `error` real (antes las excepciones volvían silenciosamente a
  `idle`).
- **`JarvisCore.on_tool_start`/`on_tool_finished`**: callbacks públicos
  opcionales, `None` por defecto — mismo patrón que
  `AutomationEngine.on_result`. `on_tool_start` se dispara después de
  `PermissionManager.authorize()` y antes de `tool.execute()`, así una tool
  denegada nunca dispara el estado "ejecutando"; `on_tool_finished` se
  dispara después, con éxito/contenido. Desde la migración a
  `ApplicationController` (sección 4.18), quien los conecta es el
  controller, no `JarvisWindow` directamente.
- **Audio real, no decorativo**:
  - Escucha: `PushToTalkRecorder`/`ContinuousListener` ya calculaban RMS
    para el VAD y lo descartaban — ahora un `on_level` opcional lo expone
    por frame; `JarvisWindow` lo autolimita a ~20fps y lo empuja como
    evento `micLevel`.
  - Habla: `EdgeTTSProvider` reescrito para pedirle a `edge_tts.Communicate`
    `boundary="WordBoundary"` explícito (el default de la librería es
    `SentenceBoundary`) y usar `.stream()` en vez de `.save()` — junta el
    audio y guarda los eventos de límite de palabra (`offset`/`duration`
    llegan en ticks de 100ns, verificado en vivo: dividir por 10.000.000
    da segundos). La reproducción usa MCI sin `wait` y reproduce ese
    cronograma contra el reloj de pared, llamando a `on_word(palabra)` en
    cada una — un pulso por palabra realmente hablada, no aleatorio, pero
    tampoco análisis de amplitud de la señal (decodificar el audio
    agregaría una dependencia nueva). `SapiTTSProvider` usa el evento real
    `'started-word'` de `pyttsx3`, que sí es un evento genuino del driver
    SAPI5, no un cronograma replayado.
- **Confirmaciones estructuradas**: `PermissionManager.authorize()` hace
  duck typing sobre `self._confirmation` — si tiene `confirm_tool(...)`
  (como `GuiConfirmationProvider`, Fase 12 Definitiva) le manda
  `tool_name`/`risk_level`/`risk_label`/`details`/`parameters` por
  separado; si no (como `ConsoleConfirmationProvider`/
  `AutoDenyConfirmationProvider`), sigue con el string aplanado de
  siempre, sin cambios.
- **`app/ui/provider_status.py`**: `build_provider_status(settings, router)`
  reusa `build_all_configured_providers()` y `ModelRouter.status_report()`
  (Fase 10) — no agrega llamadas de red propias, salvo un probe local
  acotado a Ollama (`GET localhost:11434/api/tags`, timeout 0.3s) y solo
  cuando su estado en el router sigue `UNKNOWN`. `HealthStatus.PENDING_VALIDATION`
  (nuevo, puramente de presentación) distingue "NVIDIA configurado pero
  nunca llamado en vivo" de un `UNKNOWN` genérico.
- **`app/ui/tray.py`** (`pystray`, nueva dependencia): ícono generado en
  memoria con Pillow (sin agregar un `.ico` binario al repo). Minimizar en
  vez de cerrar vía `window.events.closing += handler` (pywebview 6.2.1:
  `Event.__iadd__`, un handler que devuelve `False` cancela el cierre
  real).
- **`app/ui/hotkey.py`** (`pynput.keyboard.GlobalHotKeys`, ya era
  dependencia): `Ctrl+Alt+J` por defecto, dispara la misma escucha
  continua que ya usa el botón de micrófono.
- **Cierre ordenado**: `JarvisWindow._background_tasks` trackea cada tarea
  programada (voz, wake word, motor de automatizaciones);
  `shutdown()` las cancela, para el hotkey y la bandeja, y detiene el
  loop — antes de esta fase, cerrar la ventana abandonaba esas tareas sin
  cancelarlas.
- **`app/core/autostart.py`** (`winreg`, `HKCU\...\Run` — por-usuario, sin
  admin, reversible): `enable_autostart`/`disable_autostart`/
  `is_autostart_enabled`, con `root`/`key_path` inyectables para que los
  tests apunten a una subclave descartable en vez de la `Run` real del
  usuario.
- **Paneles del sidebar** (`_Api.get_system_status`/`get_hardware_metrics`/
  `get_tools`/`get_memory_summary`/`get_automations`/`toggle_automation`/
  `get_agents`): todos envuelven servicios ya existentes
  (`ObsidianVault.list_notes`, `list_automations`, el registro estático
  `AGENT_SPECS`, `psutil`) — ninguno inventa datos; lo que no se puede
  obtener honestamente (GPU%) se muestra como `N/A`.

## 4.18 Application Layer — `ApplicationController`/`EventBus`/`StateMachine`
(`app/application/`) — Migración a Desktop Architecture

Capa de coordinación entre la GUI y el cerebro, agregada para que
`JarvisWindow` deje de llamar a `JarvisCore`/Voice/Vision directamente y se
convierta en una capa de presentación pura. No reemplaza nada de lo
construido en fases anteriores — envuelve `JarvisCore` (que sigue siendo
el mismo objeto, con su `ConversationContext`, `PermissionManager` y
`ModelRouter` de siempre) sin duplicar su lógica.

```text
GUI (JarvisWindow) ──┐
Bandeja (tray.py) ────┼──► ApplicationController ──► JarvisCore ──► ModelRouter
Hotkey (hotkey.py) ──┘              │                    │            │
                                    │                    │      Gemini/Groq/OpenRouter/
                                    │              PermissionManager    NVIDIA/Ollama/Anthropic
                                    ▼              (permisos/riesgo/
                                EventBus            auditoría, sin
                                    │                cambios)
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
              JarvisWindow    (futuros consumidores: notificaciones nativas,
              (suscriptor)     un cliente móvil que comparta el mismo bus, etc.)
```

- **`app/application/state.py` — `JarvisState`/`StateMachine`**: única
  fuente de verdad del estado (`IDLE`, `LISTENING`, `THINKING`,
  `EXECUTING_TOOL`, `VISION`, `SPEAKING`, `ERROR`, `OFFLINE`). Las
  transiciones válidas están explícitas en una tabla (`_ALLOWED`); pedir
  una transición no permitida lanza `ValueError` en vez de dejar que el
  estado quede inconsistente. `JarvisWindow` ya no decide ni valida
  estados — solo traduce el `JarvisState` que le llega a la etiqueta que
  ya entendía el frontend (`_STATE_MAP`).
- **`app/application/events.py` — `EventBus`**: bus síncrono, thread-safe
  (`RLock`), independiente de pywebview/HTML/JS/cualquier toolkit gráfico
  — se podría reusar tal cual para un cliente distinto (ver Fase 13,
  sección 7). `publish()` corre los callbacks del tipo de evento más los
  suscriptos a `"*"`.
- **`app/application/controller.py` — `ApplicationController`**: puerta
  única de la GUI hacia JARVIS.
  - `send_message(text, speak=False)`: orquesta un turno completo —
    publica `message.user`, transiciona a `THINKING`, llama a
    `core.think()` (sin duplicar su lógica de tool calling/permisos/
    auditoría, que sigue intacta dentro de `JarvisCore`), publica
    `message.assistant`, opcionalmente transiciona a `SPEAKING` y llama al
    `speak` inyectado (el mismo `TextToSpeechProvider.speak` de siempre,
    nunca lo llama la GUI por su cuenta), y vuelve a `IDLE`. Un error de
    `core.think()` transiciona a `ERROR`, publica `message.system` con el
    texto del error, y re-lanza — el caller (`JarvisWindow`) decide si lo
    trata como fatal o no, pero el mensaje ya quedó visible sin que el
    caller tenga que construirlo.
  - `speak_only(text)`: habla sin pasar por `core.think()` — para
    utterances que no son turnos reales (el saludo de la wake word, un
    resultado de automatización). Sigue pasando por el controller
    (estado + eventos) en vez de que la GUI le hable directo al
    `TextToSpeechProvider`.
  - `start_listening()`/`stop_listening()`: transición momentánea mientras
    se graba una frase — la grabación en sí (push-to-talk, escucha
    continua) sigue viviendo en `JarvisWindow`/`app/voice/`, es hardware,
    no negocio.
  - `confirm_action(request_id)`/`cancel_action(request_id)`: delegan a
    `resolve(request_id, True/False)` del proveedor de confirmación
    inyectado (`GuiConfirmationProvider` en producción) — la GUI ya no
    llama a `confirmation.resolve()` directamente.
  - `toggle_listening_mode(enabled)`/`open_window()`: para lo que el
    controller coordina pero no posee (el modo de escucha en segundo
    plano es un recurso de hardware; mostrar la ventana es un detalle de
    pywebview) — delegan a callbacks públicos
    (`on_toggle_listening_mode`/`on_open_window`) que `JarvisWindow`
    registra sobre sí mismo, mismo patrón de inversión de dependencia que
    `AutomationEngine.on_result`/`JarvisCore.on_tool_start`. La bandeja y
    el hotkey global llaman siempre a estos métodos del controller, nunca
    a `JarvisWindow` directamente.
  - `get_state()`/`get_provider_status()`: lecturas — la segunda delega a
    una función inyectada (en producción, `build_provider_status`, Fase 12
    Definitiva — sección 4.17) para no acoplar este módulo a
    `app/ui/provider_status.py`.
  - `core` (propiedad de solo lectura): para los paneles puramente
    informativos de la GUI (herramientas, memoria, automatizaciones,
    agentes, estado del sistema) que solo listan datos — `JarvisWindow` ya
    no guarda una referencia a `JarvisCore` por su cuenta, todo pasa por
    acá.
- **`JarvisWindow` como vista pura**: se suscribe a `controller.events`
  (`state.changed`, `message.user`, `message.assistant`, `message.system`,
  `message.automation`, `speaking.word`) y traduce cada evento a un
  `_push()` hacia JS — es la única fuente de cambios de estado/mensajes
  que le llegan a la UI. Ya no existen `_set_state()`/`_think_and_respond()`
  como lógica propia de `JarvisWindow`: `_handle_text()` y `_voice_loop()`/
  `_wake_word_loop()` llaman a `controller.send_message()`/
  `start_listening()`/`stop_listening()`/`speak_only()` y dejan que los
  eventos hagan el resto. Lo único que sigue siendo responsabilidad directa
  de `JarvisWindow` es lo que es genuinamente hardware/UI: grabar audio
  (recorder de push-to-talk / `ContinuousListener`), el nivel RMS del
  micrófono (`micLevel`, telemetría cruda que nunca pasa por el
  controller), la ventana pywebview, el ícono de bandeja, el listener de
  hotkey.
- **Estados no cubiertos por la tabla original**: `SPEAKING` es alcanzable
  también desde `IDLE` (no solo desde `THINKING`) — necesario para
  `speak_only()`, que habla sin haber "pensado" antes (el saludo de la
  wake word). Es la única corrección hecha a la tabla de transiciones
  heredada; el resto se dejó como estaba.
- **Qué NO se movió a esta capa (a propósito)**: el `ModelRouter` no
  publica eventos propios (`ProviderChanged`/`ProviderFailed` quedaron
  fuera de esta migración) — el estado de proveedores se sigue *consultando*
  bajo demanda (`get_provider_status()`), no empujando eventos, para no
  tocar `ModelRouter` más de lo estrictamente necesario. La ejecución de
  tools sigue 100% dentro de `JarvisCore`/`PermissionManager` — el
  controller solo escucha `on_tool_start`/`on_tool_finished` y los
  republica, nunca ejecuta ni autoriza nada por su cuenta.
- Verificado en vivo contra el stack real (sin mocks): un turno completo
  con el `ModelRouter`/LLM real publicó exactamente
  `message.user → state.changed(thinking) → thinking.started →
  message.assistant → state.changed(idle) → thinking.finished`; un pedido
  que hizo que el LLM real eligiera usar `info_sistema` publicó
  `tool.started`/`tool.finished` con el nombre y resultado reales, y pasó
  por `EXECUTING_TOOL` en el `StateMachine`.

## 4.19 Agent Runtime Foundation (`app/agent/`) — primera fase hacia un
agente de ingeniería autónomo

Capa nueva, por encima de `JarvisCore`, para tareas largas ("implementar
autenticación") que necesitan ciclo de vida propio — reintentos,
cancelación real, detección de loops, progreso observable, persistencia —
algo que un turno de chat (`ApplicationController.send_message`) no
necesita y no debía cargar. No reemplaza nada de la sección 4.18: sigue
siendo `JarvisCore.think()` quien resuelve cada intento, con el mismo
`PermissionManager`/`ModelRouter` de siempre.

- **`TaskStatus`** (`app/agent/task.py`) es una máquina de estados
  **separada** de `JarvisState` — decisión deliberada: una tarea larga
  puede seguir `EXECUTING` en segundo plano mientras el usuario chatea
  normalmente (`JarvisState.IDLE`/`THINKING`), son ejes concurrentes, no
  el mismo estado. Es *por instancia de `Task`*, no global. Estados:
  `PENDING, ANALYZING, PLANNING, EXECUTING, TESTING, DEBUGGING,
  WAITING_CONFIRMATION, VERIFYING, COMPLETED, FAILED, CANCELLED`.
  **Honestidad de alcance**: `AgentRuntime` hoy solo transiciona por
  `PENDING → EXECUTING → (WAITING_CONFIRMATION ↔ EXECUTING) →
  COMPLETED/FAILED/CANCELLED` — `ANALYZING/PLANNING/TESTING/DEBUGGING/
  VERIFYING` están **preparados en el enum** (listos para cuando existan
  un Planner/CodeAnalyzer/TestRunner reales) pero ningún código los fija
  todavía, porque no hay lógica real de análisis/planificación/testing que
  respalde esas transiciones — fijarlas sin esa lógica sería simular
  trabajo que no ocurre.
- **`Task`** (mismo archivo): dataclass mutable con exactamente los campos
  pedidos (`task_id, description, status, plan, current_step,
  completed_steps, pending_steps, iterations, tool_calls, errors,
  files_changed, test_results, model_usage, started_at, updated_at,
  completed_at, cancellation_requested`). `files_changed` se infiere de
  verdad (cada `escribir_archivo` exitoso aporta su ruta); `test_results`/
  `model_usage` quedan siempre vacíos — no existe todavía un
  `TestRunnerTool` ni un Usage Tracker que los pueda poblar honestamente
  (`LLMResponse` no tiene ningún campo de tokens/costo hoy).
- **`TaskStore`** (`app/agent/store.py`): persistencia básica, un JSON por
  tarea (`data/tasks/{task_id}.json`) — mismo patrón ya usado para
  `ui_state.json` (Fase 12 Definitiva). Interfaz angosta (`save`/`load`/
  `list_ids`) para poder migrar a SQLite después sin tocar `AgentRuntime`.
- **`AgentRuntime`** (`app/agent/runtime.py`): `create_task`/`run_task`/
  `cancel_task`/`get_task`/`list_tasks`. Cada intento corre sobre un
  `JarvisCore` **fresco** (`core_factory`, mismo patrón que
  `_automation_core_factory` en `main.py`) para no contaminar el historial
  interactivo ni pelear por los callbacks de un único core compartido — a
  diferencia de las automatizaciones (que usan `AutoDenyConfirmationProvider`
  porque nadie está mirando), el `core_factory` de una tarea recibe el
  mismo proveedor de confirmación real de la sesión que la lanzó, así
  `WAITING_CONFIRMATION` es alcanzable de verdad.
  - **Reintentos**: hasta `max_retries` intentos ante una excepción de
    `core.think()`; cada fallo se registra en `task.errors`.
  - **Timeout**: todo el intento en curso corre bajo
    `asyncio.wait_for(..., timeout=task_timeout_seconds)`.
  - **Cancelación real**: `cancel_task()` cancela el `asyncio.Task` real
    que corre `run_task()` — `CancelledError` se propaga de forma nativa a
    través de cualquier `await` en curso. Para que llegue hasta un
    subproceso real, `RunCommandTool.execute()` (`app/tools/terminal.py`)
    gana un `except asyncio.CancelledError: proceso.kill(); raise` que
    antes no tenía (solo mataba el proceso en timeout) — verificado en
    vivo con un proceso de PowerShell real, no mockeado.
  - **Detección de loops**: dos señales sobre lo ya registrado en la
    tarea — (1) mismo tool + mismos parámetros + mismo resultado repetido
    `loop_detection_threshold` veces, (2) mismo mensaje de error repetido
    en intentos consecutivos. Corta el intento en curso, la tarea pasa a
    `FAILED`, se publica `task.loop_detected` — no hay replanificación
    real todavía (Planner es fase futura), así que esto deja la tarea
    lista para que un humano (o el Planner futuro) la retome, no la
    reintenta indefinidamente.
  - **Planner — placeholder explícito**: `_decide_next_step(task, response)`
    siempre devuelve `None` (tarea completa en un intento) hoy. Es un seam
    nombrado, no lógica oculta, para cuando exista un Planner real que
    decida si hace falta encadenar otra instrucción.
  - **`on_confirmation_pending`/`on_confirmation_resolved`** (nuevos hooks
    en `JarvisCore`, mismo patrón que `on_tool_start`/`on_tool_finished`):
    se disparan alrededor de `PermissionManager.authorize()` **solo**
    cuando `risk_level >= MEDIUM` (para SAFE/LOW, `authorize()` nunca
    bloquea — dispararlos ahí sería anunciar una espera que no ocurre).
  - **Eventos** (mismo `EventBus`, namespace `task.*` para no chocar con
    `state.changed`/`message.*` del chat): `task.created`, `task.started`,
    `task.state_changed`, `task.tool_started`/`task.tool_finished`,
    `task.confirmation_pending`/`task.confirmation_resolved`,
    `task.retrying`, `task.loop_detected`, `task.timeout`,
    `task.cancelled`, `task.completed`, `task.failed`.
- **Fuera de esta fase, a propósito**: GitTool/TestRunnerTool/WebSearchTool/
  DatabaseTool (fase siguiente), un Planner real, AI Gateway/capability
  matching/cost tracking, cualquier superficie de UI/CLI para lanzar una
  `Task` (`main.py` no se tocó — `AgentRuntime` queda completo y probado,
  listo para que una fase futura lo conecte a un botón o comando).
- Verificado en vivo contra el stack real (sin mocks): una tarea real
  ("decime el uso de CPU y memoria") hizo que el LLM real eligiera
  `info_sistema`, publicó la secuencia completa de eventos
  (`task.created → task.started → task.state_changed(executing) →
  task.tool_started → task.tool_finished → task.completed`), terminó
  `COMPLETED`, y se releyó igual desde `TaskStore` tras guardarse en
  disco. Cancelación real verificada contra una tarea genuinamente
  colgada (`CancelledError` propagado, estado `CANCELLED`).

## 4.20 Tool Infrastructure — `ToolRouter` (`app/tools/router.py`) — Fase 2

Extrae la orquestación de ejecución de tools que antes vivía inline en
`JarvisCore._execute_tool()` a un componente dedicado — sin reescribir
`JarvisCore` ni tocar `AgentRuntime` (Fase 1): `JarvisCore.__init__` sigue
recibiendo `tools: dict[str, Tool] | None` exactamente igual, arma un
`ToolRouter` privado y registra ahí cada tool; `.tools`/`_tool_schemas()`
leen de `router.list_tools()`; `_execute_tool()` pasa a ser un traductor
delgado entre `ToolCall`/`llm_provider.ToolResult` (formato que espera el
LLM) y `ToolExecutionResult` (formato del router) — los 4 hooks públicos
(`on_tool_start`/`on_tool_finished`/`on_confirmation_pending`/
`on_confirmation_resolved`) no cambiaron de nombre ni de timing, solo
ahora los invoca el router en vez de `JarvisCore` directamente.

- **Registro**: `register`/`unregister`/`get`/`has`/`list_tools`, más
  `enable`/`disable`/`is_enabled` (nuevo — vive en el router, no en la
  interfaz `Tool`, que no se tocó). `register()` lanza `DuplicateToolError`
  si el nombre ya existe — único caso que de verdad se lanza como
  excepción; todo lo demás (tool no encontrada, argumentos inválidos, tool
  deshabilitada, permiso denegado, error de ejecución, timeout) vuelve
  como `ToolExecutionResult(success=False, metadata={"error_type": "..."})`
  sin lanzar, porque eso es lo que `JarvisCore.think()` siempre esperó —
  una excepción ahí rompería la conversación completa por una tool mal
  llamada por el LLM, algo que nunca pasó hasta ahora.
- **`ToolExecutionResult`** (no reutiliza el nombre `ToolResult` — ya
  existen dos clases con ese nombre y forma distinta en el repo,
  `app.interfaces.tool.ToolResult` y `app.interfaces.llm_provider.ToolResult`):
  `tool_name, success, output, error, duration_seconds, cancelled,
  timed_out, metadata, exit_code, stdout, stderr, working_directory` — los
  últimos cuatro quedan `None` salvo que una tool los provea (ninguna lo
  hace todavía; `RunCommandTool` no se reescribió más allá de lo ya hecho
  en la Fase 1).
- **Validación de argumentos**: mínima a propósito — solo chequea que las
  claves de `input_schema["required"]` estén presentes, no valida JSON
  Schema completo (evita una dependencia nueva no pedida).
- **Timeout**: sin timeout de router por defecto (`default_timeout_seconds=None`).
  `RunCommandTool` ya maneja el suyo propio — imponer otro por defecto
  crearía el "nested timeout bug" que el pedido advertía evitar. Un caller
  puede pedir uno explícito por llamada (`timeout_seconds=...`).
- **Cancelación**: `asyncio.CancelledError` nunca se atrapa ni se
  convierte en un resultado — se re-lanza tal cual (en Python moderno no
  hereda de `Exception`, así que un `except Exception:` ya la deja pasar
  sin cambios). Verificado en vivo, sin mock, con `RunCommandTool`: cancelar
  la corrutina que envuelve `router.execute(...)` mata el proceso real de
  PowerShell.
- **`EventBus` opcional** (`event_bus=None` por defecto): el `ToolRouter`
  privado de `JarvisCore` NO recibe uno — los eventos hacia afuera de
  `JarvisCore` siguen saliendo exclusivamente vía los 4 hooks →
  `ApplicationController` (agregar un EventBus acá también hubiera
  duplicado esa publicación). El soporte de `EventBus` + `ToolExecutionContext`
  (`task_id`/`agent_iteration`/`request_id`) queda listo para cuando
  `AgentRuntime` llame al router directamente (fase futura, explícitamente
  diferida). Eventos: `tool.started`, `tool.finished`, `tool.failed`,
  `tool.timeout`, `tool.cancelled` — **nunca llevan `parameters`/`output`
  completos**, solo metadata (nombre, éxito, duración, tipo de error,
  correlación de tarea) — quien necesita el resultado completo lo recibe
  del valor de retorno de `execute()`, no del bus.
- Verificado en vivo contra el stack real, de punta a punta y sin mocks:
  `AgentRuntime → JarvisCore.think() → ToolRouter → SystemInfoTool` con el
  LLM real decidiendo usar la tool, y `JarvisCore.tools` (propiedad que
  ahora lee del router) devolviendo lo mismo que antes de la extracción.

## 4.21 Mission Control — GUI conectada a `AgentRuntime`/`ToolRouter`

Hasta esta fase, `AgentRuntime` (Fase 1) y `ToolRouter` (Fase 2) existían y
estaban probados, pero ninguna superficie de usuario los usaba: no había
forma de lanzar una `Task` desde la GUI ni de ver su progreso. Esta fase
conecta ambos a `JarvisWindow` sin reescribir ninguno de los dos, y
reorganiza la sidebar hacia un look "AI Mission Control" más sobrio
(menos neón/partículas/glow que la fase HUD original — ver `style.css`).

- **`EventBus` compartido**: `main.py::_run_gui` construye un único
  `EventBus()` y se lo pasa tanto a `ApplicationController(core, event_bus=bus, ...)`
  como a `AgentRuntime(core_factory, bus)` — antes `ApplicationController`
  creaba el suyo propio internamente, así que los eventos `task.*` nunca
  hubieran llegado a la GUI. Ahora `state.changed`/`message.*`/`tool.*`
  (chat) y `task.*` (Fase 1) conviven en el mismo bus.
- **`_agent_task_core_factory(settings, vault, confirmation)`** (`main.py`):
  mismo patrón que `_automation_core_factory`, pero con la
  `GuiConfirmationProvider` REAL de la sesión en vez de
  `AutoDenyConfirmationProvider` — a diferencia de una automatización
  programada, en una tarea de agente lanzada desde la GUI sí hay alguien
  presente que puede autorizar una tool de riesgo MEDIO+, así que
  `TaskStatus.WAITING_CONFIRMATION` es alcanzable de verdad.
- **`JarvisCore.tool_router`** (propiedad de solo lectura, mismo patrón que
  `.core`/`.provider`): la GUI la usa como única fuente de verdad para el
  panel de Herramientas (`get_tools()` ahora incluye `enabled`, vía
  `router.is_enabled(name)`), en vez de mantener un segundo registro.
- **`JarvisWindow` — nuevos métodos**: `start_task(description)` (crea la
  `Task` vía `AgentRuntime.create_task()` y la corre en background con
  `loop.create_task(runtime.run_task(task))`, sin bloquear el bridge JS),
  `cancel_current_task()` (cancela el `asyncio.Task` real de la tarea
  activa, vía `loop.call_soon_threadsafe`), `get_current_task()`/
  `get_recent_tasks()` (leen `Task.to_dict()`, nunca inventan campos),
  `get_recent_activity()` (feed acotado a 200 entradas — se recortan las
  más viejas al insertar, nunca se re-renderiza todo el historial),
  `list_workspace_files(path)` (explorador de solo lectura, reusa la MISMA
  configuración de `FileAccessPolicy` que `ListDirectoryTool` ya usa en
  `_build_jarvis_core`), `set_tool_enabled(name, enabled)` (delega a
  `tool_router.enable`/`disable` — corta la ejecución ANTES de que el
  router evalúe permisos, es una capa previa y distinta de
  `PermissionManager`).
- **Actividad de tools en el Chat es gratis**: `ApplicationController`
  ya publicaba `tool.started`/`tool.finished`/`vision.started`/
  `vision.finished` desde la migración a Desktop Architecture (fase
  anterior a ésta) — `JarvisWindow._on_tool_event` solo se suscribe y
  traduce el evento `.finished` en una burbuja de chat nueva (rol
  `"tool"`); `.started` solo alimenta el feed de actividad, para no
  duplicar una burbuja por cada mitad del ciclo de una tool.
- **Confirmación con 3 botones**: ALLOW → `confirm_action()` (igual que
  antes). DENY → `cancel_action()` (igual que antes). CANCEL (nuevo,
  `cancel_confirmation()`) → `cancel_action()` **y además**
  `cancel_current_task()` — la diferencia real entre "negar esta acción y
  seguir" y "parar todo". Composición de dos llamadas ya existentes, sin
  tocar `ApplicationController`.
- **Sidebar reorganizada**: Home, Chat, Agent, Project, Tools, Terminal,
  Files, Memory, Automation, System, Settings. Visión ya no tiene panel
  propio (su actividad aparece como burbuja de tool en el Chat y como
  estado `vision` del núcleo — duplicar esa información en dos lugares no
  aportaba nada); los agentes especializados (lista estática, Fase 9) se
  pliegan dentro de Agent como sub-sección.
- **Terminal/Files/Project/Diff — datos reales donde existen, estado vacío
  honesto donde no**: Terminal es un log real de comandos ya ejecutados
  (`tool_name == "ejecutar_comando"` filtrado del feed de actividad), no
  una terminal interactiva en vivo (`RunCommandTool` no expone streaming).
  Files es un árbol real de solo lectura vía `FileAccessPolicy`, sin
  seguimiento de cambios (ningún backend lo rastrea todavía). Project y
  Diff son shells honestos ("no disponible todavía") — no existen
  `CodebaseIndex` ni `GitTool`, explícitamente fuera de esta fase.
- **Verificación visual real**: la fase HUD original no pudo confirmar
  visualmente la ventana real porque un match exacto por título
  encontraba la ventana de VS Code (también titulada "JARVIS" en este
  entorno). Esta fase reintentó con `win32process.GetWindowThreadProcessId`
  contra el PID real del proceso de la GUI en vez de por título, encontró
  la ventana correcta, y capturó capturas de pantalla reales confirmando
  que la ventana renderiza (sidebar de 11 ítems, modal de autostart
  funcional, tema oscuro consolidado).

## 4.22 Desktop Access & System Integration — Fase E

JARVIS ya tenía tray/hotkey/autostart (Fase 12 Definitiva) pero no se
sentía una aplicación de escritorio real: se podía lanzar una segunda
instancia por accidente, cerrar la ventana solo la ocultaba de una forma
que a veces no se podía recuperar, el hotkey global apagaba/prendía la
escucha en vez de mostrar la ventana, y la bandeja tenía un menú mínimo.
Esta fase resuelve eso sin tocar `AgentRuntime`/`ToolRouter`/`EventBus`
por dentro — todo lo nuevo pasa por `ApplicationController`.

- **Instancia única** (`app/core/single_instance.py::SingleInstanceGuard`):
  un socket TCP en loopback (`127.0.0.1:DESKTOP_IPC_PORT`, default 48765)
  hace de doble función — intentar `bind()` (con `SO_EXCLUSIVEADDRUSE`,
  necesario en Windows: sin ese flag dos procesos SÍ pueden bindear el
  mismo puerto) ES el chequeo de "¿ya hay una instancia?", y una vez
  adquirido, escuchar en él es el canal por el que un segundo lanzamiento
  le pide a la instancia real que se muestre. `main()` lo verifica
  ANTES de cualquier inicialización pesada (logging/DB/vault/tools), así
  que un segundo lanzamiento sale rápido en vez de repetir todo ese
  trabajo. Verificado en vivo contra el `.exe` empaquetado real: un
  segundo `JARVIS.exe --gui` mientras el primero corre no crea un segundo
  proceso, imprime el aviso, y el primero (incluso minimizado) queda
  restaurado y enfocado.
- **`ApplicationController` — API de ciclo de vida de escritorio**: nuevos
  métodos `show_window()`/`hide_window()`/`toggle_window()`/`focus_window()`/
  `open_settings()`/`new_chat()`/`start_task()`/`cancel_task()`/
  `get_current_task()`/`restart()`, cada uno reenviando a un hook público
  que `JarvisWindow` registra (mismo patrón de inversión de dependencias
  que `on_toggle_listening_mode`/`on_open_window`, ya existentes) — el
  controller nunca importa pywebview ni conoce `AgentRuntime` directamente,
  solo centraliza el punto de entrada. `show_window()`/`hide_window()`
  publican `desktop.window_shown`/`desktop.window_hidden`; `quick_command()`
  publica `desktop.quick_command` — el resto de los eventos "posibles" del
  pedido (`window_focused`, `tray_opened`, `desktop.shutdown`) se omitieron
  a propósito por no aportar información nueva sobre lo que ya publican
  `show_window`/`jarvis.stopped`.
- **Activación real de la ventana** (`JarvisWindow._activate_window`):
  `webview.Window.show()` por sí solo NO des-minimiza (verificado en vivo
  en la fase de Mission Control: dejaba `WindowState=Minimized` pese a
  `Show()+Activate()`) — `Window.restore()` (existe en pywebview, marshalla
  vía `Invoke()` al hilo de UI correcto) es lo que de verdad la recupera.
  `_activate_window`/`_hide_window`/`_toggle_window` son la ÚNICA
  implementación real de mostrar/ocultar/enfocar — tray, hotkey, instancia
  única y `ApplicationController.show_window()` apuntan todos ahí.
- **Hotkey global**: cambio de comportamiento deliberado — antes
  alternaba la escucha continua, ahora alterna la visibilidad de la
  ventana (mostrar/restaurar si está oculta, ocultar si está visible),
  como pide el pedido explícitamente. La escucha sigue accesible desde el
  botón de micrófono de la UI y desde "Voz › Escuchando" en la bandeja —
  ninguna capacidad se perdió, solo se reubicó. Sigue habiendo un único
  `GlobalHotkeyListener` (`Do NOT create multiple hotkey listeners`).
- **Bandeja rediseñada** (`app/ui/tray.py`): Abrir JARVIS, Nueva
  conversación, Iniciar tarea de agente, Pausar/detener tarea (habilitado
  solo si hay una tarea activa — `enabled` es un callable, pystray lo
  reevalúa en cada apertura del menú), submenú Voz › Escuchando
  (checkbox real), Estado del sistema, Configuración, Reiniciar, Salir.
  Cada ítem llama a un método real ya existente — ninguno se fabricó.
- **"Nueva conversación"**: `ConversationContext.clear()` +
  `JarvisCore.new_chat()` (nuevos, mínimos) vacían el historial que ve el
  LLM sin tocar la tabla de auditoría `conversations` ni tools/permisos.
- **"Reiniciar"**: `JarvisWindow.restart()` lanza un nuevo proceso
  (`JARVIS.exe` empaquetado, o el mismo intérprete + `main.py --gui` en
  desarrollo — mismo cálculo que ya usaba `_autostart_exe_path()`) y cierra
  esta instancia; el nuevo proceso adquiere la instancia única apenas ésta
  libera el puerto.
- **Quick command (Ctrl+K)**: overlay liviano DENTRO de la misma ventana
  (`quickBarBackdrop`/`app.js`), no una segunda ventana pywebview con su
  propio bridge — evita duplicar lógica y evita un segundo hotkey global
  (el global ya está tomado por mostrar/ocultar la ventana). Envía el
  texto tal cual a `ApplicationController.send_message()` vía
  `JarvisWindow.quick_command()` — la MISMA abstracción que el compositor
  principal, sin inventar un parser de intenciones.
- **"Iniciar tarea de agente" desde la bandeja**: no puede escribir una
  descripción por el usuario, así que en vez de fabricar una tarea vacía,
  lleva al usuario al Chat con el modo Agente activado y el campo listo
  (`activateAgentComposer`) — honesto sobre lo que puede hacer sin texto.
- **Arranque en segundo plano**: `webview.create_window(hidden=...)`
  (parámetro real de pywebview) — `--background` por línea de comandos o
  `START_MINIMIZED=true` en `.env` crean la ventana oculta desde el
  arranque; tray y servicios arrancan igual.
- **Autostart**: sin cambios de comportamiento (ya era idempotente —
  `winreg.SetValueEx` sobreescribe el mismo nombre de valor, nunca agrega
  uno nuevo) — se agregaron tests explícitos que lo verifican
  (enable→disable→enable dos veces, un solo valor bajo `Run` siempre).
- **Wake word real**: NO implementado — `ContinuousListener`/`extract_command`
  (Fase 3+) ya existen y siguen siendo lo único real; esta fase no agrega
  ninguna interfaz `WakeWordService` nueva porque no había nada
  arquitectónicamente distinto que exponer sin fabricar detección
  "siempre escuchando" que no existe.
- **Empaquetado**: `JARVIS.spec` no necesitó cambios (sin dependencias
  binarias nuevas — `single_instance.py` es `socket`/`threading` de la
  librería estándar). Rebuild limpio verificado: `JARVIS.exe` (~24MB,
  ~282MB la carpeta `dist/JARVIS` completa con modelos de Whisper/CTranslate2)
  arranca de verdad, `_project_root()` resuelve `data/`/`JARVIS_VAULT`/`logs`
  relativos al `.exe` (no rutas de desarrollo hardcodeadas), la GUI
  renderiza completa (sidebar de 11 ítems, métricas de hardware reales,
  estado de proveedores real), el mecanismo de instancia única funciona
  end-to-end contra el `.exe` real (segundo lanzamiento no duplica
  proceso, restaura la ventana minimizada), y el cierre del proceso no
  deja huérfanos (verificado con `taskkill /T` + inspección de procesos).

## 4.23 Voice UX / STT Feedback — Fase G

Diagnóstico previo confirmó que LLM/TTS/STT funcionan de verdad — el
problema reportado era de UX: cuando Whisper devuelve una transcripción
vacía (silencio, ruido, audio no utilizable), JARVIS volvía a escuchar sin
ningún indicio, dando la sensación de "no me está escuchando".

- **Sub-estados de voz** (`ApplicationController.report_audio_detected`/
  `report_transcribing`/`report_transcription_empty`/
  `report_transcription_ready`): deliberadamente NO viven en `JarvisState`/
  `StateMachine` — son sub-fases informativas dentro de `LISTENING`, sin
  reglas de transición que validar (mismo principio que separa `TaskStatus`
  de `JarvisState`). Publican `voice.audio_detected`/`voice.transcribing`/
  `voice.transcription_empty`/`voice.transcription_ready` en el `EventBus`.
- **Regla de oro, verificada en vivo con Whisper real sobre silencio real**:
  una transcripción vacía NUNCA llega a `send_message()` — no se crea
  mensaje de usuario, no se llama al LLM, `ConversationContext` queda
  intacto. El único efecto es la señal hacia la GUI.
- **`voice.audio_detected`** sale de `ContinuousListener.record_utterance`'s
  `on_speech_start` real (el VAD por energía ya existente) — nunca se
  fabrica para push-to-talk (ahí no hay VAD: la grabación empieza cuando el
  usuario aprieta la tecla, no cuando "se detecta audio").
- **Distinción real en el loop de wake word**: no decir la wake word
  (audio ambiente, quizás con texto real pero no dirigido a JARVIS) NO
  dispara `transcription_empty` — sería engañoso. Solo se dispara cuando el
  usuario ya dijo la wake word/fue saludado y el comando que sigue no se
  entendió — ahí sí hubo intención clara de decir algo.
- **GUI**: nuevo push `voiceStage` (`{stage, text?}`), reutiliza el `#hint`
  existente para "Transcribiendo…"/"📝 texto real" y dispara un toast para
  `transcription_empty` — el toast persiste ~4.5s independientemente del
  próximo cambio de `state` (que si no, pisaría el hint casi al instante).
  El resto del pipeline pedido (ESCUCHANDO, NIVEL DE AUDIO, PROCESANDO) ya
  existía (estado `LISTENING`, waveform real por RMS, estado `THINKING`) —
  no se reconstruyó nada de eso.

## 4.24 Arranque diferido hasta carga real — fix de "se traba"

Reporte real de usuario: el modal de autostart (primer arranque) parecía
"congelado" — los clics no hacían nada. Diagnóstico en vivo con Chrome
DevTools Protocol real (`webview.settings['REMOTE_DEBUGGING_PORT']`, una
instancia aislada en datos de prueba, sin tocar la del usuario) descartó un
bug de lógica: un clic real (`Input.dispatchMouseEvent`, no
`element.click()`) cerró el modal correctamente, sin errores de consola,
escribiendo `ui_state.json` bien. El problema real, medido con la ventana
propia identificada por PID (no por título — la colisión de título ya
documentada en fases anteriores): la ventana se volvía **visible ~17.5s
antes** de que WebView2 terminara de inicializarse y aceptara clics de
verdad, bajo la carga real de esta máquina. Se veía completa e
interactiva; no lo era.

**Fix**: la ventana ahora se crea SIEMPRE oculta (`hidden=True`,
sin importar `start_hidden`) y solo se muestra en `_on_window_loaded`,
atado al evento nativo `events.loaded` de pywebview (el mismo que la
librería usa internamente para decidir si `expose()`/`evaluate_js` son
seguros de llamar) — los pushes iniciales (`ready`/`promptAutostart`) se
movieron ahí también, afuera de `_start_backend()` (que arranca en
paralelo a la creación de la ventana, antes de que la página exista).
Complementado con un overlay de arranque en la propia página
(`#bootOverlay`, "Iniciando JARVIS…") que se oculta recién con
`pywebviewready` — cubre cualquier resto de brecha entre "WebView2 cargó"
y "el puente Python↔JS está listo".

Re-verificado en vivo con el mismo método CDP: la brecha entre "ventana
visible" y "modal interactivo" bajó de ~17.5s a **0.18s**.

## 4.25 GitTool + TestRunnerTool — Fase F (infraestructura de ingeniería real)

Primera fase orientada a "software engineering real": dos tools nuevas,
`app/tools/git.py` (`GitTool`) y `app/tools/test_runner.py`
(`TestRunnerTool`), que entran al sistema EXACTAMENTE como cualquier otra
tool — por `ToolRouter`, con `PermissionManager`/`ConfirmationProvider`/
`AuditLogger` intactos, sin arquitectura paralela. Explícitamente fuera de
esta fase: Planner, ErrorAnalyzer, RecoveryEngine, loop autónomo de
debugging — ver `## 5` (o el changelog de la Fase F) para el detalle
completo del pedido.

- **`app/tools/process_utils.py`** (nuevo): `run_subprocess()` extrae la
  lógica de timeout/cancelación real que ya tenía `RunCommandTool`
  (matar el proceso real, nunca dejarlo huérfano, nunca tragarse un
  `CancelledError`) para que `GitTool`/`TestRunnerTool` la reusen en vez de
  duplicarla. `RunCommandTool` se refactorizó para usarla — mismo
  comportamiento externo, mismos tests, cero regresión.
- **`GitTool`** (`name = "git"`): un único enum cerrado `operacion` con
  `repository_status`, `current_branch`, `list_branches`, `diff`,
  `staged_diff`, `log`, `add`, `add_all`, `commit`, `checkout`, `switch`
  — a propósito, NINGUNA operación destructiva (`reset --hard`,
  `clean -fd`, `push --force`, `branch -D`, reescritura de historia) existe
  siquiera en el schema, así que el LLM no puede pedirlas aunque quisiera.
  Cada operación ejecuta `git` real (nunca simulado) vía `run_subprocess`
  (exec, nunca shell — no hay superficie de inyección posible en los
  argumentos). Resultados estructurados (JSON) en `ToolResult.output`, con
  los campos exactos pedidos (`repository`, `branch`, `clean`,
  `modified_files`, `staged_files`, `untracked_files`, etc. para status;
  `files_changed`/`patch`/`truncated` para diff; `hash`/`author`/`date`/
  `subject` para log). El directorio de trabajo SIEMPRE pasa por el mismo
  `FileAccessPolicy` que ya usan `ReadFileTool`/`WriteFileTool` — nunca
  opera fuera de los directorios permitidos, nunca inicializa un repo
  solo. `diff`/`staged_diff` pasan el patch por `SecretScanner` antes de
  devolverlo (si detecta algo que parece un secreto, se niega a mostrarlo
  en vez de filtrarlo). Riesgo: operaciones de solo lectura = SAFE;
  `add`/`add_all`/`commit`/`checkout`/`switch` = MEDIUM (piden
  confirmación real, igual que cualquier otra tool que muta estado).
  Publica `git.commit_created` (con `commit_hash`/`branch`/`message` real)
  en el `EventBus` compartido — único evento de dominio agregado, a
  propósito (`git.operation_started`/`finished` genéricos ya los cubre
  `ToolRouter` sin duplicar nada).
- **`TestRunnerTool`** (`name = "ejecutar_tests"`): `operacion` = `discover`
  (solo lectura, inspecciona `pytest.ini`/`pyproject.toml`/`package.json`/
  `jest.config.*`/`vitest.config.*`/`playwright.config.*`, NUNCA ejecuta
  nada) o `run` (ejecuta pytest/unittest/npm test/Jest/Vitest/Playwright
  reales). El comando real siempre lo arma la clase a partir de
  `framework`/`target`/`argumentos` — el LLM nunca puede mandar un string
  de shell libre (eso sigue siendo trabajo exclusivo de `RunCommandTool`,
  con su propio riesgo BLOCKED); `argumentos` se valida por cantidad/
  longitud como higiene, no como defensa de inyección (no existe: es
  `exec`, no shell). `ToolResult.success` refleja si la HERRAMIENTA corrió
  bien (siempre `True` si el proceso terminó con un resultado real,
  incluso con tests fallando); el veredicto de negocio real
  (`data["success"]`, `passed`/`failed`/`skipped`) vive adentro del JSON,
  exactamente como pedía el ejemplo del enunciado. Parseo: pytest usa el
  resumen final + líneas `FAILED archivo::test - mensaje` (patrón estable
  de pytest); Jest/Vitest usan la línea `Tests: N failed, N passed, N
  total`; si no se puede parsear con confianza, `parse_status = "partial"`
  con la salida cruda preservada — nunca se inventan conteos. Timeout real
  y cancelación real matan el proceso real (mismo `run_subprocess`).
  Publica `test.finished` (framework/passed/failed/skipped/duration/
  success) en el `EventBus` — sin duplicar `tool.started`/`tool.finished`.
- **Bug real encontrado y corregido durante la verificación en vivo**: al
  arreglar un test roto y re-correrlo enseguida (el ciclo
  MODIFY→TEST→FIX→RETEST que esta fase existe para habilitar), pytest
  podía servir un resultado con la línea de código nueva pero el mensaje
  de assert VIEJO — el resolver de import de Python reutilizaba bytecode
  cacheado de la corrida anterior cuando el archivo reescrito tenía
  exactamente el mismo tamaño (colisión de resolución de mtime). Fix real:
  `TestRunnerTool` fuerza `PYTHONDONTWRITEBYTECODE=1` para pytest/unittest
  específicamente — sin escribir bytecode nunca, no hay nada que pueda
  quedar desactualizado. Verificado con un test de regresión dedicado.
- **Windows: `npm`/`npx` son scripts `.CMD`** — `create_subprocess_exec`
  (nunca shell) no encuentra `"npm"` a secas aunque funcione perfecto en
  una terminal real (que sí resuelve `PATHEXT`); `TestRunnerTool` resuelve
  el ejecutable real vía `shutil.which()` antes de invocarlo. Encontrado y
  corregido en vivo — sin esto, todo framework basado en npm/npx fallaba
  siempre con `FRAMEWORK_UNAVAILABLE` en Windows.
- **Integración**: ambas tools se registran en `build_tool_registry()`
  (`app/tools/registry.py`, que ahora acepta `workspace_path`/`event_bus`
  opcionales) exactamente como cualquier otra tool — ni `AgentRuntime` ni
  `ToolRouter` ni `JarvisCore` se tocaron. Verificado en vivo, de punta a
  punta y sin mocks: `AgentRuntime → JarvisCore → ToolRouter → GitTool` y
  `→ TestRunnerTool`, ambas con el LLM real decidiendo usar la tool.
- **GUI**: sin cambios — el pedido permitía explícitamente omitir
  integración en Mission Control si no era mínima/aditiva; exponer datos
  de git/tests en la vista Agent hubiera requerido plomería nueva no
  trivial (nuevos métodos `_Api`, render en `panels.js`), así que se
  difiere en vez de forzarla.

## 4.26 Autonomous Engineering Loop — Planner + ErrorAnalyzer + RecoveryEngine
+ VerificationEngine (`app/agent/`)

Convierte a `AgentRuntime` de "ejecuta una instrucción en un turno" a "dueño
de la ejecución de una `Task` guiada por un `Plan` real, con recuperación
basada en evidencia" — sin crear un segundo motor de ejecución ni tocar
`JarvisCore`/`ToolRouter`/`PermissionManager`/`ConfirmationProvider`/
`AuditLogger`. Cada paso de un plan sigue siendo, ni más ni menos, un turno
real de `JarvisCore.think()` sobre un `JarvisCore` fresco (mismo patrón
`core_factory` de siempre); el LLM real decide qué tools usar en cada paso,
nunca el Planner.

```
Usuario → Task → Planner.create_plan() → Plan (pasos reales)
                                             │
                          AgentRuntime._run_plan() ──► Plan.next_ready_step()
                                             │
                                   AgentRuntime._run_step()
                                    │ (core.think(paso.description),
                                    │  mismo ToolRouter/PermissionManager
                                    │  de siempre)
                                    ▼
                          ¿paso "Volver a ejecutar tests"
                           con evidencia real de fallas?
                              │no              │sí
                              ▼                ▼
                       paso COMPLETED    ErrorAnalyzer.analyze_test_result()
                              │                │
                              │          RecoveryEngine.decide()
                              │           RETRY/FIX/REPLAN/ASK_CONFIRMATION/ABORT
                              │                │
                              │      reabre "Aplicar correcciones" (FIX/RETRY)
                              │      o inserta pasos de investigación (REPLAN)
                              │      o aborta con evidencia real (ABORT/ASK_CONFIRMATION)
                              ▼
                    ¿plan completo? → VerificationEngine.verify() (si aplica)
                              │
                    TaskStatus.COMPLETED (solo con evidencia real) | FAILED
```

- **`app/agent/planner.py` — `Planner`/`Plan`/`PlanStep`**: convierte una
  descripción en un `Plan` estructurado. Deliberadamente **no** es un
  planificador de propósito general prompteado al LLM: `is_debug_request()`
  (función pública, único punto de verdad — también la usa la capa de voz)
  detecta pedidos de "corregir errores" y arma el plan fijo de 7 pasos
  (inspeccionar repo → descubrir tests → ejecutar tests → analizar fallas →
  aplicar correcciones → volver a ejecutar tests → verificar); cualquier
  otra solicitud recibe un plan genérico de un único paso, preservando
  exactamente el comportamiento anterior a esta fase (un turno de
  `core.think()`). Cada `PlanStep.description` es una instrucción real en
  lenguaje natural — el LLM real decide las tools. `Plan` es **adaptativo**:
  `insert_steps_before()` inserta pasos de investigación reales antes de un
  paso existente y lo hace depender de ellos (usado por `RecoveryEngine`
  vía la acción REPLAN), registrando siempre la mutación real del plan
  (nunca se declara progreso inventado). Estados de paso: PENDING/READY/
  RUNNING/COMPLETED/FAILED/BLOCKED/SKIPPED — `next_ready_step()` resuelve
  dependencias real (nunca asume progreso: un paso con dependencias no
  cumplidas queda BLOCKED, nunca se salta).
- **`app/agent/error_analyzer.py` — `ErrorAnalyzer`**: clasifica errores
  reales (tracebacks de Python, fallas de pytest, mensajes de tools) contra
  reglas basadas en patrones reales (`ModuleNotFoundError`→`import_error`
  confianza alta, `AttributeError`→confianza media, `AssertionError` sola →
  confianza baja — nunca confunde "el test falló" con "sé por qué falló").
  `analyze_test_result()` agrupa fallas relacionadas por
  `f"{error_type}:{root_cause}"` (20 tests fallando no son necesariamente 20
  bugs distintos) y separa `affected_symbols` (símbolos de código) de
  `affected_tests` (casos de test) — nunca los mezcla. Sin patrón
  reconocido → `confidence="low"`, `root_cause=None`, honesto en vez de
  inventado.
- **`app/agent/recovery.py` — `RecoveryEngine`**: decide RETRY/FIX/REPLAN/
  ASK_CONFIRMATION/ABORT a partir de `ErrorAnalysis` real — nunca a ciegas.
  Orden de evaluación (el límite de intentos manda siempre primero): (1)
  `attempts >= max_recovery_attempts` → ABORT; (2) sin evidencia → RETRY;
  (3) algún error no recuperable (ej. timeout) → ABORT; (4) corrección
  demasiado amplia (más archivos afectados que `wide_change_file_threshold`)
  → ASK_CONFIRMATION; (5) toda la evidencia es de baja confianza → REPLAN
  (un paso de investigación real por análisis); (6) si no, FIX, con una
  instrucción real generada a partir de cada causa raíz/archivo/test
  afectado. Eje complementario al `max_retries`/`_detect_loop` que ya tenía
  `AgentRuntime` (por paso de plan, no por tarea completa) — no lo
  reemplaza.
- **`app/agent/verification.py` — `VerificationEngine`**: responde "¿la
  tarea está REALMENTE terminada?" solo con evidencia (`task.test_results`,
  nunca la palabra del LLM). `applies_to(plan)` la hace obligatoria
  únicamente para el plan insignia de esta fase (el que tiene un paso
  "Verificar") — cualquier otra tarea (plan genérico de un paso) sigue
  exactamente igual que antes de esta fase. `TESTED: NO` → nunca verificado;
  `success` no exitoso, o `failed` no en `(0, None)`, o nada pasó → nunca
  verificado; solo `success=True` + `failed` en `(0, None)` + `passed`
  verdadero → verificado.
- **`AgentRuntime` (`app/agent/runtime.py`) reescrito para ser guiado por el
  plan**: `create_task()` arma un `Plan` real (`Planner`) para toda tarea.
  `_run_plan()`/`_run_step()` reemplazan al viejo `_decide_next_step`
  (placeholder que siempre devolvía `None`) — cada paso corre sobre un
  `JarvisCore` fresco, con el mismo `_detect_loop`/`max_retries`/
  `task_timeout_seconds` de siempre, ahora acotados por paso. El paso
  "Volver a ejecutar tests" es el único punto donde se consulta
  `ErrorAnalyzer`/`RecoveryEngine`: si el resultado real de la re-corrida
  todavía muestra fallas, se decide RETRY/FIX/REPLAN reabriendo "Aplicar
  correcciones" (con una instrucción real mutada en el caso FIX) — nunca se
  avanza a "Verificar" con evidencia de fallas pendiente. `ASK_CONFIRMATION`
  **no tiene todavía** un canal real hacia `ConfirmationProvider` (limitación
  conocida, documentada en vez de simulada) — se trata como ABORT con la
  razón real de `RecoveryEngine`. `task.test_results` se puebla de verdad
  parseando el JSON real que devuelve `ejecutar_tests` (operación `run`)
  desde el hook `on_tool_finished` ya existente — nunca inventado.
- **Migración de `Task` (`app/agent/task.py`)**: `plan` pasa de `list[str]`
  (nunca poblado por código real antes de esta fase) a `Plan | None`;
  nuevos campos `recoveries: list[dict]` (cada decisión real de
  `RecoveryEngine`) y `verification: dict | None` (último resultado real de
  `VerificationEngine`). `from_dict()` es retrocompatible: cualquier `plan`
  persistido como lista (formato viejo, incluida la lista vacía por
  defecto) migra silenciosamente a `None`.
- **Eventos nuevos** (`EventBus`, sin duplicar los `task.*` que ya existían):
  `plan.created`, `plan.updated`, `plan.step_started`, `plan.step_completed`,
  `plan.step_failed`, `error.detected`, `error.analyzed`,
  `recovery.started`, `recovery.attempted`, `recovery.completed`,
  `verification.started`, `verification.completed` — todos con payloads
  acotados (tipo de error/causa raíz/confianza/archivos/tests afectados,
  acción y razón de recuperación, veredicto de verificación), nunca
  contenido completo de archivos ni stdout crudo.
- **GUI (`app/ui/static/panels.js`)**: `renderTaskCard` ahora renderiza el
  `Plan` estructurado real (lista de pasos con su estado real) en vez de
  asumir una lista plana de strings (contrato roto por la migración de
  `Task.plan`); agrega secciones reales de "Recuperación" y "Verificación".
  `activityLabel` reconoce los eventos nuevos (`plan.*`/`error.*`/
  `recovery.*`/`verification.*`) en vez de caer en el formato genérico de
  `tool.*`. `_TASK_EVENT_TYPES` (`app/ui/window.py`) los suscribe para que
  el panel Agent/Home se actualice en vivo durante un ciclo de
  debug-fix-verify.
- **Voz (`app/ui/window.py`)**: `is_debug_request()` (de `Planner`,
  reusado, no duplicado) decide si una frase transcripta ("corregí los
  errores de mi proyecto") lanza una `Task` real (`_dispatch_voice_task`)
  en vez de un turno de chat normal — mismo camino
  voz→`ApplicationController`→`AgentRuntime` que ya existía para texto
  (`start_task`), sin que la voz decida nada de plan/recuperación/
  verificación. Al terminar la tarea real, se anuncia el resultado real por
  TTS (`_task_voice_summary`, prioriza la razón real de `VerificationEngine`
  cuando existe) — mismo patrón que ya usaba `_handle_automation_result`.
  Bug real encontrado y corregido: `SPEAKING` no es alcanzable directo desde
  `LISTENING` en el `StateMachine` (la tarea puede terminar mientras el loop
  de voz ya está escuchando la próxima frase) — se llama
  `stop_listening()` antes de anunciar, mismo fix que ya existía para el
  saludo de la wake word.
- **Verificación real de punta a punta** (sin mocks de proceso ni de
  escritura de archivos): un proyecto Python temporal real, roto a
  propósito (`def add(a, b): return a - b`), corrido a través de
  `AgentRuntime.run_task()` real con `TestRunnerTool`/`WriteFileTool`
  reales — descubre el framework, corre pytest real (falla real, 1 test),
  analiza, escribe la corrección real en disco, vuelve a correr pytest real
  (pasa real), verifica con evidencia real, `TaskStatus.COMPLETED`. Durante
  esta verificación el propio `_detect_loop` atrapó correctamente un bug en
  el script de prueba (una ruta relativa que resolvía fuera del sandbox del
  proyecto temporal) — evidencia de que la detección de loops sigue
  funcionando de verdad sobre este nuevo flujo guiado por plan.
- **Limitaciones conocidas, documentadas a propósito en vez de simuladas**:
  `RecoveryAction.ASK_CONFIRMATION` no tiene todavía un canal real hacia
  `ConfirmationProvider` (se trata como ABORT); la narración por voz del
  resultado de una tarea es un resumen final, no progreso incremental por
  paso; no existe todavía integración con `GitTool` como "checkpoint de
  seguridad" dentro del ciclo de recuperación (el `Plan` insignia sí incluye
  un paso de inspección de git, pero `RecoveryEngine` no consulta
  `git diff`/`git status` para decidir).

## 4.27 Sprint de Reliability — Interactive Runtime, Startup Service,
WAITING_INPUT, Introspección dinámica

Sprint explícitamente NO orientado a nuevas capacidades grandes — su
objetivo es que las capacidades que JARVIS ya tenía funcionen de verdad en
el uso diario. Metodología estricta: DIAGNOSE → REPRODUCE → ROOT CAUSE →
MINIMAL FIX → TEST, contra la arquitectura ya existente (`PRESERVE` primero,
`EXTEND` después, nunca una segunda implementación paralela).

- **Hotkey (`Ctrl+Alt+J`) — reproducido en vivo, no simulado.** Se armó una
  `JarvisWindow` real sobre un `pywebview.Window` real (backend WinForms
  real) y se llamó a `_trigger_hotkey()` repetidamente desde un hilo
  externo (mismo contexto de threading que usa
  `pynput.keyboard.GlobalHotKeys` en producción) — 6/6 toggles reales
  alternaron visible/oculto correctamente, sin excepciones ni cuelgues.
  **El hotkey en sí NO mata el proceso.** Lo que sí se encontró y
  reprodujo en vivo: **`Salir` de la bandeja (y cualquier
  `window.destroy()`) nunca cerraba realmente el proceso.** Causa raíz:
  `destroy()` dispara `.Close()` real (WinForms), que emite el mismo
  evento nativo `closing` que intercepta un click en la X;
  `_on_window_closing` cancelaba SIEMPRE ese cierre mientras
  `minimize_to_tray=True` (la config real por defecto), sin importar que
  el cierre fuera intencional — `webview.start()` nunca retornaba: un
  proceso zombie, sin ventana, sin bandeja, sin hotkey, sin loop, vivo
  para siempre. Fix real (`app/ui/window.py`): flag `self._exiting`,
  puesto en `True` por `shutdown()` (el único punto real de "esto es un
  cierre intencional") — `_on_window_closing` lo chequea primero y deja
  pasar el cierre real sin importar `minimize_to_tray`. Verificado en vivo
  antes/después: antes, `window.run()` colgaba >20s tras `_exit_from_tray()`;
  después, retorna en ~3.5s. Se encontraron y terminaron (con
  confirmación del usuario) dos procesos zombie reales preexistentes en la
  máquina, exactamente con este patrón.
- **System Tray**: sin cambios de comportamiento — ya distinguía
  HIDE (`_hide_window`, conserva runtime) de EXIT (`_exit_from_tray`,
  `shutdown()` ordenado); lo que fallaba era que EXIT no completaba el
  cierre real (ver arriba).
- **`StartupService`/`StartupProvider`/`WindowsStartupProvider`
  (`app/core/startup_service.py`)**: el mecanismo real de registro
  (`app/core/autostart.py`, `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`)
  YA escribía al registro real — no era "una bandera en memoria". El gap
  real: no existía NINGÚN camino desde voz/chat hacia él (solo un toggle
  de GUI). `StartupService` envuelve el mecanismo existente (no lo
  reescribe) detrás de una interfaz `StartupProvider` (permite futuros
  providers sin tocar el resto); cada `enable_startup()`/`disable_startup()`
  **relee el registro real** después de escribir y solo reporta éxito si
  la verificación real lo confirma — si no, `STARTUP_CONFIGURATION_FAILED`
  con la razón real, nunca "Listo." fingido. Nueva tool
  `configurar_inicio_automatico` (`app/tools/startup.py`, MEDIUM risk,
  pide confirmación real) — primer camino real
  `voz/chat → Router → ToolRouter → StartupService → WindowsStartupProvider
  → registro real → verify → respuesta`. `JarvisWindow.enable_autostart/
  disable_autostart/is_autostart_enabled` migrados al mismo `StartupService`
  (una sola implementación real, no dos).
- **Timeout real de confirmación (`app/security/permissions.py`)**: bug
  real encontrado por inspección (no por reproducción en vivo esta vez):
  `PermissionManager.authorize()` esperaba `confirm()`/`confirm_tool()`
  con `await` sin ningún timeout — y `ApplicationController.send_message()`
  tampoco envuelve `core.think()` en ningún timeout propio. Una
  confirmación GUI sin responder nunca (`GuiConfirmationProvider`) colgaba
  el turno de chat completo PARA SIEMPRE — un `asyncio.Future` huérfano,
  el `JarvisState` clavado en `THINKING`. Fix: `confirmation_timeout_seconds`
  (`Settings`, default 120s, `CONFIRMATION_TIMEOUT_SECONDS` en `.env`) —
  `authorize()` envuelve la espera en `asyncio.wait_for`; sin respuesta a
  tiempo, política real: se deniega (nunca se ejecuta a ciegas), y la
  espera real subyacente se cancela de verdad (no queda corriendo en
  segundo plano). Nota: las tareas de agente YA estaban protegidas
  (`task_timeout_seconds` en `AgentRuntime`) — el gap era específico del
  chat interactivo normal.
- **`WAITING_INPUT` (`app/agent/task.py`, `app/agent/runtime.py`,
  `app/tools/ask_user.py`)**: estado nuevo, real, reusando el MISMO patrón
  ya probado para `WAITING_CONFIRMATION` — una excepción real
  (`WaitingForInputError`) que interrumpe `core.think()` en el punto exacto
  donde la tool real `preguntar_usuario` se ejecuta, capturada por
  `AgentRuntime._run_step`. `AgentRuntime.provide_input(task_id, texto)`
  reanuda la tarea real: reabre el paso pausado (`PlanStepStatus.PENDING`,
  ya que `next_ready_step()` solo reconsidera pasos no-`RUNNING`), le
  inyecta la respuesta real del usuario como parte de la instrucción, y
  vuelve a correr `_run_guarded` (mismo timeout/cancelación reales que la
  corrida inicial — refactorizado a un método compartido). `cancel_task`
  también soporta cancelar una tarea en `WAITING_INPUT` (no tiene ninguna
  corrutina activa que cancelar — antes quedaba huérfana para siempre).
  GUI: campo de respuesta real en la tarjeta de tarea
  (`renderTaskCard`/`panels.js`). Voz: si la tarea actual está en
  `WAITING_INPUT`, la próxima frase real se enruta a `provide_input()` en
  vez de crear un mensaje de chat o una tarea nueva
  (`JarvisWindow._current_task_is_waiting_input`).
- **`PAUSED` como cajón de sastre**: no existía tal estado en este código
  (ni en `JarvisState` ni en `TaskStatus`) — nada que corregir; se
  confirma que `WAITING_CONFIRMATION`/`WAITING_INPUT` son los estados
  reales usados, nunca un genérico "pausado".
- **Introspección dinámica / Self Status (`app/tools/introspection.py`)**:
  nueva tool `estado_jarvis`, SAFE, que responde "¿cómo estás?"/"¿qué
  puedes hacer?" con estado REAL — nunca una lista estática en el prompt.
  Las capacidades se derivan en el momento de ejecutar (no al construir)
  del registro REAL de tools (`tool_names`, un closure sobre el dict final
  de `core.tools` — refleja habilitar/deshabilitar en vivo vía
  `ToolRouter`). `voice_status`/`gui_status`/`current_task` son callables
  opcionales — en modo texto/voz de consola honestamente reportan "no
  aplica en este modo" en vez de inventar un estado; en modo GUI
  (`_run_gui`) se conectan de verdad vía un holder mutable (la tool se
  construye antes que `JarvisWindow`, que es quien realmente sabe si hay
  una tarea activa).
- **Conversacional vs. tarea de ingeniería (Fase 5/6)**: `is_debug_request`
  ya existía (fase anterior); se agregó `is_build_request` (`app/agent/planner.py`)
  para "construí algo nuevo" ("Créame una función...", Fase 7) —exige un
  verbo de construcción Y un sustantivo de código, para no disparar un
  plan de ingeniería con pedidos genéricos tipo "creá una lista de
  compras". `JarvisWindow._is_engineering_request` = `is_debug_request` O
  `is_build_request`, usado en ambos loops de voz. Conversación básica
  ("¿Estás ahí?", "¿Cómo estás?", "¿Qué puedes hacer?") no matchea
  ninguna de las dos — sigue yendo por chat normal, nunca crea una Task.
- **`Planner._build_feature_plan`**: plan real de 8 pasos (inspect →
  discover tests → implement + write real test → run tests → analyze →
  adjust → retest → verify) para pedidos de construir funcionalidad nueva
  — a diferencia del plan de corrección de errores, implementa PRIMERO
  (no hay una falla previa que reproducir). Reusa EXACTAMENTE los mismos
  títulos "Volver a ejecutar tests"/"Verificar" que el plan de corrección
  — son los que `AgentRuntime`/`VerificationEngine` reconocen de
  verdad, así que este plan nuevo se engancha al mismo ciclo real de
  recuperación/verificación sin tocar `runtime.py` en absoluto. Verificado
  en vivo de punta a punta: proyecto temporal real sin ningún código
  previo, "Créame una función que valide un correo" → implementación real
  escrita a disco, tests reales escritos y corridos (pytest real, 2/2
  pasando), verificación real, `COMPLETED`.
- **GUI-hidden task continuity + hotkey + exit, verificado en vivo
  combinado**: tarea de agente real lanzada, ventana ocultada con el
  mismo `_trigger_hotkey()` real mientras la tarea seguía en
  `executing` (mismo objeto `AgentRuntime`, nunca uno nuevo), vuelta a
  mostrar, tarea real llega a `COMPLETED`, y salida real
  (`_exit_from_tray`) confirma que el proceso termina limpio — sin mocks
  de pywebview/asyncio en ningún punto.
- **Auditoría de resiliencia a crashes (Fase 9)**: se revisaron todos los
  `except Exception`/`except:` desnudos en `app/` — prácticamente todos ya
  registraban la excepción real (`log.warning`/`log.exception`/`log.debug`
  con `exc_info=True`), consistente con el patrón ya establecido en fases
  anteriores. Se encontró y corrigió UN caso real de excepción silenciada
  sin registrar (`JarvisWindow._sample_network_kbps`, una métrica de
  hardware no crítica) — ahora queda registrada en vez de desaparecer sin
  rastro.
- **Limitaciones conocidas, documentadas a propósito**: el timeout
  explícito y configurable de red de los proveedores LLM (Anthropic/
  OpenAI-compatible/Google) no se implementó en este sprint — los tres
  SDKs ya traen un default finito razonable (no infinito), así que se
  priorizó el bug de confirmación (genuinamente sin ningún timeout) sobre
  este endurecimiento adicional. El modo `--voice` de consola no tiene
  `voice_status` conectado a `estado_jarvis` (solo el modo GUI) — reporta
  honestamente "no aplica" en vez de inventar el estado real. La escucha
  continua por wake word todavía requiere decir la wake word incluso para
  responder una pregunta pendiente (`WAITING_INPUT`) — push-to-talk no
  tiene esa limitación.

## 6. Multi-proveedor LLM

`LLMProvider` es una interfaz única implementada por `GoogleProvider`,
`OpenAICompatibleProvider` (Groq/OpenRouter/NVIDIA/Ollama) y
`AnthropicProvider`. `app/ai/providers/factory.py` expone dos funciones:
`create_llm_provider()` (un solo proveedor, según `Settings.llm_provider`
— `google` | `groq` | `openrouter` | `anthropic` | `nvidia` | `ollama`) y
`build_all_configured_providers()` (uno por cada API key presente, más
Ollama si `OLLAMA_ENABLED=true` — para armar el `ModelRouter` de la Fase 10
— sección 4.14). Cambiar de proveedor primario sigue siendo una variable de
entorno (`LLM_PROVIDER` + `MODEL`), no un cambio de código.

## 7. Preparación para múltiples dispositivos (Fase 13)

El `Orchestrator` no asume una única interfaz de entrada/salida. `app/ui/`
seguirá un patrón cliente-servidor interno (el orquestador expone una API
local) de forma que un futuro cliente móvil pueda conectarse como un cliente
más, sin cambios en el núcleo. No se implementa en esta fase; se documenta
para no cerrar puertas arquitectónicas.

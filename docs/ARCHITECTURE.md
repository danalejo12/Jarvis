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
- **`JarvisCore.on_tool_start`**: callback público opcional, `None` por
  defecto — mismo patrón que `AutomationEngine.on_result`. Se dispara
  después de `PermissionManager.authorize()` y antes de `tool.execute()`,
  así una tool denegada nunca dispara el estado "ejecutando".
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

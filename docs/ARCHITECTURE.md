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

## 3. Estructura del proyecto (estado tras Fase 9)

```text
JARVIS/
│
├── app/
│   ├── ai/
│   │   ├── jarvis_core.py      JarvisCore: ciclo LLM + contexto + tool calling
│   │   ├── context.py          ConversationContext (historial de sesión)
│   │   └── providers/
│   │       ├── factory.py                    Selecciona el provider según Settings.llm_provider
│   │       ├── anthropic_provider.py          AnthropicProvider (Anthropic/Claude)
│   │       ├── google_provider.py             GoogleProvider (Google Gemini)
│   │       └── openai_compatible_provider.py  OpenAICompatibleProvider (Groq, OpenRouter)
│   │
│   ├── core/
│   │   ├── config.py           Configuración tipada (dataclass + .env)
│   │   └── logging_setup.py    Logging estructurado (consola + archivo)
│   │
│   ├── database/
│   │   └── db.py               Conexión SQLite + inicialización de esquema
│   │
│   ├── interfaces/             Contratos abstractos para fases futuras
│   │   ├── llm_provider.py     LLMProvider, Message, ToolCall, ToolResult (Fase 2)
│   │   ├── stt_provider.py     SpeechToTextProvider (Fase 3)
│   │   ├── tts_provider.py     TextToSpeechProvider (Fase 3)
│   │   ├── vision_provider.py  VisionProvider (Fase 10)
│   │   └── tool.py             Tool / ToolResult (Fase 4)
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
│   │   └── agents.py           DelegateToAgentTool (delegar_tarea)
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
│       ├── gui_confirmation.py  GuiConfirmationProvider (modal en vez de consola)
│       └── static/
│           ├── index.html       Estructura del HUD
│           ├── style.css        Tema visual, animaciones, glow, partículas
│           └── app.js           Puente con pywebview, estados, mensajes, modal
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
  simulados.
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

## 6. Multi-proveedor LLM

`LLMProvider` es una interfaz única implementada por `GoogleProvider`,
`OpenAICompatibleProvider` (Groq/OpenRouter) y `AnthropicProvider`.
`app/ai/providers/factory.py` selecciona la implementación en tiempo de
arranque según `Settings.llm_provider` (`google` | `groq` | `openrouter` |
`anthropic`), nunca por imports condicionales dispersos en el código. Cambiar
de proveedor es una variable de entorno (`LLM_PROVIDER` + `MODEL`), no un
cambio de código.

## 7. Preparación para múltiples dispositivos (Fase 12)

El `Orchestrator` no asume una única interfaz de entrada/salida. `app/ui/`
seguirá un patrón cliente-servidor interno (el orquestador expone una API
local) de forma que un futuro cliente móvil pueda conectarse como un cliente
más, sin cambios en el núcleo. No se implementa en esta fase; se documenta
para no cerrar puertas arquitectónicas.

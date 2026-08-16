# JARVIS — Roadmap

Cada fase se desarrolla siguiendo: **Analizar → Diseñar → Implementar → Testear
→ Corregir → Documentar → Verificar**. No se avanza a la siguiente fase si la
actual no pasa sus pruebas.

| Fase | Nombre | Entregable | Estado |
|------|--------|------------|--------|
| 1 | Foundation | Estructura, config, logging, SQLite, interfaces, tests | ✅ Completada |
| 2 | Cerebro | `LLMProvider` (Google/Groq/OpenRouter/Anthropic), `JarvisCore`, contexto, tool calling | ✅ Completada |
| 3 | Voz | STT local, TTS, push-to-talk | ✅ Completada |
| 4 | Herramientas | Tools de Windows: apps, ventanas, archivos, terminal, sistema | ✅ Completada |
| 5 | Seguridad | `PermissionManager`, niveles de riesgo 0-4, confirmaciones, auditoría | ✅ Completada |
| 6 | Memoria (Obsidian) | Lectura/escritura de notas, búsqueda, memoria inteligente | ✅ Completada |
| 7 | Interfaz | Dashboard, estados (IDLE/LISTENING/...), configuración visual | ✅ Completada |
| 8 | Automatización | `AutomationEngine` (trigger → condition → action) | ✅ Completada |
| 9 | Agentes especializados | CodingAgent, ResearchAgent, FileAgent, SystemAgent, ... | ✅ Completada |
| 10 | Multi-Model Intelligence | `ModelRouter`, capacidades por modelo, fallback, NVIDIA NIM (evaluado) | ✅ Completada |
| 11 | Visión | Screenshots, análisis de pantalla con modelos multimodales | ✅ Completada |
| 12 | Offline | Modelos locales (Ollama), modo degradado | ✅ Completada (esta entrega) |
| 13 | Integración móvil | Cliente remoto sobre la API del orquestador | ⏳ Pendiente |

## Fase 1 — Foundation (alcance de esta entrega)

**Objetivo**: base técnica sólida sobre la que construir todo lo demás. Sin
IA, sin voz, sin tools reales todavía — solo la infraestructura.

Incluye:
- Estructura de carpetas (`app/`, `tests/`, `docs/`, `data/`, `logs/`).
- Configuración tipada vía `.env` (`app/core/config.py`).
- Logging estructurado a consola + archivo (`app/core/logging_setup.py`).
- Base de datos SQLite con esquema inicial (`app/database/db.py`):
  `audit_log`, `conversations`.
- Interfaces abstractas para las fases futuras (`app/interfaces/`):
  `LLMProvider`, `SpeechToTextProvider`, `TextToSpeechProvider`,
  `VisionProvider`, `Tool`.
- `main.py`: arranque que carga config, inicializa logging y DB, e imprime un
  resumen de estado — sin lógica de negocio todavía.
- Suite de tests con `pytest` que cubre config, logging y DB.
- Vault de Obsidian (`JARVIS_VAULT/`) con la estructura de carpetas y una nota
  inicial en `Sistema/` documentando el estado del proyecto (memoria real
  aún no está conectada — eso es Fase 6).
- Git inicializado con commit inicial.

**No incluido en Fase 1** (llega en fases posteriores): conexión a un LLM real,
tool calling, control del sistema, voz, permisos/auditoría activa, UI gráfica.

## Criterios de salida de Fase 1

- [ ] `pytest` pasa sin errores.
- [ ] `python main.py` se ejecuta sin errores y muestra estado del sistema.
- [ ] `data/jarvis.db` se crea automáticamente con el esquema esperado.
- [ ] `.env.example` documenta todas las variables necesarias para fases
      futuras, aunque aún no se usen todas.
- [ ] Git inicializado, `.gitignore` correcto (no se versiona `.env`, `data/`,
      `logs/`).

Solo cuando estos criterios estén verificados se debe empezar la Fase 2.

## Fase 2 — Cerebro (alcance de esta entrega)

**Objetivo**: conectar JARVIS a un LLM real, con proveedor intercambiable por
configuración, soporte de tool calling y contexto de conversación. Todavía
sin tools reales, voz ni memoria en Obsidian.

Incluye:
- `LLMProvider` extendida (`app/interfaces/llm_provider.py`): `Message` ahora
  soporta `tool_calls` y `tool_results` para permitir el ciclo completo de
  tool calling sin acoplar `JarvisCore` al formato de un proveedor concreto.
- Cuatro implementaciones de `LLMProvider` en `app/ai/providers/`, todas
  seleccionables por `LLM_PROVIDER` sin tocar código:
  - `GoogleProvider` (Google Gemini, SDK `google-genai`) — **proveedor por
    defecto**.
  - `OpenAICompatibleProvider` (formato Chat Completions de OpenAI) — usado
    tanto para Groq como para OpenRouter.
  - `AnthropicProvider` (Anthropic/Claude).
  - `factory.create_llm_provider(settings)` instancia la implementación
    correcta según `Settings.llm_provider`.
- `ConversationContext` (`app/ai/context.py`): mantiene el historial de la
  sesión en memoria (con límite de mensajes) y persiste cada turno con
  contenido de texto en la tabla `conversations`.
- `JarvisCore` (`app/ai/jarvis_core.py`): orquesta el ciclo
  LLM → tool calling → LLM. El bucle de ejecución de tools ya está
  implementado (contra la interfaz `Tool` de la Fase 1) aunque todavía no hay
  tools concretas registradas — esas llegan en la Fase 4.
- `Tool` (`app/interfaces/tool.py`) gana el atributo `input_schema`, necesario
  para construir el schema que se envía al LLM en tool calling.
- `main.py`: si hay API key configurada para el proveedor activo, levanta un
  chat interactivo por consola contra `JarvisCore`; si no, informa y continúa
  en modo solo estado (comportamiento de Fase 1).
- Tests con mocks de cada SDK y de `LLMProvider`/`Tool` (no golpean ninguna
  API real).

**No incluido en Fase 2**: tools reales de Windows, voz, permisos/auditoría
activa, memoria en Obsidian, UI gráfica.

## Criterios de salida de Fase 2

- [ ] `pytest` pasa sin errores (sin llamadas a ninguna API real).
- [ ] Con la API key del proveedor activo configurada, `python main.py`
      permite chatear desde la consola y mantiene contexto entre turnos.
- [ ] Sin API key, `python main.py` sigue funcionando en modo estado
      (no revienta).
- [ ] El ciclo de tool calling en `JarvisCore` está cubierto por tests con
      una tool de prueba (aunque no haya tools reales todavía).

Solo cuando estos criterios estén verificados se debe empezar la Fase 3.

## Fase 3 — Voz (alcance de esta entrega)

**Objetivo**: darle oídos y voz a JARVIS, 100% local (sin depender de una API
de voz en la nube). Activación por push-to-talk — la detección de wake word
por audio continuo queda para una fase posterior si se necesita.

Incluye:
- `WhisperSTTProvider` (`app/voice/stt/whisper_provider.py`): implementa
  `SpeechToTextProvider` con `faster-whisper` (Whisper corriendo en CPU
  local vía CTranslate2). El modelo se descarga una sola vez la primera
  ejecución; después funciona sin conexión.
- `SapiTTSProvider` (`app/voice/tts/sapi_provider.py`): implementa
  `TextToSpeechProvider` sobre Windows SAPI5 (vía `pyttsx3`), 100% local.
  Selecciona automáticamente una voz que coincida con `STT_LANGUAGE` si el
  sistema tiene una instalada (ej. "Microsoft Helena" para español).
- `PushToTalkRecorder` (`app/voice/push_to_talk.py`): graba del micrófono
  (`sounddevice`) mientras se mantiene presionada una tecla configurable
  (`pynput`), a 16 kHz mono — el formato que espera Whisper.
- `app/voice/factory.py`: selecciona la implementación según
  `Settings.stt_provider` / `Settings.tts_provider`, mismo patrón que el
  factory de proveedores LLM de la Fase 2.
- `main.py --voice`: modo de conversación por voz completo —
  escuchar (push-to-talk) → transcribir → `JarvisCore.think()` → hablar la
  respuesta — en bucle. El modo texto (`python main.py`, sin flag) se
  mantiene sin cambios.
- Nuevas variables de configuración: `PUSH_TO_TALK_KEY`, `STT_MODEL`,
  `STT_LANGUAGE`.
- Tests con mocks de `faster-whisper`, `pyttsx3`, `sounddevice` y `pynput`
  (no descargan modelos ni tocan hardware real en la suite).
- Verificado manualmente con hardware real de esta máquina: round-trip
  TTS→STT (el audio generado por SAPI5 se transcribió correctamente con
  Whisper), y arranque completo de `main.py --voice` (carga de modelo, saludo
  por voz, queda esperando la tecla) sin errores.

**No incluido en Fase 3**: detección de wake word por audio continuo (solo
push-to-talk), tools reales de Windows, permisos/auditoría activa, memoria en
Obsidian, UI gráfica.

## Criterios de salida de Fase 3

- [ ] `pytest` pasa sin errores (sin descargar modelos ni usar hardware real
      en la suite).
- [ ] `python main.py --voice` arranca, descarga/carga el modelo de Whisper,
      saluda por voz y queda esperando la tecla de push-to-talk sin errores.
- [ ] Al mantener presionada la tecla configurada, hablar, y soltarla, JARVIS
      transcribe correctamente y responde tanto por texto como por voz
      (verificación manual del usuario — requiere micrófono real).
- [ ] El modo texto (`python main.py`) sigue funcionando exactamente igual
      que en la Fase 2.

Solo cuando estos criterios estén verificados se debe empezar la Fase 4.

## Fase 4 — Herramientas (alcance de esta entrega)

**Objetivo**: darle a JARVIS control real sobre Windows a través del ciclo de
tool calling ya construido en la Fase 2. Sin permisos/auditoría activa
todavía — eso es la Fase 5.

Incluye, en `app/tools/`:
- **Apps** (`apps.py`): `OpenAppTool` (abre apps/archivos/URLs vía
  `os.startfile`), `CloseAppTool` (termina procesos por nombre, `psutil`),
  `ListRunningAppsTool` (lista procesos en ejecución).
- **Ventanas** (`windows.py`): `ListWindowsTool` (lista títulos de ventanas
  abiertas) y `WindowActionTool` (enfocar/minimizar/maximizar/restaurar/cerrar
  una ventana por título, vía `pygetwindow`).
- **Archivos** (`files.py`): `ReadFileTool`, `WriteFileTool`,
  `ListDirectoryTool`. `DeleteFileTool` queda deliberadamente fuera hasta la
  Fase 5 — es el ejemplo canónico de riesgo `HIGH` en `RiskLevel`.
- **Sistema** (`system.py`): `SystemInfoTool` — CPU, memoria, disco y batería
  (`psutil`).
- **Terminal** (`terminal.py`): `RunCommandTool` — ejecuta comandos de
  PowerShell. `risk_level = RiskLevel.BLOCKED` ("bloqueada por defecto", tal
  como ya documentaba el enum desde la Fase 1).
- **`registry.py`**: `build_tool_registry()` arma el diccionario
  `nombre → Tool` que recibe `JarvisCore`, **excluyendo las tools
  `BLOCKED`** — sin `PermissionManager` (Fase 5) que pueda pedir confirmación,
  `RunCommandTool` no se expone al LLM todavía. El resto de tools (SAFE, LOW,
  MEDIUM, HIGH) sí quedan activas: la confirmación para MEDIUM/HIGH también
  es trabajo de la Fase 5.
- `main.py`: `_build_jarvis_core()` ahora pasa `build_tool_registry()` a
  `JarvisCore`, en modo texto y en modo voz por igual. El system prompt se
  actualizó para que JARVIS sepa que ya tiene estas herramientas.
- Tests: mocks para apps/ventanas (no tocan procesos ni ventanas reales del
  usuario), filesystem real sobre `tmp_path` para archivos, PowerShell real
  para terminal (rápido y sin efectos secundarios, comandos de solo lectura),
  y un test que verifica que las tools `BLOCKED` quedan fuera del registro.
- Verificado manualmente end-to-end: `JarvisCore` con el LLM real (Gemini)
  invocó `info_sistema` y `listar_ventanas` sobre esta máquina y devolvió
  resultados correctos.

**No incluido en Fase 4**: `PermissionManager`, confirmaciones antes de
ejecutar tools de riesgo MEDIUM+, auditoría activa en `audit_log`,
`DeleteFileTool`, `RunCommandTool` expuesta al LLM, memoria en Obsidian, UI
gráfica.

## Criterios de salida de Fase 4

- [ ] `pytest` pasa sin errores.
- [ ] `RunCommandTool` (riesgo `BLOCKED`) no aparece en
      `build_tool_registry()`.
- [ ] Desde `python main.py` (texto) o `--voice`, pedirle a JARVIS que abra
      una app, liste ventanas, lea/escriba un archivo o consulte el estado
      del sistema funciona de punta a punta con el LLM real.
- [ ] Los modos texto y voz de la Fase 2/3 siguen funcionando sin cambios de
      comportamiento.

Solo cuando estos criterios estén verificados se debe empezar la Fase 5.

## Fase 5 — Seguridad (alcance de esta entrega)

**Objetivo**: cerrar el hueco que dejó abierto la Fase 4 — que un LLM pudiera
ejecutar acciones sobre el sistema sin que el usuario las autorizara ni
quedara ningún rastro. Confirmaciones antes de ejecutar, y auditoría real en
`audit_log`.

Incluye, en `app/security/`:
- **`ConsoleConfirmationProvider`** (`confirmation.py`): pide sí/no por
  consola (texto, en ambos modos — reconocer sí/no por voz es ambiguo, y
  push-to-talk ya obliga a estar frente al teclado). Cualquier error de
  entrada (Ctrl+C, EOF) se resuelve como "no autorizado", nunca como
  autorizado por defecto.
- **`AuditLogger`** (`audit.py`): escribe cada intento de ejecución de una
  tool en la tabla `audit_log` (que existe desde la Fase 1) — timestamp,
  nombre de la tool, nivel de riesgo, parámetros, si se autorizó, y el
  resultado. Se audita *todo*, no solo lo que pidió confirmación: también las
  tools SAFE/LOW que se ejecutan directo.
- **`PermissionManager`** (`permissions.py`): decide si una tool se ejecuta,
  según su `risk_level`:
  - `SAFE`/`LOW` → se ejecuta directo (pero se audita).
  - `MEDIUM` → pide confirmación si `CONFIRM_MEDIUM_RISK=true` (default);
    configurable a `false` para saltarla.
  - `HIGH` → siempre pide confirmación, sin importar la configuración.
  - `BLOCKED` → solo llega aquí si el usuario habilitó
    `ENABLE_BLOCKED_TOOLS=true`; aun así, pide confirmación con una
    advertencia más fuerte en cada uso.
- **`app/tools/registry.py`**: `build_tool_registry()` gana el parámetro
  `include_blocked` — con `PermissionManager` ya implementado, un usuario que
  necesite `RunCommandTool` puede habilitarla explícitamente, y cada
  ejecución seguirá pidiendo confirmación.
- **`JarvisCore`**: gana el parámetro opcional `permission_manager`. Antes de
  ejecutar cualquier tool, le pregunta si está autorizada; si no, le devuelve
  al LLM un mensaje claro de que el usuario la negó (y el LLM no debe
  insistir — el system prompt lo dice explícitamente). Sigue siendo opcional
  (`None` por defecto) para no romper tests que no necesitan el gate.
- `main.py`: arma `PermissionManager` vía `build_permission_manager()` y lo
  conecta a `JarvisCore` en ambos modos (texto y voz).
- Nuevas variables de configuración: `CONFIRM_MEDIUM_RISK` (default `true`),
  `ENABLE_BLOCKED_TOOLS` (default `false`).
- Tests con mocks de confirmación y auditoría (no bloquean la suite
  esperando input real).
- Verificado manualmente end-to-end con el LLM real: una tool SAFE se
  ejecutó sin preguntar; una tool MEDIUM pidió confirmación y, al aceptarla,
  se ejecutó; otra tool MEDIUM pidió confirmación y, al rechazarla, JARVIS
  respetó la negativa; las tres quedaron en `audit_log` con su resultado
  real. También se verificó que `ENABLE_BLOCKED_TOOLS=true` expone
  `RunCommandTool` con la advertencia de riesgo más fuerte.

**No incluido en Fase 5**: `DeleteFileTool` (sigue sin existir), memoria en
Obsidian, UI gráfica, confirmación por voz (STT) en vez de teclado.

## Criterios de salida de Fase 5

- [ ] `pytest` pasa sin errores.
- [ ] Una tool SAFE/LOW se ejecuta sin pedir confirmación.
- [ ] Una tool MEDIUM pide confirmación (con `CONFIRM_MEDIUM_RISK=true`) y
      respeta tanto el "sí" como el "no" del usuario.
- [ ] Cada intento de ejecución (autorizado o no) queda registrado en
      `audit_log` con su resultado.
- [ ] `RunCommandTool` solo aparece en el registro con
      `ENABLE_BLOCKED_TOOLS=true`, y sigue pidiendo confirmación incluso así.

Solo cuando estos criterios estén verificados se debe empezar la Fase 6.

## Fase 6 — Memoria (Obsidian) (alcance de esta entrega)

**Objetivo**: memoria persistente entre sesiones. Hasta la Fase 5, JARVIS
"olvidaba" todo al cerrar el proceso (solo `ConversationContext` en memoria
dentro de una sesión); ahora puede guardar y recuperar información real en
el vault de Obsidian creado en la Fase 1.

Incluye:
- **`ObsidianVault`** (`app/memory/vault.py`): motor de lectura/escritura/
  búsqueda sobre `JARVIS_VAULT/`. Cada nota es un archivo Markdown con
  frontmatter YAML (`tipo`, `creado`, `actualizado`), organizado por las
  categorías (carpetas) ya definidas en la Fase 1. `save_note` crea o
  actualiza preservando la fecha de creación original; `search_notes` hace
  búsqueda por texto (título + contenido) sobre todas las categorías —
  búsqueda por palabra clave, no semántica/embeddings, para no meter una
  dependencia de vector store que nadie pidió todavía.
- **Tools de memoria** (`app/tools/memory.py`): `guardar_nota` (MEDIUM,
  como `escribir_archivo`), `leer_nota`, `listar_notas`, `buscar_notas`
  (las tres de lectura, SAFE). Van por el mismo `PermissionManager` y
  `audit_log` de la Fase 5 — nada nuevo que auditar a mano.
- **"Memoria inteligente"**: `ObsidianVault.load_user_context()` concatena
  las notas de `Usuario/` y `Preferencias/` y `main.py` las inyecta en el
  system prompt al arrancar — JARVIS ya "sabe" quién eres sin tener que
  buscarlo explícitamente cada vez. El resto de categorías (`Ideas/`,
  `Tareas/`, `Proyectos/`, ...) quedan disponibles vía `buscar_notas`/
  `leer_nota` cuando el LLM decide que son relevantes.
- `app/tools/registry.py`: `build_tool_registry()` ahora recibe el
  `ObsidianVault` como dependencia explícita (las tools de memoria lo
  necesitan) — `main.py` lo arma una sola vez y lo comparte.
- Tests con `tmp_path` (vault real, aislado, en disco — no hay API externa
  que mockear aquí) para el motor y las tools.
- Verificado manualmente end-to-end con un vault de prueba: (1) le pedí a
  JARVIS que recordara dos datos, confirmé el `guardar_nota`, y verifiqué el
  archivo `.md` escrito con el frontmatter correcto; (2) en un **proceso
  nuevo** (simulando reiniciar JARVIS) le pregunté por esos datos sin
  repetírselos, y los recordó correctamente — confirma que
  `load_user_context()` funciona entre sesiones reales, no solo dentro de
  una; (3) guardé una nota en `Ideas/` (categoría que no se auto-carga) y
  `buscar_notas` la encontró correctamente.

**No incluido en Fase 6**: búsqueda semántica/embeddings, relacionar notas
automáticamente (backlinks), "olvidar" (borrar notas), UI gráfica.

## Criterios de salida de Fase 6

- [ ] `pytest` pasa sin errores.
- [ ] JARVIS puede guardar una nota (con confirmación, por ser MEDIUM) y
      leerla de vuelta dentro de la misma sesión.
- [ ] En un proceso nuevo, sin repetir la información, JARVIS recuerda lo
      guardado en `Usuario/`/`Preferencias/` sin tener que buscarlo.
- [ ] `buscar_notas` encuentra notas guardadas en categorías que no se
      auto-cargan (`Ideas/`, `Tareas/`, etc.).
- [ ] Cada uso de una tool de memoria queda en `audit_log`, igual que
      cualquier otra tool desde la Fase 5.

Solo cuando estos criterios estén verificados se debe empezar la Fase 7.

## Fase 7 — Interfaz (alcance de esta entrega)

**Objetivo**: una interfaz gráfica real — hasta ahora JARVIS solo existía por
consola. Dashboard con estados visuales (IDLE/LISTENING/THINKING/SPEAKING/
ERROR) y configuración visual, conectado al mismo `JarvisCore` que ya usan
los modos texto y voz — no es una reimplementación paralela.

Incluye, en `app/ui/`:
- **`static/index.html` + `style.css` + `app.js`**: el HUD — un núcleo
  circular animado (anillos rotando, glow, partículas en canvas) cuyo color
  y velocidad cambian según el estado; consola de actividad estilo panel de
  cristal; panel lateral de "ESTADO DEL SISTEMA" con la configuración activa;
  modal de confirmación para las decisiones de la Fase 5. Sin frameworks de
  frontend ni dependencias externas — HTML/CSS/JS planos, renderizados por
  WebView2 (ya viene con Windows 10/11).
- **`JarvisWindow`** (`window.py`): arma la ventana con `pywebview`, corre un
  loop de asyncio persistente en un hilo de fondo (ahí vive `JarvisCore`), y
  traduce eventos de la UI en llamadas a `JarvisCore`/STT/TTS. El bucle de
  voz (push-to-talk) corre automáticamente si hay STT configurado, en
  paralelo al chat de texto — no son modos exclusivos como en consola.
- **`GuiConfirmationProvider`** (`gui_confirmation.py`): implementa el mismo
  contrato `confirm(message) -> bool` que `ConsoleConfirmationProvider`
  (Fase 5), pero mostrando un modal en vez de bloquear la consola. No
  bloquea ningún hilo: crea un `asyncio.Future`, le pide a la UI que muestre
  el modal, y lo resuelve cuando llega el clic del usuario (vía
  `call_soon_threadsafe`, porque ese clic llega desde el hilo del bridge
  JS de pywebview, no del loop de asyncio).
- **`app/security/factory.py`**: `build_permission_manager()` gana un
  parámetro `confirmation` opcional para poder inyectar
  `GuiConfirmationProvider` en vez de la consola — mismo `PermissionManager`,
  distinta forma de preguntar.
- **`PushToTalkRecorder`** (Fase 3) se divide en `wait_for_key_press()` +
  `record_while_held()` (antes una sola función `record()`, que se conserva
  componiendo ambas) — así la UI puede mostrar "esperando la tecla" y
  "grabando" como dos estados visuales distintos en vez de fingir uno solo.
  `WhisperSTTProvider` gana un método público `transcribe(audio)` para que
  la UI pueda transcribir el audio que grabó ella misma sin pasar por
  `listen()`.
- `main.py --gui`: nuevo modo, además de texto y `--voice`. Arma
  `ObsidianVault`, `JarvisCore` con `GuiConfirmationProvider`, STT/TTS (la
  voz está siempre disponible en la GUI, en paralelo al texto), un resumen
  de configuración para el panel lateral, y lanza `JarvisWindow`.
- Tests: `GuiConfirmationProvider` con una ventana falsa (verifica que
  bloquea de verdad hasta que se resuelve, y que devuelve lo que se le
  pasó); la lógica de `JarvisWindow` (manejo de mensajes, estados, errores,
  bucle de voz) invocada directamente, sin una ventana real; los métodos
  nuevos de `PushToTalkRecorder`/`WhisperSTTProvider`.
- Verificado con capturas de pantalla reales de la ventana corriendo en esta
  máquina (no solo el HTML en un navegador): estados INICIALIZANDO/LISTO/EN
  ESPERA/ERROR con sus colores y animaciones correctos, panel de
  configuración con datos reales del sistema, chat de texto de punta a
  punta con tool calling real (`info_sistema`, `guardar_nota`), y el modal
  de confirmación resuelto con un clic real (Sí y No, en pruebas separadas).

**No incluido en Fase 7**: editar configuración desde la UI (el panel es de
solo lectura; `.env` sigue siendo la única fuente de configuración),
visualización de audio real (el "waveform" es una animación, no reacciona al
volumen real del micrófono todavía), notificaciones del sistema operativo,
bandeja del sistema (system tray).

## Criterios de salida de Fase 7

- [ ] `pytest` pasa sin errores.
- [ ] `python main.py --gui` abre una ventana funcional conectada al mismo
      `JarvisCore` que los modos texto/voz — sin duplicar lógica de negocio.
- [ ] Los cinco estados (INICIALIZANDO, EN ESPERA/LISTO, ESCUCHANDO,
      PENSANDO, RESPONDIENDO, ERROR) tienen una representación visual
      distinta y coherente.
- [ ] Las confirmaciones de la Fase 5 funcionan desde la GUI (modal, no
      consola) sin bloquear el resto de la interfaz mientras esperan
      respuesta.
- [ ] El panel de configuración muestra datos reales de `Settings` (no
      valores de ejemplo hardcodeados).

## Fase 8 — Automatización (alcance de esta entrega)

**Objetivo**: que JARVIS pueda actuar solo, sin que el usuario tenga que
pedírselo cada vez — automatizaciones que corren según un horario o
intervalo, usando el mismo `JarvisCore` (LLM + tools + memoria) que ya usan
los modos texto/voz/GUI, no un motor de reglas paralelo.

Incluye, en `app/automation/`:
- **`Automation`** (`models.py`): `dataclass` inmutable — `name`, `trigger`,
  `prompt`, `enabled`, `last_run` (ISO 8601 o `None` si nunca corrió).
- **`triggers.py`**: tres formatos de trigger, como strings simples (nada de
  cron ni un DSL nuevo): `daily@HH:MM`, `every:Nm`/`every:Nh`,
  `once:YYYY-MM-DDTHH:MM`. `validate_trigger()` los valida al crear la
  automatización; `is_due(trigger, last_run, now)` decide si ya toca
  ejecutarla.
- **`storage.py`**: `list_automations`/`save_automation` — las automatizaciones
  viven como notas del vault en `Automatizaciones/` (categoría que ya
  existía desde la Fase 1), igual que cualquier otra nota. `ObsidianVault.
  save_note` gana un parámetro `extra_metadata` (Fase 8) para guardar
  `trigger`/`habilitada`/`ultima_ejecucion` en el frontmatter, sin que
  `ObsidianVault` necesite saber qué es una automatización.
- **`AutomationEngine`** (`engine.py`): `run_forever()` revisa cada
  `AUTOMATION_CHECK_INTERVAL` segundos (default 30) si alguna automatización
  está lista; al dispararse, construye un `JarvisCore` **nuevo y aislado**
  (vía un `core_factory` inyectado) para esa ejecución — no comparte
  contexto de conversación con el chat en vivo ni entre automatizaciones
  distintas. Le antepone al prompt la fecha/hora/día de la semana actual, y
  captura cualquier excepción para que un fallo en una automatización nunca
  tumbe el motor ni bloquee las demás.
- **`AutoDenyConfirmationProvider`** (`app/security/confirmation.py`): las
  automatizaciones corren sin nadie frente a la pantalla para autorizar, así
  que usan este `ConfirmationProvider` que siempre deniega — una
  automatización puede leer/consultar libremente (tools SAFE/LOW), pero
  cualquier tool MEDIUM+ (guardar una nota, ejecutar un comando) queda
  bloqueada salvo que el usuario la haya configurado de otra forma. Mismo
  `PermissionManager`/`audit_log` de la Fase 5 — nada nuevo que auditar a
  mano.
- **Tools de automatización** (`app/tools/automation.py`):
  `CreateAutomationTool` (`MEDIUM`, como `guardar_nota`),
  `ListAutomationsTool` (`SAFE`), `ToggleAutomationTool` (`LOW`, activar/
  desactivar sin borrar). Así JARVIS puede crear y gestionar sus propias
  automatizaciones desde la conversación, sin editar el vault a mano.
- **`JarvisWindow`**: gana un parámetro opcional `automation_engine`; si se
  pasa, `_start_backend` lo arranca como una tarea más del mismo loop de
  asyncio, y sus resultados llegan a la UI como un nuevo tipo de mensaje
  ("🔔 AUTOMATIZACIÓN") en vez de mezclarse con el chat del usuario — y se
  leen por voz si hay TTS configurado.
- `main.py`: en modo texto/voz, `_run_with_automation_engine()` corre el
  motor en paralelo al chat (`asyncio.create_task`) y cancela la tarea al
  salir; el resultado de una automatización se imprime (o se lee por voz, en
  `--voice`) sin interrumpir lo que el usuario esté escribiendo. Se corrigió
  además un bug latente: `_chat_loop` usaba `input()` bloqueante dentro de
  una corrutina, lo que habría dejado sin CPU al motor de automatizaciones
  mientras el usuario no escribía nada — ahora usa
  `asyncio.to_thread(input, ...)`.
- Nueva variable de configuración: `AUTOMATION_CHECK_INTERVAL` (segundos,
  default `30`).
- Tests con un `core_factory` de prueba (no golpea ningún LLM real) para
  triggers, storage, motor y tools; verificación de que
  `AutoDenyConfirmationProvider` siempre deniega.
- Verificado manualmente end-to-end con el LLM real: (1) le pedí a JARVIS por
  chat que creara una automatización (`every:1m`) — la tool
  `crear_automatizacion` la guardó en el vault; (2) corrí
  `AutomationEngine.check_once()` y disparó la automatización con un
  `JarvisCore` propio, actualizando `ultima_ejecucion` en la nota; (3)
  arranqué una automatización que intentaba guardar una nota (tool MEDIUM) y
  confirmé que `AutoDenyConfirmationProvider` la bloqueó — JARVIS respondió
  que la acción no fue autorizada, y la nota no se creó.

**No incluido en Fase 8**: condiciones complejas más allá de lenguaje natural
en el propio prompt (no hay un DSL de condiciones), reintentos automáticos si
una ejecución falla, notificaciones nativas de Windows (siguen siendo texto/
voz/UI), edición de automatizaciones existentes desde la GUI (se gestionan
por chat o a mano en el vault).

## Criterios de salida de Fase 8

- [ ] `pytest` pasa sin errores (sin golpear ningún LLM real en la suite).
- [ ] JARVIS puede crear una automatización por chat/voz/GUI usando
      `crear_automatizacion`, y queda guardada como nota en
      `Automatizaciones/` con su trigger.
- [ ] `AutomationEngine` dispara una automatización cuyo trigger ya venció, y
      actualiza `ultima_ejecucion` tras ejecutarla.
- [ ] Una automatización que intenta usar una tool MEDIUM+ queda bloqueada
      por `AutoDenyConfirmationProvider` — nunca ejecuta una acción riesgosa
      sin supervisión.
- [ ] El motor corre en paralelo al chat (texto, voz o GUI) sin bloquearlo ni
      ser bloqueado por él.

Solo cuando estos criterios estén verificados se debe empezar la Fase 9.

## Fase 9 — Agentes especializados (alcance de esta entrega)

**Objetivo**: que JARVIS pueda repartir tareas entre "especialistas" en vez
de resolver todo con un único conjunto de herramientas genéricas —
reutilizando el mismo `JarvisCore` que ya orquesta LLM + tools + permisos,
no un framework de agentes nuevo y paralelo.

Incluye, en `app/agents/`:
- **`AgentSpec`** (`specs.py`): `dataclass` inmutable — `id`, `name`,
  `description` (para que el LLM principal sepa cuándo delegar),
  `system_prompt` (la persona/instrucciones del agente) y `tool_names` (el
  subconjunto de nombres de tools, del registro completo, al que ese agente
  tiene acceso).
- **`AGENT_SPECS`**: cuatro agentes definidos sobre las tools que ya existen
  desde fases anteriores — no se creó ninguna tool nueva de dominio, solo se
  reorganizó el acceso a las existentes:
  - **CodingAgent** (`coding`): archivos + `ejecutar_comando` (PowerShell) —
    escribe y corre código.
  - **ResearchAgent** (`research`): búsqueda/lectura en la memoria
    (Obsidian) + lectura de archivos — investiga sobre información que ya
    existe.
  - **FileAgent** (`files`): leer/escribir/listar archivos y carpetas.
  - **SystemAgent** (`system`): apps, ventanas e info del sistema.
- **`DelegateToAgentTool`** (`app/tools/agents.py`, tool `delegar_tarea`,
  riesgo `SAFE`): construye un `JarvisCore` **nuevo y aislado** para la
  tarea delegada — contexto de conversación propio (no ve ni contamina el
  chat en curso), pero **reutiliza el mismo `LLMProvider` y
  `PermissionManager`** del agente que delegó. Esto es deliberado: delegar
  es solo una decisión de enrutamiento, no un atajo de permisos — las tools
  MEDIUM/HIGH que el agente especializado intente usar siguen pidiendo
  confirmación exactamente igual que si las hubiera usado JARVIS
  directamente. El subconjunto de tools de cada agente sale de intersectar
  `AgentSpec.tool_names` con las tools que ya recibió el `JarvisCore` que
  delega — un agente nunca gana acceso a una tool bloqueada que el usuario
  no habilitó.
- `main.py`: `_build_jarvis_core()` arma `DelegateToAgentTool` después de
  construir `provider`/`tools`/`permissions` (a diferencia del resto de las
  tools, no vive en `build_tool_registry()` porque depende de esas tres
  cosas, no solo del vault) y la agrega al registro final. El system prompt
  base ahora le sugiere a JARVIS delegar cuando la tarea encaja claramente
  en la especialidad de alguno de los cuatro agentes.
- Tests: `AGENT_SPECS` (ids consistentes, cada agente con tools/persona no
  vacías) y `DelegateToAgentTool` con un `LLMProvider` de prueba que graba
  qué tools y qué mensajes recibió — verifica el filtrado por agente, el
  prompt armado (persona + tarea), el rechazo de un agente desconocido, y
  que reutiliza el mismo `PermissionManager` (una tool MEDIUM+ del agente
  delegado sigue pasando por `authorize()`).
- Verificado manualmente end-to-end con el LLM real: (1) le pedí a JARVIS
  que delegara al SystemAgent consultar el estado del sistema, y devolvió
  datos reales (CPU/memoria/disco/batería) obtenidos por el sub-agente; (2)
  le pedí que delegara al FileAgent (que no tiene `info_sistema`) la misma
  consulta, y el sub-agente reconoció correctamente que no tenía esa
  herramienta en vez de inventar una respuesta — confirma que el filtrado
  por especialidad es real, no solo una descripción en el prompt.

**No incluido en Fase 9**: agentes que persistan estado propio entre
delegaciones (cada delegación es un `JarvisCore` nuevo, sin memoria de
delegaciones anteriores más allá de lo que ya está en el vault), delegación
anidada (ningún `AgentSpec` incluye `delegar_tarea` en su `tool_names` — un
agente especializado no puede delegar a su vez), un router que decida solo
qué agente usar sin pasar por el LLM principal.

## Criterios de salida de Fase 9

- [ ] `pytest` pasa sin errores (sin golpear ningún LLM real en la suite).
- [ ] JARVIS puede delegar una tarea a un agente especializado vía
      `delegar_tarea`, y la tarea se resuelve usando solo las tools de ese
      agente.
- [ ] Un agente especializado sin acceso a una tool no puede usarla — el
      filtrado es real (verificado con tools de prueba en los tests, y con
      el LLM real en la verificación manual).
- [ ] Una tool MEDIUM/HIGH usada por un agente delegado sigue pasando por el
      mismo `PermissionManager` (y por lo tanto pidiendo confirmación) que
      si la usara JARVIS directamente — delegar no es un atajo de permisos.

Solo cuando estos criterios estén verificados se debe empezar la Fase 10.

## Fase 10 — Multi-Model Intelligence (alcance de esta entrega)

**Objetivo**: pasar de "un proveedor LLM a la vez" a un sistema que reparte
cada turno entre varios proveedores configurados según el tipo de tarea, la
capacidad confirmada de cada modelo, y su salud reciente — con fallback
automático cuando uno falla (rate limit, caída, timeout), sin que
`JarvisCore` tenga que saber que existe más de un proveedor.

Incluye:
- **`docs/NVIDIA_EVALUATION.md`**: auditoría real (WebSearch/WebFetch contra
  documentación oficial de NVIDIA cuando cargó, fuentes de terceros
  marcadas como tales cuando no) de NVIDIA NIM como proveedor candidato —
  autenticación, endpoint, modelos, tool calling, límites, costo. Ningún
  precio ni límite se inventó: donde no se pudo confirmar, quedó marcado
  `UNKNOWN` explícitamente. Decisión: **integrar, como opcional**, con el
  modelo fijado a uno con tool calling confirmado
  (`meta/llama-3.3-70b-instruct`), nunca "el catálogo completo" a ciegas.
- **`NVIDIAProvider`**: no es una clase nueva — es `OpenAICompatibleProvider`
  (la misma que ya usan Groq/OpenRouter) apuntando a
  `https://integrate.api.nvidia.com/v1`, porque la API de NVIDIA NIM es
  OpenAI-compatible (confirmado en documentación oficial). Agregar un
  proveedor nuevo así de barato es exactamente la ventaja de no haber
  creado antes una clase por proveedor cuando comparten el mismo formato de
  wire.
- **`app/ai/routing/`** (paquete nuevo):
  - `task_types.py`: `TaskType` (GENERAL, CODING, REASONING, VISION,
    TOOL_USE, AGENTIC, FAST_RESPONSE, LONG_CONTEXT, SUMMARIZATION) +
    `classify_task()`, un clasificador heurístico por palabras clave — no
    le pregunta a un LLM qué tipo de tarea es (eso costaría una llamada
    extra a un proveedor por cada turno).
  - `capabilities.py`: `CAPABILITY_REGISTRY`, solo con capacidades
    confirmadas (empíricamente en este proyecto, o en documentación oficial
    del proveedor) — cada entrada documenta en `notes` de dónde sale cada
    `True`. `context_window` queda en `None` en vez de inventar un número
    cuando no se confirmó.
  - `errors.py`: `ProviderError`/`ProviderTimeoutError`/
    `ProviderRateLimitError`/`ProviderUnavailableError` + 
    `normalize_provider_error()` — traduce excepciones crudas de
    cualquier SDK (google-genai, openai, anthropic) a estas categorías por
    mensaje/tipo, para que el router no tenga que conocer la jerarquía de
    excepciones de cada proveedor.
  - `health.py`: `ProviderHealthTracker` — registra salud a partir de
    resultados reales de llamadas (nunca hace requests solo para "chequear
    salud"). Un proveedor rate-limited/caído queda en cooldown (60s/30s)
    antes de volver a intentarlo como primera opción.
  - `router.py`: **`ModelRouter`**, que implementa `LLMProvider` — para
    `JarvisCore` es un proveedor más (Dependency Inversion). Clasifica la
    tarea, rankea los proveedores configurados por capacidad/salud/costo, y
    hace fallback al siguiente si el elegido falla, hasta
    `MAX_PROVIDER_ATTEMPTS=4` proveedores distintos (`MAX_RETRIES_PER_PROVIDER=1`
    reintento por proveedor antes de pasar al siguiente — nunca reintento
    infinito). El proveedor primario siempre queda como último recurso,
    incluso si el modo de costo o su salud lo sacaron del ranking normal.
- **`AI_COST_MODE`** (`free_only` por defecto | `any`): en `free_only`, el
  router nunca elige automáticamente un proveedor de costo `paid` o
  `unknown` (NVIDIA queda en `unknown` por límites no publicados,
  Anthropic en `paid`) — el usuario los puede seguir usando manualmente
  (`LLM_PROVIDER=nvidia`), pero el router no los elige solo.
- **`main.py`**: `_build_jarvis_core()` arma un `ModelRouter` con
  `build_all_configured_providers()` (un `LLMProvider` por cada key
  presente en `.env`) en vez de un único proveedor — sin cambiar una sola
  línea de `JarvisCore`. `python main.py --providers`: diagnóstico que
  muestra qué proveedores están configurados y su estado, sin hacer ninguna
  llamada de red (no es un health check en vivo).
- **Observabilidad**: cada llamada del router deja un log
  `[AI] task=... provider=... status=... latency=...Xs attempt=N` — nunca
  el contenido del prompt ni la API key (solo se loguea el *tipo* de
  excepción, nunca su mensaje crudo, que podría traer texto sensible de
  algún SDK).
- **Seguridad**: `FileAccessPolicy`, `SecretScanner`, `PermissionManager` y
  el fix de historial de la Fase 9.5 no se tocaron — el router solo
  reemplaza qué objeto implementa `LLMProvider`, todo lo que pasa *antes*
  (tools, permisos, memoria) sigue exactamente igual.
- Tests: 54 nuevos (clasificador de tareas, registro de capacidades,
  normalización de errores, tracker de salud, y el router en sí — routing,
  fallback, límite de intentos, modo `free_only`, y que nunca logea
  secretos ni contenido de prompts).
- Verificado con proveedores reales (Google/Groq/OpenRouter, los
  configurados en este entorno): conversación normal, pregunta de coding,
  pregunta de razonamiento, uso de herramienta, conversación larga, voz
  (con TTS real), fallback real (forzando una key inválida en el primario y
  confirmando que el router recuperó una respuesta real de otro
  proveedor), y el caso de "todos los proveedores fallan" lanzando
  `ProviderUnavailableError` en vez de colgarse. NVIDIA no se probó en vivo
  (sin `NVIDIA_API_KEY` disponible en este entorno) — cubierto solo por
  tests unitarios con mocks hasta que el usuario configure una key real.

**No incluido en Fase 10**: visión real (task type `VISION` existe y el
ranking prefiere proveedores con `vision=True`, pero JARVIS todavía no
recibe imágenes — eso es la Fase 11); un clasificador de tareas basado en
LLM (el heurístico por palabras clave es deliberadamente simple); modelos
locales/offline (Fase 12); `NVIDIA_MODEL`/`base_url` configurables por
tarea (un solo modelo NVIDIA fijo, el que tiene tool calling confirmado).

## Criterios de salida de Fase 10

- [ ] `pytest` pasa sin errores (0 regresiones sobre el baseline de 246).
- [ ] JARVIS sigue funcionando exactamente igual con un solo proveedor
      configurado (comportamiento histórico preservado).
- [ ] Con más de un proveedor configurado, si el primario falla, el router
      recupera una respuesta real de otro proveedor sin que el usuario lo
      note (mismo turno, misma respuesta esperada).
- [ ] `AI_COST_MODE=free_only` nunca elige automáticamente un proveedor de
      costo `paid` o `unknown`.
- [ ] `python main.py --providers` muestra el estado sin hacer ninguna
      llamada de red y sin mostrar ninguna API key.
- [ ] `docs/NVIDIA_EVALUATION.md` no contiene ningún precio o límite
      inventado — todo lo no confirmado está marcado `UNKNOWN`.

Solo cuando estos criterios estén verificados se debe empezar la Fase 11.

## Fase 11 — Visión (alcance de esta entrega)

**Objetivo**: darle a JARVIS la capacidad de "ver" la pantalla del usuario
cuando se lo piden — no OCR tradicional (un binario externo como Tesseract
que solo lee caracteres), sino análisis real con un modelo multimodal, que
entiende contexto, elementos de UI y contenido visual además de texto.

Incluye:
- **`Message.images: list[bytes]`** (`app/interfaces/llm_provider.py`):
  campo nuevo, opcional, sobre la misma interfaz de la Fase 2 — no una
  estructura de datos paralela. Cada proveedor traduce las imágenes a su
  propio formato de wire (verificado contra los SDKs instalados, no
  adivinado): `types.Part.from_bytes(...)` para Gemini, un bloque
  `{"type": "image", "source": {...}}` en base64 para Anthropic, y
  `{"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}`
  para el formato OpenAI-compatible (Groq/OpenRouter/NVIDIA).
- **`app/vision/capture.py`**: `ScreenCapture` implementa la interfaz
  `VisionProvider` (`app/interfaces/vision_provider.py`, definida desde la
  Fase 1 y sin implementación hasta ahora) — `capture_screen()` captura la
  pantalla 100% local vía Pillow (`ImageGrab.grab()`), sin ningún binario
  externo ni dependencia de red.
- **`app/tools/vision.py`**: `ScreenAnalysisTool` (tool `analizar_pantalla`,
  riesgo `MEDIUM` — captura y envía la pantalla completa a un proveedor de
  IA, más invasivo que listar títulos de ventana). Captura la pantalla,
  arma un `Message` con la imagen, y llama directo al mismo `LLMProvider`
  (en la práctica, el `ModelRouter` de la Fase 10) que ya tiene el
  `JarvisCore` que la construye — no un cliente de API aparte, mismo patrón
  que `DelegateToAgentTool` (Fase 9). El resultado pasa por `SecretScanner`
  (Fase 9.5) antes de devolverse, igual que `ReadFileTool`.
- **`ModelRouter` detecta VISION por la imagen, no por palabras clave**:
  `classify_task_from_messages()` ahora mira primero si el último mensaje
  trae `images` — si las trae, la tarea es `TaskType.VISION` sin importar
  el texto (una señal mucho más confiable que adivinar por palabras). El
  ranking ya penalizaba fuertemente a los proveedores sin `vision=True`
  desde la Fase 10; con esto, un pedido de análisis de pantalla llega
  siempre al proveedor correcto (Google, con `vision=True` registrado) en
  vez del proveedor primario si este no tiene visión.
- **`conversation_validator.py`**: el chequeo de "mensaje completamente
  vacío" ahora también considera `images` — un mensaje de solo-imagen
  (sin texto) ya no se marcaba incorrectamente como inválido.
- Tests: 16 nuevos (formato de imagen en los tres proveedores, captura de
  pantalla, la tool completa —incluido el bloqueo por `SecretScanner`—,
  detección de VISION por imagen en el clasificador y en el router
  end-to-end, y el validador con mensajes de solo-imagen).
- Verificado con una captura real de la pantalla de esta máquina, enviada a
  Gemini de verdad: identificó correctamente qué aplicación estaba en
  pantalla. Verificado también con el `JarvisCore` completo — sin nombrarle
  la tool explícitamente, JARVIS decidió solo usar `analizar_pantalla` al
  preguntarle en lenguaje natural qué había en pantalla, y respondió
  correctamente. Confirmado que `analizar_pantalla` (riesgo `MEDIUM`) pide
  confirmación como cualquier otra tool de su nivel.

**No incluido en Fase 11**: OCR tradicional (deliberado — un modelo
multimodal ya cubre esa necesidad y más); que el usuario adjunte imágenes
propias desde la GUI (no hay UI de carga de archivos; el flujo es
"JARVIS mira la pantalla", no "el usuario sube una foto"); grabación de
video o análisis de pantalla continuo (una captura puntual por pedido, no
un stream).

## Criterios de salida de Fase 11

- [ ] `pytest` pasa sin errores (0 regresiones sobre el baseline de 300).
- [ ] `analizar_pantalla` captura la pantalla real y devuelve un análisis
      correcto de un proveedor de IA real.
- [ ] JARVIS decide usar `analizar_pantalla` por su cuenta ante un pedido en
      lenguaje natural sobre la pantalla, sin que se la nombren
      explícitamente.
- [ ] El `ModelRouter` enruta un mensaje con imagen a un proveedor con
      `vision=True`, no al primario si este no tiene visión.
- [ ] `analizar_pantalla` pide confirmación (riesgo `MEDIUM`) como
      cualquier otra tool de su nivel — nunca se salta `PermissionManager`.
- [ ] Un resultado de análisis que contenga algo que parezca un secreto
      queda bloqueado por `SecretScanner`, igual que `leer_archivo`.

Solo cuando estos criterios estén verificados se debe empezar la Fase 12.

## Fase 12 — Offline (alcance de esta entrega)

**Objetivo**: que JARVIS siga respondiendo aunque no haya internet, o
aunque todos los proveedores en la nube fallen (rate limit, caída,
timeout) — un modelo local como último recurso en vez de un error crudo, y
un mensaje claro en el caso extremo de que ni siquiera eso esté disponible
("modo degradado").

Backend local elegido: **Ollama** (decisión del usuario entre Ollama,
`llama-cpp-python` embebido, o solo modo degradado sin modelo local — ver
`docs/MULTI_MODEL_ARCHITECTURE.md` para el detalle). Ollama expone un
endpoint OpenAI-compatible en `localhost:11434`, así que se integra
reutilizando `OpenAICompatibleProvider` — sin escribir un cliente nuevo.

Incluye:
- **`OLLAMA_ENABLED` / `OLLAMA_MODEL` / `OLLAMA_BASE_URL`**
  (`app/core/config.py`): Ollama se gatilla por un booleano, no por la
  presencia de una API key — no la necesita, corre 100% local. Sin
  `OLLAMA_ENABLED=true`, JARVIS funciona exactamente igual que antes de esta
  fase.
- **`app/ai/providers/factory.py`**: nueva rama `"ollama"` en
  `_build_provider()` (mismo `OpenAICompatibleProvider` que Groq/OpenRouter/
  NVIDIA, solo cambia `base_url`), con un placeholder de API key no secreto
  (el SDK de OpenAI exige un string no vacío, pero nunca sale de
  `localhost`). `build_all_configured_providers()` lo agrega al
  `ModelRouter` solo si `OLLAMA_ENABLED=true`.
- **Hallazgo real sobre tool calling**: el catálogo de Ollama
  (`GET /api/tags`) reporta `"capabilities": ["completion", "tools"]` para
  el modelo instalado, pero una llamada real a
  `POST /v1/chat/completions` con un array `tools` NO produjo un
  `tool_calls` estructurado — el modelo alucinó un bloque de texto con
  forma de llamada a función, con `finish_reason="stop"`. Por eso
  `capabilities.py` registra `tool_calling=False` para Ollama pese a lo que
  dice su propio catálogo — no se puede confiar en esa etiqueta sin
  verificarla.
- **`ModelRouter` no le manda `tools` a un proveedor sin `tool_calling`
  confirmado** (`app/ai/routing/router.py`, `_try_provider()`): antes de
  llamar a `provider.generate()`, si `get_capability(provider_id)` dice
  `tool_calling=False`, el schema de `tools` se retira (se pasa `None`).
  Mejor una respuesta de texto limpia que una alucinación con forma de tool
  call que nunca se ejecuta.
- **"Modo degradado" en `JarvisCore.think()`**: si el `ModelRouter` agota
  todos los proveedores configurados (incluido Ollama, si está habilitado)
  y lanza `ProviderUnavailableError`, `think()` ya no deja que la excepción
  reviente la conversación — responde con un mensaje claro en español y lo
  guarda en el historial como cualquier otra respuesta del asistente. Esto
  es un catch específico de `ProviderUnavailableError`: `ConversationValidationError`
  (un bug real de historial corrupto) sigue propagándose sin cambios.
- Tests: 2 nuevos en `test_model_router.py` (retiene `tools` para un
  proveedor con `tool_calling=True`, lo retira para uno con `False`), 2
  nuevos en `test_jarvis_core.py` (mensaje de modo degradado, y que
  `ConversationValidationError` sigue sin capturarse), y cobertura de
  dispatch/config para Ollama en `test_provider_factory.py` y
  `test_config.py`.
- Verificado en vivo contra el Ollama real instalado en esta máquina
  (`mistral:latest`): (1) responde normalmente sin `tools`; (2) con un
  schema de `tools` de por medio, el router lo retira y Ollama responde en
  texto plano sin alucinar un tool call; (3) con un proveedor en la nube
  roto y Ollama configurado como fallback, el `ModelRouter` cae a Ollama
  automáticamente y responde; (4) sin ningún proveedor disponible (ni
  siquiera Ollama), `JarvisCore.think()` devuelve el mensaje de modo
  degradado en vez de reventar, y ese mensaje queda en el historial.

**No incluido en Fase 12**: `llama-cpp-python` embebido (Ollama cubre la
necesidad sin ese trabajo extra); descarga/gestión automática de modelos
de Ollama desde JARVIS (el usuario instala Ollama y hace `ollama pull` por
su cuenta, igual que instala Python o Git); STT/TTS offline forzado (ya son
100% locales desde la Fase 3, no cambia nada acá); un modo "sin internet"
explícito y detectado activamente — el modo degradado es reactivo (ocurre
cuando todos los proveedores fallan), no un chequeo proactivo de
conectividad.

## Criterios de salida de Fase 12

- [ ] `pytest` pasa sin errores (0 regresiones sobre el baseline de 317).
- [ ] Con Ollama corriendo localmente y `OLLAMA_ENABLED=true`, el
      `ModelRouter` puede usarlo como fallback si el proveedor primario
      falla — verificado con una respuesta real, no mockeada.
- [ ] El `ModelRouter` nunca le manda el schema de `tools` a un proveedor
      con `tool_calling=False` registrado en `capabilities.py`.
- [ ] Si absolutamente ningún proveedor responde, `JarvisCore.think()`
      devuelve un mensaje claro de modo degradado en vez de propagar la
      excepción — y ese mensaje queda en el historial de la conversación.
- [ ] `ConversationValidationError` (bug real de historial) sigue
      propagándose sin capturarse — el catch de modo degradado es
      específico de `ProviderUnavailableError`, no un `except Exception`
      amplio.
- [ ] Sin `OLLAMA_ENABLED=true`, JARVIS funciona exactamente igual que
      antes de esta fase (Ollama nunca aparece en el `ModelRouter`).

Solo cuando estos criterios estén verificados se debe empezar la Fase 13.

## Fase 12 Definitiva — Desktop App (extensión de la Fase 12)

**Objetivo**: que JARVIS deje de sentirse como "un proyecto Python en una
carpeta" y pase a ser una app de escritorio real — HUD animado con
secciones de navegación, reactividad de audio real (no decorativa), bandeja
del sistema, hotkey global, autostart con Windows, y confirmaciones de
tools estructuradas. Reutiliza `JarvisCore`/`ModelRouter`/voz/visión/
memoria/seguridad sin tocarlos — es una capa de UI/UX y de integración con
el sistema operativo, no una reconstrucción del cerebro.

Incluye:
- **Vocabulario de estados real**: `_set_state()` ahora manda
  `{name, detail}` en vez de un string — nuevos estados `executing`
  (con el nombre de la tool) y `vision` (scanline/radar en el núcleo
  durante `analizar_pantalla`), y un estado `error` real que antes no
  existía (los fallos volvían silenciosamente a `idle`).
- **`JarvisCore.on_tool_start`**: hook opcional (`None` por defecto, cero
  impacto en callers existentes) que avisa qué tool se está por ejecutar
  — mismo patrón que `AutomationEngine.on_result`. `JarvisCore` sigue sin
  saber nada de GUI.
- **Reactividad de audio real, no decorativa**: nivel RMS real del
  micrófono (`on_level` en `PushToTalkRecorder`/`ContinuousListener`,
  antes calculado y descartado) empuja el waveform mientras JARVIS
  escucha. Del lado de TTS, `EdgeTTSProvider` pide a edge-tts sus eventos
  reales `WordBoundary` (offsets en ticks de 100ns, verificado en vivo) y
  los reproduce contra el reloj de pared mientras suena el audio —un pulso
  por palabra real, no aleatorio—; `SapiTTSProvider` usa el evento real
  `'started-word'` de pyttsx3/SAPI. Es reactividad por cronograma de
  palabras, no análisis de amplitud de la señal (decodificar audio
  agregaría una dependencia nueva y un punto de fragilidad para el
  empaquetado — ver `docs/ARCHITECTURE.md`).
- **Confirmaciones estructuradas**: `PermissionManager.authorize()` detecta
  (duck typing) si el proveedor de confirmación implementa `confirm_tool()`
  y le manda nombre/riesgo/detalles/parámetros por separado en vez de un
  string aplanado — `ConsoleConfirmationProvider`/`AutoDenyConfirmationProvider`
  no lo implementan y siguen exactamente igual que antes.
- **Rediseño de HUD**: sidebar de navegación (Chat/Visión/Memoria/
  Herramientas/Automatizaciones/Agentes/Estado/Configuración), panel de
  proveedores LLM con estado real (`app/ui/provider_status.py`, reusa
  `ModelRouter.status_report()` y `build_all_configured_providers()`;
  NVIDIA configurado-pero-nunca-llamado muestra `PENDIENTE DE VALIDACIÓN`,
  un `HealthStatus` nuevo puramente de presentación; Ollama tiene el único
  probe de red proactivo permitido, acotado a `localhost` y solo cuando su
  estado sigue `UNKNOWN`), panel de estado del sistema derivado de estado
  real (nunca hardcodeado), métricas de hardware (CPU/RAM/red vía
  `psutil`; GPU siempre `N/A` — no hay API confiable multi-vendor sin
  agregar una dependencia específica de NVIDIA que mentiría en el resto
  del hardware).
- **Bandeja del sistema** (`app/ui/tray.py`, `pystray`): minimizar en vez
  de cerrar (`window.events.closing`), menú Abrir/Escuchar/Estado/
  Configuración/Salir.
- **Hotkey global** (`app/ui/hotkey.py`, `pynput.keyboard.GlobalHotKeys`,
  ya era una dependencia — cero librerías nuevas): `Ctrl+Alt+J` por
  defecto, activa la escucha continua.
- **Cierre ordenado**: `JarvisWindow.shutdown()` cancela toda tarea de
  fondo (voz, wake word, motor de automatizaciones), para el hotkey y la
  bandeja — antes de esto, cerrar la ventana simplemente abandonaba esas
  tareas sin cancelarlas.
- **Autostart** (`app/core/autostart.py`, `winreg`, `HKCU...\Run` —
  por-usuario, reversible, sin admin): `enable_autostart()` /
  `disable_autostart()` / `is_autostart_enabled()`, con prompt de primer
  arranque persistido en `ui_state.json`.
- Tests: ~70 nuevos (estados, `on_tool_start`, nivel de mic, WordBoundary
  de edge-tts con conversión de ticks, evento `started-word` de SAPI,
  confirmaciones estructuradas con regresión del camino plano, panel de
  proveedores tabla por tabla, bandeja y hotkey con `pystray`/`pynput`
  mockeados por completo, autostart contra una subclave de registro
  descartable — nunca la `Run` real del usuario).
- Verificado en vivo: `python main.py --gui` arranca sin excepciones,
  procesa turnos reales (log confirma `[AI] task=... status=success`), y
  la bandeja/hotkey/autostart fueron ejercitados manualmente durante la
  corrida (el archivo `ui_state.json` quedó con `autostart_prompted: true`
  tras la interacción real con el prompt de primer arranque).

**Limitación honesta de esta verificación**: no pude capturar una captura
de pantalla limpia de la ventana desde el entorno de automatización de
esta sesión (las herramientas de captura devolvían el editor en primer
plano en vez del compositor real del escritorio — una limitación del
entorno de ejecución de comandos, no de JARVIS). El proceso corrió sin
errores, proceso turnos reales de principio a fin, y el prompt de
autostart quedó registrado como resuelto — evidencia indirecta de que la
ventana sí se renderizó y fue usada en la pantalla real — pero la
verificación visual del rediseño (colores, animaciones, disposición de
paneles) queda pendiente de una revisión manual directa.

**No incluido todavía**: empaquetado en `JARVIS.exe` (ver sección de
empaquetado más abajo, es el siguiente paso), rebinding de hotkey en vivo
desde la UI (solo se muestra, de solo lectura), formulario de "crear
automatización" en el panel (el panel de Automatizaciones es de solo
lectura + habilitar/deshabilitar).

Fase 12 Definitiva es la última completada hasta ahora — queda pendiente
la Fase 13 (Integración móvil).

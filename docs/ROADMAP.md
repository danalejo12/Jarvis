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
| 8 | Automatización | `AutomationEngine` (trigger → condition → action) | ✅ Completada (esta entrega) |
| 9 | Agentes especializados | CodingAgent, ResearchAgent, FileAgent, SystemAgent, ... | ✅ Completada (esta entrega) |
| 10 | Visión | Screenshots, OCR, análisis de pantalla | ⏳ Pendiente |
| 11 | Offline | Modelos locales, modo degradado | ⏳ Pendiente |
| 12 | Integración móvil | Cliente remoto sobre la API del orquestador | ⏳ Pendiente |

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

Fase 9 es la última completada hasta ahora — quedan pendientes la Fase 10
(Visión), 11 (Offline) y 12 (Integración móvil).

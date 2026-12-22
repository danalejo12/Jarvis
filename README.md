# JARVIS

## Manos y cerebro visible

El chat principal recupera memoria real del vault en cada turno y registra
fuentes y acciones en `Sistema/Cerebro/Inicio.md`, visible desde Obsidian.
Hay CRUD de borradores y organización de Gmail, un adaptador OAuth para
Hotmail/Outlook, edición de documentos Word/Excel y fotografías con ajustes
locales o IA de calidad alta. WhatsApp permite mensajes, archivos y acciones
sobre mensajes propios observados por el puente. El navegador muestra y
descarga los artefactos generados.

Las cuentas necesitan vinculación; las capacidades y límites están descritos
en [la guía de activación](docs/HANDS-AND-BRAIN-SETUP.md). Pide
«diagnostica mis integraciones» para ver lo que falta. Consulta
[la verificación](docs/HANDS-AND-BRAIN-VERIFICATION.md) para distinguir pruebas
locales, APIs simuladas y conexiones aún pendientes.

## Investigación de servicios freelance

Desde Telegram o el navegador: «Ejecuta el workflow Descubrir servicios freelance».
JARVIS busca enlaces mediante el buscador y propone servicio, alcance, precio
estimado y borradores; no envía postulaciones ni gasta. Los reportes se guardan
y se recuperan con `consultar_investigacion_freelance`.
Upwork requiere integración y caso de uso aprobados para automatizar interacciones.
Ver [evidencia y límites](docs/FREELANCE-VERIFICATION.md).

Agente de IA personal para Windows: cerebro (LLM), memoria (Obsidian), voz
(STT/TTS), interfaz y control del computador, orquestados como sistemas
independientes conectados por interfaces bien definidas.

Ver [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) para el diseño completo,
[docs/ROADMAP.md](docs/ROADMAP.md) para el plan de fases, y
[docs/MULTI_MODEL_ARCHITECTURE.md](docs/MULTI_MODEL_ARCHITECTURE.md) para
cómo JARVIS reparte cada turno entre varios proveedores de IA.

## Estado actual: Fase 12 Definitiva — Desktop App

JARVIS piensa, escucha y habla, actúa sobre Windows con permiso y auditoría,
recuerda de una sesión a otra, y tiene **una interfaz gráfica propia**: un
HUD oscuro y animado (`python main.py --gui`) con sidebar de navegación
(Chat, Visión, Memoria, Herramientas, Automatizaciones, Agentes, Estado,
Configuración), un núcleo central que reacciona con estados reales
(pensando, ejecutando una tool, analizando la pantalla, hablando) y con
**audio real** — el nivel del micrófono mientras escuchás, y un pulso por
cada palabra que JARVIS realmente dice (no una animación aleatoria).

Corre desde la **bandeja del sistema** (minimiza en vez de cerrarse), se
activa con un **hotkey global** (`Ctrl+Alt+J`, configurable) sin importar
qué ventana tengas al frente, y puede **iniciarse solo con Windows**
(activable desde el panel de Configuración, reversible en cualquier
momento). Las confirmaciones de herramientas ahora muestran el nombre, el
nivel de riesgo y los parámetros de forma estructurada, no solo un texto.

Puede **actuar solo**: pídele que cree una automatización ("todos los días a
las 8am dime el clima", "cada 30 minutos revisa si tengo notificaciones") y
JARVIS la ejecutará según su horario, sin que se la tengas que pedir cada
vez — corre en paralelo al chat, con un `JarvisCore` propio y sin poder
ejecutar acciones de riesgo medio/alto sin supervisión.

Reparte tareas entre **agentes especializados**: si le pedís algo que
encaja claramente en programación, investigación, gestión de archivos o
control del sistema, JARVIS puede delegárselo a un sub-agente enfocado solo
en esa tarea, en vez de resolverlo con herramientas genéricas.

**No depende de un solo proveedor de IA**: soporta **Google Gemini**,
**Groq**, **OpenRouter**, **Anthropic** y **NVIDIA NIM** simultáneamente.
Si el proveedor principal se queda sin cupo, se cae, o tarda demasiado,
JARVIS reintenta automáticamente con otro configurado — sin que lo notes —
eligiendo según el tipo de tarea (código, razonamiento, uso de
herramientas, etc.).

Y **puede ver tu pantalla**: preguntale qué tenés abierto, pedile que lea
texto de una ventana, o que identifique algo visual — captura la pantalla
y la analiza con un modelo de IA con visión, sin que tengas que adjuntar
nada vos.

Y ahora **sigue funcionando sin internet**: si activás Ollama
(configurable, opcional), JARVIS lo agrega como modelo local de respaldo —
si todos los proveedores en la nube fallan (sin conexión, rate limit,
caídos), sigue respondiendo con el modelo local en vez de simplemente
mostrar un error. Y si absolutamente ningún proveedor está disponible ni
siquiera el local, JARVIS te lo dice con un mensaje claro en vez de
romperse.

## Requisitos

- Python 3.11+ (probado con 3.14)
- Windows 10/11 (la voz usa SAPI5, específico de Windows)
- Micrófono y bocinas si vas a usar el modo voz
- Al menos una API key de los proveedores soportados (opcional: sin
  ninguna, JARVIS arranca igual pero sin chat). Podés configurar más de
  una — JARVIS las usa todas, con fallback automático entre ellas:
  - Google Gemini: [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
  - Groq: [console.groq.com/keys](https://console.groq.com/keys)
  - OpenRouter: [openrouter.ai/keys](https://openrouter.ai/keys)
  - Anthropic: [console.anthropic.com](https://console.anthropic.com) (de pago)
  - NVIDIA NIM (opcional): [build.nvidia.com/settings/api-keys](https://build.nvidia.com/settings/api-keys)
    — catálogo gratis sin tarjeta según fuentes públicas, límites exactos no
    publicados oficialmente (ver
    [docs/NVIDIA_EVALUATION.md](docs/NVIDIA_EVALUATION.md))
- Ollama (opcional, sin API key — 100% local): instalá
  [ollama.com](https://ollama.com), descargá un modelo (`ollama pull
  mistral`, por ejemplo) y poné `OLLAMA_ENABLED=true` en `.env`. Sirve como
  respaldo local si todos los proveedores en la nube fallan, o directamente
  como primario si no querés depender de internet ni de ninguna key.

## Instalación

```powershell
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
copy .env.example .env
```

Edita `.env`: define `LLM_PROVIDER` (`google` | `groq` | `openrouter` |
`anthropic` | `nvidia` | `ollama`, el proveedor **primario**), `MODEL` con
el modelo de ese proveedor, y la API key correspondiente. Solo hace falta
rellenar la key del primario para arrancar — pero si rellenás más de una
(`GOOGLE_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`,
`NVIDIA_API_KEY`), JARVIS arma un `ModelRouter` con todas y hace fallback
automático si la primaria falla. Por defecto usa Google Gemini
(`gemini-flash-lite-latest`).

`AI_COST_MODE` (`free_only` por defecto) controla qué proveedores puede
elegir el router automáticamente: en `free_only`, nunca usa uno de costo
pago o no confirmado (Anthropic, NVIDIA) salvo que lo pongas como
`LLM_PROVIDER` explícitamente. Con `python main.py --providers` ves qué
proveedores están configurados, sin hacer ninguna llamada de red.

`OLLAMA_ENABLED=true` agrega Ollama (local, sin API key) al `ModelRouter`
como respaldo — útil si querés que JARVIS siga funcionando sin internet o
cuando los proveedores en la nube fallan ("modo degradado"). El router no
le manda herramientas (`tools`) a Ollama: una prueba real mostró que
alucina llamadas a función en vez de usar el mecanismo real (ver
[docs/MULTI_MODEL_ARCHITECTURE.md](docs/MULTI_MODEL_ARCHITECTURE.md)), así
que con Ollama JARVIS puede charlar pero no ejecutar acciones — para eso
hace falta un proveedor en la nube.

Para voz no hace falta configurar nada más — `STT_PROVIDER` ya viene en
`local` (Whisper) y `TTS_PROVIDER` en `edge` (voces neuronales de Microsoft
Edge, gratis y sin API key). `PUSH_TO_TALK_KEY` (por defecto `f9`) define la
tecla para hablar, y `STT_MODEL` el tamaño del modelo de Whisper (`base` por
defecto; `tiny` es más rápido pero menos preciso).

`AUTOMATION_CHECK_INTERVAL` (por defecto `30` segundos) controla cada cuánto
revisa JARVIS si alguna automatización está lista para ejecutarse.

## Uso

```powershell
.venv\Scripts\python main.py           # chat por texto (consola)
.venv\Scripts\python main.py --voice   # conversación por voz (consola)
.venv\Scripts\python main.py --gui     # interfaz gráfica (texto + voz)
```

También hay un acceso directo listo para usar en `scripts/Iniciar JARVIS.lnk`
(y una copia en el Escritorio) que abre directamente `--gui` con doble clic
— la consola arranca minimizada, así que solo ves la ventana de JARVIS. Para
anclarlo a la barra de tareas: abrilo una vez, y con el ícono ya visible en
la barra, clic derecho → "Anclar a la barra de tareas" (Windows no permite
hacer ese último paso desde un script, solo el usuario puede autorizarlo).

Con la API key del proveedor activo configurada, arranca un chat por consola
o la ventana gráfica (`salir` para terminar el chat de consola, o cerrar la
ventana en modo `--gui`). Sin API key, JARVIS solo imprime su estado.

La primera vez que se usa voz (`--voice` o `--gui`) descarga el modelo de
Whisper (tarda un poco); después queda en caché y funciona sin conexión (la
transcripción es local; la síntesis de voz con `TTS_PROVIDER=edge` sí
necesita internet). Mantén presionada la tecla configurada (`f9` por
defecto) para hablar, suéltala cuando termines. En `--gui`, la voz está
siempre activa en paralelo al chat de texto — no hay que elegir entre uno u
otro. Si la tecla no te funciona, usa el botón de micrófono de la ventana
(ver "Interfaz gráfica" abajo).

## Herramientas

JARVIS puede usar estas tools durante la conversación (texto o voz), sin que
tengas que invocarlas explícitamente — el LLM decide cuándo usarlas:

- Abrir/cerrar aplicaciones, listar procesos en ejecución.
- Listar y controlar ventanas (enfocar, minimizar, maximizar, cerrar).
- CRUD completo de archivos y carpetas: leer, crear/sobrescribir y borrar
  archivos; crear, borrar y mover/renombrar carpetas (`leer_archivo`,
  `escribir_archivo`, `borrar_archivo`, `crear_carpeta`, `borrar_carpeta`,
  `mover_archivo`, `listar_carpeta`).
- Git: estado, diff, log, ramas, add/commit, checkout (`git`).
- Ejecutar tests reales y comandos de PowerShell (`ejecutar_tests`,
  `ejecutar_comando` — este último BLOQUEADO por defecto, ver más abajo).
- Consultar CPU, memoria, disco y batería.
- Guardar, leer, listar y buscar notas en tu memoria (vault de Obsidian);
  ingerir documentos, consultar el grafo de conocimiento y citar fuentes
  (Second Brain — ver sección propia).
- Buscar y traer contenido de la web (Web Research — ver sección propia).
- Buscar, leer y enviar correos de Gmail; listar, crear y borrar eventos
  de Google Calendar (opcional, ver sección "Gmail y Calendar").
- Crear, listar y activar/desactivar automatizaciones.
- Delegar una tarea a un agente especializado (`delegar_tarea`).
- Capturar y analizar la pantalla actual (`analizar_pantalla`).

**No incluido todavía:** búsqueda semántica en la memoria sin activar
`MEMORY_SEMANTIC_ENABLED`, editar automatizaciones existentes desde la
GUI, agentes que se registren en tiempo de ejecución (los cuatro
disponibles son fijos), que el usuario adjunte sus propias imágenes desde
la GUI (por ahora JARVIS solo mira tu pantalla, no recibe archivos), una
terminal interactiva en vivo en la GUI (el panel "Terminal" es un registro
de comandos ya ejecutados, no una shell donde vos tipeás).

## Seguridad y confirmaciones

Antes de ejecutar una acción, JARVIS evalúa su nivel de riesgo — algunas
tools lo ajustan según los parámetros exactos de la operación, no solo
según qué tool es (ej. escribir un archivo nuevo es riesgo medio, pero
sobrescribir uno existente ya es alto; cerrar una ventana es alto, pero
minimizarla o enfocarla es bajo):

- **Bajo** (abrir una app, listar algo): se ejecuta directo.
- **Medio** (escribir un archivo nuevo, cerrar una app): te pide
  confirmación por consola (`s`/`n`) o por modal en la GUI — configurable
  con `CONFIRM_MEDIUM_RISK` en `.env`. La confirmación muestra el detalle
  exacto de la operación (ruta, si es crear o sobrescribir, comando, etc.).
- **Alto** (sobrescribir un archivo existente, cerrar una ventana): siempre
  pide confirmación, sin excepción.
- **Bloqueado** (ejecutar comandos de PowerShell arbitrarios): desactivado
  por defecto. Si necesitas habilitarlo, pon `ENABLE_BLOCKED_TOOLS=true` en
  `.env` — seguirá pidiendo confirmación en cada uso, con una advertencia más
  fuerte.

Las tools de archivos (`leer_archivo`, `escribir_archivo`,
`listar_carpeta`, `buscar_carpeta`) están limitadas por defecto a una
allow-list de carpetas
(el workspace del proyecto, el vault, y lo que agregues en
`DOCUMENTS_ALLOWED` en `.env`) y bloquean rutas sensibles aunque estén
dentro de una carpeta permitida (`.ssh`, `System32`, `Program Files`,
`AppData`, `.env`, credenciales). `leer_archivo` además escanea el
contenido antes de devolvérselo al LLM y lo bloquea si detecta algo que
parezca una clave privada, API key o token — para no filtrar un secreto a
un proveedor de IA remoto.

Con `FULL_DISK_ACCESS=true` en `.env`, esa allow-list deja de limitarse al
workspace/vault/`DOCUMENTS_ALLOWED`: cada unidad local pasa a ser una raíz
permitida (el explorador de archivos de la GUI también lo respeta). `buscar_carpeta`
es la tool que aprovecha esto — le das un nombre (o parte de uno) y
recorre las carpetas permitidas para devolverte la ruta exacta, buscando
primero en tu carpeta de usuario antes que en el resto del disco. Las
rutas sensibles de arriba siguen bloqueadas siempre, incluso en este modo
— pero el resto del disco queda expuesto a lo que le pidas a JARVIS por
chat o voz, así que es un `false` por defecto a propósito.

Cada intento de ejecución (autorizado o no) queda registrado en
`data/jarvis.db`, tabla `audit_log` — timestamp, tool, riesgo, si se
autorizó, y el resultado.

## Interfaz gráfica

`python main.py --gui` abre un HUD oscuro estilo sci-fi (WebView2, incluido
en Windows — no instala nada aparte): un núcleo circular animado en el
centro reacciona a estados reales de JARVIS — inicializando, en espera,
escuchando (con el nivel real de tu voz), pensando, ejecutando una
herramienta (con su nombre), analizando la pantalla, hablando (con un pulso
por cada palabra realmente dicha), o error. Un sidebar a la izquierda
navega entre Chat, Visión, Memoria, Herramientas, Automatizaciones,
Agentes, Estado del sistema y Configuración; a la derecha del chat, paneles
en vivo de proveedores LLM y estado del sistema. Las confirmaciones de
riesgo medio/alto muestran el nombre de la tool, una insignia de riesgo con
color, y los parámetros — no solo un texto plano.

Es la misma ventana para texto y voz — no es necesario elegir un modo:
escribe o mantén presionada la tecla configurada, lo que prefieras en cada
momento.

**Activación por voz sin tecla**: junto al panel de voz hay un botón de
micrófono (🎙). Al activarlo, JARVIS escucha en segundo plano sin que
tengas que mantener ninguna tecla presionada — decí *"jarvis"* (o *"jarvis"*
seguido de tu pedido, ej. *"jarvis, dime la hora"*) y responde. Si solo
decís la wake word, JARVIS saluda por voz y espera tu pedido a
continuación. Es la alternativa recomendada si el push-to-talk (`F9`) no
responde en tu equipo (puede pasar si otra app está usando ese atajo de
teclado, o si el hook de teclado global de Windows queda bloqueado).

## Escritorio

JARVIS corre desde la **bandeja del sistema**: cerrar la ventana la
minimiza en vez de terminar el proceso — sigue escuchando/automatizando en
segundo plano. El ícono de bandeja tiene un menú rápido (Abrir, Escuchar/
Pausar escucha, Estado, Configuración, Salir).

El **hotkey global** `Ctrl+Alt+J` (configurable con `GLOBAL_HOTKEY` en
`.env`) trae la ventana al frente sin importar qué aplicación tengas
abierta, y de paso prende la escucha continua (si la voz ya terminó de
cargar) para que puedas hablarle sin tocar el botón de micrófono. Volver a
presionarlo oculta la ventana de nuevo.

Desde el panel de **Configuración** podés activar que JARVIS **inicie
automáticamente con Windows** — por-usuario, reversible en cualquier
momento, sin necesitar permisos de administrador
(`HKCU\...\CurrentVersion\Run`, nunca `HKLM`). La primera vez que abrís la
GUI, JARVIS te pregunta si querés activarlo.

`MINIMIZE_TO_TRAY=false` en `.env` desactiva la minimización a bandeja (la
ventana se cierra normalmente al hacer clic en la X).

## Automatización

Pídele a JARVIS (por texto, voz o GUI) que cree una automatización, con qué
frecuencia y qué debe hacer, ej.: *"crea una automatización que todos los
días a las 8am me diga el clima"*. JARVIS elige el trigger correcto
(`daily@08:00`, `every:30m`, `once:2026-08-20T10:00`) y la guarda como una
nota más en `Automatizaciones/` dentro del vault — visible y editable a mano
desde Obsidian.

Un motor en segundo plano revisa cada `AUTOMATION_CHECK_INTERVAL` segundos si
alguna está lista, y la ejecuta con su propio contexto (no mezcla lo que
automatiza con tu conversación en curso). Los resultados aparecen como
mensajes 🔔 en el chat/GUI y se leen por voz si tienes TTS activo.

Por seguridad, una automatización nunca puede ejecutar una acción de riesgo
medio o alto sin que haya alguien para autorizarla — como nadie está mirando
la pantalla en ese momento, esas acciones quedan bloqueadas automáticamente
(quedan igual registradas en `audit_log`).

## Workflows

Una automatización es un solo prompt; un **workflow** es una secuencia de
pasos que JARVIS ejecuta en orden, pasando el resultado de cada paso al
siguiente. El orden y las condiciones los decide el workflow, no el LLM.
Descríbele el proceso ("todos los días a las 9 busca mis correos sin leer,
resúmelos y, si te lo apruebo, guarda el resumen en una nota") y JARVIS
escribe el YAML con `crear_workflow`, que lo valida y te pide confirmación.
Se guarda en la base de datos de JARVIS, no en el vault: un workflow
programado corre solo, así que tiene que haber pasado por `crear_workflow`,
no aparecer porque una nota trae un bloque YAML. Para cambiar uno, pídele a
JARVIS que lo reemplace. Ejemplo:

```yaml
nombre: Resumen de correo
trigger: daily@09:00            # opcional, mismo formato que las automatizaciones
entradas:
  limite: 10
pasos:
  - id: correos
    tool: buscar_correo
    args: {consulta: "is:unread", max_resultados: "{{ entradas.limite }}"}
    reintentos: 2               # ante fallos transitorios (red, API)
  - id: resumen
    prompt: "Resume estos correos: {{ pasos.correos.output }}"
    si: pasos.correos.success   # condición (expresión Jinja2)
  - id: ok
    aprobacion: "¿Guardo el resumen?"
  - id: guardar
    tool: guardar_nota
    args: {categoria: Tareas, titulo: "Correo {{ ahora }}", contenido: "{{ pasos.resumen.output }}"}
    si_falla: continue          # stop (default) o continue
```

Tres tipos de paso: `tool` (cualquier tool de JARVIS), `prompt` (un paso de
IA) y `aprobacion` (se pausa hasta que apruebes). Las plantillas usan Jinja2
en modo sandbox. Tools: `crear_workflow`, `listar_workflows`,
`ejecutar_workflow`, `historial_workflows`.

Seguridad: cada paso `tool` pasa por los mismos permisos que en el chat (una
tool de riesgo pide confirmación). Un workflow programado corre sin nadie
presente, así que las aprobaciones y las tools de riesgo medio o alto se
rechazan solas y el workflow se detiene; nunca sigue a ciegas. Un workflow no
puede lanzar otro. En una aprobación, el texto que escribiste en el workflow
aparece separado de los datos que vienen de pasos anteriores (un correo, una
web), marcados como no confiables. Límites: 30 minutos por ejecución, como
mucho una ejecución programada cada 5 minutos, y plantillas sin bloques
`{% %}` ni operaciones que puedan colgar a JARVIS. Cada ejecución queda en la
tabla `workflow_runs`, con el resultado de cada paso.

## Agentes especializados

JARVIS puede delegar una tarea a uno de estos agentes en vez de
resolverla con herramientas genéricas — vos no necesitás invocarlos
explícitamente, JARVIS decide cuándo tiene sentido:

- **CodingAgent**: implementa con el trabajador autónomo (opencode), hace
  commits con git y valida con tests reales antes de dar algo por terminado.
- **ResearchAgent**: busca en tu memoria (Obsidian), tu base de conocimiento
  y la web, citando las fuentes.
- **FileAgent**: lee, escribe y organiza archivos y carpetas.
- **SystemAgent**: controla aplicaciones/ventanas y consulta el sistema.
- **ComputerAgent**: opera apps de escritorio como una persona, en ciclos de
  observar (`leer_interfaz`/`leer_texto`), actuar (`accion_interfaz`: clic,
  escribir, seleccionar, alternar) y verificar el resultado antes del
  siguiente paso. Cada acción pide confirmación.

Cada agente ve solo el subconjunto de herramientas de su especialidad — un
FileAgent, por ejemplo, no puede consultar el estado del sistema aunque se
lo pidas, porque directamente no tiene esa herramienta disponible. Las
acciones que pedirían confirmación (riesgo medio o alto) la siguen pidiendo
igual dentro de un agente delegado: delegar no es un atajo de permisos.

### Catálogo de especialistas

Además de esos agentes, JARVIS tiene un catálogo de especialistas: los
agentes en formato Claude Code (un `.md` por agente, con `name`,
`description` y el prompt en el cuerpo) de `~/.claude/agents`, o de la
carpeta que indiques en `AGENTS_CATALOG_PATH`. Con `buscar_especialista`
encuentra el experto adecuado (SEO, seguridad, finanzas, legal, juegos…) y
con `consultar_especialista` le encarga la tarea. El especialista trabaja
en una conversación aislada con su propio prompt y solo puede leer e
investigar (web, memoria, notas, archivos): son prompts de terceros, así
que no ejecutan comandos, no escriben archivos, no mandan correos ni hacen
clics. Si querés que se haga algo con su respuesta, lo decide JARVIS
contigo. Los archivos se leen en cada consulta: agregar o quitar un
agente no requiere reiniciar.

## OpenCode Autonomous Worker

JARVIS puede delegarle tareas largas de ingeniería de software a
[opencode](https://opencode.ai) (un CLI de terceros, no forma parte de este
repo) para que trabaje **de forma autónoma durante horas** en cualquier
carpeta del equipo, sin bloquear el resto de JARVIS mientras tanto — podés
seguir chateando, usando la voz o la GUI normalmente.

Requiere tener `opencode` instalado (`~/.opencode/bin/opencode.exe`) y
`OPENROUTER_API_KEY` configurada en `.env` (usa
`openrouter/meta-llama/llama-3.3-70b-instruct` por defecto). Sin el
binario, la tool/el panel lo informan claramente en vez de fallar oscuro.

Dos formas de usarlo:
- **Por chat**: pedile a JARVIS que trabaje en un proyecto ("iniciá
  opencode en `C:\...\mi-proyecto` para que implemente X") — la tool
  `opencode_iniciar` arranca la sesión en segundo plano y JARVIS te avisa
  (en el chat, y por voz si la tenés activa) apenas termina.
- **Desde la GUI**: el panel "OpenCode" del sidebar deja elegir la carpeta,
  escribir la tarea, y ver/cancelar sesiones activas o revisar el log de
  cualquier sesión anterior.

`opencode_iniciar` es de **riesgo alto** — siempre pide confirmación: la
sesión corre con permisos de edición y ejecución de comandos sin
supervisión (`--auto`) durante toda su duración.

## Multi-Model Intelligence

JARVIS no depende de un único proveedor de IA. Configurá tantas API keys
como quieras en `.env` (Google, Groq, OpenRouter, Anthropic, NVIDIA) —o
activá Ollama local sin ninguna key— y JARVIS arma un `ModelRouter` con
todas: elige la más adecuada según el tipo
de pedido (código, razonamiento, uso de herramientas, etc.), y si la
elegida falla — se queda sin cupo gratis, se cae, tarda demasiado — pasa
automáticamente a la siguiente configurada, sin que tengas que hacer nada.
Es lo mismo que resolvió un problema real de esta sesión: el nivel gratis
de Gemini tiene un límite bajo de mensajes por minuto, y antes JARVIS se
quedaba sin responder cuando lo alcanzaba; ahora sigue funcionando con otro
proveedor.

`AI_COST_MODE=free_only` (default) evita que el router use automáticamente
un proveedor de pago o de costo no confirmado — ver
[docs/MULTI_MODEL_ARCHITECTURE.md](docs/MULTI_MODEL_ARCHITECTURE.md) para
el detalle completo (capacidades por modelo, fallback, salud de
proveedores) y [docs/NVIDIA_EVALUATION.md](docs/NVIDIA_EVALUATION.md) para
la evaluación de NVIDIA NIM como proveedor.

```powershell
.venv\Scripts\python main.py --providers   # qué proveedores están configurados y su estado
```

## Visión

Preguntale a JARVIS algo sobre lo que tenés en pantalla — "¿qué tengo
abierto?", "leeme el texto de esta ventana", "¿qué error muestra esto?" —
y captura la pantalla actual para analizarla, sin que tengas que sacar una
captura vos ni adjuntar nada. No usa OCR tradicional: le manda la imagen a
un modelo de IA con visión (por ahora, Google Gemini — el único de los
proveedores configurados con esa capacidad confirmada), que entiende
contexto y elementos visuales, no solo texto.

Como cualquier tool de riesgo medio, te pide confirmación antes de
capturar y enviar la pantalla — se está mandando una imagen completa de tu
escritorio a un proveedor de IA externo. Si el análisis detecta algo que
parece un secreto (una clave, un token), no se te muestra, igual que
`leer_archivo`.

Visión local, extra opcional: `pip install -e ".[vision]"`.

- `leer_texto`: OCR local con [RapidOCR](https://github.com/RapidAI/RapidOCR)
  (modelos PP-OCR en ONNX). La imagen no sale del equipo; solo vuelve el
  texto. Lee de la pantalla, o de la cámara si está activada.
- `leer_interfaz`: lee botones, campos y menús de una ventana con sus
  coordenadas, vía UI Automation de Windows
  ([pywinauto](https://github.com/pywinauto/pywinauto)). Solo lectura, pero
  pide confirmación (riesgo medio): lo que muestra una ventana puede ser
  privado. Las apps Electron/web exponen pocos controles; para esas, usa
  `leer_texto`.
- `accion_interfaz`: clic, escribir, seleccionar o alternar un control por su
  nombre exacto en una ventana indicada por título, y devuelve cómo quedó la
  ventana después. Riesgo alto: siempre pide confirmación con la ventana, el
  control y el texto exactos. Si el título o el nombre coinciden con más de
  uno, no adivina: lista los candidatos. Nunca toca campos de contraseña,
  PIN o clave (y si no puede comprobarlo, los trata como tales).
- `analizar_camara`: foto con la webcam (OpenCV) analizada por el modelo con
  visión. Desactivada por defecto (`CAMERA_ENABLED=false`); aun activada,
  cada foto pide confirmación. La cámara se apaga apenas toma la foto.

## Gmail y Calendar

JARVIS puede buscar, leer y enviar correos de Gmail (`buscar_correo`,
`leer_correo`, `enviar_correo`), y listar, crear y borrar eventos de
Google Calendar (`listar_eventos`, `crear_evento`, `borrar_evento`) —
opcional, requiere:

```powershell
pip install -e ".[google]"
```

y un OAuth client ID propio (Google no deja usar uno genérico compartido):

1. [console.cloud.google.com](https://console.cloud.google.com/) → creá un
   proyecto (o usá uno existente).
2. "APIs & Services" → "Library" → habilitá **Gmail API** y **Google
   Calendar API**.
3. "APIs & Services" → "OAuth consent screen" → tipo **External**, agregá
   tu propia cuenta de Google como *test user* (mientras la app no esté
   publicada, solo los test users pueden autenticarse).
4. "APIs & Services" → "Credentials" → "Create Credentials" → **OAuth
   client ID** → tipo **Desktop app**.
5. Descargá el JSON y guardalo como `credentials.json` en la raíz del
   proyecto (ya está en `.gitignore` — nunca se commitea).

La primera vez que JARVIS use una tool de Gmail o Calendar, se abre tu
navegador para el consentimiento — una sola vez; el token queda cacheado
en `data/google_token.json` (también gitignored) y se refresca solo
después. Sin `credentials.json`, esas tools responden con estos mismos
pasos en vez de fallar oscuro.

`enviar_correo` y `borrar_evento` son de riesgo **ALTO** — un correo real
enviado o un evento borrado no se puede deshacer con un `undo`, así que
siempre piden confirmación explícita, sin excepción.

## Telegram

`python main.py --server` inicia el navegador y Telegram en el mismo
proceso cuando hay token y usuarios autorizados. `python run_telegram.py`
es un acceso al mismo servicio: no crea otro cerebro ni otro polling.
Texto, notas de voz, fotografías y documentos pasan por un solo controller,
compartiendo conversación, herramientas, memoria y un único modelo Whisper.
Los permisos se envían exclusivamente al canal que originó la tarea.
Requiere `TELEGRAM_BOT_TOKEN` en `.env` (lo da
[@BotFather](https://t.me/BotFather)).

`TELEGRAM_ALLOWED_USERS` (IDs de Telegram separados por coma, los da
[@userinfobot](https://t.me/userinfobot)) restringe quién puede usar el
bot — **vacío impide iniciar el bot**. Los permisos se piden con botones
Confirmar/Cancelar y solo los IDs autorizados pueden resolverlos. Las
solicitudes expiran a los 120 segundos; no se ejecuta una acción sin permiso.

El bot atiende las confirmaciones y `/estado` mientras trabaja. Las tareas
se ejecutan de una en una para no mezclar conversaciones. `/cancelar`
interrumpe la tarea actual (no deshace acciones ya realizadas) y `/nuevo`
reinicia la conversación cuando no hay una tarea en curso.
Los mensajes y respuestas de Telegram aparecen también en el navegador,
incluso al reconectarse. El historial activo es de la sesión del servidor;
las notas y registros de negocio siguen persistidos al reiniciar. No se
restaura automáticamente el chat activo de sesiones anteriores.

Se aceptan adjuntos de hasta 20 MB; se guardan con identificadores nuevos
en `adjuntos/telegram/` sin confiar en el nombre enviado. Leer un documento
no autoriza ejecutar su contenido. Esas carpetas se excluyen de Git.
El navegador ofrece el mismo flujo mediante el botón 📎: escribe la
instrucción y adjunta una imagen o documento. El trabajo sigue pasando
por el controller compartido y los permisos del navegador.

`editar_imagen` conserva el original y crea un PNG nuevo. Permite cambios
locales de tamaño, giro, recorte, brillo y contraste. La operación `ia`
usa `OPENAI_API_KEY` y `IMAGE_EDIT_MODEL` (default `gpt-image-1`), requiere
aprobación HIGH e informa que se transferirá la foto y puede haber cargos.
No se afirma que una cuenta tenga cuota o acceso hasta que el proveedor
responda correctamente. La implementación usa el endpoint documentado de
[edición de imágenes de OpenAI](https://developers.openai.com/api/docs/guides/image-generation).
No se hace una llamada pagada de prueba automáticamente.

`GET /api/capabilities` muestra el catálogo real de herramientas nativas,
el estado del canal Telegram y las capacidades configuradas, sin tokens.
`TELEGRAM_INTEGRATED=false` permite desactivar el canal sin detener la web.

Con `TELEGRAM_VOICE_REPLIES=true` (por defecto) responde con texto y audio.
`/voz on` y `/voz off` cambian el modo de esta sesión. Una nota de voz
recibida obtiene audio de respuesta también con el modo general desactivado.
Whisper transcribe localmente; Edge TTS necesita internet y envía el texto
de la respuesta al servicio de síntesis. Si la síntesis falla se conserva
la respuesta escrita. Whisper se carga al recibir la primera nota: puede
tardar más esa vez, sin impedir atender texto o confirmaciones. Instalar web y gráficos con:

```powershell
.venv\Scripts\python -m pip install -e ".[web,code]"
```

`ejecutar_codigo` ejecuta Python/JavaScript o crea HTML dentro de
`jarvis_code/<proyecto>/`. Devuelve salida, errores reales y archivos
generados. `mostrar_preview` inicia un servidor y captura la página con
Edge; `detener_preview` lo detiene. **No es un sandbox del sistema:** el
código corre con tus permisos de Windows y requiere confirmación siempre.
Las variables de credenciales de JARVIS no se heredan al script, pero esto
no impide que código aprobado pueda leer archivos del dispositivo.

Telegram envía automáticamente imágenes y documentos recientes mencionados
en los resultados, limitados a las carpetas de trabajo permitidas. El
servidor estático escucha en `127.0.0.1` por defecto: **localhost no abre
desde el teléfono**; allí recibes la captura y los archivos. Una app
arrancada con un comando debe configurar su propio enlace a loopback.
No se publica en internet ni se crea un túnel automáticamente.

La búsqueda usa `ddgs` con motores de respaldo, lee páginas en paralelo,
prioriza contenido principal y conserva resúmenes del buscador si una
página bloquea el acceso. Esos resúmenes se distinguen de la página leída;
una URL accesible no prueba por sí sola la veracidad de una afirmación.

Prueba real sin mandar mensajes: `.venv\Scripts\python -m scripts.smoke_cowork`.
Genera un gráfico y HTML de muestra, prueba búsqueda y audio y cierra su
preview al finalizar.

## Offline

Con `OLLAMA_ENABLED=true` (y [Ollama](https://ollama.com) instalado y
corriendo con un modelo descargado), JARVIS agrega un modelo local al
`ModelRouter`: si todos los proveedores en la nube fallan — sin internet,
rate limit, caídos — sigue respondiendo con el modelo local en vez de
mostrar un error crudo.

El router no le manda el schema de herramientas (`tools`) a Ollama: una
prueba real mostró que el modelo instalado (`mistral:latest`) alucina una
llamada a función con forma de tool call en vez de usar el mecanismo real,
pese a que su propio catálogo dice que soporta `tools`. Así que con Ollama
JARVIS puede seguir charlando en texto, pero no ejecutar acciones reales
(abrir apps, leer archivos, etc.) — para eso hace falta un proveedor en la
nube con tool calling confirmado.

Si absolutamente ningún proveedor responde (ni siquiera Ollama, si está
habilitado), JARVIS no se rompe: responde con un mensaje claro avisando que
no tiene acceso a ningún modelo por el momento, y sigue esperando el
próximo mensaje.

## Tests

```powershell
.venv\Scripts\python -m pytest -v
```

## Memoria (Obsidian)

La carpeta `JARVIS_VAULT/` es un vault de Obsidian normal. Ábrela desde
Obsidian ("Open folder as vault") para navegar, editar o borrar a mano lo que
JARVIS ha ido guardando. Cada nota es un `.md` con frontmatter YAML,
organizado por carpeta (categoría): `Usuario/`, `Preferencias/`, `Ideas/`,
`Tareas/`, `Proyectos/`, `Conocimiento/`, `Automatizaciones/`, `Empresa/`,
`Programacion/`, `Conversaciones/`, `Sistema/`.

Las notas en `Usuario/` y `Preferencias/` se cargan automáticamente como
contexto cada vez que arrancas JARVIS — son la "memoria activa" que ya
conoce sin buscar. El resto de categorías las encuentra buscando
(`buscar_notas`) cuando hace falta. `OBSIDIAN_VAULT_PATH` en `.env` (por
defecto `./JARVIS_VAULT`) apunta a dónde vive el vault.
# Evolución neuronal local

La integración inicial reutiliza el router, permisos e interfaces existentes.
Actívala en una sesión PowerShell con:

```powershell
.\scripts\start_neural.ps1
# Interfaz web existente, mismo perfil local:
.\scripts\start_neural.ps1 -JarvisArgs '--server'
```

Requiere Ollama activo y el modelo de `OLLAMA_MODEL` (`.env`) instalado. El perfil usa ese modelo
cuantizado local, activa experiencias y bloquea fallback externo sin cambiar
tu `.env`. Para comprobarlo con estado aislado:

```powershell
.\.venv\Scripts\python.exe -m app.learning.cli --database data/neural/smoke.db smoke
.\.venv\Scripts\python.exe scripts/smoke_neural.py
```

Las respuestas son **pendientes de verificación**. Una respuesta guardada no
es una red entrenada. Solo el operador puede aprobar experiencias desde
la CLI; esa capacidad no se registra como herramienta del modelo:

```powershell
.\.venv\Scripts\python.exe -m app.learning.cli search "Python"
.\.venv\Scripts\python.exe -m app.learning.cli show ID
.\.venv\Scripts\python.exe -m app.learning.cli verify ID --evidence "Revisado: pruebas independientes correctas"
# Añadir --allow-training solo tras revisar contenido, permisos y secretos.
.\.venv\Scripts\python.exe -m app.learning.cli correct ID --response "Respuesta corregida"
.\.venv\Scripts\python.exe -m app.learning.cli delete ID
.\.venv\Scripts\python.exe -m app.learning.cli export data/experiencias-autorizadas.jsonl
.\.venv\Scripts\python.exe -m app.learning.cli dataset data/neural/datasets
```

El chat local recupera automáticamente experiencias verificadas; un proveedor
externo no recibe esa memoria nueva. Corregir un registro revoca su
verificación y permiso de entrenamiento. Apagar `LEARNING_ENABLED` pausa la
captura y recuperación. No se ejecuta entrenamiento automático mientras
trabajas. El filtro de secretos es defensivo y no puede reconocer toda
información confidencial: revisa los ejemplos antes de autorizarlos.

Consulta [auditoría y evidencias](docs/NEURAL-EVOLUTION.md) y el
[laboratorio LoRA aislado](lab/README.md) para entrenar y comparar adaptadores.

La [fase 2](docs/NEURAL-EVOLUTION-PHASE2.md) añade CUDA comprobada en Windows,
dos entrenamientos GPU, una evaluación independiente de 60 tareas y un
registro de promoción con aprobación/rollback. Los candidatos medidos no
superaron las guardas de calidad y seguridad; el modelo original se conserva.
Los comandos reproducibles están en [lab/PHASE2.md](lab/PHASE2.md).

La [continuación fase3](docs/NEURAL-EVOLUTION-PHASE3.md) añade datos de
desarrollo/final separados y un objetivo de conservación CE+KL. Los nuevos
candidatos tampoco demostraron mejora suficiente; permanecen aislados.

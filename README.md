# JARVIS

Agente de IA personal para Windows: cerebro (LLM), memoria (Obsidian), voz
(STT/TTS), interfaz y control del computador, orquestados como sistemas
independientes conectados por interfaces bien definidas.

Ver [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) para el diseño completo y
[docs/ROADMAP.md](docs/ROADMAP.md) para el plan de fases.

## Estado actual: Fase 9 — Agentes especializados

JARVIS piensa, escucha y habla, actúa sobre Windows con permiso y auditoría,
recuerda de una sesión a otra, y tiene **una interfaz gráfica propia**: un
HUD oscuro y animado (`python main.py --gui`), con un núcleo central que
cambia de color y velocidad según lo que JARVIS está haciendo, consola de
conversación, panel de configuración en vivo, y modal para las
confirmaciones. La voz corre en paralelo al texto dentro de la misma
ventana — no hace falta elegir un modo.

Puede **actuar solo**: pídele que cree una automatización ("todos los días a
las 8am dime el clima", "cada 30 minutos revisa si tengo notificaciones") y
JARVIS la ejecutará según su horario, sin que se la tengas que pedir cada
vez — corre en paralelo al chat, con un `JarvisCore` propio y sin poder
ejecutar acciones de riesgo medio/alto sin supervisión.

Y ahora reparte tareas entre **agentes especializados**: si le pedís algo
que encaja claramente en programación, investigación, gestión de archivos o
control del sistema, JARVIS puede delegárselo a un sub-agente enfocado solo
en esa tarea, en vez de resolverlo con herramientas genéricas.

Soporta varios proveedores de LLM intercambiables por configuración, sin
tocar código: **Google Gemini**, **Groq**, **OpenRouter** y **Anthropic**.

## Requisitos

- Python 3.11+ (probado con 3.14)
- Windows 10/11 (la voz usa SAPI5, específico de Windows)
- Micrófono y bocinas si vas a usar el modo voz
- Una API key de alguno de los proveedores soportados (opcional: sin ella,
  JARVIS arranca igual pero sin chat):
  - Google Gemini: [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
  - Groq: [console.groq.com/keys](https://console.groq.com/keys)
  - OpenRouter: [openrouter.ai/keys](https://openrouter.ai/keys)
  - Anthropic: [console.anthropic.com](https://console.anthropic.com)

## Instalación

```powershell
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
copy .env.example .env
```

Edita `.env`: define `LLM_PROVIDER` (`google` | `groq` | `openrouter` |
`anthropic`), `MODEL` con el modelo de ese proveedor, y la API key
correspondiente (`GOOGLE_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` o
`ANTHROPIC_API_KEY`). Solo hace falta rellenar la key del proveedor activo.
Por defecto usa Google Gemini (`gemini-flash-lite-latest`).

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
- Leer, escribir y listar archivos y carpetas.
- Consultar CPU, memoria, disco y batería.
- Guardar, leer, listar y buscar notas en tu memoria (vault de Obsidian).
- Crear, listar y activar/desactivar automatizaciones.
- Delegar una tarea a un agente especializado (`delegar_tarea`).

**No incluido todavía:** `DeleteFileTool` (borrar archivos), búsqueda
semántica en la memoria (la búsqueda actual es por palabra clave), editar
automatizaciones existentes desde la GUI, agentes que se registren en
tiempo de ejecución (los cuatro disponibles son fijos).

## Seguridad y confirmaciones

Antes de ejecutar una acción, JARVIS evalúa su nivel de riesgo:

- **Bajo** (abrir una app, listar algo): se ejecuta directo.
- **Medio** (escribir un archivo, cerrar una app): te pide confirmación por
  consola (`s`/`n`) — configurable con `CONFIRM_MEDIUM_RISK` en `.env`.
- **Alto**: siempre pide confirmación, sin excepción.
- **Bloqueado** (ejecutar comandos de PowerShell arbitrarios): desactivado
  por defecto. Si necesitas habilitarlo, pon `ENABLE_BLOCKED_TOOLS=true` en
  `.env` — seguirá pidiendo confirmación en cada uso, con una advertencia más
  fuerte.

Cada intento de ejecución (autorizado o no) queda registrado en
`data/jarvis.db`, tabla `audit_log` — timestamp, tool, riesgo, si se
autorizó, y el resultado.

## Interfaz gráfica

`python main.py --gui` abre un HUD oscuro estilo sci-fi (WebView2, incluido
en Windows — no instala nada aparte): un núcleo circular animado en el
centro cambia de color y velocidad según el estado de JARVIS —
inicializando, en espera, listo para escuchar, escuchando, pensando,
respondiendo, o error — con partículas y anillos que reaccionan en tiempo
real. A la derecha, la consola de la conversación; abajo, el campo de texto;
el ícono ⚙ arriba a la derecha abre un panel con la configuración activa
(proveedor, modelo, tools activas, vault). Las confirmaciones de riesgo
medio/alto aparecen como un modal en vez de bloquear una consola que no
estás mirando.

Es la misma ventana para texto y voz — no es necesario elegir un modo:
escribe o mantén presionada la tecla configurada, lo que prefieras en cada
momento.

**Activación por voz sin tecla**: junto al campo de texto hay un botón de
micrófono (🎙). Al activarlo, JARVIS escucha en segundo plano sin que
tengas que mantener ninguna tecla presionada — decí *"jarvis"* (o *"jarvis"*
seguido de tu pedido, ej. *"jarvis, dime la hora"*) y responde. Si solo
decís la wake word, JARVIS saluda por voz y espera tu pedido a
continuación. Es la alternativa recomendada si el push-to-talk (`F9`) no
responde en tu equipo (puede pasar si otra app está usando ese atajo de
teclado, o si el hook de teclado global de Windows queda bloqueado).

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

## Agentes especializados

JARVIS puede delegar una tarea a uno de estos cuatro agentes en vez de
resolverla con herramientas genéricas — vos no necesitás invocarlos
explícitamente, JARVIS decide cuándo tiene sentido:

- **CodingAgent**: escribe y ejecuta código o comandos de PowerShell.
- **ResearchAgent**: busca en tu memoria (Obsidian) y en archivos locales.
- **FileAgent**: lee, escribe y organiza archivos y carpetas.
- **SystemAgent**: controla aplicaciones/ventanas y consulta el sistema.

Cada agente ve solo el subconjunto de herramientas de su especialidad — un
FileAgent, por ejemplo, no puede consultar el estado del sistema aunque se
lo pidas, porque directamente no tiene esa herramienta disponible. Las
acciones que pedirían confirmación (riesgo medio o alto) la siguen pidiendo
igual dentro de un agente delegado: delegar no es un atajo de permisos.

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

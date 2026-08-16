# Arquitectura multi-modelo (Fase 10, extendida en Fase 12)

Este documento describe cómo JARVIS reparte cada turno entre varios
proveedores de LLM, con selección por tipo de tarea y fallback automático
(Fase 10), extendido en la Fase 12 (Offline) con un proveedor local
(Ollama) y un modo degradado para cuando ningún proveedor responde. Para la
evaluación específica de NVIDIA como proveedor, ver
[NVIDIA_EVALUATION.md](NVIDIA_EVALUATION.md). Para el diseño general del
resto del sistema, ver [ARCHITECTURE.md](ARCHITECTURE.md).

## Por qué

Hasta la Fase 9, JARVIS hablaba con **un solo** proveedor LLM por sesión
(`Settings.llm_provider`). El día que se investigó y corrigió el bug de
historial largo (Fase 9.5), el proveedor primario (Google Gemini, nivel
gratuito) devolvió `429 RESOURCE_EXHAUSTED` varias veces durante las
pruebas — el límite gratuito de 15 requests/minuto se agotó con una
conversación de prueba relativamente corta. Ese incidente real es la
motivación concreta de esta fase: JARVIS ya tenía configuradas API keys de
Google, Groq y OpenRouter simultáneamente (todas gratuitas) — pero solo
usaba una a la vez y se quedaba sin respuesta cuando esa una se quedaba sin
cupo, en vez de aprovechar las otras que ya estaban ahí, configuradas y
sin usar.

## Principio de diseño: el router ES un `LLMProvider`

`ModelRouter` (`app/ai/routing/router.py`) implementa la misma interfaz
`LLMProvider` que ya usan `GoogleProvider`, `OpenAICompatibleProvider` y
`AnthropicProvider` (`app/interfaces/llm_provider.py`, Fase 2). Para
`JarvisCore`, no hay ninguna diferencia entre recibir un único proveedor o
un router que internamente elige entre varios — es exactamente el mismo
principio de Dependency Inversion que ya regía el proyecto desde la Fase 1
(ver `ARCHITECTURE.md`, sección 2). **`JarvisCore` no cambió una sola
línea** para soportar esta fase.

```text
JarvisCore.think()
      │
      │  self._provider.generate(messages, tools)
      ▼
ModelRouter.generate(messages, tools)     ← implementa LLMProvider
      │
      ├─ classify_task_from_messages()     → TaskType
      ├─ _rank_candidates(task_type)       → [provider_id, ...]
      │     (capacidad + salud + AI_COST_MODE)
      │
      └─ por cada candidato (hasta MAX_PROVIDER_ATTEMPTS):
            provider.generate(messages, tools)   ← GoogleProvider / OpenAICompatibleProvider / ...
            éxito  → devuelve la respuesta
            error  → normalize_provider_error() + health.record_*() + probar el siguiente
```

Esto también evita exactamente lo que las reglas de esta fase pedían no
hacer: **no existe una segunda arquitectura LLM paralela**. Hay una sola
interfaz (`LLMProvider`), y el router es una implementación más de ella,
no un sistema aparte que `JarvisCore` tendría que conocer.

## Proveedores

| Proveedor | Clase | Wire format | Costo | Tool calling |
|---|---|---|---|---|
| Google Gemini | `GoogleProvider` | Nativo de google-genai | free | ✅ verificado en vivo (todo el proyecto) |
| Groq | `OpenAICompatibleProvider` | OpenAI Chat Completions | free | ✅ verificado en vivo (Fase 2) |
| OpenRouter | `OpenAICompatibleProvider` | OpenAI Chat Completions | free (modelo `:free`) | ✅ verificado en vivo (Fase 2) |
| NVIDIA NIM | `OpenAICompatibleProvider` | OpenAI Chat Completions | **unknown** (ver evaluación) | ✅ confirmado en docs oficiales, no probado en vivo |
| Anthropic | `AnthropicProvider` | Nativo de anthropic SDK | paid | ✅ (documentación pública) |
| Ollama (local, Fase 12) | `OpenAICompatibleProvider` | OpenAI Chat Completions | free (corre local) | ❌ el catálogo dice que sí, una llamada real alucina — ver más abajo |

**No se creó una clase `NVIDIAProvider` ni clases separadas
`GroqProvider`/`OpenRouterProvider`**: las tres hablan el mismo formato
OpenAI Chat Completions, así que las tres son la misma clase
`OpenAICompatibleProvider` con distinto `base_url`/`model` — crear una
clase por proveedor cuando comparten el wire format sería duplicar código
sin ninguna ganancia, y el enunciado de esta fase pedía explícitamente no
crear complejidad innecesaria ni arquitectura paralela.

## Clasificación de tareas (`app/ai/routing/task_types.py`)

`classify_task()` es una heurística **por palabras clave**, determinística,
sin latencia ni costo extra — deliberadamente no le pregunta a un LLM qué
tipo de tarea es un mensaje, porque eso implicaría una llamada adicional a
un proveedor en cada turno, exactamente el tipo de gasto que esta fase
busca evitar (ver la sección "Memoria y routing" más abajo).

`TaskType`: `GENERAL`, `CODING`, `REASONING`, `VISION`, `TOOL_USE`,
`AGENTIC`, `FAST_RESPONSE`, `LONG_CONTEXT`, `SUMMARIZATION`. Es una
heurística simple y se documenta como tal — no pretende more precisión de
la que tiene. Sirve para desempatar entre proveedores con capacidades
distintas, no para una clasificación perfecta.

## Registro de capacidades (`app/ai/routing/capabilities.py`)

`CAPABILITY_REGISTRY` es un diccionario `provider_id -> ModelCapability`
con **solo capacidades confirmadas** — cada entrada trae un campo `notes`
que documenta de dónde sale cada valor (uso real dentro de este proyecto,
o documentación oficial del proveedor). Donde no se pudo confirmar algo
(ej. `context_window` de la mayoría de los modelos), el valor queda en
`None`/`False` en vez de inventarse un número o una capacidad.

## Salud de proveedores (`app/ai/routing/health.py`)

`ProviderHealthTracker` registra la salud a partir de **resultados reales
de llamadas** — nunca hace requests solo para "chequear si un proveedor
está vivo" (eso sería tráfico innecesario, justo lo que se pidió evitar).
Un proveedor que devuelve rate-limit queda en cooldown 60s; uno que falla
de otra forma, 30s — durante ese tiempo el router no lo intenta como
primera opción, pero tampoco lo descarta para siempre: pasado el cooldown
vuelve a ser candidato normal.

## Fallback (`app/ai/routing/router.py`)

`MAX_PROVIDER_ATTEMPTS = 4` (proveedores distintos a probar como máximo por
turno) y `MAX_RETRIES_PER_PROVIDER = 1` (un reintento con el mismo
proveedor antes de pasar al siguiente) — ninguno de los dos es infinito.
El proveedor primario (`Settings.llm_provider`) siempre queda incluido como
último recurso en el ranking, aunque `AI_COST_MODE` o su salud reciente lo
hayan sacado de la selección automática normal — nunca se deja al router
sin ninguna opción si hay al menos un proveedor configurado.

## Ollama y el modo degradado (Fase 12)

**Por qué**: hasta la Fase 11, si absolutamente todos los proveedores en la
nube fallaban (sin internet, todos rate-limited, todos caídos), JARVIS
simplemente no tenía respuesta — `ProviderUnavailableError` se propagaba
como una excepción sin manejar. La Fase 12 agrega dos cosas: un proveedor
local que no depende de internet (Ollama, elegido explícitamente por el
usuario sobre `llama-cpp-python` embebido o no tener modelo local), y un
mensaje claro para el caso extremo en que ni siquiera eso alcance.

**Hallazgo real sobre tool calling — no asumido**: el catálogo de Ollama
(`GET /api/tags`) reporta `"capabilities": ["completion", "tools"]` para
`mistral:latest`, el modelo instalado y usado para esta evaluación. Una
prueba real de `POST /v1/chat/completions` con un array `tools` **no**
produjo un `tool_calls` estructurado: el modelo alucinó un bloque de texto
con forma de llamada a función, respondiendo con `finish_reason="stop"` en
vez de `"tool_calls"`. Por eso `CAPABILITY_REGISTRY["ollama"].tool_calling`
queda en `False` pese a lo que dice el propio catálogo del proveedor — la
etiqueta que un proveedor reporta sobre sí mismo no es evidencia suficiente
sin una llamada real que la confirme, el mismo estándar que ya se aplicaba
al resto del registro desde la Fase 10.

**El router retira `tools` de proveedores sin tool calling confirmado**:
`ModelRouter._try_provider()` consulta `get_capability(provider_id)` antes
de cada llamada — si `tool_calling` es `False`, `tools` se manda como
`None` en vez del schema completo, sin importar lo que haya pedido
`JarvisCore`. Con eso, Ollama responde en texto plano en vez de alucinar
una llamada a función que nunca se ejecuta. Este chequeo es genérico (por
capacidad registrada, no `if provider_id == "ollama"`), así que cubre
automáticamente a cualquier otro proveedor futuro con la misma limitación.

**Modo degradado**: si el router agota `MAX_PROVIDER_ATTEMPTS` proveedores
(Ollama incluido, si está habilitado) y ninguno responde,
`ModelRouter.generate()` lanza `ProviderUnavailableError` igual que antes
— eso no cambió. Lo que cambió es que `JarvisCore.think()`
(`app/ai/jarvis_core.py`) ahora atrapa específicamente esa excepción
alrededor de la llamada a `generate()`, responde con un mensaje fijo en
español, y lo guarda en el historial de conversación como cualquier otra
respuesta del asistente — en vez de dejar que la excepción interrumpa la
conversación. Es un catch deliberadamente angosto: `ConversationValidationError`
(historial corrupto, un bug real de la Fase 9.5) sigue sin capturarse ahí,
para no convertir el modo degradado en un `except Exception` que esconda
bugs genuinos.

Ollama se gatilla por `Settings.ollama_enabled` (booleano), no por una API
key — no necesita ninguna, corre 100% local en `localhost:11434`. Sin
`OLLAMA_ENABLED=true`, no aparece en el `ModelRouter` y el comportamiento
es idéntico al de antes de esta fase.

## `AI_COST_MODE`

- `free_only` (default): el router nunca elige automáticamente un
  proveedor cuyo `cost_status` sea `paid` o `unknown`. NVIDIA
  (`cost_status="unknown"`, límites no publicados oficialmente — ver
  `NVIDIA_EVALUATION.md`) y Anthropic (`cost_status="paid"`) quedan
  excluidos de la selección automática, aunque el usuario los puede seguir
  usando manualmente poniéndolos como `LLM_PROVIDER` (se vuelven el
  primario, que siempre es candidato).
- `any`: el router considera cualquier proveedor configurado sin filtrar
  por costo.

## Errores normalizados (`app/ai/routing/errors.py`)

`google-genai`, `openai` y `anthropic` reportan timeouts/rate-limits/caídas
cada uno a su manera. `normalize_provider_error()` los traduce a
`ProviderTimeoutError` / `ProviderRateLimitError` / `ProviderUnavailableError`
/ `ProviderError` mirando el tipo y el mensaje de la excepción — así el
router (y cualquier código que lo use) nunca necesita importar ni conocer
las jerarquías de excepciones de cada SDK.

## Observabilidad

Cada intento de `ModelRouter.generate()` deja un log:

```text
[AI] task=coding provider=google status=success latency=1.82s attempt=1
[AI] task=general provider=google status=error latency=0.64s attempt=1 retry=0 error=ProviderRateLimitError
```

**Nunca se registra**: la API key de ningún proveedor, el contenido del
prompt del usuario, ni el mensaje crudo de la excepción (que en algunos
SDKs puede traer texto sensible) — solo el *tipo* de error
(`ProviderRateLimitError`, etc.), nunca `str(exc)`. Verificado con un test
específico (`test_never_logs_api_keys_or_prompt_content`).

## Seguridad

El router no introduce ningún atajo: `FileAccessPolicy`, `SecretScanner`,
`PermissionManager`/auditoría, y el fix de historial de conversación de la
Fase 9.5 siguen aplicando exactamente igual — el router solo decide *qué*
objeto `LLMProvider` responde un turno, todo lo que pasa antes (tools,
permisos) y después (auditoría) es idéntico sin importar qué proveedor haya
contestado.

## Memoria y routing

El router recibe exactamente los mismos `messages` que ya le llegaban al
proveedor único antes de esta fase — la memoria de largo plazo (vault de
Obsidian) ya se resolvía *antes* de esto, inyectándose en el system prompt
al construir el `LLMProvider`/`ModelRouter` (`main.py::_build_system_prompt`,
Fase 6), no en cada turno. El router no amplía ni reduce ese contexto: no
tiene una noción propia de "memoria", solo reenvía lo que `JarvisCore` ya
le pasaba.

## Configuración

```bash
LLM_PROVIDER=google              # primario: google | groq | openrouter | anthropic | nvidia | ollama
MODEL=gemini-flash-lite-latest

GOOGLE_API_KEY=...
GROQ_API_KEY=...
OPENROUTER_API_KEY=...
ANTHROPIC_API_KEY=

NVIDIA_API_KEY=                  # opcional — build.nvidia.com/settings/api-keys
NVIDIA_MODEL=meta/llama-3.3-70b-instruct
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1

AI_COST_MODE=free_only           # free_only | any

OLLAMA_ENABLED=false             # true para agregarlo al ModelRouter (Fase 12)
OLLAMA_MODEL=mistral:latest
OLLAMA_BASE_URL=http://localhost:11434/v1
```

JARVIS arma un `LLMProvider` por cada key presente (más Ollama si
`OLLAMA_ENABLED=true`) — no hace falta llenar todo. Con un solo proveedor
configurado, el comportamiento es idéntico al de antes de esta fase (el
router solo tiene una opción, así que siempre la usa).

## Diagnóstico: `python main.py --providers`

```text
Provider       Configurado    Estado
------------------------------------------------
google         YES            UNKNOWN (sin probar aún) (primario)
groq           YES            UNKNOWN (sin probar aún)
openrouter     YES            UNKNOWN (sin probar aún)
anthropic      NO             NOT_CONFIGURED
nvidia         NO             NOT_CONFIGURED
ollama         YES            UNKNOWN (sin probar aún)
```

No hace ninguna llamada de red — muestra qué está configurado, no un
health check en vivo (Fase 10 pide moderación con los health checks). El
estado real (`AVAILABLE`/`RATE_LIMITED`/etc.) solo se conoce después de que
el router haya usado ese proveedor al menos una vez en la sesión.

## Troubleshooting

- **"Ningún proveedor pudo responder"** (`ProviderUnavailableError`): todos
  los proveedores configurados fallaron en el mismo turno. Revisá
  `python main.py --providers` para ver cuáles están configurados, y los
  logs (`[AI] ... status=error`) para ver por qué falló cada uno.
- **JARVIS sigue usando el mismo proveedor aunque configuré otro**: el
  ranking prioriza el primario (`LLM_PROVIDER`) salvo que esté
  rate-limited/caído — no es "round robin", es "primario primero, con
  fallback si falla".
- **Configuré `NVIDIA_API_KEY` pero JARVIS nunca lo usa**: con
  `AI_COST_MODE=free_only` (default), NVIDIA queda excluido de la selección
  automática (`cost_status=unknown`). Poné `LLM_PROVIDER=nvidia` para
  usarlo como primario, o `AI_COST_MODE=any` para que entre en el ranking
  normal.
- **`OLLAMA_ENABLED=true` pero JARVIS no lo usa**: confirmá que Ollama esté
  corriendo (`ollama serve` o la app en la bandeja del sistema) y que el
  modelo de `OLLAMA_MODEL` esté descargado (`ollama pull mistral`, por
  ejemplo) — `ollama list` muestra los modelos instalados. Con el primario
  en la nube funcionando, Ollama solo entra como fallback si el primario
  falla, no reemplaza al primario a menos que `LLM_PROVIDER=ollama`.
- **JARVIS responde raro o ignora una tool cuando usa Ollama**: esperado —
  `tool_calling=False` para Ollama en `capabilities.py` (ver "Ollama y el
  modo degradado" más arriba), así que el router no le manda el schema de
  `tools`. Ollama puede seguir charlando en texto plano, pero no puede
  ejecutar acciones reales de JARVIS (abrir apps, leer archivos, etc.) —
  para eso hace falta un proveedor en la nube con tool calling confirmado.
- **"No tengo acceso a ningún modelo de IA en este momento"**: es el
  mensaje de modo degradado (`JarvisCore.think()`) — significa que
  `ModelRouter` agotó todos los proveedores configurados, Ollama incluido
  si estaba habilitado. Revisá conectividad a internet y, si Ollama está
  habilitado, que siga corriendo localmente.

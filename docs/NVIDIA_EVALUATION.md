# Evaluación de NVIDIA NIM como proveedor de JARVIS

**Fecha de evaluación**: 2026-08-15
**Método**: investigación web en tiempo real (WebSearch/WebFetch) contra fuentes
oficiales de NVIDIA cuando fue posible, complementada con fuentes de terceros
cuando la fuente oficial no cargó o no publicaba el dato — cada afirmación
marca su fuente y su nivel de confianza. Ningún precio ni límite fue inventado:
donde no se pudo confirmar, se marca `UNKNOWN` explícitamente.

## Fuentes consultadas

- **Oficiales (NVIDIA)**:
  - `docs.api.nvidia.com/nim/reference/models-1` — referencia de API
  - `docs.api.nvidia.com/nim/reference/llm-apis` — base URL y catálogo de modelos LLM
  - `docs.nvidia.com/nim/large-language-models/1.10.0/function-calling.html` — tool/function calling
  - `build.nvidia.com/` y `build.nvidia.com/models` — **no cargaron** (timeout repetido
    de la herramienta de fetch); no se pudo confirmar directamente el copy de
    pricing/límites que muestra la propia página de NVIDIA.
- **Terceros** (blogs/guías de terceros, usados solo para datos que NVIDIA no
  publicó explícitamente en las páginas que sí cargaron; varios coinciden entre
  sí de forma independiente, lo cual sube la confianza pero no la vuelve
  oficial): pasqualepillitteri.it, decodethefuture.org, medium.com/coding-nexus,
  mindstudio.ai, web-observer.com, freellm.net, sidsaladi.substack.com.

## Existencia de API oficial

**Confirmado (oficial)**. NVIDIA NIM (NVIDIA Inference Microservices) expone
un catálogo de modelos vía `build.nvidia.com`, con una API alojada
("hosted") además de la opción de auto-hospedar los contenedores NIM.

## Autenticación y generación de API key

**Confirmado (terceros, consistente en múltiples fuentes independientes)**.
Se genera desde `build.nvidia.com/settings/api-keys`, requiere solo cuenta
del NVIDIA Developer Program (email, sin tarjeta de crédito según todas las
fuentes consultadas). El key tiene el prefijo `nvapi-`. Una fuente menciona
vigencia de 6 meses — **no confirmado en fuente oficial**, se marca `UNKNOWN`
la duración exacta.

## Endpoint / base URL

**Confirmado (oficial)**: `https://integrate.api.nvidia.com/v1`, con
`POST /v1/chat/completions` — misma forma que la API de OpenAI. La
autenticación por header (`Authorization: Bearer nvapi-...`) no está descrita
literalmente en el fragmento de docs oficiales que cargó, pero se infiere con
alta confianza porque toda la documentación oficial (incluida la de
function-calling) usa el SDK estándar de OpenAI (`OpenAI(base_url=...,
api_key=...)`), cuyo mecanismo de auth es ese por diseño del propio SDK — no
es una suposición sobre NVIDIA, es el comportamiento documentado del cliente
que NVIDIA indica usar.

## Modelos disponibles

**Confirmado (oficial, catálogo)**: catálogo grande con familias Meta Llama
(3.1/3.2/3.3), Mistral, y Nemotron (los propios modelos de NVIDIA — Nano,
Super, Ultra), además de Google, Microsoft y otros según el índice de
`docs.api.nvidia.com/nim/reference/llm-apis`. **Cantidad exacta de modelos**:
las fuentes de terceros dan cifras distintas (80+, 100+, 123) — `UNKNOWN` el
número exacto y estable (el catálogo cambia).

## Modelos con endpoint gratuito

**Confirmado (terceros, múltiples fuentes independientes)**: el catálogo
completo es accesible gratis con la cuenta del Developer Program — no hay,
según lo encontrado, un subconjunto "gratis" vs. "pago" dentro del catálogo
estándar (a diferencia de OpenRouter, que sí distingue modelos `:free`).
**No pude confirmarlo en la página oficial de pricing** (no cargó).

## Límites y rate limits

**`UNKNOWN` — no publicado con precisión, ni siquiera por NVIDIA**. Múltiples
fuentes de terceros coinciden en un límite "best-effort" de ~40 RPM por API
key, pero también coinciden en que NVIDIA no publica la cifra exacta por
modelo — el límite real se ve en el dashboard de la cuenta del usuario, y
puede variar. Una fuente menciona "~1000 créditos de inferencia"; otra habla
de rate-limiting puro sin créditos. **Estos dos modelos de límite
(créditos vs. rate-limit) son inconsistentes entre fuentes** — tratar el
límite real como desconocido y conservador hasta verificarlo con una key real.

## Context windows

`UNKNOWN` a nivel general — varía por modelo (heredado de cada modelo base:
ej. Llama 3.3 70B tiene 128K tokens de contexto según su ficha pública, pero
esto no se confirmó modelo por modelo en esta evaluación).

## Tool calling / function calling

**Confirmado (oficial)**: soportado vía los parámetros estándar `tools` /
`tool_choice` (idéntico a la API de OpenAI). Explícitamente soportado de
forma nativa en: **Llama 3.1, 3.2, 3.3**, **modelos Mistral**, y **Nemotron
(Nano/Super/Ultra, con "detailed thinking" desactivado)**. Esto significa que
**no todos los 80+ modelos del catálogo soportan tool calling** — hay que
elegir explícitamente un modelo de la lista confirmada, no asumir que
cualquier modelo del catálogo sirve para JARVIS (que depende de tool calling
para casi todo).

## Structured output

`UNKNOWN` — no se encontró confirmación explícita en las páginas que
cargaron. Dado que la API es OpenAI-compatible, es razonable esperar soporte
de `response_format`/JSON mode en al menos algunos modelos, pero no se
confirmó y no se debe asumir.

## Reasoning

**Parcialmente confirmado**: los modelos Nemotron mencionan un modo
"detailed thinking" (razonamiento explícito) que debe desactivarse para usar
tool calling — sugiere que sí existe un modo de razonamiento en esa familia,
pero no se investigó su calidad ni su disponibilidad en otros modelos.

## Coding

No evaluado directamente (no se probaron modelos). El catálogo incluye
modelos de propósito general fuertes en código (Llama 3.3, Mistral) según su
reputación pública, pero no se verificó con una prueba real dentro de esta
evaluación (requeriría una API key real, ver sección "Decisión").

## Multimodalidad / visión

**Confirmado que existe la categoría** (el catálogo de `build.nvidia.com`
lista explícitamente "Visual Models" y "Multimodal" como categorías
separadas de "Large Language Models") — pero no se identificó qué modelo
específico combina visión + tool calling, que es lo que JARVIS necesitaría
para una futura Fase de Visión. `UNKNOWN` a nivel de modelo específico.

## Capacidades agentic

No documentado como una categoría separada más allá de tool calling estándar
— tratar como equivalente a "tool calling", no como una capacidad adicional
confirmada.

## Compatibilidad con OpenAI-compatible APIs

**Confirmado (oficial)**: sí, explícitamente. El SDK oficial de OpenAI
apunta a `base_url="https://integrate.api.nvidia.com/v1"` sin cambios de
código adicionales.

## Disponibilidad real desde Colombia

`UNKNOWN`. No se encontró ninguna restricción geográfica documentada
(el registro solo pide email), pero tampoco se encontró confirmación positiva
específica para Colombia — no es algo que esta evaluación (sin una API key
real ni una prueba desde la red del usuario) pueda confirmar con certeza.

## Condiciones del nivel gratuito / requisitos de facturación

**Confirmado (terceros, múltiples fuentes independientes, no oficial
directo)**: no se requiere tarjeta de crédito para el nivel gratuito. La
página oficial de pricing/términos no cargó durante esta evaluación, así que
esto queda como "alta confianza, no 100% oficial" en vez de "confirmado".

## Recomendación

**Integrar, con salvaguardas** — no como proveedor primario, sino como una
opción más dentro del `ModelRouter`, con:

1. Un modelo explícitamente fijado en la lista confirmada de tool-calling
   (ej. `meta/llama-3.3-70b-instruct` o una variante Nemotron), nunca "el
   catálogo completo" a ciegas.
2. `COST_STATUS = UNKNOWN` a nivel de límites exactos (no de si es gratis o
   no) — el router debe tratarlo con la misma cautela que a cualquier
   proveedor cuyo límite exacto no se puede verificar, aunque el *acceso*
   sea gratis sin tarjeta.
3. Como candidato de **fallback**, no de primera elección — encaja bien
   justo para el caso real que ya vivió JARVIS esta sesión (Gemini free tier
   devolviendo 429 por límite de 15 req/min): NVIDIA es una alternativa
   gratuita adicional cuando el proveedor principal se queda sin cupo.

**Justificación del "vale la pena integrar"**: el costo de integración es
prácticamente nulo (la API ya es compatible con el proveedor OpenAI-genérico
que JARVIS ya tiene implementado para Groq/OpenRouter — ver
`docs/MULTI_MODEL_ARCHITECTURE.md`), es gratis sin tarjeta según múltiples
fuentes independientes, y tiene tool calling confirmado oficialmente en al
menos tres familias de modelos — suficiente para las necesidades reales de
JARVIS (tool calling, no visión ni razonamiento avanzado por ahora).

## Decisión de integración

✅ **Integrado** como `NVIDIAProvider` opcional (mismo código que
`OpenAICompatibleProvider`, con `base_url=https://integrate.api.nvidia.com/v1`
y modelo por defecto fijado a uno con tool calling confirmado). Sin
`NVIDIA_API_KEY` configurada, JARVIS sigue funcionando exactamente igual que
antes — nunca es obligatorio.

**No verificado con una llamada real a la API** durante esta evaluación (no
se dispone de una `NVIDIA_API_KEY` real en este entorno) — la implementación
está cubierta por tests unitarios con mocks, pero la prueba real end-to-end
(`FASE 10.12`, punto 10) queda pendiente de que el usuario configure su
propia key y la pruebe, o me la comparta para probarla en una sesión futura.

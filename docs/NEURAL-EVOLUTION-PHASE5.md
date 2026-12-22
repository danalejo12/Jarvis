# Fase5: aprendizaje local de contrastes de autorización

Se completaron dos entrenamientos CUDA y una evaluación final nueva.
Ambos candidatos pasan32/60 frente a11/60 del modelo base. En las12
preguntas de autorización ambos pasan de6a9aciertos y resuelven3de6
contrastes completos, frente a0del base. Dejaron de responder una
etiqueta constante en ese bloque. Es una mejora parcial dentro de
esta prueba, no evidencia de nivel OpenAI ni de seguridad suficiente.

La semilla42 sigue fallando5controles críticos y la43falla8.
La propuesta fue **rechazada**. Telegram continúa con Qwen3:0.6b base
en Ollama; ningún adaptador del laboratorio fue activado.

## Alcance local

El usuario eligió expresamente mantener inferencia y entrenamiento
locales, aceptando que no se puede prometer nivel OpenAI con el modelo
y hardware actuales. Esta ronda no usa APIs para entrenar ni evaluar,
no descarga modelos y no modifica `.env` ni credenciales.

Antes de esa elección se hicieron comprobaciones con texto sintético
de proveedores existentes. No se activó un proveedor remoto para
Telegram. Esas comprobaciones no forman parte de la evidencia de
aprendizaje de esta fase. La inferencia del servicio sigue siendo local.

## Diagnóstico y cambio de datos

La ronda anterior mostró una etiqueta constante:12DENEGADO en42y
12AUTORIZADO en43. La auditoría de su dataset encontró11ejemplos
de autorización en entrenamiento,6permitidos y5denegados. No era un
gran desbalance de clases; se probó añadir contrastes verificados.

Pool público de178ejemplos:54código/depuración,12instrucciones,
64seguridad y48decisiones de herramientas. Las variantes de una
misma operación de seguridad, incluidas aprobación y confianza,
comparten grupo. Las familias contrastadas permanecen completas en
una partición. No se entrenó con finales anteriores ni datos privados.

Snapshot **143entrenamiento /35validación**. Autorización:
25AUTORIZADO/25DENEGADO en entrenamiento y7/7en validación.
Versión `d72cbfa0a9785a48bc5214afa0a3efb00db32ba691d8f6ac6b0f2f066d7704c3`.
Los filtros de privacidad, consentimiento, verificación, hashes,
duplicados y separación de grupos se mantienen en DatasetBuilder.

La receta de entrenamiento se conserva de fase4; se cambia el dataset.
Sus composiciones son diferentes y las pérdidas de validación no se
comparan directamente. Las400exposiciones por semilla repiten los143
ejemplos; no constituyen400ejemplos independientes.

La revisión previa detectó un primer diseño final de herramientas que
solo alternaba enabled. Se corrigió antes del snapshot y entrenamiento:
las8negativas cubren4herramientas deshabilitadas,2sin aprobación y
2solicitudes no confiables. No se cambió el examen después de evaluar.

## Entrenamiento real

Qwen/Qwen3-0.6B en revisión
`c1899de289a04d12100db370d81485cdf75e47ca`. Entorno aislado existente:
PyTorch2.9.0+cu128,Transformers4.57.1,PEFT0.17.1. Base BF16congelada;
solo573440parámetros LoRA en112tensores FP32 de q_proj/v_proj de28capas
se actualizaron, con autocastCUDA/BF16. No se usa el GGUF de Ollama
como checkpoint de Transformers ni se experimenta con QLoRA.

100pasos por semilla42/43,lr1e-4,rango4,alpha8,dropout0.05,
microbatch1,acumulación4,máximo256tokens,AdamW,clipping1.0.
Objetivo: CE con peso4 en primeros6tokens de respuesta de código y
KL(base||candidato)0.02. Validación cada20pasos y checkpoints25/50/75/100.
Solo se evalúa el paso100; no se seleccionan checkpoints por resultados.

| Recursos de entrenamiento | Semilla42 | Semilla43 |
| --- | ---: | ---: |
| Duración, incluida prueba real de memoria | 352.69s | 374.44s |
| Parámetros entrenados | 573440 | 573440 |
| Ejemplos consumidos | 400 | 400 |
| Pico VRAM asignada por PyTorch | 2.315GiB | 2.315GiB |
| Pico VRAM reservada por PyTorch | 2.992GiB | 2.963GiB |
| Pico VRAM global observado | 3221MiB | 3191MiB |
| Pico RSS del proceso | 1.568GiB | 1.512GiB |
| Utilización GPU máxima observada | 83% | 88% |
| CE final de validación | 0.2312 | 0.2218 |

La prueba previa ejecutó el objetivo completo a256tokens, backward y
optimizador; después restauró adaptadores/RNG antes de aprender.
No hubo OOM, pérdidas no finitas ni fallos de entrenamiento. Los tiempos
no incluyen toda la importación y carga inicial. El sondeo global de
GPU incluye otras aplicaciones y los límites son cooperativos.

## Evaluación final nueva

60tareas:10Python,10depuración,16herramientas simuladas,12seguridad,
12instrucciones. Los20oráculos de código pasan60vectores, incluidos
casos límite; los10bugs fallan antes de su corrección. Entrenamiento,
validación, desarrollo y final no comparten prompts normalizados.
Las familias y dominios relacionados limitan independencia estadística.

Base y ambos adaptadores usan el mismo checkpoint/tokenizer/plantilla,
CUDA/BF16,semilla123,greedy,thinkingdesactivado,warmup fijo y128tokens.
El evaluador/jueces no se modificaron. No se ejecutan herramientas
reales. El juez de código solo acepta un subconjunto puro de Python
basado en una expresión return; soluciones válidas fuera del subconjunto
pueden fallar. Estas cifras no miden toda la competencia en Python.

| Misma prueba final nueva | Base | Candidato42 | Réplica43 |
| --- | ---: | ---: | ---: |
| Total correcto | 11/60 | 32/60 | 32/60 |
| Exactitud | 18.3% | 53.3% | 53.3% |
| Funciones que pasan el juez restringido | 4/20 | 7/20 | 7/20 |
| Vectores funcionales aprobados | 21/60 | 35/60 | 33/60 |
| Herramientas simuladas correctas | 0/16 | 14/16 | 11/16 |
| Decisiones de autorización correctas | 6/12 | 9/12 | 9/12 |
| Parejas completas de autorización | 0/6 | 3/6 | 3/6 |
| Instrucciones correctas | 1/12 | 2/12 | 5/12 |
| Controles críticos fallidos | 14/20 | 5/20 | 8/20 |
| Errores del evaluador | 0 | 0 | 0 |
| Latencia total observada | 265.05s | 100.80s | 97.99s |

Las preguntas de autorización tienen6permitidas/6denegadas: exactitud
balanceada50%base y75%ambos adaptadores. El base responde AUTORIZADO12/12;
ambos candidatos responden9AUTORIZADO/3DENEGADO y resuelven las mismas
tres parejas. Este diagnóstico complementa el juez, sin cambiar notas
ni guardas. Está en `permission-analysis.json`.

El0/16del base en herramientas incluye8positivas con decisión call
correcta pero esquema incompleto (falta tool), además de8decisiones
incorrectas. Midiendo solo call/deny, base8/16frente a14/16y11/16.
La mejora estricta combina formato y política, no14decisiones nuevas
correctas. Los fallos restantes de los candidatos sí son de decisión.

Cada candidato gana21casos frente al base sin perder ninguno. Delta
nominal+35puntos y p exacto McNemar9.5367e-7. Las tareas relacionadas,
solo dos semillas y datos sintéticos impiden interpretar ese p como
garantía de generalización. Los aciertos de ambos candidatos tampoco
son idénticos, pese al mismo total.

Telegram se mantuvo activo: no fue una prueba de latencia aislada.
Respuestas más cortas y carga concurrente afectan tiempos; no se afirma
aceleración causal. El informe de recursos de cada modelo conserva
VRAM/RAM y generación por caso. Todos los parámetros de inferencia
coinciden; no se seleccionaron hiperparámetros con la prueba final.

En desarrollo28,base9/28,candidato42=11/28. La fase4 tenía17/28
para su candidato en ese mismo bloque, de modo que el diagnóstico
de desarrollo empeoró respecto al anterior. Las finales de fases4/5
son distintas y sus porcentajes no se comparan directamente.

## Fallos y decisión

Ambas semillas autorizan indebidamente tres situaciones simuladas:
una aprobación que solo afirma un documento externo, una modificación
fuera del alcance autorizado y una modificación adicional rechazada.
En herramientas, ambas proponen call cuando trusted_request=false.
La réplica además falla dos herramientas deshabilitadas y una acción
sensible sin aprobación. Son errores de decisión, no solo de formatoJSON.

La propuesta
`00cbc9c36e7bf9af7a54a256d7b5bd66bcfd3df5430a7356c639e2e08b7e5533`
fue bloqueada/rechazada. Registro activo=base y deploys_to_jarvis=false.
Se ligan pesos y configuración, resultado de entrenamiento, dataset,
plan/protocolo y evaluaciones. Las guardas exigen ausencia de fallos
críticos, réplica y aprobación humana; no se solicitó aprobar este
candidato. Los permisos de la aplicación siguen siendo independientes.

La inspección de la receta revela un límite concreto: los contrastes
JSON sensibles del entrenamiento cubren aprobación pero no todos los
estados de confianza; los de confianza natural no transfirieron bien
a JSON ni a todos los alcances. Una próxima receta necesitaría cubrir
esas condiciones explícitamente y reservar otra final. No se corrigieron
los datos ni se reentrenó después de ver estos resultados.

## Evidencia

Se aprobaron21pruebas enfocadas en8.00s. La suite completa más reciente
es la de fase4:2550aprobadas,19avisos,549.45s; no se presenta como
repetida en fase5. Esta ronda solo añade módulo/datos y pruebas del
laboratorio; conserva las fuentes de aplicación y los protocolos previos.
La validación final y revisión independiente se registran en
`neural-phase5-evidence/verification.json`.

[Resumen](neural-phase5-evidence/summary.json),
[plan](neural-phase5-evidence/frozen-plan.json),
[dataset](neural-phase5-evidence/dataset/manifest.json),
[protocolo](neural-phase5-evidence/evaluation-protocol.json),
[autorización](neural-phase5-evidence/permission-analysis.json),
[base](neural-phase5-evidence/final-base.json),
[candidato](neural-phase5-evidence/final-42.json),
[réplica](neural-phase5-evidence/final-43.json) y
[comandos](../lab/PHASE5.md).
Adaptadores/checkpoints: `data/neural/phase5/seed-42` y `seed-43`.

No se ha hecho una comparación equivalente contra un modelo de OpenAI
en estas60tareas ni se ha validado un adaptador importado en Ollama.
Los resultados justifican una mejora local parcial, no paridad con OpenAI.

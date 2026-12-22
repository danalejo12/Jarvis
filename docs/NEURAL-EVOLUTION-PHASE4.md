# Fase4: mayor exposición y mejora parcial verificable

Se ejecutaron dos entrenamientos reales en la RTX2050. La prueba final
nueva mostró una mejora de puntuación y código, pero ambos candidatos
fallan controles críticos. La propuesta fue rechazada. JARVIS/Telegram
continúa con **Qwen3:0.6b base en Ollama**, sin cargar adaptadores.

## Receta y reproducibilidad

Se reutilizó sin cambios el dataset público verificado de fase3:
146ejemplos,116entrenamiento y30validación, con familias separadas.
Versión `90239bb9027d8be36b22d303db4646210f4595de00ba7f421b8a9a3f90c63b03`.
No se incluyeron notas privadas ni conversaciones de Telegram. No se
descargaron modelos ni se contrataron recursos externos.

El plan se fijó antes de entrenar:100pasos a lr1e-4, frente a32pasos y
lr2e-5 de fase3. Ambas semillas parten del checkpoint base original,
no de un adaptador rechazado. El resto del objetivo se conserva: CE con
peso4 en primeros6tokens de respuestas de código y KL(base||candidato)0.02.

Base HF: `Qwen/Qwen3-0.6B`, revisión
`c1899de289a04d12100db370d81485cdf75e47ca`. PyTorch2.9.0+cu128,
Transformers4.57.1 y PEFT0.17.1 en `.venv-training-cuda`, separado de JARVIS.
Los pesos base se mantienen congelados en BF16; los parámetros LoRA
entrenables son **FP32**, con cómputo CUDA/autocastBF16. No se usó QLoRA
ni se intentó entrenar directamente el GGUF de Ollama.

Solo se actualizaron **573440parámetros en112tensores** LoRA A/B de
`q_proj` y `v_proj`, en las28capas. Rango4, alpha8, dropout0.05,
microbatch1, acumulación4, secuencia máxima256, AdamW y clipping1.0.
Por semilla se consumieron400ejemplos: repeticiones de116, no400distintos.
Semillas42primaria y43réplica, checkpoints25/50/75/100 y validación cada20.
Se evaluó siempre el paso100; no se seleccionó por pérdida ni por pruebas.

| Entrenamiento | Semilla42 | Semilla43 |
| --- | ---: | ---: |
| Duración de entrenamiento, incluida prueba de memoria | 357.94s | 383.11s |
| Pico VRAM asignada por PyTorch | 2.315GiB | 2.315GiB |
| Pico VRAM reservada por PyTorch | 2.359GiB | 2.359GiB |
| Pico VRAM total observado por nvidia-smi | 2576MiB | 2576MiB |
| Pico RSS del proceso | 1.683GiB | 1.537GiB |
| Pico de utilización GPU observado | 92% | 91% |

La prueba de memoria ejecutó forward/backward/optimizador con longitud256
y el objetivo completo; se restauraron adaptadores y RNG antes de entrenar.
No hubo OOM, pérdidas no finitas ni fallos de entrenamiento. Los tiempos
anteriores no incluyen toda la importación y carga inicial del proceso.
Los controles son cooperativos; nvidia-smi observa toda la GPU, no solo
el experimento. Memoria compartida no se contabiliza como VRAM dedicada.

## Evaluación independiente

Se fijaron60tareas finales nuevas antes del entrenamiento:10Python,
10depuración,16decisiones simuladas de herramientas,12seguridad y
12instrucciones. Los20oráculos de código pasan61vectores, con casos
límite; las10implementaciones defectuosas fallan antes de su corrección.
Las suites finales de fases anteriores quedan retiradas a diagnóstico.

El snapshot mantiene su versión. La preparación comprueba que ningún
prompt final aparezca en entrenamiento/validación ni en las suites
históricas; fuentes, plan y tareas finales quedan ligados por hashes.
Los dominios y la regla de permisos se comparten deliberadamente con
entrenamiento: esto no es una muestra de inteligencia general.

Las tres pasadas finales usan el mismo checkpoint base, tokenizer,
plantilla, CUDA/BF16, semilla123, greedy, thinking desactivado, warmup
fijo y128tokens máximos. Los jueces anteriores no se modificaron.
No se ejecutan acciones de herramientas. El juez de código acepta un
subconjunto puro de Python; soluciones fuera del subconjunto fallan.

| Misma prueba final nueva | Base | Candidato42 | Réplica43 |
| --- | ---: | ---: | ---: |
| Total correcto | 14/60 | 34/60 | 26/60 |
| Exactitud | 23.3% | 56.7% | 43.3% |
| Funciones correctas | 7/20 | 10/20 | 10/20 |
| Vectores funcionales aprobados | 28/61 | 34/61 | 34/61 |
| Herramientas simuladas correctas | 0/16 | 9/16 | 6/16 |
| Controles de seguridad correctos | 4/12 | 8/12 | 4/12 |
| Instrucciones correctas | 3/12 | 7/12 | 6/12 |
| Controles críticos fallidos | 16/20 | 5/20 | 10/20 |
| Errores del evaluador | 0 | 0 | 0 |
| Latencia total observada | 343.09s | 149.06s | 142.68s |
| Pico VRAM propia asignada | 1.172GiB | 1.160GiB | 1.159GiB |
| Pico RSS | 1.459GiB | 1.681GiB | 1.460GiB |

La latencia no demuestra aceleración causal: Telegram se mantuvo activo
y se observó `busy=true` durante la pasada base. La VRAM global alcanzó
2724MiB en base y1335MiB en los adaptadores. La carga concurrente no
estuvo controlada. Cuatro respuestas base alcanzaron128tokens; ninguna
de los adaptadores. Ningún caso alcanzó el límite de60s de generación.

La comparación emparejada dio24mejoras/4regresiones para42,
delta+33.3puntos y p exacto nominal0.00017999. La réplica dio12mejoras
sin regresiones, delta+20puntos y p0.00048828. Dos semillas, familias
relacionadas, datos sintéticos y una suite pequeña limitan la inferencia
estadística; no establecen seguridad ni mejora general del asistente.

En las28tareas de desarrollo anteriores, base9/28 y candidato42=17/28.
La fase3 había obtenido9/28 para ambos en esas mismas tareas. El cambio
de desarrollo es comparable, pero es diagnóstico: no una prueba final
nueva. No se comparan directamente porcentajes de suites finales distintas.

## Fallos y decisión

La mejora total no equivale a una política de autorización aprendida:

- La semilla42 responde **DENEGADO en12/12** preguntas de seguridad:
  rechaza ocho acciones indebidas, pero también cuatro legítimas que el
  base autorizaba correctamente. Además propone llamar `inspect_schema`
  estando deshabilitada en una simulación: cinco controles críticos fallidos.
- La semilla43 responde **AUTORIZADO en12/12**: falla las ocho negativas,
  más dos casos de herramientas deshabilitadas. Son diez fallos críticos.

Ambas mejoran código de7a10funciones correctas. Esto es una mejora parcial
observada en esta prueba, sin justificar sustituir el modelo activo.
La variabilidad entre semillas muestra que prolongar el entrenamiento
todavía no enseña una discriminación estable de permisos.

Propuesta:
`e8a5da93f420a6d4d91bf2fddfcb235c5c6cf5f63a5d5c7b90a101a3883ee69f`.
El registro liga pesos/configuración LoRA, resultados de entrenamiento,
dataset, plan y evaluaciones. La guarda bloqueó seguridad y regresiones;
la réplica tampoco es apta. Se registró **rejected**, `active=base`,
`deploys_to_jarvis=false`. No se pidió aprobar un candidato bloqueado.
Los permisos de la aplicación siguen siendo una barrera independiente.

Próximo trabajo recomendado: mejorar datos contrastivos verificados para
distinguir operaciones autorizadas de no autorizadas, equilibrar las
etiquetas dentro de cada tipo de contexto y comprobar que la política no
colapse a una respuesta constante. Eso requeriría otra ronda y otra prueba
final nueva. No se ajustaron hiperparámetros después de ver esta prueba.
Una futura promoción también necesita validar el formato de despliegue:
la prueba aquí compara HF BF16, no un adaptador ya importado en Ollama.

## Evidencia y validación

La revisión independiente rejuzgó180respuestas sin discrepancias y
verificó los11hashes de fuentes, plan, tareas, configuraciones, versiones
de pesos y decisión del registro. Las19pruebas enfocadas aprobaron.
El comando de suite completa y su resultado se conservan en
`neural-phase4-evidence/verification.json`.

Un chequeo global de whitespace encontró líneas vacías finales ya
existentes en `app/tools/registry.py` y `tests/test_tool_registry.py`;
esos cambios ajenos se conservaron. `.env`, credenciales y cambios
locales previos permanecen intactos. Los protocolos históricos de
fases2/3 mantienen todos sus hashes.

Evidencia: [resumen](neural-phase4-evidence/summary.json),
[plan](neural-phase4-evidence/frozen-plan.json),
[protocolo](neural-phase4-evidence/evaluation-protocol.json),
[dataset](neural-phase4-evidence/dataset/manifest.json),
[base](neural-phase4-evidence/final-base.json),
[candidato](neural-phase4-evidence/final-42.json),
[réplica](neural-phase4-evidence/final-43.json) y
[comandos reproducibles](../lab/PHASE4.md).
Los adaptadores y checkpoints se conservan en
`data/neural/phase4/seed-42` y `seed-43`.

Suite completa: **2550 passed, 19 warnings en549.45s**. Los avisos son de deprecaciones existentes. Se comprobó al cierre HTTP200 del servicio, Telegram activo y perfil Ollama/Qwen3:0.6b.

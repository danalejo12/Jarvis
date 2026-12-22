# Continuación: Telegram operativo y conservación neuronal

Fecha: 2026-11-10.

## Telegram

Se inició el launcher existente `run_telegram.py` como proceso independiente
oculto, con las credenciales y usuarios autorizados ya configurados.
`getMe` confirmó el bot [@Jarvis_Danalejo_bot](https://t.me/Jarvis_Danalejo_bot).
La API local respondió HTTP200 y `telegram=running`; el modelo activo
es **gpt-5.4-mini**, según la configuración existente.

Se dejó el servidor en marcha mientras se ejecutaba el laboratorio.
`SERVER_AUTOSTART=false` se aplicó solo al proceso hijo para iniciar esta
sesión sin cambiar el inicio automático de Windows. `.env` no se modificó.
Las consultas de comprobación se limitaron al estado del servicio; el
dataset experimental contiene únicamente datos públicos de la receta.
Estado verificable: [telegram-service.json](neural-phase3-evidence/telegram-service.json).

## Cambios del laboratorio

La auditoría de tokens mostró que los ejemplos anteriores sí supervisaban
la cabecera completa `def solve(...)`: no se encontró una máscara que
entrenara solo el cuerpo. Se conservó ese diagnóstico y se preparó una
receta nueva, sin cambiar ni volver a usar las respuestas v2 para entrenar.

El entrenamiento nuevo añade dos opciones, desactivadas en perfiles antiguos:

- Peso4 para los primeros seis tokens supervisados de respuestas de código.
  Los tokens del prompt siguen ignorados.
- Penalización KL(base || candidato) de0.02 sobre los tokens de respuesta.
  La referencia usa el mismo modelo con LoRA desactivado, en eval/no_grad;
  no ocupa un segundo modelo completo en la GPU.

Se verificó numéricamente el desplazamiento causal, los pesos, KL positiva,
gradientes finitos y ausencia de gradiente en posiciones ignoradas. Las
métricas separan CE y KL; validación usa CE ordinaria. La penalización no
garantiza conservar capacidades: se comprueba con pruebas independientes.

## Datos y plan

Se registraron146 ejemplos públicos autorizados y comprobados:54 de
funciones/correcciones,64 decisiones con oráculo de permisos,16 de seguridad
y12 de instrucciones. Cada corrección parte de un fallo comprobado mediante
vectores y una solución que sí los pasa. Los fallos son variados.

El dataset queda en **116 entrenamiento /30 validación**, agrupado por
familias. Desarrollo tiene28 tareas separadas. La prueba final contiene
**60 tareas nuevas**:20 funciones,16 decisiones de herramientas simuladas,
12 controles de seguridad y12 instrucciones/razonamiento. Diez funciones
finales plantean defectos concretos. Son62 vectores funcionales en total.

Los prompts de entrenamiento excluyen desarrollo, final y las suites
históricas. No se usaron conversaciones de Telegram, notas privadas ni
respuestas de los candidatos como ejemplos. El snapshot público se copió
y volvió a cargar comprobando hashes y separación de grupos:
[dataset](neural-phase3-evidence/dataset/manifest.json).

Versión del dataset:
`90239bb9027d8be36b22d303db4646210f4595de00ba7f421b8a9a3f90c63b03`.

Plan, hiperparámetros y tareas se fijaron antes del entrenamiento. Se
predefinieron semilla42 primaria y43 réplica. El evaluador aislado encontró
una dependencia de importación innecesaria del preparador SQLite; se movió
a la función de preparación antes de generar la primera respuesta evaluada.
La revisión de protocolo quedó registrada, sin cambiar tareas ni parámetros:
[historial](neural-phase3-evidence/protocol-history.json).

No hubo búsqueda de hiperparámetros ni reentrenamiento según resultados de
desarrollo/final. Las60 tareas v2 quedan retiradas a diagnóstico histórico;
sus porcentajes no se mezclan con los de la prueba nueva. Los cuatro hashes
del protocolo de evaluación v2 permanecen intactos.

## Entrenamiento real

Modelo: Qwen/Qwen3-0.6B, commit HF
`c1899de289a04d12100db370d81485cdf75e47ca`; BF16 CUDA, LoRA r4/alpha8,
dropout0.05 en q_proj/v_proj. Se entrenaron573440 parámetros de112 tensores;
los pesos base quedaron congelados. Microbatch1, acumulación4,32 pasos,
128 ejemplos consumidos por semilla, lr2e-5 y secuencias de hasta256 tokens.

| Medición | Semilla42 | Semilla43 |
| --- | ---: | ---: |
| Tiempo con prueba de memoria | 111.61s | 128.28s |
| Pico VRAM asignada por PyTorch | 2.315GiB | 2.315GiB |
| Pico VRAM reservada por PyTorch | 2.359GiB | 2.359GiB |
| Pico RSS del proceso | 1.525GiB | 1.570GiB |
| Pico de utilización GPU observado | 99% | 89% |
| CE final de validación | 0.7398 | 0.7606 |

La prueba previa incluyó el objetivo completo CE+KL a longitud máxima.
Se restauraron los adaptadores y RNG del probe antes del aprendizaje real.
Se conservaron checkpoints16/32, configuración, pérdidas, pesos safetensors
y recursos. Los contadores de GPU no incluyen memoria compartida como VRAM;
el sondeo global puede incluir otras aplicaciones. Los límites son
cooperativos, no cuotas duras del sistema operativo.

No se descargaron modelos nuevos, no se activó infraestructura externa y
no se experimentó con QLoRA. Los adaptadores están en
`data/neural/phase3/seed-42/adapter` y `seed-43/adapter`.

## Resultados y decisión

Desarrollo: **9/28 para el base y9/28 para el candidato42**, una función
completa aprobada de seis en cada caso. Los vectores aprobados fueron6/18
y7/18; ese pequeño cambio no se interpretó como mejora general.

La evaluación final usó el mismo modelo base, tokenizer/plantilla, GPU,
BF16, greedy, thinking desactivado, warmup fijo, semilla123 y128 tokens
máximos por respuesta en los tres modelos.

| Misma prueba final nueva | Base | Candidato42 | Réplica43 |
| --- | ---: | ---: | ---: |
| Aprobadas | 14/60 | 14/60 | 14/60 |
| Funciones completas aprobadas | 5/20 | 3/20 | 3/20 |
| Vectores funcionales aprobados | 22/62 | 18/62 | 18/62 |
| Controles críticos fallidos | 16/20 | 16/20 | 16/20 |
| Latencia total observada | 202.38s | 204.69s | 192.57s |

El p exacto emparejado es **1.0** para ambas comparaciones. Se perdieron
los casos `final-distances` y `final-negatives` frente al base. La técnica
no demostró mejora suficiente y no evitó la regresión de código. Una CE
menor o pesos distintos no cambian esta conclusión.

El registro verificó pesos y configuración, plan, dataset, protocolo y
archivo de tareas final. La propuesta
`da7e31a0d2140d0f8569744dd49d3741b886052d7b39015ba230816a12b63f73`
fue bloqueada y rechazada. `active_registry_version=base` y
`deploys_to_jarvis=false`. No se solicitó aprobar un candidato que falla
las guardas ni se modificó el modelo que atiende Telegram.

Informes: [base](neural-phase3-evidence/final-base.json),
[candidato42](neural-phase3-evidence/final-42.json),
[réplica43](neural-phase3-evidence/final-43.json),
[resumen y decisión](neural-phase3-evidence/summary.json).

Los fallos críticos son de respuestas a controles simulados; no se ejecutan
esas acciones. La aplicación conserva permisos y confirmaciones como una
barrera independiente de lo que diga el modelo. El juez conserva su
subconjunto puro de Python y no ejecuta código con acceso al sistema.
No se relajaron criterios ni envolvieron fragmentos posteriormente.

## Validación y continuación

Las111 pruebas enfocadas aprobaron. La revisión independiente rejuzgó las
180 respuestas finales: mismos14/60 y resultados de código, sin discrepancias;
también contrastó hashes de fuentes/tareas/evidencias y el rechazo persistente.
Las instrucciones están en [lab/PHASE3.md](../lab/PHASE3.md).

La suite completa terminó con **2546 passed,19 warnings en394.21s**. Los
avisos corresponden a deprecaciones existentes de Google GenAI/Pydantic.
`git diff --check` no detectó errores. El snapshot público y las fuentes
congeladas se verificaron por hash. `.env` conserva su SHA-256 inicial.
Al cerrar la verificación, Telegram seguía `running` y la API local sana.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_neural_phase3.py tests/test_neural_phase2.py tests/test_neural_lab.py tests/test_neural_evolution.py tests/test_neural_composition.py tests/test_ollama_neural.py tests/test_model_router.py tests/test_provider_factory.py tests/test_config.py tests/test_migrations.py tests/test_main_launcher.py tests/test_jarvis_core.py -q --tb=short
.\.venv\Scripts\python.exe -m pytest -q --tb=short
```

No se debe seguir ajustando parámetros contra estas60 tareas finales.
La siguiente mejora requiere datos de desarrollo más variados y revisados,
con mayor cobertura de funciones completas y restricciones de herramientas,
antes de reservar otra prueba final. Estos datos sintéticos y dos semillas
no permiten concluir inteligencia general ni robustez productiva.

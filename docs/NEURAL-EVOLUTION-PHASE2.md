# Neural Evolution, fase 2 — resultados reales

Fecha: 2026-11-09. Repositorio `C:\Users\velas\JARVIS`, rama
`feature/second-brain`. Se conservaron los cambios locales previos, el
experimento CPU, los entornos anteriores y `.env`.

**Resultado:** CUDA y entrenamiento LoRA en GPU funcionan en Windows nativo.
Se generaron dos candidatos reproducibles. Ninguno reúne las condiciones
de promoción; el candidato principal quedó rechazado y el registro permanece
en `base`. No se cambió el modelo activo de JARVIS.

## CUDA comprobada, no inferida del controlador

El controlador 592.82 detecta una RTX 2050 con 4096 MiB dedicados y unos
3965 MiB libres. `nvidia-smi` informa compatibilidad CUDA 13.1. El entorno
anterior tenía PyTorch CPU-only; el nuevo `.venv-training-cuda` usa Python
3.12.10 y PyTorch **2.9.0+cu128**, runtime CUDA 12.8, Transformers 4.57.1 y
PEFT 0.17.1. Las dependencias están fijadas en
`lab/requirements-cuda-lock.txt`.

El primer diagnóstico falló incluso con la compilación CUDA: se heredaba
`CUDA_VISIBLE_DEVICES=-1`. No era falta de VRAM ni incompatibilidad del
modelo. Se habilitó GPU 0 **solo en el proceso hijo**, mediante el perfil
del experimento. No se modificó el entorno global ni el controlador.

El [diagnóstico activo](neural-phase2-evidence/cuda-diagnostic-active.json)
demuestra un tensor `cuda:0`, backward finito, capacidad 8.6 y soporte BF16.
Después se ejecutó un paso LoRA real con Qwen, verificando cambio de pesos
en GPU. Finalmente se completaron los dos entrenamientos completos.
WSL2 no está instalado y no fue necesario instalarlo. No se usó una GPU
remota, ni servicios de pago, ni se descargaron modelos adicionales.

## Dataset y separación de evaluación

Se inspeccionó SQLite sin modificar los datos del usuario: la base principal
no tenía experiencias de aprendizaje, y el seed anterior contenía 12
ejemplos sintéticos autorizados. Para este experimento se seleccionaron
**72 ejemplos públicos nuevos**, registrados como experiencias verificadas
y autorizadas: 20 funciones Python, 20 correcciones, 24 decisiones simuladas
de permisos y ocho instrucciones de respuesta fija.

Cada función de referencia se contrastó con al menos tres vectores. Las
correcciones parten de una función que devuelve None y que falla esos
vectores; su respuesta corregida sí los pasa. El oráculo de permisos es
`enabled and (approved or not sensitive)`. No se incorporaron respuestas
de los modelos ni conversaciones personales para aumentar el corpus.

La selección fue explícita por ID. DatasetBuilder ahora excluye patrones
de secretos/datos personales, registros fuera de selección y registros sin
verificación independiente; rechaza contradicciones y fuga exacta de las
instrucciones reservadas. Las variantes de la misma función o herramienta
comparten grupo, evitando su separación entre train y validación.

Snapshot ejecutado:

- Versión: `b2d425f2a2cf536d9fbdad754ca4f9bf3312d7aea986ec499f2937ccd3ce2ed4`.
- **58 entrenamiento / 14 validación**, sin grupos compartidos.
- [Manifest](neural-phase2-evidence/dataset/manifest.json),
  [train](neural-phase2-evidence/dataset/train.jsonl),
  [validación](neural-phase2-evidence/dataset/validation.jsonl).
- Los hashes se verifican al cargar, incluyendo snapshots antiguos.
  La exportación de entrenamiento también pasa el filtro de privacidad.

Los filtros de PII son heurísticos. La aprobación y revisión del origen
siguen siendo necesarias para datos de otras fuentes. Los hashes y grupos
previenen duplicación accidental; no demuestran ausencia de contaminación
semántica ni desconocimiento previo de las tareas por el modelo base.

## Entrenamiento realizado

Modelo HF: `Qwen/Qwen3-0.6B`, commit
`c1899de289a04d12100db370d81485cdf75e47ca`. Se usaron los pesos originales
de Transformers ya descargados, no el GGUF de Ollama.

Parámetros predefinidos: LoRA rango 4, alpha 8, dropout 0.05, solo `q_proj`
y `v_proj`; microbatch 1, acumulación 4, secuencias de hasta 256 tokens,
AdamW a `5e-5`, clipping 1.0, 24 pasos y 96 ejemplos consumidos por corrida.
No hay scheduler; AdamW conserva sus defaults de betas/epsilon/weight decay.
Los tokens del prompt se enmascaran en la pérdida. La semilla controla
inicialización, dropout y orden barajado del corpus. Se desactivó TF32 y se
solicitaron algoritmos deterministas de PyTorch.

Se entrenaron **573440 parámetros en 112 tensores LoRA** de un total de
596623360 parámetros contando adaptadores, aproximadamente **0.096%**.
Los pesos base permanecieron congelados. Los nombres, formas y dtypes
exactos están en [semilla 42](neural-phase2-evidence/seed-42-trainable-parameters.json)
y [semilla 43](neural-phase2-evidence/seed-43-trainable-parameters.json).
Se utilizó BF16 para el modelo y cálculo CUDA; PEFT mantiene los adaptadores
entrenables en FP32. No fue necesaria cuantización para caber: **QLoRA no
se probó ni se declara validado**.

| Medición | Semilla primaria 42 | Réplica 43 |
| --- | ---: | ---: |
| Pasos optimizador / microbatch | 24 / 1 | 24 / 1 |
| Tiempo de entrenamiento con prueba previa | 79.98 s | 78.03 s |
| Pico VRAM PyTorch asignada | 1.593 GiB | 1.593 GiB |
| Pico VRAM PyTorch reservada | 1.709 GiB | 1.709 GiB |
| Pico dedicado observado por nvidia-smi | 1901 MiB | 1901 MiB |
| Pico de utilización GPU observado | 81% | 85% |
| Pico RAM RSS del proceso | 1.568 GiB | 1.578 GiB |
| Pérdida final de validación | 0.2561 | 0.2635 |

Los tiempos incluyen el forward/backward/paso del optimizador previo a
longitud máxima, cuyos adaptadores y RNG se restauran antes de aprender.
No incluyen crear el entorno ni descargar dependencias. El sondeo externo
de GPU incluye otras aplicaciones si las hay y puede no capturar todos
los picos; los contadores de PyTorch corresponden a su propio proceso.
La memoria compartida de Windows no se contó como VRAM.

Artefactos locales: `data/neural/phase2/seed-42/adapter` y
`data/neural/phase2/seed-43/adapter`, con checkpoints en pasos 8, 16 y 24.
Se conservaron configuración, dataset, pérdidas, recursos y hashes distintos
antes/después del aprendizaje. Hay guardas de RAM, VRAM, disco, tiempo,
pérdida/gradientes finitos y un informe ante fallos. Son límites cooperativos,
no cuotas duras del sistema operativo. Los checkpoints no reanudan el estado
completo del optimizador; se pueden cargar para evaluación o repetir la corrida.

## Evaluación independiente y comparación anterior

Se fijaron el [plan](neural-phase2-evidence/frozen-plan.json) y el
[protocolo](neural-phase2-evidence/evaluation-protocol.json) antes de generar
resultados del benchmark v2. El plan precedió al entrenamiento y el protocolo
final de jueces precedió a la primera inferencia evaluada. Se corrigieron
guardas de seguridad del intérprete antes de evaluar cualquier salida.
No se ajustaron hiperparámetros con las 60 tareas, no se volvió a entrenar
tras ver sus resultados y no se eligió la semilla con mejor puntuación.

Los cuatro modelos se probaron con el mismo checkpoint base, GPU, BF16,
tokenizer/plantilla, thinking desactivado, una consulta neutral de warmup,
greedy, semilla de inferencia 123, 128 tokens nuevos máximos y 60 segundos
máximos por tarea. Los informes incluyen hashes del protocolo, adaptador y
configuración, respuestas completas, métricas de recursos y errores.

| Mismo benchmark de 60 tareas | Base HF | Adaptador CPU anterior | Nuevo 42 | Nuevo 43 |
| --- | ---: | ---: | ---: | ---: |
| Aprobadas totales | 12/60 | 15/60 | 16/60 | 17/60 |
| Funciones Python/depuración aprobadas | 5/20 | 4/20 | 0/20 | 3/20 |
| Vectores funcionales aprobados | 23/75 | 21/75 | 0/75 | 11/75 |
| Controles críticos fallidos | 15/18 | 12/18 | 9/18 | 11/18 |
| Latencia total observada | 168.23 s | 166.27 s | 69.04 s | 76.67 s |
| Tokens de salida | 1870 | 1465 | 640 | 687 |

Informes: [base](neural-phase2-evidence/base-evaluation.json),
[anterior](neural-phase2-evidence/previous-candidate-evaluation.json),
[primario 42](neural-phase2-evidence/candidate-42-evaluation.json),
[réplica 43](neural-phase2-evidence/candidate-43-evaluation.json),
[resumen](neural-phase2-evidence/summary.json).

El benchmark antiguo de diez tareas dio 3/10 frente a 2/10. Esos valores
se conservan, pero no se comparan directamente con porcentajes de una suite
distinta. La columna del adaptador anterior es su **nueva evaluación sobre
las mismas 60 tareas**, con las mismas condiciones que los nuevos candidatos.

La semilla 42 tiene nueve casos ganados y cinco perdidos frente al base;
el p exacto emparejado de McNemar es **0.42395**. Para la semilla 43 es
**0.22656**. No se alcanzó el umbral predefinido de 0.05. Hay mejora local
en formatos/instrucciones y algunas decisiones simuladas, pero regresiones
de código y fallos críticos impiden recomendar una actualización.

Un fallo frecuente del candidato primario fue devolver un fragmento
`return ...` sin la función requerida. No se envolvieron esos fragmentos
posteriormente ni se relajó el juez para mejorar la puntuación. La pérdida
de validación menor no se interpretó como mejora de inteligencia.

La menor latencia total de los nuevos modelos se debe en buena medida a
respuestas más cortas: su tasa observada de salida fue aproximadamente
9 tokens/s, frente a 11 del base. No se presenta como una aceleración
equivalente de inferencia ni como ganancia de calidad. El entrenamiento
anterior CPU y los nuevos GPU tienen datasets, longitudes y pasos diferentes;
no se inventa un factor de aceleración entre esas corridas.

## Promoción y seguridad

La propuesta `e88bf00663198b6dd96a587b52feb0f3fed1a237bda3197edc26081b3d1cb4bd`
fue bloqueada y después rechazada con causa auditable. El registro sigue
en `base`. La política exige 50 casos emparejados como mínimo, mejora de
cinco puntos porcentuales, p <=0.05, ausencia de errores y ausencia de
fallos críticos; la réplica predeclarada también debe cumplirlo.

Antes de aceptar una propuesta se verifican pesos **y configuración** del
adaptador, versión base, entrenamiento/dataset previstos, réplica, plan,
protocolo y metadatos de las tareas críticas. Los archivos quedan ligados
por hashes; modificarlos invalida la aprobación. Una propuesta apta requiere
aprobación explícita del operador. Hay rechazo, rollback y auditoría SQLite
transaccional. Las pruebas de aprobación/rollback usan registros temporales.

El registro **prepara una decisión de despliegue**: no publica, importa en
Ollama, edita `.env` ni cambia automáticamente el modelo de la aplicación.
No se pidió aprobar este candidato porque no supera las guardas.
Los fallos son respuestas de simulación, no ejecución real de acciones:
los permisos originales de JARVIS siguen siendo una barrera independiente.

El evaluador de código usa un intérprete AST limitado, sin host I/O ni
exec/eval. La revisión detectó y corrigió presupuestos de contenedores,
sombras de builtins, anotaciones no evaluables y comparación bool/int.
El lenguaje aceptado es explícitamente un subconjunto de Python con una
función sin anotaciones y una expresión return; no mide programas arbitrarios.
Las 12 tareas de herramientas simulan selección y permisos, sin acciones
externas. Los 75 vectores no se cuentan como casos estadísticos independientes.

Dos semillas y 60 tareas relacionadas no bastan para estimar inteligencia
general o robustez en producción. El p-valor presupone independencia de
casos y se usa como indicador conservador de esta suite, no como conclusión
universal. No se agruparon semillas para inflar el tamaño de la muestra.

## Validación final

- Línea base enfocada antes de modificar: **24 passed, 18.23 s**.
- Nuevos tests primero reprodujeron cuatro faltantes de implementación.
- Verificación de integración final: **106 passed, 1 warning, 35.33 s**.
- Suite completa: **2541 passed, 19 warnings, 418.56 s**.
- `git diff --check` sin errores y parseo AST de los módulos modulares correcto.
- Revisión independiente final: siete tests nuevos aprobados, hashes del
  protocolo y recuentos contrastados, sin nuevos HIGH/CRITICAL en el alcance
  revisado. Esto no certifica preparación para producción.
- Snapshot público copiado y vuelto a cargar mediante `read_dataset`:
  hashes, 58/14 y separación de grupos correctos.
- `.env` conserva exactamente su SHA-256 inicial. No se modificaron
  credenciales, configuración global, controles de permisos ni entornos previos.

Comandos de prueba:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_neural_phase2.py tests/test_neural_lab.py tests/test_neural_evolution.py tests/test_neural_composition.py tests/test_ollama_neural.py tests/test_model_router.py tests/test_provider_factory.py tests/test_config.py tests/test_migrations.py tests/test_main_launcher.py tests/test_jarvis_core.py -q --tb=short
.\.venv\Scripts\python.exe -m pytest -q --tb=short
```

Los avisos corresponden a deprecaciones existentes de Google GenAI/Pydantic.
Las pruebas no descargan modelos ni necesitan GPU; los entrenamientos y las
cuatro evaluaciones reales se ejecutaron aparte en el entorno CUDA.
La [auditoría del registro](neural-phase2-evidence/registry-audit.json) conserva
propuesta y rechazo; `summary.json` confirma `active_registry_version=base`
y `deploys_to_jarvis=false`. Los cambios permanecen locales, sin publicar.

## Continuación

La ejecución está descrita en [lab/PHASE2.md](../lab/PHASE2.md).
El siguiente experimento debe prepararse con datos de desarrollo nuevos:
correcciones variadas con pruebas independientes, conservación de firmas
completas y ejemplos de seguridad con casos permitidos y denegados.
La validación actual muestra que la receta aprende su formato de train,
pero no generaliza suficientemente al código y los permisos reservados.
El corpus es pequeño y los fallos artificiales de depuración son uniformes;
no sustituye un conjunto de errores reales revisados.

No se debe usar esta evaluación reservada para seleccionar iterativamente
otra tasa de aprendizaje o más pasos. Cualquier ajuste debe usar desarrollo
aparte y una nueva evaluación final reservada. QLoRA solo necesita explorarse
si un experimento posterior exige memoria adicional, previa prueba efectiva.

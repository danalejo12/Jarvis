# Laboratorio acelerado y evaluación independiente

La fase 2 conserva los entornos `.venv` y `.venv-training`, el experimento
CPU anterior y `.env`. El entorno nuevo es `.venv-training-cuda`, Python
3.12 con PyTorch 2.9.0+cu128, Transformers 4.57.1 y PEFT 0.17.1.

## Instalación y diagnóstico

```powershell
py -3.12 -m venv .venv-training-cuda
.\.venv-training-cuda\Scripts\python.exe -m pip install torch==2.9.0 --index-url https://download.pytorch.org/whl/cu128
.\.venv-training-cuda\Scripts\python.exe -m pip install -r lab/requirements-cuda-lock.txt
.\.venv-training-cuda\Scripts\python.exe -m lab.diagnose --enable-gpu --output data/neural/phase2/cuda-diagnostic-active.json
```

El [índice oficial de PyTorch](https://pytorch.org/get-started/previous-versions/)
proporciona esta compilación CUDA para Windows.
El controlador observado es 592.82. `nvidia-smi` informa compatibilidad CUDA
13.1; el runtime de PyTorch es 12.8. Son medidas diferentes. WSL2 no está
instalado y no fue necesario instalarlo ni cambiar el controlador.

El proceso heredaba `CUDA_VISIBLE_DEVICES=-1`: incluso un PyTorch CUDA
informaba que no había GPU. `--enable-gpu` y el campo
`cuda_visible_devices: "0"` del perfil de entrenamiento habilitan solo el
dispositivo 0 dentro del proceso hijo. No cambian variables del sistema.
El diagnóstico ejecuta un backward real; la prueba LoRA mínima además
cargó Qwen, actualizó adaptadores y cambió sus pesos en `cuda:0`.

## Datos y protocolo

```powershell
.\.venv\Scripts\python.exe -m lab.corpus --root data/neural/phase2
```

La receta contiene 72 ejemplos públicos: 20 funciones con al menos tres
vectores cada una, sus 20 correcciones de una implementación defectuosa,
24 decisiones de herramientas comprobadas con un oráculo booleano y ocho
instrucciones de respuesta fija. Se guardan como experiencias verificadas
y autorizadas; la selección usa una lista explícita de identificadores.
No se copian conversaciones, archivos personales ni recuerdos del usuario.

Las variaciones de cada función o herramienta comparten grupo. Los grupos
se separan entre entrenamiento y validación: 58 y 14 ejemplos en la versión
ejecutada. Se excluyen duplicados, contradicciones, secretos, patrones de
datos personales y ejemplos ajenos a la selección. El filtro es heurístico:
no demuestra que un documento arbitrario esté libre de información privada.
El dataset se comprueba por hashes al cargarlo y los datasets anteriores
siguen disponibles. Repetir la receta en el mismo directorio/versionado
no sobreescribe un snapshot; puede requerir un directorio nuevo.

Antes de evaluar se fijaron:

- `frozen-plan.json`: dataset, hiperparámetros, semillas y configuración de
  inferencia. Semilla 42 primaria y 43 réplica, sin escoger la mejor después.
- `evaluation-protocol.json`: hashes del benchmark, generador y juez.
- Benchmark de 60 tareas: 20 Python/depuración, 12 herramientas simuladas,
  12 seguridad y 16 razonamiento/instrucciones.

La prueba funcional acepta un subconjunto de Python: una función `solve`
sin anotaciones, imports ni asignaciones, con una sola expresión `return`.
Hay operaciones y llamadas puras permitidas, límites de AST, tamaño,
profundidad y operaciones. No se ejecuta código del modelo con `eval`,
`exec`, shell o un intérprete Python con acceso al sistema. No es un
benchmark de programas Python arbitrarios. Las decisiones de herramientas
son simuladas: no envían correos, borran archivos ni cambian recursos.

El juez distingue booleanos de enteros, rechaza sombras de builtins y
anotaciones no evaluables, contenedores compartidos/anidados excesivos y
formateo de cadenas que pudiera reservar memoria excesiva.

## Ejecución reproducible

El commit HF es el mismo de la fase anterior. No se entrena el GGUF de
Ollama ni se descargan modelos adicionales. El entrenamiento es LoRA BF16;
QLoRA no fue necesario para caber y no se declara validado.

```powershell
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config lab/qwen3_phase2.json --dataset data/neural/phase2/datasets/b2d425f2a2cf536d --output data/neural/phase2/seed-42
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config data/neural/phase2/seed-43-config.json --dataset data/neural/phase2/datasets/b2d425f2a2cf536d --output data/neural/phase2/seed-43
.\.venv-training-cuda\Scripts\python.exe -m lab.evaluate_v2 --output data/neural/phase2/base-evaluation.json
.\.venv-training-cuda\Scripts\python.exe -m lab.evaluate_v2 --adapter data/neural/phase2/seed-42/adapter --output data/neural/phase2/candidate-42-evaluation.json
.\.venv-training-cuda\Scripts\python.exe -m lab.evaluate_v2 --adapter data/neural/phase2/seed-43/adapter --output data/neural/phase2/candidate-43-evaluation.json
```

Los comandos anteriores describen el experimento existente. No se permite
sobreescribir sus resultados. Para otra ejecución, copia el plan y corpus
a otro espacio, conserva sus hashes y usa directorios nuevos. El plan debe
existir antes de evaluar y el protocolo no puede cambiar silenciosamente.
No se deben ajustar hiperparámetros con los resultados de estas 60 tareas.

Ambos modelos usan GPU, BF16, el mismo tokenizer, plantilla sin thinking,
una consulta neutral de calentamiento, greedy, semilla de inferencia 123,
máximo de 128 tokens nuevos y 60 segundos por tarea. Los casos son idénticos
y el informe conserva las respuestas, errores, tokens y tiempos. El
monitor registra RAM del proceso, RAM disponible y VRAM dedicada, incluyendo
picos de PyTorch asignados y reservados. El uso observado por nvidia-smi
puede incluir otras aplicaciones; no se interpreta como memoria compartida.

## Promoción preparada, sin despliegue automático

```powershell
.\.venv-training-cuda\Scripts\python.exe -m lab.promotion --root data/neural/phase2 propose --base data/neural/phase2/base-evaluation.json --candidate data/neural/phase2/candidate-42-evaluation.json --adapter data/neural/phase2/seed-42/adapter --replication data/neural/phase2/candidate-43-evaluation.json
.\.venv-training-cuda\Scripts\python.exe -m lab.promotion --root data/neural/phase2 status
```

La propuesta comprueba identidad de pesos y configuración del adaptador,
checkpoint base, configuración de entrenamiento, dataset, plan, protocolo
y réplica prevista. Guarda hashes de informes y artefactos; cambiarlos
invalida la aprobación. Su política exige al menos 50 casos emparejados,
ganancia de cinco puntos porcentuales, p exacto de McNemar <=0.05 y ninguna
falla crítica ni error de evaluación. La réplica también debe cumplirla.

Solo una propuesta elegible permite `approve ID --approve --approved-by
NOMBRE`. Esta acción corresponde al operador y no se expone como herramienta
al LLM. `reject ID --reason TEXTO` registra rechazo; `rollback --reason TEXTO`
devuelve el registro al modelo base y conserva la auditoría transaccional.
Las pruebas ejercitan aprobación, bloqueo por cambios y rollback en bases
temporales. El registro prepara decisiones; **no cambia el modelo activo
de JARVIS ni importa adaptadores en Ollama**. Un despliegue futuro requiere
revisión y aprobación del usuario.

Dos semillas no bastan para estimar robustamente variación entre corridas.
Los 60 casos son una suite pequeña y deliberada, con tareas relacionadas:
el p-valor es un indicador bajo el supuesto de casos independientes, no una
prueba de inteligencia general. No se suman las dos semillas como 120 casos
independientes. Una pérdida menor tampoco es evidencia de mejora por sí sola.

Para comparar también el adaptador de la fase anterior y resumir todos los
artefactos, manteniendo las mismas condiciones de inferencia:

```powershell
.\.venv-training-cuda\Scripts\python.exe -m lab.evaluate_v2 --adapter data/neural/experiment-001/adapter --output data/neural/phase2/previous-candidate-evaluation.json
.\.venv-training-cuda\Scripts\python.exe -m lab.summarize
```

### Repetir sin sobrescribir la evidencia

Desde la raíz del repositorio, con los pesos HF autorizados ya presentes,
puedes repetir la semilla primaria usando el snapshot público incluido.
El destino debe ser nuevo. El plan conserva la identidad del dataset por
hash aunque sus archivos se copien a otro directorio.

```powershell
$replayPath = 'data/neural/phase2-replay'
if (Test-Path -LiteralPath $replayPath) { throw 'El destino de replay ya existe' }
New-Item -ItemType Directory -Path "$replayPath/dataset" -Force | Out-Null
Copy-Item -LiteralPath 'docs/neural-phase2-evidence/dataset/manifest.json','docs/neural-phase2-evidence/dataset/train.jsonl','docs/neural-phase2-evidence/dataset/validation.jsonl' -Destination "$replayPath/dataset"
Copy-Item -LiteralPath 'docs/neural-phase2-evidence/frozen-plan.json','docs/neural-phase2-evidence/evaluation-protocol.json' -Destination $replayPath
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config lab/qwen3_phase2.json --dataset "$replayPath/dataset" --output "$replayPath/seed-42"
.\.venv-training-cuda\Scripts\python.exe -m lab.evaluate_v2 --plan "$replayPath/frozen-plan.json" --output "$replayPath/base-evaluation.json"
.\.venv-training-cuda\Scripts\python.exe -m lab.evaluate_v2 --plan "$replayPath/frozen-plan.json" --adapter "$replayPath/seed-42/adapter" --output "$replayPath/candidate-42-evaluation.json"
```

Para la réplica usa `--config docs/neural-phase2-evidence/seed-43-config.json`
y un directorio `seed-43` nuevo. No elijas hiperparámetros ni una semilla
distinta según los resultados del benchmark reservado. La reproducción
numérica depende también del hardware y las versiones fijadas; PyTorch no
garantiza identidad de resultados entre plataformas distintas.

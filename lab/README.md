# Primer laboratorio neuronal

Este proceso es independiente de la aplicación. No se importa PyTorch en
el arranque de JARVIS. Los pesos Ollama GGUF sirven para inferencia; LoRA
usa el checkpoint HF original, no intenta entrenar el GGUF.

## Entorno reproducible

Desde PowerShell, en la raíz del repositorio:

```powershell
py -3.12 -m venv .venv-training
.\.venv-training\Scripts\python.exe -m pip install -r lab/requirements-lock.txt
.\.venv\Scripts\python.exe -m lab.seed
.\.venv-training\Scripts\python.exe -m lab.train --preflight
```

El dataset inicial es un corpus sintético pequeño de 12 operaciones Python
autorizado para este experimento: los resultados se calculan con funciones
fijas y se comprueban con vectores de referencia. No usa conversaciones.
Diez ejemplos entrenan y dos validan. Las diez tareas de evaluación viven
aparte en `app/learning/evaluation.py`; se excluyen del dataset por hash.
Esta comprobación detecta duplicados exactos normalizados; no demuestra
ausencia de contaminación semántica o conocimiento previo del modelo.

Usa la ruta exacta que imprime `lab.seed` como `<dataset>`. El nombre es un
hash del contenido y la procedencia. No edites sus particiones: el lector
comprueba hashes y consentimiento. Una corrección o revocación en SQLite
afecta futuras versiones; las exportaciones anteriores deben eliminarse
manualmente si se revoca el consentimiento.

## Entrenamiento y evaluación

La configuración fija el commit HF de Qwen3-0.6B. Por defecto trabaja
offline con los pesos ya descargados. Para una máquina nueva, una descarga
requiere autorización y el parámetro explícito `--allow-download` de train.

```powershell
.\.venv-training\Scripts\python.exe -m lab.evaluate --output data/neural/base-evaluation.json
.\.venv-training\Scripts\python.exe -m lab.train --dataset <dataset> --output data/neural/experiment-001
.\.venv-training\Scripts\python.exe -m lab.evaluate --adapter data/neural/experiment-001/adapter --baseline data/neural/base-evaluation.json --output data/neural/candidate-evaluation.json
```

LoRA: rango 4 en q_proj/v_proj, microbatch 1, acumulación 4, secuencias de
hasta 128 tokens, cuatro pasos para el primer smoke. Solo los tokens de la
respuesta contribuyen a la pérdida. Se rechazan ejemplos que no caben o
cuya plantilla no coincide; no se truncan silenciosamente.

Antes del aprendizaje se ejecuta un forward/backward y un paso del
optimizador a la longitud máxima. Se restauran los adaptadores y se
descarta ese estado antes del entrenamiento real. Se guardan métricas,
checkpoints cada dos pasos y el adaptador final en safetensors. Se
comprueba que los pesos entrenables cambien mediante SHA-256.

La CPU requiere al menos 6 GiB de RAM libre antes de cargar pesos. CUDA
requiere 3 GiB de RAM libre y 3 GiB de VRAM dedicada libre; no se cuenta la
memoria compartida. Durante el entrenamiento se exige margen operativo de
1 GiB RAM y 256 MiB VRAM. Hay límites de duración, disco y cuatro hilos CPU.
Son controles cooperativos entre pasos; no constituyen cuotas duras del SO.

La instalación inicial de PyTorch observada era **CPU-only**. Cambiar
`device` a `cuda` no la convierte en CUDA. Una instalación CUDA o WSL2
requiere un entorno separado compatible. QLoRA es opcional: instalar
bitsandbytes compatible y poner `device=cuda`, `quantize_4bit=true` antes de
volver a probar memoria. No se presupone compatibilidad con Unsloth.

## Interpretación y recuperación

`result.json` demuestra cambio de pesos, no mejora de calidad. Compara las
mismas tareas exactas y consulta regresiones. El benchmark pequeño no mide
inteligencia general ni ejecuta código generado. Una respuesta de Python
exacta prueba sintaxis esperada, no ejecución funcional de programas.

Ante fallo, consulta `failure.json`, `preflight.json`, `memory_probe.json`
y `metrics.jsonl`. Conserva el experimento y repite en otro directorio.
Los checkpoints permiten cargar adaptadores intermedios con `lab.evaluate`;
esta versión no reanuda el estado completo del optimizador.

No se publica ni activa ningún adaptador automáticamente. La evaluación
HF carga el adaptador dentro de este proceso. Importarlo/convertirlo a
Ollama, promoverlo en la aplicación y construir el registro con rollback
son fases posteriores; el modelo principal permanece sin adaptaciones.

Referencias primarias:
[modelo Qwen](https://huggingface.co/Qwen/Qwen3-0.6B),
[PEFT](https://huggingface.co/docs/peft/quicktour),
[Ollama chat](https://docs.ollama.com/api/chat).

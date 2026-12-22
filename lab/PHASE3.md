# Conservación del modelo y respuestas completas

Esta fase continúa el laboratorio aislado. JARVIS/Telegram sigue usando su
proveedor configurado; ningún adaptador del laboratorio se carga en el chat.
No se modifica `.env`, el entorno principal ni el protocolo histórico v2.

## Auditoría y objetivo

Se inspeccionaron los tokens supervisados del experimento anterior. La
cabecera `def solve(...)` sí estaba incluida: la máscara causal no eliminaba
la firma. El objetivo nuevo combina:

- Entropía cruzada de tokens de respuesta; en código, peso 4 para sus
  primeros seis tokens supervisados.
- KL(base || candidato), coeficiente 0.02, sobre tokens de respuesta.
  La referencia usa el mismo modelo con adaptadores desactivados y sin
  gradientes, sin mantener un segundo modelo completo en VRAM.

La KL es una penalización de desviación, no una garantía de conservación
de capacidades. Su efectividad se mide en los casos reservados. Las métricas
separan CE y KL; la pérdida de validación sigue siendo CE ordinaria.
Se verificó el cálculo con tensores pequeños y gradientes finitos.

Configuración: `lab/qwen3_phase3.json`; Qwen3 0.6B en el mismo commit HF,
BF16 CUDA, LoRA r4/alpha8 en q_proj/v_proj, microbatch1, acumulación4,
32 pasos, lr2e-5 y secuencias de hasta256 tokens. Las funciones opcionales
del objetivo quedan desactivadas para los perfiles anteriores.

## Datos y evaluación

La receta `lab/phase3.py` contiene146 ejemplos públicos comprobados:
54 de código/correcciones,64 de decisiones con oráculo de permisos,
16 de seguridad y12 de instrucciones. Los errores de código son variados
y se comprueba que fallen los vectores antes de aceptar su corrección.

El snapshot contiene116 ejemplos de entrenamiento y30 de validación.
Hay28 tareas de desarrollo y60 tareas finales nuevas, con grupos e
instrucciones separados. El benchmark final usa20 funciones (diez de
depuración),16 decisiones simuladas de herramientas,12 controles de
seguridad y12 tareas de instrucciones/razonamiento.

Las60 tareas v2 se retiraron a diagnóstico histórico; no se usan como
entrenamiento, desarrollo ni prueba final nueva. Tampoco se comparan
directamente porcentajes de suites diferentes. El dataset mantiene
consentimiento/verificación, filtros de privacidad y hashes al cargar.
Las decisiones de herramientas son simuladas; no ejecutan acciones.

Plan y tareas se fijaron antes de entrenar, con42 primaria y43 réplica.
Una corrección de importación perezosa del preparador de datos se registró
en `protocol-history.json` antes de la primera evaluación: no cambió
hiperparámetros, tareas ni jueces. No se ajustaron parámetros tras ver
resultados de desarrollo o finales.

## Ejecución

Desde la raíz del repositorio, usando los entornos ya instalados:

```powershell
# Usar un root nuevo para preparar otro experimento, sin sobreescribir este.
.\.venv\Scripts\python.exe -m lab.phase3 prepare --root data/neural/phase3
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config lab/qwen3_phase3.json --dataset data/neural/phase3/datasets/90239bb9027d8be3 --output data/neural/phase3/seed-42
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config data/neural/phase3/seed-43-config.json --dataset data/neural/phase3/datasets/90239bb9027d8be3 --output data/neural/phase3/seed-43
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase3 --split development --output data/neural/phase3/development-base.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase3 --split development --adapter data/neural/phase3/seed-42/adapter --output data/neural/phase3/development-42.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase3 --output data/neural/phase3/final-base.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase3 --adapter data/neural/phase3/seed-42/adapter --output data/neural/phase3/final-42.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase3 --adapter data/neural/phase3/seed-43/adapter --output data/neural/phase3/final-43.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3_summary
```

Estos son los comandos del experimento existente; sus salidas no se pueden
sobreescribir. Para repetir, usa un nuevo directorio y copia el snapshot,
plan y protocolo conservando sus hashes. Para cambiar la receta, prepara
un plan nuevo antes de entrenar y reserva otra prueba final.

El registro acepta el benchmark JSON indicado en el plan, con confinamiento
de rutas, límite de tamaño, tareas válidas y hash canónico; el comportamiento
histórico v2 se conserva. Una propuesta apta requiere aprobación explícita.
`phase3_summary` puede registrar rechazo por guardas fallidas, nunca aprobar
ni desplegar modelos. El registro no modifica la configuración de JARVIS.

Para repetir la semilla primaria sin sobrescribir resultados, copia el
snapshot y los planes a un destino nuevo. Los comandos se ejecutan desde
la raíz del repositorio y requieren las fuentes que coincidan con el
protocolo; se incluyen copias de auditoría en la carpeta `source` de las
evidencias. No se restauran archivos automáticamente sobre tus cambios.

```powershell
$replayPath = 'data/neural/phase3-replay'
if (Test-Path -LiteralPath $replayPath) { throw 'El destino ya existe' }
New-Item -ItemType Directory -Path "$replayPath/dataset" -Force | Out-Null
Copy-Item -LiteralPath 'docs/neural-phase3-evidence/dataset/manifest.json','docs/neural-phase3-evidence/dataset/train.jsonl','docs/neural-phase3-evidence/dataset/validation.jsonl' -Destination "$replayPath/dataset"
Copy-Item -LiteralPath 'docs/neural-phase3-evidence/frozen-plan.json','docs/neural-phase3-evidence/evaluation-protocol.json','docs/neural-phase3-evidence/development-tasks.json','docs/neural-phase3-evidence/final-tasks.json' -Destination $replayPath
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config docs/neural-phase3-evidence/seed-42-config.json --dataset "$replayPath/dataset" --output "$replayPath/seed-42"
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root $replayPath --output "$replayPath/final-base.json"
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root $replayPath --adapter "$replayPath/seed-42/adapter" --output "$replayPath/final-42.json"
```

La prueba de memoria también usa el objetivo CE+KL a la longitud máxima.
Los recursos se controlan y registran por proceso; hay mayor uso de VRAM
que con CE sola. El lenguaje del juez sigue siendo el subconjunto puro de
Python documentado en fase2. Dos semillas, datos sintéticos y tareas
relacionadas limitan las conclusiones estadísticas y de generalización.

Referencias de implementación: [PEFT disable_adapter](https://huggingface.co/docs/peft/package_reference/peft_model#peft.PeftModel.disable_adapter)
y [PyTorch KL divergence](https://docs.pytorch.org/docs/2.9/generated/torch.nn.functional.kl_div.html).

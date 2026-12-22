# Exposición adicional a los datos verificados

Esta ronda mantiene el modelo base y el objetivo de fase3, y prueba una
receta predefinida de100 pasos a lr1e-4, en lugar de32 pasos a lr2e-5.
No es una continuación de un adaptador rechazado: ambas semillas parten
del mismo checkpoint base congelado. No se descargan pesos nuevos.

Se reutiliza sin modificar el snapshot público146 ejemplos (116/30),
con separación por familias y controles de consentimiento, privacidad y
hashes. No se incorporan mensajes de Telegram ni recuerdos privados.
Los400 ejemplos consumidos por semilla son exposiciones repetidas a
los116 ejemplos, no400 ejemplos distintos.

Se reservan60 tareas finales nuevas:10Python,10depuración,16decisiones
simuladas de herramientas,12seguridad y12instrucciones. Sus referencias
de código pasan vectores con casos límite; las diez implementaciones
defectuosas fallan. Los escenarios de permisos incluyen permitidos y
denegados. No se ejecutan llamadas reales a herramientas. Los dominios
y la regla de autorización se comparten con entrenamiento; los prompts
y las operaciones finales son distintos. Esto mide transferencia dentro
de una distribución pequeña, no inteligencia general ni seguridad real.

Desarrollo conserva28 tareas anteriores solo como diagnóstico. No se
seleccionan hiperparámetros, checkpoints ni semillas con ellas o con la
prueba final. Se informan42primaria y43réplica, ambas al paso100. Las
suites finales anteriores quedan retiradas y sus porcentajes no se
comparan directamente con esta suite.

Configuración: BF16 CUDA, Qwen3-0.6B en commitHF fijo, LoRA r4/alpha8
q_proj/v_proj, dropout0.05, microbatch1, acumulación4, máximo256tokens,
KL(base||candidato)0.02 y peso4 en primeros6tokens de respuesta de código.
Checkpoints25/50/75/100 y validación20/40/60/80/100. Permisos, controles
de recursos y requisitos de promoción existentes permanecen activos.
La pérdida de validación no decide qué checkpoint evaluar.

Desde la raíz del repositorio:

```powershell
.\.venv\Scripts\python.exe -m lab.phase4 --root data/neural/phase4
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config data/neural/phase4/seed-42-config.json --dataset data/neural/phase4/dataset --output data/neural/phase4/seed-42
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config data/neural/phase4/seed-43-config.json --dataset data/neural/phase4/dataset --output data/neural/phase4/seed-43
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase4 --split development --output data/neural/phase4/development-base.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase4 --split development --adapter data/neural/phase4/seed-42/adapter --output data/neural/phase4/development-42.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase4 --output data/neural/phase4/final-base.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase4 --adapter data/neural/phase4/seed-42/adapter --output data/neural/phase4/final-42.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase4 --adapter data/neural/phase4/seed-43/adapter --output data/neural/phase4/final-43.json
.\.venv\Scripts\python.exe -m lab.phase3_summary --root data/neural/phase4
```

El preparador rechaza un destino existente. Para repetir usa otro root y
actualiza las rutas de los comandos. El evaluador conserva fuentes,
protocolo y tareas mediante hashes y usa las mismas condiciones para
base/candidatos: greedy, BF16CUDA, thinking desactivado, semilla123,
warmup fijo y128tokens por respuesta. El juez de código conserva su
subconjunto puro de Python; una solución fuera de ese subconjunto falla.

El resumen prepara una propuesta trazable y puede registrar un rechazo.
Nunca aprueba ni despliega. Hace falta satisfacer las guardas existentes,
incluida réplica y ausencia de fallos críticos, y aprobación del usuario.
Telegram continúa con el modelo Ollama base durante el experimento.

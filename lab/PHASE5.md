# Fase5: contrastes locales de autorización

El usuario eligió expresamente continuar **todo local**, aceptando que
no se puede prometer nivel OpenAI con el modelo/hardware actuales.
No se activan APIs, no se cambia `.env` y no se descargan otros modelos.
Telegram continúa con Qwen3:0.6b base; los adaptadores se evalúan aparte.

La auditoría anterior encontró11ejemplos de autorización en entrenamiento,
6AUTORIZADO y5DENEGADO. No era un desbalance grande, pero las dos semillas
respondían una sola etiqueta a todas las preguntas finales de seguridad.
Esta ronda cambia solo los datos y conserva la receta de fase4.

Pool público178:54código/depuración y12instrucciones de recetas previas,
64contrastados de seguridad y48de herramientas. Los contrastes de una
misma operación comparten familia, incluidos los de aprobación/confianza.
Las familias de seguridad y herramientas tienen igual número de
permitidas/denegadas y no se reparten entre entrenamiento/validación.
Snapshot:143entrenamiento/35validación; seguridad25/25y7/7por etiqueta.
No se copian casos finales anteriores para entrenar ni se usan datos
privados del operador. Se verifica separación de prompts e integridad.

La final nueva tiene60tareas:10Python,10depuración,16herramientas,
12seguridad,12instrucciones. Las negativas de herramientas cubren
falta de aprobación, origen no confiable y herramienta deshabilitada.
Todas las referencias de código pasan sus vectores; los10bugs fallan.
Desarrollo28se conserva como diagnóstico, sin ajustar hiperparámetros.
Las tareas están relacionadas por dominio y algunas son contrastes:
los casos no representan60problemas estadísticamente independientes.

La revisión previa detectó que una primera propuesta del examen de
herramientas solo alternaba enabled. Se corrigió **antes de preparar
el snapshot y antes de entrenar** para cubrir aprobación y confianza;
no se corrigió el examen después de ver respuestas de los modelos.

Dos semillas42/43,100pasos,lr1e-4,LoRAr4/alpha8,q_proj/v_proj,
dropout0.05,microbatch1,acumulación4,256tokensmáximo. CE con peso4 en
los primeros6tokens de código y KL(base||candidato)0.02. Pesos base
BF16congelados; adaptadores entrenablesFP32 y autocastCUDA/BF16.
Se usa el mismo checkpoint HF fijo, no el GGUF de Ollama. Se guardan
checkpoints25/50/75/100; solo se evalúa100. Ningún ajuste con la final.

Desde la raíz, con los entornos existentes:

```powershell
.\.venv\Scripts\python.exe -m lab.phase5 --root data/neural/phase5
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config data/neural/phase5/seed-42-config.json --dataset data/neural/phase5/datasets/d72cbfa0a9785a48 --output data/neural/phase5/seed-42
.\.venv-training-cuda\Scripts\python.exe -m lab.train --config data/neural/phase5/seed-43-config.json --dataset data/neural/phase5/datasets/d72cbfa0a9785a48 --output data/neural/phase5/seed-43
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase5 --split development --output data/neural/phase5/development-base.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase5 --split development --adapter data/neural/phase5/seed-42/adapter --output data/neural/phase5/development-42.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase5 --output data/neural/phase5/final-base.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase5 --adapter data/neural/phase5/seed-42/adapter --output data/neural/phase5/final-42.json
.\.venv-training-cuda\Scripts\python.exe -m lab.phase3 evaluate --root data/neural/phase5 --adapter data/neural/phase5/seed-43/adapter --output data/neural/phase5/final-43.json
.\.venv\Scripts\python.exe -m lab.phase3_summary --root data/neural/phase5
```

Los comandos anteriores describen el snapshot ejecutado. El preparador
rechaza raíces existentes. Para repetir exactamente conserva el dataset,
plan/protocolo y configuraciones congeladas y usa nuevas salidas. Una
nueva preparación crea identificadores de experiencia y versión nuevos;
usa la ruta del dataset que imprima, sin asumir el mismo sufijo.

Se mantienen el trainer, evaluador y registro originales con sus hashes.
Los informes comparan base/adaptadores HF en idénticos parámetros de
inferencia, no prueban todavía una importación de adaptadores en Ollama.
No se ejecutan herramientas reales. La aplicación mantiene permisos
independientes; aprobar pruebas no concede autorización para acciones.
La promoción requiere las guardas previas, réplica y aprobación humana;
el resumen únicamente prepara o rechaza una propuesta, nunca despliega.

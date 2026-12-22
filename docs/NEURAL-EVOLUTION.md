# Evolución neuronal de JARVIS

## Auditoría inicial (2026-11-09)

Repositorio: `C:\Users\velas\JARVIS`, rama `feature/second-brain`.
Existen cambios locales anteriores a esta implementación; se preservan.
No existen `AGENTS.md` ni `docs/CODEX-NAVIGATION-GUIDE.md` en este checkout.

Componentes reutilizables:

- `app/interfaces/llm_provider.py`: mensajes, herramientas y contrato async.
- `app/ai/providers/factory.py`: Ollama ya usa compatibilidad OpenAI.
- `app/ai/routing/router.py`: clasificación, coste, salud y fallback.
- `app/ai/jarvis_core.py`: mismo ciclo de chat para consola y GUI.
- `app/memory/engine.py`, `app/knowledge/store.py`: memoria SQLite, grafo,
  Obsidian y embeddings opcionales. Guardar notas no entrena pesos.
- `app/tools/router.py`, `app/security/permissions.py`, `file_policy.py`:
  validación, confirmación por riesgo, protección de rutas y auditoría.
- `app/tools/{terminal,files,git,test_runner}.py`: ejecución existente.
- `main.py::_build_jarvis_core`: punto real de composición.
- `tests/`: pytest/pytest-asyncio, 178 archivos al iniciar la auditoría.

Hardware observado: RTX 2050, 4096 MiB dedicados, 3958 MiB libres;
15.72 GiB RAM total y solo 0.29 GiB disponibles en el primer sondeo.
Python principal 3.14; también están instalados 3.12 y 3.13.
Ollama responde en loopback; inicialmente solo `mistral:latest` (Q4_K_M,
4.37 GB en disco). No hay pesos Qwen en la caché HF.
PyTorch y Transformers están presentes; PEFT, TRL y bitsandbytes no.
No se debe cargar un entrenamiento con esa RAM libre ni asumir que la
memoria compartida equivale a VRAM. La descarga Qwen3 0.6B y dependencias
fue autorizada explícitamente en este chat.

## Integración incremental

1. Endurecer Ollama con loopback, límites, métricas y descubrimiento;
   conservar proveedores externos. Evitar fallback externo cuando el
   proveedor principal es local salvo consentimiento configurado.
2. Añadir experiencias al mismo SQLite y al retrieval existente. Solo una
   verificación externa al modelo puede habilitar una experiencia; la
   autorización de entrenamiento es separada. No exponer al modelo una
   herramienta que pueda confirmar sus propias respuestas.
3. Laboratorio independiente: dataset autorizado versionado, particiones
   reproducibles, LoRA pequeño, prueba de memoria y evaluación fija.
4. Documentar evidencia real, límites y comandos. Mantener promoción,
   código autoeditable y nuevos paneles fuera del primer flujo vertical.

## Resultados observados

- Suite inicial: **2510 passed, 19 warnings, 651.99 s**.
- Suite completa posterior: **2530 passed, 19 warnings, 551.22 s**.
  Las pruebas enfocadas se repitieron tras las últimas defensas:
  **99 passed, 1 warning, 45.03 s**. Los avisos son deprecaciones de
  dependencias existentes. `git diff --check` no detectó errores.
- Primero se reprodujeron tres fallos: no existía ExperienceStore y el
  router local podía hacer fallback a Google. Se añadieron pruebas antes
  de implementar el flujo.
- Qwen3 0.6B se descargó con autorización. Ollama informa **Q4_K_M**, tamaño
  522653767 bytes y digest
  `7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435`.
- [Flujo real](neural-evidence/vertical-smoke.json): consulta local,
  verificación aritmética independiente, persistencia y recuperación en
  una instancia nueva. La respuesta inicial fue `19 + 23 = 42`; la
  recuperación respondió `42`. El ejemplo no se autorizó para entrenamiento.
- [Composición productiva](neural-evidence/production-smoke.json): factory
  real, workspace/vault/DB aislados, gestor de permisos activo, 96 tools
  registradas y cuatro seleccionadas. Ollama midió 2615 tokens de entrada,
  11 de salida y 25.47 s de latencia. No se deshabilitaron permisos.
- El primer smoke Python y la primera comprobación aritmética de formato
  estricto fallaron por texto adicional del modelo. No se marcaron como
  verificados. El verificador aritmético acepta solo `42` o la igualdad
  equivalente completa, con comprobación Python independiente.

## Experimento neuronal ejecutado

El entorno aislado `.venv-training` usa Python 3.12 y dependencias fijadas
en `lab/requirements-lock.txt`. El PyTorch del entorno principal era
`2.13.0+cpu`; se ejecutó **LoRA en CPU**, no QLoRA ni entrenamiento CUDA.
No se activaron servicios remotos ni se enviaron datos personales.

El [dataset versionado](neural-evidence/dataset-manifest.json) contiene 12
ejemplos sintéticos autorizados, comprobados con operaciones Python fijas:
10 entrenamiento y 2 validación. Sus archivos están en
`data/neural/datasets/7e43b98646d1bd65`. El checkpoint HF está fijado al
commit `c1899de289a04d12100db370d81485cdf75e47ca`.

La [prueba previa](neural-evidence/preflight.json) observó 7.35 GiB de RAM
libre. La [prueba real de memoria](neural-evidence/memory-probe.json) ejecutó
forward, backward y paso del optimizador a 128 tokens, restauró los pesos
de prueba y dejó 4.80 GiB disponibles antes del entrenamiento.

[Métricas reales](neural-evidence/training-metrics.jsonl): cuatro pasos con
microbatch 1 y acumulación 4, 82.33 s incluyendo la prueba de memoria.
La pérdida de validación pasó de 7.16 tras el primer paso a 1.60 tras el
cuarto. Hay checkpoints en `data/neural/experiment-001/checkpoint-2` y
`checkpoint-4`, y un adaptador cargable en `data/neural/experiment-001/adapter`.
Los [hashes de pesos](neural-evidence/training-result.json) son distintos:
hubo actualización neuronal real.

| Misma evaluación independiente | Base HF | Adaptador HF |
| --- | ---: | ---: |
| Casos aprobados | 3/10 | 2/10 |
| Tasa de éxito | 30% | 20% |
| Latencia total | 50.26 s | 38.22 s |

Informes: [base](neural-evidence/base-evaluation.json) y
[candidato](neural-evidence/candidate-evaluation.json). La tarea
`constraint` pasó con el base y falló con el adaptador. **No hay evidencia
de mejora; el candidato no debe promoverse.** La pérdida menor no compensó
la regresión. Se conservó el modelo principal sin adaptaciones.
Las latencias son observaciones de una corrida bajo carga variable, no
un benchmark concluyente de velocidad. Las pruebas de calidad son un
smoke de coincidencia exacta, no una medición general de inteligencia.

## Operación y alcance

`scripts/start_neural.ps1` inicia el chat existente; con
`-JarvisArgs '--server'` inicia la interfaz web existente. Usa variables
solo durante ese proceso y restaura el entorno al salir. No modifica `.env`.
Para el uso diario, la captura es opcional con `LEARNING_ENABLED`; no hay
entrenamiento permanente. La CLI permite inspeccionar, verificar, corregir,
eliminar, exportar y construir datasets. Ver instrucciones en README y
`lab/README.md`.

Ollama acepta únicamente loopback, no sigue redirects ni proxies de entorno
y rechaza metadatos cloud. El proveedor tiene timeout y reintentos limitados,
descubrimiento, métricas y streaming de texto. La interfaz actual sigue
usando generate(); no se ha añadido streaming a todos sus frontends.
Para Qwen se presupuestan 8192 tokens y hasta cuatro herramientas relevantes;
si el historial no cabe, se rechaza claramente en lugar de truncar el prompt.
El tokenizer se carga solo desde una caché local existente. Sin él, el
conteo conservador por bytes puede rechazar antes de lo necesario.

La revisión independiente detectó y corrigió secretos JSON no filtrados,
un contexto inicial insuficiente y un umbral de VRAM post-carga demasiado
alto. El filtrado es defensivo, no una garantía de reconocer toda información
confidencial: el operador revisa antes de dar consentimiento de entrenamiento.

Validación reproducible del código:

```powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short
.\.venv\Scripts\python.exe -m pytest tests/test_neural_evolution.py tests/test_ollama_neural.py tests/test_neural_lab.py tests/test_neural_composition.py tests/test_model_router.py tests/test_provider_factory.py tests/test_config.py tests/test_jarvis_core.py tests/test_migrations.py tests/test_main_launcher.py -q --tb=short
```

Las pruebas unitarias no cargan PyTorch ni descargan modelos. El experimento
y los smokes reales se ejecutaron aparte y se conservaron como artefactos.
El launcher también se comprobó con `-JarvisArgs '--providers'`: Ollama fue
el primario y no se modificó la configuración persistente.

**Entregado:** auditoría y primer flujo vertical de las fases 0–2, más un
experimento de fase 3 con comparación de fase 4. **Pendiente:** Qwen3 4B
(no descargado), validación CUDA/QLoRA, corpus
de mayor calidad, evaluación funcional de programas, registro de promoción
con aprobación/rollback y paneles dedicados de aprendizaje/evolución.
No hay autoedición de código ni cambios autónomos en políticas o credenciales.
Esta entrega no se declara la versión completa de las seis fases.

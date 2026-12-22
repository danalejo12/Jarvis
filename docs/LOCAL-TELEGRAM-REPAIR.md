# Telegram con IA y voz locales

Verificación: 11 de noviembre de 2026 (America/Bogota).

El servicio usa `mistral:latest` ya instalado en Ollama, tanto para chat como
para tareas. Telegram permite únicamente el usuario configurado. La voz se
genera con Windows SAPI Helena y se convierte a MP3 localmente con PyAV.
La nota de voz de prueba fue aceptada por Telegram (mensaje 1286).
La comprobación final generó una respuesta con Mistral en el servidor real,
la convirtió mediante el endpoint local de voz y la entregó a Telegram como
nota de voz (mensaje 1287, MP3 de 38829 bytes). El recorrido completo tardó
12,18 segundos. Evidencia sintética: `data/local-runtime-verification.json`.

Se retiraron los campos de OpenAI y las claves de IA remota del `.env` activo.
El supervisor también vacía las claves remotas heredadas; Ollama arranca con
cloud desactivado. El panel y el router solo exponen Ollama. La edición de
imágenes remota también está bloqueada en modo local.

El supervisor `scripts/run_local_services.py` quedó registrado en el inicio
de Windows. Arranca Ollama si falta, reinicia JARVIS cuando termina su proceso
y evita duplicar el bot. Telegram reintenta su conexión después de fallos de
inicio. El reinicio y la recuperación de Telegram se comprobaron en ejecución.
El supervisor permite que Ollama descubra la RTX 2050 aunque el proceso padre
herede `CUDA_VISIBLE_DEVICES=-1`; no modifica las variables globales del usuario.

Los modelos permanecen cargados durante 15 minutos. Se limita el contexto y
se conservan la pregunta actual, las reglas y la secuencia de herramientas.
Las memorias son extractos identificados como datos de referencia, no nuevas
instrucciones. La pregunta actual aparece al final.
Los límites opcionales se miden en bytes UTF-8: RAG 1400, experiencias 1000,
memoria personal 1400. La regresión con el sistema real y las tres memorias,
incluyendo texto multilingüe, ya no desborda el contexto conservador de Mistral.

## Comprobaciones y límites

- API: `status=idle`, modelo Mistral, único proveedor `ollama`,
  `telegram=running`, imágenes remotas desactivadas.
- Endpoint local de voz: HTTP 200, MP3 válido de 3,24 segundos.
- Pruebas sintéticas en ejecución: saludo correcto y 2+2=4; en una conversación
  Mistral respondió incorrectamente 3×5=6. En consulta aislada respondió 15.
  La reparación de conexión no garantiza precisión del modelo en cada tarea.
- Qwen3 0.6B presentó repeticiones y errores incluso sin memoria; no quedó
  seleccionado para producción. Su muestreo opcional se ajustó a las
  recomendaciones oficiales de Qwen.

Logs: `logs/local-services.log`, `logs/telegram-local.stderr.log` y
`logs/ollama-local.stderr.log`. Los logs anteriores al reinicio conservan los
errores históricos de Edge TTS; el servicio actual usa SAPI local.

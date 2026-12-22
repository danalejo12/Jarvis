# Telegram cowork: verificación y límites

Fecha: 2026-09-30. Cambios locales, sin commit ni publicación externa.

Este registro corresponde a la primera entrega. La integración posterior,
incluida edición de fotografías y conversación compartida, está documentada
en [INTEGRATED-VERIFICATION.md](INTEGRATED-VERIFICATION.md).

## Verificaciones realizadas

- 153 pruebas de regresión aprobadas: permisos remotos, cola, cancelación del turno, progreso, voz, fotos, archivos, búsquedas, extracción HTML, ejecución Python, previews, controlador y agente de programación.
- Caso integrado con PermissionManager y ToolRouter reales: un script escribe `42` solo después de Confirmar; Cancelar impide crear el archivo. También se comprueba que HIGH siempre requiere permiso aunque se desactive la confirmación de riesgo medio.
- Prueba real de síntesis: Edge TTS produjo 28 656 bytes de MP3. No se envió un audio de prueba al chat del usuario.
- Prueba real de investigación: tres fuentes públicas de DANE se recuperaron y leyeron. La lectura HTTPS se repitió con verificación de certificados activada. Wikipedia y Britannica devolvieron HTTP 403: se conservaron sus resúmenes del buscador, sin afirmar lectura completa.
- Python ejecutó matplotlib y guardó `ventas.png`; HTML se sirvió localmente y Edge produjo `_captura.png`, inspeccionada visualmente. El servidor temporal de esta prueba se cerró al terminar.
- Servicios reiniciados: servidor en `127.0.0.1:8642`, `/api/health` respondió `ok: true`; Telegram registró inicio de polling. `getMe` confirmó `Jarvis_Danalejo_bot` sin imprimir credenciales.
- La carga de Whisper es diferida y se realiza en un hilo. Las pruebas verifican reutilización del modelo, ausencia de bloqueo del bucle y reintento tras una inicialización fallida.

## Límites explícitos

- El clic desde el teléfono y la recepción de audio/archivos no se probaron manualmente en la cuenta del usuario. Los botones anteriores al reinicio ya no son válidos; se necesita una solicitud nueva.
- Los scripts usan permisos del usuario de Windows, no un sandbox. HIGH exige aprobación. Se eliminan variables de credenciales heredadas y se restringe el envío automático de archivos a carpetas de trabajo; esto no equivale a aislamiento del dispositivo.
- Los servidores estáticos son locales. No se publican en internet, y localhost no sirve para abrirlos desde otro dispositivo. En Telegram se entregan capturas y archivos. Los comandos de aplicaciones deben configurar su propio enlace a loopback.
- Cancelar no revierte acciones completadas y no elimina las tareas en cola. No garantiza detener trabajo de red ya iniciado en un hilo.
- Algunas páginas bloquean el acceso o requieren JavaScript. El resumen de un buscador no es evidencia verificada por sí solo.
- La primera nota de voz puede tardar mientras carga/descarga Whisper. La voz de respuesta usa un servicio en internet; si falla, el texto ya enviado sigue disponible.
- No se implementó edición de fotografías en esta entrega.

## Autoevaluación

Resumen: 4,0/5; entrega verificable con comprobación manual de Telegram pendiente.

| Eje | Nota | Evidencia y mejora concreta |
| --- | --- | --- |
| Exactitud | 4/5 | Ejecución, audio y fuentes comprobados realmente; completar la comprobación manual de los callbacks en Telegram. |
| Completitud | 4/5 | Confirmación, voz, cowork, web y código cubiertos; probar recepción de archivos y audio desde el teléfono. |
| Claridad | 4/5 | README distingue permisos, datos enviados para síntesis y localhost; simplificar la documentación extensa para usuarios nuevos. |
| Accionabilidad | 4/5 | Servicios activos, comandos y prompt de prueba disponibles; el usuario debe iniciar un turno nuevo para probar su autorización. |
| Concisión | 4/5 | Entrega resumida y detalles separados aquí; las advertencias de seguridad añaden longitud necesaria. |

Problemas críticos de la evaluación: ninguno. Mejoras prioritarias: probar el clic real y la entrega de medios en Telegram; luego evaluar búsquedas con distintas páginas y preguntas. Autocomprobación: la valoración depende de que el usuario confirme el resultado desde su teléfono; no se presenta como validación total. Veredicto: entregar indicando esos límites.

## Repetir las comprobaciones

```powershell
.venv\Scripts\python -m pytest tests/test_file_stt.py tests/test_telegram_cowork.py tests/test_cov_telegram.py tests/test_code_runner.py tests/test_web_search.py tests/test_web_research.py tests/test_web_fetch.py tests/test_cov_web_extra.py tests/test_main_launcher.py tests/test_application_controller.py tests/test_permissions.py tests/test_agent_phase2.py -q
.venv\Scripts\python -m scripts.smoke_cowork
.venv\Scripts\python -m scripts.smoke_cowork --telegram-only
```

Para una prueba manual en Telegram: `/voz on`, luego «Crea y ejecuta un gráfico de ventas con enero 10, febrero 14 y marzo 20. Envíame el PNG y resume el resultado por voz». Aprobar solo tras revisar el código mostrado. Pedir después una página HTML y su captura. El preview creado por el bot sigue activo hasta `detener_preview`, el cierre del proceso o el reinicio.

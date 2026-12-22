# Verificación de manos y cerebro

Fecha: 2026-10-01. Equipo: Windows, entorno `.venv` del proyecto.

La implementación produce archivos reales y conecta la memoria del vault al
chat. Las cuentas externas aún necesitan vinculación; no se enviaron correos,
mensajes de WhatsApp ni solicitudes pagadas de imágenes durante esta entrega.

## Evidencia ejecutada

| Comprobación | Resultado | Alcance |
|---|---|---|
| `.venv\Scripts\python.exe -m pytest -q` | 2.499 aprobadas, 19 advertencias, 483,32 s | Suite completa del espacio de trabajo, incluidas modificaciones previas y concurrentes. Las advertencias son deprecaciones de dependencias y modelos de evidencia. |
| Pruebas posteriores del cerebro e integración local | 16 aprobadas | Incluyen detección de vault no registrado en Obsidian; no requieren abrir la aplicación. |
| `node --test whatsapp/operations.test.js whatsapp/bridge.test.js` | 9 aprobadas | HTTP local real y operaciones con socket Baileys simulado; sin teléfono vinculado. |
| `npm audit --omit=dev --json`, en `whatsapp/` | 0 vulnerabilidades conocidas | Dependencias instaladas con Baileys 6.7.24; no demuestra ausencia de vulnerabilidades desconocidas. |
| Comprobaciones de sintaxis Python y JavaScript | Aprobadas | Módulos afectados, puente y JavaScript del navegador. |
| `git diff --check` | Aprobado | Avisos de conversión LF/CRLF de Git; sin errores de espacios. |
| `scripts/smoke_hands.py` | 6 comprobaciones aprobadas, 0 llamadas externas | Archivos reales y proveedor de lenguaje de prueba local. |
| Arranque del core real y servidor HTTP local temporal | Aprobado | `/api/health`, `/api/capabilities` y página del dashboard responden; las 10 herramientas comprobadas están registradas. Sin ejecutar chat, voz, Telegram, automatizaciones ni operaciones de proveedores externos; servidor cerrado al finalizar. |

La prueba de archivos dejó muestras en
`data/hands-smoke/68beaaa742ac/` y su registro en `resultado.json`:

- Creación, lectura, actualización y eliminación de un archivo de prueba.
- Word creado y editado, manteniendo el original.
- Excel creado y editado con valores numéricos.
- PDF válido generado.
- PNG ajustado y receta JSON; original conservado. Es una imagen geométrica
  de prueba, no una evaluación estética de fotografía profesional.
- Memoria leída desde el vault, actualizada entre conversaciones y entregada
  al proveedor de prueba; fuentes registradas en el panel del cerebro.

Las pruebas de Gmail, Outlook y edición generativa usan respuestas simuladas.
Comprueban contratos, validación, permisos y fallos; no certifican una sesión
OAuth real, entrega de mensajes, acceso a un modelo ni calidad de sus imágenes.

## Preparado en el vault real

Se crearon dos notas nuevas con información proporcionada por el usuario:
`Usuario/Cuentas de correo para JARVIS.md` y
`Preferencias/Objetivo de JARVIS.md`. Las notas existentes se conservaron.
El panel está en `JARVIS_VAULT/Sistema/Cerebro/Inicio.md`.

El cerebro vuelve a leer las notas personales en cada turno y consulta el
recuperador híbrido. Su actividad muestra fuentes y resultados de herramientas;
no expone razonamiento privado ni considera una fuente como autorización.

## Lo que falta comprobar con el titular

1. Gmail: crear el cliente OAuth propio y autorizar la cuenta indicada. No hay
   JSON de cliente ni token en la configuración inspeccionada.
2. Hotmail: registrar el cliente público de Microsoft, configurar su ID y
   completar el código de dispositivo. No hay cliente configurado.
3. WhatsApp: iniciar la vinculación y escanear el QR desde el teléfono. La
   instalación del puente está verificada; la conexión al teléfono no lo está.
4. Obsidian: abrir `C:\Users\velas\JARVIS\JARVIS_VAULT` como vault. Obsidian
   está instalado, pero no tenía registrada esa carpeta al inspeccionarlo.
5. Fotografía: tras autorizar una llamada de IA, probar una foto real y revisar
   el resultado. No hay medición que permita afirmar calidad profesional ni
   superioridad general frente a otros asistentes.

Los pasos detallados y los límites de formatos están en
[la guía de configuración](HANDS-AND-BRAIN-SETUP.md).

## Autoevaluación de la entrega

Se aplicó `agent-self-evaluation` junto con la revisión de seguridad.

| Eje | Nota | Evidencia y mejora |
|---|---|---|
| Exactitud | 4/5 | Pruebas y muestras verificadas; los proveedores externos siguen sin prueba real. Mejorar con una operación autorizada por cuenta. |
| Completitud | 3/5 | Archivos, documentos, correo, WhatsApp, fotos y memoria tienen herramientas; las cuentas y el vault requieren pasos del titular, Outlook no admite adjuntos y la calidad fotográfica aún no está evaluada. Completar la vinculación y una prueba real antes de afirmar que todo está operativo. |
| Claridad | 4/5 | Panel distingue preparación de conexión y la guía explica límites; la configuración OAuth exige pasos técnicos. Mejorar con una sesión guiada de configuración. |
| Uso inmediato | 3/5 | Los archivos y la memoria pueden usarse localmente; correo y WhatsApp necesitan autenticación, y Obsidian debe registrar el vault. Completar los pasos anteriores para disponer del flujo completo. |
| Concisión | 4/5 | La respuesta de entrega es breve y la evidencia queda aquí; la guía tiene detalle técnico para dos proveedores. Mejorar mostrando al usuario solo el paso de configuración que corresponda. |

Promedio: **3,6/5**. No hay ejes de 2 o menos. Entrega local comprobada con
vinculación externa pendiente. La mejora de mayor impacto es completar las
autenticaciones y verificar tareas reales; después evaluar una foto real y
tareas comparables con otros asistentes. El usuario puede discrepar del nivel
de completitud porque su objetivo incluye cuentas plenamente operativas, algo
que todavía no se ha demostrado.

# Dashboard: interfaz y experiencia de usuario

Entrega del 1 de octubre de 2026. Se mejoró el dashboard del navegador,
la superficie que el usuario indicó que utiliza principalmente.

## Cambios visibles

- Conversación central con más espacio y una bienvenida con cuatro tareas
  sugeridas. Elegir una sugerencia prepara un mensaje; no lo envía.
- Navegación lateral y panel con pestañas de conexiones, actividad y sistema.
  En móvil, el panel se abre como un diálogo con cierre, foco y teclado.
- Tarjetas de herramientas que distinguen preparación, sesión guardada y
  acceso sin verificar. Una configuración presente no se presenta como cuenta
  conectada. Acceso al cerebro o instrucciones para abrir el vault.
- Texto en varias líneas, Enter para enviar y Shift + Enter para una línea
  nueva. El envío conserva el borrador hasta recibir el mensaje del servidor;
  una desconexión muestra una banda y no tapa todo el chat.
- Archivos seleccionados o arrastrados quedan en una bandeja con nombre,
  tamaño, vista previa local de imágenes y botón para quitar. Solo se envían
  al pulsar Enviar. No se borran el archivo ni el texto ante un fallo del envío.
- Respuestas con títulos, listas, tablas, enlaces y bloques de código, con
  controles de copia. El formato se construye con nodos DOM, sin ejecutar HTML
  recibido. Los enlaces activos admiten únicamente HTTP y HTTPS.
- Botón para detener una conversación activa. La cancelación solicita parar
  el procesamiento; no deshace archivos ni acciones ya ejecutadas, ni garantiza
  cancelar una operación externa que un proveedor ya hubiera aceptado.
- Nueva conversación con confirmación. El borrador se limpia tras recibir
  el historial vacío del servidor. Las notas y archivos se conservan.
- Confirmaciones con descripción y detalles, parámetros desplegables, foco
  inicial en Cancelar, cierre por Escape y contención del foco. Al desconectar
  el navegador se deniega una autorización pendiente, para evitar un turno
  atrapado detrás de un diálogo invisible.
- Voz de respuestas desactivada por defecto, respetando una selección previa.
  Grabación con un clic para iniciar y otro para terminar; la transcripción
  queda en el editor para revisarla antes de enviarla.
- Cinco temas, estados de foco, etiqueta del editor, enlace para saltar al
  mensaje, avisos accesibles y respeto a la preferencia de movimiento reducido.

Las rutas de adjuntos y las instrucciones internas siguen llegando al core,
pero la vista del usuario y su historial muestran el nombre del archivo.
No se cambió el modelo ni se ampliaron permisos de las cuentas externas.

## Verificación ejecutada

Comando de regresión:

```powershell
.venv\Scripts\python.exe -m pytest tests/test_server_app.py tests/test_server_hub.py tests/test_channel_integration.py tests/test_application_controller.py -q
```

Resultado: **100 pruebas aprobadas**. Incluyen cancelación por WebSocket y
recuperación del chat, denegación de una confirmación tras desconexión y
presentación de adjuntos sin alterar el texto que recibe el core.
`node --check` aprobó `app.js` y `chat-format.js`; `git diff --check` no encontró
errores de espacios. Los avisos LF/CRLF corresponden a Git en Windows.

Se usó el navegador integrado para verificar la interfaz en **1366 × 860**,
**390 × 844** y **320 × 568**, sin desbordamiento horizontal del documento.
La prueba local cubrió:

1. Elegir una sugerencia, escribir en varias líneas, enviar y recibir formato.
2. Mantener HTML de prueba como texto y bloquear un enlace `javascript:`.
3. Mostrar confirmación, cancelar por Escape, detener una tarea y recuperar
   el estado Disponible.
4. Seleccionar una imagen sintética local, revisar la bandeja, quitarla y
   enviarla; recibir la respuesta y limpiar el adjunto aceptado.
5. Abrir el panel móvil, cambiar pestañas con flechas y cerrarlo por Escape
   devolviendo el foco al botón de apertura.
6. Iniciar otra conversación con confirmación del servidor.

Capturas locales de la vista de prueba:
`data/ui-preview/desktop.jpg` y `data/ui-preview/mobile.jpg`.
El navegador no registró errores de JavaScript al completar estas pruebas.

La vista usa el servidor y controlador reales con un core de prueba claramente
identificado como **Vista de prueba · Sin llamadas externas**. No ejecuta un
modelo, accede a buzones, conecta WhatsApp, inicia automatizaciones ni usa
micrófono o cámara. La captura de imagen usa una muestra geométrica de prueba.

No se verificaron audio real ni permisos del navegador para el micrófono.
El control de copia mostró su confirmación, pero no se certificó el contenido
del portapapeles nativo de Windows. El formato admite un subconjunto de
Markdown, sin HTML, imágenes remotas, listas anidadas complejas ni resaltado de
sintaxis. La revisión de accesibilidad no equivale a una certificación WCAG.

## Cargar la actualización

Reinicia JARVIS para cargar los cambios del servidor y después recarga el
dashboard con **Ctrl + F5**. Los archivos estáticos llevan una nueva versión
en sus URLs. Los pasos de autenticación de Gmail, Outlook y WhatsApp siguen
siendo los descritos en [la guía de manos y cerebro](HANDS-AND-BRAIN-SETUP.md).

La fixture puede reproducirse sin servicios externos:

```powershell
.venv\Scripts\python.exe tests/fixtures/dashboard_preview.py
```

Abre `http://127.0.0.1:8766`. Es un entorno de prueba; no sustituye al chat
operativo de JARVIS. Finalízalo con Ctrl + C después de revisarlo.

## Autoevaluación

| Eje | Nota | Evidencia y mejora |
|---|---|---|
| Exactitud | 4/5 | 100 pruebas y revisión visual; audio y portapapeles nativo requieren comprobación en la sesión del usuario. |
| Completitud | 4/5 | Se cubrieron chat, adjuntos, estados y navegación del dashboard; faltó una sesión con lectores de pantalla y permisos reales de micrófono. |
| Claridad | 4/5 | Los controles y las conexiones tienen estados explícitos; la autorización inicial del correo aún requiere pasos técnicos de los proveedores. |
| Uso inmediato | 4/5 | Cambios listos en el proyecto; un servidor ya iniciado necesita reinicio y recarga del navegador. |
| Concisión | 4/5 | La conversación es la vista principal y los datos técnicos quedan en Sistema; las conexiones requieren desplazarse en pantallas pequeñas. |

Promedio: **4/5**. Mejora siguiente: comprobar micrófono, copia y lector de
pantalla en el navegador habitual. El usuario puede valorar el diseño y el
flujo con las capturas; las pruebas no sustituyen su uso cotidiano.

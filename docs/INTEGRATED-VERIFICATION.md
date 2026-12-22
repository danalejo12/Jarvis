# JARVIS integrado: entrega y verificación

Fecha: 2026-09-30. Sin commit, publicación externa ni cambio de credenciales.

## Resultado

- Un solo servicio `main.py --server` inicia el navegador y Telegram. `run_telegram.py` y `main.py --telegram` conducen a esa misma instancia; no crean un segundo contexto de conversación ni un segundo polling.
- Ambos canales comparten JarvisCore, controller, conversación activa, herramientas, memoria y modelo Whisper. Los turnos se serializan; no se puede reiniciar el chat mientras se ejecuta un turno. Cancelar libera el controller.
- Los permisos se enrutan al origen del turno usando ContextVar. Un turno Telegram no se autoriza desde el navegador, y un canal desconocido se deniega. Las futuras aprobaciones se limpian al detener Telegram.
- Los mensajes de Telegram aparecen en el navegador. Al reconectarse, este recupera el historial activo de la sesión. Reiniciar la conversación limpia también esa vista.
- Adjuntos de hasta 20 MB desde Telegram y navegador (botón 📎), con nombres únicos dentro del workspace y validación de extensión/tamaño. Los nombres enviados no determinan rutas locales. Leer un archivo no autoriza ejecutar sus instrucciones.
- Edición local de imágenes: tamaño, giro, recorte, brillo y contraste; original intacto y PNG nuevo. Edición generativa opcional con OpenAI, aprobación HIGH, aviso de transferencia y posibles cargos. Implementación basada en la [API oficial de imágenes](https://developers.openai.com/api/docs/guides/image-generation).
- Protección de origen en WebSocket y subida web. Los registros HTTP omiten las consultas, para no incluir prompts ni textos de voz en URLs registradas.
- Cancelación y timeout detienen procesos propios y sus descendientes. Cancelar el arranque de un preview detiene ese proceso; cerrar el core detiene sus previews.

## Evidencia

- **262 pruebas aprobadas** en la suite de integración, permisos, código, imágenes, voz, documentos y web.
- **207 pruebas aprobadas** adicionales para catálogo de herramientas, documentos e interfaces de escritorio. Total: **469** en ambas suites, no la totalidad de pruebas del repositorio.
- Caso de extremo a extremo sin API pagada: Telegram → controller real → JarvisCore y ConversationContext reales → historial en WebSocket real → turno del navegador que conserva el contexto anterior. Solo el proveedor LLM se sustituye por una respuesta determinista.
- Pruebas de edición local generan imágenes reales. El endpoint de IA se simula y se valida la imagen devuelta; no se invoca la API pagada.
- Pruebas de recepción web usan multipart HTTP real; prueban nombres con traversal y rechazo de ejecutables. Telegram se prueba con dobles de API sin enviar documentos al usuario.
- Prueba de procesos reales: timeout impide que un hijo escriba su archivo marcador.
- Compilación Python, `node --check` y `git diff --check` correctos.
- Servicio integrado iniciado realmente. `/api/capabilities` reportó `sharedConversation: true`, `telegram: running`, cámara habilitada y catálogo con `editar_imagen`, `ejecutar_codigo` y workflows. Esto confirma configuración/registro, no que cada integración externa tenga credenciales, cuota o disponibilidad.

## Límites

No existe garantía de funcionamiento perfecto. Internet, proveedores, cuotas, hardware y Windows pueden fallar.

La edición generativa requiere cuota y acceso al modelo configurado; no se hicieron cargos de prueba. Tampoco se comprobó físicamente la cámara ni se envió un archivo de prueba al teléfono. Gmail, WhatsApp y otros conectores necesitan sus configuraciones y autorizaciones propias.

El contexto activo es de la sesión: no se restaura automáticamente tras reiniciar el servidor. Las notas del vault, registros de negocio y auditorías permanecen persistidos. Los documentos y fotos adjuntos se conservan localmente; no hay una política automática de borrado.

El código no está aislado del sistema: corre con permisos del usuario y requiere aprobación. Cancelar no revierte acciones completadas. Los previews siguen siendo locales; Telegram recibe archivos y capturas. La protección de origen no sustituye autenticación de red: no se debe exponer este servidor a internet.

## Autoevaluación

Resumen: **4,0/5**. Entrega integrada y comprobable, con verificación manual de medios y servicios externos pendiente.

| Eje | Nota | Evidencia y mejora |
| --- | --- | --- |
| Exactitud | 4/5 | 469 pruebas y estado del servicio comprobados; falta validar recepción real en Telegram, no solo dobles. |
| Completitud | 4/5 | Integrados canales, permisos, voz, adjuntos y edición; hardware y cuota generativa dependen del entorno y no se verificaron. |
| Claridad | 4/5 | README y límites distinguen capacidades registradas de servicios disponibles; una guía de uso por tarea sería más accesible. |
| Accionabilidad | 4/5 | Servicio activo y prompt manual disponible; el navegador necesita recargarse para ver el botón nuevo. |
| Concisión | 4/5 | Resumen de entrega separado de este registro; la documentación técnica es extensa para un usuario final. |

Problemas críticos de la evaluación: ninguno. Mejoras prioritarias: probar un adjunto real desde el teléfono; verificar la edición con IA solo después de aprobar su costo y revisar el archivo; evaluar uso concurrente prolongado. Autocomprobación: el usuario puede contrastar el estado del servicio y las pruebas, pero debe verificar su dispositivo; no se presenta como garantía absoluta. Veredicto: entregar con estos límites.

## Prueba manual

1. Recargar el navegador.
2. En Telegram: «Recuerda para esta conversación que mi proyecto se llama Atlas».
3. En el navegador: «¿Cómo se llama el proyecto que mencioné por Telegram?».
4. Adjuntar una foto con «Redimensiona esta foto a 800 píxeles de ancho, conserva proporciones y original, y entrégame el PNG». Revisar y aprobar el permiso.
5. Pedir un gráfico de ventas y una página HTML con captura. Verificar el archivo y el audio recibidos; las URLs localhost se abren en el computador.

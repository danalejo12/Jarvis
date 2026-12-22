# Manos y cerebro de JARVIS

JARVIS puede ejecutar herramientas sobre archivos y documentos locales y
mantener su memoria visible en Obsidian. Las cuentas externas requieren
consentimiento del titular. Una dirección de correo no permite autenticarse.

## Ver el cerebro

El vault configurado en este equipo es `C:\Users\velas\JARVIS\JARVIS_VAULT`.
Abre esa carpeta como vault de Obsidian y ve a `Sistema/Cerebro/Inicio.md`.
En la inspección de este equipo la carpeta todavía no estaba registrada:
usa **Abrir carpeta como vault** una vez. La herramienta y el panel detectan
esa situación y muestran el paso pendiente; lanzar una URI por sí solo no
demuestra que Obsidian haya abierto el archivo.
También puedes decir «abre mi cerebro en Obsidian» o usar **Ver cerebro en
Obsidian** en el navegador.

El panel enlaza las notas reales y el registro diario de fuentes consultadas,
memoria personal cargada y herramientas ejecutadas. Los archivos de actividad
son registros de ejecución; no representan el razonamiento privado del modelo
ni una garantía de corrección de la respuesta. No se copian allí cuerpos de
correos, textos de conversaciones, parámetros privados ni tokens.

El chat principal consulta el recuperador híbrido y vuelve a cargar
`Usuario/` y `Preferencias/` en cada turno. Las modificaciones hechas desde
Obsidian se usan sin reiniciar el chat. La búsqueda semántica sigue siendo
opcional: sin embeddings se usan palabras clave y grafo, y el registro lo
indica. Las notas de actividad no se incluyen en la búsqueda del vault.

Prueba: «Recuerda en Preferencias que prefiero informes breves». Autoriza la
escritura. Inicia una conversación nueva y pregunta por esa preferencia.
Comprueba la nota y las fuentes en el registro diario de Obsidian.

## Gmail

1. En Google Cloud habilita Gmail API y Calendar API para una aplicación
   propia. Configura el consentimiento OAuth; si está en pruebas, añade tu
   cuenta como usuario de prueba.
2. Crea un **OAuth client ID / Desktop app** y descarga su JSON en la ruta
   configurada por `GOOGLE_OAUTH_CREDENTIALS_PATH` (por defecto `credentials.json`
   junto a JARVIS). Este archivo es privado; no se incorpora al repositorio.
3. En el chat pide «autoriza Gmail» o pulsa **Conectar Gmail**. JARVIS muestra
   una confirmación antes de abrir el consentimiento oficial de Google.
4. Inicia sesión con la cuenta que quieres usar y acepta los permisos
   solicitados. El token se guarda en `GOOGLE_OAUTH_TOKEN_PATH`.
5. Pide una búsqueda pequeña para verificar el buzón antes de enviar mensajes.

`gestionar_borrador_correo` ofrece listar, leer, crear, actualizar, borrar y
enviar. Crear/actualizar reemplaza el mensaje completo del borrador y requiere
destinatario, asunto y cuerpo. Admite adjuntos de archivos autorizados, hasta
18 MB en total. `organizar_correo` archiva, marca leído/no leído, destaca,
mueve a papelera y restaura. No elimina mensajes permanentemente.

Para ampliar permisos, un token antiguo se conserva y se pide volver a usar
`autorizar_gmail`; no se considera que el token ya tenga un permiso por
escribir el nombre del scope en el cliente. El scope de gestión es
`gmail.modify`, según la [documentación oficial de Google](https://developers.google.com/workspace/gmail/api/auth/scopes).
El CRUD de borradores sigue el [modelo oficial de drafts](https://developers.google.com/workspace/gmail/api/guides/drafts).

Ejemplo: «Busca los correos no leídos de esta semana y prepara un borrador de
respuesta al primero. Muéstramelo antes de enviarlo». Crear un borrador en
Gmail modifica el buzón; el envío requiere su propia aprobación.

## Hotmail / Outlook personal

1. Registra una aplicación en Microsoft Entra que admita **cuentas personales
   de Microsoft**. Activa **Allow public client flows** para el flujo de
   código de dispositivo. No hace falta contraseña ni client secret.
2. Guarda el **Application (client) ID** en `OUTLOOK_CLIENT_ID` en `.env` y
   reinicia JARVIS. El ID es el UUID de la aplicación, no el correo.
3. Pide «vincula Outlook» o pulsa **Conectar Outlook**. Tras aprobarlo,
   JARVIS devuelve la URL oficial y un código de usuario.
4. Abre esa URL, ingresa el código e inicia sesión con tu Hotmail.
5. Pide «comprueba Outlook». JARVIS consulta el consentimiento y muestra
   la identidad de la cuenta. Si aún no terminaste, informa que está pendiente.

El adaptador usa Microsoft Graph con `User.Read`, `Mail.ReadWrite`,
`Mail.Send` y `offline_access`. La sesión se almacena en
`data/.credentials/outlook_token.json`, fuera de Git y bloqueada para las
herramientas de archivos. El código privado de dispositivo nunca se entrega
al modelo. El flujo sigue la [documentación oficial de Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code).

`gestionar_correo_outlook` busca, lee, crea/actualiza/elimina borradores,
envía borradores, mueve correos entre bandeja, archivo y papelera y cambia
su estado de lectura. Verifica `isDraft` antes de actualizar, eliminar o
enviar un borrador. Este adaptador inicial no incluye adjuntos de Outlook.
La aceptación del envío por Microsoft no confirma la entrega al destinatario.

## WhatsApp

Las dependencias del puente están instaladas en este equipo. En otra
instalación ejecuta `npm install --ignore-scripts` en `whatsapp/`.

Pide «vincula WhatsApp» o pulsa **Vincular WhatsApp**. Tras la confirmación se
inicia el puente y se crea el QR como PNG local. Escanéalo desde
**WhatsApp → Dispositivos vinculados → Vincular un dispositivo**. El PNG se
entrega en el navegador y Telegram; no se usa un servicio externo de QR.
El teléfono debe completar esta acción. Luego pide «consulta el estado de
WhatsApp» para verificar la conexión.

El puente es una integración de Baileys con WhatsApp Web; no es una API oficial
de Meta. Usa Baileys 6.7.24 y autorización local con un token por proceso.
Las credenciales de `whatsapp/auth/` están bloqueadas para las herramientas
de archivos y excluidas de Git. No arranques `bridge.js` manualmente sin el
token que administra `WhatsAppBridgeService`.

Capacidades: consultar/filtrar el buffer observado por chat o texto; enviar
texto y archivos; editar o solicitar eliminación de mensajes propios por ID;
marcar leídos mensajes recibidos. El buffer contiene hasta 200 mensajes y se
pierde al reiniciar el puente. No es una copia completa del historial del
teléfono. La edición/eliminación depende de los plazos y permisos que
WhatsApp acepte; los rechazos se muestran como fallos.

## Archivos y documentos

Las herramientas existentes crean, leen, sobrescriben, mueven y borran
archivos y carpetas con la política de acceso configurada.

`generar_documento` produce PDF, DOCX, XLSX y HTML y crea las carpetas padre.
`leer_documento` extrae contenido de formatos admitidos y devuelve su SHA256.
`editar_documento` edita DOCX y XLSX; por defecto crea una copia. En Word
reemplaza texto exacto en párrafos, tablas, encabezados/pies comunes y añade
párrafos. En Excel cambia celdas y añade filas de hojas existentes conservando
las demás hojas, estilos y fórmulas. Un reemplazo que no encuentra el texto
falla sin escribir. La huella esperada y una segunda comprobación antes de
guardar evitan editar una versión distinta de la leída.

No se afirma soporte de edición directa de PDF, macros de Excel, campos de
Word, cuadros de texto, hipervínculos complejos o revisión con control de
cambios. Para PDF se genera una nueva versión. El PDF escaneado necesita OCR.

El navegador entrega fotos y documentos generados mediante identificadores
de sesión. No existe un endpoint para descargar cualquier ruta del equipo.
La descarga rechaza archivos que hayan cambiado desde su generación.

## Fotografías

`editar_imagen` conserva el original y crea un PNG nuevo. Soporta recorte,
redimensionado Lanczos, rotación bicúbica, brillo, contraste, exposición,
saturación, nitidez y temperatura. Los ajustes locales conservan transparencia
y perfil ICC; no son un revelador RAW ni un flujo HDR de 16 bits.

Para cambios generativos usa `operacion=ia`: calidad `high` por defecto,
tamaño configurable y máscara PNG con alfa del mismo tamaño que el original.
`IMAGE_EDIT_MODEL` define el modelo. El nuevo valor por defecto es
`gpt-image-2.5-sunburst`; se respeta una selección explícita existente.
Para `gpt-image-1` y `gpt-image-1.5` se pide `input_fidelity=high` y se validan
sus tamaños admitidos. Para modelos nuevos se omite ese parámetro.
La selección se basa en la [documentación de imágenes de OpenAI](https://developers.openai.com/api/docs/guides/image-generation).

Requiere `OPENAI_API_KEY` y acceso real al modelo. Tener una clave no demuestra
que la cuota o el modelo estén disponibles. La foto y la máscara se transfieren
al proveedor solamente tras la confirmación. No se ejecutaron llamadas pagadas
para verificar esta entrega. Las pruebas de IA usan respuestas simuladas para
verificar parámetros y manejo de imágenes; no certifican calidad estética.

Cada edición genera una receta JSON con parámetros y hashes del original y
resultado. No se guarda el prompt privado en esa receta. Revisa la imagen
antes de publicarla o enviarla a alguien.

## Estado verificable

Pide «diagnostica mis integraciones». `diagnosticar_integraciones` comprueba
localmente archivos/configuración y dependencias sin iniciar conexiones ni
leer correos. El panel **Manos y memoria** presenta esos mismos estados.
Las herramientas registradas están disponibles para intentar una operación;
no constituyen prueba de que una cuenta externa esté conectada.

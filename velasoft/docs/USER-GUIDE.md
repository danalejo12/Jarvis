# Guía del CEO

1. Ejecuta el instalador, crea tu cuenta y entra con el usuario elegido.
2. Crea un proyecto con objetivo y presupuesto de tokens. Selecciónalo para
   consultar tareas y conversaciones en su contexto.
3. En la oficina, selecciona una estación de trabajo para abrir la ficha y
   conversación del agente. Las ocho identidades son empleados configurados;
   su presencia en el plano no significa que estén ejecutando trabajo.
4. Crea tareas con responsable, prioridad, criterios de aceptación y presupuesto.
   Las dependencias deben ser tareas de tu mismo proyecto.
5. Avanza una tarea de pendiente a lista, en ejecución y revisión. Registra
   evidencia antes de marcarla completada. Los cambios son manuales en esta fase:
   el sistema registra quién los solicita, pero no certifica la veracidad de
   una evidencia pegada por el usuario.
6. Para conversar elige Codex/ChatGPT o Claude Code en el perfil del agente y
   mantén el worker activo. La sesión se inicia desde el CLI oficial, sin API key.
   OpenCode requiere OAuth compatible y un modelo de ese proveedor. El mensaje
   queda en cola, luego en ejecución y finalmente
   muestra la respuesta o el error. Puedes cancelar una ejecución pendiente o
   activa. Una petición ya enviada puede seguir generando cobros del proveedor.
7. Consulta actividad y tokens desde el centro de mando. Los importes que no
   pueden verificarse se muestran sin estimación monetaria.

## Ocho especialistas

| Agente | Responsabilidad |
|---|---|
| Sofía | Producto y gestión de proyectos |
| Mateo | Arquitectura |
| Lucas | Frontend |
| Valentina | Backend |
| Carlos | QA y seguridad |
| Camila | DevOps y SRE |
| Alejandro | Marketing y crecimiento |
| Mariana | Ventas y revenue operations |

Sus respuestas pueden ayudarte a redactar requisitos, diseños y propuestas.
La edición de código, tests de proyectos generados, despliegues, correo y ventas
conectadas están pendientes. Una respuesta que contiene código es texto generado;
no equivale a archivos creados o comandos ejecutados.

## Diagnóstico

- **No conectado:** falta instalación o sesión del CLI, o una integración. Consulta
  Configuración y la guía SUBSCRIPTIONS.md. Si elegiste API, requiere habilitación
  explícita, clave y modelo. Configura el proveedor;
  GitHub, correo y calendarios todavía no tienen conectores en esta entrega.
- **En cola sin avanzar:** comprueba que `manage.py worker` está activo.
- **Error de proveedor:** verifica modelo, permisos, URL y cuota en el proveedor.
  El error se conserva; no se repite indefinidamente ni se inventa una respuesta.
- **CSRF rechazado:** recarga y entra por el hostname configurado. No desactives
  CSRF para resolverlo.
- **Presupuesto agotado:** revisa el límite del proyecto y el consumo registrado.
- **Ejecución interrumpida:** inspecciona el error antes de reenviar el mensaje;
  el proveedor podría haber procesado la petición anterior.


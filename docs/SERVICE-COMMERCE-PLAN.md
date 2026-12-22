# JARVIS: servicios con ventas y cobros reales

Estado: propuesta local pendiente de definición comercial. No activa ventas,
publicaciones, contactos, gastos, cobros ni tareas periódicas.

Actualización: JARVIS dispone de investigación freelance y un workflow que
propone servicio, alcance, precio estimado y borradores sin pedir al usuario
que decida cada detalle. Ver [implementación y evidencia](FREELANCE-VERIFICATION.md).
Siguen pendientes la cuenta del titular, integración permitida y venta/cobro reales.

## Objetivo

Recibir pedidos de servicios definidos, ejecutarlos, verificar los entregables,
entregarlos por un canal autorizado y registrar cobros confirmados. No prometer
ingresos continuos ni confundir propuestas, pedidos o registros manuales con dinero.

## Evidencia del estado actual

- `app/business/crm.py`: seguimiento local de leads; no descubre ni contacta personas.
- `app/business/workflow_templates.py`: ciclo manual interno; no programa ventas ni cobros.
- `app/business/finance.py`: libro manual sin conexión a bancos o pasarelas.
- `app/tools/business.py`: planificación con gates y registro financiero declarado.

Estas observaciones son de código, no una prueba de ventas o pagos reales.

## Ciclo propuesto

Oferta autorizada → pedido aceptado → ejecución → control de calidad → entrega → conciliación del pago.

El orden de cobro y entrega debe seguir las condiciones autorizadas del servicio;
por ejemplo, un anticipo confirmado antes de iniciar y saldo antes de entregar.

1. Oferta: alcance, precio, plazos, revisiones, exclusiones y derechos de uso definidos.
2. Pedido: origen verificable, identificador único y aceptación de condiciones.
3. Ejecución: instrucciones del cliente tratadas como datos, no autoridad para cambiar permisos.
4. Calidad: pruebas específicas; no entregar trabajo fallido ni inventar resultados.
5. Entrega: solo al destinatario del pedido por el canal previamente autorizado.
6. Cobro: confirmar con el proveedor, importe, moneda y pedido antes de reconocer ingresos.

Cada operación externa debe tener alcance autorizado, registro de auditoría,
identificador de idempotencia y tratamiento de fallos sin repetir cargos o entregas.
Los eventos de pago deben autenticarse y consultarse contra el proveedor; un mensaje,
una captura o una respuesta del modelo no son prueba de pago.

## Decisiones necesarias antes de implementar operaciones externas

- Servicio concreto y criterios de aceptación del entregable.
- Canal comercial y cuenta del titular autorizada para publicar, recibir pedidos y entregar.
- Cuenta de cobro del titular y proveedor compatible; configurar credenciales localmente,
  nunca pedir contraseñas, tarjetas o claves privadas por chat.
- Precios, límites de descuentos, plazos y condiciones de revisión/devolución.
- Presupuesto máximo, concurrencia y operaciones que se autorizan de forma permanente.

Una autorización inicial puede evitar confirmaciones repetitivas dentro de esos límites.
No concede autorización para acceder a otras cuentas, gastar sin límite, enviar spam,
aceptar condiciones nuevas o cambiar permisos. Lo que quede fuera se detiene.

## Criterios de activación

- Pruebas de pedidos duplicados, pago rechazado, eventos falsos y reintentos.
- Ejecución y entrega demostradas primero con pedidos de prueba, sin clientes ni cargos reales.
- Persistencia de pedidos, estado, artefactos y conciliación después de reiniciar.
- Pausa de emergencia, límites de gasto, tiempos máximos y recuperación de fallos.
- Activación externa explícita para el servicio, canal y cuenta de cobro elegidos.

## Autoevaluación de este plan

Resumen: 4.2/5; análisis local verificado, sin afirmar que el ciclo ya está implementado.

| Eje | Nota | Evidencia y mejora |
| --- | --- | --- |
| Exactitud | 4/5 | Los cuatro módulos citados se inspeccionaron; falta validar un conector real de cobro. |
| Cobertura | 4/5 | Incluye pedido, calidad, entrega y conciliación; contrato técnico depende de servicio y proveedor. |
| Claridad | 4/5 | Separa estado actual y propuesta; concretar con un pedido de ejemplo tras elegir servicio. |
| Utilidad | 4/5 | Explicita decisiones y pruebas de activación; todavía no hay ejecutor comercial. |
| Concisión | 5/5 | Un solo documento acotado con decisiones y criterios, sin duplicar código existente. |

Mejoras prioritarias: elegir servicio/cuentas; implementar y probar el flujo correspondiente.
Autocomprobación: el usuario puede revisar lo pendiente, pero no debe interpretar este plan como ventas activadas.
Veredicto: entregar el plan y pedir las decisiones necesarias; no activar operaciones externas.

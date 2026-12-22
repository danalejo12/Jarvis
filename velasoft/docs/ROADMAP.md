# Alcance real y pendientes

## Fase 1 implementada

- Monorepo independiente; autenticación de sesión; aislamiento por usuario.
- Centro de mando, oficina con ocho identidades, navegación responsive.
- Proyectos y tareas persistentes; transiciones, dependencias y evidencia.
- Chats persistentes con proveedor configurable; cola y worker reales.
- Suscripciones nativas: Codex/ChatGPT y Claude Code, con OpenCode condicionado
  a OAuth compatible. API desactivada por defecto, sin alternativa automática.
- Actividad, errores, estado de ejecuciones y tokens reportados.
- Scripts Windows, Docker/PostgreSQL, migraciones y pruebas reproducibles.

Las verificaciones ejecutadas y sus límites se detallan en VERIFICATION.md.
La IA utiliza la sesión nativa del propietario; no se incluye una API key ni se
presenta una respuesta simulada como ejecución real.

## Fase 2 · ejecución técnica

Conectores Git y archivos limitados por proyecto, contenedores con límites de
red/CPU/memoria/tiempo, allowlist de comandos, artefactos descargables y trazables,
pruebas ejecutadas y aprobaciones de integración. Aislar código hostil antes
de habilitar herramientas. La sesión actual no instala estos permisos.

## Fase 3 · colaboración

Delegación estructurada por Sofía, DAG de ejecución paralela, revisiones por
especialidad, checkpoints, reuniones con actas y presupuesto, memoria individual,
de proyecto y organizacional con recuperación semántica y control de permisos.
La persistencia del historial de chat actual no equivale a memoria semántica.

## Fase 4 · operación comercial

CRM, campañas, leads, oportunidades, propuestas, contratos y registro de ingresos.
Gmail, Calendar, Drive y GitHub mediante autorización explícita. Todos los envíos,
publicaciones y operaciones comerciales sensibles requieren aprobación humana.

## Fase 5 · SaaS

Organizaciones, membresías y roles, aislamiento multi-tenant, facturación,
retención configurable, auditoría resistente a alteraciones, métricas, backups
probados, SSE, colas distribuidas y escalado horizontal.

## No implementado en el MVP

Subida de archivos, descargas de artefactos, reuniones reales, búsqueda semántica,
campañas, ventas, integración con repositorios, Docker como herramienta de agente,
despliegue de productos, niveles de autonomía 2/3 y decisiones entre agentes.
Las tareas no se delegan automáticamente ni ejecutan código. La fase 1 es una
plataforma administrativa funcional con chat; no una empresa ya autónoma.

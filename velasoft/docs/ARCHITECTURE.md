# Arquitectura del MVP

VelaSoft vive en un monorepositorio independiente dentro de `JARVIS/velasoft`.
No importa ni cambia los servicios, credenciales o bases de JARVIS.

```mermaid
flowchart LR
  CEO[CEO / navegador] --> UI[React + TypeScript / Vite]
  UI -->|JSON + sesión + CSRF / polling 4s| API[Django + DRF]
  API --> DB[(SQLite local / PostgreSQL Docker)]
  API --> AUD[Registro de actividad]
  W[Worker de cola persistente] --> DB
  W -->|Contexto acotado / petición HTTP| AI[Proveedor configurable]
  W -->|Proceso local / sesión nativa| CLI[Codex / Claude Code / OpenCode]
  CLI -->|Cuota de suscripción / sin tokens copiados| PLAN[Proveedor del plan]
  W -->|Respuesta, error y tokens| DB
  N[Nginx mismo origen / Docker] --> UI
  N --> API
```

## Decisiones

1. **Django y DRF** proporcionan autenticación de sesión, ORM, migraciones,
   validación y aislamiento por propietario. Evitamos guardar tokens de sesión
   en localStorage. Login y mutaciones validan CSRF.
2. **React y Vite** separan la experiencia visual de la API. El plano de oficina
   es navegable mediante teclado. Los estados se derivan de tareas y ejecuciones;
   no hay temporizadores que simulen actividad.
3. **SQLite local / PostgreSQL en Docker** permiten un arranque sencillo sin
   Docker instalado y una ruta de persistencia de servidor. No se necesita Redis
   para el volumen del MVP.
4. **Cola en base de datos y worker** separan la petición del navegador de la
   latencia del proveedor. Hay estados persistentes, cancelación lógica y
   tratamiento conservador de ejecuciones interrumpidas. Una cancelación después
   del envío al proveedor no garantiza detener su consumo remoto.
5. **Adaptador HTTP compatible configurable** evita acoplar la aplicación a un
   modelo. Los secretos solo llegan al servidor. No se consulta ningún proveedor
   durante la instalación. No hay herramientas ejecutables expuestas al modelo.
6. **Polling cada cuatro segundos**, identificado como tal. SSE, Redis y
   escalabilidad horizontal quedan para fases posteriores.
7. **Suscripciones mediante CLI nativo**: Codex/ChatGPT es predeterminado; Claude
   Pro usa Claude Code. OpenCode exige OAuth compatible para el proveedor del
   modelo. Los procesos no reciben claves API ni configuraciones de rutas
   alternativas, se ejecutan en una carpeta propia y con herramientas de
   ejecución deshabilitadas. Las sesiones se conservan en sus almacenes nativos.
   API es una opción separada que requiere habilitación expresa y no es fallback.
   Ver SUBSCRIPTIONS.md para límites, cuotas, contabilidad y pruebas reales.

## Estructura

```text
velasoft/
  backend/                 Django, API, modelos, migraciones, tests, worker
    config/                settings, URLs y WSGI
    api/                   dominio y comandos de gestión
  frontend/                React, TypeScript, estilos, tests, Vite
  infrastructure/          nginx y build de frontend
  scripts/                 arranque y verificación PowerShell
  docs/                    arquitectura, contratos, alcance y evidencias
  compose.yaml             PostgreSQL + migración + API + worker + web
  .env.example             configuración sin credenciales
```

## Límites de confianza

Todas las operaciones de negocio requieren sesión. Los recursos pertenecen al
usuario autenticado; conocer un ID ajeno no otorga acceso. Esto no equivale a un
SaaS multiempresa: roles organizacionales y aislamiento multi-tenant aún no se
implementan. Las entradas pasan por serializers y las consultas por ORM.

Las instrucciones de un agente no pueden autorizar herramientas: el motor no
ofrece herramientas de ejecución en la fase 1. El contenido del CEO y del
proveedor se trata como datos. No es posible garantizar que un modelo obedezca
todas las instrucciones; el límite efectivo es la ausencia de permisos de
acción, junto con validaciones, presupuestos y auditoría del servidor.

Los importes monetarios no se calculan con precios inventados. Si no hay una
tarifa y medición verificadas, el costo es desconocido. Los tokens reportados
por el proveedor se distinguen de las reservas conservadoras de presupuesto.

## Operación

Un worker es la configuración local recomendada. Antes de escalar workers se
deben verificar los bloqueos de PostgreSQL y los presupuestos concurrentes. El
timeout y la recuperación evitan reintentar ciegamente peticiones que podrían
haberse facturado. Las tareas manuales y las conversaciones son entidades
distintas: una respuesta de chat nunca completa por sí sola una tarea técnica.

Respaldar SQLite con servicios detenidos o la API de backup de SQLite; PostgreSQL
con `pg_dump`. Restaurar en una base aparte antes de sustituir la principal. No
se programa una política de respaldo ni se eliminan datos automáticamente.

## Referencias consultadas

- [Autenticación y CSRF de Django REST Framework](https://www.django-rest-framework.org/api-guide/authentication/).
- [AJAX, CSRF y CORS](https://www.django-rest-framework.org/topics/ajax-csrf-cors/).
- [Vite: requisitos y arranque](https://vite.dev/guide/).
- [API Chat Completions](https://platform.openai.com/docs/api-reference/chat/create).


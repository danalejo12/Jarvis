# Modelo de datos

## Implementado en fase 1

IDs UUID para recursos de negocio; fechas UTC; sesiones Django en base de datos.
Los campos `owner` se asignan en el servidor a partir de la sesión, no del JSON.

```mermaid
erDiagram
  User ||--o{ Project : owns
  User ||--o{ Agent : owns
  User ||--o{ AuditEvent : records
  Project ||--o{ Task : contains
  Agent ||--o{ Task : assigned
  Task }o--o{ Task : dependencies
  Project o|--o{ Conversation : context
  Agent ||--o{ Conversation : participates
  Conversation ||--o{ Message : contains
  Conversation ||--o{ Execution : queues
  Agent ||--o{ Execution : performs
  Execution o|--o{ Message : traces
```

| Entidad | Datos y restricciones |
|---|---|
| User | Usuario Django, hash de contraseña y sesiones; cuenta creada por operador |
| Agent | Propietario, nombre único por propietario, cargo, departamento, personalidad, avatar, modelo, autonomía 0/1 |
| Project | Propietario, nombre, descripción, estado ACTIVE/ARCHIVED, presupuesto, tokens reservados y cargados |
| Task | Proyecto, agente, objetivo, prioridad 1–3, presupuesto, criterios de aceptación, estado, evidencia, timestamps |
| Task.dependencies | Tabla intermedia M2M; validación de pertenencia al mismo proyecto y dependencias antes de iniciar |
| Conversation | Agente, proyecto opcional, propietario, presupuesto/reservas acumuladas |
| Message | Conversación, rol, contenido, ejecución asociada, fecha; orden cronológico |
| Execution | Agente, conversación, estado indexado, prompt, modelo, reserva, tokens reales o nulos, error y fechas; una activa por conversación |
| AuditEvent | Propietario, acción, detalle acotado y fecha |

La migración 0002 añade `Agent.engine` (default/codex/claude/opencode/api) y
`Execution.engine`. Los registros históricos se conservan como API; las nuevas
ejecuciones fijan motor/modelo al encolarse aunque después cambie el perfil.

Los FK generan índices relacionales; el estado de ejecución permite buscar la
cola pendiente. Las migraciones versionadas son la autoridad del esquema real.
La aplicación valida relaciones entre propietarios y proyectos en la API.
Las operaciones de presupuesto y cola usan transacciones; no se expone
un endpoint para alterar manualmente el consumo.

Los registros se conservan hasta una operación explícita del operador. No hay
retención automática ni promesa de auditoría inmutable. Al cerrar la plataforma,
los datos permanecen en SQLite o el volumen PostgreSQL. Los tests usan una base
de pruebas distinta que Django crea y destruye.

## Diseño de evolución, sin migraciones aún

Las siguientes entidades son un diseño para fases posteriores, no tablas que
el MVP afirme tener. Cada incorporación requiere migración y pruebas de acceso.

| Entidad solicitada | Relaciones y restricciones propuestas | Fase |
|---|---|---|
| Organization | Nombre, UUID; User mediante Membership(organization,user,role) único; organization_id obligatorio en todo recurso empresarial | 5 |
| AgentConfiguration | Agent, versión, proveedor/modelo, política; único(agent,version); configuración efectiva inmutable por ejecución | 2 |
| AgentPermission | Agent, herramienta, alcance de proyecto, acción, expiración; deny por defecto | 2 |
| Requirement | Project, versión, criterios y evidencia de aceptación | 2 |
| Sprint | Project, fechas, objetivo; inicio menor que fin | 3 |
| TaskDependency | Evolucionar M2M actual con tipo de vínculo, evidencia requerida, rechazo de ciclos | 3 |
| AgentExecution | Evolución del Execution actual con checkpoints, intento limitado, configuración y tarea | 2–3 |
| ToolInvocation | AgentExecution, nombre, argumentos redactados, permiso, duración, salida y hash | 2 |
| Meeting | Project, tipo, participantes, presupuesto, tiempo máximo y estado | 3 |
| MeetingDecision | Meeting, descripción, responsable, aprobación y Task asociada | 3 |
| Artifact | Project, Task, Execution, URI privada, MIME, tamaño, hash SHA256 y versión | 2 |
| Repository | Project, URL autorizada, rama base y referencia de credencial; sin secreto en filas | 2 |
| Deployment | Repository, commit, entorno, ApprovalRequest, salida, rollback y estado verificado | 2 |
| TestResult | Execution, commit, comando permitido, resultado, conteos y artifact del log | 2 |
| MemoryEntry | Alcance agente/proyecto/organización, fuente, categoría comprobado/hipótesis/generado, versión y vector pgvector | 3 |
| KnowledgeDocument | Alcance, Artifact fuente, versión, hash, fecha y permisos heredados | 3 |
| ApprovalRequest | Operación, alcance, hash de argumentos, solicitante, decisor, vencimiento, estado único | 2 |
| AIUsageRecord | Execution, proveedor/modelo, tokens reales, precio versionado opcional, costo verificable y moneda | 2 |
| Budget | Alcance, período, límite de tokens/importe, reserva y consumo; actualización atómica | 2 |
| MarketingCampaign | Project, hipótesis, canales, presupuesto, permisos y métricas con fuente | 4 |
| Lead | Organization, origen autorizado, contacto, consentimiento/retención y estado | 4 |
| Opportunity | Lead, etapa, valor previsto, moneda, evidencia; nunca ingresos efectivos | 4 |
| SalesProposal | Opportunity, versión, Artifact, aprobación, importe y estado | 4 |

La retención futura distinguirá auditoría, datos personales, conversaciones y
artefactos. Las bajas deberán revocar permisos y eliminar/anonimizar según la
política elegida, incluyendo índices semánticos, sin borrar evidencia de una
obligación legal vigente. Esa política necesita definición del propietario y
no está activa en esta fase.

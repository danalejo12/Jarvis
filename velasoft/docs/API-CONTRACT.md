# VelaSoft MVP API contract

Base `/api/`, JSON, Django sessions with HttpOnly cookie and CSRF header
`X-CSRFToken` on unsafe requests. All IDs are strings. Arrays are unpaginated
for this local MVP, capped server-side where appropriate. Error `{detail: string}`.

- GET `auth/csrf/` -> `{csrfToken}` (also cookie)
- GET `auth/me/` -> `{id, username}` or 403
- POST `auth/login/` `{username,password}` -> `{id,username}`
- POST `auth/logout/` -> `{detail}`
- GET `dashboard/` -> `{projects_active,tasks_completed,tasks_pending,agents_running,blocked,tokens_used,cost_usd: string|null,activity: AuditEvent[]}`
- GET/POST `projects/` -> Project[] / Project; create `{name,description,budget_tokens}`
- GET/PATCH `projects/{id}/` -> Project
- GET `agents/` -> Agent[]
- PATCH `agents/{id}/` `{autonomy:0|1, engine?:default|codex|claude|opencode|api, model?:string}` -> Agent (consultation only; blank model uses native default)
- GET `engines/` -> `{default_engine,api_allowed,engines:[{id,name,installed,authenticated,available,auth_mode,detail,login_command,subscription_providers}]}`; optional `?refresh=1`.
- GET/POST `tasks/` (GET filter `?project=id`) -> Task[] / Task
  create `{project,agent,title,description,priority:1|2|3,budget_tokens,acceptance_criteria,dependencies?:string[]}`
- PATCH `tasks/{id}/` `{status,evidence?}` -> Task; valid transitions, dependencies and evidence enforced
- GET `conversations/?agent=id&project=id` -> Conversation[] (project optional)
- POST `conversations/` `{agent,project?:string|null}` -> Conversation
- GET `conversations/{id}/messages/` -> Message[]
- POST `conversations/{id}/messages/` `{content}` -> `{message: Message, execution: Execution}` (202; queued real provider call)
- GET `executions/` -> Execution[]
- POST `executions/{id}/cancel/` -> Execution
- GET `integrations/` -> `{id,name,connected,detail}[]`
- GET `activity/` -> AuditEvent[]

Project `{id,name,description,status,budget_tokens,created_at}` status ACTIVE/ARCHIVED.
Agent `{id,name,role,department,personality,initials,color,status,autonomy,engine,model,current_task:string|null,project:string|null,last_result:string|null,execution_started_at:string|null}`.
Task `{id,project,agent,title,description,priority,budget_tokens,status,acceptance_criteria,evidence,dependencies:string[],created_at,updated_at}`.
Statuses PENDING READY RUNNING REVIEW COMPLETED BLOCKED FAILED CANCELLED WAITING_APPROVAL.
Conversation `{id,agent,project,created_at}`.
Message `{id,role,content,created_at,execution:string|null}` roles user/assistant/system.
Execution `{id,agent,conversation,engine,model,status,error,input_tokens,output_tokens,created_at,started_at,finished_at}` statuses PENDING/RUNNING/COMPLETED/FAILED/CANCELLED. Engine/model pinned at enqueue. Tokens nullable.
AuditEvent `{id,action,detail,created_at}`. Spanish human readable detail; action machine label.

Frontend polls after requests and every 4 seconds; polling is explicitly documented,
not presented as WebSocket/SSE. Provider absent returns 503 and creates no fake reply.
Login initial account created with `python manage.py bootstrap` using environment
`VELASOFT_ADMIN_USER`, `VELASOFT_ADMIN_PASSWORD`; no bundled default password.

export type User = { id: string; username: string };
export type Engine = "default" | "codex" | "claude" | "opencode" | "api";
export type EngineStatus = {
  id: Exclude<Engine, "default">;
  name: string;
  installed: boolean;
  authenticated: boolean | null;
  available: boolean;
  auth_mode: string;
  detail: string;
  login_command: string;
};
export type EngineConfiguration = {
  default_engine: Exclude<Engine, "default">;
  api_allowed: boolean;
  engines: EngineStatus[];
};
export type Status =
  | "PENDING"
  | "READY"
  | "RUNNING"
  | "REVIEW"
  | "COMPLETED"
  | "BLOCKED"
  | "FAILED"
  | "CANCELLED"
  | "WAITING_APPROVAL";
export type Project = {
  id: string;
  name: string;
  description: string;
  status: "ACTIVE" | "ARCHIVED";
  budget_tokens: number;
  created_at: string;
};
export type Agent = {
  id: string;
  name: string;
  role: string;
  department: string;
  personality: string;
  initials: string;
  color: string;
  status:
    | "IDLE"
    | "QUEUED"
    | "RUNNING"
    | "ERROR"
    | "REVIEW"
    | "WAITING_APPROVAL"
    | "BLOCKED";
  autonomy: 0 | 1;
  engine?: Engine;
  model: string;
  current_task: string | null;
  project: string | null;
  last_result: string | null;
  execution_started_at: string | null;
};
export type Task = {
  id: string;
  project: string;
  agent: string;
  title: string;
  description: string;
  priority: 1 | 2 | 3;
  budget_tokens: number;
  status: Status;
  acceptance_criteria: string;
  evidence: string;
  dependencies: string[];
  created_at: string;
  updated_at: string;
};
export type Conversation = {
  id: string;
  agent: string;
  project: string | null;
  created_at: string;
};
export type Message = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  execution: string | null;
};
export type Execution = {
  id: string;
  agent: string;
  conversation: string;
  engine?: Exclude<Engine, "default">;
  model?: string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  error: string;
  input_tokens: number | null;
  output_tokens: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};
export type AuditEvent = {
  id: string;
  action: string;
  detail: string;
  created_at: string;
};
export type Integration = {
  id: string;
  name: string;
  connected: boolean;
  detail: string;
};
export type Dashboard = {
  projects_active: number;
  tasks_completed: number;
  tasks_pending: number;
  agents_running: number;
  blocked: number;
  tokens_used: number;
  cost_usd: string | null;
  activity: AuditEvent[];
};
export type Snapshot = {
  dashboard: Dashboard;
  projects: Project[];
  agents: Agent[];
  tasks: Task[];
  integrations: Integration[];
  executions: Execution[];
  engines: EngineConfiguration;
};

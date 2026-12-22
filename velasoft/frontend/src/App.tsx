import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  AudioLines,
  Blocks,
  Building2,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  Clock3,
  Command,
  FileText,
  FolderKanban,
  Gauge,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Users,
  X,
  Zap,
} from "lucide-react";
import {
  ApiError,
  csrf,
  formatNumber,
  login,
  request,
  statusLabel,
  time,
  transitions,
} from "./api";
import type {
  Agent,
  Conversation,
  Engine,
  EngineConfiguration,
  Execution,
  Message,
  Project,
  Snapshot,
  Status,
  Task,
  User,
} from "./types";

type View = "dashboard" | "office" | "projects" | "tasks" | "team" | "settings";
type Mutation = (action: () => Promise<unknown>) => Promise<boolean>;
const navigation: { id: View; label: string; icon: typeof Gauge }[] = [
  { id: "dashboard", label: "Centro de mando", icon: LayoutDashboard },
  { id: "office", label: "Oficina virtual", icon: Building2 },
  { id: "projects", label: "Proyectos", icon: FolderKanban },
  { id: "tasks", label: "Tareas", icon: CheckCircle2 },
  { id: "team", label: "Equipo de agentes", icon: Users },
  { id: "settings", label: "Configuración", icon: Settings2 },
];
const pageCopy: Record<
  View,
  { title: string; eyebrow: string; description: string }
> = {
  dashboard: {
    title: "Todo bajo control.",
    eyebrow: "CENTRO DE MANDO",
    description:
      "Tu empresa, tu equipo y tus próximos movimientos. En un solo lugar.",
  },
  office: {
    title: "Un equipo. Un espacio.",
    eyebrow: "OFICINA VIRTUAL",
    description:
      "Explora los departamentos y conversa directamente con tus agentes.",
  },
  projects: {
    title: "De la idea a la ejecución.",
    eyebrow: "PORTAFOLIO DE PROYECTOS",
    description:
      "Organiza el trabajo y define un presupuesto para cada iniciativa.",
  },
  tasks: {
    title: "Cada paso cuenta.",
    eyebrow: "TABLERO DE TRABAJO",
    description:
      "Responsables, dependencias y evidencia para avanzar con claridad.",
  },
  team: {
    title: "Conoce a tu equipo.",
    eyebrow: "DIRECTORIO DE AGENTES",
    description: "Ocho especialistas. Una misión compartida.",
  },
  settings: {
    title: "Tu operación, a tu medida.",
    eyebrow: "CONFIGURACIÓN",
    description:
      "Consulta las conexiones reales y los límites de esta primera fase.",
  },
};
const engineLabel: Record<Engine, string> = {
  default: "Predeterminado del servidor",
  codex: "Codex · suscripción ChatGPT",
  claude: "Claude Code · suscripción",
  opencode: "OpenCode · proveedor de suscripción",
  api: "API · facturación independiente",
};
function ExecutionSource({ execution }: { execution: Execution }) {
  const engine = execution.engine || "api";
  return (
    <small className="execution-source">
      Motor: {engineLabel[engine]} ·{" "}
      {execution.model || (engine === "api" ? "Modelo no registrado" : "Modelo predeterminado del CLI")}
    </small>
  );
}
function Badge({ status }: { status: string }) {
  return (
    <span className={`badge state-${status.toLowerCase()}`}>
      <span />
      {statusLabel[status] || status}
    </span>
  );
}
function Avatar({ agent, large = false }: { agent: Agent; large?: boolean }) {
  return (
    <span
      className={`avatar ${large ? "large" : ""}`}
      style={
        {
          "--agent-color": /^#[\da-f]{3,8}$/i.test(agent.color)
            ? agent.color
            : "#7bd5df",
        } as React.CSSProperties
      }
    >
      {agent.initials}
    </span>
  );
}
function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <Blocks size={28} />
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}
function Modal({
  title,
  children,
  close,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    const previous = document.activeElement as HTMLElement | null;
    dialog.showModal();
    return () => {
      dialog.close();
      previous?.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="modal-head">
        <h2>{title}</h2>
        <button
          className="icon-button"
          aria-label="Cerrar ventana"
          onClick={close}
        >
          <X size={20} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}
function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const form = new FormData(e.currentTarget);
    try {
      onLogin(
        await login(String(form.get("username")), String(form.get("password"))),
      );
    } catch (error) {
      setError(
        error instanceof Error ? error.message : "No se pudo iniciar sesión.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-page">
      <div className="login-brand">
        <Logo />
        <span className="eyebrow">TU EMPRESA, POTENCIADA POR IA</span>
        <h1>
          Grandes ideas.
          <br />
          <em>Un equipo para hacerlas.</em>
        </h1>
        <p>El espacio donde tu visión se convierte en trabajo coordinado.</p>
        <div className="login-orbit">
          <div className="orbit-core">
            <Sparkles size={42} />
          </div>
          <span className="orbit-label">8 ESPECIALISTAS · UNA VISIÓN</span>
        </div>
        <small>VELASOFT AI COMPANY · FASE 01</small>
      </div>
      <main className="login-panel">
        <div className="login-form">
          <span className="eyebrow">BIENVENIDO A VELASOFT</span>
          <h2>Entra a tu centro de mando</h2>
          <p>Accede con la cuenta creada durante la instalación.</p>
          <form onSubmit={submit}>
            <Field label="Usuario">
              <input
                name="username"
                autoComplete="username"
                required
                autoFocus
              />
            </Field>
            <Field label="Contraseña">
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </Field>
            {error && (
              <div className="error" role="alert">
                {error}
              </div>
            )}
            <button className="primary wide" disabled={busy}>
              {busy ? "Iniciando sesión…" : "Iniciar sesión"}
              <ArrowRight size={17} />
            </button>
          </form>
          <div className="note">
            <ShieldCheck size={18} />
            <span>
              Sesión privada. Las credenciales se configuran en el servidor; no
              hay contraseña predeterminada.
            </span>
          </div>
        </div>
      </main>
    </div>
  );
}
function Logo() {
  return (
    <div className="logo">
      <span className="logo-mark">
        V<span />
      </span>
      <span>
        vela<span className="logo-light">soft</span>
        <small>AI COMPANY</small>
      </span>
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState<User | null>(null),
    [booting, setBooting] = useState(true),
    [data, setData] = useState<Snapshot | null>(null),
    [view, setView] = useState<View>("dashboard"),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [syncing, setSyncing] = useState(false),
    [synced, setSynced] = useState<Date | null>(null),
    [projectFilter, setProjectFilter] = useState(""),
    [agent, setAgent] = useState<Agent | null>(null),
    [projectEditor, setProjectEditor] = useState<Project | "new" | null>(null),
    [taskEditor, setTaskEditor] = useState<Task | "new" | null>(null);
  const refreshing = useRef(false),
    sessionVersion = useRef(0);
  useEffect(() => {
    let active = true;
    async function init() {
      try {
        await csrf();
        const current = await request<User>("auth/me/");
        if (active) setUser(current);
      } catch (err) {
        if (active && !(err instanceof ApiError && err.status === 403))
          setError(
            err instanceof Error
              ? err.message
              : "No se pudo conectar con el servidor.",
          );
      } finally {
        if (active) setBooting(false);
      }
    }
    void init();
    return () => {
      active = false;
    };
  }, []);
  const refresh = useCallback(async () => {
    if (refreshing.current) return;
    const version = sessionVersion.current;
    refreshing.current = true;
    setSyncing(true);
    try {
      const [dashboard, projects, agents, tasks, integrations, executions, engines] =
        await Promise.all([
          request<Snapshot["dashboard"]>("dashboard/"),
          request<Project[]>("projects/"),
          request<Agent[]>("agents/"),
          request<Task[]>("tasks/"),
          request<Snapshot["integrations"]>("integrations/"),
          request<Execution[]>("executions/"),
          request<EngineConfiguration>("engines/"),
        ]);
      if (version === sessionVersion.current) {
        setData({
          dashboard,
          projects,
          agents,
          tasks,
          integrations,
          executions,
          engines,
        });
        setSynced(new Date());
      }
    } catch (err) {
      if (version === sessionVersion.current) {
        if (err instanceof ApiError && err.status === 403) {
          setUser(null);
          setData(null);
        }
        setError(
          err instanceof Error
            ? err.message
            : "No se pudo actualizar el centro de mando.",
        );
      }
    } finally {
      refreshing.current = false;
      setSyncing(false);
    }
  }, []);
  useEffect(() => {
    if (!user) return;
    void refresh();
    const timer = setInterval(() => void refresh(), 4000);
    return () => clearInterval(timer);
  }, [user, refresh]);
  const mutate: Mutation = async (action) => {
    const version = sessionVersion.current;
    setBusy(true);
    setError("");
    try {
      await action();
      if (version === sessionVersion.current) await refresh();
      return true;
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "La operación no pudo completarse.",
      );
      return false;
    } finally {
      setBusy(false);
    }
  };
  const filteredTasks =
    data?.tasks.filter((t) => !projectFilter || t.project === projectFilter) ||
    [];
  const selectedAgent =
    (agent && data?.agents.find((a) => a.id === agent.id)) || agent;
  if (booting)
    return (
      <div className="boot">
        <Logo />
        <RefreshCw className="spin" />
        <p>Conectando con tu espacio de trabajo…</p>
      </div>
    );
  if (!user)
    return (
      <>
        <Login
          onLogin={(u) => {
            sessionVersion.current++;
            setError("");
            setUser(u);
          }}
        />
        {error && (
          <div className="connection-error error" role="alert">
            {error}
          </div>
        )}
      </>
    );
  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Saltar al contenido
      </a>
      <aside className="sidebar">
        <Logo />
        <div className="workspace-label">
          WORKSPACE <span>01</span>
        </div>
        <nav aria-label="Navegación principal">
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              aria-label={label}
              onClick={() => setView(id)}
              className={view === id ? "active" : ""}
              aria-current={view === id ? "page" : undefined}
            >
              <Icon size={19} />
              <span>{label}</span>
              {id === "tasks" && data && (
                <small>{data.dashboard.tasks_pending}</small>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <div className="phase-label">
            <ShieldCheck size={16} />
            <span>Fase 01 · Operación local</span>
          </div>
          <p>
            Consultoría con IA.
            <br />
            Acciones externas supervisadas.
          </p>
          <div className="user-row">
            <span className="user-avatar">
              {user.username.slice(0, 2).toUpperCase()}
            </span>
            <div>
              <strong>{user.username}</strong>
              <small>CEO & Fundador</small>
            </div>
            <button
              className="icon-button"
              title="Cerrar sesión"
              aria-label="Cerrar sesión"
              disabled={busy}
              onClick={() =>
                void mutate(async () => {
                  await request("auth/logout/", "POST");
                  sessionVersion.current++;
                  setUser(null);
                  setData(null);
                  setAgent(null);
                })
              }
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <ChevronRight size={14} />
            <strong>{navigation.find((n) => n.id === view)?.label}</strong>
          </div>
          <div className="topbar-right">
            <span className="local-status">
              <span />
              Entorno local
            </span>
            <span className="topbar-divider" />
            <span className="topbar-date">
              {new Intl.DateTimeFormat("es-CO", {
                day: "numeric",
                month: "short",
                year: "numeric",
              }).format(new Date())}
            </span>
            <span className="header-avatar">
              {user.username.slice(0, 1).toUpperCase()}
            </span>
          </div>
        </header>
        <main id="main">
          <div className="page-heading">
            <div>
              <div className="eyebrow">
                <span />
                {pageCopy[view].eyebrow}
              </div>
              <h1>{pageCopy[view].title}</h1>
              <p>{pageCopy[view].description}</p>
            </div>
            <button
              className="primary"
              onClick={() =>
                view === "tasks"
                  ? setTaskEditor("new")
                  : setProjectEditor("new")
              }
              disabled={!data}
            >
              <Plus size={17} />
              {view === "tasks" ? "Nueva tarea" : "Nuevo proyecto"}
            </button>
          </div>
          <div className="sync-strip">
            <div>
              <span className={syncing ? "sync-dot syncing" : "sync-dot"} />
              {synced
                ? `Última actualización ${synced.toLocaleTimeString("es-CO")}`
                : "Esperando datos del servidor"}
              <span className="muted">· Consulta cada 4 s</span>
            </div>
            <button
              className="text-button"
              disabled={syncing}
              onClick={() => void refresh()}
            >
              <RefreshCw size={13} className={syncing ? "spin" : ""} />
              Actualizar
            </button>
          </div>
          {error && (
            <div className="error" role="alert">
              <span>{error}</span>
              <button
                aria-label="Cerrar aviso"
                className="icon-button"
                onClick={() => setError("")}
              >
                <X size={16} />
              </button>
            </div>
          )}
          {!data ? (
            <div className="panel">
              <Empty title="Cargando tu operación…">
                Si el servidor no está disponible, revisa el aviso de conexión y
                vuelve a actualizar.
              </Empty>
            </div>
          ) : (
            <>
              {view === "dashboard" && (
                <>
                  <section className="metrics" aria-label="Métricas reales">
                    <Metric
                      icon={FolderKanban}
                      label="Proyectos activos"
                      value={data.dashboard.projects_active}
                      hint="Iniciativas en tu portafolio"
                      color="cyan"
                    />
                    <Metric
                      icon={AudioLines}
                      label="Agentes en ejecución"
                      value={data.dashboard.agents_running}
                      hint={`${data.agents.length} especialistas en el equipo`}
                      color="violet"
                    />
                    <Metric
                      icon={CheckCircle2}
                      label="Tareas completadas"
                      value={data.dashboard.tasks_completed}
                      hint={`${data.dashboard.tasks_pending} pendientes por resolver`}
                      color="green"
                    />
                    <Metric
                      icon={Zap}
                      label="Tokens reportados"
                      value={data.dashboard.tokens_used}
                      hint={
                        data.dashboard.cost_usd === null
                          ? "Solo consumo informado por el proveedor"
                          : `Coste registrado: USD ${data.dashboard.cost_usd}`
                      }
                      color="gold"
                    />
                  </section>
                  <div className="dashboard-grid">
                    <section className="panel office-panel">
                      <SectionHeading
                        icon={Building2}
                        title="Tu oficina, en movimiento"
                        aside={
                          <button
                            className="text-button"
                            onClick={() => setView("office")}
                          >
                            Explorar oficina
                            <ArrowUpRight size={14} />
                          </button>
                        }
                      />
                      <Floor agents={data.agents} onAgent={setAgent} />
                      <div className="floor-legend">
                        <span>
                          <i className="legend-dot running" />
                          En ejecución
                        </span>
                        <span>
                          <i className="legend-dot available" />
                          Disponible / pendiente
                        </span>
                        <span>
                          <i className="legend-dot blocked" />
                          Requiere atención
                        </span>
                      </div>
                    </section>
                    <section className="panel activity-panel">
                      <SectionHeading
                        icon={Activity}
                        title="Actividad reciente"
                      />
                      <div className="activity-feed">
                        {data.dashboard.activity.length ? (
                          data.dashboard.activity.slice(0, 7).map((item, i) => (
                            <div className="activity-item" key={item.id}>
                              <div
                                className={`activity-marker marker-${i % 3}`}
                              >
                                <Activity size={13} />
                              </div>
                              <div>
                                <p>{item.detail}</p>
                                <time dateTime={item.created_at}>
                                  {time(item.created_at)}
                                </time>
                              </div>
                            </div>
                          ))
                        ) : (
                          <Empty title="Tu historia empieza aquí">
                            Crea un proyecto para registrar el primer
                            movimiento.
                          </Empty>
                        )}
                      </div>
                      <div className="activity-footer">
                        <span className="sync-dot" />
                        Registro persistido en el servidor
                      </div>
                    </section>
                    <section className="panel projects-panel">
                      <SectionHeading
                        icon={FolderKanban}
                        title="Proyectos en foco"
                        aside={
                          <button
                            className="text-button"
                            onClick={() => setView("projects")}
                          >
                            Ver todos
                            <ArrowRight size={14} />
                          </button>
                        }
                      />
                      {data.projects
                        .filter((p) => p.status === "ACTIVE")
                        .slice(0, 3)
                        .map((p) => (
                          <ProjectRow
                            key={p.id}
                            project={p}
                            tasks={data.tasks}
                            onClick={() => setProjectEditor(p)}
                          />
                        ))}
                      {!data.projects.some((p) => p.status === "ACTIVE") && (
                        <Empty title="Espacio para tu próxima idea">
                          <button
                            className="text-button"
                            onClick={() => setProjectEditor("new")}
                          >
                            Crear el primer proyecto
                            <Plus size={14} />
                          </button>
                        </Empty>
                      )}
                    </section>
                    <section className="focus-card">
                      <span className="eyebrow">
                        <Sparkles size={14} />
                        TU SIGUIENTE MOVIMIENTO
                      </span>
                      <h2>
                        {data.dashboard.blocked
                          ? "Desbloquea el progreso."
                          : "Construye con intención."}
                      </h2>
                      <p>
                        {data.dashboard.blocked
                          ? `${data.dashboard.blocked} tareas necesitan tu atención. Revisa sus dependencias y evidencia.`
                          : "Asigna objetivos claros a tu equipo. Cada tarea necesita un responsable y criterios de aceptación."}
                      </p>
                      <button
                        className="text-button"
                        onClick={() => setView("tasks")}
                      >
                        Ir al tablero de tareas
                        <ArrowRight size={15} />
                      </button>
                      <div className="focus-decoration">
                        <Command size={78} />
                      </div>
                    </section>
                  </div>
                </>
              )}
              {view === "office" && (
                <section className="panel full-office">
                  <SectionHeading
                    icon={Building2}
                    title="Planta de operaciones"
                    aside={
                      <span className="muted">
                        Selecciona un escritorio para conversar
                      </span>
                    }
                  />
                  <Floor agents={data.agents} onAgent={setAgent} />
                  <div className="note">
                    <CircleHelp size={18} />
                    <span>
                      El estado proviene de tareas y ejecuciones reales. La sala
                      de reuniones y la colaboración entre agentes pertenecen a
                      una fase futura.
                    </span>
                  </div>
                </section>
              )}
              {view === "projects" && (
                <section className="project-grid">
                  {data.projects.map((p) => (
                    <article className="panel project-card" key={p.id}>
                      <div className="project-card-head">
                        <span className="project-icon">
                          <FolderKanban size={22} />
                        </span>
                        <span
                          className={`badge ${p.status === "ACTIVE" ? "state-ready" : "state-cancelled"}`}
                        >
                          <span />
                          {p.status === "ACTIVE" ? "Activo" : "Archivado"}
                        </span>
                      </div>
                      <h2>{p.name}</h2>
                      <p>{p.description || "Sin descripción."}</p>
                      <div className="project-meta">
                        <span>
                          {data.tasks.filter((t) => t.project === p.id).length}{" "}
                          tareas
                        </span>
                        <span>{formatNumber(p.budget_tokens)} tokens</span>
                      </div>
                      <div className="project-card-actions">
                        <button
                          className="text-button"
                          onClick={() => {
                            setProjectFilter(p.id);
                            setView("tasks");
                          }}
                        >
                          Ver tareas
                          <ArrowRight size={14} />
                        </button>
                        <button
                          className="secondary"
                          onClick={() => setProjectEditor(p)}
                        >
                          Editar
                        </button>
                      </div>
                    </article>
                  ))}
                  {!data.projects.length && (
                    <div className="panel">
                      <Empty title="Todavía no hay proyectos">
                        Crea una iniciativa con nombre, objetivo y presupuesto.
                      </Empty>
                    </div>
                  )}
                </section>
              )}
              {view === "tasks" && (
                <section className="panel">
                  <SectionHeading
                    icon={CheckCircle2}
                    title="Trabajo del equipo"
                    aside={
                      <select
                        aria-label="Filtrar tareas por proyecto"
                        value={projectFilter}
                        onChange={(e) => setProjectFilter(e.target.value)}
                      >
                        <option value="">Todos los proyectos</option>
                        {data.projects.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    }
                  />
                  <div className="task-list">
                    {filteredTasks.map((t) => (
                      <button
                        className="task-row"
                        key={t.id}
                        onClick={() => setTaskEditor(t)}
                      >
                        <span className={`priority priority-${t.priority}`}>
                          P{t.priority}
                        </span>
                        <span className="task-description">
                          <strong>{t.title}</strong>
                          <small>
                            {
                              data.projects.find((p) => p.id === t.project)
                                ?.name
                            }{" "}
                            · {data.agents.find((a) => a.id === t.agent)?.name}
                          </small>
                        </span>
                        <span className="task-budget">
                          {formatNumber(t.budget_tokens)} tokens
                        </span>
                        <Badge status={t.status} />
                        <ChevronRight size={16} />
                      </button>
                    ))}
                    {!filteredTasks.length && (
                      <Empty title="Un tablero listo para empezar">
                        Crea una tarea y define qué significa terminarla
                        correctamente.
                      </Empty>
                    )}
                  </div>
                </section>
              )}
              {view === "team" && (
                <div className="team-grid">
                  {data.agents.map((a) => (
                    <button
                      className="panel agent-card"
                      key={a.id}
                      onClick={() => setAgent(a)}
                    >
                      <div className="agent-card-top">
                        <Avatar agent={a} large />
                        <Badge status={a.status} />
                      </div>
                      <h2>{a.name}</h2>
                      <span className="agent-role">{a.role}</span>
                      <p>{a.personality}</p>
                      <div className="agent-card-bottom">
                        <span>{a.department}</span>
                        <MessageSquare size={17} />
                      </div>
                    </button>
                  ))}
                </div>
              )}
              {view === "settings" && (
                <div className="settings-grid">
                  <section className="panel subscription-panel">
                    <SectionHeading icon={Command} title="Suscripciones locales" />
                    <p className="form-help">
                      Motor predeterminado: {engineLabel[data.engines.default_engine]}.
                      Cada agente puede elegir su motor en Perfil y autonomía.
                      No hay cambio automático a una API de pago.
                    </p>
                    {data.engines.engines.map((engine) => (
                      <div className="engine-status" key={engine.id}>
                        <strong>{engine.name}</strong>
                        <span className={`badge ${engine.available ? "state-ready" : "state-cancelled"}`}>
                          <span />
                          {!engine.installed ? "CLI no instalado" : engine.available
                            ? data.executions.some((execution) => execution.engine === engine.id && execution.status === "COMPLETED")
                              ? "Sesión detectada · ejecución correcta registrada"
                              : "Sesión detectada · inferencia sin verificar"
                            : engine.authenticated === false ? "Falta iniciar sesión" : "Sesión sin verificar"}
                        </span>
                        <p>{engine.detail}</p>
                        {engine.login_command && (
                          <p>Para iniciar sesión en tu terminal: <code>{engine.login_command}</code></p>
                        )}
                      </div>
                    ))}
                    <p className="form-help">
                      La cuota de tu suscripción y los posibles cargos adicionales los gestiona
                      cada proveedor. Una sesión detectada no confirma cuota ni acceso al modelo;
                      solo una respuesta correcta verifica esa ejecución.
                      {data.engines.api_allowed ? " API habilitada expresamente en el servidor." : " API deshabilitada en el servidor."}
                    </p>
                  </section>
                  <section className="panel">
                    <SectionHeading icon={Blocks} title="Integraciones" />
                    {data.integrations.map((i) => (
                      <div className="integration-row" key={i.id}>
                        <div className="integration-icon">
                          <Blocks size={20} />
                        </div>
                        <div>
                          <strong>{i.name}</strong>
                          <p>{i.detail}</p>
                        </div>
                        <span
                          className={`badge ${i.connected ? "state-ready" : "state-cancelled"}`}
                        >
                          <span />
                          {i.connected
                            ? "Configurado · sin verificar"
                            : "No configurado"}
                        </span>
                      </div>
                    ))}
                  </section>
                  <section className="panel settings-note">
                    <ShieldCheck size={26} />
                    <h2>Autonomía con control</h2>
                    <p>
                      Fase 01 permite consultas con los CLI locales o una API
                      habilitada expresamente y seguimiento de trabajo. Los
                      agentes todavía no ejecutan trabajo sobre tus repositorios
                      ni publican contenido.
                    </p>
                    <p>
                      Inicia sesión desde el CLI oficial de cada proveedor en este
                      equipo. Las credenciales permanecen en su almacén nativo;
                      esta interfaz no solicita claves ni modifica sesiones.
                    </p>
                    <div className="note">
                      <Clock3 size={18} />
                      <span>
                        Actualización por consultas HTTP cada 4 segundos.
                      </span>
                    </div>
                  </section>
                  <section className="panel execution-panel">
                    <SectionHeading
                      icon={Zap}
                      title="Ejecuciones del proveedor"
                    />
                    {data.executions.slice(0, 12).map((ex) => (
                      <div className="execution-row" key={ex.id}>
                        <div>
                          <strong>
                            {data.agents.find((a) => a.id === ex.agent)?.name ||
                              "Agente"}
                          </strong>
                          <ExecutionSource execution={ex} />
                          <small>
                            {time(ex.created_at)} ·{" "}
                            {ex.input_tokens === null ||
                            ex.output_tokens === null
                              ? "Consumo desconocido / pendiente"
                              : `${formatNumber(ex.input_tokens + ex.output_tokens)} tokens`}
                          </small>
                          {ex.error && (
                            <p className="inline-error">{ex.error}</p>
                          )}
                        </div>
                        <Badge status={ex.status} />
                        {["PENDING", "RUNNING"].includes(ex.status) && (
                          <button
                            className="secondary"
                            disabled={busy}
                            onClick={() =>
                              void mutate(() =>
                                request(`executions/${ex.id}/cancel/`, "POST"),
                              )
                            }
                          >
                            Cancelar
                          </button>
                        )}
                      </div>
                    ))}
                    {!data.executions.length && (
                      <Empty title="Sin ejecuciones registradas">
                        Los intentos reales del proveedor aparecerán aquí.
                      </Empty>
                    )}
                  </section>
                </div>
              )}
            </>
          )}
          <footer className="page-footer">
            <span>
              VELASOFT <span>AI COMPANY</span>
            </span>
            <span>Visión humana. Ejecución coordinada.</span>
          </footer>
        </main>
      </div>
      {projectEditor && (
        <Modal
          title={projectEditor === "new" ? "Nuevo proyecto" : "Editar proyecto"}
          close={() => setProjectEditor(null)}
        >
          <ProjectForm
            project={projectEditor === "new" ? undefined : projectEditor}
            busy={busy}
            error={error}
            save={async (body) => {
              if (
                await mutate(() =>
                  request(
                    projectEditor === "new"
                      ? "projects/"
                      : `projects/${projectEditor.id}/`,
                    projectEditor === "new" ? "POST" : "PATCH",
                    body,
                  ),
                )
              )
                setProjectEditor(null);
            }}
          />
        </Modal>
      )}
      {taskEditor && data && (
        <Modal
          title={taskEditor === "new" ? "Nueva tarea" : "Detalle de tarea"}
          close={() => setTaskEditor(null)}
        >
          {taskEditor === "new" ? (
            <TaskForm
              projects={data.projects}
              agents={data.agents}
              tasks={data.tasks}
              initialProject={projectFilter}
              busy={busy}
              error={error}
              save={async (body) => {
                if (await mutate(() => request("tasks/", "POST", body)))
                  setTaskEditor(null);
              }}
            />
          ) : (
            <TaskDetail
              task={
                data.tasks.find((t) => t.id === taskEditor.id) || taskEditor
              }
              tasks={data.tasks}
              agents={data.agents}
              projects={data.projects}
              busy={busy}
              error={error}
              save={async (body) => {
                await mutate(() =>
                  request(`tasks/${taskEditor.id}/`, "PATCH", body),
                );
              }}
            />
          )}
        </Modal>
      )}
      {selectedAgent && data && (
        <AgentPanel
          agent={selectedAgent}
          projects={data.projects}
          initialProject={projectFilter}
          executions={data.executions}
          engines={data.engines}
          close={() => setAgent(null)}
          mutate={mutate}
          busy={busy}
          globalError={error}
          refresh={refresh}
        />
      )}
    </div>
  );
}

function Metric({
  icon: Icon,
  label,
  value,
  hint,
  color,
}: {
  icon: typeof Gauge;
  label: string;
  value: number;
  hint: string;
  color: string;
}) {
  return (
    <div className="metric panel">
      <div className="metric-heading">
        <span>{label}</span>
        <span className={`metric-icon ${color}`}>
          <Icon size={17} />
        </span>
      </div>
      <strong>{formatNumber(value)}</strong>
      <p>{hint}</p>
    </div>
  );
}
function SectionHeading({
  icon: Icon,
  title,
  aside,
}: {
  icon: typeof Gauge;
  title: string;
  aside?: ReactNode;
}) {
  return (
    <div className="section-heading">
      <h2>
        <Icon size={17} />
        {title}
      </h2>
      {aside}
    </div>
  );
}
function ProjectRow({
  project,
  tasks,
  onClick,
}: {
  project: Project;
  tasks: Task[];
  onClick: () => void;
}) {
  const own = tasks.filter((t) => t.project === project.id),
    complete = own.filter((t) => t.status === "COMPLETED").length;
  return (
    <button className="project-row" onClick={onClick}>
      <span className="project-icon">
        <FolderKanban size={18} />
      </span>
      <span className="project-row-title">
        <strong>{project.name}</strong>
        <small>
          {complete} de {own.length} tareas completadas
        </small>
      </span>
      <span
        className="progress"
        aria-label={`${complete} de ${own.length} tareas completadas`}
      >
        <i
          style={{
            width: `${own.length ? (complete / own.length) * 100 : 0}%`,
          }}
        />
      </span>
      <ArrowUpRight size={16} />
    </button>
  );
}
function Floor({
  agents,
  onAgent,
}: {
  agents: Agent[];
  onAgent: (a: Agent) => void;
}) {
  return (
    <div className="floor" aria-label="Plano interactivo de la oficina">
      <div className="floor-top-label">
        <span>VELASOFT HQ</span>
        <span>
          PLANTA 01 <ArrowDownRight size={12} />
        </span>
      </div>
      <div className="floor-rooms">
        {agents.map((a, i) => (
          <div className={`room room-${i}`} key={a.id}>
            <span className="room-department">{a.department}</span>
            <div className="room-grid">
              <div className="room-plant" aria-hidden="true">
                ✳
              </div>
              <button
                className={`desk desk-${a.status.toLowerCase()}`}
                onClick={() => onAgent(a)}
                aria-label={`Abrir perfil y conversación de ${a.name}, ${a.role}, ${statusLabel[a.status] || a.status}`}
              >
                <span className="desk-monitor" />
                <Avatar agent={a} />
                <span className="desk-name">{a.name.split(" ")[0]}</span>
                <span className="desk-role">{a.role}</span>
                <span className="desk-state" aria-hidden="true" />
              </button>
            </div>
          </div>
        ))}
      </div>
      <div className="office-corridor">
        <span />
        <span>ÁREA DE COLABORACIÓN</span>
        <span />
      </div>
      <div className="floor-bottom">
        <div className="reception">
          <span className="floor-v">V</span>
          <div>
            <strong>Recepción</strong>
            <small>VelaSoft AI Company</small>
          </div>
        </div>
        <div className="meeting">
          <span className="meeting-table">
            <i />
            <i />
            <i />
            <i />
          </span>
          <div>
            <strong>Sala de reuniones</strong>
            <small>Disponible en una fase futura</small>
          </div>
        </div>
        <div className="floor-plant" aria-hidden="true">
          ✳
        </div>
      </div>
    </div>
  );
}

function ProjectForm({
  project,
  busy,
  error,
  save,
}: {
  project?: Project;
  busy: boolean;
  error: string;
  save: (body: unknown) => Promise<void>;
}) {
  return (
    <form
      className="modal-form"
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        void save({
          name: f.get("name"),
          description: f.get("description"),
          budget_tokens: Number(f.get("budget_tokens")),
          ...(project ? { status: f.get("status") } : {}),
        });
      }}
    >
      <Field label="Nombre del proyecto">
        <input
          name="name"
          defaultValue={project?.name}
          required
          maxLength={160}
          autoFocus
        />
      </Field>
      <Field label="Descripción y objetivo">
        <textarea
          name="description"
          defaultValue={project?.description}
          rows={4}
        />
      </Field>
      <Field label="Presupuesto total de tokens">
        <input
          name="budget_tokens"
          type="number"
          min="1"
          max="100000000"
          defaultValue={project?.budget_tokens ?? 100000}
          required
        />
      </Field>
      {project && (
        <Field label="Estado">
          <select name="status" defaultValue={project.status}>
            <option value="ACTIVE">Activo</option>
            <option value="ARCHIVED">Archivado</option>
          </select>
        </Field>
      )}
      <p className="form-help">
        El presupuesto limita el consumo de IA; no genera trabajo
        automáticamente.
      </p>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <button className="primary wide" disabled={busy}>
        {busy ? "Guardando…" : project ? "Guardar cambios" : "Crear proyecto"}
        <Check size={16} />
      </button>
    </form>
  );
}
function TaskForm({
  projects,
  agents,
  tasks,
  initialProject,
  busy,
  error,
  save,
}: {
  projects: Project[];
  agents: Agent[];
  tasks: Task[];
  initialProject: string;
  busy: boolean;
  error: string;
  save: (body: unknown) => Promise<void>;
}) {
  const [project, setProject] = useState(
    initialProject || projects.find((p) => p.status === "ACTIVE")?.id || "",
  );
  return (
    <form
      className="modal-form"
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        void save({
          project,
          agent: f.get("agent"),
          title: f.get("title"),
          description: f.get("description"),
          priority: Number(f.get("priority")),
          budget_tokens: Number(f.get("budget_tokens")),
          acceptance_criteria: f.get("acceptance_criteria"),
          dependencies: f.getAll("dependencies"),
        });
      }}
    >
      <Field label="Proyecto">
        <select
          required
          name="project"
          value={project}
          onChange={(e) => setProject(e.target.value)}
        >
          <option value="" disabled>
            Selecciona un proyecto
          </option>
          {projects
            .filter((p) => p.status === "ACTIVE")
            .map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
        </select>
      </Field>
      <Field label="Título de la tarea">
        <input name="title" required maxLength={200} autoFocus />
      </Field>
      <Field label="Descripción">
        <textarea name="description" rows={3} />
      </Field>
      <div className="form-columns">
        <Field label="Responsable">
          <select name="agent" required>
            <option value="">Selecciona agente</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} · {a.role}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Prioridad">
          <select name="priority" defaultValue="2">
            <option value="1">1 · Alta</option>
            <option value="2">2 · Media</option>
            <option value="3">3 · Baja</option>
          </select>
        </Field>
      </div>
      <Field label="Presupuesto de tokens">
        <input
          name="budget_tokens"
          type="number"
          min="1"
          max="10000000"
          defaultValue={4000}
          required
        />
      </Field>
      <Field label="Criterios de aceptación">
        <textarea
          name="acceptance_criteria"
          rows={3}
          required
          placeholder="¿Qué debe entregarse para considerar completa esta tarea?"
        />
      </Field>
      <fieldset className="dependencies">
        <legend>Dependencias · opcional</legend>
        {tasks
          .filter((t) => t.project === project)
          .map((t) => (
            <label key={t.id}>
              <input type="checkbox" name="dependencies" value={t.id} />
              <span>{t.title}</span>
              <small>{statusLabel[t.status]}</small>
            </label>
          ))}
        {!tasks.some((t) => t.project === project) && (
          <p className="muted">No hay otras tareas en este proyecto.</p>
        )}
      </fieldset>
      {!projects.some((p) => p.status === "ACTIVE") && (
        <div className="note">
          Crea un proyecto activo antes de añadir tareas.
        </div>
      )}
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <button className="primary wide" disabled={busy || !project}>
        {busy ? "Creando…" : "Crear tarea"}
        <Plus size={16} />
      </button>
    </form>
  );
}
function TaskDetail({
  task,
  tasks,
  agents,
  projects,
  busy,
  error,
  save,
}: {
  task: Task;
  tasks: Task[];
  agents: Agent[];
  projects: Project[];
  busy: boolean;
  error: string;
  save: (body: unknown) => Promise<void>;
}) {
  const [next, setNext] = useState(""),
    [evidence, setEvidence] = useState(task.evidence);
  useEffect(() => {
    setNext("");
    setEvidence(task.evidence);
  }, [task.status, task.evidence]);
  return (
    <div className="modal-form">
      <div className="task-detail-heading">
        <h3>{task.title}</h3>
        <Badge status={task.status} />
      </div>
      <p className="muted">
        {projects.find((p) => p.id === task.project)?.name} ·{" "}
        {agents.find((a) => a.id === task.agent)?.name} ·{" "}
        {formatNumber(task.budget_tokens)} tokens
      </p>
      <p className="preserve">{task.description || "Sin descripción."}</p>
      <div className="detail-block">
        <strong>Criterios de aceptación</strong>
        <p className="preserve">{task.acceptance_criteria}</p>
      </div>
      <div className="detail-block">
        <strong>Dependencias</strong>
        {task.dependencies.length ? (
          task.dependencies.map((id) => {
            const t = tasks.find((item) => item.id === id);
            return (
              <p key={id}>
                {t?.title || id}{" "}
                <span className="muted">
                  · {t ? statusLabel[t.status] : "No disponible"}
                </span>
              </p>
            );
          })
        ) : (
          <p className="muted">Sin dependencias.</p>
        )}
      </div>
      {task.evidence && (
        <div className="detail-block">
          <strong>Evidencia registrada</strong>
          <p className="preserve">{task.evidence}</p>
        </div>
      )}
      {transitions[task.status]?.length > 0 && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save({ status: next, evidence });
          }}
        >
          <Field label="Cambiar estado">
            <select
              value={next}
              onChange={(e) => setNext(e.target.value)}
              required
            >
              <option value="">Selecciona una transición</option>
              {transitions[task.status].map((s) => (
                <option value={s} key={s}>
                  {statusLabel[s]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Evidencia de trabajo">
            <textarea
              value={evidence}
              onChange={(e) => setEvidence(e.target.value)}
              required={next === "COMPLETED"}
              rows={4}
              placeholder="Describe el resultado verificable; incluye referencias si corresponde."
            />
          </Field>
          <p className="form-help">
            Completar una tarea exige evidencia. El servidor valida las
            dependencias y cada transición.
          </p>
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          <button className="primary wide" disabled={busy || !next}>
            {busy ? "Actualizando…" : "Actualizar estado"}
          </button>
        </form>
      )}
      <small className="muted">Actualizada: {time(task.updated_at)}</small>
    </div>
  );
}

function AgentPanel({
  agent,
  projects,
  initialProject,
  executions,
  engines,
  close,
  mutate,
  busy,
  globalError,
  refresh,
}: {
  agent: Agent;
  projects: Project[];
  initialProject: string;
  executions: Execution[];
  engines: EngineConfiguration;
  close: () => void;
  mutate: Mutation;
  busy: boolean;
  globalError: string;
  refresh: () => Promise<void>;
}) {
  const [project, setProject] = useState(initialProject),
    [conversation, setConversation] = useState<Conversation | null>(null),
    [messages, setMessages] = useState<Message[]>([]),
    [draft, setDraft] = useState(""),
    [chatError, setChatError] = useState(""),
    [loading, setLoading] = useState(true),
    [sending, setSending] = useState(false),
    [autonomy, setAutonomy] = useState(agent.autonomy),
    [engine, setEngine] = useState<Engine>(agent.engine || "default"),
    [model, setModel] = useState(agent.model);
  const version = useRef(0),
    end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setAutonomy(agent.autonomy);
    setModel(agent.model);
    setEngine(agent.engine || "default");
  }, [agent.autonomy, agent.model, agent.engine]);
  useEffect(() => {
    const current = ++version.current;
    let fetching = false;
    setConversation(null);
    setMessages([]);
    setChatError("");
    setLoading(true);
    async function load() {
      if (fetching) return;
      fetching = true;
      try {
        const rows = await request<Conversation[]>(
          `conversations/?agent=${encodeURIComponent(agent.id)}${project ? `&project=${encodeURIComponent(project)}` : ""}`,
        );
        const found = rows.find((c) => c.project === (project || null));
        const history = found
          ? await request<Message[]>(`conversations/${found.id}/messages/`)
          : [];
        if (current === version.current) {
          setConversation(found || null);
          setMessages(history);
        }
      } catch (err) {
        if (current === version.current)
          setChatError(
            err instanceof Error
              ? err.message
              : "No se pudo cargar la conversación.",
          );
      } finally {
        fetching = false;
        if (current === version.current) setLoading(false);
      }
    }
    void load();
    const timer = setInterval(() => void load(), 4000);
    return () => {
      version.current++;
      clearInterval(timer);
    };
  }, [agent.id, project]);
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: "instant", block: "nearest" });
  }, [messages.length]);
  async function send(e: FormEvent) {
    e.preventDefault();
    if (!draft.trim() || sending) return;
    const current = version.current;
    setSending(true);
    setChatError("");
    try {
      const chat =
        conversation ||
        (await request<Conversation>("conversations/", "POST", {
          agent: agent.id,
          project: project || null,
        }));
      if (current !== version.current) return;
      setConversation(chat);
      await request(`conversations/${chat.id}/messages/`, "POST", {
        content: draft.trim(),
      });
      if (current !== version.current) return;
      setDraft("");
      setMessages(
        await request<Message[]>(`conversations/${chat.id}/messages/`),
      );
      await refresh();
    } catch (err) {
      if (current === version.current)
        setChatError(
          err instanceof Error ? err.message : "No se pudo enviar el mensaje.",
        );
    } finally {
      setSending(false);
    }
  }
  const activeExecution = executions.filter(
    (e) =>
      e.conversation === conversation?.id &&
      ["PENDING", "RUNNING"].includes(e.status),
  );
  const resolvedEngine = engine === "default" ? engines.default_engine : engine;
  const modelRequired = resolvedEngine === "opencode";
  const selectedEngine = engines.engines.find((item) => item.id === resolvedEngine);
  return (
    <Modal title={`Conversación con ${agent.name}`} close={close}>
      <div className="agent-panel">
        <div className="profile-header">
          <Avatar agent={agent} large />
          <div>
            <h3>{agent.name}</h3>
            <p>
              {agent.role} · {agent.department}
            </p>
            <Badge status={agent.status} />
          </div>
        </div>
        <p className="agent-personality">{agent.personality}</p>
        <details className="agent-settings">
          <summary>
            <Settings2 size={15} />
            Perfil y autonomía
          </summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void mutate(() =>
                request(`agents/${agent.id}/`, "PATCH", {
                  autonomy,
                  engine,
                  model: model.trim(),
                }),
              );
            }}
          >
            <Field label="Nivel de autonomía">
              <select
                value={autonomy}
                onChange={(e) => setAutonomy(Number(e.target.value) as 0 | 1)}
              >
                <option value="0">0 · Supervisión del CEO</option>
                <option value="1">1 · Consulta con IA</option>
              </select>
            </Field>
            <Field label="Motor de IA">
              <select value={engine} onChange={(e) => setEngine(e.target.value as Engine)}>
                <option value="default">Predeterminado del servidor · {engineLabel[engines.default_engine]}</option>
                <option value="codex">{engineLabel.codex}</option>
                <option value="claude">{engineLabel.claude}</option>
                <option value="opencode">{engineLabel.opencode}</option>
                <option value="api" disabled={!engines.api_allowed}>
                  {engineLabel.api}{!engines.api_allowed ? " · requiere habilitación del servidor" : ""}
                </option>
              </select>
            </Field>
            <Field label="Modelo del proveedor">
              <input
                value={model}
                onChange={(e) => setModel(e.target.value)}
                maxLength={100}
                required={modelRequired}
                pattern={resolvedEngine === "opencode" ? "[^/\\s]+/[^\\s]+" : undefined}
                placeholder={resolvedEngine === "opencode" ? "proveedor/modelo" : resolvedEngine === "api" ? "Predeterminado del servidor (opcional)" : "Predeterminado del CLI (opcional)"}
              />
            </Field>
            <p className="form-help">
              {resolvedEngine === "opencode"
                ? "Indica un proveedor/modelo con suscripción compatible en OpenCode. No utiliza tokens de Claude Pro."
                : resolvedEngine === "api"
                  ? "La API tiene facturación independiente y exige habilitación del servidor, clave y modelo."
                  : "Puedes dejar el modelo vacío para usar el predeterminado del CLI. Usa la sesión local de tu suscripción."}
              {selectedEngine && ` ${selectedEngine.detail}`}
              {" "}Solo consulta con IA. No hay cambio automático de proveedor.
            </p>
            {agent.last_result && (
              <div className="detail-block">
                <strong>Último resultado</strong>
                <p className="preserve">{agent.last_result}</p>
              </div>
            )}
            {globalError && (
              <p className="inline-error" role="alert">
                {globalError}
              </p>
            )}
            <button className="secondary" disabled={busy || (resolvedEngine === "api" && !engines.api_allowed)}>
              Guardar perfil
            </button>
          </form>
        </details>
        <Field label="Contexto del proyecto">
          <select
            value={project}
            disabled={sending}
            onChange={(e) => setProject(e.target.value)}
          >
            <option value="">Conversación general</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.status === "ARCHIVED" ? " · Archivado" : ""}
              </option>
            ))}
          </select>
        </Field>
        <div
          className="chat-messages"
          role="log"
          aria-label="Historial de conversación"
          aria-live="polite"
        >
          {loading ? (
            <p className="chat-loading">Cargando conversación…</p>
          ) : messages.length ? (
            messages.map((m) => (
              <article className={`message message-${m.role}`} key={m.id}>
                <div className="message-author">
                  {m.role === "user"
                    ? "Tú"
                    : m.role === "assistant"
                      ? agent.name
                      : "Sistema"}
                  <time dateTime={m.created_at}>{time(m.created_at)}</time>
                </div>
                <p>{m.content}</p>
                {m.execution && executions.find((ex) => ex.id === m.execution) && (
                  <ExecutionSource execution={executions.find((ex) => ex.id === m.execution)!} />
                )}
              </article>
            ))
          ) : (
            <Empty title={`Una conversación con ${agent.name.split(" ")[0]}`}>
              Comparte un objetivo o pide una recomendación. La respuesta
              requiere un proveedor configurado.
            </Empty>
          )}
          <div ref={end} />
        </div>
        {activeExecution.map((ex) => (
          <div className="chat-pending" role="status" key={ex.id}>
            <RefreshCw size={14} className="spin" />
            <span>
              {ex.status === "PENDING"
                ? "Solicitud en cola"
                : "Proveedor procesando respuesta"}
              <ExecutionSource execution={ex} />
            </span>
            <button
              className="text-button"
              disabled={busy}
              onClick={() =>
                void mutate(() =>
                  request(`executions/${ex.id}/cancel/`, "POST"),
                )
              }
            >
              Cancelar
            </button>
          </div>
        ))}
        {executions
          .filter(
            (ex) =>
              ex.conversation === conversation?.id && ex.status === "FAILED",
          )
          .slice(0, 1)
          .map((ex) => (
            <div className="error" role="status" key={ex.id}>
              Última ejecución fallida:{" "}
              {ex.error || "Revisa la configuración del proveedor."}
            </div>
          ))}
        {chatError && (
          <div className="error" role="alert">
            {chatError}
          </div>
        )}
        <form className="chat-composer" onSubmit={send}>
          <label className="sr-only" htmlFor="chat-message">
            Mensaje para {agent.name}
          </label>
          <textarea
            id="chat-message"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={12000}
            placeholder="Escribe una instrucción o pregunta…"
            rows={2}
            required
          />
          <button
            className="primary"
            aria-label="Enviar mensaje"
            disabled={sending || loading || !draft.trim()}
          >
            <Send size={17} />
          </button>
        </form>
        <p className="chat-disclaimer">
          Conversación persistida · Respuestas del proveedor real · Consulta
          cada 4 s
        </p>
      </div>
    </Modal>
  );
}

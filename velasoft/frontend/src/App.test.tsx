import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import App from "./App";

const project = {
  id: "p1",
  name: "Proyecto real",
  description: "Un objetivo persistido",
  status: "ACTIVE",
  budget_tokens: 5000,
  created_at: "2026-10-27T12:00:00Z",
};
const agent = {
  id: "a1",
  name: "Ada",
  role: "Ingeniería",
  department: "Tecnología",
  personality: "Precisa y colaborativa.",
  initials: "AD",
  color: "#80d5dc",
  status: "IDLE",
  autonomy: 0,
  model: "",
  current_task: null,
  project: null,
  last_result: null,
  execution_started_at: null,
};
function response(payload: unknown, status = 200) {
  return new Response(JSON.stringify(payload), { status });
}
function mockApi(authenticated = true) {
  return vi
    .fn()
    .mockImplementation(async (path: string, options: RequestInit = {}) => {
      if (path.endsWith("auth/csrf/")) return response({ csrfToken: "token" });
      if (path.endsWith("auth/me/"))
        return authenticated
          ? response({ id: "u1", username: "fundador" })
          : response({ detail: "No autenticado." }, 403);
      if (path.endsWith("dashboard/"))
        return response({
          projects_active: 1,
          tasks_completed: 0,
          tasks_pending: 0,
          agents_running: 0,
          blocked: 0,
          tokens_used: 0,
          cost_usd: null,
          activity: [],
        });
      if (path.endsWith("projects/") && options.method === "POST")
        return response(
          { ...project, name: JSON.parse(String(options.body)).name },
          201,
        );
      if (path.endsWith("projects/")) return response([project]);
      if (path.endsWith("engines/"))
        return response({
          default_engine: "codex",
          api_allowed: false,
          engines: [
            { id: "codex", name: "Codex", installed: true, authenticated: true,
              available: true, auth_mode: "subscription", detail: "Sesión ChatGPT detectada.", login_command: "codex login" },
            { id: "claude", name: "Claude Code", installed: true, authenticated: false,
              available: false, auth_mode: "none", detail: "Inicia sesión con tu suscripción.", login_command: "claude auth login" },
          ],
        });
      if (
        ["agents/", "tasks/", "integrations/", "executions/"].some((p) =>
          path.endsWith(p),
        )
      )
        return response([]);
      throw new Error(`Unexpected API path ${path}`);
    });
}
describe("centro de mando", () => {
  beforeEach(() => {
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });
  it("solicita login para una sesión no autenticada sin credenciales predeterminadas", async () => {
    vi.stubGlobal("fetch", mockApi(false));
    render(<App />);
    expect(
      await screen.findByRole("button", { name: /Iniciar sesión/ }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Contraseña")).toHaveValue("");
    expect(screen.queryByText("Todo bajo control.")).not.toBeInTheDocument();
  });
  it("presenta métricas del servidor y estado vacío sin actividad simulada", async () => {
    vi.stubGlobal("fetch", mockApi());
    render(<App />);
    expect(await screen.findByText("Proyecto real")).toBeInTheDocument();
    expect(screen.getByText("Tu historia empieza aquí")).toBeInTheDocument();
    expect(
      screen.getByText("Solo consumo informado por el proveedor"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("0 especialistas en el equipo"),
    ).toBeInTheDocument();
  });
  it("crea un proyecto con valores de formulario y presupuesto numérico", async () => {
    const fetch = mockApi();
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Nuevo proyecto" }));
    fireEvent.change(screen.getByLabelText("Nombre del proyecto"), {
      target: { value: "Sistema de ventas" },
    });
    fireEvent.change(screen.getByLabelText("Presupuesto total de tokens"), {
      target: { value: "12000" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Crear proyecto" }));
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        "/api/projects/",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            name: "Sistema de ventas",
            description: "",
            budget_tokens: 12000,
          }),
        }),
      ),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });
  it("mantiene abierta la edición y muestra validación cuando el servidor rechaza el proyecto", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) =>
      options?.method === "POST" && path.endsWith("projects/")
        ? response({ detail: "Presupuesto fuera de límite." }, 400)
        : original(path, options),
    );
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Nuevo proyecto" }));
    fireEvent.change(screen.getByLabelText("Nombre del proyecto"), {
      target: { value: "Prueba" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Crear proyecto" }));
    await waitFor(() =>
      expect(
        screen.getAllByText("Presupuesto fuera de límite.").length,
      ).toBeGreaterThan(0),
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByLabelText("Nombre del proyecto")).toHaveValue("Prueba");
  });
  it("muestra proyectos persistidos en la vista de proyectos", async () => {
    vi.stubGlobal("fetch", mockApi());
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Proyectos" }));
    expect(screen.getByText("Un objetivo persistido")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Editar" })).toBeInTheDocument();
  });
  it("abre un agente real y conserva el borrador ante proveedor no configurado", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path === "/api/agents/") return response([agent]);
      if (path.startsWith("/api/conversations/?")) return response([]);
      if (path === "/api/conversations/" && options?.method === "POST")
        return response(
          {
            id: "c1",
            agent: "a1",
            project: null,
            created_at: "2026-10-27T12:00:00Z",
          },
          201,
        );
      if (
        path === "/api/conversations/c1/messages/" &&
        options?.method === "POST"
      )
        return response({ detail: "Proveedor de IA no configurado." }, 503);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(
      screen.getByRole("button", {
        name: "Abrir perfil y conversación de Ada, Ingeniería, Disponible",
      }),
    );
    await screen.findByText("Una conversación con Ada");
    fireEvent.change(screen.getByLabelText("Mensaje para Ada"), {
      target: { value: "Analiza mi idea" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar mensaje" }));
    expect(
      await screen.findByText("Proveedor de IA no configurado."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Mensaje para Ada")).toHaveValue(
      "Analiza mi idea",
    );
    expect(screen.queryByText("Sistema")).not.toBeInTheDocument();
  });
  it("distingue credenciales configuradas de conexión verificada y consumo desconocido", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path.endsWith("integrations/"))
        return response([
          {
            id: "llm",
            name: "Proveedor de IA",
            connected: true,
            detail: "Credenciales configuradas, conexión no verificada.",
          },
        ]);
      if (path.endsWith("executions/"))
        return response([
          {
            id: "e1",
            agent: "a1",
            conversation: "c1",
            status: "FAILED",
            input_tokens: null,
            output_tokens: null,
            error: "Tiempo de espera agotado",
            created_at: "2026-10-27T12:00:00Z",
            started_at: null,
            finished_at: null,
          },
        ]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Configuración" }));
    expect(screen.getByText("Configurado · sin verificar")).toBeInTheDocument();
    expect(
      screen.getByText(/Consumo desconocido \/ pendiente/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Conectado")).not.toBeInTheDocument();
  });
  it("guarda el motor de suscripción por agente y permite borrar el modelo para usar el CLI", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path === "/api/agents/") return response([{ ...agent, model: "modelo-anterior" }]);
      if (path === "/api/agents/a1/" && options?.method === "PATCH") return response(agent);
      if (path.startsWith("/api/conversations/?")) return response([]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Abrir perfil y conversación de Ada, Ingeniería, Disponible" }));
    await screen.findByText("Una conversación con Ada");
    fireEvent.click(screen.getByText("Perfil y autonomía"));
    expect(screen.getByLabelText("Motor de IA")).toHaveValue("default");
    expect(screen.getByRole("option", { name: /API.*habilitación/ })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Motor de IA"), { target: { value: "claude" } });
    fireEvent.change(screen.getByLabelText("Modelo del proveedor"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar perfil" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledWith("/api/agents/a1/", expect.objectContaining({
      method: "PATCH", body: JSON.stringify({ autonomy: 0, engine: "claude", model: "" }),
    })));
  });
  it("explica la sesión local y muestra el motor inmutable de cada ejecución", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path.endsWith("executions/")) return response([{
        id: "e1", agent: "a1", conversation: "c1", engine: "claude", model: "",
        status: "COMPLETED", input_tokens: null, output_tokens: null, error: "",
        created_at: "2026-10-27T12:00:00Z", started_at: null, finished_at: null,
      }]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Configuración" }));
    expect(screen.getByText("Sesión detectada · inferencia sin verificar")).toBeInTheDocument();
    expect(screen.getByText("Falta iniciar sesión")).toBeInTheDocument();
    expect(screen.getByText("claude auth login")).toBeInTheDocument();
    expect(screen.getByText(/La cuota de tu suscripción/)).toBeInTheDocument();
    expect(screen.getByText("Motor: Claude Code · suscripción · Modelo predeterminado del CLI")).toBeInTheDocument();
    expect(screen.getByText(/Consumo desconocido \/ pendiente/)).toBeInTheDocument();
  });
  it("exige proveedor y modelo explícitos al seleccionar OpenCode", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path === "/api/agents/") return response([agent]);
      if (path.startsWith("/api/conversations/?")) return response([]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Abrir perfil y conversación de Ada, Ingeniería, Disponible" }));
    await screen.findByText("Una conversación con Ada");
    fireEvent.click(screen.getByText("Perfil y autonomía"));
    fireEvent.change(screen.getByLabelText("Motor de IA"), { target: { value: "opencode" } });
    expect(screen.getByLabelText("Modelo del proveedor")).toBeRequired();
    expect(screen.getByPlaceholderText("proveedor/modelo")).toBeInTheDocument();
  });
  it("reconoce una ejecución correcta histórica solo para su motor sin afirmar cuota actual", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path === "/api/engines/") return response({
        default_engine: "codex", api_allowed: false,
        engines: ["codex", "claude"].map((id) => ({
          id, name: id === "codex" ? "Codex" : "Claude Code", installed: true,
          authenticated: true, available: true, auth_mode: "subscription",
          detail: "Sesión detectada.", login_command: "",
        })),
      });
      if (path === "/api/executions/") return response([
        { id: "e1", agent: "a1", conversation: "c1", engine: "codex", model: "",
          status: "COMPLETED", input_tokens: 20, output_tokens: 10, error: "",
          created_at: "2026-10-27T12:00:00Z", started_at: null, finished_at: "2026-10-27T12:00:02Z" },
        { id: "e2", agent: "a1", conversation: "c1", engine: "claude", model: "",
          status: "FAILED", input_tokens: null, output_tokens: null, error: "Sin cuota",
          created_at: "2026-10-27T12:01:00Z", started_at: null, finished_at: null },
      ]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Configuración" }));
    expect(screen.getByText("Codex").closest(".engine-status")).toHaveTextContent("Sesión detectada · ejecución correcta registrada");
    expect(screen.getByText("Claude Code").closest(".engine-status")).toHaveTextContent("Sesión detectada · inferencia sin verificar");
    expect(screen.getByText(/La cuota de tu suscripción/)).toHaveTextContent("no confirma cuota ni acceso al modelo");
  });
  it("ofrece API únicamente cuando el servidor la habilita expresamente", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path === "/api/engines/") return response({ default_engine: "codex", api_allowed: true, engines: [] });
      if (path === "/api/agents/") return response([agent]);
      if (path.startsWith("/api/conversations/?")) return response([]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Abrir perfil y conversación de Ada, Ingeniería, Disponible" }));
    await screen.findByText("Una conversación con Ada");
    fireEvent.click(screen.getByText("Perfil y autonomía"));
    expect(screen.getByRole("option", { name: "API · facturación independiente" })).toBeEnabled();
    fireEvent.change(screen.getByLabelText("Motor de IA"), { target: { value: "api" } });
    expect(screen.getByText(/La API tiene facturación independiente/)).toBeInTheDocument();
    expect(screen.getByLabelText("Modelo del proveedor")).not.toBeRequired();
  });
  it("conserva el motor histórico de la respuesta aunque el agente cambie de motor", async () => {
    const fetch = mockApi();
    const original = fetch.getMockImplementation()!;
    fetch.mockImplementation(async (path, options) => {
      if (path === "/api/agents/") return response([{ ...agent, engine: "codex" }]);
      if (path.startsWith("/api/conversations/?")) return response([{ id: "c1", agent: "a1", project: null }]);
      if (path === "/api/conversations/c1/messages/") return response([{
        id: "m1", role: "assistant", content: "Resultado guardado", execution: "e1", created_at: "2026-10-27T12:00:00Z",
      }]);
      if (path === "/api/executions/") return response([{
        id: "e1", agent: "a1", conversation: "c1", engine: "claude", model: "modelo-histórico",
        status: "COMPLETED", input_tokens: null, output_tokens: null, error: "",
        created_at: "2026-10-27T12:00:00Z", started_at: null, finished_at: null,
      }]);
      return original(path, options);
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    await screen.findByText("Proyecto real");
    fireEvent.click(screen.getByRole("button", { name: "Abrir perfil y conversación de Ada, Ingeniería, Disponible" }));
    await screen.findByText("Resultado guardado");
    expect(screen.getByText("Motor: Claude Code · suscripción · modelo-histórico")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Perfil y autonomía"));
    expect(screen.getByLabelText("Motor de IA")).toHaveValue("codex");
  });
});

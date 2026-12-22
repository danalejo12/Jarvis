export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
let csrfToken = "";
export async function csrf() {
  const result = await request<{ csrfToken: string }>("auth/csrf/");
  csrfToken = result.csrfToken;
}
export async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const unsafe = !["GET", "HEAD", "OPTIONS"].includes(method);
  if (unsafe && !csrfToken) await csrf();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch(`/api/${path}`, {
      method,
      credentials: "same-origin",
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(unsafe ? { "X-CSRFToken": csrfToken } : {}),
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
    let payload;
    try {
      payload = await response.json();
    } catch (error) {
      // A proxy may return HTML; interrupted streams must remain failures.
      if (controller.signal.aborted || !(error instanceof SyntaxError)) {
        throw error;
      }
      payload = null;
    }
    if (!response.ok) {
      const message =
        payload?.detail ||
        (payload
          ? JSON.stringify(payload)
          : `El servidor respondió ${response.status}.`);
      throw new ApiError(message, response.status);
    }
    return payload as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted
        ? "El servidor tardó demasiado en responder. Actualiza para comprobar el resultado."
        : "No se pudo conectar con el servidor. Revisa que esté en ejecución.",
      0,
    );
  } finally {
    clearTimeout(timeout);
  }
}
export async function login(username: string, password: string) {
  const result = await request<import("./types").User>("auth/login/", "POST", {
    username,
    password,
  });
  await csrf(); // Django rotates the session's CSRF token after authentication.
  return result;
}
export const statusLabel: Record<string, string> = {
  IDLE: "Disponible",
  QUEUED: "En cola",
  ERROR: "Error",
  PENDING: "Pendiente",
  READY: "Lista",
  RUNNING: "En ejecución",
  REVIEW: "En revisión",
  COMPLETED: "Completada",
  BLOCKED: "Bloqueada",
  FAILED: "Fallida",
  CANCELLED: "Cancelada",
  WAITING_APPROVAL: "Espera aprobación",
};
export const transitions: Record<string, string[]> = {
  PENDING: ["READY", "BLOCKED", "CANCELLED", "WAITING_APPROVAL"],
  READY: ["RUNNING", "BLOCKED", "CANCELLED", "WAITING_APPROVAL"],
  RUNNING: ["REVIEW", "BLOCKED", "FAILED", "CANCELLED", "WAITING_APPROVAL"],
  REVIEW: ["COMPLETED", "RUNNING", "BLOCKED", "WAITING_APPROVAL"],
  BLOCKED: ["READY", "CANCELLED"],
  FAILED: ["READY", "CANCELLED"],
  WAITING_APPROVAL: ["READY", "CANCELLED"],
  COMPLETED: [],
  CANCELLED: [],
};
export function formatNumber(value: number) {
  return new Intl.NumberFormat("es-CO").format(value);
}
export function time(value: string | null) {
  return value
    ? new Intl.DateTimeFormat("es-CO", {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(value))
    : "Sin registro";
}

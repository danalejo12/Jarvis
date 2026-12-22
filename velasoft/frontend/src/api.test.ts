import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("cliente API con sesiones", () => {
  beforeEach(() => {
    vi.resetModules();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
  it("obtiene CSRF antes de una escritura e incluye la cookie de sesión", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ csrfToken: "token-session" })),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ id: "p1" }), { status: 201 }),
      );
    vi.stubGlobal("fetch", fetch);
    const { request } = await import("./api");
    await request("projects/", "POST", { name: "Producto" });
    expect(fetch).toHaveBeenNthCalledWith(
      1,
      "/api/auth/csrf/",
      expect.objectContaining({ method: "GET", credentials: "same-origin" }),
    );
    expect(fetch).toHaveBeenNthCalledWith(
      2,
      "/api/projects/",
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({ "X-CSRFToken": "token-session" }),
        body: '{"name":"Producto"}',
        credentials: "same-origin",
      }),
    );
  });
  it("renueva el token CSRF después del login para la siguiente escritura", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ csrfToken: "before" })),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ id: "1", username: "ceo" })),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ csrfToken: "after" })),
      )
      .mockResolvedValueOnce(new Response("{}"));
    vi.stubGlobal("fetch", fetch);
    const { login, request } = await import("./api");
    await login("ceo", "a-private-password");
    await request("projects/", "POST", { name: "Nuevo" });
    expect(fetch).toHaveBeenNthCalledWith(
      4,
      "/api/projects/",
      expect.objectContaining({
        headers: expect.objectContaining({ "X-CSRFToken": "after" }),
      }),
    );
  });
  it("conserva el error real 503 del proveedor sin generar una respuesta ficticia", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ csrfToken: "t" })))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Proveedor no configurado." }), {
          status: 503,
        }),
      );
    vi.stubGlobal("fetch", fetch);
    const { request } = await import("./api");
    await expect(
      request("conversations/c/messages/", "POST", { content: "Hola" }),
    ).rejects.toMatchObject({
      status: 503,
      message: "Proveedor no configurado.",
    });
  });
  it("propaga la validación de evidencia del servidor al completar una tarea", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ csrfToken: "t" })))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Completar exige evidencia." }), {
          status: 400,
        }),
      );
    vi.stubGlobal("fetch", fetch);
    const { request } = await import("./api");
    await expect(
      request("tasks/t/", "PATCH", { status: "COMPLETED" }),
    ).rejects.toMatchObject({
      status: 400,
      message: "Completar exige evidencia.",
    });
  });
  it("muestra un error legible si un proxy devuelve HTML", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(new Response("<html>Error</html>", { status: 502 })),
    );
    const { request } = await import("./api");
    await expect(request("dashboard/")).rejects.toMatchObject({
      status: 502,
      message: "El servidor respondió 502.",
    });
  });
  it("mantiene el límite de tiempo mientras recibe el cuerpo después de las cabeceras", async () => {
    vi.useFakeTimers();
    let signal: AbortSignal;
    const json = vi.fn(
      () =>
        new Promise((_resolve, reject) => {
          signal.addEventListener(
            "abort",
            () => reject(new DOMException("Body aborted", "AbortError")),
            { once: true },
          );
        }),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn((_path: string, options: RequestInit) => {
        signal = options.signal as AbortSignal;
        return Promise.resolve({ ok: true, status: 200, json });
      }),
    );
    const { request } = await import("./api");
    const pending = request("dashboard/");
    const rejected = expect(pending).rejects.toMatchObject({
      status: 0,
      message:
        "El servidor tardó demasiado en responder. Actualiza para comprobar el resultado.",
    });
    await Promise.resolve();
    expect(json).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(20000);
    await rejected;
  });
  it("no convierte un cuerpo JSON abortado en una respuesta correcta vacía", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: vi
          .fn()
          .mockRejectedValue(new DOMException("Body aborted", "AbortError")),
      }),
    );
    const { request } = await import("./api");
    await expect(request("dashboard/")).rejects.toMatchObject({
      status: 0,
      message:
        "No se pudo conectar con el servidor. Revisa que esté en ejecución.",
    });
  });
});

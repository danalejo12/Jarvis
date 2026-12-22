/* whatsapp/bridge.js — Puente WhatsApp real (Baileys) para JARVIS.
 *
 * Etapa 3 (Second Brain 5.0): levanta una sesión de WhatsApp Web propia con
 * @whiskeysockets/baileys. La sesión se vincula UNA sola vez escaneando el
 * QR (GET /qr) con el teléfono; el estado queda guardado en `auth/` y las
 * siguientes veces arranca ya conectado.
 *
 * JARVIS (Python) habla con este proceso por HTTP local; la envoltura de
 * todas las respuestas es consistente: `{ ok: true, data }` o
 * `{ ok: false, error }`.
 *
 *   GET  /status    → { stage, connected, phone, bufferLen, uptimeMs }
 *   GET  /qr        → { stage, qr }                       (qr: string o null)
 *   GET  /messages  → { messages: [...] }                 (buffer reciente)
 *   POST /send      → { id: <messageId> }   body: { to, text }
 *   POST /logout    → { }                                (desvincula sesión)
 *   GET  /health    → { healthy }
 */
"use strict";

const http = require("http");
const path = require("path");
const {
  makeWASocket,
  useMultiFileAuthState,
  fetchLatestBaileysVersion,
  DisconnectReason,
  BufferJSON,
} = require("@whiskeysockets/baileys");
const pino = require("pino");
const { normalizeJid, messageAction, sendFile } = require("./operations");
const { prepareAuthDir, saveCreds } = require("./auth-store");

const PORT = parseInt(process.env.PORT || "8650", 10);
const BRIDGE_TOKEN = process.env.WHATSAPP_BRIDGE_TOKEN || "";
const AUTH_DIR = process.env.AUTH_DIR || path.join(__dirname, "auth");
const MAX_BUFFER = 200;
const RECONNECT_DELAY_MS = 5000;
const FAILED_DELAY_MS = 15000;
const logger = pino({ level: "silent" });

let socket = null;
let stage = "idle"; // starting | waiting_for_scan | connected | reconnecting | logged_out | failed
let qrCode = null;
let phone = null;
let incoming = [];
const startedAt = Date.now();
let restartTimer = null;

function extractText(message) {
  if (!message) return "";
  const m = message.message || {};
  if (m.conversation) return m.conversation;
  if (m.extendedTextMessage && m.extendedTextMessage.text) return m.extendedTextMessage.text;
  if (m.imageMessage && m.imageMessage.caption) return m.imageMessage.caption;
  if (m.videoMessage && m.videoMessage.caption) return m.videoMessage.caption;
  if (m.documentMessage && m.documentMessage.caption) return m.documentMessage.caption;
  return "";
}

function pushIncoming(msg) {
  const item = {
    id: (msg.key && msg.key.id) || "",
    from: (msg.key && msg.key.remoteJid) || "",
    fromMe: Boolean(msg.key && msg.key.fromMe),
    text: extractText(msg),
    participant: (msg.key && msg.key.participant) || "",
    name: msg.pushName || "",
    timestamp: msg.messageTimestamp || Date.now(),
  };
  const existing = incoming.findIndex((m) => m.id === item.id && m.from === item.from);
  if (existing >= 0) incoming[existing] = item;
  else incoming.push(item);
  if (incoming.length > MAX_BUFFER) incoming.splice(0, incoming.length - MAX_BUFFER);
}

function planRestart(delayMs) {
  clearTimeout(restartTimer);
  restartTimer = setTimeout(startWhatsApp, delayMs);
}

function startWhatsApp() {
  clearTimeout(restartTimer);
  stage = "starting";
  qrCode = null;

  Promise.resolve()
    .then(() => {
      prepareAuthDir(AUTH_DIR);
      return useMultiFileAuthState(AUTH_DIR);
    })
    .then(async ({ state }) => {
      const { version } = await fetchLatestBaileysVersion();
      socket = makeWASocket({
        version,
        auth: state,
        logger,
        printQRInTerminal: false,
        browser: ["JARVIS (Second Brain 5.0)", "Chrome", "5.0"],
      });

      socket.ev.on("creds.update", () => {
        // Un fallo puntual (antivirus) no debe tumbar el puente: la versión
        // anterior sigue intacta y la siguiente actualización lo reintenta.
        try { saveCreds(AUTH_DIR, state.creds, BufferJSON && BufferJSON.replacer); } catch { /* se conserva la anterior */ }
      });

      socket.ev.on("connection.update", (update) => {
        const { connection, lastDisconnect, qr } = update;
        if (qr) {
          qrCode = qr;
          stage = "waiting_for_scan";
        }
        if (connection === "open") {
          qrCode = null;
          stage = "connected";
          const rawId = socket.user && socket.user.id ? String(socket.user.id) : "";
          phone = rawId.split(":")[0].replace(/[^0-9]/g, "") || null;
        }
        if (connection === "close") {
          const statusCode =
            lastDisconnect && lastDisconnect.error && lastDisconnect.error.output
              ? lastDisconnect.error.output.statusCode
              : null;
          if (statusCode === DisconnectReason.loggedOut) {
            stage = "logged_out";
          } else {
            stage = "reconnecting";
            planRestart(RECONNECT_DELAY_MS);
          }
        }
      });

      socket.ev.on("messages.upsert", ({ messages }) => {
        for (const msg of messages || []) pushIncoming(msg);
      });
    })
    .catch(() => {
      stage = "failed";
      planRestart(FAILED_DELAY_MS);
    });
}

function sendJson(res, code, body) {
  const payload = JSON.stringify(body);
  res.writeHead(code, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(payload),
  });
  res.end(payload);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let raw = "";
    req.on("data", (chunk) => {
      raw += chunk;
      if (raw.length > 26 * 1024 * 1024) {
        reject(new Error("body demasiado grande"));
        req.destroy();
      }
    });
    req.on("end", () => {
      try {
        resolve(raw ? JSON.parse(raw) : {});
      } catch (err) {
        reject(err);
      }
    });
    req.on("error", reject);
  });
}

async function handleSend(res, body) {
  let to;
  try { to = normalizeJid(body && body.to); }
  catch (error) { return sendJson(res, 400, { ok: false, error: error.message }); }
  const text = String((body && body.text) || "").trim();
  if (!to) return sendJson(res, 400, { ok: false, error: "falta el campo 'to'." });
  if (!text) return sendJson(res, 400, { ok: false, error: "falta el campo 'text'." });
  if (!socket || stage !== "connected") {
    return sendJson(res, 409, { ok: false, error: "whatsapp no conectado (escaneá el QR primero)." });
  }
  try {
    const sent = await socket.sendMessage(to, { text });
    const id = sent && sent.key && sent.key.id ? sent.key.id : "";
    if (!id) throw new Error("WhatsApp no confirmó un ID de envío.");
    pushIncoming({ ...sent, message: { conversation: text } });
    return sendJson(res, 200, { ok: true, data: { id } });
  } catch (err) {
    return sendJson(res, 500, { ok: false, error: String((err && err.message) || err) });
  }
}

async function dispatch(req, res) {
  if (!BRIDGE_TOKEN || req.headers.authorization !== "Bearer " + BRIDGE_TOKEN || req.headers.origin) {
    return sendJson(res, 403, { ok: false, error: "Acceso al puente no autorizado." });
  }
  const url = new URL(req.url, "http://localhost");
  const pathname = url.pathname;
  const method = req.method;

  if (method === "GET" && pathname === "/health") {
    return sendJson(res, 200, { ok: true, data: { healthy: socket !== null } });
  }
  if (method === "GET" && pathname === "/status") {
    return sendJson(res, 200, {
      ok: true,
      data: {
        healthy: true, // HTTP bridge alive; "connected" separately reports the WhatsApp session.
        stage,
        connected: stage === "connected",
        phone,
        bufferLen: incoming.length,
        uptimeMs: Date.now() - startedAt,
      },
    });
  }
  if (method === "GET" && pathname === "/qr") {
    return sendJson(res, 200, { ok: true, data: { stage, qr: qrCode } });
  }
  if (method === "GET" && pathname === "/messages") {
    return sendJson(res, 200, { ok: true, data: { messages: incoming } });
  }
  if (method === "POST" && pathname === "/send") {
    let body;
    try {
      body = await readBody(req);
    } catch (err) {
      return sendJson(res, 400, { ok: false, error: "JSON inválido en el body." });
    }
    return handleSend(res, body);
  }
  if (method === "POST" && ["/message-action", "/send-file"].includes(pathname)) {
    if (!socket || stage !== "connected") return sendJson(res, 409, { ok: false, error: "WhatsApp no conectado." });
    try {
      const body = await readBody(req);
      const data = pathname === "/message-action" ? await messageAction(socket, incoming, body) : await sendFile(socket, body);
      if (pathname === "/send-file") pushIncoming({ key: { remoteJid: normalizeJid(body.to), id: data.id, fromMe: true },
                                                   message: { conversation: "[archivo] " + String(body.caption || "") } });
      return sendJson(res, 200, { ok: true, data });
    } catch (error) {
      return sendJson(res, 400, { ok: false, error: String(error.message || "Operación fallida.") });
    }
  }
  if (method === "POST" && pathname === "/logout") {
    if (socket) {
      try {
        socket.end(undefined);
      } catch (err) {
        // el socket ya no existe: nada que desvincular
      }
    }
    stage = "logged_out";
    qrCode = null;
    return sendJson(res, 200, { ok: true, data: {} });
  }
  return sendJson(res, 404, { ok: false, error: "ruta no encontrada." });
}

http
  .createServer((req, res) => dispatch(req, res).catch(() => {
    if (!res.headersSent) sendJson(res, 500, { ok: false, error: "Error interno del puente." });
  }))
  .listen(PORT, "127.0.0.1", () => {
    startWhatsApp();
  });

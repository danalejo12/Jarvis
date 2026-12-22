"use strict";
// The real HTTP server, with a fake Baileys socket: no phone session/network.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const http = require("node:http");

async function startBridge() {
  let server;
  const handlers = {};
  const source = fs.readFileSync(path.join(__dirname, "bridge.js"), "utf8");
  const fakeSocket = {
    user: { id: "573001234567:1@s.whatsapp.net" },
    ev: { on(name, callback) { handlers[name] = callback; } },
    async sendMessage(to, content) { return { key: { id: "message-1", remoteJid: to, fromMe: true }, message: { conversation: content.text || "" } }; },
    async readMessages() {},
  };
  vm.runInNewContext(source, {
    require(name) {
      if (name === "http") return { createServer(handler) { server = http.createServer(handler); return server; } };
      if (name === "@whiskeysockets/baileys") return {
        makeWASocket: () => fakeSocket,
        useMultiFileAuthState: async () => ({ state: {}, saveCreds() {} }),
        fetchLatestBaileysVersion: async () => ({ version: [1, 2, 3] }),
        DisconnectReason: { loggedOut: 401 },
      };
      if (name === "pino") return () => ({});
      return require(name);
    },
    process: { env: { PORT: "0", WHATSAPP_BRIDGE_TOKEN: "fixture-token" } },
    __dirname, Buffer, URL, setTimeout, clearTimeout, console,
  }, { filename: "bridge.js" });
  await new Promise((resolve) => server.once("listening", resolve));
  await new Promise((resolve) => setImmediate(resolve));
  const url = "http://127.0.0.1:" + server.address().port;
  return { server, handlers, url };
}

test("bridge is healthy before a phone is linked and rejects unauthenticated requests", async () => {
  const { server, url } = await startBridge();
  try {
    assert.equal((await fetch(url + "/status")).status, 403);
    const response = await fetch(url + "/status", { headers: { Authorization: "Bearer fixture-token" } });
    const body = await response.json();
    assert.equal(body.data.healthy, true);
    assert.equal(body.data.connected, false);
    assert.equal((await fetch(url + "/status", { headers: { Authorization: "Bearer fixture-token", Origin: "https://external.invalid" } })).status, 403);
  } finally { await new Promise((resolve) => server.close(resolve)); }
});

test("HTTP send produces a provider ID and only own known messages can be edited", async () => {
  const { server, handlers, url } = await startBridge();
  try {
    handlers["connection.update"]({ connection: "open" });
    const headers = { Authorization: "Bearer fixture-token", "Content-Type": "application/json" };
    let response = await fetch(url + "/send", { method: "POST", headers, body: JSON.stringify({ to: "573001234567", text: "Original" }) });
    assert.equal((await response.json()).data.id, "message-1");
    response = await fetch(url + "/message-action", { method: "POST", headers, body: JSON.stringify({ to: "573001234567", id: "message-1", action: "edit", text: "Updated" }) });
    assert.equal(response.status, 200);
    const messages = await (await fetch(url + "/messages", { headers })).json();
    assert.equal(messages.data.messages[0].text, "Updated");
    response = await fetch(url + "/message-action", { method: "POST", headers, body: JSON.stringify({ to: "573001234567", id: "invented", action: "delete" }) });
    assert.equal(response.status, 400);
  } finally { await new Promise((resolve) => server.close(resolve)); }
});

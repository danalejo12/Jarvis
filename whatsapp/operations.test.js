"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { normalizeJid, messageAction, sendFile } = require("./operations");

test("normalizes international numbers and rejects arbitrary URLs", () => {
  assert.equal(normalizeJid("+57 300 123 4567"), "573001234567@s.whatsapp.net");
  assert.equal(normalizeJid("123-456@g.us"), "123-456@g.us");
  assert.throws(() => normalizeJid("https://evil.invalid"));
  assert.throws(() => normalizeJid("someone@example.com"));
});

function fixture(fromMe = true) {
  const calls = [];
  const socket = {
    async sendMessage(to, body) { calls.push({ to, body }); return { key: { id: "accepted" } }; },
    async readMessages(keys) { calls.push({ keys }); },
  };
  const messages = [{ id: "original", from: "573001234567@s.whatsapp.net", fromMe, text: "Old" }];
  return { socket, messages, calls };
}

test("edits own known messages using the original provider key", async () => {
  const f = fixture();
  const result = await messageAction(f.socket, f.messages, { to: "573001234567", id: "original", action: "edit", text: "New" });
  assert.equal(result.id, "accepted");
  assert.equal(f.calls[0].body.edit.id, "original");
  assert.equal(f.calls[0].body.edit.fromMe, true);
  assert.equal(f.messages[0].text, "New");
});

test("cannot edit or delete somebody else's messages", async () => {
  const f = fixture(false);
  for (const action of ["edit", "delete"]) {
    await assert.rejects(messageAction(f.socket, f.messages, { to: "573001234567", id: "original", action, text: "New" }), /propios/);
  }
  assert.equal(f.calls.length, 0);
});

test("cannot modify an unknown message or a different chat", async () => {
  const f = fixture();
  await assert.rejects(messageAction(f.socket, f.messages, { to: "573001234568", id: "original", action: "delete" }), /no encontrado/);
  assert.equal(f.calls.length, 0);
});

test("read receipts use incoming key and provider rejection keeps cache unchanged", async () => {
  const f = fixture(false);
  await messageAction(f.socket, f.messages, { to: "573001234567", id: "original", action: "read" });
  assert.equal(f.calls[0].keys[0].fromMe, false);
  const own = fixture();
  own.socket.sendMessage = async () => { throw new Error("Too old"); };
  await assert.rejects(messageAction(own.socket, own.messages, { to: "573001234567", id: "original", action: "edit", text: "New" }), /Too old/);
  assert.equal(own.messages[0].text, "Old");
});

test("file send passes bytes, not a disk path or remote URL", async () => {
  const f = fixture();
  const result = await sendFile(f.socket, { to: "573001234567", data: Buffer.from("Report").toString("base64"), filename: "report.pdf", mimetype: "application/pdf" });
  assert.equal(result.id, "accepted");
  assert.equal(f.calls[0].body.document.toString(), "Report");
  assert.equal(f.calls[0].body.fileName, "report.pdf");
});

test("no positive acknowledgement is reported as failure", async () => {
  const f = fixture();
  f.socket.sendMessage = async () => undefined;
  await assert.rejects(sendFile(f.socket, { to: "573001234567", data: "SGk=", filename: "file.txt" }), /no confirmó/);
  assert.equal(f.messages[0].text, "Old");
});

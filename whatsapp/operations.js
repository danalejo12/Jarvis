"use strict";

function normalizeJid(raw) {
  const target = String(raw || "").trim();
  if (/^[0-9-]+@(s\.whatsapp\.net|g\.us|lid)$/.test(target)) return target;
  const number = target.replace(/^\+/, "").replace(/[\s()-]/g, "");
  if (/^[0-9]{6,20}$/.test(number)) return number + "@s.whatsapp.net";
  throw new Error("Destinatario inválido: usa número internacional o JID observado en mensajes.");
}

async function messageAction(socket, messages, body) {
  const to = normalizeJid(body.to);
  const message = messages.find((m) => m.id === body.id && m.from === to);
  if (!message) throw new Error("Mensaje no encontrado en el buffer de esta sesión.");
  const key = { id: message.id, remoteJid: message.from, fromMe: message.fromMe };
  if (message.participant) key.participant = message.participant;
  if (body.action === "read") {
    if (message.fromMe) throw new Error("Solo se marca leído un mensaje recibido.");
    await socket.readMessages([key]);
    return { id: message.id, action: "read" };
  }
  if (!message.fromMe) throw new Error("Solo se permite editar o borrar mensajes propios.");
  let sent;
  if (body.action === "edit") {
    const text = String(body.text || "").trim();
    if (!text || text.length > 16000) throw new Error("Texto vacío o superior a 16000 caracteres.");
    sent = await socket.sendMessage(to, { text, edit: key });
  } else if (body.action === "delete") {
    sent = await socket.sendMessage(to, { delete: key });
  } else {
    throw new Error("Acción de mensaje inválida.");
  }
  if (!sent || !sent.key || !sent.key.id) throw new Error("WhatsApp no confirmó la operación.");
  // Cache only after the provider accepted it. Delivery is a separate event.
  if (body.action === "edit") message.text = String(body.text).trim();
  if (body.action === "delete") message.text = "[eliminación solicitada]";
  return { id: sent.key.id, originalId: message.id, action: body.action };
}

async function sendFile(socket, body) {
  const to = normalizeJid(body.to);
  if (typeof body.data !== "string" || !/^[A-Za-z0-9+/]*={0,2}$/.test(body.data)) throw new Error("Adjunto base64 inválido.");
  const data = Buffer.from(body.data, "base64");
  if (!data.length || data.length > 18 * 1024 * 1024) throw new Error("Adjunto vacío o superior a 18 MB.");
  const filename = String(body.filename || "archivo").replace(/[\\/\r\n]/g, "_").slice(0, 200);
  const mime = String(body.mimetype || "application/octet-stream");
  if (!/^[\w.+-]+\/[\w.+-]+$/.test(mime)) throw new Error("MIME inválido.");
  const sent = await socket.sendMessage(to, {
    document: data, fileName: filename, mimetype: mime,
    caption: String(body.caption || "").slice(0, 16000),
  });
  if (!sent || !sent.key || !sent.key.id) throw new Error("WhatsApp no confirmó el envío.");
  return { id: sent.key.id };
}

module.exports = { normalizeJid, messageAction, sendFile };

"use strict";
// La sesión de WhatsApp vive en creds.json. Baileys lo reescribe in situ: un
// corte a mitad deja el archivo vacío y obliga a escanear el QR otra vez.
const fs = require("node:fs");
const path = require("node:path");

const CREDS = "creds.json";
const BACKUP = "creds.json.bak";

function isUsable(file) {
  try {
    const creds = JSON.parse(fs.readFileSync(file, "utf8"));
    return Boolean(creds && typeof creds === "object" && creds.noiseKey);
  } catch {
    return false;
  }
}

function writeAtomic(file, text) {
  const temporary = file + ".tmp";
  const handle = fs.openSync(temporary, "w");
  try {
    fs.writeFileSync(handle, text);
    fs.fsyncSync(handle);
  } finally {
    fs.closeSync(handle);
  }
  fs.renameSync(temporary, file);
}

function saveCreds(dir, creds, replacer) {
  const text = JSON.stringify(creds, replacer);
  writeAtomic(path.join(dir, CREDS), text);
  writeAtomic(path.join(dir, BACKUP), text);
}

// "ok" | "new" | "restored" | "archived". Nunca borra: una sesión irrecuperable
// se aparta entera, porque sus claves no sirven con una vinculación nueva.
function prepareAuthDir(dir, now = Date.now()) {
  const creds = path.join(dir, CREDS);
  if (isUsable(creds)) return "ok";
  if (isUsable(path.join(dir, BACKUP))) {
    writeAtomic(creds, fs.readFileSync(path.join(dir, BACKUP), "utf8"));
    return "restored";
  }
  if (!fs.existsSync(creds)) return "new";
  fs.renameSync(dir, `${dir}-perdida-${now}`);
  return "archived";
}

module.exports = { prepareAuthDir, saveCreds };

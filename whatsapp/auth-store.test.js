"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { prepareAuthDir, saveCreds } = require("./auth-store");

const good = { noiseKey: { private: "x" }, me: { id: "1" } };
function folder() {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "wa-")), "auth");
  fs.mkdirSync(dir);
  return dir;
}

test("a truncated session is restored from the backup", () => {
  const dir = folder();
  saveCreds(dir, good);
  fs.writeFileSync(path.join(dir, "creds.json"), "");
  assert.equal(prepareAuthDir(dir), "restored");
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, "creds.json"), "utf8")), good);
  assert.equal(prepareAuthDir(dir), "ok");
});

test("an unrecoverable session is set aside, never deleted", () => {
  const dir = folder();
  fs.writeFileSync(path.join(dir, "creds.json"), "");
  fs.writeFileSync(path.join(dir, "pre-key-1.json"), "{}");
  assert.equal(prepareAuthDir(dir, 7), "archived");
  assert.equal(fs.existsSync(dir), false);
  assert.equal(fs.existsSync(`${dir}-perdida-7/pre-key-1.json`), true);
});

test("first run and temporary files are handled", () => {
  const dir = folder();
  assert.equal(prepareAuthDir(dir), "new");
  assert.equal(prepareAuthDir(path.join(dir, "missing")), "new");
  saveCreds(dir, good);
  assert.deepEqual(fs.readdirSync(dir).sort(), ["creds.json", "creds.json.bak"]);
});

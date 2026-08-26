/*
 * Verificación del renderer 3D de la Knowledge Galaxy.
 *
 * OPCIONAL — requiere Node y NO forma parte de la suite de pytest. JARVIS no
 * depende de Node para nada: este script existe porque los tests de Python
 * (`tests/test_galaxy_ui_wiring.py`) verifican la ESTRUCTURA del renderer
 * (que exista la proyección, el descarte de lo que queda detrás de la cámara,
 * el orden del pintor) pero no pueden ejecutar su matemática.
 *
 * Acá se carga `galaxy.js` en un DOM mínimo, se le da un snapshot real del
 * grafo y se corren 260 frames de simulación, comprobando que:
 *   - toda coordenada proyectada es finita (nada de NaN por división por cero)
 *   - todo radio es positivo
 *   - los nodos caen dentro del viewport
 *   - ningún par termina colapsado en la misma posición
 *
 * Uso:
 *   python scripts/dump_galaxy_snapshot.py > /tmp/snapshot.json
 *   node scripts/verify_galaxy_render.js /tmp/snapshot.json
 */
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const snapshotPath = process.argv[2] || "/tmp/snapshot.json";
if (!fs.existsSync(snapshotPath)) {
  console.error(`No existe el snapshot: ${snapshotPath}`);
  console.error("Generalo con: python scripts/dump_galaxy_snapshot.py > /tmp/snapshot.json");
  process.exit(2);
}
const snapshot = JSON.parse(fs.readFileSync(snapshotPath, "utf8"));

const VIEWPORT = { width: 960, height: 640 };
const arcs = [];
const lines = [];

const ctx = {
  clearRect() {}, fillRect() {}, beginPath() {}, closePath() {},
  arc(x, y, r) { arcs.push({ x, y, r }); },
  fill() {}, stroke() {},
  moveTo(x, y) { this._m = { x, y }; },
  lineTo(x, y) { lines.push({ from: this._m, to: { x, y } }); },
  fillText() {}, setTransform() {},
  set font(v) {}, set fillStyle(v) {}, set strokeStyle(v) {},
  set lineWidth(v) {}, set textAlign(v) {},
};

const canvas = {
  addEventListener() {}, style: {}, width: 0, height: 0,
  getContext: () => ctx,
  parentElement: { getBoundingClientRect: () => ({ ...VIEWPORT }) },
};

const stub = () => ({
  addEventListener() {},
  classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
  style: { setProperty() {} },
  appendChild() {}, innerHTML: "", textContent: "", value: "",
});

// La cola evita que requestAnimationFrame se recurse sincrónicamente: sin
// esto los frames se consumen ANTES de que resuelva la promesa que carga el
// snapshot, y la verificación mediría un grafo vacío sin darse cuenta.
const pending = [];
const sandbox = {
  console, setTimeout, clearTimeout,
  requestAnimationFrame(cb) { pending.push(cb); return pending.length; },
  cancelAnimationFrame() {},
  document: {
    getElementById: (id) => (id === "galaxyCanvas" ? canvas : stub()),
    querySelector: () => ({ classList: { contains: () => true } }),
    createElement: () => stub(),
    addEventListener() {},
  },
  window: {
    jarvisCallApi: async (metodo) => (metodo === "get_galaxy" ? snapshot : null),
    addEventListener() {}, devicePixelRatio: 1,
  },
};

vm.createContext(sandbox);
vm.runInContext(
  fs.readFileSync(path.join(__dirname, "..", "app", "ui", "static", "galaxy.js"), "utf8"),
  sandbox
);

sandbox.window.jarvisGalaxy.onShow();

setTimeout(() => {
  const FRAMES = 260;
  let corridos = 0;
  while (corridos < FRAMES && pending.length) {
    pending.shift()();
    corridos += 1;
  }

  const esperados = snapshot.nodes.length;
  const ultimos = arcs.slice(-esperados);
  const finitas = arcs.every((a) => Number.isFinite(a.x) && Number.isFinite(a.y) && Number.isFinite(a.r));
  const radios = arcs.every((a) => a.r > 0);
  const dentro = arcs.filter(
    (a) => a.x > -VIEWPORT.width && a.x < VIEWPORT.width * 2 &&
           a.y > -VIEWPORT.height && a.y < VIEWPORT.height * 2
  ).length;
  const distintas = new Set(ultimos.map((a) => `${a.x.toFixed(1)},${a.y.toFixed(1)}`)).size;

  const checks = [
    ["frames simulados", corridos, corridos === FRAMES],
    ["nodos dibujados por frame", esperados, arcs.length === esperados * corridos],
    ["aristas dibujadas", snapshot.edges.length, lines.length === snapshot.edges.length * corridos],
    ["coordenadas finitas", finitas, finitas],
    ["radios positivos", radios, radios],
    ["dentro del viewport", `${dentro}/${arcs.length}`, dentro === arcs.length],
    ["posiciones distintas", `${distintas}/${esperados}`, distintas === esperados],
  ];

  let ok = true;
  checks.forEach(([nombre, valor, paso]) => {
    if (!paso) ok = false;
    console.log(`${paso ? "✓" : "✗"} ${nombre.padEnd(28)} ${valor}`);
  });

  process.exit(ok ? 0 : 1);
}, 50);

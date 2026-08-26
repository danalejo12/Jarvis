/*
 * Knowledge Galaxy — render 3D del grafo de conocimiento.
 *
 * Sin dependencias externas, y no por purismo: JARVIS es offline-first
 * (sección 28) y un `<script src="https://cdn...">` convierte el panel
 * principal de conocimiento en algo que deja de funcionar sin internet.
 * Three.js resolvería esto en menos líneas, pero al costo de romper la
 * propiedad que el proyecto eligió sostener.
 *
 * Lo que hay acá es 3D de verdad, no un truco 2D: cada nodo tiene posición
 * (x, y, z), la simulación de fuerzas corre en las tres dimensiones, y la
 * cámara aplica rotación y proyección en perspectiva. Se dibuja con Canvas
 * 2D en vez de WebGL porque con el tope de 300 nodos la diferencia de
 * rendimiento es irrelevante y el código se lee y se depura.
 */
(() => {
  "use strict";

  const call = (...args) => window.jarvisCallApi(...args);

  // --- Paleta por tipo de entidad -------------------------------------
  // Los colores son estables por tipo, no por posición: un proyecto es del
  // mismo color en todas las vistas y entre sesiones.
  const TYPE_COLOR = {
    project: "#4fd1ff", technology: "#7ee787", document: "#ffd166",
    concept: "#c792ea", decision: "#ff7b72", person: "#ff9ec7",
    task: "#f2a65a", conversation: "#8ab4f8", company: "#a5d6a7",
    repository: "#9be9a8", file: "#b0bec5", function: "#80cbc4",
    class: "#4db6ac", api: "#ba68c8", source: "#90a4ae", event: "#ffab91",
  };
  const DEFAULT_COLOR = "#8fa2b6";

  const TYPE_LABEL = {
    project: "Proyecto", technology: "Tecnología", document: "Documento",
    concept: "Concepto", decision: "Decisión", person: "Persona",
    task: "Tarea", conversation: "Conversación", company: "Empresa",
    repository: "Repositorio", file: "Archivo", function: "Función",
    class: "Clase", api: "API", source: "Fuente", event: "Evento",
  };

  // Debe coincidir con `_OPENABLE_SOURCE_TYPES` de `app/ui/window.py`. Un
  // test verifica que no se desincronicen.
  const OPENABLE_SOURCES = new Set(["document", "code", "vault_note"]);

  const RELATION_LABEL = {
    uses: "usa", depends_on: "depende de", related_to: "se relaciona con",
    part_of: "es parte de", created_by: "creado por", mentions: "menciona",
    derived_from: "deriva de", implements: "implementa",
    contradicts: "contradice", supports: "respalda", requires: "requiere",
    blocks: "bloquea",
  };

  // --- Parámetros de la simulación ------------------------------------
  const SIM = {
    repulsion: 5200,      // separación entre nodos no conectados
    spring: 0.012,        // rigidez de las aristas
    springLength: 90,     // distancia de reposo de una arista
    centering: 0.0016,    // atracción suave al origen (evita la deriva)
    clusterPull: 0.0025,  // cohesión dentro de una componente conexa
    damping: 0.86,        // fricción: sin esto el sistema nunca se asienta
    maxVelocity: 12,
    minEnergy: 0.05,      // por debajo de esto la simulación se pausa sola
  };

  const CAMERA = { fov: 620, minDistance: 220, maxDistance: 2600 };

  // --- PRNG determinista ----------------------------------------------
  // El mismo grafo produce siempre la misma disposición inicial: si cada
  // apertura del panel reordenara todo, el usuario perdería el mapa mental
  // que construyó la vez anterior.
  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function hashString(text) {
    let h = 2166136261;
    for (let i = 0; i < text.length; i += 1) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  // --- Estado ----------------------------------------------------------
  const state = {
    canvas: null, ctx: null, dpr: 1, width: 0, height: 0,
    nodes: [], edges: [], adjacency: new Map(),
    camera: { yaw: 0.6, pitch: -0.25, distance: 900, panX: 0, panY: 0 },
    drag: null,
    selectedId: null, hoveredId: null, focusId: "",
    filters: { types: [], query: "", depth: 2, minConfidence: 0, project: "", since: "", until: "" },
    availableTypes: [], availableProjects: [], timeline: null, stats: null,
    running: false, frame: null, autoRotate: true,
    settleTicks: 0, loaded: false, loading: false,
  };

  const el = {};

  // --- Carga de datos --------------------------------------------------

  async function load(options = {}) {
    if (state.loading) return;
    state.loading = true;
    setStatus("Cargando grafo…");
    try {
      const payload = await call("get_galaxy", {
        types: state.filters.types,
        query: options.keepQuery === false ? "" : state.filters.query,
        focusId: state.focusId,
        project: state.filters.project,
        since: state.filters.since,
        until: state.filters.until,
        depth: state.filters.depth,
        minConfidence: state.filters.minConfidence,
        maxNodes: 300,
      });
      applySnapshot(payload || {});
    } catch (err) {
      setStatus(`No se pudo cargar el grafo: ${err}`);
    } finally {
      state.loading = false;
    }
  }

  function applySnapshot(payload) {
    if (payload.unavailable) {
      state.nodes = [];
      state.edges = [];
      renderOnce();
      setStatus(payload.unavailable);
      return;
    }
    if (payload.error) {
      setStatus(payload.error);
      return;
    }

    const previas = new Map(state.nodes.map((n) => [n.id, n]));
    const rand = mulberry32(hashString((payload.nodes || []).map((n) => n.id).join("|")) || 1);

    state.nodes = (payload.nodes || []).map((raw) => {
      const anterior = previas.get(raw.id);
      if (anterior) {
        // Conservar la posición de un nodo que ya estaba evita que un
        // cambio de filtro reorganice de cero lo que el usuario ya ubicó.
        return Object.assign(anterior, raw, { r: nodeRadius(raw) });
      }
      // Distribución inicial sobre una esfera: arrancar todo en el origen
      // hace que las fuerzas de repulsión exploten en el primer tick.
      const theta = rand() * Math.PI * 2;
      const phi = Math.acos(2 * rand() - 1);
      const radio = 180 + rand() * 220;
      return Object.assign({}, raw, {
        x: radio * Math.sin(phi) * Math.cos(theta),
        y: radio * Math.sin(phi) * Math.sin(theta),
        z: radio * Math.cos(phi),
        vx: 0, vy: 0, vz: 0,
        r: nodeRadius(raw),
      });
    });

    const porId = new Map(state.nodes.map((n) => [n.id, n]));
    state.edges = (payload.edges || [])
      .map((e) => ({ ...e, a: porId.get(e.source), b: porId.get(e.target) }))
      .filter((e) => e.a && e.b);

    state.adjacency = new Map();
    state.edges.forEach((e) => {
      if (!state.adjacency.has(e.source)) state.adjacency.set(e.source, new Set());
      if (!state.adjacency.has(e.target)) state.adjacency.set(e.target, new Set());
      state.adjacency.get(e.source).add(e.target);
      state.adjacency.get(e.target).add(e.source);
    });

    state.stats = payload.stats || null;
    state.availableTypes = payload.availableTypes || [];
    state.availableProjects = payload.availableProjects || [];
    state.timeline = payload.timeline || null;
    state.settleTicks = 0;
    state.loaded = true;

    renderTypeFilters();
    renderProjectFilter();
    renderTimeline();
    renderStats(payload);
    start();
  }

  function nodeRadius(raw) {
    // El tamaño mezcla importancia declarada y conectividad real: un nodo
    // con muchas relaciones explica más de la galaxia que uno aislado.
    const base = 4 + (raw.importance || 0.5) * 7;
    return base + Math.min(Math.sqrt(raw.degree || 0) * 2.4, 10);
  }

  // --- Simulación de fuerzas en 3D -------------------------------------

  function tick() {
    const nodes = state.nodes;
    const n = nodes.length;
    if (!n) return 0;

    for (let i = 0; i < n; i += 1) {
      const a = nodes[i];
      for (let j = i + 1; j < n; j += 1) {
        const b = nodes[j];
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let dz = a.z - b.z;
        let dist2 = dx * dx + dy * dy + dz * dz;
        if (dist2 < 1) {
          // Dos nodos exactamente superpuestos dan fuerza infinita: se los
          // separa con un empujón determinista, no aleatorio.
          dx = (i - j) * 0.1 || 0.1;
          dy = 0.1;
          dz = 0.1;
          dist2 = dx * dx + dy * dy + dz * dz;
        }
        const dist = Math.sqrt(dist2);
        // Los nodos del mismo cluster se repelen menos: así las componentes
        // conexas se leen como grupos y no como una sopa uniforme.
        const factor = a.cluster === b.cluster ? 0.65 : 1;
        const fuerza = (SIM.repulsion * factor) / dist2;
        const ux = (dx / dist) * fuerza;
        const uy = (dy / dist) * fuerza;
        const uz = (dz / dist) * fuerza;
        a.vx += ux; a.vy += uy; a.vz += uz;
        b.vx -= ux; b.vy -= uy; b.vz -= uz;
      }
    }

    state.edges.forEach((e) => {
      const dx = e.b.x - e.a.x;
      const dy = e.b.y - e.a.y;
      const dz = e.b.z - e.a.z;
      const dist = Math.sqrt(dx * dx + dy * dy + dz * dz) || 1;
      // Una relación de baja confianza tira menos: los vínculos dudosos no
      // deberían dibujar la estructura con la misma autoridad que los
      // afirmados por el usuario.
      const k = SIM.spring * (0.5 + (e.confidence || 0.5));
      const desplazamiento = (dist - SIM.springLength) * k;
      const ux = (dx / dist) * desplazamiento;
      const uy = (dy / dist) * desplazamiento;
      const uz = (dz / dist) * desplazamiento;
      e.a.vx += ux; e.a.vy += uy; e.a.vz += uz;
      e.b.vx -= ux; e.b.vy -= uy; e.b.vz -= uz;
    });

    const centros = new Map();
    state.nodes.forEach((nodo) => {
      const c = centros.get(nodo.cluster) || { x: 0, y: 0, z: 0, n: 0 };
      c.x += nodo.x; c.y += nodo.y; c.z += nodo.z; c.n += 1;
      centros.set(nodo.cluster, c);
    });
    centros.forEach((c) => { c.x /= c.n; c.y /= c.n; c.z /= c.n; });

    let energia = 0;
    state.nodes.forEach((nodo) => {
      nodo.vx -= nodo.x * SIM.centering;
      nodo.vy -= nodo.y * SIM.centering;
      nodo.vz -= nodo.z * SIM.centering;

      const c = centros.get(nodo.cluster);
      if (c) {
        nodo.vx += (c.x - nodo.x) * SIM.clusterPull;
        nodo.vy += (c.y - nodo.y) * SIM.clusterPull;
        nodo.vz += (c.z - nodo.z) * SIM.clusterPull;
      }

      nodo.vx *= SIM.damping;
      nodo.vy *= SIM.damping;
      nodo.vz *= SIM.damping;

      const velocidad = Math.sqrt(nodo.vx ** 2 + nodo.vy ** 2 + nodo.vz ** 2);
      if (velocidad > SIM.maxVelocity) {
        const escala = SIM.maxVelocity / velocidad;
        nodo.vx *= escala; nodo.vy *= escala; nodo.vz *= escala;
      }

      nodo.x += nodo.vx;
      nodo.y += nodo.vy;
      nodo.z += nodo.vz;
      energia += velocidad;
    });

    return energia / n;
  }

  // --- Cámara y proyección ---------------------------------------------

  function project(nodo) {
    const { yaw, pitch, distance, panX, panY } = state.camera;
    const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
    const cosP = Math.cos(pitch), sinP = Math.sin(pitch);

    const x1 = nodo.x * cosY - nodo.z * sinY;
    const z1 = nodo.x * sinY + nodo.z * cosY;
    const y2 = nodo.y * cosP - z1 * sinP;
    const z2 = nodo.y * sinP + z1 * cosP;

    const profundidad = z2 + distance;
    // Detrás de la cámara no se dibuja: proyectarlo daría coordenadas
    // invertidas y nodos "fantasma" del lado equivocado de la pantalla.
    if (profundidad <= 1) return null;

    const escala = CAMERA.fov / profundidad;
    return {
      sx: state.width / 2 + x1 * escala + panX,
      sy: state.height / 2 + y2 * escala + panY,
      scale: escala,
      depth: profundidad,
    };
  }

  // --- Render ----------------------------------------------------------

  function renderOnce() {
    const ctx = state.ctx;
    if (!ctx) return;

    ctx.clearRect(0, 0, state.width, state.height);
    ctx.fillStyle = "rgba(6, 12, 20, 0.92)";
    ctx.fillRect(0, 0, state.width, state.height);

    if (!state.nodes.length) return;

    const proyectados = [];
    state.nodes.forEach((nodo) => {
      const p = project(nodo);
      if (p) proyectados.push({ nodo, p });
    });
    // Pintor: lo lejano primero, para que lo cercano lo tape.
    proyectados.sort((a, b) => b.p.depth - a.p.depth);
    const porId = new Map(proyectados.map((item) => [item.nodo.id, item.p]));

    const resaltado = state.selectedId || state.hoveredId;
    const vecinos = resaltado ? state.adjacency.get(resaltado) || new Set() : null;

    ctx.lineWidth = 1;
    state.edges.forEach((e) => {
      const pa = porId.get(e.source);
      const pb = porId.get(e.target);
      if (!pa || !pb) return;
      const conectada = !resaltado || e.source === resaltado || e.target === resaltado;
      const profundidad = (pa.depth + pb.depth) / 2;
      const alpha = Math.max(0.04, Math.min(0.42, 420 / profundidad)) * (conectada ? 1 : 0.18);
      ctx.strokeStyle = `rgba(120, 170, 210, ${alpha})`;
      ctx.beginPath();
      ctx.moveTo(pa.sx, pa.sy);
      ctx.lineTo(pb.sx, pb.sy);
      ctx.stroke();
    });

    proyectados.forEach(({ nodo, p }) => {
      const esResaltado = nodo.id === resaltado;
      const esVecino = vecinos ? vecinos.has(nodo.id) : false;
      const atenuado = resaltado && !esResaltado && !esVecino;

      const radio = Math.max(1.5, nodo.r * p.scale * 1.6);
      const color = TYPE_COLOR[nodo.type] || DEFAULT_COLOR;
      // La confianza se ve: un nodo poco confiable se dibuja translúcido.
      // Es la misma información que da el inspector, disponible de un
      // vistazo sin tener que hacer clic en cada punto.
      const alpha = (atenuado ? 0.16 : 1) * (0.35 + (nodo.confidence || 0.5) * 0.65);

      if (esResaltado) {
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, radio + 7, 0, Math.PI * 2);
        ctx.fillStyle = `${color}33`;
        ctx.fill();
      }

      ctx.beginPath();
      ctx.arc(p.sx, p.sy, radio, 0, Math.PI * 2);
      ctx.fillStyle = hexToRgba(color, alpha);
      ctx.fill();

      if (esResaltado || esVecino) {
        ctx.strokeStyle = hexToRgba(color, 0.9);
        ctx.lineWidth = esResaltado ? 2 : 1;
        ctx.stroke();
      }

      // Etiquetas solo donde se pueden leer: rotular 300 puntos produce una
      // maraña ilegible que además tapa la estructura.
      const mostrarEtiqueta = esResaltado || esVecino || (radio > 6 && !atenuado);
      if (mostrarEtiqueta) {
        ctx.font = `${esResaltado ? 13 : 11}px "Segoe UI", system-ui, sans-serif`;
        ctx.fillStyle = hexToRgba("#dbe7f3", atenuado ? 0.2 : esResaltado ? 1 : 0.72);
        ctx.textAlign = "center";
        ctx.fillText(truncate(nodo.label, esResaltado ? 42 : 22), p.sx, p.sy - radio - 6);
      }
    });
  }

  function loop() {
    if (!state.running) return;

    if (state.autoRotate && !state.drag) state.camera.yaw += 0.0018;

    // La simulación se pausa sola al asentarse: seguir iterando un grafo
    // quieto quema CPU en un asistente que está siempre abierto.
    if (state.settleTicks < 900) {
      const energia = tick();
      if (energia < SIM.minEnergy) state.settleTicks = 900;
      else state.settleTicks += 1;
    }

    renderOnce();
    state.frame = requestAnimationFrame(loop);
  }

  function start() {
    if (state.running) return;
    state.running = true;
    state.frame = requestAnimationFrame(loop);
  }

  function stop() {
    state.running = false;
    if (state.frame) cancelAnimationFrame(state.frame);
    state.frame = null;
  }

  // --- Interacción ------------------------------------------------------

  function pickNode(mouseX, mouseY) {
    let elegido = null;
    let mejorProfundidad = Infinity;
    state.nodes.forEach((nodo) => {
      const p = project(nodo);
      if (!p) return;
      const radio = Math.max(6, nodo.r * p.scale * 1.6);
      const dx = mouseX - p.sx;
      const dy = mouseY - p.sy;
      // Ante dos nodos superpuestos gana el más cercano a la cámara, que es
      // el que el usuario ve arriba.
      if (dx * dx + dy * dy <= radio * radio && p.depth < mejorProfundidad) {
        mejorProfundidad = p.depth;
        elegido = nodo;
      }
    });
    return elegido;
  }

  function bindCanvas() {
    const canvas = state.canvas;

    canvas.addEventListener("mousedown", (ev) => {
      state.drag = {
        x: ev.offsetX, y: ev.offsetY,
        pan: ev.shiftKey || ev.button === 1,
        moved: false,
      };
    });

    canvas.addEventListener("mousemove", (ev) => {
      if (state.drag) {
        const dx = ev.offsetX - state.drag.x;
        const dy = ev.offsetY - state.drag.y;
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) state.drag.moved = true;
        if (state.drag.pan) {
          state.camera.panX += dx;
          state.camera.panY += dy;
        } else {
          state.camera.yaw += dx * 0.006;
          state.camera.pitch = clamp(state.camera.pitch + dy * 0.006, -1.4, 1.4);
        }
        state.drag.x = ev.offsetX;
        state.drag.y = ev.offsetY;
        renderOnce();
        return;
      }
      const bajo = pickNode(ev.offsetX, ev.offsetY);
      const nuevoId = bajo ? bajo.id : null;
      if (nuevoId !== state.hoveredId) {
        state.hoveredId = nuevoId;
        canvas.style.cursor = bajo ? "pointer" : "grab";
        renderOnce();
      }
    });

    const soltar = () => { state.drag = null; };
    canvas.addEventListener("mouseup", soltar);
    canvas.addEventListener("mouseleave", () => {
      soltar();
      state.hoveredId = null;
      renderOnce();
    });

    canvas.addEventListener("click", (ev) => {
      // Un arrastre que termina sobre un nodo no es un clic: sin esto,
      // rotar la galaxia abriría el inspector cada vez.
      if (state.drag && state.drag.moved) return;
      const nodo = pickNode(ev.offsetX, ev.offsetY);
      selectNode(nodo ? nodo.id : null);
    });

    canvas.addEventListener("dblclick", (ev) => {
      const nodo = pickNode(ev.offsetX, ev.offsetY);
      if (nodo) focusOn(nodo.id);
    });

    canvas.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const factor = ev.deltaY > 0 ? 1.12 : 0.89;
      state.camera.distance = clamp(
        state.camera.distance * factor, CAMERA.minDistance, CAMERA.maxDistance
      );
      renderOnce();
    }, { passive: false });
  }

  async function selectNode(nodeId) {
    state.selectedId = nodeId;
    renderOnce();
    if (!nodeId) {
      renderInspector(null);
      return;
    }
    try {
      renderInspector(await call("get_galaxy_node", nodeId));
    } catch (err) {
      renderInspector(null);
      setStatus(`No se pudo leer el nodo: ${err}`);
    }
  }

  function focusOn(nodeId) {
    state.focusId = nodeId;
    state.selectedId = nodeId;
    if (el.focusBar) el.focusBar.classList.remove("hidden");
    load();
    selectNode(nodeId);
  }

  function clearFocus() {
    state.focusId = "";
    if (el.focusBar) el.focusBar.classList.add("hidden");
    load();
  }

  function resetView() {
    state.camera = { yaw: 0.6, pitch: -0.25, distance: 900, panX: 0, panY: 0 };
    state.settleTicks = 0;
    renderOnce();
  }

  // --- DOM --------------------------------------------------------------

  function renderTypeFilters() {
    if (!el.filters) return;
    el.filters.innerHTML = "";
    if (!state.availableTypes.length) return;

    state.availableTypes.forEach((tipo) => {
      const boton = document.createElement("button");
      boton.className = "galaxy-chip";
      const activo = state.filters.types.includes(tipo);
      if (activo) boton.classList.add("active");
      boton.style.setProperty("--chip-color", TYPE_COLOR[tipo] || DEFAULT_COLOR);
      boton.textContent = TYPE_LABEL[tipo] || tipo;
      boton.addEventListener("click", () => {
        const tipos = state.filters.types;
        const i = tipos.indexOf(tipo);
        if (i >= 0) tipos.splice(i, 1);
        else tipos.push(tipo);
        load();
      });
      el.filters.appendChild(boton);
    });
  }

  function renderProjectFilter() {
    if (!el.projects) return;
    const previo = state.filters.project;
    el.projects.innerHTML = "";

    const todos = document.createElement("option");
    todos.value = "";
    todos.textContent = "Todos los proyectos";
    el.projects.appendChild(todos);

    state.availableProjects.forEach((nombre) => {
      const opcion = document.createElement("option");
      opcion.value = nombre;
      opcion.textContent = nombre;
      el.projects.appendChild(opcion);
    });

    el.projects.value = previo;
    // Sin proyectos en el grafo el selector se esconde: un control con una
    // sola opción vacía es ruido que el usuario prueba y no hace nada.
    el.projects.classList.toggle("hidden", state.availableProjects.length === 0);
  }

  function renderTimeline() {
    if (!el.timeline) return;
    const tl = state.timeline;
    // Un grafo ingerido de una sola vez tiene span 0: no hay nada que
    // recorrer, y mostrar un control muerto es peor que no mostrarlo.
    if (!tl || !tl.min || !tl.buckets || tl.buckets.length < 2) {
      el.timeline.classList.add("hidden");
      return;
    }
    el.timeline.classList.remove("hidden");

    const maximo = Math.max(...tl.buckets.map((b) => b.count), 1);
    el.timelineBars.innerHTML = "";
    tl.buckets.forEach((bucket, i) => {
      const barra = document.createElement("div");
      barra.className = "galaxy-tl-bar";
      barra.style.height = `${Math.max(3, (bucket.count / maximo) * 100)}%`;
      barra.title = `${bucket.count} nodos · ${formatDate(bucket.from)}`;
      // Clic en una barra = ver solo ese tramo. Es el gesto más directo
      // para "¿qué aprendí en esta época?".
      barra.addEventListener("click", () => {
        state.filters.since = bucket.from;
        state.filters.until = bucket.to;
        highlightBucket(i);
        load();
      });
      el.timelineBars.appendChild(barra);
    });

    if (el.timelineRange) {
      el.timelineRange.textContent = state.filters.since
        ? `${formatDate(state.filters.since)} → ${formatDate(state.filters.until)}`
        : `Todo: ${formatDate(tl.min)} → ${formatDate(tl.max)}`;
    }
  }

  function highlightBucket(indice) {
    if (!el.timelineBars) return;
    Array.from(el.timelineBars.children).forEach((barra, i) => {
      barra.classList.toggle("active", i === indice);
    });
  }

  function clearTimeRange() {
    state.filters.since = "";
    state.filters.until = "";
    highlightBucket(-1);
    load();
  }

  function renderStats(payload) {
    if (!el.stats) return;
    const s = payload.stats || {};
    if (payload.hint) {
      el.stats.textContent = payload.hint;
      return;
    }
    const partes = [
      `${s.shown || 0} nodos`,
      `${s.shownEdges || 0} relaciones`,
      `${s.clusters || 0} grupos`,
    ];
    // Truncar se declara: una galaxia que muestra 300 de 5000 sin avisar le
    // hace creer al usuario que eso es todo lo que JARVIS sabe.
    if (s.truncated) partes.push(`${s.hidden} ocultos por el límite de vista`);
    el.stats.textContent = partes.join(" · ");
  }

  function setStatus(text) {
    if (el.stats) el.stats.textContent = text;
  }

  function renderInspector(detalle) {
    if (!el.inspector) return;
    if (!detalle) {
      el.inspector.innerHTML =
        '<div class="empty-hint">Hacé clic en un nodo para inspeccionarlo. ' +
        'Doble clic para centrar la vista en él.</div>';
      return;
    }

    const frag = document.createDocumentFragment();

    const cabecera = document.createElement("div");
    cabecera.className = "galaxy-node-header";
    cabecera.style.setProperty("--node-color", TYPE_COLOR[detalle.type] || DEFAULT_COLOR);
    cabecera.innerHTML =
      `<div class="galaxy-node-title">${escapeHtml(detalle.label)}</div>` +
      `<div class="galaxy-node-type">${escapeHtml(TYPE_LABEL[detalle.type] || detalle.type)}</div>`;
    frag.appendChild(cabecera);

    if (detalle.summary) {
      const resumen = document.createElement("p");
      resumen.className = "galaxy-node-summary";
      resumen.textContent = detalle.summary;
      frag.appendChild(resumen);
    }

    const meta = document.createElement("div");
    meta.className = "galaxy-meta";
    meta.appendChild(metaRow("Confianza", `${Math.round(detalle.confidence * 100)}%`));
    meta.appendChild(metaRow("Fuente", detalle.source));
    meta.appendChild(metaRow("Actualizado", formatDate(detalle.updatedAt)));
    if (detalle.lastVerified) {
      meta.appendChild(metaRow("Verificado", formatDate(detalle.lastVerified)));
    }
    if (detalle.stale) {
      // Un dato viejo sigue mostrándose, pero avisado: un Second Brain que
      // nunca revisa lo que cree termina siendo uno equivocado con confianza.
      meta.appendChild(metaRow("Antigüedad", "Sin reverificar hace más de 90 días", "warn"));
    }
    frag.appendChild(meta);

    frag.appendChild(relationGroup("Relaciones salientes", detalle.outgoing, true));
    frag.appendChild(relationGroup("Relaciones entrantes", detalle.incoming, false));
    frag.appendChild(relationGroup("Aparece en", detalle.documents, true));

    const similares = document.createElement("div");
    similares.className = "galaxy-relations galaxy-similar";
    similares.dataset.for = detalle.id;
    frag.appendChild(similares);

    const acciones = document.createElement("div");
    acciones.className = "galaxy-actions";

    // Solo se ofrece abrir cuando la fuente ES un archivo: un nodo que salió
    // de una conversación no tiene nada que abrir, y un botón que siempre
    // falla enseña a ignorarlo.
    if (OPENABLE_SOURCES.has(detalle.sourceType)) {
      const abrir = document.createElement("button");
      abrir.className = "galaxy-btn";
      abrir.textContent = "Abrir documento de origen";
      abrir.addEventListener("click", async () => {
        abrir.disabled = true;
        try {
          const r = await call("open_source_document", detalle.id);
          if (!r || !r.ok) setStatus(r?.error || "No se pudo abrir el documento.");
          else setStatus(`Abierto: ${r.path}`);
        } finally {
          abrir.disabled = false;
        }
      });
      acciones.appendChild(abrir);
    }

    const centrar = document.createElement("button");
    centrar.className = "galaxy-btn";
    centrar.textContent = "Centrar en este nodo";
    centrar.addEventListener("click", () => focusOn(detalle.id));
    acciones.appendChild(centrar);

    const preguntar = document.createElement("button");
    preguntar.className = "galaxy-btn ghost";
    preguntar.textContent = "Preguntarle a JARVIS";
    preguntar.addEventListener("click", () => {
      call("submit_text", `¿Qué sabés sobre ${detalle.label}? Consultá la memoria.`);
      if (window.jarvisShowPanel) window.jarvisShowPanel("chat");
    });
    acciones.appendChild(preguntar);
    frag.appendChild(acciones);

    el.inspector.innerHTML = "";
    el.inspector.appendChild(frag);
    loadSimilar(detalle.id, similares);
  }

  async function loadSimilar(nodeId, contenedor) {
    let datos;
    try {
      datos = await call("get_similar_nodes", nodeId);
    } catch (err) {
      return;
    }
    // Se pudo haber seleccionado otro nodo mientras esto viajaba: sin este
    // chequeo, la respuesta vieja pisaría el inspector del nodo nuevo.
    if (!contenedor.isConnected || contenedor.dataset.for !== nodeId) return;

    const h = document.createElement("h4");
    h.textContent = "Semánticamente parecidos";
    contenedor.appendChild(h);

    if (!datos || !datos.available) {
      const nota = document.createElement("div");
      nota.className = "empty-hint";
      // El motivo se muestra tal cual: "no hay" y "no puedo calcularlo" son
      // cosas distintas y el usuario merece saber cuál es.
      nota.textContent = datos?.reason || "No disponible.";
      contenedor.appendChild(nota);
      return;
    }
    if (!datos.results.length) {
      const nota = document.createElement("div");
      nota.className = "empty-hint";
      nota.textContent = "Ningún otro nodo se le parece lo suficiente.";
      contenedor.appendChild(nota);
      return;
    }

    datos.results.forEach((r) => {
      const fila = document.createElement("button");
      fila.className = "galaxy-relation";
      fila.style.setProperty("--node-color", TYPE_COLOR[r.type] || DEFAULT_COLOR);
      // Un parecido alto SIN conexión es la señal interesante: una relación
      // que probablemente falte registrar en el grafo.
      const marca = r.connected ? "" : ' <span class="galaxy-unlinked">sin conectar</span>';
      fila.innerHTML =
        `<span class="galaxy-relation-verb">${Math.round(r.score * 100)}%</span>` +
        `<span class="galaxy-relation-target">${escapeHtml(r.label)}${marca}</span>`;
      fila.addEventListener("click", () => {
        if (state.nodes.some((n) => n.id === r.id)) selectNode(r.id);
        else focusOn(r.id);
      });
      contenedor.appendChild(fila);
    });
  }

  function metaRow(label, value, tone) {
    const fila = document.createElement("div");
    fila.className = `galaxy-meta-row${tone ? ` tone-${tone}` : ""}`;
    fila.innerHTML =
      `<span class="galaxy-meta-label">${escapeHtml(label)}</span>` +
      `<span class="galaxy-meta-value">${escapeHtml(String(value))}</span>`;
    return fila;
  }

  function relationGroup(titulo, entradas, salientes) {
    const bloque = document.createElement("div");
    bloque.className = "galaxy-relations";
    if (!entradas || !entradas.length) return bloque;

    const h = document.createElement("h4");
    h.textContent = titulo;
    bloque.appendChild(h);

    entradas.slice(0, 30).forEach((entrada) => {
      const fila = document.createElement("button");
      fila.className = "galaxy-relation";
      fila.style.setProperty("--node-color", TYPE_COLOR[entrada.type] || DEFAULT_COLOR);
      const verbo = RELATION_LABEL[entrada.relation] || entrada.relation;
      fila.innerHTML =
        `<span class="galaxy-relation-verb">${salientes ? "→" : "←"} ${escapeHtml(verbo)}</span>` +
        `<span class="galaxy-relation-target">${escapeHtml(entrada.label)}</span>`;
      // Navegar por relaciones es el corazón del panel: cada vecino es
      // clicable y lleva la vista hasta él.
      fila.addEventListener("click", () => {
        if (state.nodes.some((n) => n.id === entrada.id)) selectNode(entrada.id);
        else focusOn(entrada.id);
      });
      bloque.appendChild(fila);
    });
    return bloque;
  }

  async function runSearch(termino) {
    if (!el.results) return;
    el.results.innerHTML = "";
    if (!termino.trim()) {
      el.results.classList.add("hidden");
      return;
    }
    let resultados = [];
    try {
      resultados = await call("search_galaxy", termino);
    } catch (err) {
      setStatus(`Error buscando: ${err}`);
      return;
    }
    if (!resultados || !resultados.length) {
      el.results.classList.remove("hidden");
      el.results.innerHTML = '<div class="empty-hint">Sin coincidencias en el grafo.</div>';
      return;
    }
    resultados.forEach((r) => {
      const item = document.createElement("button");
      item.className = "galaxy-result";
      item.style.setProperty("--node-color", TYPE_COLOR[r.type] || DEFAULT_COLOR);
      item.innerHTML =
        `<span class="galaxy-result-label">${escapeHtml(r.label)}</span>` +
        `<span class="galaxy-result-type">${escapeHtml(TYPE_LABEL[r.type] || r.type)}</span>`;
      item.addEventListener("click", () => {
        el.results.classList.add("hidden");
        if (el.search) el.search.value = "";
        focusOn(r.id);
      });
      el.results.appendChild(item);
    });
    el.results.classList.remove("hidden");
  }

  // --- Utilidades -------------------------------------------------------

  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
  const truncate = (t, n) => (t.length <= n ? t : `${t.slice(0, n - 1)}…`);

  function hexToRgba(hex, alpha) {
    const limpio = hex.replace("#", "");
    const r = parseInt(limpio.slice(0, 2), 16);
    const g = parseInt(limpio.slice(2, 4), 16);
    const b = parseInt(limpio.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
  }

  function resize() {
    const canvas = state.canvas;
    if (!canvas) return;
    const rect = canvas.parentElement.getBoundingClientRect();
    state.dpr = window.devicePixelRatio || 1;
    state.width = Math.max(320, Math.floor(rect.width));
    state.height = Math.max(240, Math.floor(rect.height));
    canvas.width = state.width * state.dpr;
    canvas.height = state.height * state.dpr;
    canvas.style.width = `${state.width}px`;
    canvas.style.height = `${state.height}px`;
    state.ctx = canvas.getContext("2d");
    state.ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
    renderOnce();
  }

  // --- Ciclo de vida ----------------------------------------------------

  function init() {
    state.canvas = document.getElementById("galaxyCanvas");
    if (!state.canvas) return;

    el.filters = document.getElementById("galaxyFilters");
    el.stats = document.getElementById("galaxyStats");
    el.inspector = document.getElementById("galaxyInspector");
    el.search = document.getElementById("galaxySearch");
    el.results = document.getElementById("galaxyResults");
    el.focusBar = document.getElementById("galaxyFocusBar");
    el.projects = document.getElementById("galaxyProjects");
    el.timeline = document.getElementById("galaxyTimeline");
    el.timelineBars = document.getElementById("galaxyTimelineBars");
    el.timelineRange = document.getElementById("galaxyTimelineRange");

    resize();
    bindCanvas();
    renderInspector(null);

    let debounce = null;
    if (el.search) {
      el.search.addEventListener("input", (ev) => {
        clearTimeout(debounce);
        const valor = ev.target.value;
        debounce = setTimeout(() => runSearch(valor), 180);
      });
    }

    el.projects?.addEventListener("change", (ev) => {
      state.filters.project = ev.target.value;
      // Elegir un proyecto sale del foco: son dos formas del mismo gesto y
      // combinarlas daría un resultado que el usuario no pidió.
      state.focusId = "";
      el.focusBar?.classList.add("hidden");
      load();
    });

    document.getElementById("galaxyTimelineClear")?.addEventListener("click", clearTimeRange);
    document.getElementById("galaxyReset")?.addEventListener("click", resetView);
    document.getElementById("galaxyReload")?.addEventListener("click", () => load());
    document.getElementById("galaxyClearFocus")?.addEventListener("click", clearFocus);

    const autoBtn = document.getElementById("galaxyAutoRotate");
    autoBtn?.addEventListener("click", () => {
      state.autoRotate = !state.autoRotate;
      autoBtn.classList.toggle("active", state.autoRotate);
      autoBtn.textContent = state.autoRotate ? "Rotación: ON" : "Rotación: OFF";
    });

    window.addEventListener("resize", () => {
      if (document.querySelector('.view[data-view="galaxy"]')?.classList.contains("active")) resize();
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape") return;
      if (!document.querySelector('.view[data-view="galaxy"]')?.classList.contains("active")) return;
      if (state.focusId) clearFocus();
      else selectNode(null);
    });
  }

  window.jarvisGalaxy = {
    init,
    onShow() {
      if (!state.canvas) init();
      resize();
      // El loop de animación solo corre con el panel visible: mantenerlo
      // vivo en segundo plano quema CPU en una app que queda abierta todo
      // el día.
      start();
      if (!state.loaded) load();
    },
    onHide() {
      stop();
    },
    refresh() {
      if (state.loaded) load();
    },
  };
})();

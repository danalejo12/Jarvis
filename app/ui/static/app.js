(() => {
  "use strict";

  const STATE_LABELS = {
    init: "INICIALIZANDO",
    idle: "EN ESPERA",
    ready: "LISTO",
    listening: "ESCUCHANDO",
    thinking: "PENSANDO",
    executing: "EJECUTANDO",
    vision: "ANALIZANDO PANTALLA",
    speaking: "HABLANDO",
    error: "ERROR",
  };

  const el = {
    body: document.body,
    statusText: document.getElementById("statusText"),
    stateLabel: document.getElementById("stateLabel"),
    hint: document.getElementById("hint"),
    log: document.getElementById("log"),
    textInput: document.getElementById("textInput"),
    sendBtn: document.getElementById("sendBtn"),
    micBtn: document.getElementById("micBtn"),
    clock: document.getElementById("clock"),
    voiceHotkeyHint: document.getElementById("voiceHotkeyHint"),
    confirmTitle: document.getElementById("confirmTitle"),
    confirmRiskBadge: document.getElementById("confirmRiskBadge"),
    confirmMessage: document.getElementById("confirmMessage"),
    confirmParams: document.getElementById("confirmParams"),
    confirmAllow: document.getElementById("confirmAllow"),
    confirmDeny: document.getElementById("confirmDeny"),
    autostartBackdrop: document.getElementById("autostartBackdrop"),
    autostartYes: document.getElementById("autostartYes"),
    autostartNo: document.getElementById("autostartNo"),
    settingsBody: document.getElementById("settingsBody"),
  };

  let pushToTalkKey = "F9";
  let voiceEnabled = false;
  let wakeWordEnabled = false;
  let wakeWord = "jarvis";
  let listeningModeOn = false;
  let pendingConfirmId = null;
  let apiReady = false;
  const callQueue = [];

  // --- Puente con pywebview -------------------------------------------

  function callApi(method, ...args) {
    if (!apiReady) {
      callQueue.push([method, args]);
      return new Promise(() => {}); // se resuelve implícitamente al drenar la cola; nadie espera este valor
    }
    return window.pywebview.api[method](...args);
  }
  window.jarvisCallApi = callApi; // usado por panels.js

  window.addEventListener("pywebviewready", () => {
    apiReady = true;
    while (callQueue.length) {
      const [method, args] = callQueue.shift();
      window.pywebview.api[method](...args);
    }
    window.dispatchEvent(new Event("jarvis-api-ready"));
  });

  // --- API pública que llama Python (JarvisWindow._push) --------------

  window.jarvisUI = {
    dispatch(event, payload) {
      switch (event) {
        case "ready":
          onReady(payload);
          break;
        case "state":
          setState(payload);
          break;
        case "message":
          addMessage(payload.role, payload.text, payload.name);
          break;
        case "listeningMode":
          setListeningMode(payload);
          break;
        case "micLevel":
          onMicLevel(payload.rms);
          break;
        case "ttsWord":
          onTtsWord();
          break;
        case "showConfirmStructured":
          showConfirmStructured(payload);
          break;
        case "showPanel":
          if (window.jarvisPanels) window.jarvisPanels.show(payload);
          break;
        case "promptAutostart":
          el.autostartBackdrop.classList.add("open");
          break;
        default:
          console.warn("Evento desconocido:", event, payload);
      }
    },
    showConfirm(requestId, message) {
      pendingConfirmId = requestId;
      el.confirmTitle.textContent = "⚠ CONFIRMACIÓN REQUERIDA";
      el.confirmRiskBadge.hidden = true;
      el.confirmMessage.textContent = message;
      el.confirmParams.hidden = true;
      el.confirmParams.innerHTML = "";
      el.body.classList.add("confirm-open");
    },
  };

  function onReady(payload) {
    payload = payload || {};
    pushToTalkKey = (payload.pushToTalkKey || "F9").toUpperCase();
    voiceEnabled = !!payload.voiceEnabled;
    wakeWordEnabled = !!payload.wakeWordEnabled;
    wakeWord = payload.wakeWord || "jarvis";
    el.micBtn.hidden = !wakeWordEnabled;
    if (payload.settings) {
      renderSettings(payload.settings);
    }
    setState({ name: "idle" });
    addMessage("system", "JARVIS en línea.");
    startClock();
    if (window.jarvisPanels) {
      window.jarvisPanels.setHotkeyDisplay(payload.globalHotkey || "—");
      window.jarvisPanels.init();
    }
  }

  function setListeningMode(enabled) {
    listeningModeOn = !!enabled;
    el.micBtn.classList.toggle("active", listeningModeOn);
    el.micBtn.title = listeningModeOn
      ? `Escucha activa — decí "${wakeWord}" para hablarme (clic para apagar)`
      : `Activar escucha por voz — decí "${wakeWord}" para hablarme`;
    el.hint.textContent = hintFor(currentState());
  }

  function currentState() {
    const match = el.body.className.match(/state-(\S+)/);
    return match ? match[1] : "idle";
  }

  el.micBtn.addEventListener("click", () => callApi("toggle_listening"));

  // --- Reloj de la barra superior ---------------------------------------

  function startClock() {
    function tick() {
      const now = new Date();
      el.clock.textContent = now.toLocaleTimeString("es-ES", { hour12: false });
    }
    tick();
    setInterval(tick, 1000);
  }

  // --- Estado -------------------------------------------------------------

  function setState(payload) {
    const name = (payload && payload.name) || "idle";
    const detail = payload && payload.detail;
    const known = STATE_LABELS[name] ? name : "idle";
    el.body.className = el.body.className.replace(/state-\S+/g, "").trim();
    el.body.classList.add(`state-${known}`);

    let label = STATE_LABELS[known];
    if (known === "executing" && detail) {
      label = `${label}: ${detail}`;
    }
    el.statusText.textContent = label;
    el.stateLabel.textContent = label;
    el.hint.textContent = hintFor(known);
  }

  function hintFor(state) {
    switch (state) {
      case "idle":
        if (listeningModeOn) return `Escucha activa — decí "${wakeWord}" para hablarme, o escribe abajo`;
        if (wakeWordEnabled) return `Activá el micrófono 🎙 o mantén ${pushToTalkKey} para hablar`;
        return voiceEnabled
          ? `Escribe un mensaje, o mantén ${pushToTalkKey} para hablar`
          : "Escribe un mensaje para JARVIS";
      case "ready":
        return listeningModeOn
          ? `Escuchando en segundo plano — decí "${wakeWord}" para hablarme`
          : `Mantén presionada ${pushToTalkKey} para hablar`;
      case "listening":
        return listeningModeOn ? "Te escucho..." : `Escuchando... suelta ${pushToTalkKey} para terminar`;
      case "thinking":
        return "Analizando tu solicitud";
      case "executing":
        return "Ejecutando una herramienta";
      case "vision":
        return "Capturando y analizando la pantalla";
      case "speaking":
        return "JARVIS está respondiendo";
      case "error":
        return "Revisa el registro para más detalles";
      default:
        return "";
    }
  }

  // --- Reactividad de audio real (Fase 12 Definitiva) ---------------------
  // micLevel: RMS real del micrófono mientras se escucha. ttsWord: un pulso
  // por cada palabra realmente reproducida por TTS (edge-tts WordBoundary /
  // evento 'started-word' de SAPI) — no es aleatorio, está atado al audio.

  const core = document.getElementById("core");

  function onMicLevel(rms) {
    if (currentState() !== "listening") return;
    const scale = 1 + Math.min(Math.max(rms, 0), 1) * 0.18;
    core.style.transform = `scale(${scale})`;
    const bars = document.querySelectorAll("#waveform span");
    bars.forEach((bar, i) => {
      const h = 8 + Math.min(Math.max(rms, 0), 1) * 26 * (0.6 + 0.4 * Math.sin(i));
      bar.style.height = `${Math.max(6, h)}px`;
    });
  }

  function onTtsWord() {
    if (currentState() !== "speaking") return;
    core.classList.remove("word-pulse");
    // fuerza el reflow para poder re-disparar la animación en cada palabra
    void core.offsetWidth;
    core.classList.add("word-pulse");
  }

  // --- Consola / mensajes -------------------------------------------

  const ROLE_LABEL = { user: "TÚ", assistant: "JARVIS", system: "SISTEMA", automation: "🔔 AUTOMATIZACIÓN" };

  function addMessage(role, text, name) {
    const bubble = document.createElement("div");
    bubble.className = `msg msg-${role}`;
    const roleEl = document.createElement("span");
    roleEl.className = "msg-role";
    roleEl.textContent = name ? `${ROLE_LABEL[role] || role.toUpperCase()} · ${name}` : (ROLE_LABEL[role] || role.toUpperCase());
    const textEl = document.createElement("span");
    textEl.className = "msg-text";
    textEl.textContent = text;
    bubble.appendChild(roleEl);
    bubble.appendChild(textEl);
    if (role === "assistant") {
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "msg-copy";
      copyBtn.title = "Copiar";
      copyBtn.textContent = "⧉";
      copyBtn.addEventListener("click", () => {
        navigator.clipboard?.writeText(text).catch(() => {});
      });
      bubble.appendChild(copyBtn);
    }
    el.log.appendChild(bubble);
    el.log.scrollTop = el.log.scrollHeight;
  }

  // --- Entrada de texto -----------------------------------------------

  function submitText() {
    const text = el.textInput.value.trim();
    if (!text) return;
    el.textInput.value = "";
    callApi("submit_text", text);
  }
  window.jarvisSubmitText = submitText; // usado por panels.js (botones rápidos)

  el.sendBtn.addEventListener("click", submitText);
  el.textInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") submitText();
  });

  // --- Navegación por sidebar --------------------------------------------

  const navItems = document.querySelectorAll(".nav-item");
  const views = document.querySelectorAll(".view");

  function showPanel(panel) {
    navItems.forEach((btn) => btn.classList.toggle("active", btn.dataset.panel === panel));
    views.forEach((view) => view.classList.toggle("active", view.dataset.view === panel));
    if (window.jarvisPanels) window.jarvisPanels.onShow(panel);
  }
  window.jarvisShowPanel = showPanel;

  navItems.forEach((btn) => btn.addEventListener("click", () => showPanel(btn.dataset.panel)));

  // --- Panel de configuración (settings de solo lectura, Fase 7+) --------

  function renderSettings(settings) {
    el.settingsBody.innerHTML = "";
    for (const group of settings) {
      const title = document.createElement("div");
      title.className = "settings-group-title";
      title.textContent = group.title;
      el.settingsBody.appendChild(title);

      for (const row of group.rows) {
        const rowEl = document.createElement("div");
        rowEl.className = "setting-row";
        const labelEl = document.createElement("span");
        labelEl.className = "label";
        labelEl.textContent = row.label;
        const valueEl = document.createElement("span");
        valueEl.className = `value${row.tone ? " " + row.tone : ""}`;
        valueEl.textContent = row.value;
        rowEl.appendChild(labelEl);
        rowEl.appendChild(valueEl);
        el.settingsBody.appendChild(rowEl);
      }
    }
  }

  // --- Modal de confirmación (texto plano y estructurado) -----------------

  const RISK_LABELS = { 0: "SAFE", 1: "LOW", 2: "MEDIUM", 3: "HIGH", 4: "BLOCKED" };

  function showConfirmStructured(payload) {
    pendingConfirmId = payload.requestId;
    el.confirmTitle.textContent = `⚠ ${payload.toolName}`;
    el.confirmRiskBadge.hidden = false;
    el.confirmRiskBadge.textContent = payload.riskLabel || RISK_LABELS[payload.riskLevel] || "";
    el.confirmRiskBadge.className = `modal-risk-badge risk-${payload.riskLevel}`;
    el.confirmMessage.textContent = payload.details || payload.description || "";

    el.confirmParams.innerHTML = "";
    const params = payload.parameters || {};
    const keys = Object.keys(params);
    if (keys.length) {
      el.confirmParams.hidden = false;
      for (const key of keys) {
        const row = document.createElement("div");
        row.className = "param-row";
        const k = document.createElement("span");
        k.className = "param-key";
        k.textContent = key;
        const v = document.createElement("span");
        v.className = "param-value";
        v.textContent = typeof params[key] === "string" ? params[key] : JSON.stringify(params[key]);
        row.appendChild(k);
        row.appendChild(v);
        el.confirmParams.appendChild(row);
      }
    } else {
      el.confirmParams.hidden = true;
    }
    el.body.classList.add("confirm-open");
  }

  function resolveConfirm(answer) {
    if (pendingConfirmId === null) return;
    callApi("respond_confirmation", pendingConfirmId, answer);
    pendingConfirmId = null;
    el.body.classList.remove("confirm-open");
  }

  el.confirmAllow.addEventListener("click", () => resolveConfirm(true));
  el.confirmDeny.addEventListener("click", () => resolveConfirm(false));

  // --- Prompt de autostart (primer arranque) -------------------------------

  function resolveAutostartPrompt(enable) {
    el.autostartBackdrop.classList.remove("open");
    if (enable) callApi("enable_autostart");
    callApi("mark_autostart_prompted");
  }

  el.autostartYes.addEventListener("click", () => resolveAutostartPrompt(true));
  el.autostartNo.addEventListener("click", () => resolveAutostartPrompt(false));

  // --- Campo de partículas (decorativo, reacciona al estado) -----------

  function initParticles() {
    const canvas = document.getElementById("particles");
    const ctx = canvas.getContext("2d");
    let w, h, dpr;
    const particles = [];
    const COUNT = 46;

    function resize() {
      dpr = window.devicePixelRatio || 1;
      w = canvas.clientWidth;
      h = canvas.clientHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function stateSpeed() {
      if (el.body.classList.contains("state-thinking")) return 2.6;
      if (el.body.classList.contains("state-executing")) return 2.2;
      if (el.body.classList.contains("state-vision")) return 2.0;
      if (el.body.classList.contains("state-listening")) return 1.8;
      if (el.body.classList.contains("state-speaking")) return 1.4;
      return 0.5;
    }

    function stateColor() {
      return getComputedStyle(el.body).getPropertyValue("--state-color").trim() || "#29e0ff";
    }

    for (let i = 0; i < COUNT; i++) {
      const angle = Math.random() * Math.PI * 2;
      const radius = 100 + Math.random() * 120;
      particles.push({
        angle,
        radius,
        speed: (0.1 + Math.random() * 0.25) * (Math.random() < 0.5 ? 1 : -1),
        size: 0.6 + Math.random() * 1.6,
        wobble: Math.random() * Math.PI * 2,
      });
    }

    function frame() {
      ctx.clearRect(0, 0, w, h);
      const cx = w / 2;
      const cy = h / 2;
      const color = stateColor();
      const speed = stateSpeed();

      for (const p of particles) {
        p.angle += 0.002 * speed * p.speed * 10;
        p.wobble += 0.01;
        const r = p.radius + Math.sin(p.wobble) * 6;
        const x = cx + Math.cos(p.angle) * r;
        const y = cy + Math.sin(p.angle) * r * 0.72;
        const alpha = 0.15 + Math.abs(Math.sin(p.wobble)) * 0.35;

        ctx.beginPath();
        ctx.arc(x, y, p.size, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.globalAlpha = alpha;
        ctx.shadowBlur = 8;
        ctx.shadowColor = color;
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      requestAnimationFrame(frame);
    }

    window.addEventListener("resize", resize);
    resize();
    requestAnimationFrame(frame);
  }

  initParticles();
})();

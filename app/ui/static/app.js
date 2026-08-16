(() => {
  "use strict";

  const STATE_LABELS = {
    init: "INICIALIZANDO",
    idle: "EN ESPERA",
    ready: "LISTO",
    listening: "ESCUCHANDO",
    thinking: "PROCESANDO",
    speaking: "RESPONDIENDO",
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
    settingsBtn: document.getElementById("settingsBtn"),
    closeSettingsBtn: document.getElementById("closeSettingsBtn"),
    settingsBackdrop: document.getElementById("settingsBackdrop"),
    settingsBody: document.getElementById("settingsBody"),
    confirmMessage: document.getElementById("confirmMessage"),
    confirmAllow: document.getElementById("confirmAllow"),
    confirmDeny: document.getElementById("confirmDeny"),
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
      return;
    }
    window.pywebview.api[method](...args);
  }

  window.addEventListener("pywebviveready", () => {}); // no-op, evita typos silenciosos
  window.addEventListener("pywebviewready", () => {
    apiReady = true;
    while (callQueue.length) {
      const [method, args] = callQueue.shift();
      window.pywebview.api[method](...args);
    }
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
        default:
          console.warn("Evento desconocido:", event, payload);
      }
    },
    showConfirm(requestId, message) {
      pendingConfirmId = requestId;
      el.confirmMessage.textContent = message;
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
    setState("idle");
    addMessage("system", "JARVIS en línea.");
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

  // --- Estado -----------------------------------------------------------

  function setState(state) {
    const known = STATE_LABELS[state] ? state : "idle";
    el.body.className = el.body.className.replace(/state-\S+/g, "").trim();
    el.body.classList.add(`state-${known}`);

    const label = STATE_LABELS[known];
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
      case "speaking":
        return "JARVIS está respondiendo";
      case "error":
        return "Revisa el registro para más detalles";
      default:
        return "";
    }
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
    textEl.textContent = text;
    bubble.appendChild(roleEl);
    bubble.appendChild(textEl);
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

  el.sendBtn.addEventListener("click", submitText);
  el.textInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") submitText();
  });

  // --- Panel de sistema -------------------------------------------------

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

  el.settingsBtn.addEventListener("click", () => el.body.classList.add("settings-open"));
  el.closeSettingsBtn.addEventListener("click", () => el.body.classList.remove("settings-open"));
  el.settingsBackdrop.addEventListener("click", () => el.body.classList.remove("settings-open"));

  // --- Modal de confirmación --------------------------------------------

  function resolveConfirm(answer) {
    if (pendingConfirmId === null) return;
    callApi("respond_confirmation", pendingConfirmId, answer);
    pendingConfirmId = null;
    el.body.classList.remove("confirm-open");
  }

  el.confirmAllow.addEventListener("click", () => resolveConfirm(true));
  el.confirmDeny.addEventListener("click", () => resolveConfirm(false));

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

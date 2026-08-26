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
    confirmCancel: document.getElementById("confirmCancel"),
    autostartBackdrop: document.getElementById("autostartBackdrop"),
    autostartYes: document.getElementById("autostartYes"),
    autostartNo: document.getElementById("autostartNo"),
    settingsBody: document.getElementById("settingsBody"),
    agentToggle: document.getElementById("agentToggle"),
    newChatBtn: document.getElementById("newChatBtn"),
    toastStack: document.getElementById("toastStack"),
    quickBarBackdrop: document.getElementById("quickBarBackdrop"),
    quickBarInput: document.getElementById("quickBarInput"),
  };

  let pushToTalkKey = "F9";
  let voiceEnabled = false;
  let wakeWordEnabled = false;
  let wakeWord = "jarvis";
  let listeningModeOn = false;
  let pendingConfirmId = null;
  let agentModeOn = false;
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
    // Fase G: recién acá el puente Python↔JS está realmente listo — antes
    // de esto, la ventana podía verse completa mientras un clic real no
    // hacía nada (WebView2 todavía inicializando por dentro). El overlay
    // de arranque se queda visible hasta este momento, nunca antes.
    const bootOverlay = document.getElementById("bootOverlay");
    if (bootOverlay) bootOverlay.classList.add("hidden");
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
          closeQuickBar();
          el.autostartBackdrop.classList.add("open");
          break;
        case "activity":
          if (window.jarvisPanels) window.jarvisPanels.onActivity(payload);
          break;
        case "task":
          if (window.jarvisPanels) window.jarvisPanels.onTask(payload);
          maybeToastForTask(payload);
          break;
        case "clearChat":
          el.log.innerHTML = "";
          break;
        case "activateAgentComposer":
          setAgentMode(true);
          el.textInput.focus();
          break;
        case "voiceReady":
          onVoiceReady(payload);
          break;
        case "voiceStage":
          onVoiceStage(payload);
          break;
        default:
          console.warn("Evento desconocido:", event, payload);
      }
    },
    showConfirm(requestId, message) {
      closeQuickBar();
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

  function onVoiceReady(payload) {
    // La voz termina de cargar unos segundos después de "ready" (Whisper
    // tarda ~10-20s) — sin esto, el botón de micrófono se quedaba oculto
    // toda la sesión aunque la voz ya estuviera disponible de verdad.
    payload = payload || {};
    voiceEnabled = !!payload.voiceEnabled;
    wakeWordEnabled = !!payload.wakeWordEnabled;
    el.micBtn.hidden = !wakeWordEnabled;
    el.hint.textContent = hintFor(currentState());
  }

  function setListeningMode(enabled) {
    listeningModeOn = !!enabled;
    el.micBtn.classList.toggle("active", listeningModeOn);
    el.micBtn.title = listeningModeOn
      ? "Escuchando — hablá cuando quieras (clic para apagar)"
      : "Activar escucha por voz — un solo clic la deja prendida";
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
    if (known === "error") showToast(detail ? `Error: ${detail}` : "Ocurrió un error.", "danger");
  }

  function hintFor(state) {
    switch (state) {
      case "idle":
        if (listeningModeOn) return "Escuchando — hablá cuando quieras (no hace falta volver a clickear)";
        if (wakeWordEnabled) return `Activá el micrófono 🎙 o mantén ${pushToTalkKey} para hablar`;
        return voiceEnabled
          ? `Escribe un mensaje, o mantén ${pushToTalkKey} para hablar`
          : "Escribe un mensaje para JARVIS";
      case "ready":
        return listeningModeOn
          ? "Escuchando — hablá cuando quieras"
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

  // --- Sub-estados de voz (Fase G: Voice UX / STT Feedback) ---------------
  // Traduce cada etapa real del pipeline de voz (nunca inventada — cada una
  // viene de una señal real: VAD, inicio/fin de transcripción real de
  // Whisper) a una pista visible. "transcription_empty" usa un toast (no
  // solo el hint) porque el hint se pisa casi de inmediato con el próximo
  // cambio de estado (LISTENING -> IDLE) — el toast persiste igual.

  const VOICE_STAGE_HINTS = {
    audio_detected: "Te escucho…",
    transcribing: "Transcribiendo…",
    transcription_empty: "No te escuché bien — probá de nuevo.",
  };

  function onVoiceStage(payload) {
    const stage = payload && payload.stage;
    if (stage === "transcription_ready") {
      if (payload.text) el.hint.textContent = `📝 "${payload.text}"`;
      return;
    }
    const hint = VOICE_STAGE_HINTS[stage];
    if (hint) el.hint.textContent = hint;
    if (stage === "transcription_empty") {
      showToast("No te escuché bien — probá de nuevo.", "warn");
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
    if (agentModeOn) {
      submitAgentTask(text);
      return;
    }
    callApi("submit_text", text);
  }
  window.jarvisSubmitText = submitText; // usado por panels.js (botones rápidos)

  async function submitAgentTask(description) {
    addMessage("user", description);
    const result = await callApi("start_task", description);
    if (result && result.error) {
      addMessage("system", `No se pudo iniciar la tarea: ${result.error}`);
      return;
    }
    showToast(`Tarea de agente iniciada: ${description}`, "dim");
    if (window.jarvisPanels) window.jarvisPanels.onTask(result);
    window.jarvisShowPanel("agent");
  }

  el.sendBtn.addEventListener("click", submitText);
  el.textInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") submitText();
  });

  // --- Toggle "Agente" (Mission Control): con el toggle activo, enviar un
  // mensaje lanza una Task real vía AgentRuntime en vez de un turno normal
  // de chat — el chat sigue funcionando exactamente igual sin el toggle.
  function setAgentMode(enabled) {
    agentModeOn = enabled;
    el.agentToggle.dataset.on = String(agentModeOn);
    el.textInput.placeholder = agentModeOn
      ? "Describí la tarea para el agente..."
      : "Escribe un mensaje para JARVIS...";
  }

  el.agentToggle?.addEventListener("click", () => setAgentMode(!agentModeOn));

  el.newChatBtn?.addEventListener("click", () => {
    callApi("new_chat");
    showToast("Nueva conversación — historial limpio.", "ok");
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
    closeQuickBar();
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

  function cancelConfirm() {
    if (pendingConfirmId === null) return;
    // Distinto de NEGAR: además de negar esta acción puntual, corta la
    // tarea de agente activa si hay una — "pará todo" en vez de "seguí
    // sin esto" (composición ya hecha del lado de Python).
    callApi("cancel_confirmation", pendingConfirmId);
    pendingConfirmId = null;
    el.body.classList.remove("confirm-open");
  }

  el.confirmAllow.addEventListener("click", () => resolveConfirm(true));
  el.confirmDeny.addEventListener("click", () => resolveConfirm(false));
  el.confirmCancel?.addEventListener("click", cancelConfirm);

  // --- Notificaciones no intrusivas (toast) -----------------------------

  function showToast(text, tone) {
    if (!el.toastStack) return;
    const toast = document.createElement("div");
    toast.className = `toast toast-${tone || "dim"}`;
    toast.textContent = text;
    el.toastStack.appendChild(toast);
    requestAnimationFrame(() => toast.classList.add("show"));
    setTimeout(() => {
      toast.classList.remove("show");
      setTimeout(() => toast.remove(), 300);
    }, 4500);
  }
  window.jarvisShowToast = showToast; // usado por panels.js

  const _toastedTaskStatus = {};

  function maybeToastForTask(task) {
    if (!task || !task.task_id) return;
    if (_toastedTaskStatus[task.task_id] === task.status) return;
    _toastedTaskStatus[task.task_id] = task.status;
    if (task.status === "completed") showToast(`Tarea completada: ${task.description}`, "ok");
    else if (task.status === "failed") showToast(`Tarea falló: ${task.description}`, "danger");
    else if (task.status === "cancelled") showToast(`Tarea cancelada: ${task.description}`, "warn");
  }

  // --- Prompt de autostart (primer arranque) -------------------------------

  function resolveAutostartPrompt(enable) {
    el.autostartBackdrop.classList.remove("open");
    if (enable) callApi("enable_autostart");
    callApi("mark_autostart_prompted");
  }

  el.autostartYes.addEventListener("click", () => resolveAutostartPrompt(true));
  el.autostartNo.addEventListener("click", () => resolveAutostartPrompt(false));

  // --- Quick command (Fase E: Desktop Access) -----------------------------
  // Overlay liviano (Ctrl+K) dentro de la MISMA ventana — no es un segundo
  // hotkey global ni una segunda ventana: es un atajo de teclado normal de
  // página web, activo solo mientras JARVIS ya tiene el foco. Envía el
  // texto tal cual a `quick_command` (misma abstracción que el compositor
  // principal, `ApplicationController.send_message`) — no interpreta ni
  // reescribe el comando.

  function isAnyModalOpen() {
    return el.body.classList.contains("confirm-open") || el.autostartBackdrop.classList.contains("open");
  }

  function openQuickBar() {
    if (isAnyModalOpen()) return;
    el.quickBarInput.value = "";
    el.quickBarBackdrop.classList.add("open");
    el.quickBarInput.focus();
  }

  function closeQuickBar() {
    el.quickBarBackdrop.classList.remove("open");
  }

  function submitQuickCommand() {
    const text = el.quickBarInput.value.trim();
    if (!text) {
      closeQuickBar();
      return;
    }
    callApi("quick_command", text);
    closeQuickBar();
  }

  document.addEventListener("keydown", (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
      ev.preventDefault();
      if (el.quickBarBackdrop.classList.contains("open")) {
        closeQuickBar();
      } else {
        openQuickBar();
      }
    }
  });

  el.quickBarInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") submitQuickCommand();
    if (ev.key === "Escape") closeQuickBar();
  });

  el.quickBarBackdrop.addEventListener("click", (ev) => {
    if (ev.target === el.quickBarBackdrop) closeQuickBar();
  });

  // --- Campo de partículas (decorativo, reacciona al estado) -----------

  function initParticles() {
    const canvas = document.getElementById("particles");
    const ctx = canvas.getContext("2d");
    let w, h, dpr;
    const particles = [];
    // Atenuado (Fase Mission Control): menos partículas y brillo más bajo
    // — sigue reaccionando al estado real, pero sin el efecto "gaming".
    const COUNT = 26;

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
        const alpha = 0.1 + Math.abs(Math.sin(p.wobble)) * 0.22;

        ctx.beginPath();
        ctx.arc(x, y, p.size, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.globalAlpha = alpha;
        ctx.shadowBlur = 4;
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

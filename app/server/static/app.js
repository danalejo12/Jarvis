/* J.A.R.V.I.S. — Dashboard web (Etapa 2)
   Cliente del servidor aiohttp: WebSocket /ws + API HTTP /api/*
   100% vanilla JS, sin dependencias externas. */

(function () {
  "use strict";

  const THEMES = ["jarvis", "matrix", "sunset", "oceano", "mono"];
  const THEME_LABELS = { jarvis: "Jarvis", matrix: "Matrix", sunset: "Sunset", oceano: "Oceano", mono: "Mono" };
  const STATUS_LABELS = {
    idle: "EN ESPERA", listening: "ESCUCHANDO", thinking: "PENSANDO",
    executing: "EJECUTANDO", vision: "VISIONANDO", speaking: "HABLANDO",
    error: "ERROR", offline: "OFFLINE",
  };
  const RISK_LABELS = { 0: "RIESGO BAJO", 1: "RIESGO BAJO", 2: "RIESGO MEDIO", 3: "RIESGO ALTO", 4: "RIESGO CRÍTICO" };

  const $ = (sel) => document.querySelector(sel);

  let ws = null;
  let reconnectTimer = null;
  let currentStatus = "offline";
  let voiceMuted = localStorage.getItem("jarvis:voice-muted") === "1";
  const activityEntries = [];

  /* ---------------- tema ---------------- */

  function applyTheme(theme) {
    if (!THEMES.includes(theme)) theme = "jarvis";
    document.body.dataset.theme = theme;
    $("#themeLabel").textContent = THEME_LABELS[theme];
    localStorage.setItem("jarvis:theme", theme);
  }

  $("#themeBtn").addEventListener("click", () => {
    const current = document.body.dataset.theme || "jarvis";
    const next = THEMES[(THEMES.indexOf(current) + 1) % THEMES.length];
    applyTheme(next);
    toast("Tema: " + THEME_LABELS[next]);
  });

  applyTheme(localStorage.getItem("jarvis:theme") || "jarvis");

  /* ---------------- toast ---------------- */

  let toastTimer = null;
  function toast(text) {
    const el = $("#toast");
    el.textContent = text;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 2600);
  }

  /* ---------------- conexión WebSocket ---------------- */

  function diag(txt) {
    const el = $("#reconnectDiag");
    if (el) el.textContent = txt;
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const url = proto + "://" + location.host + "/ws";
    ws = new WebSocket(url);

    ws.onopen = () => {
      $("#connDot").classList.add("on");
      diag("open " + new Date().toLocaleTimeString());
      $("#reconnectOverlay").hidden = true;
    };

    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      dispatch(msg);
    };

    ws.onclose = (e) => {
      $("#connDot").classList.remove("on");
      setStatus("offline", "servidor desconectado");
      const code = (e && e.code !== undefined) ? e.code : "?";
      const clean = (e && e.wasClean === false) ? " anormal" : "";
      diag("close(" + code + ")" + clean + (e && e.reason ? " " + e.reason : "") + " " + new Date().toLocaleTimeString());
      $("#reconnectOverlay").hidden = false;
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connect, 2000);
    };

    ws.onerror = () => {
      diag("error (" + ws.readyState + ") " + new Date().toLocaleTimeString());
      ws.close();
    };
  }

  function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(obj));
      return true;
    }
    toast("Sin conexión con el servidor.");
    return false;
  }

  /* ---------------- dispatch de eventos ---------------- */

  function dispatch(msg) {
    switch (msg.type) {
      case "hello":
        renderConfig(msg.config || {});
        setStatus(msg.status || "idle", "listo");
        addActivity("ok", "Conectado al cerebro de JARVIS.");
        break;
      case "status":
        setStatus(msg.status || "idle", msg.detail && msg.detail.tool ? "tool: " + msg.detail.tool : "");
        break;
      case "message":
        addMessage(msg.role || "system", msg.text || "");
        if ((msg.role === "assistant") && !voiceMuted) speak(msg.text);
        break;
      case "toolStarted":
        addActivity("warn", "🧰 Ejecutando: " + (msg.name || "?"));
        $("#brainSub").textContent = msg.name || "";
        break;
      case "toolFinished":
        addActivity(msg.success ? "ok" : "error",
          (msg.success ? "✔ " : "✖ ") + (msg.name || "?") + (msg.success ? " listo" : " falló"));
        break;
      case "automation":
        addActivity("info", "⏱ [" + (msg.name || "automatización") + "] " + (msg.result || ""));
        addMessage("system", "⏱ Automatización \"" + (msg.name || "") + "\": " + (msg.result || ""));
        break;
      case "activity":
        if (msg.entry) addActivity(msg.entry.level || "info", msg.entry.text || "");
        break;
      case "confirm":
        showConfirm(msg);
        break;
      case "speakingWord":
        // Pulso de palabra (reservado: el TTS web se reproduce en el navegador)
        break;
      case "error":
        toast(msg.message || "Error del servidor.");
        addMessage("system", "⚠ " + (msg.message || "Error."));
        break;
      case "pong":
        break;
      default:
        break;
    }
  }

  /* ---------------- estado ---------------- */

  function setStatus(status, detail) {
    currentStatus = status;
    document.body.className = "state-" + (status || "idle");
    $("#statusText").textContent = STATUS_LABELS[status] || status.toUpperCase();
    if (!detail) $("#brainSub").textContent = "";
  }

  /* ---------------- chat ---------------- */

  const chatLog = $("#chatLog");

  function addMessage(role, text) {
    const empty = chatLog.querySelector(".empty-hint");
    if (empty) empty.remove();

    const el = document.createElement("div");
    el.className = "msg " + role;
    const time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    el.innerHTML = '<span class="msg-body"></span><span class="msg-meta"></span>';
    el.querySelector(".msg-body").textContent = role === "assistant" ? "JARVIS: " + text : text;
    el.querySelector(".msg-meta").textContent = time;
    chatLog.appendChild(el);
    chatLog.scrollTop = chatLog.scrollHeight;
  }

  $("#inputRow").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("#chatInput");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    send({ type: "chat", text: text });
  });

  $("#chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("#inputRow").dispatchEvent(new Event("submit"));
  });

  /* ---------------- voz ---------------- */

  let mediaRecorder = null;
  let audioChunks = [];
  let audioStream = null;
  let mediaStreamGain = null;
  let holding = false;

  async function startRecording() {
    if (holding) return;
    holding = true;
    $("#micBtn").classList.add("recording");
    const hint = $("#voiceHint");
    hint.hidden = false;
    hint.textContent = "grabando… hablá";
    hint.classList.add("recording");

    try {
      audioStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      holding = false;
      $("#micBtn").classList.remove("recording");
      hint.hidden = true;
      toast("No se pudo acceder al micrófono — revisá los permisos del navegador.");
      return;
    }

    const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus" : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
    audioChunks = [];
    mediaRecorder = new MediaRecorder(audioStream, mime ? { mimeType: mime } : undefined);
    mediaRecorder.ondataavailable = (ev) => { if (ev.data.size) audioChunks.push(ev.data); };
    mediaRecorder.start();
  }

  async function stopRecording() {
    if (!holding) return;
    holding = false;
    $("#micBtn").classList.remove("recording");
    const hint = $("#voiceHint");
    hint.classList.remove("recording");
    hint.textContent = "transcribiendo…";

    if (mediaRecorder) {
      const done = new Promise((res) => { mediaRecorder.onstop = res; });
      mediaRecorder.stop();
      await done;
    }
    if (audioStream) {
      audioStream.getTracks().forEach((t) => t.stop());
      audioStream = null;
    }
    const blob = new Blob(audioChunks, { type: mediaRecorder && mediaRecorder.mimeType ? mediaRecorder.mimeType : "audio/webm" });
    audioChunks = [];

    try {
      const resp = await fetch("/api/stt", { method: "POST", body: blob });
      const data = await resp.json();
      hint.hidden = true;
      const text = (data && data.text || "").trim();
      if (text) {
        addMessage("user", text);
        send({ type: "chat", text: text });
      } else {
        toast("No se escuchó nada claro.");
      }
    } catch {
      hint.hidden = true;
      toast("Falló la transcripción del audio.");
    }
  }

  $("#micBtn").addEventListener("mousedown", startRecording);
  $("#micBtn").addEventListener("mouseup", stopRecording);
  $("#micBtn").addEventListener("mouseleave", () => { if (holding) stopRecording(); });

  function speak(text) {
    if (!text || voiceMuted) return;
    const clean = text.replace(/\s+/g, " ").trim();
    if (!clean) return;
    fetch("/api/tts?text=" + encodeURIComponent(clean))
      .then((r) => {
        if (!r.ok) throw new Error("tts");
        return r.blob();
      })
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audio.onended = () => URL.revokeObjectURL(url);
        audio.play().catch(() => URL.revokeObjectURL(url));
      })
      .catch(() => { /* silencio: el TTS es best-effort */ });
  }

  /* ---------------- confirmación ---------------- */

  let pendingConfirmId = null;

  function showConfirm(msg) {
    pendingConfirmId = msg.requestId || null;
    $("#confirmTitle").textContent = msg.title || "Confirmación";
    $("#confirmMessage").textContent = msg.message || "";

    const badge = $("#riskBadge");
    const risk = Number(msg.riskLevel) || 0;
    if (msg.toolName) {
      badge.hidden = false;
      badge.textContent = (msg.riskLabel || RISK_LABELS[risk] || "RIESGO") + (msg.toolName ? " · " + msg.toolName : "");
      badge.className = "risk-badge r" + Math.min(Math.max(risk, 0), 4);
    } else {
      badge.hidden = true;
    }

    const details = $("#confirmDetails");
    if (msg.details) {
      details.hidden = false;
      details.textContent = msg.details;
    } else {
      details.hidden = true;
    }

    const params = $("#confirmParams");
    if (msg.parameters && Object.keys(msg.parameters).length) {
      params.hidden = false;
      let html = "<table><tr><th>Parámetro</th><th>Valor</th></tr>";
      Object.entries(msg.parameters).forEach(([k, v]) => {
        const val = (typeof v === "object" && v !== null) ? JSON.stringify(v) : String(v);
        html += "<tr><td>" + escapeHtml(k) + "</td><td>" + escapeHtml(val) + "</td></tr>";
      });
      html += "</table>";
      params.innerHTML = html;
    } else {
      params.hidden = true;
    }

    $("#confirmBackdrop").hidden = false;
  }

  function escapeHtml(s) {
    const div = document.createElement("div");
    div.textContent = s;
    return div.innerHTML;
  }

  function answerConfirm(answer) {
    if (pendingConfirmId !== null) {
      send({ type: "confirm", requestId: pendingConfirmId, answer: answer });
      pendingConfirmId = null;
    }
    $("#confirmBackdrop").hidden = true;
  }

  $("#confirmYes").addEventListener("click", () => answerConfirm(true));
  $("#confirmNo").addEventListener("click", () => answerConfirm(false));
  $("#confirmBackdrop").addEventListener("click", (e) => {
    if (e.target === $("#confirmBackdrop")) answerConfirm(false);
  });

  /* ---------------- actividad ---------------- */

  const feed = $("#activityFeed");

  function addActivity(level, text) {
    const empty = feed.querySelector(".empty-hint");
    if (empty) empty.remove();

    const time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const entry = document.createElement("div");
    entry.className = "act " + (level || "info");
    const spanT = document.createElement("span");
    spanT.className = "act-time";
    spanT.textContent = time;
    const spanX = document.createElement("span");
    spanX.className = "act-text";
    spanX.textContent = text;
    entry.appendChild(spanT);
    entry.appendChild(spanX);
    feed.appendChild(entry);

    activityEntries.push(entry);
    while (activityEntries.length > 50) {
      const old = activityEntries.shift();
      if (old && old.parentNode) old.parentNode.removeChild(old);
    }
  }

  /* ---------------- config ---------------- */

  function renderConfig(config) {
    const rows = [
      ["Proveedor", config.provider || config.proveedor || "—"],
      ["Modelo", config.model || "—"],
      ["Modo de costo", config.costMode || "—"],
      ["Tools", config.tools !== undefined ? String(config.tools) : "—"],
      ["Vault", config.vault || "—"],
      ["Servidor", location.host],
      ["Conexión", "WebSocket ✔"],
    ];
    let html = "";
    rows.forEach(([k, v]) => {
      html += '<div class="cfg-row"><span class="k">' + escapeHtml(k) + '</span><span class="v">' + escapeHtml(v) + '</span></div>';
    });
    $("#configCard").innerHTML = html;

    if (config.provider) {
      $("#brainSub").textContent = config.provider + " · " + (config.model || "");
    }
  }

  /* ---------------- cerebro animado ---------------- */

  const canvas = $("#brain");
  const ctx = canvas.getContext("2d");
  let dpr = window.devicePixelRatio || 1;

  function resize() {
    const rect = canvas.getBoundingClientRect();
    canvas.width = Math.max(50, Math.floor(rect.width * dpr));
    canvas.height = Math.max(50, Math.floor(rect.height * dpr));
  }
  window.addEventListener("resize", resize);
  resize();

  function themeColors() {
    const theme = document.body.dataset.theme || "jarvis";
    const el = getComputedStyle(document.body);
    return {
      accent: el.getPropertyValue("--accent").trim() || "#4da6ff",
      accent2: el.getPropertyValue("--accent2").trim() || "#8f7bff",
      err: el.getPropertyValue("--err").trim() || "#ff5470",
      ok: el.getPropertyValue("--ok").trim() || "#39d98a",
    };
  }

  const PALETTES = {
    idle:    ["#4da6ff", "#8f7bff"],
    listening: ["#00e5ff", "#7b61ff"],
    thinking: ["#8f7bff", "#ff2d95"],
    executing: ["#ffb84d", "#ff7a40"],
    vision:   ["#39d98a", "#00e5ff"],
    speaking: ["#ff2d95", "#ff7a40"],
    error:    ["#ff5470", "#7a1f2e"],
    offline:  ["#55606e", "#3a4350"],
  };

  const T = { t: 0, orbe: 0.25, ring: 0.5, particlesOn: true };
  const spheres = Array.from({ length: 24 }, (_, i) => ({ a: i * 0.52, r: 0.72 + (i % 5) * 0.1, v: 0.008 + (i % 3) * 0.003 }));

  function stateColors(state) {
    const base = PALETTES[state] || PALETTES.idle;
    const c = themeColors();
    return [base[0], base[1], c.accent, c.accent2, c.err];
  }

  function drawBrain() {
    const w = canvas.width, h = canvas.height;
    const cx = w / 2, cy = h / 2;
    const R = Math.min(w, h) * 0.36;
    ctx.clearRect(0, 0, w, h);

    const state = currentStatus;
    const pal = stateColors(state);
    const c0 = pal[0], c1 = pal[1];
    const speed = state === "thinking" ? 2.2 : state === "executing" ? 1.6 : state === "listening" ? 1.2 : state === "speaking" ? 1.8 : state === "error" ? 0.7 : 1;
    const active = state !== "offline";
    const t = T.t * speed;

    // resplandor central
    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 1.6);
    glow.addColorStop(0, c0 + hexA("55"));
    glow.addColorStop(0.5, c0 + hexA("14"));
    glow.addColorStop(1, c0 + hexA("00"));
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, w, h);

    // anillos concéntricos (órbitas)
    for (let i = 0; i < 3; i++) {
      ctx.beginPath();
      ctx.arc(cx, cy, R * (0.55 + i * 0.16), 0, Math.PI * 2);
      ctx.strokeStyle = (i % 2 ? c1 : c0) + hexA("55");
      ctx.lineWidth = 1 + i * 0.6;
      ctx.setLineDash([6 + i * 3, 12 - i * 2]);
      ctx.lineDashOffset = -t * (8 + i * 6);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // esfera de estructura (partículas orbitando)
    spheres.forEach((s, i) => {
      const x = cx + Math.cos(s.a + t * s.v) * R * s.r;
      const y = cy + Math.sin(s.a + t * s.v) * R * s.r;
      const z = Math.sin(s.a * 2 + t) * 0.5; // pseudo-profundidad
      const size = 1.4 + (z + 0.5) * 2.2;
      ctx.beginPath();
      ctx.arc(x, y, size, 0, Math.PI * 2);
      ctx.fillStyle = (i % 3 === 0 ? c1 : c0) + hexA(Math.round(90 + z * 80));
      ctx.fill();
    });

    // núcleo (orbe principal)
    const core = ctx.createRadialGradient(cx - R * 0.15, cy - R * 0.2, R * 0.05, cx, cy, R * 0.62);
    core.addColorStop(0, c1 + hexA("cc"));
    core.addColorStop(0.55, c0 + hexA("88"));
    core.addColorStop(1, c0 + hexA("00"));
    ctx.beginPath();
    ctx.arc(cx, cy, R * 0.6, 0, Math.PI * 2);
    ctx.fillStyle = core;
    ctx.fill();

    // borde brillante del núcleo
    ctx.beginPath();
    ctx.arc(cx, cy, R * 0.6, 0, Math.PI * 2);
    ctx.strokeStyle = c0 + hexA("aa");
    ctx.lineWidth = 2;
    ctx.stroke();

    // ondas radiales (listening/speaking)
    if (state === "listening" || state === "speaking" || state === "vision") {
      if (state === "vision") {
        // scanline estilo radar
        const ang = t * 0.03;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(cx + Math.cos(ang) * R * 1.5, cy + Math.sin(ang) * R * 1.5);
        ctx.strokeStyle = c1 + hexA("66");
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(cx, cy, R * (0.3 + 0.5 * ((Math.sin(t * 0.05) + 1) / 2)), 0, Math.PI * 2);
        ctx.strokeStyle = c0 + hexA("88");
        ctx.lineWidth = 1.5;
        ctx.stroke();
      } else {
        for (let i = 0; i < 4; i++) {
          const phase = (T.t * (state === "speaking" ? 0.09 : 0.08) + i * 0.25) % 1;
          ctx.beginPath();
          ctx.arc(cx, cy, R * (0.6 + phase * 0.55), 0, Math.PI * 2);
          ctx.strokeStyle = c0 + hexA(Math.round(120 * (1 - phase)));
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
      }
    }

    // parpadeo caótico en error
    if (state === "error") {
      ctx.beginPath();
      ctx.arc(cx, cy, R * (0.6 + Math.random() * 0.08), 0, Math.PI * 2);
      ctx.strokeStyle = pal[4] + hexA("88");
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    // rotación lenta del conjunto
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(Math.sin(T.t * 0.05) * 0.06);
    ctx.restore();

    if (!active) {
      ctx.fillStyle = "rgba(5,7,11,0.35)";
      ctx.fillRect(0, 0, w, h);
    }
  }

  function hexA(a) {
    // a ya es un string hex válido ("00".."ff"); solo se pasa tal cual.
    return a;
  }

  function animate() {
    if (!document.hidden) {
      T.t += 1;
      drawBrain();
    }
    requestAnimationFrame(animate);
  }
  animate();

  /* ---------------- arranque ---------------- */

  connect();
})();
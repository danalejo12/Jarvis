/* J.A.R.V.I.S. — Dashboard web (Etapa 2)
   Cliente del servidor aiohttp: WebSocket /ws + API HTTP /api/*
   100% vanilla JS, sin dependencias externas. */

(function () {
  "use strict";

  const THEMES = ["jarvis", "matrix", "sunset", "oceano", "mono"];
  const THEME_LABELS = { jarvis: "Jarvis", matrix: "Matrix", sunset: "Sunset", oceano: "Oceano", mono: "Mono" };
  const STATUS_LABELS = {
    idle: "Disponible", listening: "Escuchando", thinking: "Pensando…",
    executing: "Trabajando…", vision: "Analizando…", speaking: "Respondiendo",
    error: "Revisa el resultado", offline: "Sin conexión",
  };
  const RISK_LABELS = { 0: "RIESGO BAJO", 1: "RIESGO BAJO", 2: "RIESGO MEDIO", 3: "RIESGO ALTO", 4: "RIESGO CRÍTICO" };

  const $ = (sel) => document.querySelector(sel);

  let ws = null;
  let reconnectTimer = null;
  let currentStatus = "offline";
  let brainDirty = true;
  let voiceMuted = localStorage.getItem("jarvis:voice-muted") !== "0";
  let busy = false;
  let uploading = false;
  let selectedFile = null;
  let previewUrl = null;
  let cameraEnabled = false;
  let pendingDraft = null;
  let pendingReset = false;
  let panelReturnFocus = null;
  const welcomeTemplate = $("#welcomePanel").cloneNode(true);
  const activityEntries = [];

  /* ---------------- tema ---------------- */

  function applyTheme(theme) {
    if (!THEMES.includes(theme)) theme = "jarvis";
    document.body.dataset.theme = theme;
    brainDirty = true;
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
      $("#connDot").title = "Conectado al servidor";
      updateComposer();
    };

    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      dispatch(msg);
    };

    ws.onclose = (e) => {
      pendingReset = false;
      $("#connDot").classList.remove("on");
      $("#connDot").title = "Servidor desconectado";
      setStatus("offline", "servidor desconectado");
      const code = (e && e.code !== undefined) ? e.code : "?";
      const clean = (e && e.wasClean === false) ? " anormal" : "";
      diag("close(" + code + ")" + clean + (e && e.reason ? " " + e.reason : "") + " " + new Date().toLocaleTimeString());
      $("#reconnectOverlay").hidden = false;
      if (pendingConfirmId !== null) closeConfirm();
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
      try { ws.send(JSON.stringify(obj)); return true; }
      catch { toast("No se pudo enviar. Tu mensaje sigue en el editor."); return false; }
    }
    toast("Sin conexión con el servidor.");
    return false;
  }

  /* ---------------- dispatch de eventos ---------------- */

  function dispatch(msg) {
    switch (msg.type) {
      case "hello":
        renderConfig(msg.config || {});
        loadBusinessMetrics();
        loadHands();
        setStatus(msg.status || "idle", "listo");
        addActivity("ok", "Conectado al cerebro de JARVIS.");
        break;
      case "status":
        setStatus(msg.status || "idle", msg.detail && msg.detail.tool ? "tool: " + msg.detail.tool : "");
        break;
      case "message":
        if (msg.role === "user") acknowledgeDraft(msg.text);
        addMessage(msg.role || "system", msg.text || "", msg.ts);
        if ((msg.role === "assistant") && !voiceMuted) speak(msg.text);
        break;
      case "history":
        if (pendingReset && !(msg.messages || []).length) {
          pendingReset = false; pendingDraft = null; clearAttachment();
          $("#chatInput").value = ""; $("#chatInput").dispatchEvent(new Event("input")); $("#chatInput").focus();
          setBusy(false);
        }
        chatLog.replaceChildren();
        for (const entry of (msg.messages || [])) {
          if (entry.role === "user") acknowledgeDraft(entry.text);
          addMessage(entry.role || "system", entry.text || "");
        }
        if (!chatLog.children.length) chatLog.append(welcomeTemplate.cloneNode(true));
        if (chatLog.querySelector(".welcome")) chatLog.scrollTop = 0;
        $("#jumpLatest").hidden = true;
        break;
      case "toolStarted":
        addActivity("warn", "🧰 Ejecutando: " + (msg.name || "?"));
        $("#brainSub").textContent = msg.name || "";
        break;
      case "toolFinished":
        addActivity(msg.success ? "ok" : "error",
          (msg.success ? "✔ " : "✖ ") + (msg.name || "?") + (msg.success ? " listo" : " falló"));
        if (["autorizar_gmail", "comprobar_outlook", "vincular_whatsapp"].includes(msg.name)) loadHands();
        break;
      case "artifact":
        addArtifact(msg);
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
        pendingReset = false;
        toast(msg.message || "Error del servidor.");
        addMessage("system", "⚠ " + (msg.message || "Error."));
        setBusy(false);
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
    brainDirty = true;
    document.body.className = "state-" + (status || "idle");
    $("#statusText").textContent = STATUS_LABELS[status] || status.toUpperCase();
    $("#brainState").textContent = STATUS_LABELS[status] || "Disponible";
    $("#brainSub").textContent = detail || (status === "idle" ? "Listo para tu próxima tarea" : "");
    setBusy(["thinking", "executing", "vision", "listening"].includes(status));
  }

  function connected() { return ws && ws.readyState === WebSocket.OPEN; }
  function updateComposer() {
    const blocked = !connected() || busy || uploading || pendingReset;
    $("#sendBtn").disabled = blocked || (!$("#chatInput").value.trim() && !selectedFile);
    for (const id of ["attachBtn", "screenScanBtn", "newChatBtn", "mobileNewChatBtn"]) $("#" + id).disabled = blocked;
    $("#cameraScanBtn").disabled = blocked || !cameraEnabled;
    $("#micBtn").disabled = recordingStarting || transcribing || (blocked && !holding);
    $("#removeAttachment").disabled = uploading;
    document.querySelectorAll("[data-connect]").forEach(button => { button.disabled = blocked; });
    $("#stopBtn").disabled = uploading || pendingReset || !connected();
  }
  function setBusy(value) {
    busy = value;
    $("#workingBar").hidden = !busy && !uploading && !pendingReset;
    $("#workingText").textContent = pendingReset ? "Preparando nueva conversación…" : uploading ? "Enviando tu archivo…" : "JARVIS está trabajando…";
    updateComposer();
  }
  function submitChat(text) {
    if (busy || uploading || pendingReset) { toast("JARVIS está trabajando. Puedes preparar tu siguiente mensaje."); return false; }
    if (!send({type: "chat", text})) return false;
    setBusy(true); return true;
  }
  function acknowledgeDraft(text) {
    if (!pendingDraft || pendingDraft.text !== text) return;
    const input = $("#chatInput");
    if (input.value === pendingDraft.value) { input.value = ""; input.dispatchEvent(new Event("input")); }
    pendingDraft = null;
  }

  function selectPanel(name, openDrawer = false) {
    const names = ["connections", "activity", "system"];
    if (!names.includes(name)) return;
    document.querySelectorAll("[data-tab]").forEach(button => {
      const selected = button.dataset.tab === name;
      button.setAttribute("aria-selected", String(selected)); button.tabIndex = selected ? 0 : -1;
      $("#" + button.getAttribute("aria-controls")).hidden = !selected;
    });
    if (openDrawer && matchMedia("(max-width: 1080px)").matches) {
      panelReturnFocus = document.activeElement;
      $("#workspacePanel").classList.add("open"); $("#panelShade").hidden = false;
      $("#panelToggle").setAttribute("aria-expanded", "true");
      $("#workspacePanel").setAttribute("role", "dialog"); $("#workspacePanel").setAttribute("aria-modal", "true");
      for (const element of [$(".topbar"), $(".chat-panel"), $(".workspace-rail")]) element.inert = true;
      $("#panelClose").focus();
    }
  }
  function closePanel() {
    const wasOpen = $("#workspacePanel").classList.contains("open");
    $("#workspacePanel").classList.remove("open"); $("#panelShade").hidden = true;
    $("#panelToggle").setAttribute("aria-expanded", "false");
    $("#workspacePanel").removeAttribute("role"); $("#workspacePanel").removeAttribute("aria-modal");
    if (wasOpen) for (const element of [$(".topbar"), $(".chat-panel"), $(".workspace-rail")]) element.inert = false;
    if (panelReturnFocus?.isConnected) panelReturnFocus.focus(); panelReturnFocus = null;
  }
  document.querySelectorAll("[data-open-panel]").forEach(button => button.addEventListener("click", () => selectPanel(button.dataset.openPanel, true)));
  document.querySelectorAll("[data-tab]").forEach(button => {
    button.addEventListener("click", () => selectPanel(button.dataset.tab));
    button.addEventListener("keydown", event => {
      const tabs = [...document.querySelectorAll("[data-tab]")]; let index = tabs.indexOf(button);
      if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      index = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      selectPanel(tabs[index].dataset.tab); tabs[index].focus();
    });
  });
  $("#panelToggle").addEventListener("click", () => $("#workspacePanel").classList.contains("open") ? closePanel() : selectPanel("connections", true));
  for (const id of ["panelClose", "panelShade", "conversationNav"]) $("#" + id).addEventListener("click", closePanel);
  window.addEventListener("resize", () => { if (!matchMedia("(max-width:1080px)").matches) closePanel(); });
  $("#retryConnection").addEventListener("click", () => {
    if (ws && ws.readyState <= WebSocket.OPEN) return;
    clearTimeout(reconnectTimer); connect();
  });

  /* ---------------- chat ---------------- */

  const chatLog = $("#chatLog");
  function nearBottom() { return chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight < 90; }
  function scrollAfterAppend(follow) {
    if (follow) chatLog.scrollTop = chatLog.scrollHeight;
    $("#jumpLatest").hidden = nearBottom();
  }
  chatLog.addEventListener("scroll", () => { $("#jumpLatest").hidden = nearBottom(); });
  $("#jumpLatest").addEventListener("click", () => { chatLog.scrollTop = chatLog.scrollHeight; $("#jumpLatest").hidden = true; });
  function fillPrompt(text) {
    const input = $("#chatInput");
    if (input.value.trim()) { toast("Ya tienes un borrador. Envíalo o bórralo antes de elegir otra sugerencia."); input.focus(); return; }
    input.value = text; input.dispatchEvent(new Event("input")); closePanel(); input.focus();
  }
  chatLog.addEventListener("click", event => {
    const button = event.target.closest("[data-prompt]"); if (button) fillPrompt(button.dataset.prompt);
  });

  function addArtifact(artifact) {
    if (!/^[a-f0-9]{32}$/.test(artifact.id || "")) return;
    const url = "/api/artifacts/" + artifact.id;
    const follow = nearBottom();
    const card = document.createElement("div");
    card.className = "artifact-card";
    if (artifact.image) {
      const image = document.createElement("img");
      image.src = url;
      image.alt = artifact.name || "Imagen generada";
      image.loading = "lazy";
      card.append(image);
    }
    const link = document.createElement("a");
    link.href = url;
    link.download = artifact.name || "archivo";
    link.textContent = "Descargar " + (artifact.name || "archivo");
    card.append(link);
    chatLog.querySelector(".welcome")?.remove();
    chatLog.append(card);
    scrollAfterAppend(follow);
  }

  function addMessage(role, text, timestamp) {
    if (!["user", "assistant", "system"].includes(role)) role = "system";
    if (role === "system" && chatLog.querySelector(".welcome")) { addActivity("info", text); return; }
    const follow = nearBottom();
    const empty = role === "system" ? null : chatLog.querySelector(".welcome");
    if (empty) empty.remove();

    const el = document.createElement("article");
    el.className = "msg " + role;
    const date = timestamp ? new Date(timestamp) : null;
    const time = date && !Number.isNaN(date.getTime()) ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
    const body = document.createElement("div"); body.className = "msg-body";
    const meta = document.createElement("span"); meta.className = "msg-meta"; meta.textContent = time;
    if (role === "assistant") {
      const heading = document.createElement("div"); heading.className = "msg-heading";
      const avatar = document.createElement("span"); avatar.className = "msg-avatar"; avatar.textContent = "◈"; avatar.setAttribute("aria-hidden", "true");
      const label = document.createElement("span"); label.className = "msg-role"; label.textContent = "JARVIS";
      heading.append(avatar, label, meta); el.append(heading);
      window.JarvisFormat.render(body, text);
      const actions = document.createElement("div"); actions.className = "msg-actions";
      const copy = document.createElement("button"); copy.type = "button"; copy.className = "msg-copy"; copy.textContent = "Copiar respuesta";
      copy.addEventListener("click", () => window.JarvisFormat.copyText(text, copy)); actions.append(copy);
      el.append(body, actions);
    } else { body.textContent = text; el.append(body, meta); }
    chatLog.appendChild(el);
    scrollAfterAppend(follow);
  }

  $("#inputRow").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = $("#chatInput");
    const text = input.value.trim();
    if (selectedFile) { await uploadAttachment(text); return; }
    if (!text) return;
    const draft = {text, value: input.value};
    if (submitChat(text)) pendingDraft = draft;
  });

  $("#chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#inputRow").requestSubmit(); }
  });
  $("#chatInput").addEventListener("input", () => {
    const input = $("#chatInput"); input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 156) + "px"; updateComposer();
  });

  $("#attachBtn").addEventListener("click", () => $("#attachmentFile").click());
  function clearAttachment() {
    selectedFile = null;
    if (previewUrl) URL.revokeObjectURL(previewUrl); previewUrl = null;
    $("#attachmentPreview").hidden = true; $("#attachmentThumb").removeAttribute("src");
    $("#attachmentFile").value = ""; updateComposer();
  }
  function chooseAttachment(file) {
    if (!file) return;
    if (busy || uploading || pendingReset) { toast("Espera a que termine la tarea para adjuntar un archivo."); return; }
    if (!file.size || file.size > 20 * 1024 * 1024) { toast("El archivo debe tener contenido y pesar hasta 20 MB."); return; }
    const extension = "." + file.name.split(".").pop().toLowerCase();
    if (!$("#attachmentFile").accept.split(",").includes(extension)) { toast("Ese formato no está admitido. Usa una imagen o documento de los formatos indicados."); return; }
    clearAttachment(); selectedFile = file;
    $("#attachmentName").textContent = file.name;
    $("#attachmentSize").textContent = (file.size / 1024 < 1024 ? Math.ceil(file.size / 1024) + " KB" : (file.size / 1024 / 1024).toFixed(1) + " MB") + " · Listo para enviar";
    $("#attachmentPreview").hidden = false;
    const image = $("#attachmentThumb"); image.hidden = ![".png", ".jpg", ".jpeg", ".webp", ".gif"].includes(extension);
    if (!image.hidden) { previewUrl = URL.createObjectURL(file); image.src = previewUrl; }
    updateComposer(); $("#chatInput").focus();
  }
  $("#attachmentFile").addEventListener("change", event => { chooseAttachment(event.target.files[0]); event.target.value = ""; });
  $("#removeAttachment").addEventListener("click", () => { clearAttachment(); $("#chatInput").focus(); });
  for (const kind of ["dragover", "drop"]) document.addEventListener(kind, event => {
    if (!event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    $("#inputRow").classList.toggle("drag-over", kind === "dragover");
    if (kind === "drop") {
      if (event.dataTransfer.files.length > 1) toast("Adjunta un archivo por mensaje.");
      else chooseAttachment(event.dataTransfer.files[0]);
    }
  });
  document.addEventListener("dragleave", event => { if (!event.relatedTarget) $("#inputRow").classList.remove("drag-over"); });
  async function uploadAttachment(text) {
    if (busy || uploading || pendingReset || !connected()) { toast("Espera a que JARVIS esté disponible para enviar el archivo."); return; }
    const file = selectedFile; const prompt = text || "Analiza el archivo adjunto";
    uploading = true; setBusy(true);
    const form = new FormData();
    form.append("file", file);
    try {
      const response = await fetch("/api/attachments?prompt=" + encodeURIComponent(prompt), {method: "POST", body: form});
      if (!response.ok) throw new Error(response.status === 413 ? "El archivo supera el tamaño permitido" : "El servidor rechazó el archivo (" + response.status + ")");
      // Do not erase text the user has edited while the upload was in flight.
      if ($("#chatInput").value.trim() === text) $("#chatInput").value = "";
      clearAttachment(); $("#chatInput").dispatchEvent(new Event("input"));
      addActivity("info", "Archivo recibido: " + file.name);
    } catch (error) { toast("No se pudo enviar: " + error.message + ". Conservamos el archivo y tu mensaje."); setBusy(false); }
    finally { uploading = false; setBusy(busy); }
  }

  function requestVision(kind) {
    const isCamera = kind === "camera";
    const text = isCamera
      ? "Usa analizar_camara para decirme qué ve la cámara ahora."
      : "Usa analizar_pantalla para describir lo que hay en mi pantalla ahora.";
    if (!submitChat(text)) return;
    addActivity("warn", isCamera ? "Solicitando acceso a la cámara…" : "Solicitando análisis de pantalla…");
  }

  $("#screenScanBtn").addEventListener("click", () => requestVision("screen"));
  $("#cameraScanBtn").addEventListener("click", () => requestVision("camera"));

  $("#brainSetupBtn").addEventListener("click", () => fillPrompt("Usa estado_cerebro y dime cómo abrir mi memoria en Obsidian."));
  $("#refreshHands").addEventListener("click", loadHands);

  async function loadHands() {
    const card = $("#handsCard");
    const refresh = $("#refreshHands"); refresh.disabled = true;
    try {
      const response = await fetch("/api/capabilities", { cache: "no-store" });
      if (!response.ok) throw new Error("Sin datos");
      const capabilities = await response.json();
      const hands = capabilities.hands;
      cameraEnabled = capabilities.cameraEnabled === true;
      $("#cameraScanBtn").title = cameraEnabled ? "Analizar la cámara" : "La cámara no está habilitada en la configuración";
      if (!hands) throw new Error("Reinicia JARVIS para cargar las capacidades");
      const documentReady = hands.documentos.docx && hands.documentos.openpyxl && hands.documentos.fpdf;
      const rows = [
        {label:"Gmail", icon:"M", status:!hands.gmail.oauth_cliente_presente ? "Preparación pendiente. Configura el acceso de Google." : hands.gmail.token_presente ? "Sesión guardada. Falta verificar el buzón." : "Preparado para autorizar tu cuenta.", action:"Conectar Gmail", connect:true, prompt:"Usa autorizar_gmail para conectar mi Gmail. Si falta la configuración, explícame el primer paso."},
        {label:"Hotmail / Outlook", icon:"O", status:!hands.outlook.cliente_configurado ? "Preparación pendiente. Configura el acceso de Microsoft." : hands.outlook.token_presente ? "Sesión guardada. Falta verificar el buzón." : "Preparado para vincular tu cuenta.", action:"Conectar Outlook", connect:true, prompt:"Usa vincular_outlook para conectar mi Hotmail/Outlook. Si falta la configuración, explícame el primer paso."},
        {label:"WhatsApp", icon:"W", status:!hands.whatsapp.dependencias_instaladas ? "Preparación pendiente. Faltan dependencias del puente." : hands.whatsapp.sesion_guardada ? "Sesión guardada. Falta verificar la conexión." : "Escanea el QR desde tus dispositivos vinculados.", action:"Vincular WhatsApp", connect:true, prompt:"Usa vincular_whatsapp y entrégame la imagen local del QR para escanearlo."},
        {label:"Documentos", icon:"▤", ready:documentReady, status:documentReady ? "Word, Excel y PDF disponibles." : "Faltan componentes para crear documentos.", action:"Crear documento", prompt:"Quiero crear un documento. Ayúdame a definir su contenido y formato."},
        {label:"Fotografías", icon:"▧", ready:true, status:hands.fotos.ia_clave_configurada ? "Ajustes locales disponibles. IA configurada; acceso sin verificar." : "Ajustes locales disponibles para tus imágenes.", action:"Editar una foto", prompt:"Quiero editar una fotografía. Te adjuntaré la imagen y te diré los cambios que necesito."},
        {label:"Obsidian", icon:"✧", ready:hands.cerebro.vault_registrado === true, status:hands.cerebro.vault_registrado === false ? "Abre la carpeta de memoria como vault para ver el cerebro." : "Panel de memoria y actividad disponible.", action:"Ver mi memoria", prompt:"Usa estado_cerebro y dime cómo abrir mi memoria en Obsidian."},
      ];
      card.replaceChildren();
      for (const item of rows) {
        const row = document.createElement("article"); row.className = "integration-card";
        const top = document.createElement("div"); top.className = "integration-top";
        const icon = document.createElement("span"); icon.className = "integration-icon"; icon.textContent = item.icon; icon.setAttribute("aria-hidden", "true");
        const title = document.createElement("h3"); title.textContent = item.label;
        const dot = document.createElement("span"); dot.className = "integration-dot" + (item.ready ? " ready" : ""); dot.setAttribute("aria-hidden", "true");
        const text = document.createElement("p"); text.textContent = item.status;
        const button = document.createElement("button"); button.type = "button"; button.className = "text-btn"; button.textContent = item.action + " ↗";
        if (item.connect) button.dataset.connect = "true";
        button.addEventListener("click", () => {
          if (item.connect) { if (submitChat(item.prompt)) closePanel(); }
          else fillPrompt(item.prompt);
        });
        top.append(icon, title, dot); row.append(top, text, button); card.append(row);
      }
      const link = $("#openBrainLink");
      if (hands.cerebro.vault_registrado !== false && hands.cerebro.obsidian_uri?.startsWith("obsidian://open?")) {
        link.href = hands.cerebro.obsidian_uri; link.hidden = false; $("#brainSetupBtn").hidden = true;
      } else { link.hidden = true; $("#brainSetupBtn").hidden = false; }
    } catch (error) { card.textContent = error.message || "Estado no disponible."; }
    finally { refresh.disabled = false; updateComposer(); }
  }

  /* ---------------- voz ---------------- */

  let mediaRecorder = null;
  let audioChunks = [];
  let audioStream = null;
  let mediaStreamGain = null;
  let holding = false;
  let recordingStarting = false;
  let transcribing = false;

  function updateVoiceToggle() {
    const button = $("#voiceToggle"); button.setAttribute("aria-pressed", String(!voiceMuted));
    button.setAttribute("aria-label", voiceMuted ? "Activar voz de las respuestas" : "Silenciar voz de las respuestas");
    button.title = voiceMuted ? "Respuestas de voz desactivadas" : "Respuestas de voz activadas";
  }
  let currentAudio = null;
  $("#voiceToggle").addEventListener("click", () => {
    voiceMuted = !voiceMuted; localStorage.setItem("jarvis:voice-muted", voiceMuted ? "1" : "0");
    if (voiceMuted && currentAudio) currentAudio.pause(); updateVoiceToggle();
    toast(voiceMuted ? "Respuestas de voz desactivadas" : "Respuestas de voz activadas");
  });
  updateVoiceToggle();

  async function startRecording() {
    if (holding || recordingStarting) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { toast("Este navegador no permite grabar audio. Puedes escribir tu mensaje."); return; }
    recordingStarting = true; $("#micBtn").disabled = true;
    holding = true;
    $("#micBtn").classList.add("recording");
    const hint = $("#voiceHint");
    hint.hidden = false;
    hint.textContent = "Preparando micrófono…";
    hint.classList.add("recording");

    try {
      audioStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus" : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
    audioChunks = [];
    mediaRecorder = new MediaRecorder(audioStream, mime ? { mimeType: mime } : undefined);
    mediaRecorder.ondataavailable = (ev) => { if (ev.data.size) audioChunks.push(ev.data); };
      mediaRecorder.start(); hint.textContent = "Grabando. Pulsa el micrófono para terminar.";
      $("#micBtn").setAttribute("aria-pressed", "true");
    } catch {
      holding = false; audioStream?.getTracks().forEach(track => track.stop()); audioStream = null;
      $("#micBtn").classList.remove("recording"); hint.hidden = true;
      toast("No se pudo acceder al micrófono. Revisa los permisos del navegador.");
    } finally { recordingStarting = false; updateComposer(); }
  }

  async function stopRecording() {
    if (!holding || recordingStarting) return;
    holding = false;
    transcribing = true; updateComposer();
    $("#micBtn").classList.remove("recording");
    $("#micBtn").setAttribute("aria-pressed", "false");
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
      if (!resp.ok) throw new Error("STT");
      const data = await resp.json();
      hint.hidden = true;
      const text = (data && data.text || "").trim();
      if (text) {
        const input = $("#chatInput"); input.value += (input.value.trim() ? "\n" : "") + text;
        input.dispatchEvent(new Event("input")); input.focus(); toast("Transcripción lista. Revísala antes de enviarla.");
      } else {
        toast("No se escuchó nada claro.");
      }
    } catch {
      hint.hidden = true;
      toast("Falló la transcripción del audio.");
    } finally { transcribing = false; updateComposer(); }
  }

  $("#micBtn").addEventListener("click", () => holding ? stopRecording() : startRecording());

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
        if (voiceMuted) return;
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        if (currentAudio) currentAudio.pause(); currentAudio = audio;
        audio.onended = () => URL.revokeObjectURL(url);
        audio.play().catch(() => URL.revokeObjectURL(url));
      })
      .catch(() => { /* silencio: el TTS es best-effort */ });
  }

  /* ---------------- confirmación ---------------- */

  let pendingConfirmId = null;
  let localConfirm = null;
  let confirmReturnFocus = null;

  function openConfirm() {
    closePanel(); confirmReturnFocus = document.activeElement;
    $("#confirmBackdrop").hidden = false;
    for (const element of [$(".topbar"), $(".stage"), $("#reconnectOverlay")]) element.inert = true;
    $("#confirmNo").focus();
  }
  function closeConfirm() {
    pendingConfirmId = null; localConfirm = null; $("#confirmBackdrop").hidden = true;
    for (const element of [$(".topbar"), $(".stage"), $("#reconnectOverlay")]) element.inert = false;
    if (confirmReturnFocus?.isConnected) confirmReturnFocus.focus(); confirmReturnFocus = null;
  }

  function showConfirm(msg) {
    pendingConfirmId = msg.requestId || null;
    localConfirm = null;
    $("#confirmTitle").textContent = msg.title || "Confirmación";
    $("#confirmMessage").textContent = msg.message || msg.description || "Revisa los detalles de esta acción antes de autorizarla.";
    $("#confirmYes").textContent = "Autorizar acción";
    $("#confirmYes").disabled = !connected();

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
      $("#confirmParameters").hidden = false;
      let html = "<table><tr><th>Parámetro</th><th>Valor</th></tr>";
      Object.entries(msg.parameters).forEach(([k, v]) => {
        const val = (typeof v === "object" && v !== null) ? JSON.stringify(v) : String(v);
        html += "<tr><td>" + escapeHtml(k) + "</td><td>" + escapeHtml(val) + "</td></tr>";
      });
      html += "</table>";
      params.innerHTML = html;
    } else {
      $("#confirmParameters").hidden = true;
    }
    $("#confirmParameters").open = false;
    openConfirm();
  }

  function escapeHtml(s) {
    const div = document.createElement("div");
    div.textContent = s;
    return div.innerHTML;
  }

  function answerConfirm(answer) {
    if (localConfirm) { const action = localConfirm; closeConfirm(); if (answer) action(); return; }
    if (pendingConfirmId !== null) {
      if (!send({ type: "confirm", requestId: pendingConfirmId, answer: answer })) return;
    }
    closeConfirm();
  }

  $("#confirmYes").addEventListener("click", () => answerConfirm(true));
  $("#confirmNo").addEventListener("click", () => answerConfirm(false));
  document.addEventListener("keydown", event => {
    if (!$("#confirmBackdrop").hidden) {
      if (event.key === "Escape") { event.preventDefault(); answerConfirm(false); }
      if (event.key === "Tab") trapFocus(event, $(".confirm-modal"));
    } else if ($("#workspacePanel").classList.contains("open")) {
      if (event.key === "Escape") { event.preventDefault(); closePanel(); }
      if (event.key === "Tab") trapFocus(event, $("#workspacePanel"));
    }
  });
  function trapFocus(event, container) {
    const targets = [...container.querySelectorAll("button:not(:disabled), a[href], textarea, summary, [tabindex='0']")].filter(el => el.getClientRects().length);
    const first = targets[0], last = targets[targets.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }
  function newConversation() {
    if (busy || uploading) return;
    if (!chatLog.querySelector(".msg") && !selectedFile && !$("#chatInput").value.trim()) return;
    $("#confirmTitle").textContent = "¿Empezar otra conversación?";
    $("#confirmMessage").textContent = "Se limpiará el historial de esta conversación y tu borrador. Las notas de Obsidian y los archivos se conservarán.";
    for (const id of ["riskBadge", "confirmDetails", "confirmParameters"]) $("#" + id).hidden = true;
    $("#confirmYes").textContent = "Nueva conversación"; $("#confirmYes").disabled = false;
    localConfirm = () => {
      if (!send({type:"newChat"})) return;
      pendingReset = true; setBusy(false);
    };
    openConfirm();
  }
  for (const id of ["newChatBtn", "mobileNewChatBtn"]) $("#" + id).addEventListener("click", newConversation);
  $("#stopBtn").addEventListener("click", () => {
    if (send({type:"cancel"})) { $("#stopBtn").disabled = true; $("#workingText").textContent = "Solicitando detener la tarea…"; }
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
      $("#providerLabel").textContent = config.provider + " · " + (config.model || "");
    }
  }

  /* ---------------- negocio (solo registros locales declarados) -------- */

  function businessValue(value, suffix) {
    if (value === null || value === undefined) return "—";
    return String(value) + (suffix || "");
  }

  async function loadBusinessMetrics() {
    const card = $("#businessCard");
    if (!card) return;
    try {
      const response = await fetch("/api/business/metrics", { cache: "no-store" });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const metrics = await response.json();
      const currency = metrics.currency || "COP";
      const rows = [
        ["Ingresos declarados", businessValue(metrics.declaredRevenue, " " + currency)],
        ["Utilidad neta", businessValue(metrics.declaredNetProfit, " " + currency)],
        ["Gastos declarados", businessValue(metrics.declaredExpenses, " " + currency)],
        ["ROI", businessValue(metrics.roiPercent, "%")],
        ["Leads", businessValue(metrics.leads)],
        ["Experimentos activos", businessValue(metrics.activeExperiments)],
      ];
      card.innerHTML = '<div class="business-grid">' + rows.map(([k, v]) =>
        '<div class="business-metric"><span class="k">' + escapeHtml(k) + '</span><span class="v">' + escapeHtml(v) + '</span></div>'
      ).join("") + '</div><p class="business-note">' + escapeHtml(metrics.disclaimer || "Métricas locales.") + '</p>';
    } catch (_) {
      card.innerHTML = '<div class="empty-hint">Métricas no disponibles.</div>';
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
    brainDirty = true;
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
    if (state === "idle") return [c.accent, c.accent2, c.accent, c.accent2, c.err];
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
    return typeof a === "string" ? a : Math.max(0, Math.min(255, Math.round(a))).toString(16).padStart(2, "0");
  }

  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  reducedMotion.addEventListener("change", () => { brainDirty = true; });
  function animate() {
    if (!document.hidden && canvas.getClientRects().length && (!reducedMotion.matches || brainDirty)) {
      if (!reducedMotion.matches) T.t += 1;
      drawBrain();
      brainDirty = false;
    }
    requestAnimationFrame(animate);
  }
  animate();

  /* ---------------- salud del modelo local ---------------- */

  async function refreshModelHealth() {
    if (document.hidden) return;
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      if (!response.ok) return;
      const model = (await response.json()).model;
      const degraded = Boolean(model && model.state === "degraded");
      const text = degraded ? "Modelo local degradado. " + (model.message || "No puede responder ahora.") : "";
      const alert = $("#modelAlert");
      if (alert.textContent !== text) alert.textContent = text;
      alert.hidden = !degraded;
    } catch { /* sin servidor: el aviso de conexión ya lo muestra el WebSocket */ }
  }

  /* ---------------- arranque ---------------- */

  connect();
  // Keep idle connections active through local proxies; never retries a task.
  setInterval(() => { if (connected()) send({type:"ping"}); }, 15000);
  refreshModelHealth();
  setInterval(refreshModelHealth, 30000);
  document.addEventListener("visibilitychange", refreshModelHealth);
  updateComposer();
})();

(() => {
  "use strict";

  const call = (...args) => window.jarvisCallApi(...args);

  const el = {
    hwCpu: document.querySelector('[data-hw="cpu"] .hw-value'),
    hwRam: document.querySelector('[data-hw="ram"] .hw-value'),
    hwGpu: document.querySelector('[data-hw="gpu"] .hw-value'),
    hwNet: document.querySelector('[data-hw="net"] .hw-value'),
    providersBody: document.getElementById("providersBody"),
    systemStatusBody: document.getElementById("systemStatusBody"),
    fullProvidersBody: document.getElementById("fullProvidersBody"),
    fullSystemStatusBody: document.getElementById("fullSystemStatusBody"),
    memoryBody: document.getElementById("memoryBody"),
    toolsBody: document.getElementById("toolsBody"),
    automationsBody: document.getElementById("automationsBody"),
    workflowsBody: document.getElementById("workflowsBody"),
    agentsBody: document.getElementById("agentsBody"),
    autostartToggle: document.getElementById("autostartToggle"),
    hotkeyDisplay: document.getElementById("hotkeyDisplay"),
    voiceHotkeyHint: document.getElementById("voiceHotkeyHint"),
    visionQuickBtn: document.getElementById("visionQuickBtn"),
    homeSummaryBody: document.getElementById("homeSummaryBody"),
    homeCurrentTaskBody: document.getElementById("homeCurrentTaskBody"),
    homeActivityBody: document.getElementById("homeActivityBody"),
    agentTaskBody: document.getElementById("agentTaskBody"),
    agentRecentBody: document.getElementById("agentRecentBody"),
    terminalBody: document.getElementById("terminalBody"),
    filesBody: document.getElementById("filesBody"),
    filesBreadcrumb: document.getElementById("filesBreadcrumb"),
  };

  const RISK_TONE = { SAFE: "ok", LOW: "ok", MEDIUM: "warn", HIGH: "danger", BLOCKED: "danger" };
  const PROVIDER_TONE = {
    available: "ok", degraded: "warn", rate_limited: "warn", unavailable: "danger",
    not_configured: "dim", unknown: "dim", pending_validation: "warn",
  };

  function emptyRow(text) {
    const div = document.createElement("div");
    div.className = "empty-hint";
    div.textContent = text;
    return div;
  }

  const TASK_STATUS_TONE = {
    pending: "dim", analyzing: "dim", planning: "dim",
    executing: "warn", testing: "warn", debugging: "warn", verifying: "warn",
    waiting_confirmation: "warn", waiting_input: "warn",
    completed: "ok", failed: "danger", cancelled: "dim",
  };

  const TASK_ACTIVE_STATUSES = new Set([
    "pending", "analyzing", "planning", "executing", "testing", "debugging", "verifying",
    "waiting_confirmation", "waiting_input",
  ]);

  const PLAN_STEP_STATUS_TONE = {
    pending: "dim", ready: "dim", blocked: "dim",
    running: "warn", completed: "ok", failed: "danger", skipped: "dim",
  };

  const PLAN_STEP_STATUS_LABEL = {
    pending: "…", ready: "…", blocked: "bloqueado",
    running: "en curso", completed: "OK", failed: "ERROR", skipped: "omitido",
  };

  function renderProviders(container, filas) {
    container.innerHTML = "";
    if (!filas.length) {
      container.appendChild(emptyRow("Sin datos todavía."));
      return;
    }
    for (const fila of filas) {
      const row = document.createElement("div");
      row.className = "status-row";
      const label = document.createElement("span");
      label.textContent = fila.label;
      const value = document.createElement("span");
      value.className = `status-pill tone-${PROVIDER_TONE[fila.status] || "dim"}`;
      value.textContent = fila.text;
      row.appendChild(label);
      row.appendChild(value);
      container.appendChild(row);
    }
  }

  function renderSystemStatus(container, filas) {
    container.innerHTML = "";
    if (!filas.length) {
      container.appendChild(emptyRow("Sin datos todavía."));
      return;
    }
    for (const fila of filas) {
      const row = document.createElement("div");
      row.className = "status-row";
      const label = document.createElement("span");
      label.textContent = fila.label + (fila.detail ? ` (${fila.detail})` : "");
      const value = document.createElement("span");
      value.className = `status-pill tone-${fila.ok ? "ok" : "dim"}`;
      value.textContent = fila.ok ? "OK" : "N/D";
      row.appendChild(label);
      row.appendChild(value);
      container.appendChild(row);
    }
  }

  // --- Tarea de agente (Fase Mission Control) — AgentRuntime/ToolRouter
  // conectados a la GUI: esta función arma la vista de una `Task` real
  // (nunca datos inventados: todo viene de `Task.to_dict()`). --------------

  function renderTaskCard(task) {
    const card = document.createElement("div");
    card.className = "task-card";

    const header = document.createElement("div");
    header.className = "task-card-header";
    const title = document.createElement("span");
    title.className = "task-card-title";
    title.textContent = task.description;
    const status = document.createElement("span");
    status.className = `status-pill tone-${TASK_STATUS_TONE[task.status] || "dim"}`;
    status.textContent = task.status.toUpperCase();
    header.appendChild(title);
    header.appendChild(status);
    card.appendChild(header);

    const meta = document.createElement("div");
    meta.className = "task-card-meta";
    meta.textContent =
      `Iteración ${task.iterations} · ${task.tool_calls.length} tool call(s) · ` +
      `${task.files_changed.length} archivo(s) modificado(s)`;
    card.appendChild(meta);

    if (task.current_step) {
      const step = document.createElement("div");
      step.className = "task-card-step";
      step.textContent = `Paso actual: ${task.current_step}`;
      card.appendChild(step);
    }

    if (task.plan && task.plan.steps && task.plan.steps.length) {
      const planTitle = document.createElement("div");
      planTitle.className = "task-card-subtitle";
      planTitle.textContent = "Plan";
      card.appendChild(planTitle);
      const plan = document.createElement("div");
      plan.className = "task-tool-list";
      for (const paso of task.plan.steps) {
        const row = document.createElement("div");
        row.className = "task-tool-row";
        const name = document.createElement("span");
        name.textContent = paso.title;
        const pill = document.createElement("span");
        const tone = PLAN_STEP_STATUS_TONE[paso.status] || "dim";
        pill.className = `status-pill tone-${tone}`;
        pill.textContent = PLAN_STEP_STATUS_LABEL[paso.status] || paso.status;
        row.appendChild(name);
        row.appendChild(pill);
        plan.appendChild(row);
      }
      card.appendChild(plan);
    }

    if (task.recoveries && task.recoveries.length) {
      const recTitle = document.createElement("div");
      recTitle.className = "task-card-subtitle";
      recTitle.textContent = "Recuperación";
      card.appendChild(recTitle);
      const ul = document.createElement("ul");
      ul.className = "task-plan";
      for (const rec of task.recoveries.slice(-5)) {
        const li = document.createElement("li");
        li.textContent = `[${rec.action}] ${rec.reason}`;
        ul.appendChild(li);
      }
      card.appendChild(ul);
    }

    if (task.verification) {
      const verTitle = document.createElement("div");
      verTitle.className = "task-card-subtitle";
      verTitle.textContent = "Verificación";
      card.appendChild(verTitle);
      const row = document.createElement("div");
      row.className = "task-tool-row";
      const text = document.createElement("span");
      text.textContent = task.verification.reason;
      const pill = document.createElement("span");
      pill.className = `status-pill tone-${task.verification.verified ? "ok" : "danger"}`;
      pill.textContent = task.verification.verified ? "VERIFICADO" : "NO VERIFICADO";
      row.appendChild(text);
      row.appendChild(pill);
      card.appendChild(row);
    }

    if (task.tool_calls && task.tool_calls.length) {
      const toolsTitle = document.createElement("div");
      toolsTitle.className = "task-card-subtitle";
      toolsTitle.textContent = "Tools usadas";
      card.appendChild(toolsTitle);
      const list = document.createElement("div");
      list.className = "task-tool-list";
      for (const c of task.tool_calls.slice(-10)) {
        const row = document.createElement("div");
        row.className = "task-tool-row";
        const tone = c.success === true ? "ok" : c.success === false ? "danger" : "dim";
        const name = document.createElement("span");
        name.textContent = c.tool;
        const pill = document.createElement("span");
        pill.className = `status-pill tone-${tone}`;
        pill.textContent = c.success === true ? "OK" : c.success === false ? "ERROR" : "…";
        row.appendChild(name);
        row.appendChild(pill);
        list.appendChild(row);
      }
      card.appendChild(list);
    }

    if (task.files_changed && task.files_changed.length) {
      const filesTitle = document.createElement("div");
      filesTitle.className = "task-card-subtitle";
      filesTitle.textContent = "Archivos modificados";
      card.appendChild(filesTitle);
      const ul = document.createElement("ul");
      ul.className = "task-files";
      for (const ruta of task.files_changed) {
        const li = document.createElement("li");
        li.textContent = ruta;
        ul.appendChild(li);
      }
      card.appendChild(ul);
    }

    if (task.errors && task.errors.length) {
      const errTitle = document.createElement("div");
      errTitle.className = "task-card-subtitle";
      errTitle.textContent = "Errores";
      card.appendChild(errTitle);
      const ul = document.createElement("ul");
      ul.className = "task-errors";
      for (const err of task.errors) {
        const li = document.createElement("li");
        li.textContent = err;
        ul.appendChild(li);
      }
      card.appendChild(ul);
    }

    if (task.status === "waiting_input" && task.pending_question) {
      const askTitle = document.createElement("div");
      askTitle.className = "task-card-subtitle";
      askTitle.textContent = "JARVIS necesita una respuesta";
      card.appendChild(askTitle);

      const question = document.createElement("div");
      question.className = "task-card-step";
      question.textContent = task.pending_question;
      card.appendChild(question);

      const form = document.createElement("form");
      form.className = "task-input-form";
      const input = document.createElement("input");
      input.type = "text";
      input.placeholder = "Tu respuesta...";
      const submitBtn = document.createElement("button");
      submitBtn.type = "submit";
      submitBtn.className = "quick-action-btn";
      submitBtn.textContent = "Responder";
      form.appendChild(input);
      form.appendChild(submitBtn);
      form.addEventListener("submit", (ev) => {
        ev.preventDefault();
        const texto = input.value.trim();
        if (!texto) return;
        call("provide_task_input", texto);
        input.value = "";
      });
      card.appendChild(form);
    }

    if (TASK_ACTIVE_STATUSES.has(task.status)) {
      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "quick-action-btn task-cancel-btn";
      cancelBtn.textContent = "Cancelar tarea";
      cancelBtn.addEventListener("click", () => call("cancel_current_task"));
      card.appendChild(cancelBtn);
    }

    return card;
  }

  const _AGENT_LOOP_PREFIXES = ["plan.", "error.", "recovery.", "verification."];

  function activityLabel(entry) {
    if (entry.type && entry.type.startsWith("task.")) {
      return `[tarea] ${entry.type.slice(5)}`;
    }
    if (entry.type && _AGENT_LOOP_PREFIXES.some((p) => entry.type.startsWith(p))) {
      // Fase Autonomous Engineering Loop: eventos reales de Planner/
      // ErrorAnalyzer/RecoveryEngine/VerificationEngine — cada uno trae su
      // propio detalle real (título de paso, causa raíz, acción de
      // recuperación, veredicto), nunca el shape genérico de tool.*.
      const detalle =
        entry.title || entry.root_cause || entry.action || entry.reason || entry.goal || "";
      return `[agente] ${entry.type}${detalle ? ` — ${detalle}` : ""}`;
    }
    if (entry.type && entry.type.endsWith(".started")) {
      return `${entry.tool || "?"} → iniciando`;
    }
    return `${entry.tool || "?"} → ${entry.success ? "OK" : "ERROR"}`;
  }

  function activityRow(entry) {
    const row = document.createElement("div");
    row.className = "activity-row";
    const time = document.createElement("span");
    time.className = "activity-time";
    time.textContent = entry.ts ? new Date(entry.ts).toLocaleTimeString("es-ES", { hour12: false }) : "";
    const text = document.createElement("span");
    text.className = "activity-text";
    text.textContent = activityLabel(entry);
    row.appendChild(time);
    row.appendChild(text);
    return row;
  }

  function renderActivityFeed(container, entries) {
    container.innerHTML = "";
    if (!entries.length) {
      container.appendChild(emptyRow("Sin actividad todavía."));
      return;
    }
    for (const entry of entries) container.appendChild(activityRow(entry));
  }

  function prependBoundedRow(container, row, limit) {
    if (container.querySelector(".empty-hint")) container.innerHTML = "";
    container.insertBefore(row, container.firstChild);
    while (container.children.length > limit) container.removeChild(container.lastChild);
  }

  function terminalRow(entry) {
    const row = document.createElement("div");
    row.className = "terminal-row";
    const line = document.createElement("div");
    line.className = "terminal-prompt";
    line.textContent = entry.type && entry.type.endsWith(".started")
      ? `$ ${(entry.parameters && entry.parameters.comando) || ""}`
      : `${entry.success ? "✔" : "✘"} ${entry.result || ""}`;
    row.appendChild(line);
    return row;
  }

  async function refreshHome() {
    try {
      const filas = (await call("get_system_status")) || [];
      renderSystemStatus(el.homeSummaryBody, filas);
    } catch (e) { /* noop */ }
    try {
      const current = await call("get_current_task");
      el.homeCurrentTaskBody.innerHTML = "";
      el.homeCurrentTaskBody.appendChild(
        current ? renderTaskCard(current) : emptyRow("No hay ninguna tarea de agente en curso.")
      );
    } catch (e) { /* noop */ }
    try {
      const activity = (await call("get_recent_activity")) || [];
      renderActivityFeed(el.homeActivityBody, activity.slice(-30).reverse());
    } catch (e) { /* noop */ }
  }

  async function refreshAgentView() {
    try {
      const current = await call("get_current_task");
      el.agentTaskBody.innerHTML = "";
      el.agentTaskBody.appendChild(
        current
          ? renderTaskCard(current)
          : emptyRow('No hay ninguna tarea de agente en curso — activá "Agente" en el chat para lanzar una.')
      );
    } catch (e) { /* noop */ }
    try {
      const recent = (await call("get_recent_tasks")) || [];
      el.agentRecentBody.innerHTML = "";
      if (!recent.length) {
        el.agentRecentBody.appendChild(emptyRow("Sin tareas todavía."));
      } else {
        for (const task of recent) {
          const row = document.createElement("div");
          row.className = "tool-row";
          const desc = document.createElement("span");
          desc.className = "tool-name";
          desc.textContent = task.description;
          const meta = document.createElement("span");
          meta.className = "tool-desc";
          meta.textContent = `${task.iterations} iteración(es)`;
          const status = document.createElement("span");
          status.className = `status-pill tone-${TASK_STATUS_TONE[task.status] || "dim"}`;
          status.textContent = task.status.toUpperCase();
          row.appendChild(desc);
          row.appendChild(meta);
          row.appendChild(status);
          el.agentRecentBody.appendChild(row);
        }
      }
    } catch (e) { /* noop */ }
  }

  async function refreshTerminal() {
    try {
      const activity = (await call("get_recent_activity")) || [];
      const comandos = activity.filter((e) => e.tool === "ejecutar_comando");
      el.terminalBody.innerHTML = "";
      if (!comandos.length) {
        el.terminalBody.appendChild(emptyRow("Sin comandos ejecutados todavía."));
        return;
      }
      for (const entry of comandos) el.terminalBody.appendChild(terminalRow(entry));
    } catch (e) { /* noop */ }
  }

  let currentFilesPath = "";

  async function refreshFiles(path) {
    try {
      const result = await call("list_workspace_files", path || "");
      el.filesBreadcrumb.textContent = result.path || "";
      el.filesBody.innerHTML = "";
      if (result.error) {
        el.filesBody.appendChild(emptyRow(result.error));
        return;
      }
      currentFilesPath = result.path;
      if (result.parent) {
        const up = document.createElement("div");
        up.className = "file-row file-row-dir";
        up.textContent = "⬆ ..";
        up.addEventListener("click", () => refreshFiles(result.parent));
        el.filesBody.appendChild(up);
      }
      if (!result.entries.length) {
        el.filesBody.appendChild(emptyRow("(carpeta vacía)"));
        return;
      }
      for (const entry of result.entries) {
        const row = document.createElement("div");
        row.className = entry.is_dir ? "file-row file-row-dir" : "file-row";
        row.textContent = `${entry.is_dir ? "📁" : "🗎"} ${entry.name}`;
        if (entry.is_dir) {
          row.addEventListener("click", () => refreshFiles(`${currentFilesPath}\\${entry.name}`));
        }
        el.filesBody.appendChild(row);
      }
    } catch (e) { /* noop */ }
  }

  async function refreshHardware() {
    try {
      const metrics = await call("get_hardware_metrics");
      if (!metrics) return;
      el.hwCpu.textContent = metrics.cpu_percent != null ? `${metrics.cpu_percent.toFixed(0)}%` : "N/A";
      el.hwRam.textContent = metrics.ram_percent != null ? `${metrics.ram_percent.toFixed(0)}%` : "N/A";
      el.hwGpu.textContent = metrics.gpu_percent != null ? `${metrics.gpu_percent}%` : "N/A";
      el.hwNet.textContent = metrics.net_kbps != null ? `${metrics.net_kbps} KB/s` : "-- KB/s";
    } catch (e) {
      /* la ventana pudo haberse cerrado a mitad del poll — se ignora */
    }
  }

  async function refreshProviders() {
    try {
      const filas = (await call("get_provider_status")) || [];
      renderProviders(el.providersBody, filas);
      renderProviders(el.fullProvidersBody, filas);
    } catch (e) { /* noop */ }
  }

  async function refreshSystemStatus() {
    try {
      const filas = (await call("get_system_status")) || [];
      renderSystemStatus(el.systemStatusBody, filas);
      renderSystemStatus(el.fullSystemStatusBody, filas);
    } catch (e) { /* noop */ }
  }

  async function refreshMemory() {
    try {
      const resumen = (await call("get_memory_summary")) || {};
      el.memoryBody.innerHTML = "";
      const categorias = Object.keys(resumen);
      if (!categorias.length) {
        el.memoryBody.appendChild(emptyRow("Memoria no disponible."));
        return;
      }
      for (const categoria of categorias) {
        const notas = resumen[categoria];
        const group = document.createElement("div");
        group.className = "list-group";
        const title = document.createElement("div");
        title.className = "list-group-title";
        title.textContent = `${categoria} (${notas.length})`;
        group.appendChild(title);
        if (notas.length) {
          const ul = document.createElement("ul");
          for (const nota of notas) {
            const li = document.createElement("li");
            li.textContent = nota;
            ul.appendChild(li);
          }
          group.appendChild(ul);
        }
        el.memoryBody.appendChild(group);
      }
    } catch (e) { /* noop */ }
  }

  async function refreshTools() {
    try {
      const tools = (await call("get_tools")) || [];
      el.toolsBody.innerHTML = "";
      if (!tools.length) {
        el.toolsBody.appendChild(emptyRow("Sin herramientas registradas."));
        return;
      }
      for (const tool of tools) {
        const row = document.createElement("div");
        row.className = "tool-row tool-row-toggle";
        const name = document.createElement("span");
        name.className = "tool-name";
        name.textContent = tool.name;
        const desc = document.createElement("span");
        desc.className = "tool-desc";
        desc.textContent = tool.description;
        const risk = document.createElement("span");
        risk.className = `status-pill tone-${RISK_TONE[tool.risk] || "dim"}`;
        risk.textContent = tool.risk;
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "toggle-btn";
        toggle.dataset.on = String(!!tool.enabled);
        toggle.textContent = tool.enabled ? "HABILITADA" : "DESHABILITADA";
        toggle.addEventListener("click", async () => {
          const nuevoEstado = !(toggle.dataset.on === "true");
          await call("set_tool_enabled", tool.name, nuevoEstado);
          refreshTools();
        });
        row.appendChild(name);
        row.appendChild(desc);
        row.appendChild(risk);
        row.appendChild(toggle);
        el.toolsBody.appendChild(row);
      }
    } catch (e) { /* noop */ }
  }

  async function refreshAutomations() {
    try {
      const automations = (await call("get_automations")) || [];
      el.automationsBody.innerHTML = "";
      if (!automations.length) {
        el.automationsBody.appendChild(emptyRow("No hay automatizaciones configuradas."));
        return;
      }
      for (const automation of automations) {
        const row = document.createElement("div");
        row.className = "tool-row";
        const name = document.createElement("span");
        name.className = "tool-name";
        name.textContent = automation.name;
        const trigger = document.createElement("span");
        trigger.className = "tool-desc";
        trigger.textContent = `${automation.trigger} — última: ${automation.last_run || "nunca"}`;
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "toggle-btn";
        toggle.dataset.on = String(automation.enabled);
        toggle.textContent = automation.enabled ? "HABILITADA" : "DESHABILITADA";
        toggle.addEventListener("click", async () => {
          const nuevoEstado = !(toggle.dataset.on === "true");
          await call("toggle_automation", automation.name, nuevoEstado);
          refreshAutomations();
        });
        row.appendChild(name);
        row.appendChild(trigger);
        row.appendChild(toggle);
        el.automationsBody.appendChild(row);
      }
    } catch (e) { /* noop */ }
  }

  async function refreshWorkflows() {
    try {
      const workflows = (await call("get_workflows")) || [];
      el.workflowsBody.innerHTML = "";
      if (!workflows.length) {
        el.workflowsBody.appendChild(emptyRow("No hay workflows. Pídele a JARVIS que cree uno."));
        return;
      }
      for (const workflow of workflows) {
        const row = document.createElement("div");
        row.className = "tool-row";
        const name = document.createElement("span");
        name.className = "tool-name";
        name.textContent = workflow.name;
        const desc = document.createElement("span");
        desc.className = "tool-desc";
        const programa = workflow.trigger ? ` — ${workflow.trigger}` : "";
        const ultima = workflow.last_status
          ? `${workflow.last_status} (${workflow.last_run.slice(0, 16).replace("T", " ")})`
          : "nunca";
        desc.textContent = `${workflow.steps} pasos${programa} — última: ${ultima}`;
        const run = document.createElement("button");
        run.type = "button";
        run.className = "toggle-btn";
        run.dataset.on = String(workflow.enabled);
        run.textContent = workflow.enabled ? "EJECUTAR" : "DESHABILITADO";
        run.disabled = !workflow.enabled;
        run.addEventListener("click", async () => {
          // El resultado llega al chat como aviso; acá solo se marca que
          // arrancó, y el panel se refresca cuando el usuario vuelve.
          run.disabled = true;
          run.textContent = "EN CURSO…";
          await call("run_workflow", workflow.name);
        });
        row.appendChild(name);
        row.appendChild(desc);
        row.appendChild(run);
        el.workflowsBody.appendChild(row);
      }
    } catch (e) { /* noop */ }
  }

  async function refreshAgents() {
    try {
      const agents = (await call("get_agents")) || [];
      el.agentsBody.innerHTML = "";
      if (!agents.length) {
        el.agentsBody.appendChild(emptyRow("Sin agentes registrados."));
        return;
      }
      for (const agent of agents) {
        const row = document.createElement("div");
        row.className = "tool-row";
        const name = document.createElement("span");
        name.className = "tool-name";
        name.textContent = agent.name;
        const desc = document.createElement("span");
        desc.className = "tool-desc";
        desc.textContent = agent.description;
        row.appendChild(name);
        row.appendChild(desc);
        el.agentsBody.appendChild(row);
      }
    } catch (e) { /* noop */ }
  }

  async function refreshAutostartToggle() {
    try {
      const enabled = await call("is_autostart_enabled");
      el.autostartToggle.dataset.on = String(!!enabled);
      el.autostartToggle.textContent = enabled ? "ACTIVADO" : "DESACTIVADO";
    } catch (e) {
      el.autostartToggle.textContent = "N/D";
    }
  }

  el.autostartToggle?.addEventListener("click", async () => {
    const isOn = el.autostartToggle.dataset.on === "true";
    const result = await call(isOn ? "disable_autostart" : "enable_autostart");
    await refreshAutostartToggle();
    if (result && result.success === false) {
      el.autostartToggle.textContent = "ERROR";
      el.autostartToggle.title = result.message || "No se pudo cambiar el inicio automático.";
    }
  });

  el.visionQuickBtn?.addEventListener("click", () => {
    window.jarvisShowPanel("chat");
    window.jarvisSubmitText && submitPreset("¿Qué tengo abierto en la pantalla ahora mismo?");
  });

  function submitPreset(text) {
    const input = document.getElementById("textInput");
    input.value = text;
    window.jarvisSubmitText();
  }

  window.jarvisPanels = {
    init() {
      refreshHardware();
      refreshProviders();
      refreshSystemStatus();
      refreshAutostartToggle();
      refreshHome();
      setInterval(refreshHardware, 2000);
      setInterval(refreshProviders, 5000);
      setInterval(refreshSystemStatus, 5000);
    },
    onShow(panel) {
      // La galaxia arranca y detiene su propio loop de animación: fuera del
      // panel visible no debe consumir CPU (Fase 3).
      if (window.jarvisGalaxy) {
        if (panel === "galaxy") window.jarvisGalaxy.onShow();
        else window.jarvisGalaxy.onHide();
      }
      if (panel === "home") refreshHome();
      if (panel === "memory") refreshMemory();
      if (panel === "tools") refreshTools();
      if (panel === "automations") { refreshAutomations(); refreshWorkflows(); }
      if (panel === "agent") { refreshAgentView(); refreshAgents(); }
      if (panel === "terminal") refreshTerminal();
      if (panel === "files") refreshFiles(currentFilesPath);
      if (panel === "status") { refreshProviders(); refreshSystemStatus(); }
      if (panel === "config") refreshAutostartToggle();
      if (panel === "opencode") refreshOpenCode();
    },
    show(panel) {
      window.jarvisShowPanel(panel);
    },
    setHotkeyDisplay(text) {
      if (el.hotkeyDisplay) el.hotkeyDisplay.textContent = text;
      if (el.voiceHotkeyHint) el.voiceHotkeyHint.textContent = `Hotkey: ${text}`;
    },
    // Actualizaciones incrementales en vivo (Fase Mission Control): solo se
    // toca el DOM de la vista realmente abierta — nunca se re-renderiza
    // todo el historial en cada evento del EventBus.
    onActivity(entry) {
      const activeView = document.querySelector(".view.active")?.dataset.view;
      if (activeView === "home") prependBoundedRow(el.homeActivityBody, activityRow(entry), 60);
      if (activeView === "terminal" && entry.tool === "ejecutar_comando") {
        prependBoundedRow(el.terminalBody, terminalRow(entry), 60);
      }
    },
    onTask(task) {
      if (!task) return;
      const activeView = document.querySelector(".view.active")?.dataset.view;
      if (activeView === "agent") refreshAgentView();
      if (activeView === "home") refreshHome();
    },
  };

  // --- OpenCode Autonomous Worker -------------------------------------------

  function ocSessionCard(session, showCancel) {
    const card = document.createElement("div");
    card.className = "oc-session-card";
    const sessionId = session.session_id;

    const header = document.createElement("div");
    header.className = "oc-session-header";

    const idSpan = document.createElement("span");
    idSpan.className = "oc-session-id";
    idSpan.textContent = session.session_id;

    const statusSpan = document.createElement("span");
    statusSpan.className = `oc-session-status ${session.status}`;
    const statusLabels = {
      created: "CREADO", running: "EJECUTANDO", completed: "COMPLETADO",
      failed: "FALLIDO", cancelled: "CANCELADO",
    };
    statusSpan.textContent = statusLabels[session.status] || session.status;

    header.appendChild(idSpan);
    header.appendChild(statusSpan);
    card.appendChild(header);

    const taskDiv = document.createElement("div");
    taskDiv.className = "oc-session-task";
    taskDiv.textContent = session.task;
    card.appendChild(taskDiv);

    const pathDiv = document.createElement("div");
    pathDiv.className = "oc-session-path";
    pathDiv.textContent = session.project_path;
    card.appendChild(pathDiv);

    const actions = document.createElement("div");
    actions.className = "oc-session-actions";

    const logBox = document.createElement("pre");
    logBox.className = "oc-session-log";
    logBox.hidden = true;

    const logBtn = document.createElement("button");
    logBtn.textContent = "Ver log";
    logBtn.addEventListener("click", async () => {
      const abriendo = logBox.hidden;
      if (abriendo && !logBox.dataset.loaded) {
        logBtn.disabled = true;
        logBtn.textContent = "Cargando...";
        const contenido = await call("oc_get_log", sessionId, 200);
        logBox.textContent = contenido || "(sin contenido)";
        logBox.dataset.loaded = "1";
        logBtn.disabled = false;
      }
      logBox.hidden = !abriendo;
      logBtn.textContent = logBox.hidden ? "Ver log" : "Ocultar log";
    });
    actions.appendChild(logBtn);

    if (showCancel && session.status === "running") {
      const cancelBtn = document.createElement("button");
      cancelBtn.className = "oc-cancel-btn";
      cancelBtn.textContent = "Detener";
      cancelBtn.addEventListener("click", async () => {
        cancelBtn.disabled = true;
        cancelBtn.textContent = "Deteniendo...";
        await call("oc_cancel_session", sessionId);
        refreshOpenCode();
      });
      actions.appendChild(cancelBtn);
    }

    card.appendChild(actions);
    card.appendChild(logBox);

    return card;
  }

  async function refreshOpenCode() {
    const activeEl = document.getElementById("ocActiveSessions");
    const recentEl = document.getElementById("ocRecentSessions");
    if (!activeEl && !recentEl) return;

    let sessions = [];
    try {
      sessions = (await call("oc_get_sessions")) || [];
    } catch (_) {}

    if (activeEl) {
      activeEl.innerHTML = "";
      const running = sessions.filter(s => s.status === "running" || s.status === "created");
      if (running.length === 0) {
        activeEl.appendChild(emptyRow("No hay sesiones activas."));
      } else {
        for (const s of running) activeEl.appendChild(ocSessionCard(s, true));
      }
    }

    if (recentEl) {
      recentEl.innerHTML = "";
      const recent = sessions.filter(s => s.status !== "running" && s.status !== "created").slice(0, 10);
      if (recent.length === 0) {
        recentEl.appendChild(emptyRow("Sin sesiones anteriores."));
      } else {
        for (const s of recent) recentEl.appendChild(ocSessionCard(s, false));
      }
    }
  }

  // Botón Examinar
  document.getElementById("ocBrowseBtn")?.addEventListener("click", async () => {
    const folder = await call("oc_browse_folder");
    if (folder) {
      document.getElementById("ocProjectPath").value = folder;
    }
  });

  // Botón Iniciar
  document.getElementById("ocStartBtn")?.addEventListener("click", async () => {
    const pathInput = document.getElementById("ocProjectPath");
    const taskInput = document.getElementById("ocTaskInput");
    const startBtn = document.getElementById("ocStartBtn");

    const projectPath = pathInput?.value?.trim();
    const task = taskInput?.value?.trim();

    if (!projectPath || !task) {
      window.jarvisShowToast && window.jarvisShowToast("Completá la ruta del proyecto y la tarea.", "warn");
      return;
    }

    startBtn.disabled = true;
    startBtn.textContent = "Iniciando...";

    try {
      const result = await call("oc_start_session", projectPath, task);
      if (result && result.success) {
        window.jarvisShowToast && window.jarvisShowToast(`Sesión ${result.session_id} iniciada.`, "ok");
        taskInput.value = "";
        refreshOpenCode();
      } else {
        const err = result?.error || "Error desconocido";
        window.jarvisShowToast && window.jarvisShowToast(`Error: ${err}`, "danger");
      }
    } catch (e) {
      window.jarvisShowToast && window.jarvisShowToast(`Error: ${e}`, "danger");
    }

    startBtn.disabled = false;
    startBtn.textContent = "▶ Iniciar trabajo autónomo";
  });

})();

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
    agentsBody: document.getElementById("agentsBody"),
    autostartToggle: document.getElementById("autostartToggle"),
    hotkeyDisplay: document.getElementById("hotkeyDisplay"),
    voiceHotkeyHint: document.getElementById("voiceHotkeyHint"),
    visionQuickBtn: document.getElementById("visionQuickBtn"),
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
        row.className = "tool-row";
        const name = document.createElement("span");
        name.className = "tool-name";
        name.textContent = tool.name;
        const desc = document.createElement("span");
        desc.className = "tool-desc";
        desc.textContent = tool.description;
        const risk = document.createElement("span");
        risk.className = `status-pill tone-${RISK_TONE[tool.risk] || "dim"}`;
        risk.textContent = tool.risk;
        row.appendChild(name);
        row.appendChild(desc);
        row.appendChild(risk);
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
    if (isOn) {
      await call("disable_autostart");
    } else {
      await call("enable_autostart");
    }
    refreshAutostartToggle();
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
      setInterval(refreshHardware, 2000);
      setInterval(refreshProviders, 5000);
      setInterval(refreshSystemStatus, 5000);
    },
    onShow(panel) {
      if (panel === "memory") refreshMemory();
      if (panel === "tools") refreshTools();
      if (panel === "automations") refreshAutomations();
      if (panel === "agents") refreshAgents();
      if (panel === "status") { refreshProviders(); refreshSystemStatus(); }
      if (panel === "config") refreshAutostartToggle();
    },
    show(panel) {
      window.jarvisShowPanel(panel);
    },
    setHotkeyDisplay(text) {
      if (el.hotkeyDisplay) el.hotkeyDisplay.textContent = text;
      if (el.voiceHotkeyHint) el.voiceHotkeyHint.textContent = `Hotkey: ${text}`;
    },
  };
})();

/* A small Markdown subset, rendered with DOM nodes. Never executes message HTML. */
(function () {
  "use strict";
  function inline(parent, source) {
    const tokens = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^\s)]+\))/g;
    let start = 0;
    for (const match of source.matchAll(tokens)) {
      parent.append(document.createTextNode(source.slice(start, match.index)));
      const token = match[0];
      let element;
      if (token.startsWith("`")) {
        element = document.createElement("code"); element.textContent = token.slice(1, -1);
      } else if (token.startsWith("**")) {
        element = document.createElement("strong"); element.textContent = token.slice(2, -2);
      } else {
        const split = token.lastIndexOf("](");
        const url = token.slice(split + 2, -1);
        try {
          const parsed = new URL(url);
          if (!["http:", "https:"].includes(parsed.protocol)) throw new Error("Unsafe link");
          element = document.createElement("a"); element.href = parsed.href;
          element.target = "_blank"; element.rel = "noopener noreferrer";
          element.textContent = token.slice(1, split);
        } catch { element = document.createTextNode(token); }
      }
      parent.append(element); start = match.index + token.length;
    }
    parent.append(document.createTextNode(source.slice(start)));
  }

  async function copyText(text, button) {
    const previous = button.textContent;
    try { await navigator.clipboard.writeText(text); button.textContent = "Copiado ✓"; }
    catch { button.textContent = "No se pudo copiar"; }
    setTimeout(() => { if (button.isConnected) button.textContent = previous; }, 2200);
  }

  function render(root, text) {
    root.replaceChildren();
    const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
    const isBlock = line => /^(#{1,4} |```|> |[-*] |\d+[.)] )/.test(line);
    const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
    for (let i = 0; i < lines.length;) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (line.startsWith("```")) {
        const language = line.slice(3).trim(); const codeLines = [];
        i++; while (i < lines.length && !lines[i].startsWith("```")) codeLines.push(lines[i++]);
        if (i < lines.length) i++;
        const wrapper = document.createElement("div"); wrapper.className = "code-block";
        const header = document.createElement("div"); header.className = "code-header";
        const label = document.createElement("span"); label.textContent = language || "Código";
        const button = document.createElement("button"); button.type = "button";
        button.className = "msg-copy"; button.textContent = "Copiar código";
        button.addEventListener("click", () => copyText(codeLines.join("\n"), button));
        const pre = document.createElement("pre"), code = document.createElement("code");
        code.textContent = codeLines.join("\n"); pre.append(code); header.append(label, button);
        wrapper.append(header, pre); root.append(wrapper); continue;
      }
      const heading = line.match(/^(#{1,4}) (.+)$/);
      if (heading) {
        const element = document.createElement("h" + Math.min(4, Math.max(2, heading[1].length)));
        inline(element, heading[2]); root.append(element); i++; continue;
      }
      if (line.includes("|") && i + 1 < lines.length && cells(lines[i + 1]).every(cell => /^:?-{3,}:?$/.test(cell))) {
        const wrapper = document.createElement("div"); wrapper.className = "table-wrap";
        const table = document.createElement("table"), head = document.createElement("thead"), body = document.createElement("tbody");
        const row = document.createElement("tr");
        for (const cell of cells(line)) { const th = document.createElement("th"); th.scope = "col"; inline(th, cell); row.append(th); }
        head.append(row); i += 2;
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          const tr = document.createElement("tr");
          for (const cell of cells(lines[i++])) { const td = document.createElement("td"); inline(td, cell); tr.append(td); }
          body.append(tr);
        }
        table.append(head, body); wrapper.append(table); root.append(wrapper); continue;
      }
      const bullet = line.match(/^([-*]|\d+[.)]) (.*)$/);
      if (bullet) {
        const ordered = /^\d/.test(bullet[1]); const list = document.createElement(ordered ? "ol" : "ul");
        if (ordered) list.start = parseInt(bullet[1], 10);
        while (i < lines.length) {
          const item = lines[i].match(/^([-*]|\d+[.)]) (.*)$/);
          if (!item || /^\d/.test(item[1]) !== ordered) break;
          const li = document.createElement("li"); inline(li, item[2]); list.append(li); i++;
        }
        root.append(list); continue;
      }
      if (line.startsWith("> ")) {
        const block = document.createElement("blockquote"), quoted = [];
        while (i < lines.length && lines[i].startsWith("> ")) quoted.push(lines[i++].slice(2));
        inline(block, quoted.join("\n")); root.append(block); continue;
      }
      const paragraph = document.createElement("p"), content = [line]; i++;
      while (i < lines.length && lines[i].trim() && !isBlock(lines[i]) &&
             !(lines[i].includes("|") && i + 1 < lines.length && cells(lines[i + 1]).every(cell => /^:?-{3,}:?$/.test(cell)))) content.push(lines[i++]);
      inline(paragraph, content.join("\n")); root.append(paragraph);
    }
  }
  window.JarvisFormat = {render, copyText};
})();

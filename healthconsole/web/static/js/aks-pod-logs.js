"use strict";

// ---------------------------------------------------------------- a pod's logs
// With `killedAt`, the logs of the instance that stopped then (`previous`), 5 minutes either side of it.
function podLogsButton(namespace, pod, container, killedAt) {
  const payload = esc(JSON.stringify({ namespace, pod: pod || "", container: container || "",
    ...(killedAt ? { at: killedAt, previous: "1", spread: 5 } : {}) }));
  return `<button type="button" class="link" data-logs="${payload}"${killedAt ? ' title="The killed instance\'s logs, 5 minutes either side of the kill"' : ""}>logs</button>`;
}

// ---------------------------------------------------------------- log viewer
// Log lines as time · level · message: a JSON line (structured logging) is unpacked and its other fields fold away;
// any other line keeps its text, with its level guessed from words like ERROR or WARN.
const LOG_KEYS = { level: ["level", "severity", "levelname", "lvl", "log.level", "@l"],
  message: ["message", "msg", "@m", "@mt", "log"], time: ["time", "timestamp", "ts", "@t", "asctime", "datetime"] };

function logTone(level) {
  const t = String(level || "").trim().toLowerCase();
  if (/^\d+$/.test(t)) return Number(t) >= 50 ? "error" : Number(t) >= 40 ? "warn" : "";
  return /^(fatal|crit|error|err\b|panic|alert|emerg)/.test(t) ? "error" : /^warn/.test(t) ? "warn" : "";
}

function parseLogLine(raw) {
  const m = /^(\d{4}-\d\d-\d\dT\S+\s+)?(\{[\s\S]*\})\s*$/.exec(raw);
  let o = null;
  if (m) try { o = JSON.parse(m[2]); } catch { o = null; }
  if (!o || typeof o !== "object" || Array.isArray(o)) {
    const tone = /\b(FATAL|CRITICAL|ERROR|Exception|Traceback|panic)\b/.test(raw) ? "error" : /\bWARN(ING)?\b/.test(raw) ? "warn" : "";
    return { time: "", level: "", tone, message: raw, rest: null };
  }
  const pick = (keys) => keys.find((k) => o[k] != null && typeof o[k] !== "object");
  const [lk, mk, tk] = [pick(LOG_KEYS.level), pick(LOG_KEYS.message), pick(LOG_KEYS.time)];
  const rest = Object.fromEntries(Object.entries(o).filter(([k]) => ![lk, mk, tk].includes(k)));
  return { time: tk ? String(o[tk]) : (m[1] || "").trim(), level: lk ? String(o[lk]) : "", tone: logTone(lk && o[lk]),
    message: mk ? String(o[mk]) : m[2], rest };
}

function logViewHtml(lines) {
  if (!lines.length) return '<p class="muted">No lines.</p>';
  const rows = lines.map((raw) => {
    const l = parseLogLine(String(raw));
    const parsed = l.time && !Number.isNaN(Date.parse(l.time)) ? new Date(l.time) : null;
    const when = l.time ? `<span class="ll-time" title="${esc(l.time)}">${esc(parsed ? parsed.toLocaleTimeString() : l.time)}</span>` : "";
    const more = l.rest && Object.keys(l.rest).length
      ? `<details class="ll-more"><summary>fields</summary><pre>${esc(JSON.stringify(l.rest, null, 2))}</pre></details>` : "";
    return `<div class="ll${l.tone ? ` ll-${l.tone}` : ""}" data-raw="${esc(raw)}">${when}${l.level ? `<span class="ll-level">${esc(l.level)}</span>` : ""}<span class="ll-msg">${esc(l.message)}</span>${more}</div>`;
  });
  const wrap = stored.get("ahc.logWrap") !== "0";
  return `<div class="logview${wrap ? " wrap" : ""}"><div class="logview-tools">
      <input type="search" class="logview-filter" placeholder="Filter these lines" aria-label="Filter these lines">
      <label class="inline"><input type="checkbox" class="logview-bad"> errors and warnings only</label>
      <label class="inline" title="Off: one line each, scroll sideways"><input type="checkbox" class="logview-wrap" ${wrap ? "checked" : ""}> wrap</label>
      <button type="button" class="link logview-copy" title="Copy the lines shown">copy</button>
      <span class="muted logview-count">${fmt(lines.length)} lines</span></div>
    <div class="logview-lines">${rows.join("")}</div></div>`;
}

function filterLogView(view) {
  const text = view.querySelector(".logview-filter").value.trim().toLowerCase();
  const bad = view.querySelector(".logview-bad").checked;
  const lines = [...view.querySelectorAll(".ll")];
  let shown = 0;
  for (const line of lines) {
    const hide = (bad && !line.matches(".ll-error, .ll-warn")) || (!!text && !line.dataset.raw.toLowerCase().includes(text));
    line.classList.toggle("hidden", hide);
    if (!hide) shown += 1;
  }
  view.querySelector(".logview-count").textContent = shown === lines.length ? `${fmt(lines.length)} lines` : `${fmt(shown)} of ${fmt(lines.length)} lines`;
}

document.addEventListener("input", (event) => {
  if (event.target.matches(".logview-filter")) filterLogView(event.target.closest(".logview"));
});
document.addEventListener("change", (event) => {
  const view = event.target.closest(".logview");
  if (!view) return;
  if (event.target.matches(".logview-bad")) filterLogView(view);
  if (event.target.matches(".logview-wrap")) { view.classList.toggle("wrap", event.target.checked); stored.set("ahc.logWrap", event.target.checked ? "1" : "0"); }
});
document.addEventListener("click", (event) => {
  const copy = event.target.closest(".logview-copy");
  if (copy) {
    const lines = [...copy.closest(".logview").querySelectorAll(".ll:not(.hidden)")].map((l) => l.dataset.raw);
    copyText(lines.join("\n"), copy, "copied");
    return;
  }
  const close = event.target.closest("[data-logs-close]");
  if (close) {
    const panel = close.closest("tr.logs-row"), back = panel && panel.previousElementSibling;
    closeLogsRow(panel);
    if (back) showUnderPinned(back);
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !document.querySelector("tr.logs-row")) return;
  if (event.target.matches && event.target.matches("input, select, textarea") && event.target.value) return;
  document.querySelectorAll("tr.logs-row").forEach(closeLogsRow);
});

// A log panel in a row under the row clicked, one open at a time: ✕ Close, Esc or the same button again closes it.
// `fill(body, head)` loads it; `labels` are the button's text while closed and open.
function toggleLogsRow(button, title, fill, labels = ["logs", "hide logs"]) {
  const row = button.closest("tr");
  if (!row) return;
  const mine = row.nextElementSibling && row.nextElementSibling.classList.contains("logs-row");
  row.parentElement.querySelectorAll(":scope > tr.logs-row").forEach(closeLogsRow);  // a row opened inside one keeps it open
  if (mine) return;
  const panel = document.createElement("tr");
  panel.className = "logs-row";
  panel.dataset.attached = "";
  panel.logsButton = button;
  panel.logsLabels = labels;
  panel.openedAt = performance.now();
  const host = row.closest(".logs-panel, [data-jump]");
  const from = !host ? "" : host.classList.contains("logs-panel") ? (host.querySelector(".logs-panel-head strong") || {}).textContent || "" : host.dataset.jump;
  panel.innerHTML = `<td colspan="${row.children.length}"><div class="logs-panel"><div class="logs-panel-head">${from ? `<span class="panel-from muted">${esc(from)} ›</span>` : ""}<strong>${title}</strong>
    <span class="spacer"></span><button type="button" class="link" data-logs-close title="Close and go back to its row (Esc)">✕ Close</button></div><div class="logs-panel-body"></div></div></td>`;
  row.after(panel);
  button.textContent = labels[1];
  fill(panel.querySelector(".logs-panel-body"), panel.querySelector(".logs-panel-head strong"));
  showUnderPinned(panel);
}


function closeLogsRow(panel) {
  if (!panel) return;
  if (panel.logsButton) panel.logsButton.textContent = panel.logsLabels[0];
  panel.remove();
}

// A pod's logs from the API (`api/explore/logs`) into a logs row, titled with the pod and where they came from.
function podLogsRow(button, clusterId, target) {
  const name = `${esc(target.namespace)}/${esc(target.pod || "*")}${target.container ? "/" + esc(target.container) : ""}`;
  toggleLogsRow(button, `Logs: ${name}`, async (box, head) => {
    box.innerHTML = loading("Loading logs…");
    try {
      const logs = await api("api/explore/logs", { params: { id: clusterId, ...target, lines: 200 } });
      const around = target.at ? `, 5 minutes either side of the kill at ${esc(new Date(target.at).toLocaleString())}` : "";
      head.innerHTML = `Logs: ${name}${around} <span class="muted">via ${esc(logs.source || "")}</span>`;
      box.innerHTML = (logs.error ? noticeHtml(logs.error) : "") + logViewHtml(logs.lines || []);
    } catch (error) {
      box.innerHTML = errorHtml(error);
    }
  });
}

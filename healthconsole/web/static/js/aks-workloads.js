"use strict";

// ---------------------------------------------------------------- workloads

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
    if (back) { back.style.scrollMarginTop = `${toolbarHeight(back) + 8}px`; back.scrollIntoView({ block: "nearest" }); }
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
  panel.scrollIntoView({ block: "nearest" });
}

const toolbarHeight = (el) => ((el && el.closest(".tab-body, #tab-body") || document).querySelector(".tab-tools") || { offsetHeight: 0 }).offsetHeight;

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

// ---------------------------------------------------------------- workload details
// Any line naming a Deployment, StatefulSet or DaemonSet opens its details under it (`api/workload/detail`, Kubernetes
// API, read on click), then its CPU and memory over 30 days and its runtime's memory (`api/workload/history`).
function workloadButton(namespace, label, text = label) {
  const at = String(label || "").indexOf("/");
  const owner = at > 0 ? podWorkload(label.slice(0, at), label.slice(at + 1)) : null;
  if (!owner || !namespace) return esc(text || "");
  const payload = esc(JSON.stringify({ namespace, kind: owner.kind, workload: owner.name }));
  return `<button type="button" class="link" data-workload="${payload}" title="Open its details: HPA, requests against use, pods, events">${esc(text)}</button>`;
}

const cpuText = (m) => (m == null ? "–" : m >= 1000 ? `${(m / 1000).toFixed(m >= 10000 ? 0 : 2)} cores` : `${Math.round(m)}m`);
const memText = (mib) => (mib == null ? "–" : mib >= 1024 ? `${(mib / 1024).toFixed(1)} GiB` : `${Math.round(mib)} MiB`);
// What one pod uses now, with its share of what it reserves (what an HPA averages over the pods) and of its limit.
function podUseCell(p, what) {
  const use = (p.use || {})[what], text = what === "cpu" ? cpuText : memText;
  if (!use) return markup('<span class="muted" title="No reading for it now">–</span>');
  const shares = [use.request && `${pctOf(use.used, use.request)}% of request`, use.limit && `${pctOf(use.used, use.limit)}% of limit`].filter(Boolean);
  return markup(`<span data-v="${use.used}" title="Reserves ${use.request ? text(use.request) : "nothing"}, limit ${use.limit ? text(use.limit) : "none"}">${
    esc(text(use.used))}</span><div class="muted">${shares.join(" · ") || "no request or limit"}</div>`);
}
// "3 d 4 h", "5 h 20 min", "12 min": how long since an ISO time (an HPA at max, a pod started).
function sinceText(iso) {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(iso)) / 60000));
  const days = Math.floor(minutes / 1440), hours = Math.floor((minutes % 1440) / 60);
  return days ? `${days} d ${hours} h` : hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}
// A container's runtime memory cap against its limit, in words: what's set, its share of the limit, the room outside it.
function runtimeCapHtml(cap) {
  if (!cap) return "–";
  const limit = cap.limit_mib ? memText(cap.limit_mib) : "";
  if (cap.cap_mib == null) {
    return cap.runtime ? `<strong>${esc(cap.runtime)}</strong> <span class="muted">${esc(cap.how)}</span>`
      : `<span class="muted" title="Only the Deployment's env, command and args are read (the Kubernetes API, no exec): a cap set in the image (its ENV or entrypoint) or through envFrom isn't seen">${cap.how ? esc(cap.how)
        : `none in its env or arguments (the image or an envFrom may still set one)${limit ? `; its limit is ${limit}` : "; no memory limit set"}`}</span>`;
  }
  return `<strong>${esc(cap.runtime)}</strong> ${memText(cap.cap_mib)} <span class="muted">${esc(cap.how)}</span>${limit
    ? `<div class="muted">${fmt(cap.of_limit)}% of the ${limit} limit · ${memText(cap.outside_mib)} left for everything outside it</div>`
    : '<div class="muted">no memory limit set</div>'}`;
}
const ofRequest = (p) => (p == null ? "" : ` <span class="muted">(${fmt(p)}%)</span>`);

// ---------------------------------------------------------------- one workload's page (Workloads)
// Two levels, like Investigate: the lists, then one workload's page in their place, full width, with its tabs. Every
// way in leads here (its name on any list, Go to workload, details ›); the trail in the pinned toolbar says where you
// are, and "back" returns to the same list at the same place, the row marked ✓ followed.
const wlKey = (t) => `${t.namespace}|${t.kind}|${t.workload}`;
function scrollerOf(el) {
  for (let n = el && el.parentElement; n; n = n.parentElement) {
    const y = getComputedStyle(n).overflowY;
    if ((y === "auto" || y === "scroll") && n.scrollHeight > n.clientHeight) return n;
  }
  return document.scrollingElement || document.documentElement;
}
// `el` at the top of its scroller, below the bars pinned there (Panes' resource header, a tab's toolbar).
function scrollUnderPinned(el, gap = 8, behavior = "smooth") {
  const scroller = scrollerOf(el), page = scroller === (document.scrollingElement || document.documentElement);
  const top = page ? 0 : scroller.getBoundingClientRect().top;
  const pinned = [...scroller.querySelectorAll(".pane-head, .view-head, .tab-tools")]
    .filter((h) => !h.contains(el) && h.offsetParent !== null && getComputedStyle(h).position === "sticky");
  const covered = Math.max(top, ...pinned.map((h) => top + (parseFloat(getComputedStyle(h).top) || 0) + h.offsetHeight));
  scroller.scrollBy({ top: el.getBoundingClientRect().top - covered - gap, behavior });
}
const workloadTitle = (t) => `${t.namespace} / ${t.kind} ${t.workload}`;
// The address's `wl=namespace|Kind|name` back into a workload (null for anything else).
function parseWorkloadKey(text) {
  const parts = String(text || "").split("|");
  return parts.length === 3 && parts.every(Boolean) ? { namespace: parts[0], kind: parts[1], workload: parts[2] } : null;
}
function openWorkloadPage(body, node, target, { view, from, row, pods = [], away = false, restoring = false } = {}) {
  const lists = body.querySelector(".aks-lists"), page = body.querySelector(".wl-page"), tools = body.querySelector(".tab-tools");
  if (!lists || !page) return;
  if (!body.wlPage) {  // from a list: remember which one and where, to come back to it
    const scroller = scrollerOf(lists), sub = body.querySelector("[data-aks-sub].active");
    body.wlBack = { scroller, top: scroller.scrollTop, row, away,
      from: from || (sub ? (AKS_SUBS.find(([key]) => key === sub.dataset.aksSub) || [, "the list"])[1] : "the list") };
  }
  body.wlPage = target;
  const origin = body.wlBack.from, back = origin === "Go to workload" ? "the lists" : origin;
  lists.classList.add("hidden");
  tools.classList.add("on-page");
  const trail = tools.querySelector(".wl-trail");
  trail.innerHTML = trailHtml([...(body.wlBack.away ? [] : [{ label: "Workloads", attr: "data-wl-back" }]),  // from a node: back is the node
    { label: origin, attr: "data-wl-back" }, { label: workloadTitle(target) }]);
  trail.classList.remove("hidden");
  page.innerHTML = `<p class="wl-page-back"><button type="button" class="link" data-wl-back>← back to ${esc(back)}</button></p>
    <h3 class="wl-page-head"></h3><div class="wl-page-body"></div>`;
  page.classList.remove("hidden");
  page.spotPods = row ? [...row.querySelectorAll("[data-pod]")].map((b) => JSON.parse(b.dataset.pod).pod) : pods;  // the pods you came for
  if (!view && page.spotPods.length) view = "pods";  // shown where they're listed, without changing the view you keep
  openWorkload(page.querySelector(".wl-page-body"), page.querySelector(".wl-page-head"), node.id, target, view, !view);
  body.wlBack.scroller.scrollTop = 0;
  state.subPage = { wl: wlKey(target), ...(view ? { wlv: view } : {}) };
  state.subTitle = workloadTitle(target);
  navRecord(!restoring);
}
// On a workload's page opened from a row naming pods: those pods' rows, outlined (once, the first view drawn).
function spotPods(box) {
  const page = box.closest(".wl-page"), names = new Set((page && page.spotPods) || []);
  if (!names.size) return;
  page.spotPods = [];
  setTimeout(() => {
    const rows = [...box.querySelectorAll("[data-pod]")].filter((b) => names.has(JSON.parse(b.dataset.pod).pod)).map((b) => b.closest("tr") || b);
    if (!rows.length) return;
    scrollUnderPinned(rows[0]);
    rows.forEach((r) => spotlight(r));
    holdUnderPinned(rows[0], page);  // the page's cards still reading above would push it down
  }, 0);
}
// "← back" on a workload's page: the browser's Back when the page before it is the list or the page that opened it
// from another tab (a node's), else back to the lists.
function leaveWorkloadPage(body) {
  const back = (history.state || {}).back;
  if (back && ((body.wlBack && body.wlBack.away) || back.hash === routeHash({ ...currentRoute(), sub: {} }))) { history.back(); return; }
  closeWorkloadPage(body);
  state.subPage = {};
  state.subTitle = "";
  navRecord(true);
}
// Back or Forward between the lists and a workload's page: opened or closed where it is, the list's place kept.
function workloadSubInPlace(sub) {
  const body = $("tab-body");
  if (!body || !body.querySelector(".aks-lists") || !state.exploreNode) return false;
  const target = parseWorkloadKey(sub.wl);
  if (!target && body.wlPage) closeWorkloadPage(body);
  else if (target && (!body.wlPage || wlKey(body.wlPage) !== wlKey(target))) openWorkloadPage(body, state.exploreNode, target, { view: sub.wlv, restoring: true });
  state.subPage = { ...sub };
  state.subTitle = target ? workloadTitle(target) : "";
  return true;
}
function closeWorkloadPage(body) {
  const lists = body.querySelector(".aks-lists"), page = body.querySelector(".wl-page"), tools = body.querySelector(".tab-tools");
  const target = body.wlPage, back = body.wlBack;
  if (!target || !lists) return;
  body.wlPage = body.wlBack = null;
  page.classList.add("hidden");
  page.innerHTML = "";
  tools.classList.remove("on-page");
  tools.querySelector(".wl-trail").classList.add("hidden");
  lists.classList.remove("hidden");
  const sameAs = (b, attr) => { const t = JSON.parse(b.dataset[attr]); return wlKey(t) === wlKey(target); };
  const shown = [...lists.querySelectorAll(".aks-sub:not(.hidden) [data-workload], .aks-sub:not(.hidden) [data-evidence]")]
    .filter((b) => sameAs(b, b.dataset.workload !== undefined ? "workload" : "evidence"));
  const row = back.row && back.row.isConnected ? back.row : shown.length ? shown[0].closest("tr") : null;
  for (const b of shown.filter((b) => b.dataset.workload !== undefined)) {
    if (!b.previousElementSibling || !b.previousElementSibling.classList.contains("seen-mark")) b.insertAdjacentHTML("beforebegin", `${FOLLOWED_HTML} `);
  }
  markCameFrom(lists, row, { spot: true });
  back.scroller.scrollTop = back.top;
}

// A workload's reads, kept per panel for the workload it shows: the details once for every tab, history and YAML the
// first time their tab opens. "Go to workload" reuses one panel, so another workload starts afresh.
function workloadCache(box, target) {
  const key = `${target.namespace}|${target.kind}|${target.workload}`;
  if (!box.wl || box.wl.key !== key) box.wl = { key };
  return box.wl;
}
const once = (cache, name, read) => (cache[name] ||= read().catch((error) => ({ error: error.message })));

async function loadWorkloadView(box, head, clusterId, target, view, cache) {
  const params = { cluster: clusterId, namespace: target.namespace, kind: target.kind, workload: target.workload };
  box.innerHTML = loading("Reading it from the Kubernetes API: the workload, its HPA, pods, metrics and events…");
  const read = await once(cache, "detail", () => api("api/workload/detail", { params }));
  if (!box.isConnected) return;
  // Without the Kubernetes API, What happened, Memory & history and Export still answer from Container Insights or the monitoring tool.
  const apiDown = !!(read.error || !read.available);
  const d = apiDown ? { containers: [], pods: [], findings: [], overview: { namespace: target.namespace } } : read;
  head.innerHTML = `${esc(target.kind)} ${esc(target.namespace)}/${esc(target.workload)} <span class="muted">${apiDown ? "· Kubernetes API not read" : `via ${esc(d.source || "the Kubernetes API")}`}</span>`;
  if (apiDown && !["history", "incident"].includes(view)) {
    box.innerHTML = `${noticeHtml(`The Kubernetes API couldn't be read: ${read.error || read.reason}`)}
      <p>This tab needs it. <strong>What happened</strong>, <strong>Memory &amp; history</strong> and <strong>Export</strong> still work: they read Container Insights or the
        monitoring tool picked in the Scope bar, without the overview, HPA, containers, pods or YAML.</p>
      <p><button type="button" class="primary" data-wl-open-history>Open Memory &amp; history</button></p>`;
    box.querySelector("[data-wl-open-history]").addEventListener("click", () => box.parentElement.querySelector('.wl-bar [data-wl-view="history"]').click());
    return;
  }
  if (view === "detail") { box.innerHTML = workloadDetailHtml(d, "overview"); spotPods(box); return; }
  if (view === "pods") { box.innerHTML = workloadDetailHtml(d, "pods"); spotPods(box); return; }
  if (view === "incident") { loadIncident(box, clusterId, params, d, cache); return; }
  if (view === "yaml") {
    box.innerHTML = loading("Reading its YAML and what's around it: revisions, HPA, PDB, Services, ConfigMaps, namespace rules…");
    const y = await once(cache, "yaml", () => api("api/workload/yaml", { params }));
    if (!box.isConnected) return;
    if (y.error || !y.available) { box.innerHTML = noticeHtml(y.error || y.reason); return; }
    box.innerHTML = workloadYamlHtml(y);
    wireWorkloadYaml(box, y, d, clusterId, target);
    return;
  }
  box.innerHTML = `<h5>CPU and memory over time, runtime memory</h5><div class="wl-history">${loading("Reading 7 and 30 days of CPU and memory…")}</div>
    <h5>Memory over 7 days, pod by pod</h5><div class="wl-memory">${loading("Reading each pod's memory over 7 days…")}</div>`;
  const targets = Object.fromEntries(((d.hpa || {}).metrics || []).filter((m) => m.type === "Utilization" && typeof m.target === "number")
    .map((m) => [`target_${m.resource}`, m.target]));
  const tool = monitorTool();
  const [h, m] = await Promise.all([
    once(cache, "history", () => api("api/workload/history", { params: { ...params, ...targets, ...(tool ? toolParams(tool) : {}) } })),
    once(cache, "memory", () => api("api/workload/memory", { params: { ...params, ...(d.last_rollout ? { rollout: d.last_rollout } : {}), ...(tool ? toolParams(tool) : {}) } }))]);
  const out = box.querySelector(".wl-history"), memBox = box.querySelector(".wl-memory");
  if (out) out.innerHTML = h.error ? noticeHtml(h.error) : workloadHistoryHtml(h, d);
  if (!memBox) return;
  memBox.innerHTML = m.error ? noticeHtml(m.error) : workloadMemoryHtml(m, d);
  if (m.found) drawMemoryChart(memBox.querySelector("canvas"), m);
}

// The YAML tab: a row of chips per group picks one thing, shown below in one place (never a scroll to find it).
const YAML_GROUPS = [["workload", "This workload"], ["config", "Config it uses"], ["traffic", "Traffic"], ["namespace", "Namespace rules"]];
function workloadYamlHtml(y) {
  const chip = (key, label, title = "") => `<button type="button" class="yaml-chip" data-yaml-pick="${esc(key)}"${title ? ` title="${esc(title)}"` : ""}>${label}</button>`;
  const kept = (y.history.kept || []).length;
  const rows = YAML_GROUPS.map(([group, label]) => {
    const chips = y.objects.map((o, i) => [o, i]).filter(([o]) => o.group === group).map(([o, i]) => chip(`o${i}`, `${esc(o.kind)} <span class="muted">${esc(o.name)}</span>`));
    if (group === "workload") {
      chips.splice(1, 0, chip("changes", `Changes between versions <span class="muted">${kept ? `${fmt(kept)} older kept` : "none kept"}</span>`, "What changed in the pod template from one revision to the next"));
      chips.push(chip("pods", "A running pod", "What actually runs: webhooks can add sidecars or default limits the template doesn't have"));
    }
    if (group === "config" && y.secrets.length) chips.push(`<span class="muted" title="A Secret's content is never read">Secrets, names only: ${esc(y.secrets.join(", "))}</span>`);
    if (group === "traffic" && !chips.length) chips.push('<span class="muted">No Service selects its pods, and no NetworkPolicy applies to them.</span>');
    if (group === "namespace" && !chips.length) chips.push('<span class="muted">No LimitRange or ResourceQuota in this namespace.</span>');
    return chips.length ? `<div class="yaml-group"><span class="muted">${label}</span><div>${chips.join("")}</div></div>` : "";
  }).join("");
  const unread = Object.entries(y.unreadable || {});
  return `${unread.length ? noticeHtml(`Not everything could be read (missing here doesn't mean absent): ${unread.map(([k, why]) => `${k}: ${why}`).join("; ")}`) : ""}
    <div class="yaml-picker">${rows}</div><div class="yaml-shown"></div>`;
}

function wireWorkloadYaml(box, y, d, clusterId, target) {
  const shown = box.querySelector(".yaml-shown");
  const show = (key) => {
    box.querySelectorAll("[data-yaml-pick]").forEach((b) => b.classList.toggle("on", b.dataset.yamlPick === key));
    shown.innerHTML = key === "changes" ? yamlChangesHtml(y.history, target)
      : key === "pods" ? yamlPodsHtml(d)
        : yamlObjectHtml(y.objects[Number(key.slice(1))], y, clusterId);
  };
  box.querySelector(".yaml-picker").addEventListener("click", (event) => {
    const pick = event.target.closest("[data-yaml-pick]");
    if (pick) show(pick.dataset.yamlPick);
  });
  shown.addEventListener("change", (event) => {
    if (event.target.matches("[data-diff-against]")) shown.querySelector(".yaml-diff-out").innerHTML = diffHtml(y.history, Number(event.target.value), target);
  });
  show(y.objects.length ? "o0" : "changes");
}

function yamlObjectHtml(o, y, clusterId) {
  if (!o) return "";
  let extra = "";
  if (o.kind === "Service") {
    const svc = (y.services || []).find((s) => s.service === o.name) || { pods: [], ports: [] };
    const ready = svc.pods.filter((p) => p.ready).length;
    extra = `<p><strong>${fmt(ready)} of ${fmt(svc.pods.length)} pod(s) ready behind it</strong> <span class="muted">· ${esc(svc.type)}${svc.cluster_ip ? ` ${esc(svc.cluster_ip)}` : ""}
      · ports ${esc(svc.ports.join(", ") || "none")}</span></p>
      ${svc.pods.length ? table(["Pod behind it", "Ready", "Node"], svc.pods.map((p) => [p.pod,
        markup(p.ready ? '<span class="ok">ready</span>' : `<span class="txt-critical">not ready</span>${p.terminating ? ' <span class="muted">(terminating)</span>' : ""}`),
        p.node]), "yaml-endpoints") : '<p class="txt-warning">No pod behind it: traffic sent to it has nowhere to go.</p>'}`;
  }
  if (o.kind === "LimitRange" && (y.container_defaults || []).length) {
    extra = `<p class="muted">What a container gets when it sets none itself (why a request or limit can appear that the YAML above doesn't set):</p>
      <ul>${y.container_defaults.filter((f) => f.startsWith(`${o.name}:`)).map((f) => `<li>${esc(f.slice(o.name.length + 2))}</li>`).join("")}</ul>`;
  }
  return `<h5>${esc(o.kind)} ${esc(o.name)}${o.note ? ` <span class="muted">· ${esc(o.note)}</span>` : ""}</h5>${extra}${yamlViewHtml(o, clusterId)}`;
}

function yamlPodsHtml(d) {
  const pods = (d.pods || []).slice(0, 10);
  return `<h5>A running pod</h5><p class="muted">A pod's own YAML is what actually runs: admission webhooks can add containers (a service-mesh sidecar),
    default requests or limits, or volumes the template above doesn't have. Open one to see its YAML tab.</p>
    ${pods.length ? `<p>${pods.map((p) => podButton(d.overview.namespace, p.pod)).join(" ")}</p>${(d.pods || []).length > pods.length ? `<p class="muted">The first ${pods.length} of ${fmt(d.pods.length)}; all are on Pods &amp; events.</p>` : ""}`
      : '<p class="muted">No pod is running now.</p>'}`;
}

function yamlChangesHtml(hist, target) {
  if (!hist.current) {
    return `<h5>Changes between versions</h5><p class="muted">No revision of it could be read: Kubernetes keeps them as ReplicaSets (a Deployment) or
      ControllerRevisions (a StatefulSet or DaemonSet), and none were found for this ${esc(target.kind)}.</p>`;
  }
  const c = hist.current, when = (r) => (r.created ? `${seen(r.created)}` : "time unknown");
  const head = `<h5>Changes between versions</h5>
    <p>Now running <strong>revision ${fmt(c.revision)}</strong>, since ${when(c)} <span class="muted">(${esc(c.from)})</span>.</p>`;
  if (!hist.kept.length) {
    return `${head}<p class="muted">Only this revision is kept, so there's nothing to compare. Kubernetes keeps older ones up to the workload's
      <code>revisionHistoryLimit</code> (10 unless set).</p>`;
  }
  return `${head}<p><label>Compared with <select data-diff-against>${hist.kept.map((r) => `<option value="${r.revision}">revision ${fmt(r.revision)} · started ${esc(sinceText(r.created))} ago</option>`).join("")}</select></label></p>
    <p class="muted">Only the pod template is compared: images, env, requests and limits, probes, volumes, labels and annotations. Env values are never shown; one
      that changed reads <code>‹hidden: changed›</code>. Lines with − were in the older revision, lines with + are in the current one.</p>
    <div class="yaml-diff-out">${diffHtml(hist, hist.kept[0].revision, target)}</div>`;
}

function diffHtml(hist, revision, target) {
  const r = hist.kept.find((k) => k.revision === revision);
  if (!r) return "";
  const cmd = `kubectl rollout history ${target.kind.toLowerCase()}/${target.workload} -n ${target.namespace} --revision=`;
  const tools = `<p class="muted">The same with kubectl: <code>${esc(cmd)}${r.revision}</code> and <code>${esc(cmd)}${hist.current.revision}</code></p>`;
  if (!r.diff.lines.length) return `<p class="ok">✓ The pod templates of revisions ${fmt(r.revision)} and ${fmt(hist.current.revision)} are the same.</p>${tools}`;
  const cls = { "+": "d-add", "-": "d-del", "@": "d-hunk", " ": "d-ctx" };
  return `<pre class="yaml diff">${r.diff.lines.map(([op, text]) => (op === "@" ? '<span class="d-hunk">⋯</span>'
    : `<span class="${cls[op]}">${op === " " ? " " : op} ${esc(text)}</span>`)).join("")}</pre>
    ${r.diff.truncated ? '<p class="muted">The first 400 changed lines; the rest are left out.</p>' : ""}${tools}`;
}

// A workload's memory week: facts to read a memory problem from (a climb that resets on restart, a jump after a rollout),
// never a verdict. Container Insights, else the monitoring tool.
function workloadMemoryHtml(m, d) {
  const sent = `<details class="mon-query"><summary>Queries sent</summary>${queryBlock({ queries: m.queries || [] })}</details>`;
  if (!m.found) return `<p class="muted">${esc(m.reason || "No memory history for this workload.")}</p>${sent}`;
  const limit = (d.containers || []).reduce((sum, c) => sum + (c.memory.limit || 0), 0) || null;
  const r = m.rollout;
  const side = (x) => (x ? [markup(memText(x.memory_per_pod)), markup(fmt(x.pods)), markup(fmt(x.restarts))] : ["–", "–", "–"]);
  const around = r ? `<p><strong>Last rollout ${esc(new Date(r.at).toLocaleString())}</strong> <span class="muted">(${esc(sinceText(r.at))} ago): the 24 hours
      before against the 24 after</span></p>${table(["", "Memory per pod (average)", "Pods running (average)", "Restarts"],
      [["Before", ...side(r.before)], ["After", ...side(r.after)]], "wl-rollout")}`
    : `<p class="muted">${d.last_rollout ? `The last rollout (${esc(new Date(d.last_rollout).toLocaleString())}) is outside these 7 days, or one side has too little data to compare.`
      : "No rollout time is known for this workload (only a Deployment's is), so there's no before and after."}</p>`;
  const rows = m.pods.map((p) => [p.pod, markup(p.before_window
    ? `<span class="muted" data-v="0" title="Its first reading is at the start of these 7 days: it started earlier">before these 7 days</span>`
    : `<span data-v="${new Date(p.started).getTime()}" title="${esc(new Date(p.started).toLocaleString())}">${esc(sinceText(p.started))} ago</span>`),
    markup(`<span data-v="${p.now_mib}">${memText(p.now_mib)}</span>${limit ? ` <span class="muted">${fmt(Math.round(100 * p.now_mib / limit))}% of limit</span>` : ""}`),
    markup(`<span data-v="${p.peak_mib}">${memText(p.peak_mib)}</span>`),
    markup(p.growth_mib_h == null ? '<span class="muted" data-v="0" title="Fewer than 6 hours of readings">–</span>' : `<span data-v="${p.growth_mib_h}">${p.growth_mib_h > 0 ? "+" : ""}${fmt(p.growth_mib_h)} MiB/h</span>`),
    markup(p.restarts ? `<span class="near">${fmt(p.restarts)}</span>` : "0"), markup(p.oom ? `<span class="worse">${fmt(p.oom)}</span>` : "0")]);
  return `<p class="muted">Each line is one pod's memory (working set, its containers added up), hour by hour, from <strong>${esc(m.source)}</strong>.
      ▲ marks a restart, ✕ an OOM kill${r ? ", the dashed line the last rollout" : ""}. A pod whose memory climbs steadily and drops back when it
      restarts behaves differently from one that stays flat; <em>growth</em> is how fast each pod's memory rose over the hours shown
      (since it started, or since these 7 days began). Each point is an hourly average, so a spike shorter than an hour shows lower than it was:
      the true maximum is in <em>CPU and memory over time</em>.</p>
    <p><strong>Median growth ${m.median_growth_mib_h == null ? "–" : `${m.median_growth_mib_h > 0 ? "+" : ""}${fmt(m.median_growth_mib_h)} MiB/h`}</strong>
      <span class="muted">across ${fmt(m.pods.length)} pod(s) seen in 7 days${m.pods.length > m.chart.length ? `; the ${fmt(m.chart.length)} most recent are drawn` : ""}</span></p>
    <div class="wl-memory-chart"><canvas></canvas></div>${around}
    ${table(["Pod", "Started", "Memory now", "Highest hourly average", "Growth", "Restarts", "OOM kills"], rows, "wl-memory-pods")}${sent}`;
}

const chartMs = (t) => new Date(t).getTime();
// One thin line per pod, and marks (restarts, OOM kills) sitting on the lines they belong to. `lines` are
// [{pod, points: [[iso, value]], restarts, oom}].
const podLineSets = (lines) => {
  const palette = ["--accent", "--healthy", "--warning", "--muted"].map(cssVar);
  return lines.map((p, i) => ({ label: p.pod, data: p.points.map(([t, v]) => ({ x: chartMs(t), y: v })), borderWidth: 1.2,
    borderColor: palette[i % palette.length], pointRadius: 0, tension: 0.2 }));
};
function podMarkSets(lines) {
  const at = (p, t) => (p.points.find(([x]) => chartMs(x) >= chartMs(t)) || p.points.at(-1) || [t, 0])[1];
  const marks = (key, style, label) => ({ label, type: "scatter", showLine: false, pointStyle: style, pointRadius: 6, borderColor: cssVar("--critical"),
    backgroundColor: cssVar("--critical"), data: lines.flatMap((p) => (p[key] || []).map((x) => { const t = Array.isArray(x) ? x[0] : x; return { x: chartMs(t), y: at(p, t) }; })) });
  return [marks("restarts", "triangle", "restart"), marks("oom", "crossRot", "OOM kill")];
}
// `text` writes a value (memText, cpuText, fmt); `tick` is the time axis' own format.
function timeLineChart(canvas, datasets, text, tick = { month: "short", day: "numeric", hour: "2-digit" }) {
  if (!canvas || typeof Chart === "undefined") return;
  new Chart(canvas, {
    type: "line", data: { datasets },
    options: { responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
      plugins: { legend: { display: false }, tooltip: { callbacks: {
        title: (items) => (items.length ? new Date(items[0].parsed.x).toLocaleString() : ""),
        label: (ctx) => `${ctx.dataset.label}: ${text(ctx.parsed.y)}` } } },
      scales: { x: { type: "linear", ticks: { color: cssVar("--muted"), maxTicksLimit: 8, callback: (v) => new Date(v).toLocaleString([], tick) },
          grid: { display: false } },
        y: { beginAtZero: true, ticks: { color: cssVar("--muted"), callback: (v) => text(v) }, grid: { color: cssVar("--border") } } } },
  });
}

function drawMemoryChart(canvas, m) {
  if (!canvas || typeof Chart === "undefined") return;
  const top = Math.max(0, ...m.chart.flatMap((p) => p.points.map(([, v]) => v)));
  const roll = m.rollout ? [{ label: "last rollout", data: [{ x: chartMs(m.rollout.at), y: 0 }, { x: chartMs(m.rollout.at), y: top }], borderDash: [5, 4],
    borderColor: cssVar("--text"), borderWidth: 1, pointRadius: 0 }] : [];
  timeLineChart(canvas, [...podLineSets(m.chart), ...podMarkSets(m.chart), ...roll], memText);
}


function workloadDetailHtml(d, part = "overview") {
  const o = d.overview, h = d.hpa;
  const roll = (o.strategy || {}).rollingUpdate || {};
  const head = `<p><strong>${fmt(o.ready ?? 0)} of ${fmt(o.desired ?? 0)} ready</strong>${o.updated != null ? ` · ${fmt(o.updated)} on the latest version` : ""}
    ${o.revision ? ` · revision ${esc(o.revision)}` : ""}${o.created ? ` · created ${seen(o.created)}` : ""}
    · rollout ${esc((o.strategy || {}).type || "–")}${roll.maxSurge != null ? ` (max surge ${esc(roll.maxSurge)}, max unavailable ${esc(roll.maxUnavailable)})` : ""}
    · service account ${esc(o.service_account)}${Object.keys(o.node_selector || {}).length ? ` · nodes ${esc(Object.entries(o.node_selector).map(([k, v]) => `${k}=${v}`).join(", "))}` : ""}</p>
    ${o.rollout && o.rollout.reason ? `<p class="muted">Last rollout: ${esc(o.rollout.reason)}${o.rollout.lastUpdateTime ? `, ${seen(o.rollout.lastUpdateTime)}` : ""}. ${esc(o.rollout.message || "")}</p>` : ""}
    <p class="muted">Images: ${(o.images || []).map((i) => `<code>${esc(i)}</code>`).join(", ")}</p>`;
  const unread = Object.entries(d.unreadable || {}).map(([k, why]) => `<p class="muted">Couldn't read its ${esc(k.replace("_", " "))}: ${esc(why)}</p>`).join("");
  const findings = (d.findings || []).length ? `<h5>What the checks say</h5>${table(["", "Problem", "What to do"], d.findings.map((f) => [
    markup(pill(SEVERITY_STATUS[f.severity])), markup(`${esc(f.problem)}${f.container ? ` <span class="muted">(container ${esc(f.container)})</span>` : ""}<br><span class="muted">${esc(f.why)}</span>`), markup(`${esc(f.action)}${ruleHtml(f.rule)}`)]), "wl-findings")}` : "";
  if (part === "pods") return unread + workloadPodsHtml(d) + workloadEventsHtml(d);
  return head + unread + findings + workloadHpaHtml(h, d) + workloadContainersHtml(d);
}

// An HPA condition in words: ScalingLimited is good when False (within min and max); the others when True.
function hpaConditionHtml(c) {
  const limited = c.type === "ScalingLimited", good = limited ? c.status !== "True" : c.status === "True";
  const [tone, label] = good ? ["healthy", limited ? "within range" : "OK"] : limited ? ["warning", "at min or max"] : ["critical", "can't scale"];
  return pillHtml(tone, label, { rank: null });
}

function workloadHpaHtml(h, d) {
  if (!h) return `<h5>Scaling</h5><p class="muted">No HPA: it runs a fixed ${fmt(d.overview.desired ?? 0)} replica(s).</p>`;
  const line = h.decides == null ? `Its HPA has no CPU or memory reading now, so it can't say which metric decides.`
    : h.limited ? `Held at its maximum of ${fmt(h.max)} by <strong>${esc(h.decides)}</strong>: that metric alone asks for ${fmt(h.wants)} pods.`
      : `<strong>${esc(h.decides)}</strong> decides: it asks for ${fmt(h.wants)} pods (min ${fmt(h.min)}, max ${fmt(h.max)}).`;
  const metrics = table(["Metric", "Target", "Now", "Pods it asks for"], h.metrics.map((m) => {
    const unit = m.type === "Utilization" ? "% of request" : "";
    return [markup(`${esc(m.resource)}${m.resource === h.decides ? ` ${pillHtml(h.limited ? "critical" : "info", h.limited ? "holds it at max" : "sets the count", { rank: null, title: "The metric whose reading decides how many pods the HPA asks for" })}` : ""}`),
      markup(`${esc(m.target)}${unit ? `% <span class="muted">${unit.slice(2)}</span>` : ""}`), markup(m.current == null ? "–" : `${esc(m.current)}${unit ? "%" : ""}`),
      markup(m.asks == null ? "–" : fmt(m.asks) + (m.asks > h.max ? ` <span class="muted">(capped at ${fmt(h.max)})</span>` : m.asks < h.min ? ` <span class="muted">(min ${fmt(h.min)})</span>` : ""))];
  }), "wl-hpa");
  const conditions = table(["Condition", "Status", "Reason", "Kubernetes says", "Since"], (h.conditions || []).map((c) => [
    c.type, markup(`${esc(c.status)} ${hpaConditionHtml(c)}`),
    c.reason || "", markup(`<span class="muted ai-msg">${esc(c.message || "")}</span>`), markup(c.lastTransitionTime ? seen(c.lastTransitionTime) : "–")]), "wl-hpa-conditions");
  const down = (h.behavior || {}).scaleDown, up = (h.behavior || {}).scaleUp;
  const behave = (name, b) => (b ? `${name}: wait ${fmt(b.stabilizationWindowSeconds ?? (name === "Scale down" ? 300 : 0))} s${(b.policies || []).map((p) => `, ${esc(p.type)} ${fmt(p.value)} per ${fmt(p.periodSeconds)} s`).join("")}` : "");
  const pinned = h.at_max_since ? `<p><strong>At its maximum for ${esc(sinceText(h.at_max_since))}</strong> <span class="muted">· since
    ${esc(new Date(h.at_max_since).toLocaleString())}, from Kubernetes' ScalingLimited condition</span></p>` : "";
  return `<h5>Scaling: HPA ${esc(h.name)}</h5>
    <p class="big-line">${line}</p>${pinned}
    <p class="muted">${fmt(h.current)} now, ${fmt(h.desired ?? h.current)} wanted, min ${fmt(h.min)}, max ${fmt(h.max)}${h.last_scale ? ` · last scaled ${seen(h.last_scale)}` : ""}.
      Each metric asks for <em>current pods × now ÷ target</em> (left alone within 10%), and the highest one wins.
      ${[behave("Scale up", up), behave("Scale down", down)].filter(Boolean).map(esc).join(" · ") || "Default behaviour: scale down after 5 minutes at a lower reading."}</p>
    ${metrics}${conditions}`;
}

function workloadContainersHtml(d) {
  const probe = (p) => (p ? `${esc(p.how)}${p.initialDelaySeconds ? `, after ${fmt(p.initialDelaySeconds)} s` : ""}${p.periodSeconds ? `, every ${fmt(p.periodSeconds)} s` : ""}` : '<span class="muted">none</span>');
  const rows = d.containers.map((c) => [
    markup(`<strong>${esc(c.name)}</strong>${c.sidecar ? ' <span class="muted">sidecar</span>' : ""}`),
    markup(`${cpuText(c.cpu.request)} / ${cpuText(c.cpu.limit)}`), markup(`${cpuText(c.cpu.used)}${ofRequest(c.cpu.of_request)}`),
    markup(`${memText(c.memory.request)} / ${memText(c.memory.limit)}`), markup(`${memText(c.memory.used)}${ofRequest(c.memory.of_request)}${c.memory.of_limit != null ? ` <span class="muted">${fmt(c.memory.of_limit)}% of limit</span>` : ""}`),
    markup(`<span class="muted">start: ${probe(c.probes.startup)}<br>ready: ${probe(c.probes.readiness)}<br>live: ${probe(c.probes.liveness)}</span>`),
    markup(runtimeCapHtml(c.runtime_cap) + ((c.memory_flags || []).length ? `<div class="muted">${c.memory_flags.map((f) => f.flag
      ? `<code>${esc(f.flag)}</code> ${esc(f.source)}` : `${esc(f.source)}: ${esc(f.note)}`).join("<br>")}</div>` : ""))]);
  const mounts = d.containers.flatMap((c) => (c.mounts || []).filter((m) => m.kind === "emptyDir").map((m) =>
    `container ${esc(c.name)}: <code>${esc(m.path)}</code> emptyDir${m.memory ? " in memory" : " on the node's disk"}${m.size_limit ? `, limit ${esc(m.size_limit)}` : ", no size limit"}`));
  const notes = d.containers.flatMap((c) => (c.notes || []).map((n) => `${esc(c.name)}: ${esc(n)}`));
  return `<h5>Containers: requests against use ${kubeHowButton("runtime-memory", runtimeMemoryHow(d))}</h5>
    <p class="muted">Use is the average over its pods right now (metrics-server)${d.usage_live ? "" : ", not available on this cluster"}. The HPA compares use with the <em>request</em>;
      the limit is where a container is throttled (CPU) or killed (memory). <em>Runtime memory cap</em> is what its runtime (Java, Node.js,
      Go, .NET) is told it may use, against its limit. It's read from the Deployment's own env, command and args (only those flags, never the
      rest of a value); a cap set inside the image or through <code>envFrom</code> isn't seen.</p>
    ${table(["Container", "CPU request / limit", "CPU used, average per pod (of request)", "Memory request / limit", "Memory used, average per pod (of request)", "Probes", "Runtime memory cap"], rows, "wl-containers")}
    ${notes.length ? `<ul class="wl-notes">${notes.map((n) => `<li>${n}</li>`).join("")}</ul>` : ""}
    ${mounts.length ? `<p class="muted">Scratch volumes (counted in the pod's memory when in memory, or as page cache when written often): ${mounts.join(" · ")}</p>` : ""}`;
}

// The commands to check a container's runtime memory settings yourself: what the spec sets (a read, as the console
// does), and what the running process got (exec: a permission the console doesn't use and Reader doesn't have).
function runtimeMemoryHow(d) {
  const o = d.overview || {}, kind = { Deployment: "deploy", StatefulSet: "statefulset", DaemonSet: "daemonset" }[o.kind] || "deploy";
  const ns = o.namespace || "<namespace>", name = o.name || "<workload>", first = ((d.containers || [])[0] || {}).name || "<container>";
  const flags = String.raw`-Xm[xs][0-9]+[kKmMgG]?|-XX:[A-Za-z]*RAMPercentage=[0-9.]+|--max-old-space-size=[0-9]+|GOMEMLIMIT=[^ ]+|DOTNET_GCHeapHardLimit[A-Za-z]*=[^ ]+`;
  return {
    from: "What the console reads (a GET, Reader is enough), then what the running process actually got, which only exec can show:",
    cmd: `# 1. What the ${o.kind || "workload"}'s own spec sets: each container's env names and envFrom (no values)
kubectl get ${kind} -n ${ns} ${name} -o jsonpath='{range .spec.template.spec.containers[*]}{.name}{": env="}{.env[*].name}{"  envFrom="}{.envFrom}{"\n"}{end}'

# 2. What the running process got, image and envFrom included (runs inside one pod: needs pods/exec)
kubectl exec -n ${ns} ${kind}/${name} -c ${first} -- sh -c 'tr "\0" " " < /proc/1/cmdline; echo; env' | grep -oE -- '${flags}'

# 3. A Java app's effective heap max, defaults included (needs pods/exec and jcmd in the image)
kubectl exec -n ${ns} ${kind}/${name} -c ${first} -- jcmd 1 VM.flags | tr ' ' '\n' | grep -E 'MaxHeapSize|MaxRAMPercentage'`,
    note: "The console only reads (GET) and never runs exec: commands 2 and 3 run inside a pod and need pods/exec (in AKS, Azure Kubernetes Service RBAC Writer or a role that grants it), which Reader doesn't have. Change -c to check another container.",
  };
}

function workloadPodsHtml(d) {
  const pods = d.pods || [];
  const spread = (d.spread || {});
  const zones = (spread.zones || []).filter(([z]) => z).map(([z, n]) => `zone ${esc(z)}: ${fmt(n)}`).join(", ");
  const crowded = (spread.nodes || []).filter(([, n]) => n > 1).slice(0, 3).map(([node, n]) => `${esc(node)}: ${fmt(n)}`).join(", ");
  return `<h5>Pods (${fmt(pods.length)})</h5>
    <p class="muted">On ${fmt((spread.nodes || []).length)} node(s)${zones ? `; ${zones}` : ""}${crowded ? `; most on one node: ${crowded}` : ""}.</p>
    ${table(["Pod", "CPU now", "Memory now", "Node (pool)", "Zone", "Ready", "Restarts", "Last exit", "Started", ""], pods.map((p) => [
      markup(podButton(d.overview.namespace, p.pod)), podUseCell(p, "cpu"), podUseCell(p, "memory"), markup(`${esc(p.node)} <span class="muted">${esc(p.pool)}</span>`), p.zone || "–",
      markup(`${p.ready < p.containers ? pill("warning") + " " : ""}${fmt(p.ready)}/${fmt(p.containers)}${p.waiting ? ` <span class="muted">${esc(p.waiting)}</span>` : ""}`),
      markup(fmt(p.restarts)), markup(p.last_exit ? `${esc(p.last_exit.reason || "")} ${p.last_exit.code != null ? `(exit ${esc(p.last_exit.code)})` : ""} ${p.last_exit.at ? seen(p.last_exit.at) : ""}` : "–"),
      markup(p.started ? seen(p.started) : "–"), markup(podLogsButton(d.overview.namespace, p.pod))]), "wl-pods-use")}`;
}

function workloadEventsHtml(d) {
  const events = d.events || [];
  return `<h5>Events</h5>${events.length ? table(["When", "Type", "Reason", "Object", "Count", "Message"], events.map((e) => [
    markup(e.at ? seen(e.at) : "–"), markup(e.type === "Warning" ? pill("warning") + " Warning" : esc(e.type || "")), e.reason || "", e.object, markup(fmt(e.count)),
    markup(`<span class="muted ai-msg">${esc(e.message)}</span>`)]), "wl-events")
    : '<p class="muted">No events about it, its pods or its HPA: Kubernetes keeps events about an hour.</p>'}`;
}

function workloadHistoryHtml(h, d) {
  const u = h.usage || {};
  const mib = (bytes) => (bytes == null ? null : bytes / 1048576);
  const rows = (u.containers || []).map((c) => [c.container,
    markup(`${cpuText(c.cpu.p95 * 1000)} / ${cpuText(c.cpu.p99 * 1000)} / ${cpuText(c.cpu.max_7d * 1000)}`), markup(cpuText(c.cpu.max_30d * 1000)),
    markup(`${memText(mib(c.memory.p95))} / ${memText(mib(c.memory.p99))} / ${memText(mib(c.memory.max_7d))}`), markup(memText(mib(c.memory.max_30d)))]);
  const known = (d.containers || []).length > 0;  // none without the Kubernetes API: nothing to compare with
  const podCpu = (d.containers || []).reduce((a, c) => a + (c.cpu.request || 0), 0), podMem = (d.containers || []).reduce((a, c) => a + (c.memory.request || 0), 0);
  const need = Object.entries(known ? h.needed || {} : {}).map(([res, n]) => {
    const now = res === "cpu" ? podCpu : podMem;
    const needed = res === "cpu" ? n.need * 1000 : mib(n.need);
    const text = res === "cpu" ? cpuText : memText;
    const ok = now >= needed;
    return `<li>${ok ? pill("healthy") : pill("warning")} <strong>${esc(res)}</strong>: ${esc(n.basis)} ${text(res === "cpu" ? n.peak * 1000 : mib(n.peak))} per pod, so
      ${ok ? `the request of ${text(now)} keeps it under the ${fmt(n.target)}% target, and the HPA can scale down`
        : `the pod's request must be at least <strong>${text(needed)}</strong> (now ${text(now)}) for the HPA's ${fmt(n.target)}% target to be reachable;
           otherwise this metric keeps asking for more pods`}.</li>`;
  });
  const r = h.runtime || {};
  const live = (d.containers || []).reduce((a, c) => a + (c.memory.used || 0), 0);
  const heapDays = (r.heap_daily || []).map(([, v]) => v).filter((v) => typeof v === "number");
  const runtime = r.found ? `<p>App <strong>${esc(r.app)}</strong> in ${esc(r.source)} <span class="muted">(${esc(r.why)})</span>:
      heap used ${memText(r.heap_used)} of ${memText(r.heap_max)} max (${memText(r.heap_committed)} committed), non-heap ${memText(r.non_heap_used)},
      process ${memText(r.process)}${known ? `; the pod's working set is ${memText(live)} now` : ""}.</p>
      ${heapDays.length ? `<p class="muted">Heap used per day over 30 days: ${memText(Math.min(...heapDays))} to ${memText(Math.max(...heapDays))}${Math.max(...heapDays) < 1.2 * Math.min(...heapDays) ? " (flat: no heap growth)" : ""}.</p>` : ""}
      ${known && r.process && live > 1.3 * r.process ? `<p class="notice partial">The pod holds ${memText(live - r.process)} more than the app's process. That memory is outside the runtime:
        usually files written in the container (logs, temp files, an emptyDir) kept as page cache, or another process. Kubernetes counts it, so the HPA does too.</p>` : ""}`
    : `<p class="muted">Runtime memory: ${esc(r.reason || "not read")}${r.app ? ` (app ${esc(r.app)})` : ""}</p>`;
  const queries = [...(u.queries || []), ...(r.queries || [])];
  return `${(h.notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("")}
    ${u.found ? `<p class="muted">From ${esc(u.source)}, per container and pod.</p>
      ${table(["Container", "CPU p95 / p99 / max, 7 days", "CPU max, 30 days", "Memory p95 / p99 / max, 7 days", "Memory max, 30 days"], rows, "wl-usage")}`
      : `<p class="muted">${esc(u.reason || "No CPU or memory history.")}</p>`}
    ${need.length ? `<p><strong>Requests for its HPA targets</strong> <span class="muted">(memory from its 30-day max, since memory seldom falls back;
      CPU from its 7-day p99, since its max is usually start-up, which the limit covers)</span></p><ul class="wl-notes">${need.join("")}</ul>` : ""}
    ${runtime}
    ${queries.length ? `<details class="mon-query"><summary>Queries sent</summary>${queryBlock({ queries })}</details>` : ""}`;
}

// What an AKS workload depends on in Azure (`explore/dependencies.py`): from its configuration and its identity.
const DEP_SOURCE = { "configuration and identity": "Config + identity", configuration: "Config", identity: "Identity" };
function dependenciesHtml(d) {
  const flag = `<p class="notice partial">${d.config_available
    ? `Read ${esc(d.read)}'s env and the ConfigMaps it uses${d.config_maps.length ? ` (${esc(d.config_maps.join(", "))})` : ""}: their values are
      scanned for host names on this machine, and only host names are shown.`
    : `Configuration not read: ${esc(d.config_reason || "the Kubernetes API isn't available")} So this list comes from Azure alone: what the
      workload's identity holds roles on. A dependency reached with a key or connection string isn't on it.`}
    ${d.secrets_not_read.length ? ` Secrets are never read: it also uses ${esc(d.secrets_not_read.join(", "))}.` : ""}</p>`;
  const who = d.identities.length ? `<p class="muted">Identity: ${d.identities.map((i) => `${esc(i.name)} <span class="muted">(${esc(i.subject)})</span>`).join(", ")}</p>`
    : `<p class="muted">No workload identity found for ${esc(d.service_account ? `service account ${d.service_account}` : `namespace ${d.namespace}`)}.</p>`;
  const rows = table(["Resource", "Type", "From", "Host names", "Found in", "Identity's roles"], d.resources.map((r) => [
    markup(`${esc(r.name)} ${portalLinkHtml(r.id, { label: "↗", title: "Open it in the Azure portal" })}`), r.type.split("/").slice(1).join("/"), DEP_SOURCE[r.source] || r.source,
    markup(esc(r.hosts.join(", ")) || '<span class="muted">–</span>'), markup(`<span class="muted">${esc(r.found_in.join("; "))}</span>`),
    markup(esc([...r.roles, ...r.data_roles.map((x) => `${x} (data)`)].join(", ")) || '<span class="muted">none: uses a key or connection string</span>')]), "dependencies");
  const list = (title, items) => (items.length ? `<h4>${esc(title)}</h4>${table(["Host", "Found in"], items.map((x) => [x.host, markup(`<span class="muted">${esc(x.found_in.join("; "))}</span>`)]))}` : "");
  return `${flag}${who}${d.resources.length ? rows : '<p class="muted">No Azure resources found.</p>'}
    ${d.broad_roles.length ? `<p class="muted">Also holds ${d.broad_roles.map((b) => `${esc(b.role)} on ${esc(b.scope)}`).join("; ")}.</p>` : ""}
    ${list("Services in the cluster", d.in_cluster)}${list("Other hosts (not an Azure resource in scope)", d.other_hosts)}
    ${(d.notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("")}`;
}
async function loadDependencies(box, params) {
  box.innerHTML = loading("Reading its configuration and identity…");
  const d = await api("api/explore/dependencies", { params: { ...scopeParams(currentScope()), ...params } }).catch((error) => ({ error: error.message }));
  box.innerHTML = d.error ? noticeHtml(d.error) : dependenciesHtml(d);
}

// The monitoring tool picked in the Scope bar, for a workload's history (its CPU, memory and runtime memory).
const monitorTool = () => toolKinds().find((k) => (state.selected || {})[k]) || "";

// The toolbar's namespace picker: namespaces with problems first, with their counts. System namespaces sit apart:
// picking one, or "All namespaces, including system", reads them in (`choice.reload`). Kept for this visit only.
const ALL_WITH_SYSTEM = "*system";
function wireNamespacePick(body, node, known, choice) {
  const pick = $("aks-ns");
  if (!pick) return;
  stored.set("ahc.aksNs", null);  // where 1.3 kept the pick across visits
  const counts = namespaceProblems(body), system = new Set(choice.system);
  const inTables = tabLists(body).flatMap((t) => {
    const col = namespaceColumn(t);
    return col < 0 ? [] : listGroups(t).map((rows) => (rows[0].cells[col] ? rows[0].cells[col].textContent.trim() : ""));
  });
  const all = [...new Set([...known, ...inTables].filter(Boolean))].sort();
  const own = all.filter((n) => !system.has(n)), theirs = all.filter((n) => system.has(n));
  const hot = all.filter((n) => counts[n]).sort((a, b) => counts[b] - counts[a] || a.localeCompare(b));
  const option = (n) => `<option value="${esc(n)}">${esc(n)}${counts[n] ? ` (${fmt(counts[n])})` : ""}</option>`;
  pick.innerHTML = `<option value="">All namespaces (${fmt(own.length)})</option>${theirs.length
    ? `<option value="${ALL_WITH_SYSTEM}">All namespaces, including system (${fmt(all.length)})</option>` : ""}${hot.length
    ? `<optgroup label="With problems">${hot.map(option).join("")}</optgroup>` : ""}${hot.length || theirs.length
    ? `<optgroup label="${hot.length ? "All" : "Namespaces"}">${own.map(option).join("")}</optgroup>` : own.map(option).join("")}${theirs.length
    ? `<optgroup label="System">${theirs.map(option).join("")}</optgroup>` : ""}`;
  pick.onchange = () => {  // a property, not a listener: this runs again when a later read adds rows
    state.aksNsPick = pick.value ? { id: node.id, ns: pick.value } : null;
    const wants = pick.value === ALL_WITH_SYSTEM || system.has(pick.value);
    if (wants !== choice.includeSystem) choice.reload(wants);
  };
  const kept = state.aksNsPick && state.aksNsPick.id === node.id ? state.aksNsPick.ns : "";
  if (kept && (kept === ALL_WITH_SYSTEM ? theirs.length : all.includes(kept))) { pick.value = kept; body.reapplyFilter(); }
}

// "Go to workload": the cluster's workloads matching what's typed (a name match first, then the picked namespace's), and
// the one picked opens its details under the toolbar; the Dependencies picker is set to it too.
function wireGoTo(body, node, list, tool) {
  const input = $("aks-go"), menu = $("aks-go-list");
  if (!input) return;
  let found = [], at = 0;
  const known = new Set(list.map((w) => `${w.namespace}/${w.kind}/${w.name}`));
  const add = (w) => { const key = `${w.namespace}/${w.kind}/${w.name}`; if (w.name && !known.has(key)) { known.add(key); list.push(w); } };
  const asked = new Set();
  const readNamespace = async (ns) => {  // no cluster-wide list: that namespace's own (API, Container Insights, the tool)
    if (!ns || asked.has(ns) || list.some((w) => w.namespace === ns)) return;
    asked.add(ns);
    const data = await api("api/explore/workload-names", { params: { id: node.id, namespace: ns, ...(tool ? toolParams(tool) : {}) } }).catch(() => ({}));
    (data.workloads || []).forEach((w) => add({ ...w, namespace: ns }));
    if (document.activeElement === input) show();
  };
  const nsPick = $("aks-ns");
  const pickedNs = () => nsPick.value.replace(ALL_WITH_SYSTEM, "");
  if (nsPick) { nsPick.addEventListener("change", () => readNamespace(pickedNs())); readNamespace(pickedNs()); }
  const hide = () => { menu.hidden = true; input.setAttribute("aria-expanded", "false"); };
  const mark = () => menu.querySelectorAll("[data-go]").forEach((b, i) => { b.classList.toggle("on", i === at); if (i === at) b.scrollIntoView({ block: "nearest" }); });
  const show = () => {
    const q = input.value.trim().toLowerCase(), ns = (($("aks-ns") || {}).value || "").replace(ALL_WITH_SYSTEM, "");
    if (!q) { hide(); return; }
    const rank = (w) => (w.name.toLowerCase() === q ? 0 : w.name.toLowerCase().startsWith(q) ? 2 : 4) - (w.namespace === ns ? 1 : 0);
    found = list.filter((w) => `${w.namespace}/${w.name}`.toLowerCase().includes(q))
      .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name) || a.namespace.localeCompare(b.namespace)).slice(0, 15);
    const typed = /^([a-z0-9][-a-z0-9]*)\/([a-z0-9][-a-z0-9.]*)$/.exec(q);
    if (typed && !found.some((w) => w.namespace === typed[1] && w.name === typed[2])) {
      found.push(...DEP_KINDS.map((kind) => ({ namespace: typed[1], name: typed[2], kind, typed: true })));
    }
    at = 0;
    menu.innerHTML = found.length ? found.map((w, i) => `<button type="button" role="option" data-go="${i}">${w.typed ? "Open as " : ""}<strong>${esc(w.typed ? w.kind : w.name)}</strong>
      <span class="muted">${esc(w.namespace)}${w.typed ? `/${esc(w.name)}` : ` · ${esc(w.kind)}`}</span></button>`).join("")
      : `<span class="muted">No workload matches${list.length ? "" : ": none could be listed, so type namespace/name"}.</span>`;
    menu.hidden = false;
    input.setAttribute("aria-expanded", "true");
    mark();
  };
  const go = (w) => {
    hide();
    input.value = "";
    openWorkloadPage(body, node, { namespace: w.namespace, kind: w.kind, workload: w.name }, { from: "Go to workload" });
  };
  input.addEventListener("input", show);
  input.addEventListener("focus", () => { if (input.value.trim()) show(); });
  input.addEventListener("blur", hide);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { hide(); return; }
    if (menu.hidden || !found.length) { if (event.key === "ArrowDown") show(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      at = (at + (event.key === "ArrowDown" ? 1 : found.length - 1)) % found.length;
      mark();
    } else if (event.key === "Enter") { event.preventDefault(); go(found[at]); }
  });
  menu.addEventListener("mousedown", (event) => event.preventDefault());  // keeps the input focused until the click lands
  menu.addEventListener("click", (event) => { const b = event.target.closest("[data-go]"); if (b) go(found[Number(b.dataset.go)]); });
}

// One workload's Details and Dependencies in one panel (Go to workload, or a workload's name on any line):
// Details first, Dependencies read when picked.
const DEP_KINDS = ["Deployment", "StatefulSet", "DaemonSet"];
// A workload's panel: what it is and what the checks say, its pods, its memory over time, its YAML with what changed
// between revisions, and its dependencies, with what happened to its pods over a few hours. The tab last picked opens next time, in this browser.
const WORKLOAD_VIEWS = [["detail", "Overview"], ["pods", "Pods & events"], ["incident", "What happened"], ["history", "Memory & history"], ["yaml", "YAML & changes"], ["deps", "Dependencies"]];
// An export read again on the server (a workload's, or the cluster's workloads'): the button says so until the file is saved.
async function exportFrom(button, path, params, fallback) {
  if (button.disabled) return;
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "Reading it again…";
  try {
    await download(path, params, fallback);
  } catch (error) {
    showMessage(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}
function openWorkload(box, head, clusterId, target, view = stored.choice("ahc.wlView", WORKLOAD_VIEWS.map(([key]) => key), "detail"), remember = true) {
  const cache = workloadCache(box, target);
  const exportTitle = "Reads it again now (Kubernetes, Container Insights or the monitoring tool) and saves every tab's numbers, with the queries sent";
  box.innerHTML = `<div class="wl-bar"><nav class="seg wl-views" role="tablist" aria-label="What to show">${WORKLOAD_VIEWS.map(([key, label]) =>
    `<button type="button" role="tab" class="${key === view ? "active" : ""}" aria-selected="${key === view}" data-wl-view="${key}">${label}</button>`).join("")}</nav>
    <span class="spacer"></span><button type="button" data-wl-export="md" title="${exportTitle}">Export Markdown</button>
    <button type="button" data-wl-export="pdf" title="${exportTitle}">Export PDF</button></div><div class="wl-view"></div>`;
  box.querySelector(".wl-bar").addEventListener("click", async (event) => {
    const pick = event.target.closest("[data-wl-view]");
    if (pick && pick.dataset.wlView !== view) {
      openWorkload(box, head, clusterId, target, pick.dataset.wlView);
      if (box.closest(".wl-page") && (state.subPage || {}).wl) {  // the page's view in its address: a reload or link reopens it
        state.subPage = { ...state.subPage, wlv: pick.dataset.wlView };
        navRecord(false);
      }
    }
    const exp = event.target.closest("[data-wl-export]");
    const tool = exp && monitorTool();  // the same monitoring tool its tabs read, or the export falls back to Container Insights
    if (exp) exportFrom(exp, "api/workload/export", { cluster: clusterId, namespace: target.namespace, kind: target.kind, workload: target.workload,
      format: exp.dataset.wlExport, ...incidentWindow(cache), ...(tool ? toolParams(tool) : {}) }, `workload.${exp.dataset.wlExport}`);
  });
  if (remember) stored.set("ahc.wlView", view === "detail" ? null : view);
  const inner = box.querySelector(".wl-view");
  head.innerHTML = `${esc(target.kind)} ${esc(target.namespace)}/${esc(target.workload)}`;
  const params = { namespace: target.namespace, kind: target.kind, workload: target.workload };
  if (view === "deps") loadDependencies(inner, { id: clusterId, ...params });
  else loadWorkloadView(inner, head, clusterId, target, view, cache);
}

// ---------------------------------------------------------------- pod details (Workloads)
// "Change it in Settings": where a setting decides what the page concludes (a colour, a verdict, a window, which items
// count), its name is a link that opens Settings on its pane, scrolled to it and highlighted. Several names (one
// pane) make one link that outlines them all: a verdict decided by three settings gets one "change", not three.
function settingLink(names, label = "") {
  const list = [].concat(names), title = list.map((n) => SETTING_LABELS[n] || n).join(", ");
  return `<button type="button" class="link setting-link" data-open-setting="${esc(list.join(" "))}" title="Open Settings at ${esc(title)}">${esc(label || list[0])}</button>`;
}
async function openSetting(names) {
  if (history.state && history.state.hash) history.replaceState({ ...history.state, leftTo: names }, "");  // Back outlines the link
  showView("settings");
  $("settings-back").innerHTML = backLinkHtml();
  const list = names.split(" "), name = list[0];
  const find = () => document.querySelector(`.set-row[data-name="${CSS.escape(name)}"]`);
  for (let i = 0; i < 50 && !find(); i++) await new Promise((r) => setTimeout(r, 100));  // Settings reads its file first
  const row = find();
  if (!row) return;
  showSettingsPane(PANE_OF[name.includes(".") ? name.split(".")[0] : "files"] || "general");
  row.scrollIntoView({ block: "center" });
  list.forEach((n) => spotlight(document.querySelector(`.set-row[data-name="${CSS.escape(n)}"]`)));
}
// The same for a whole pane ("Settings → Integrations").
const paneLink = (pane, label) => `<button type="button" class="link setting-link" data-open-pane="${esc(pane)}">${esc(label)}</button>`;
document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-open-setting]");
  if (link) { event.preventDefault(); openSetting(link.dataset.openSetting); }
  const pane = event.target.closest("[data-open-pane]");
  if (pane) { event.preventDefault(); showView("settings"); showSettingsPane(pane.dataset.openPane); }
});
// Triage cards whose result a setting decides.
const CARD_SETTINGS = { autoscale: "triage.capacity_near_max_percent", service_health: "triage.resolved_hours",
  public_access: "security.risky_ports", subnets: "network.subnet_warning_percent", appinsights: "appinsights.failed_min",
  ai_models: "vulnerabilities.model_retirement_warning_days" };

// What a check rests on (`rule` from the server): Kubernetes' own behaviour, a recommended practice, or the console's
// threshold, named with its setting so it can be changed; and the official page that explains it.
const RULE_BASIS = { kubernetes: "Kubernetes rule", practice: "Recommended practice", threshold: "Console's threshold" };
function ruleHtml(r) {
  if (!r) return "";
  const what = r.basis === "threshold" ? `${RULE_BASIS.threshold}: ${esc(r.value)} · ${settingLink(r.setting, "change")}` : RULE_BASIS[r.basis] || "";
  const doc = r.doc ? ` · <a href="${safeHref(r.doc)}" target="_blank" rel="noopener">docs</a>` : "";
  return `<div class="rule rule-${esc(r.basis)}">${what}${doc}</div>`;
}

// A pod's name opens what `kubectl describe pod` tells, under its row (`api/pod/detail`: the Kubernetes API, else
// Container Insights), and its real YAML.
function podButton(namespace, pod) {
  if (!namespace || !pod) return esc(pod || "");
  return `<button type="button" class="link" data-pod="${esc(JSON.stringify({ namespace, pod }))}" title="Open the pod: state, conditions, containers, events, YAML">${esc(pod)}</button>`;
}

function podDetailRow(button, clusterId, target) {
  const label = button.textContent;
  toggleLogsRow(button, `Pod ${esc(target.namespace)}/${esc(target.pod)}`, (box, head) => loadPodDetail(box, head, clusterId, target), [label, label]);
}

async function loadPodDetail(box, head, clusterId, target) {
  box.innerHTML = loading("Reading the pod, its events and its use…");
  const d = await api("api/pod/detail", { params: { cluster: clusterId, namespace: target.namespace, pod: target.pod } })
    .catch((error) => ({ available: false, reason: error.message }));
  if (!d.available) { box.innerHTML = noticeHtml(d.reason); return; }
  head.innerHTML = `Pod ${esc(target.namespace)}/${esc(target.pod)} <span class="muted">via ${esc(d.source)}${d.seen_at ? `, ${seen(d.seen_at)}` : ""}</span>`;
  // two tabs, so the YAML is one click away instead of at the bottom of everything
  const tabs = [["overview", "Overview"], ["yaml", "YAML"]];
  const show = (key) => {
    box.innerHTML = `<nav class="seg wl-views" role="tablist" aria-label="What to show">${tabs.map(([k, label]) =>
      `<button type="button" role="tab" class="${k === key ? "active" : ""}" aria-selected="${k === key}" data-pod-view="${k}">${label}</button>`).join("")}</nav>
      ${key === "yaml" ? (d.yaml ? yamlViewHtml(d.yaml, clusterId) : '<p class="muted">No YAML: the Kubernetes API couldn\'t be read, so this pod comes from Container Insights.</p>') : podDetailHtml(d, clusterId)}`;
    box.querySelector("[data-pod-view]").parentElement.addEventListener("click", (event) => {
      const pick = event.target.closest("[data-pod-view]");
      if (pick && pick.dataset.podView !== key) show(pick.dataset.podView);
    });
  };
  show("overview");
}

const CONTAINER_STATE = { running: "healthy", waiting: "warning", terminated: "unknown" };
function podDetailHtml(d, clusterId) {
  const s = d.summary;
  const where = [s.node && `node ${esc(s.node)}${s.pool ? ` <span class="muted">(${esc(s.pool)})</span>` : ""}`, s.zone && `zone ${esc(s.zone)}`,
    s.pod_ip && `IP ${esc(s.pod_ip)}`, s.qos && `QoS ${esc(s.qos)}`, s.started && `started ${seen(s.started)}`].filter(Boolean).join(" · ");
  const owner = s.owner && !s.owner.startsWith("Pod/") ? ` · owned by ${workloadButton(s.namespace, s.owner)}` : "";
  const gaps = d.missing.length ? noticeHtml(`The Kubernetes API couldn't be read (${d.why_not_api || "no reason given"}), so this comes from Container Insights: ${d.missing.join(", ")} aren't available from it.`) : "";
  const conditions = d.conditions.length ? `<h5>Conditions</h5>${table(["Condition", "Status", "Reason", "Since"], d.conditions.map((c) => [
    c.type, markup(c.status === "True" ? pillHtml("healthy", "True") : pillHtml("warning", c.status || "?")),
    markup(`${esc(c.reason || "–")}${c.message ? `<div class="muted ai-msg">${esc(c.message)}</div>` : ""}`), markup(c.at ? seen(c.at) : "–")]), "pod-conditions")}` : "";
  const exit = (e) => (e ? `${esc(e.reason || "?")}${e.code != null ? ` <span class="muted">(exit ${esc(e.code)})</span>` : ""}${e.at ? `<div class="muted">${seen(e.at)}</div>` : ""}` : "–");
  const probes = (c) => Object.entries(c.probes || {}).filter(([, p]) => p).map(([k, p]) => `${k}: ${esc(p.how)}${p.periodSeconds ? ` every ${p.periodSeconds}s` : ""}`).join("<br>") || '<span class="muted">none</span>';
  const res = (c) => (c.memory ? `CPU ${cpuText(c.cpu.request)} / ${cpuText(c.cpu.limit)}${c.cpu.used != null ? ` <span class="muted">use ${cpuText(c.cpu.used)}</span>` : ""}<br>
    Mem ${memText(c.memory.request)} / ${memText(c.memory.limit)}${c.memory.used != null ? ` <span class="muted">use ${memText(c.memory.used)}</span>` : ""}` : '<span class="muted">–</span>');
  const containers = `<h5>Containers</h5>${table(["Container", "State now", "Ready", "Restarts", "Last exit", "Request / limit", "Probes", ""], d.containers.map((c) => [
    markup(`<strong>${esc(c.name)}</strong>${c.role !== "app" ? ` <span class="muted">${esc(c.role)}</span>` : ""}${c.image ? `<div class="muted ai-msg">${esc(c.image)}</div>` : ""}`),
    markup(`${pillHtml(CONTAINER_STATE[c.state] || "unknown", c.state || "?")} ${esc(c.reason)}${c.detail ? `<div class="muted ai-msg">${esc(c.detail)}</div>` : ""}`),
    markup(c.ready == null ? "–" : c.ready ? "yes" : pillHtml("warning", "no")), markup(fmt(c.restarts || 0)), markup(exit(c.last_exit)), markup(res(c)), markup(d.missing.includes("probes") ? "–" : probes(c)),
    markup(`${podLogsButton(s.namespace, s.name, c.name)}${c.last_exit ? ` · <button type="button" class="link" data-logs="${esc(JSON.stringify({ namespace: s.namespace, pod: s.name, container: c.name, previous: "1" }))}" title="The logs of the instance that stopped last">previous</button>` : ""}`)]), "pod-containers")}`;
  const events = `<h5>Events</h5>${d.events.length ? table(["When", "Type", "Reason", "Count", "Message"], d.events.map((e) => [
    markup(e.at ? seen(e.at) : "–"), markup(e.type === "Warning" ? pillHtml("warning", "Warning") : esc(e.type || "")), e.reason || "", markup(fmt(e.count)), markup(`<span class="ai-msg">${esc(e.message)}</span>`)]), "pod-events")
    : '<p class="muted">No events about this pod: Kubernetes keeps them about an hour.</p>'}`;
  const sc = d.scheduling;
  const scheduling = sc ? `<h5>Scheduling and identity</h5><p>${[`service account ${esc(sc.service_account)}`,
    Object.keys(sc.node_selector).length ? `node selector ${esc(Object.entries(sc.node_selector).map(([k, v]) => `${k}=${v}`).join(", "))}` : "",
    sc.tolerations.length ? `tolerations ${esc(sc.tolerations.join("; "))}` : "", sc.affinity.length ? `affinity: ${esc(sc.affinity.join(", "))}` : "",
    sc.spread ? `${fmt(sc.spread)} topology spread rule(s)` : "", sc.priority_class ? `priority ${esc(sc.priority_class)}` : ""].filter(Boolean).join(" · ")}</p>` : "";
  const volumes = d.volumes.length ? `<h5>Volumes</h5><p>${d.volumes.map((v) => `${esc(v.name)} <span class="muted">${esc(v.kind)}${v.ref ? ` ${esc(v.ref)}` : ""}</span>`).join(" · ")}</p>
    <p class="muted">Names and types only: a Secret's content is never read; a ConfigMap's is in its workload's YAML tab, values hidden until you ask.</p>` : "";
  return `${gaps}<p><strong>${esc(s.phase || "?")}</strong>${s.reason ? ` · ${esc(s.reason)}` : ""}${s.deleting ? ` · ${pillHtml("warning", "terminating")}` : ""}${owner}
    ${s.message ? `<div class="muted ai-msg">${esc(s.message)}</div>` : ""}<div class="muted">${where}</div></p>
    ${conditions}${containers}${events}${scheduling}${volumes}`;
}

// The real object as `kubectl get -o yaml` shows it. Env (and ConfigMap) values come hidden; Show values reads it again
// with them (`api/kube/yaml`, values=1), for this view only. Find marks every match and jumps to the first.
const yamlHiddenNote = (y) => (y.kind === "ConfigMap" ? "Its values are hidden (‹hidden›): config sometimes holds passwords."
  : "Env values are hidden (‹hidden›); references to Secrets and ConfigMaps show their names.");
function yamlViewHtml(y, clusterId) {
  if (!y) return "";
  const target = esc(JSON.stringify({ cluster: clusterId, namespace: y.namespace, kind: y.kind, name: y.name }));
  const hidden = yamlHiddenNote(y);
  return `<div class="yaml-one" data-yaml="${target}">
    <div class="yaml-tools"><input type="search" data-yaml-find placeholder="Find in this YAML" aria-label="Find in this YAML"> <span class="muted" data-yaml-hits></span>
      ${y.hides ? ` · <label class="inline"><input type="checkbox" data-yaml-values> Show ${y.kind === "ConfigMap" ? "" : "env "}values</label>` : ""}
      · <button type="button" class="link" data-yaml-copy>Copy</button> · <code class="muted" title="The same with kubectl">${esc(y.command)}</code></div>
    <p class="muted yaml-note" data-hidden="${esc(hidden)}">${y.hides ? esc(hidden) : "As the API returned it, less managedFields."}</p>
    <pre class="yaml">${esc(y.yaml)}</pre></div>`;
}

function findInYaml(view) {
  const pre = view.querySelector("pre.yaml"), input = view.querySelector("[data-yaml-find]"), hits = view.querySelector("[data-yaml-hits]");
  if (!pre || !input) return;
  const text = pre.textContent, word = input.value.trim();
  if (!word) { pre.textContent = text; hits.textContent = ""; return; }
  const safe = word.replace(/[.*+?^$|()[\]{}\\]/g, "\\$&");
  const parts = text.split(new RegExp(`(${safe})`, "i"));
  pre.innerHTML = parts.map((part, i) => (i % 2 ? `<mark>${esc(part)}</mark>` : esc(part))).join("");
  const n = (parts.length - 1) / 2;
  hits.textContent = n ? `${fmt(n)} match${n === 1 ? "" : "es"}` : "no match";
  pre.querySelector("mark")?.scrollIntoView({ block: "nearest" });
}
document.addEventListener("input", (event) => { if (event.target.matches("[data-yaml-find]")) findInYaml(event.target.closest("[data-yaml]")); });

document.addEventListener("change", async (event) => {
  const box = event.target.closest("[data-yaml-values]");
  if (!box) return;
  const fold = box.closest("[data-yaml]"), pre = fold.querySelector("pre.yaml"), note = fold.querySelector(".yaml-note");
  if (pre.masked == null) pre.masked = pre.textContent;
  if (!box.checked) { pre.textContent = pre.masked; note.textContent = note.dataset.hidden; findInYaml(fold); return; }
  pre.textContent = "Reading it again with its values…";
  const y = await api("api/kube/yaml", { params: { ...JSON.parse(fold.dataset.yaml), values: "1" } }).catch((error) => ({ available: false, reason: error.message }));
  if (!box.checked) return;
  if (!y.available) { box.checked = false; pre.textContent = pre.masked; note.textContent = y.reason; return; }
  pre.textContent = y.yaml;
  findInYaml(fold);
  note.innerHTML = `${pillHtml("warning", "values shown")} Anyone who can see this screen sees them: mind screen sharing. Unticking hides them again.`;
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-yaml-copy]");
  if (button) copyText(button.closest("[data-yaml]").querySelector("pre.yaml").textContent, button);
});

// ---------------------------------------------------------------- what's wrong now (Workloads)
// One row per workload over every source (`problems`, built by the server), worst first; the per-source sections
// below stay as the evidence, closed. New Relic's OOM kills join it when they arrive (`mergeMonitorOom`).
const SOURCE_SHORT = { "Kubernetes API": "K8s", "Container Insights": "CI", "platform metrics": "metrics" };
const sourceBadges = (sources) => sources.map((s) => `<span class="src-badge" title="${esc(s)}">${esc(SOURCE_SHORT[s] || s)}</span>`).join(" ");
const SEVERITY_RANK = { HIGH: 0, MEDIUM: 1 };
const EVIDENCE_TYPES = new Set(["not_running", "oom", "restarts", "events", "near_limit"]);  // lines with pods or events behind them

function rolloutHtml(c) {
  if (!c) return '<span class="muted">–</span>';
  const images = (c.images || []).map((i) => `${i.container}: ${i.from} → ${i.to}`).join("\n");
  const tip = images || (c.at ? "A new ReplicaSet with the same images (an env, config or annotation change)" : "Moving to a new revision");
  return `<span title="${esc(tip)}">${c.at ? seen(c.at) : ""}${c.revision ? ` <span class="muted">rev ${fmt(c.revision)}</span>` : ""}${
    c.rolling ? ` ${pillHtml("soon", "rolling out")}` : ""}${(c.images || []).length
    ? `<div class="muted ai-msg">${esc(c.images.map((i) => i.to.split("/").pop()).join(", "))}</div>` : ""}</span>`;
}

function problemWorkloadHtml(g) {
  if (!g.workload) return g.namespace ? '<span class="muted">pods counted per namespace only</span>' : "<strong>Cluster and nodes</strong>";
  return g.workload.startsWith("Pod/") ? `${esc(g.workload)} <span class="muted">owner not known</span>` : workloadButton(g.namespace, g.workload);
}

// The workload page a line can open (Deployment, StatefulSet, DaemonSet), or null.
function pageOf(g) {
  const at = (g.workload || "").indexOf("/");
  const owner = at > 0 && g.namespace ? podWorkload(g.workload.slice(0, at), g.workload.slice(at + 1)) : null;
  return owner ? { namespace: g.namespace, kind: owner.kind, workload: owner.name } : null;
}

function problemsTable(groups) {
  return table(["Severity", "Namespace", "Workload", "Ready", "What's wrong", "Seen by", "Rolled out", "Pods"], groups.map((g) => [
    markup(pill(SEVERITY_STATUS[g.severity])),
    g.namespace,  // empty for the cluster's own row, so the namespace picker doesn't list it
    markup(problemWorkloadHtml(g)),
    markup(g.desired != null ? `<span data-v="${g.desired ? g.ready / g.desired : 1}">${fmt(g.ready || 0)}/${fmt(g.desired)}</span>` : '<span class="muted">–</span>'),
    markup(g.signals.map((s) => `<div class="signal sig-${s.severity === "HIGH" ? "critical" : "warning"}" title="${esc(`Seen by ${s.sources.join(", ")}${s.action ? `\n${s.action}` : ""}`)}">${
      esc(s.text)}${s.detail ? ` <span class="muted">· ${esc(s.detail)}</span>` : ""}${EVIDENCE_TYPES.has(s.type) && pageOf(g)
        ? ` <button type="button" class="link sig-more" data-evidence="${esc(JSON.stringify(pageOf(g)))}" title="Its page, on Pods & events">details ›</button>` : ""}${ruleHtml(s.rule)}</div>`).join("")),
    markup(sourceBadges(g.sources)),
    markup(rolloutHtml(g.changed)),
    markup(podListHtml(g))]), "aks-problems");
}
// A row's pods, each opening its details.
function podListHtml(g) {
  const refs = g.pods.map((pod) => ({ namespace: g.namespace, pod }));
  return refs.length ? `<details class="pod-list"><summary>${fmt(refs.length)} pod${refs.length === 1 ? "" : "s"}</summary>${
    refs.map((p) => `<div>${podButton(p.namespace, p.pod)} ${podLogsButton(p.namespace, p.pod)}</div>`).join("")}</details>` : '<span class="muted">–</span>';
}

function verdictHtml(v, timings, count) {
  const head = v.only_counts
    ? `${pill("unknown")} <strong>Only pod counts could be read, so workloads can't be checked</strong>${count
      ? ` <span class="muted">· pods not running in ${fmt(count)} namespace${count === 1 ? "" : "s"}, below</span>` : ""}`
    : count ? `${pill(v.critical ? "critical" : "warning")} <strong>${fmt(count)} ${count === 1 ? "workload has" : "workloads have"} problems</strong>${
      v.critical ? ` <span class="muted">(${fmt(v.critical)} critical)</span>` : ""}`
      : v.cluster.length ? `${pill("warning")} <strong>No workload has problems, but the cluster does</strong>`
        : '<span class="ok">✓ <strong>Nothing wrong with any workload right now</strong></span>';
  const more = [
    v.cluster.length ? `cluster: ${esc(v.cluster.join("; "))}` : "",
    v.leftover ? `${fmt(v.leftover)} Failed pod${v.leftover === 1 ? "" : "s"} over a day old, kept apart under <em>Pods &amp; events</em>` : "",
    v.rolled_out.length ? `rolled out in the last 24 h: ${esc(v.rolled_out.slice(0, 3).join(", "))}${v.rolled_out.length > 3
      ? ` <span class="more" title="${esc(v.rolled_out.join("\n"))}">and ${fmt(v.rolled_out.length - 3)} more</span>` : ""}` : "",
    v.rolling.length ? `rolling out now: ${esc(v.rolling.join(", "))}` : ""].filter(Boolean);
  const took = Object.entries(timings || {}).map(([name, s]) => `${esc(name)} ${s} s`).join(" · ");
  const missing = v.missing.map((m) => `<li><strong>${esc(m.source)}</strong> not read${m.reason ? `: ${esc(m.reason)}` : ""}</li>`).join("");
  return `<p class="verdict">${head}${more.length ? `<br>${more.join(" · ")}` : ""}</p>
    ${missing ? `<ul class="verdict-missing">${missing}</ul>` : ""}
    <p class="muted">From ${esc(v.read.join(", ") || "nothing")}${took ? ` · read in ${took}` : ""}</p>`;
}

// New Relic's kills that Container Insights didn't already list, added to their workload's row (or a new one).
function mergeMonitorOom(problems, rows, label, byWorkload = null) {
  const byKey = new Map(problems.groups.map((g) => [`${g.namespace}|${g.workload}`, g]));
  const kills = new Map();
  // Every kill the tool counted (`byWorkload`), not only the rows listed; the listed rows when a tool gives no counts.
  for (const r of byWorkload || rows) {
    const workload = r.workload || (r.pod ? `Pod/${r.pod}` : "");
    const key = `${r.namespace}|${workload}`;
    const k = kills.get(key) || { n: 0, pods: new Set(), namespace: r.namespace, workload };
    k.n += byWorkload ? r.kills : 1;
    for (const pod of byWorkload ? r.pods : [r.pod]) if (pod) k.pods.add(pod);
    kills.set(key, k);
  }
  const severity = (problems.severity || {}).oom || "HIGH";
  for (const [key, k] of kills) {
    let g = byKey.get(key);
    if (!g) {
      g = { namespace: k.namespace, workload: k.workload, signals: [], pods: [], sources: [], severity, ready: null, desired: null, changed: null };
      problems.groups.push(g);
      byKey.set(key, g);
    }
    g.signals.push({ type: "oom", severity, text: `${fmt(k.n)} OOM kill(s)`, sources: [label], detail: "", action: "" });
    g.pods = [...new Set([...g.pods, ...k.pods])].sort();
    if (!g.sources.includes(label)) g.sources.push(label);
    if (SEVERITY_RANK[severity] < SEVERITY_RANK[g.severity]) g.severity = severity;
  }
  problems.groups.sort((a, b) => (a.namespace || a.workload ? 1 : 0) - (b.namespace || b.workload ? 1 : 0)
    || SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || b.signals.length - a.signals.length);
  return kills.size;
}

// A tool's warning events in What's wrong now: one line per workload (a pod's own group when another source named it,
// else its Deployment from the pod's name), node events per cluster, like the server does for its own sources.
function mergeMonitorEvents(problems, rows, label, hours) {
  const byKey = new Map(problems.groups.map((g) => [`${g.namespace}|${g.workload}`, g]));
  const ofPod = (ns, pod) => problems.groups.find((g) => g.namespace === ns && g.pods.includes(pod))?.workload
    || (/^(.+)-[a-z0-9]{6,10}-[a-z0-9]{5}$/.test(pod) ? `Deployment/${pod.replace(/-[a-z0-9]{6,10}-[a-z0-9]{5}$/, "")}` : `Pod/${pod}`);
  const merged = new Map();
  for (const r of rows) {
    const kind = r.ObjectKind || "Pod";
    const [ns, workload, pod] = kind === "Node" ? ["", "", ""] : kind === "Pod" ? [r.Namespace, ofPod(r.Namespace, r.Object), r.Object]
      : [r.Namespace, `${kind}/${r.Object}`, ""];
    const m = merged.get(`${ns}|${workload}`) || { ns, workload, reasons: new Map(), pods: new Set() };
    m.reasons.set(r.Reason, (m.reasons.get(r.Reason) || 0) + (r.Count || 1));
    if (pod) m.pods.add(pod);
    merged.set(`${ns}|${workload}`, m);
  }
  const severity = (problems.severity || {}).events || "MEDIUM";
  for (const m of merged.values()) {
    let g = byKey.get(`${m.ns}|${m.workload}`);
    if (!g) {
      g = { namespace: m.ns, workload: m.workload, signals: [], pods: [], sources: [], severity, ready: null, desired: null, changed: null };
      problems.groups.push(g);
      byKey.set(`${m.ns}|${m.workload}`, g);
    }
    const text = `warning events, ${ciSpan(hours)}: ${[...m.reasons].sort((a, b) => b[1] - a[1]).map(([reason, n]) => `${reason} ×${fmt(n)}`).join(", ")}`;
    g.signals.push({ type: "events", severity, text, sources: [label], detail: "", action: "" });
    g.pods = [...new Set([...g.pods, ...m.pods])].sort();
    if (!g.sources.includes(label)) g.sources.push(label);
    if (SEVERITY_RANK[severity] < SEVERITY_RANK[g.severity]) g.severity = severity;
  }
  problems.groups.sort((a, b) => (a.namespace || a.workload ? 1 : 0) - (b.namespace || b.workload ? 1 : 0)
    || SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || b.signals.length - a.signals.length);
  return merged.size;
}

function renderProblems(body, problems, timings) {
  const box = body.querySelector("#aks-problems");
  if (!box) return;
  const count = problems.groups.filter((g) => g.namespace || g.workload).length;
  box.querySelector(".aks-verdict").innerHTML = verdictHtml(problems.verdict, timings, count);
  box.querySelector(".aks-problem-list").innerHTML = problems.groups.length
    ? aksPart("problems", "One row per workload", problems.groups.length, worstTone(problems.groups) === "critical" ? "critical" : true,
      problemsTable(problems.groups), "What's wrong now") : "";
}

// The monitoring tool's OOM kills for this cluster, less the ones Container Insights already listed (same container,
// killed within 3 minutes). `extra` is every kill the tool counted that isn't one of those, listed or not.
async function loadOomMonitor(node, kind, ciRows, keep = () => true) {
  const params = { id: node.id, ...(state.aksCiHours ? { ci_hours: state.aksCiHours } : {}), ...toolParams(kind) };
  const data = await api("api/explore/oom-kills-monitor", { params }).catch((error) => ({ available: false, reason: error.message }));
  const box = $("oom-monitor"), list = $("oom-list");
  if (!box) return;
  if (!data.available) { box.innerHTML = noticeHtml([data.reason, data.fix].filter(Boolean).join(" ")); return null; }
  const label = data.label || toolLabel(kind);
  const same = (a, b) => a.pod && a.pod === b.pod && a.container === b.container
    && Math.abs(new Date(a.killed_at) - new Date(b.killed_at)) < 180000;
  const fresh = data.rows.filter((r) => !ciRows.some((c) => same(r, c))), rows = fresh.filter(keep);
  const shared = data.rows.length - fresh.length, hidden = fresh.filter((r) => !keep(r));
  const total = data.total ?? data.rows.length, listed = shared + rows.length;
  const unlisted = total - data.rows.length;
  // One list: Container Insights' kills (marked when the tool saw them too) and the tool's own, newest first.
  const merged = [...ciRows.map((c) => ({ ...c, sources: [...(c.sources || ["Container Insights"]), ...(data.rows.some((r) => same(r, c)) ? [label] : [])] })),
    ...rows.map((r) => ({ ...r, sources: [label] }))].sort((a, b) => new Date(b.killed_at) - new Date(a.killed_at));
  if (list) list.innerHTML = merged.length ? oomByWorkloadHtml(merged, podLogsButton, "ci-oom", podButton, nodeLinkHtml) : noneHtml(hidden);
  const sent = `<details class="mon-query"><summary>Queries sent to ${esc(label)}</summary>${queryBlock({ label: data.label, queries: data.queries })}</details>`;
  box.innerHTML = `${(data.notes || []).map((n) => noticeHtml(n)).join("")}
    <p class="muted">${esc(label)}: ${listed ? `${fmt(listed)} OOM kill${listed === 1 ? "" : "s"} in ${esc(ciSpan(data.hours))}, in the list above${unlisted > 0
      ? ` (its newest ${fmt(data.rows.length)} of ${fmt(total)}; every one is counted in What's wrong now)` : ""}${(data.detailed ?? total) < data.rows.length
      ? ` · memory read for the newest ${fmt(data.detailed)} (the kernel's message says the cause for the rest)` : ""}` : noneText(data, hidden)}${hiddenText(hidden)}.</p>${sent}`;
  return { rows, extra: rows.length, hiddenNamespaces: namespacesOf(hidden), byWorkload: data.by_workload || null, label };
}

// The monitoring tool's warning events (any tool with the `warning events` capability), less those already listed.
async function loadEventsMonitor(node, kind, shownRows, keep = () => true, base = "Container Insights", key = "ev-events") {
  const params = { id: node.id, ...(state.aksCiHours ? { ci_hours: state.aksCiHours } : {}), ...toolParams(kind) };
  const data = await api("api/explore/warning-events-monitor", { params }).catch((error) => ({ available: false, reason: error.message }));
  const box = $("events-monitor"), list = $("events-list");
  if (!box) return null;
  if (!data.available) { box.innerHTML = noticeHtml([data.reason, data.fix].filter(Boolean).join(" ")); return null; }
  const label = data.label || toolLabel(kind);
  const shown = new Set(shownRows.map(eventKey)), toolKeys = new Set(data.rows.map(eventKey));
  const fresh = data.rows.filter((r) => !shown.has(eventKey(r))), rows = fresh.filter(keep);
  const shared = data.rows.length - fresh.length, hidden = fresh.filter((r) => !keep(r));
  const total = data.total ?? data.rows.length, listed = shared + rows.length;
  // One list: what was shown (marked when the tool saw it too) and the tool's own, most often first.
  const merged = [...shownRows.map((r) => ({ ...r, sources: [base, ...(toolKeys.has(eventKey(r)) ? [label] : [])] })),
    ...rows.map((r) => ({ ...r, sources: [label] }))].sort((a, b) => (b.Count || 0) - (a.Count || 0));
  if (list) list.innerHTML = merged.length ? warningEventsTable(merged, key) : noneHtml(hidden);
  const sent = `<details class="mon-query"><summary>Queries sent to ${esc(label)}</summary>${queryBlock({ label: data.label, queries: data.queries })}</details>`;
  box.innerHTML = `${(data.notes || []).map((n) => noticeHtml(n)).join("")}
    <p class="muted">${esc(label)}: ${listed ? `${fmt(listed)} reason and object pair${listed === 1 ? "" : "s"} in ${esc(ciSpan(data.hours))}, in the list above${total > data.rows.length
      ? ` (of the ${fmt(data.rows.length)} seen most often of ${fmt(total)})` : ""}` : noneText(data, hidden)}${hiddenText(hidden)}.</p>${sent}`;
  return { rows, extra: rows.length, hiddenNamespaces: namespacesOf(hidden), hours: data.hours, label };
}

// A tool's rows in the system namespaces the page hides: counted apart, so a count always matches its list.
const namespacesOf = (rows) => [...new Set(rows.map((r) => r.namespace ?? r.Namespace).filter(Boolean))];
const noneHtml = (hidden) => `<p class="muted">None${hidden.length ? " outside the system namespaces" : ""}.</p>`;
const noneText = (data, hidden) => (hidden.length ? "none outside the system namespaces" : data.found ? "none" : "no data for this cluster");
const hiddenText = (hidden) => (hidden.length ? ` · ${fmt(hidden.length)} more in system namespaces (${esc(namespacesOf(hidden).join(", "))}),
  hidden: Namespace › <em>All namespaces, including system</em> shows ${hidden.length === 1 ? "it" : "them"}` : "");

// One warning event per reason and object, whichever source: Container Insights, the Kubernetes API or a tool.
const eventKey = (r) => [r.Reason, r.Namespace, r.Object, r.ObjectKind || "Pod"].join("|");
// Rows marked with the source that read them, for the lists that merge sources ("Seen by").
const withSources = (rows, source) => rows.map((r) => ({ ...r, sources: r.sources || [source] }));
function warningEventsTable(rows, key) {
  const by = rows.some((r) => r.sources);
  return table(["Reason", "Namespace", "Object", "Count", "Last seen", "Message", ...(by ? ["Seen by"] : [])], rows.map((r) => [
    r.Reason, r.Namespace, markup((r.ObjectKind || "Pod") === "Pod" ? podButton(r.Namespace, r.Object)
      : `${r.ObjectKind === "Node" ? nodeLinkHtml(r.Object) : esc(r.Object)} <span class="muted">${esc(r.ObjectKind)}</span>`),
    markup(fmt(r.Count)), markup(r.Last ? invTime(r.Last) : "–"), (r.Message || "").slice(0, 160), ...(by ? [markup(sourceBadges(r.sources || []))] : [])]), key);
}

// A section's count once a later read adds to it: the number, its warning pill, and open unless the user closed it.
function setPartCount(body, key, n) {
  const part = body.querySelector(`details[data-part="${key}"]`);
  if (!part) return;
  const summary = part.querySelector(":scope > summary");
  part.dataset.count = n;
  part.dataset.problem = n ? 1 : 0;
  part.classList.toggle("empty", !n);
  summary.querySelector(":scope > .muted").textContent = n ? fmt(n) : "none";
  if (n && !summary.querySelector(":scope > .pill")) summary.querySelector(":scope > .muted").insertAdjacentHTML("afterend", ` ${pill("warning")}`);
  if (n && stored.json("ahc.aksParts", {})[key] === undefined) part.open = true;
}

// One row per OOM kill: whose it was, where it ran, and whether its own limit or the node ran out (`oom_rows`).
const OOM_CAUSE = { container: ["warning", "Hit its own limit"], node: ["critical", "Node out of memory"], unknown: ["unknown", "Can't tell"] };
function oomCauseHtml(r) {
  const [tone, label] = OOM_CAUSE[r.cause] || OOM_CAUSE.unknown;
  return `${pillHtml(tone, label, { title: r.why })}${r.sure || r.cause === "unknown" ? ""
    : ` <span class="muted">probable · ${settingLink(r.cause === "node" ? "aks.oom_node_full_percent" : "aks.oom_near_limit_percent", "threshold")}</span>`}
    <div class="muted">${esc(r.why)}</div>${r.kernel ? `<details><summary>Kernel's message</summary><code class="ai-msg">${esc(r.kernel)}</code></details>` : ""}`;
}
function oomMemoryHtml(r) {
  const used = r.memory_mib != null ? `${fmt(r.memory_mib)} MiB` : "–";
  const limit = r.no_limit ? "no limit" : r.limit_mib != null ? `of ${fmt(r.limit_mib)} MiB` : "";
  return `${used} ${esc(limit)}${r.node_pct != null ? `<div class="muted">node ${r.node_pct}%</div>` : ""}`;
}
// OOM kills on Workloads: one line per workload (how many, the last, on how many nodes), its kills folded under it.
function oomByWorkloadHtml(rows, ...tableArgs) {
  const groups = new Map();
  for (const r of rows) {  // newest first, so the workload killed last leads
    const key = `${r.namespace}|${r.workload || r.pod || ""}`;
    groups.set(key, [...(groups.get(key) || []), r]);
  }
  return [...groups.values()].map((kills) => {
    const r = kills[0], at = (r.workload || "").indexOf("/");
    const name = at > 0 ? r.workload.slice(at + 1) : r.pod || "a process in a container";
    const nodes = new Set(kills.map((k) => k.node).filter(Boolean)).size;
    return `<details class="oom-group"><summary><strong>${at > 0 ? workloadButton(r.namespace, r.workload, name) : esc(name)}</strong>
      ${at > 0 ? `<span class="muted">${esc(r.workload.slice(0, at))}</span>` : ""}
      <span class="muted">${esc(r.namespace)}</span> · <span class="txt-warning">${fmt(kills.length)} OOM kill${kills.length === 1 ? "" : "s"}</span>,
      last ${invTime(r.killed_at)}${nodes > 1 ? ` · on ${fmt(nodes)} nodes` : ""}</summary>${oomTable(kills, ...tableArgs)}</details>`;
  }).join("");
}
function oomTable(rows, logs = podLogsButton, key = "ci-oom", name = (ns, pod) => esc(pod), nodeName = esc) {
  const by = rows.some((r) => r.sources);
  return table(["Killed", "Namespace", "Pod", "Container", "Node", "Cause", "Memory", ...(by ? ["Seen by"] : []), ""], rows.map((r) => [
    markup(invTime(r.killed_at)), r.namespace, markup(r.pod ? `${name(r.namespace, r.pod)}${r.owner ? `<div class="muted">${esc(r.owner)}</div>` : ""}`
      : '<span class="muted" title="Usually a child process, not the container\'s main one, so the container kept running">No container restarted on this node within 3 minutes</span>'),
    r.container, markup(nodeName(r.node || "")), markup(oomCauseHtml(r)), markup(oomMemoryHtml(r)),
    ...(by ? [markup(sourceBadges(r.sources || []))] : []), markup(r.pod ? logs(r.namespace, r.pod, r.container, r.killed_at) : "")]), key);
}

// The lists a Kubernetes read couldn't get, and what that leaves out, so a gap never reads as "healthy".

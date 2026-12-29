"use strict";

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
// A request and a limit in words: what's reserved for the container, and the most it may use.
const reservedText = (request, limit, text) => `${request ? `${text(request)} reserved` : "nothing reserved"}, ${limit ? `${text(limit)} at most` : "no limit"}`;

function podUseCell(p, what) {
  const use = (p.use || {})[what], text = what === "cpu" ? cpuText : memText;
  if (!use) return markup('<span class="muted" title="No reading for it now">–</span>');
  const shares = [use.request && `${pctOf(use.used, use.request)}% of request`, use.limit && `${pctOf(use.used, use.limit)}% of limit`].filter(Boolean);
  return markup(`<span data-v="${use.used}" title="${esc(reservedText(use.request, use.limit, text))}">${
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
// How far down `el`'s scroller the bars pinned over it reach: Panes' header and tabs, a tab's toolbar, its own table's header.
const PINNED_BARS = ".pane-head, .view-head, .settings-head, .tabs, .tab-tools, .card-chips";
function coveredAbove(el) {
  const scroller = scrollerOf(el), page = scroller === (document.scrollingElement || document.documentElement);
  const top = page ? 0 : scroller.getBoundingClientRect().top + (parseFloat(getComputedStyle(scroller).paddingTop) || 0);
  const table = el.closest("tbody") && el.closest("table"), head = table && table.querySelector("thead th");
  const pinned = [...scroller.querySelectorAll(PINNED_BARS), ...(head ? [head] : [])]
    .filter((h) => !h.contains(el) && !el.contains(h) && h.offsetParent !== null && getComputedStyle(h).position === "sticky");
  return { scroller, covered: Math.max(top, ...pinned.map((h) => top + (parseFloat(getComputedStyle(h).top) || 0) + h.offsetHeight)) };
}
// `el` at the top of its scroller, just below those bars.
function scrollUnderPinned(el, gap = 8, behavior = "smooth") {
  const { scroller, covered } = coveredAbove(el);
  scroller.scrollBy({ top: el.getBoundingClientRect().top - covered - gap, behavior });
}
function startsAbovePinned(el) {
  return !!el && el.offsetParent !== null && el.getBoundingClientRect().top < coveredAbove(el).covered;
}
// `el` in view with the least movement: its top when it's behind the bars or taller than the room below them.
// `from`: what must stay in view above it, such as the tile that opened it.
function showUnderPinned(el, gap = 8, from = el) {
  const { scroller, covered } = coveredAbove(el), box = el.getBoundingClientRect();
  const bottom = Math.min(window.innerHeight, scroller === (document.scrollingElement || document.documentElement) ? Infinity : scroller.getBoundingClientRect().bottom);
  const above = from.getBoundingClientRect().top - covered - gap, below = box.bottom + gap - bottom;
  if (above < 0) scroller.scrollBy({ top: above }); else if (below > 0) scroller.scrollBy({ top: Math.min(above, below) });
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
  const opened = `${node.id}|${wlKey(target)}`;
  if (state.wlLast !== opened && !state.rememberViews) stored.set("ahc.wlView", null);  // another workload starts on Overview
  state.wlLast = opened;
  if (!view && page.spotPods.length) view = "pods";  // shown where they're listed, without changing the view you keep
  openWorkload(page.querySelector(".wl-page-body"), page.querySelector(".wl-page-head"), node.id, target, view, !view);
  body.wlBack.scroller.scrollTop = 0;
  state.subPage = { wl: wlKey(target), ...(view ? { wlv: view } : {}) };
  state.subTitle = workloadTitle(target);
  navRecord(!restoring);
}
// On a workload's page opened from a row naming pods: those pods first in its list, marked, so the page still opens at
// its top (once, the first view drawn).
function spotPods(box) {
  const page = box.closest(".wl-page"), names = new Set((page && page.spotPods) || []);
  if (!names.size) return;
  page.spotPods = [];
  const buttons = [...box.querySelectorAll("tbody [data-pod]")].filter((b) => names.has(JSON.parse(b.dataset.pod).pod));
  buttons.reverse().forEach((b) => {
    const row = b.closest("tr");
    row.parentElement.prepend(row);
    b.insertAdjacentHTML("beforebegin", `${FOLLOWED_HTML} `);
    row.classList.add("came-from");
    spotlight(row);
  });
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
  if (view === "incident") { loadIncident(box, clusterId, params, d); return; }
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

// "Go to workload": a click lists the picked namespace's workloads; typing finds any in the cluster (a name match first,
// then that namespace's). The one picked opens its page. `complete`: `list` holds the whole cluster's.
function wireGoTo(body, node, list, tool, complete = false) {
  const input = $("aks-go"), menu = $("aks-go-list");
  if (!input) return;
  let found = [], at = 0;
  const known = new Set(list.map((w) => `${w.namespace}/${w.kind}/${w.name}`));
  const add = (w) => { const key = `${w.namespace}/${w.kind}/${w.name}`; if (w.name && !known.has(key)) { known.add(key); list.push(w); } };
  const asked = new Set(), reading = new Set();
  const readNamespace = async (ns) => {  // no cluster-wide list: that namespace's own (API, Container Insights, the tool)
    if (!ns || asked.has(ns) || (complete && list.some((w) => w.namespace === ns))) return;
    asked.add(ns);
    reading.add(ns);
    const data = await api("api/explore/workload-names", { params: { id: node.id, namespace: ns, ...(tool ? toolParams(tool) : {}) } }).catch(() => ({}));
    reading.delete(ns);
    (data.workloads || []).forEach((w) => add({ ...w, namespace: ns }));
    if (document.activeElement === input) show();
  };
  const nsPick = $("aks-ns");
  const pickedNs = () => ((nsPick || {}).value || "").replace(ALL_WITH_SYSTEM, "");
  const forNamespace = () => { input.placeholder = pickedNs() ? "Pick or type a workload…" : "Type a workload's name…"; readNamespace(pickedNs()); };
  if (nsPick) nsPick.addEventListener("change", forNamespace);
  const hide = () => { menu.hidden = true; input.setAttribute("aria-expanded", "false"); };
  const mark = () => menu.querySelectorAll("[data-go]").forEach((b, i) => { b.classList.toggle("on", i === at); if (i === at) b.scrollIntoView({ block: "nearest" }); });
  const show = () => {
    const q = input.value.trim().toLowerCase(), ns = pickedNs();
    const rank = (w) => (w.name.toLowerCase() === q ? 0 : w.name.toLowerCase().startsWith(q) ? 2 : 4) - (w.namespace === ns ? 1 : 0);
    const byName = (a, b) => a.name.localeCompare(b.name) || a.namespace.localeCompare(b.namespace);
    found = q ? list.filter((w) => `${w.namespace}/${w.name}`.toLowerCase().includes(q)).sort((a, b) => rank(a) - rank(b) || byName(a, b)).slice(0, 15)
      : list.filter((w) => ns && w.namespace === ns).sort(byName);
    const typed = /^([a-z0-9][-a-z0-9]*)\/([a-z0-9][-a-z0-9.]*)$/.exec(q);
    if (typed && !found.some((w) => w.namespace === typed[1] && w.name === typed[2])) {
      found.push(...DEP_KINDS.map((kind) => ({ namespace: typed[1], name: typed[2], kind, typed: true })));
    }
    at = q ? 0 : -1;  // Enter opens the best match typed, never one you haven't moved to
    const none = reading.has(ns) ? "Reading its workloads…" : q ? `No workload matches${list.length ? "" : ": none could be listed, so type namespace/name"}.`
      : ns ? "No workloads found in this namespace." : "Pick a namespace to list its workloads, or type part of a name.";
    menu.innerHTML = found.length ? found.map((w, i) => `<button type="button" role="option" data-go="${i}">${w.typed ? "Open as " : ""}<strong>${esc(w.typed ? w.kind : w.name)}</strong>
      <span class="muted">${esc(w.namespace)}${w.typed ? `/${esc(w.name)}` : ` · ${esc(w.kind)}`}</span></button>`).join("")
      : `<span class="muted">${none}</span>`;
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
  input.addEventListener("focus", show);
  input.addEventListener("click", show);  // open again after Esc, still focused
  input.addEventListener("blur", hide);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { hide(); return; }
    if (menu.hidden || !found.length) { if (event.key === "ArrowDown") show(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      at = event.key === "ArrowDown" ? (at + 1) % found.length : (Math.max(at, 0) + found.length - 1) % found.length;
      mark();
    } else if (event.key === "Enter") { event.preventDefault(); if (found[at]) go(found[at]); }
  });
  menu.addEventListener("mousedown", (event) => event.preventDefault());  // keeps the input focused until the click lands
  menu.addEventListener("click", (event) => { const b = event.target.closest("[data-go]"); if (b) go(found[Number(b.dataset.go)]); });
  forNamespace();
}

// One workload's Details and Dependencies in one panel (Go to workload, or a workload's name on any line):
// Details first, Dependencies read when picked.
const DEP_KINDS = ["Deployment", "StatefulSet", "DaemonSet"];
// A workload's panel: what it is and what the checks say, its pods, its memory over time, its YAML with what changed
// between revisions, and its dependencies, with what happened to its pods over a few hours. Another workload opens on Overview (page.remember_views keeps the tab).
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
      format: exp.dataset.wlExport, ...incidentWindow(state.incident), ...(tool ? toolParams(tool) : {}) }, `workload.${exp.dataset.wlExport}`);
  });
  if (remember) stored.set("ahc.wlView", view === "detail" ? null : view);
  const inner = box.querySelector(".wl-view");
  head.innerHTML = `${esc(target.kind)} ${esc(target.namespace)}/${esc(target.workload)}`;
  const params = { namespace: target.namespace, kind: target.kind, workload: target.workload };
  if (view === "deps") loadDependencies(inner, { id: clusterId, ...params });
  else loadWorkloadView(inner, head, clusterId, target, view, cache);
}

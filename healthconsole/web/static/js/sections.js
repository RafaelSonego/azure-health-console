"use strict";

// ---------------------------------------------------------------- sections
// One look for every page: a heading and what follows it (up to the next heading of its level), or a `.layer`, becomes
// a box with a header bar (title, its source, ⓘ for the long explanation, its own controls) and a body. A watcher runs
// it on whatever any page renders, so pages don't build it themselves. A critical or warning row colours its side.
const SECTION_SKIP = ".section, .card, .inv-step, .settings-section, .logs-panel, .how-it-works, .persona-first, .start-hint, "
  + ".explore-head, .res-title, .vnet-head, .view-head, .gs-explain, .signin, .signin-panel, .search-results, .tab-tools, summary, header, td";

function sectionTitle(head) {
  const own = [...head.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ");
  return own.replace(/\([^)]*\)/g, "").replace(/\s+/g, " ").trim().slice(0, 40);
}

function buildSection(box, head, nodes) {
  box.classList.remove("layer");
  box.classList.add("section");
  const header = document.createElement("header");
  header.className = "section-head";
  const body = document.createElement("div");
  body.className = "section-body";
  if (head) {
    if (head.classList.contains("hidden")) { head.classList.remove("hidden"); box.classList.add("hidden"); }
    const last = [...head.childNodes].reverse().find((n) => n.nodeType === 3 && n.textContent.trim());
    const source = last && /^(.*)\(([^()]+)\)\s*$/.exec(last.textContent);
    if (source) {
      last.textContent = `${source[1].trimEnd()} `;
      head.insertAdjacentHTML("beforeend", `<span class="section-source">${esc(source[2])}</span>`);
    }
    for (const muted of head.querySelectorAll(":scope > span.muted")) {
      const m = /^\((.+)\)$/.exec(muted.textContent.trim());
      if (m && !muted.id && !muted.children.length) { muted.className = "section-source"; muted.textContent = m[1]; }
    }
    header.append(head);
    if (head.hasAttribute("data-fold")) {
      box.classList.add("foldable", "folded");
      header.title = "Show or hide this section";  // the heading is the control: the header also holds buttons and links
      head.tabIndex = 0;
      head.setAttribute("role", "button");
      head.setAttribute("aria-expanded", "false");
      if (head.getAttribute("data-fold-key")) box.dataset.foldKey = `${head.getAttribute("data-fold-key")}|${sectionTitle(head)}`;
    }
    if (!box.dataset.jump && !nodes.some((n) => n.nodeType === 1 && (n.matches("[data-jump]") || n.querySelector("[data-jump]")))) {
      const title = sectionTitle(head);
      if (title) box.dataset.jump = title;
    }
  }
  const tools = document.createElement("div");
  tools.className = "section-tools";
  header.append(tools);
  box.prepend(header);
  for (const n of nodes) body.append(n);
  const first = [...body.children][0];
  if (first && first.matches("p.muted") && first.textContent.trim().length > 100 && !first.id) {
    first.classList.add("section-info", "hidden");
    tools.insertAdjacentHTML("beforeend", '<button type="button" class="section-info-btn" data-section-info title="What this section shows" aria-expanded="false">ⓘ</button>');
  }
  for (const t of body.querySelectorAll(":scope > [data-section-tools]")) tools.prepend(t);
  box.append(body);
  sectionTone(box);
  if (head && head.getAttribute("data-fold") === "open") setFolded(box, keptFolds().includes(box.dataset.foldKey) && !sectionToned(box));
}

// data-fold="open" starts open; with data-fold-key, a section folded by hand stays folded on the next page of that
// kind (Settings → remember views), unless it shows red or yellow.
const keptFolds = () => stored.json("ahc.folds", []);
const sectionToned = (box) => box.classList.contains("tone-critical") || box.classList.contains("tone-warning");

function setFolded(box, folded, header = [...box.children].find((el) => el.classList.contains("section-head"))) {
  box.classList.toggle("folded", folded);
  const toggle = header && header.querySelector(":scope > [data-fold]");
  if (toggle) toggle.setAttribute("aria-expanded", String(!folded));
}

// A jump stop that is folded away opens, for this visit only.
function openForJump(el) {
  if (el.tagName === "DETAILS" && !el.open) { el.dataset.auto = "1"; el.open = true; }
  if (el.matches(".section.folded")) setFolded(el, false);
}

function keepFold(box) {
  const key = box.dataset.foldKey;
  if (!key) return;
  const others = keptFolds().filter((k) => k !== key);
  stored.set("ahc.folds", box.classList.contains("folded") ? [...others, key] : others);
}

function sectionTone(box) {
  const body = box.querySelector(":scope > .section-body");
  if (!body) return;
  const has = (tone) => body.querySelector(`tbody .pill.${tone}, summary .pill.${tone}, .card.${tone}`);
  box.classList.toggle("tone-critical", !!has("critical"));
  box.classList.toggle("tone-warning", !has("critical") && !!has("warning"));
}

function sectionize(root) {
  if (!root || root.closest(SECTION_SKIP)) return;
  for (const layer of root.querySelectorAll(":scope > section.layer")) {
    const head = layer.querySelector(":scope > h3, :scope > h4");
    buildSection(layer, head, [...layer.childNodes].filter((n) => n !== head));
  }
  const tag = [...root.children].find((el) => el.tagName === "H3" || el.tagName === "H4")?.tagName;
  if (tag) {
    let head = null, nodes = [];
    const flush = () => {
      if (head && nodes.some((n) => n.nodeType === 1)) {
        const box = document.createElement("section");
        head.before(box);
        buildSection(box, head, nodes);
      }
      head = null; nodes = [];
    };
    for (const node of [...root.childNodes]) {
      if (node.nodeType === 1 && node.tagName === tag) { flush(); head = node; continue; }
      if (node.nodeType === 1 && node.matches(".tab-tools, .section, .subtabs, .view-head")) { flush(); continue; }
      if (head) nodes.push(node);
    }
    flush();
  }
  jumpBar(root);
}

// Four or more sections (or folds with a jump stop) and no toolbar of its own: a jump bar above them, kept current.
function jumpBar(root) {
  if (!root.matches("#tab-body, .view, .view > div")) return;
  let tools = root.querySelector(":scope > .tab-tools");
  if (!tools) {
    if (root.querySelectorAll(":scope > .section[data-jump]").length < 4) return;
    tools = document.createElement("div");
    tools.className = "tab-tools";
    tools.dataset.auto = "1";
    tools.innerHTML = '<nav class="jump-bar" aria-label="Sections"></nav>';
    root.querySelector(":scope > .section").before(tools);
  }
  renderTabTools(root);
}

function sectionizeTree(scope) {
  if (!scope || scope.nodeType !== 1 || scope.closest(SECTION_SKIP)) return;
  const parents = new Set();
  if (scope.querySelector(":scope > section.layer, :scope > h3, :scope > h4")) parents.add(scope);
  for (const h of scope.querySelectorAll("h3, h4, section.layer")) parents.add(h.parentElement);
  for (const p of parents) if (p && !p.closest(SECTION_SKIP)) sectionize(p);
}

new MutationObserver((records) => {
  for (const target of new Set(records.map((r) => r.target))) sectionizeTree(target);
}).observe(document.body, { childList: true, subtree: true });

// A foldable section's header opens and closes it, except where a control inside it was pressed.
function toggleSectionFold(event) {
  const header = event.target.closest(".section.foldable > .section-head");
  if (!header || event.target.closest("button, a, input, select, label")) return false;
  setFolded(header.parentElement, !header.parentElement.classList.contains("folded"), header);
  keepFold(header.parentElement);
  return true;
}
document.addEventListener("keydown", (event) => {
  if ((event.key === "Enter" || event.key === " ") && event.target.matches?.(".section.foldable > .section-head > [data-fold]")
    && toggleSectionFold(event)) event.preventDefault();
});

document.addEventListener("click", (event) => {
  if (toggleSectionFold(event)) return;
  const info = event.target.closest("[data-section-info]");
  if (info) {
    const text = info.closest(".section").querySelector(":scope > .section-body > .section-info");
    const open = text.classList.toggle("hidden") === false;
    info.setAttribute("aria-expanded", String(open));
    info.classList.toggle("active", open);
    return;
  }
  // A view, sub-tab or fold may have shown or hidden sections: the automatic jump bars follow.
  setTimeout(() => document.querySelectorAll(".tab-tools[data-auto]").forEach((t) => renderTabTools(t.parentElement)), 0);
});

const CI_LOOK_BACK = [["", "default"], ["1", "1 hour"], ["6", "6 hours"], ["24", "24 hours"], ["72", "3 days"],
  ["168", "7 days"], ["336", "14 days"], ["720", "30 days"]];
const ciSpan = (hours) => (hours >= 24 && hours % 24 === 0 ? `last ${hours / 24 === 1 ? "24 h" : `${hours / 24} days`}` : `last ${hours === 1 ? "hour" : `${hours} h`}`);

// Every workload in scope, problems or not: its name opens Details (describe, pods, events, YAML) and Dependencies;
// its HPA and last rollout as columns. One colour a row, What's wrong now's own; those come first, worst on top.
function wrongNowHtml(g) {
  if (!g) return '<span class="ok">✓</span>';
  const signals = [...g.signals].sort((a, b) => (SEVERITY_RANK[a.severity] ?? 2) - (SEVERITY_RANK[b.severity] ?? 2)), more = signals.length - 1;
  return `<span title="${esc(signals.map((s) => s.text).join("\n"))}">${pill(SEVERITY_STATUS[g.severity] || "info")} ${esc(signals.length ? signals[0].text : "")}${
    more > 0 ? ` <span class="muted">+${fmt(more)} more</span>` : ""}</span>`;
}
function allWorkloadsTable(k, groups = []) {
  const wrong = new Map(groups.map((g) => [`${g.namespace}|${g.workload}`, g])), of = (w) => wrong.get(`${w.namespace}|${w.workload}`);
  const rank = (w) => (of(w) ? SEVERITY_RANK[of(w).severity] ?? 2 : 3);
  const hpas = new Map((k.hpas || []).map((h) => [`${h.namespace}|${h.workload}`, h]));
  const rolled = new Map((k.rollouts || []).map((r) => [`${r.namespace}|${r.workload}`, r]));
  return table(["Namespace", "Kind", "Workload", "Ready", "HPA (min–max)", "HPA now", "Rolled out", "What's wrong now", "Setup advice"], [...(k.workload_rows || [])].sort((a, b) => rank(a) - rank(b)).map((w) => {
    const h = hpas.get(`${w.namespace}|${w.workload}`), short = w.desired != null && (w.ready || 0) < w.desired;
    return [w.namespace, w.kind || w.workload.split("/")[0], markup(workloadButton(w.namespace, w.workload, w.workload.split("/").slice(1).join("/"))),
      markup(w.desired == null ? '<span class="muted">–</span>' : `<span data-v="${w.desired ? (w.ready || 0) / w.desired : 1}"${short ? ' class="worse"' : ""}>${fmt(w.ready || 0)}/${fmt(w.desired)}</span>`),
      markup(h ? `${fmt(h.min)}–${fmt(h.max)}` : '<span class="muted">none</span>'),
      markup(h ? `${fmt(h.current)}${atMaxPill(h, {})}${h.at_max ? `<div class="muted">${atMaxText(h)}</div>` : ""}<div class="muted">${esc(h.targets)}</div>` : '<span class="muted">–</span>'),
      markup(rolloutHtml(rolled.get(`${w.namespace}|${w.workload}`))),
      markup(wrongNowHtml(of(w))), markup(`<span class="muted" data-v="${w.setup || 0}">${w.setup ? fmt(w.setup) : "–"}</span>`)];
  }), "k-workloads");
}

// "a day", "2 days" or "36 h": the left-over age (Settings → AKS).
const hoursText = (h) => (h === 24 ? "a day" : h % 24 === 0 ? `${h / 24} days` : `${h} h`);

// The kinds All workloads lists, the portal's tabs as one picker: [value, label, which list].
const K_KINDS = [["", "All kinds", "workloads"], ["Deployment", "Deployments", "workloads"], ["StatefulSet", "Stateful sets", "workloads"],
  ["DaemonSet", "Daemon sets", "workloads"], ["CronJob", "Cron jobs", "workloads"], ["Job", "Jobs", "jobs"], ["Pod", "Pods", "pods"]];

function podStatusHtml(p, hours) {
  const why = p.reason ? ` <span class="muted">${esc(p.reason)}</span>` : "";
  if (p.phase === "Failed" && p.leftover) {
    return `${pillHtml("info", "Failed", { rank: 3.6, title: `Failed over ${hoursText(hours)} ago: left over, its workload has usually replaced it` })}${why} <span class="muted">· left over</span>`;
  }
  if (p.phase === "Running") return p.ready < p.containers ? `${pillHtml("warning", "Running, not ready")}${why}` : pillHtml("healthy", "Running");
  if (p.phase === "Succeeded") return pillHtml("healthy", "Completed", { rank: 3.5 });
  return `${pillHtml(p.phase === "Unknown" ? "unknown" : "warning", p.phase, { rank: 1 })}${why}`;  // a lost pod, not an unread one
}

function podsTable(k, hours) {
  const rows = k.pod_rows || [];
  if (!rows.length) return '<p class="muted">No pods in the namespaces shown.</p>';
  return table(["Namespace", "Pod", "Status", "Ready", "CPU now", "Memory now", "Restarts", "Since", "Node", "Workload"], rows.map((p) => [
    p.namespace, markup(podButton(p.namespace, p.pod)), markup(podStatusHtml(p, hours)),
    markup(`<span data-v="${p.containers ? p.ready / p.containers : 1}">${fmt(p.ready)}/${fmt(p.containers)}</span>`), podUseCell(p, "cpu"), podUseCell(p, "memory"),
    markup(fmt(p.restarts)), markup(seen(p.since)), markup(nodeLinkHtml(p.node) || '<span class="muted">not placed</span>'),
    markup(p.workload ? workloadButton(p.namespace, p.workload) : esc(p.owner) || '<span class="muted">none</span>')]), "k-pods-use");
}

const JOB_STATE = { Failed: "warning", Running: "info", Pending: "unknown", Complete: "healthy" };
function jobsTable(k) {
  const rows = k.job_rows || [];
  if (!rows.length) return '<p class="muted">No Jobs in the namespaces shown. A Job runs once to completion; Cron jobs start them on a schedule.</p>';
  const took = (j) => (j.finished && j.started ? duration((new Date(j.finished) - new Date(j.started)) / 1000) : j.state === "Running" ? "still running" : "–");
  return table(["Namespace", "Job", "Started by", "Status", "Pods succeeded", "Pods failed", "Started", "Took"], rows.map((j) => [
    j.namespace, j.job, markup(j.cronjob ? `<span class="muted">cron job</span> ${esc(j.cronjob)}` : '<span class="muted">by hand or a tool</span>'),
    markup(pillHtml(JOB_STATE[j.state], j.state)), markup(fmt(j.succeeded)), markup(j.failed ? `<span class="worse">${fmt(j.failed)}</span>` : "0"), markup(seen(j.started)), markup(took(j))]), "k-jobs");
}

function wireKindPick(body) {
  const pick = body.querySelector("[data-k-kinds]");
  if (!pick) return;
  const show = (kind) => {
    const [, , view] = K_KINDS.find(([v]) => v === kind) || K_KINDS[0];
    pick.querySelectorAll("button").forEach((b) => { b.classList.toggle("active", b.dataset.kKind === kind); b.setAttribute("aria-pressed", String(b.dataset.kKind === kind)); });
    body.querySelectorAll("[data-k-view]").forEach((d) => d.classList.toggle("hidden", d.dataset.kView !== view));
    const list = body.querySelector('[data-k-view="workloads"] table[data-list]');
    if (list) { list.dataset.filterKind = view === "workloads" ? kind : ""; list.dataset.shown = LIST_PAGE; pageList(list); }
    stored.set("ahc.aksKind", kind || null);
  };
  pick.addEventListener("click", (event) => { const b = event.target.closest("[data-k-kind]"); if (b) show(b.dataset.kKind); });
  const saved = stored.choice("ahc.aksKind", K_KINDS.map(([v]) => v), "");
  show(pick.querySelector(`[data-k-kind="${saved}"]`)?.disabled ? "" : saved);  // a kind this cluster lacks opens All kinds
}

// Pods not running now, and apart (folded) the Failed ones past the left-over age: their workload has usually replaced them.
function notRunningHtml(rows, leftover, render, hours = 24) {
  const old = new Set((leftover || []).map((r) => `${r.namespace}/${r.pod}`));
  const live = rows.filter((r) => !old.has(`${r.namespace}/${r.pod}`)), kept = rows.filter((r) => old.has(`${r.namespace}/${r.pod}`));
  return `${live.length ? render(live, "k-not-running") : '<p class="ok">✓ None right now.</p>'}${kept.length
    ? `<details class="leftover"><summary>${fmt(kept.length)} Failed pod${kept.length === 1 ? "" : "s"} over ${hoursText(hours)} old <span class="muted">(left over: usually replaced already)</span></summary>${render(kept, "k-leftover")}</details>` : ""}`;
}

// Amounts written for people: two decimals under one (0.04 cores), one under 100 (31.6, not 32), whole above.
const amountText = (n) => n.toFixed(n < 1 ? 2 : n < 100 ? 1 : 0).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
const coresText = (m) => (m == null ? "–" : `${amountText(m / 1000)} cores`);
const gibText = (mib) => (mib == null ? "–" : `${amountText(mib / 1024)} GiB`);
const pctOf = (part, whole) => (whole ? Math.round((100 * part) / whole) : null);
const shareText = (part, whole) => (part > 0 && (100 * part) / whole < 1 ? "under 1%" : `${pctOf(part, whole)}%`);  // never "0%" for something there

// Reserved and used, said once for Nodes and Capacity, for someone who has never run Kubernetes.
const reservedExplainHtml = () => `<div class="explain">
    <p><strong>Reserved</strong> is the CPU and memory pods have claimed (their <em>requests</em>). Kubernetes puts a new pod only on a
      node with enough unclaimed room, so a node can be full while mostly idle. <strong>Used</strong> is what they actually use right now.</p>
    <p>A node that's fully reserved but lightly used is fine for the pods already on it: they run at normal speed, only new pods can't go
      there. Too little CPU never stops a pod, it slows it down (at its own CPU limit, or when the node's real use nears 100%);
      too little memory stops it (an OOM kill).</p>
    <p class="bar-legend">In the bars:<i class="k-used"></i>used now<i class="k-reserved"></i>reserved</p></div>`;
// Amber past the reserve threshold (aks.pool_requests_percent) only when no node can be added (poolShort).
const poolRuleHtml = (warn) => `<p class="muted">Shares of what the nodes running now give pods. Reserved turns amber past
  ${Math.round(100 * (warn || 0.8))}% (${settingLink("aks.pool_requests_percent", "change")}) only when the pool can't add nodes: then a pod that doesn't fit stays
  Pending. A pool that can still grow stays plain: the autoscaler adds a node, which takes minutes.</p>`;
const reserveTone = (pct, warn) => (pct != null && warn != null && pct > 100 * warn ? "warning" : "");
// What a pool is past the reserve rule on, and what of that needs attention: nothing while the autoscaler can add nodes.
const poolPastRule = (p, warn) => ["cpu", "mem"].filter((key) => reserveTone(pctOf(p[`req_${key}`], p[`alloc_${key}`]), warn));
const poolShort = (p, warn) => (p.can_grow === true ? [] : poolPastRule(p, warn));

// Each pool, problems first: CPU and memory reserved and used of what its running nodes give pods, what's free, and
// whether it can grow. With `rows` (the Nodes tab has them), also its nodes to look at.
function poolsTable(pools, usage, warn, rows = null) {
  const shape = (s) => `${s.vm_size || "VM size not labelled"}: ${coresText(s.cpu)} and ${gibText(s.memory)} per node. Each node keeps `
    + `${coresText(s.cpu - s.alloc_cpu)} and ${gibText(s.memory - s.alloc_memory)} for Kubernetes and the OS, so pods can use ${coresText(s.alloc_cpu)} and ${gibText(s.alloc_memory)} of it.`;
  const pool = (p) => `<strong title="${esc((p.shapes || []).map(shape).join("\n"))}">${esc(p.pool)}</strong> ${poolModeHtml(p.mode)}${(p.shapes || []).map((s) =>
    `<div class="muted" title="${esc(shape(s))}"><code>${esc(s.vm_size || "?")}</code> · ${esc(coresText(s.cpu).replace(" cores", " vCPU"))} · ${esc(gibText(s.memory))} per node</div>`).join("")}`;
  const toNodes = (p, label, problems = false) => `<button type="button" class="link" data-goto-nodes="${esc(JSON.stringify({ pool: p.pool, problems }))}"
    title="${problems ? "Its nodes that need a look" : "Its nodes"}, on the Nodes tab: conditions, taints, what runs on each, versions">${label} ›</button>`;
  const full = (p) => poolShort(p, warn).length > 0;
  const nodes = (p) => {
    const pr = p.profile, link = toNodes(p, `${fmt(p.nodes)} node${p.nodes === 1 ? "" : "s"}`);
    if (!pr) return link;
    const stopped = pr.stopped ? `<div class="muted" title="Its nodes are stopped: it runs no pods">pool stopped</div>` : "";
    if (!pr.autoscale) return `${link}${stopped}${p.mode === "System" ? '<div class="muted">fixed size</div>'
      : `<div class="${full(p) ? "txt-warning" : "muted"}" title="Autoscaling is off: a user pool of fixed size can't absorb a peak">fixed size, autoscaler off</div>`}`;
    const atMax = pr.max != null && p.nodes >= pr.max;
    return `${link}${atMax ? ` ${pillHtml(full(p) ? "warning" : "info", "at max", { rank: null, title: "The autoscaler can't add more nodes to this pool" })}` : ""}
      <div class="muted" title="The cluster autoscaler adds or removes nodes in this range">autoscale ${fmt(pr.min ?? 0)}–${fmt(pr.max ?? 0)}</div>${stopped}`;
  };
  const nodesText = (n) => `${fmt(n)} node${n === 1 ? "" : "s"}`;
  const growth = (p) => (p.can_grow === true ? `can grow to ${nodesText(p.max_nodes)}`
    : p.can_grow === false ? `<span class="${full(p) ? "near" : ""}">can't grow: ${p.profile && p.profile.autoscale ? `at its maximum of ${nodesText(p.max_nodes)}` : "fixed size"}</span>` : "");
  const resource = (p, key, text) => {
    const alloc = p[`alloc_${key}`], req = p[`req_${key}`], used = p[`used_${key}`];
    if (!alloc) return '<span class="muted">–</span>';
    const pct = pctOf(req, alloc), live = usage ? pctOf(used, alloc) : null, tone = poolShort(p, warn).includes(key) ? "warning" : "", liveTone = reserveTone(live, warn);
    const free = Math.max(0, alloc - req), grows = growth(p);
    return `<span data-v="${pct}"><strong class="${tone ? `txt-${tone}` : ""}">Reserved ${pct}%</strong> <span class="muted">· ${esc(text(req))} of ${esc(text(alloc))}</span>
      <div title="${esc(`What pods can use on the ${p.nodes} node(s) running now: ${text(alloc)}`)}">${usageBar(pct, tone, live, liveTone)}</div>
      <div>${usage ? `<span class="${liveTone ? `txt-${liveTone}` : ""}">Used now ${live}%</span> <span class="muted">· ${esc(text(used))}</span>` : '<span class="muted">use now: metrics-server isn\'t answering</span>'}</div>
      <div class="muted">${esc(text(free))} free to reserve${grows ? ` · ${grows}` : ""}</div></span>`;
  };
  const look = (p) => (rows || []).filter((r) => r.pool === p.pool && nodeAttention(r));
  const tone = (p) => (p.not_ready || lookTone(look(p)) === "critical" ? "critical" : look(p).length || full(p) ? "warning" : "healthy");
  const lookCell = (p) => {
    const found = look(p);
    if (!rows) return p.not_ready ? `${pill("critical")} ${toNodes(p, fmt(p.not_ready), true)}` : "0";
    return `<span data-v="${found.length}">${!found.length ? "0" : `${pill(lookTone(found))} ${found.length === 1 ? nodeLinkHtml(found[0].name) : toNodes(p, `${fmt(found.length)} nodes`, true)}`}</span>`;
  };
  const sorted = [...pools].sort((a, b) => SIGNAL_ORDER[tone(a)] - SIGNAL_ORDER[tone(b)]);
  return table(["Pool", "Nodes", rows ? "To look at" : "Not ready", "CPU", "Memory"], sorted.map((p) => [
    markup(pool(p)), markup(nodes(p)), markup(lookCell(p)),
    markup(resource(p, "cpu", coresText)), markup(resource(p, "mem", gibText))]), "k-pools");
}

// The workloads using the most CPU or memory now (metrics-server), every pod of each wherever it runs: what they use,
// their share of the cluster, against what their pods request, and the pools they run on.
function topConsumersHtml(top, pools, by = "cpu") {
  if (!top || !top.available) return '<p class="muted">metrics-server isn\'t answering, so live use per workload can\'t be read.</p>';
  const total = { cpu: pools.reduce((a, p) => a + (p.alloc_cpu || 0), 0), memory: pools.reduce((a, p) => a + (p.alloc_mem || 0), 0) };
  const fig = (r, key) => {
    const text = key === "cpu" ? coresText : gibText, used = r[key], req = r[`${key}_request`];
    const ofReq = req ? pctOf(used, req) : null, what = key === "cpu" ? "CPU" : "memory";
    const over = ofReq != null && ofReq > 100;  // using more than it reserved: allowed up to its limit, nothing holds it
    const idle = key === "cpu" && req && top.cpu_idle != null && used / req < top.cpu_idle;  // the per-container rule, per workload
    const risky = over && key === "memory";  // evicted first when a node fills; CPU over it only borrows what's idle
    const line = over ? `uses more than it reserves: ${ofReq}%`
      : idle ? `uses ${ofReq}% of what it reserves: ${esc(text(req - used))} reserved and unused` : `uses ${ofReq}% of what it reserves`;
    const share = total[key] ? (req ? `reserves ${shareText(req, total[key])} of the cluster's ${what} for pods · uses ${shareText(used, total[key])}`
      : `uses ${shareText(used, total[key])} of the cluster's ${what} for pods`) : "";
    return `<span data-v="${used}">
      ${req ? `<strong>reserves ${esc(text(req))}</strong> · uses ${esc(text(used))}
        <div class="${risky ? "near" : "muted"}">${line}</div>
        ${usageBar(100, "", Math.min(ofReq, 100), risky ? "warning" : "", `uses ${ofReq}% of what it reserves`)}
        ${idle ? ruleHtml(top.cpu_idle_rule) : ""}` : `<strong>uses ${esc(text(used))}</strong> <span class="muted">· reserves none</span>`}
      ${share ? `<div class="muted">${share}</div>` : ""}</span>`;
  };
  const rows = top[by === "cpu" ? "by_cpu" : "by_memory"];
  return `<p class="muted">Every pod of each workload, wherever it runs and in every namespace, added up, right now: what its pods
      reserve against what they use, and its share of what the cluster's nodes give pods.</p>
    <div class="top-by">Busiest by <button type="button" class="link${by === "cpu" ? " on" : ""}" data-top-by="cpu">CPU</button>
      <button type="button" class="link${by === "memory" ? " on" : ""}" data-top-by="memory">memory</button></div>
    ${table(["Namespace", "Workload", "Pods", "CPU, now", "Memory, now", "Its busiest pods"], rows.map((r) => [
      r.namespace,
      markup(`${r.workload.startsWith("Pod/") ? esc(r.workload) : workloadButton(r.namespace, r.workload)}${(r.pools || []).length
        ? `<div class="muted">runs on: ${esc(r.pools.join(", "))}</div>` : ""}`),
      markup(fmt(r.pod_count)), markup(fig(r, "cpu")), markup(fig(r, "memory")),
      markup(r.pods.map((p) => `<div>${podButton(r.namespace, p.pod)} <span class="muted">${coresText(p.cpu)} · ${gibText(p.memory)}</span></div>`).join(""))]), `k-top-${by}`)}`;
}

// Workloads' pages: one answer each, with the toolbar above them all; the last one opened is kept in this browser.
const AKS_SUBS = [["problems", "What's wrong now"], ["changes", "What changed"], ["workloads", "All workloads"], ["memory", "Memory & scaling"], ["capacity", "Capacity"], ["setup", "Setup risks"], ["evidence", "Pods & events"]];

// Memory & scaling: one row per workload with the facts a memory or scaling problem shows in, side by side and sortable.
// The Kubernetes API gives now (replicas, HPA at max since, memory against request, runtime caps); Container Insights or
// the monitoring tool the week (restarts, OOM kills; the tool also memory against limit and HPA time at max).
const capSummary = (caps) => (caps || []).filter((c) => c.runtime || c.cap_mib != null).map((c) => `${esc(c.runtime)}${c.of_limit != null
  ? ` ${fmt(c.of_limit)}% of limit` : c.cap_mib != null ? ` ${memText(c.cap_mib)}` : " no cap"}`).join("<br>") || '<span class="muted" title="None in its env or arguments; the image or an envFrom may still set one">none in its spec</span>';
// An HPA at its max (aks_checks.at_max_state): held there by its metrics (red), at max with no more asked (amber), or
// fixed by min = max (no pill: it can't scale).
function atMaxPill(h, opts = { rank: null }) {
  if (!h || !["held", "not held"].includes(h.at_max)) return "";
  const held = h.at_max === "held";
  return ` ${pillHtml(held ? "critical" : "warning", "at max", { ...opts, title: held ? "Its metrics ask for more pods than its max" : "At its max; its metrics ask for no more" })}`;
}
function atMaxText(h) {
  if (!h || !h.at_max) return "–";
  if (h.at_max === "fixed") return '<span class="muted">fixed size (min = max)</span>';
  if (h.at_max === "not held") return '<span class="muted">not held: its metrics ask for no more</span>';
  return h.at_max_since ? `<span title="since ${esc(new Date(h.at_max_since).toLocaleString())}">held for ${esc(sinceText(h.at_max_since))}</span>` : "held by its metrics";
}
function memoryScalingHtml(k, week) {
  const hpas = new Map((k.hpas || []).map((h) => [`${h.namespace}|${h.workload}`, h]));
  const weekRows = new Map((week.workloads || []).map((r) => [`${r.namespace}|${r.workload}`, r]));
  const atMaxShare = new Map((week.hpas || []).map((r) => [`${r.namespace}|${r.hpa}`, r.at_max_percent]));
  const seen = new Set();
  const rows = (k.workload_rows || []).filter((w) => w.kind !== "CronJob").map((w) => {
    const name = w.workload.split("/").slice(1).join("/"), key = `${w.namespace}|${name}`, h = hpas.get(`${w.namespace}|${w.workload}`), r = weekRows.get(key) || {};
    seen.add(key);
    const share = h ? atMaxShare.get(`${w.namespace}|${h.name}`) : undefined;
    return [w.namespace, markup(workloadButton(w.namespace, w.workload, name)),
      markup(h ? `<span data-v="${h.max ? h.current / h.max : 0}">${fmt(h.current)} of ${fmt(h.max)}</span>${atMaxPill(h)}`
        : w.desired == null ? "–" : `<span data-v="0">${fmt(w.ready || 0)}/${fmt(w.desired)}</span> <span class="muted">no HPA</span>`),
      markup(`<span data-v="${h && h.at_max === "held" ? (h.at_max_since ? Date.now() - new Date(h.at_max_since) : 0) : -1}">${atMaxText(h)}</span>${share != null
        ? `<div class="muted" data-share="${share}">${fmt(share)}% of the last 7 days</div>` : ""}`),
      markup(w.memory_of_request == null ? '<span class="muted" data-v="-1">–</span>' : `<span data-v="${w.memory_of_request}" class="${w.memory_of_request >= 100 ? "near" : ""}">${fmt(w.memory_of_request)}%</span>`),
      markup(r.max_of_limit == null ? '<span class="muted" data-v="-1">–</span>' : `<span data-v="${r.max_of_limit}" class="${r.max_of_limit >= 90 ? "near" : ""}">${fmt(r.max_of_limit)}%</span>`),
      markup(r.restarts == null ? '<span class="muted" data-v="-1">–</span>' : `<span data-v="${r.restarts}" class="${r.restarts >= (k.restarts_warn ?? 5) ? "near" : ""}">${fmt(r.restarts)}</span>`),
      markup(r.oom_pods == null ? '<span class="muted" data-v="-1">–</span>' : `<span data-v="${r.oom_pods}" class="${r.oom_pods ? "worse" : ""}">${fmt(r.oom_pods)}</span>`),
      markup(capSummary(w.runtime_caps))];
  });
  const unknown = (week.workloads || []).filter((r) => !seen.has(`${r.namespace}|${r.workload}`) && (r.restarts || r.oom_pods));
  const from = week.found ? "the source above, over the last 7 days" : `no 7-day source: ${esc(week.reason || "")}`;
  return `${sourceLineHtml(week)}<p class="muted">Facts to read a memory or scaling problem from, side by side; sort by any column (click its header). <em>Now</em> comes
      from the Kubernetes API; restarts, OOM kills${week.source && week.source !== "Container Insights" ? ", memory against limit and HPA time at max" : ""} from ${from}.
      A workload's name opens its details, with each pod's memory over the week.</p>
    ${table(["Namespace", "Workload", "Replicas (HPA)", "At max", "Memory now, of reserved", "Memory peak, of limit (7 d)", "Restarts (7 d)", "Pods OOM-killed (7 d)", "Runtime memory cap"], rows, "k-memory")}
    ${unknown.length ? `<p class="muted">Also in the week, not running now: ${unknown.map((r) => `${esc(r.namespace)}/${esc(r.workload)} (${fmt(r.restarts)} restarts, ${fmt(r.oom_pods)} OOM-killed pods)`).join(", ")}.</p>` : ""}`;
}
// `tone`: the worst severity behind the count ("critical" red, "warning" amber), or none for a plain count.
function subBadge(body, key, n, tone) {
  const badge = body.querySelector(`[data-sub-n="${key}"]`);
  if (!badge) return;
  badge.hidden = !n;
  badge.textContent = n ? fmt(n) : "";
  for (const t of ["critical", "warning"]) badge.classList.toggle(t, tone === t);
}
const worstTone = (rows) => (rows.some((r) => r.severity === "HIGH") ? "critical" : rows.length ? "warning" : null);

// The sub-tabs' and kind buttons' counts for what the Namespace pick and Filter leave (their rows, as each table shows).
function recountAksSubs(body, problemsTone) {
  const matching = (key, keep = () => true) => {
    const t = body.querySelector(`table[data-list="${key}"]`);
    return t ? listGroups(t).filter((rows) => rowMatches(t, rows[0], { kind: false }) && keep(t, rows[0])).length : 0;
  };
  const named = (t, row) => { const col = namespaceColumn(t); return col < 0 || !!(row.cells[col] && row.cells[col].textContent.trim()); };
  subBadge(body, "problems", matching("aks-problems", named), problemsTone);
  subBadge(body, "workloads", matching("k-workloads"), null);
  subBadge(body, "setup", matching("k-config"), null);
  const list = body.querySelector('table[data-list="k-workloads"]'), kindCol = list ? headedColumn(list, "Kind") : -1;
  for (const b of body.querySelectorAll("[data-k-kind]")) {
    const kind = b.dataset.kKind, [, , view] = K_KINDS.find(([v]) => v === kind) || K_KINDS[0];
    const n = view === "pods" ? matching("k-pods-use") : view === "jobs" ? matching("k-jobs")
      : matching("k-workloads", (t, row) => !kind || (kindCol >= 0 && row.cells[kindCol].textContent.trim() === kind));
    b.querySelector(".muted").textContent = fmt(n);
  }
}

function wireAksSubs(body, counts) {
  const show = (key) => {
    const last = body.querySelector("[data-aks-sub].active"), lists = body.querySelector(".aks-lists");
    if (last && last.dataset.aksSub !== key && startsAbovePinned(lists)) scrollUnderPinned(lists, 0, "auto");  // another page: its top
    body.querySelectorAll(".aks-sub").forEach((d) => d.classList.toggle("hidden", d.dataset.sub !== key));
    body.querySelectorAll("[data-aks-sub]").forEach((b) => { b.classList.toggle("active", b.dataset.aksSub === key); b.setAttribute("aria-selected", String(b.dataset.aksSub === key)); });
    stored.set("ahc.aksSub", key === "problems" ? null : key);
    if (key === "memory" && body.loadMemoryScaling) body.loadMemoryScaling();
    if (key === "changes" && body.loadChanges) body.loadChanges();
    renderTabTools(body);
  };
  for (const [key, [n, tone]] of Object.entries(counts)) subBadge(body, key, n, tone);
  body.querySelector(".aks-subtabs").addEventListener("click", (event) => { const b = event.target.closest("[data-aks-sub]"); if (b) show(b.dataset.aksSub); });
  body.showAksSub = show;
  show(stored.choice("ahc.aksSub", AKS_SUBS.map(([key]) => key), "problems"));
}

// Container Insights' lists read one row past their limit: any that came back cut is named, never silently short.
const CI_LIST_NAMES = { not_running: "pods not running", restarts: "restarts", events: "warning events", hot_containers: "near limits", oomkilled: "OOM kills" };
function ciTruncatedHtml(ci) {
  const cut = Object.entries(ci.truncated || {}).map(([key, n]) => `${CI_LIST_NAMES[key] || key} at ${fmt(n)}`).join(", ");
  return cut ? noticeHtml(`Container Insights' lists stopped at their limit: ${cut}. What's wrong now may be missing workloads past them; pick a namespace to narrow it.`) : "";
}
const needsApiHtml = (k, what) => `${noticeHtml(k.reason || "The Kubernetes API couldn't be read.")}<p class="muted">${what} come${what.endsWith("s") ? "" : "s"} from the Kubernetes API only.</p>`;
const pendingPodsHtml = (f) => (f.pods || []).length ? `<div>${f.pods.map((p) => podButton(p.namespace, p.pod)).join(" ")}${
    f.pods_more ? ` <span class="muted">+${fmt(f.pods_more)} more</span>` : ""}</div>` : "";
const findingsTableHtml = (rows, key) => table(["Severity", "Namespace", "Workload", "Container", "Problem", "What to do"], rows
    .filter((f) => f.severity !== "INFO").map((f) => [
      markup(pill(SEVERITY_STATUS[f.severity])), f.namespace || [...new Set((f.pods || []).map((p) => p.namespace))].join(", "),
      markup(workloadButton(f.namespace, f.workload)), f.container,
      markup(`${esc(f.problem)}<br><span class="muted">${esc(f.why)}</span>${pendingPodsHtml(f)}`), markup(`${esc(f.action)}${ruleHtml(f.rule)}`)]), key);

// Workloads' toolbar, pinned over the lists: namespace, go to workload, filter, look back, sections, export.
function wlToolbarHtml(data, ci, k, includeSystem, oomTool) {
  const lookBack = ci.available || !!oomTool;
  const lb = data.look_back_defaults || {};  // Look back's *default*: each list's own window, from Settings → AKS
  const lookBackDefaults = [["restarts", lb.restarts], ["OOM kills", lb.oomkilled], ["warning events", lb.events]]
    .filter(([, h]) => h).map(([what, h]) => `${what} ${h % 24 || h === 24 ? `${h} h` : `${h / 24} days`}`).join(" · ");
  const showing = [
    lookBack ? (state.aksCiHours ? `restarts, OOM kills and warning events: ${esc(ciSpan(Number(state.aksCiHours)))}` : esc(lookBackDefaults)) : "",
    k.available ? (includeSystem ? "system namespaces included" : "system namespaces hidden") : ""];
  return `<div class="tab-tools" data-showing="${esc(JSON.stringify(showing.filter(Boolean)))}" data-changed="${state.aksCiHours || includeSystem ? 1 : 0}">
    <div class="list-tools aks-tools"><label class="tool-field"><span class="tool-label">Namespace</span><select id="aks-ns" data-ns-filter aria-label="Show one namespace" title="Every section to one namespace; the count is its rows in the sections with problems. System namespaces are hidden from All namespaces: pick one, or All namespaces, including system"><option value="">All namespaces</option></select></label>
      <label class="tool-field"><span class="tool-label">Go to workload</span><span class="go-wrap"><input type="search" id="aks-go" autocomplete="off" spellcheck="false" placeholder="Go to workload…" aria-label="Go to a workload"
        title="With a namespace picked, click to list its workloads; or type part of any name (or namespace/name). The one you pick opens its page" role="combobox" aria-expanded="false" aria-controls="aks-go-list"><span class="go-list" id="aks-go-list" role="listbox" hidden></span></span></label>      <label class="tool-field"><span class="tool-label">Filter</span><input type="search" id="aks-filter" placeholder="workload, pod, reason…" aria-label="Filter the workload sections"></label>
      ${lookBack ? `<label class="tool-field" title="How far back restarts, OOM kills and warning events look, in Container Insights and ${esc(oomTool ? toolLabel(oomTool) : "the monitoring tool")}. Default: ${esc(lookBackDefaults)} (Settings → AKS). The workspace keeps 30 days by default"><span class="tool-label">Look back</span>
        <select id="ci-look-back">${CI_LOOK_BACK.map(([v, l]) => `<option value="${v}" ${v === (state.aksCiHours || "") ? "selected" : ""}${v ? "" : ` title="${esc(lookBackDefaults)}"`}>${l}</option>`).join("")}</select></label>` : ""}
      <span class="dropdown tool-menu"><button type="button" data-tool-menu aria-haspopup="true" aria-expanded="false">More</button>
        <div class="panel menu-panel menu-right hidden"><span class="tool-label">Sections</span>
          <button type="button" data-aks-parts="open">Expand all</button><button type="button" data-aks-parts="close">Collapse all</button>
          <span class="tool-label" title="Every workload in the cluster, one row each: All workloads and Memory & scaling, read again now, with the queries sent. One workload's details: open it by its name">Export all workloads</span>
          ${["md", "pdf", "csv"].map((f) => `<button type="button" data-all-export="${f}">${{ md: "Markdown", pdf: "PDF", csv: "CSV" }[f]}</button>`).join("")}</div></span></div>
    <div class="showing muted"></div><nav class="jump-bar" aria-label="Sections"></nav>
    <nav class="trail wl-trail hidden" aria-label="Where you are in Workloads"></nav></div>`;
}

function wlAllSubHtml(k, data, includeSystem, groups) {
  const systemNote = (k.system_namespaces || []).length ? `<p class="muted">${includeSystem ? "System namespaces, included" : "Hidden from <em>All namespaces</em> as system (pick one in <em>Namespace</em>, or <em>All namespaces, including system</em>)"}:
    ${k.system_namespaces.map((s) => `<span title="${esc(s.why)}">${esc(s.namespace)}</span>`).join(", ")}. Found in the cluster: Kubernetes' own
    namespaces, and those where every workload carries a label AKS or its add-on manager sets.
    <a href="https://kubernetes.io/docs/concepts/overview/working-with-objects/namespaces/" target="_blank" rel="noopener">docs</a></p>` : "";
  return `<div class="aks-sub" data-sub="workloads"><section class="layer" data-jump="All workloads"><h4>All workloads ${kubeHowButton("k-workloads")}</h4>
    ${k.available ? `<p class="muted">Everything in the cluster, problems or not, like the portal's Workloads: pick a kind below, and the
      <em>Namespace</em> box at the top narrows it. A workload's name opens its details (describe, pods, events, YAML) and dependencies;
      a pod's opens the pod. <em>Setup advice</em> counts what could be set up better, not what's broken: it's all on <em>Setup risks</em>.</p>${systemNote}
      <div class="seg k-kinds" data-k-kinds role="group" aria-label="Kind to list">${K_KINDS.map(([v, label, view]) => {
        const n = view === "pods" ? (k.pod_rows || []).length : view === "jobs" ? (k.job_rows || []).length
          : (k.workload_rows || []).filter((w) => !v || (w.kind || w.workload.split("/")[0]) === v).length;
        return `<button type="button" data-k-kind="${v}" ${n || !v ? "" : 'disabled title="None in the namespaces shown"'}>${label} <span class="muted">${fmt(n)}</span></button>`; }).join("")}</div>
      <div data-k-view="workloads">${allWorkloadsTable(k, groups)}</div><div data-k-view="jobs" class="hidden">${jobsTable(k)}</div>
      <div data-k-view="pods" class="hidden">${podsTable(k, data.leftover_hours || 24)}</div>` : needsApiHtml(k, "Workloads")}</section></div>`;
}

function wlCapacitySubHtml(k, clusterRows) {
  const wrong = clusterRows.length ? `<section class="layer" data-jump="Problems now"><h4>Problems across the cluster now</h4>${findingsTableHtml(clusterRows, "k-cluster")}</section>`
    : k.available ? '<p class="ok">✓ No Pending pods, NotReady nodes or full pools that can\'t grow.</p>' : "";
  return `<div class="aks-sub" data-sub="capacity">${wrong}<section class="layer" data-jump="Node pools"><h4>Node pools ${kubeHowButton("k-pools")}</h4>
    ${k.available ? `${reservedExplainHtml()}${k.usage_available ? "" : '<p class="muted">No live usage: metrics-server isn\'t answering, so only reserved is shown.</p>'}
      ${poolRuleHtml(k.pool_requests_warn)}
      ${poolsTable(k.pools, k.usage_available, k.pool_requests_warn)}
      <div class="nodes-capacity">${poolWhyHtml(k.pools || [], k.pool_workloads, k.pool_requests_warn)}</div> ` : needsApiHtml(k, "Node pools")}</section>
    <section class="layer" data-jump="Top consumers"><h4>Top consumers <span class="muted">· now</span></h4>
      ${k.available ? `<div class="top-consumers">${topConsumersHtml(k.top, k.pools || [])}</div>` : needsApiHtml(k, "Live use per workload")}</section></div>`;
}

function wlMemorySetupHtml(k, configRows) {
  return `<div class="aks-sub" data-sub="memory"><section class="layer" data-jump="Memory & scaling"><h4>Memory &amp; scaling</h4>
    ${k.available ? '<div class="k-memory-out"><p class="muted">Read when you open it.</p></div>' : needsApiHtml(k, "Memory & scaling")}</section></div>`
    + `<div class="aks-sub" data-sub="setup"><section class="layer" data-jump="Setup risks"><h4>Setup risks ${kubeHowButton("k-config")}</h4>
    ${k.available ? `<p class="muted">How workloads are set up: single replicas, missing requests or limits, HPA and PodDisruptionBudget settings. Worth fixing before a
      peak, but common on healthy clusters, so yellow at most.</p>${configRows.length ? findingsTableHtml(configRows, "k-config") : '<p class="ok">✓ None.</p>'}` : needsApiHtml(k, "Setup risks")}</section></div>`;
}

// Pods & events: its HTML, and the lists a monitoring tool's rows are merged into later.
function wlEvidence(node, data, k, ci, problems, visible, oomTool, ciCutHtml) {
  // Pods & events: each pod and event behind What's wrong now, whichever source saw it, one row each.
  const ciRows = (name) => (ci.available && Array.isArray(ci[name]) ? ci[name] : []);
  const span = (name, fallback) => ciSpan((ci.hours || {})[name] || fallback);
  const apiPods = k.available ? (k.not_running || []) : [];
  const ciSeen = new Set(ciRows("not_running").map((r) => `${r.Namespace}/${r.Pod}`));
  const apiSeen = new Set(apiPods.map((r) => `${r.namespace}/${r.pod}`));
  const notRunning = [
    ...apiPods.map((r) => ({ ...r, sources: ["Kubernetes API", ...(ciSeen.has(`${r.namespace}/${r.pod}`) ? ["Container Insights"] : [])] })),
    ...ciRows("not_running").filter((r) => !apiSeen.has(`${r.Namespace}/${r.Pod}`)).map((r) => ({ namespace: r.Namespace, pod: r.Pod, phase: r.Status,
      reason: r.Reason, message: "", owner: r.OwnerKind && r.Owner ? `${r.OwnerKind}/${r.Owner}` : "", since: "", sources: ["Container Insights"] }))];
  const notRunningTable = (rows, key) => table(["Namespace", "Pod", "Phase", "Reason", "Owner", "In this state since", "Seen by", ""], rows.map((r) => [
    r.namespace, markup(podButton(r.namespace, r.pod)), markup(pill("warning") + " " + esc(r.phase)),
    markup(`${esc(r.reason || "–")}${r.message ? `<div class="muted ai-msg">${esc(r.message)}</div>` : ""}`), markup(workloadButton(r.namespace, r.owner)),
    markup(r.since ? `<span title="${esc(r.started ? `started ${new Date(r.started).toLocaleString()}` : "")}">${seen(r.since)}</span>` : "–"),
    markup(sourceBadges(r.sources)), markup(podLogsButton(r.namespace, r.pod))]), key);
  const apiRestarts = visible.filter((f) => f.signal === "restarts");
  // OOM kills: Container Insights over the look-back, and every container whose last stop Kubernetes recorded as
  // OOMKilled (what What's wrong now counts from the API), one list; a kill both saw (same container, 3 min) is one row.
  const sameKill = (a, b) => a.pod === b.pod && a.container === b.container && a.namespace === b.namespace
    && Math.abs(new Date(a.killed_at) - new Date(b.killed_at)) < 180000;
  const ciOom = withSources(ciRows("oomkilled"), "Container Insights");
  const apiOom = (k.available ? k.oom_rows || [] : []).filter((r) => !ciOom.some((c) => sameKill(c, r)));
  const oomBase = [...ciOom.map((c) => ((k.oom_rows || []).some((r) => sameKill(c, r)) ? { ...c, sources: [...c.sources, "Kubernetes API"] } : c)),
    ...withSources(apiOom, "Kubernetes API")].sort((a, b) => new Date(b.killed_at) - new Date(a.killed_at));
  const nothing = !k.available && !ci.available;
  const restartsHtml = ci.available
    ? table(["Namespace", "Pod", "Container", "Restarts", ""], ciRows("restarts").map((r) => [
      r.Namespace, markup(podButton(r.Namespace, r.Pod)), r.Container, markup(fmt(r.Restarts)), markup(podLogsButton(r.Namespace, r.Pod, r.Container))]), "ev-restarts")
    : apiRestarts.length ? `<p class="muted">From the Kubernetes API: restarts since each pod started (Container Insights would count them over the look-back).</p>
      ${table(["Namespace", "Workload", "Container", "Restarts"], apiRestarts.map((f) => [f.namespace, markup(workloadButton(f.namespace, f.workload)), f.container, f.problem]), "ev-restarts-api")}`
      : '<p class="muted">Needs Container Insights or the Kubernetes API.</p>';
  // Warning events: Container Insights over the look-back, else the cluster's own (Kubernetes keeps about an hour).
  const apiEvents = !ci.available && k.available ? (k.events || []) : [];
  const eventRows = ci.available ? ciRows("events") : apiEvents;
  const evBase = ci.available ? "Container Insights" : "Kubernetes API", evKey = ci.available ? "ev-events" : "ev-events-api";
  const evList = (rows) => `<div id="events-list">${rows.length ? warningEventsTable(withSources(rows, evBase), evKey) : '<p class="muted">None.</p>'}</div>`;
  const eventsHtml = ci.available ? evList(ciRows("events"))
    : k.available ? `<p class="muted">From the Kubernetes API: what the cluster still keeps, usually its last hour (Container Insights isn't sending).</p>
      ${k.events_error ? noticeHtml(`The Kubernetes API's warning events couldn't be read: ${k.events_error}`) : ""}
      ${evList(apiEvents)}
      ${(k.events_total || 0) > apiEvents.length ? `<p class="muted">The ${fmt(apiEvents.length)} seen most often of ${fmt(k.events_total)}.</p>` : ""}`
    : `<div id="events-list"><p class="muted">Needs Container Insights, the Kubernetes API (${esc(k.reason || "not read")}) or a monitoring tool; a workload's own events are in its Details.</p></div>`;
  const html = `<div class="aks-sub" data-sub="evidence"><section class="layer"><h4>Pods &amp; events</h4>
    <p class="muted">Each pod and event behind <em>What's wrong now</em>, from every source that saw it. <em>details ›</em> on a line there opens this page filtered to it.</p>
    ${nothing ? noticeHtml(`Neither the Kubernetes API (${k.reason || "not read"}) nor Container Insights (${ci.reason || "not sending"}) can be read, so pods can only be counted.`) : ""}
    ${k.available ? unreadableHtml(k.unreadable || [], node.id) : ""}
    ${ciCutHtml}
    ${aksPart("ev-not-running", "Pods not running", notRunning.length, true, notRunning.length ? `<p class="muted">Failed, Pending or Unknown, with the reason
      Kubernetes gives. Failed pods stay until someone deletes them, so those over ${hoursText(data.leftover_hours || 24)} old are folded apart
      (${settingLink("aks.leftover_hours", "change")}): their workload has usually replaced them.</p>
      ${notRunningHtml(notRunning, problems.leftover, notRunningTable, data.leftover_hours || 24)}` : '<p class="ok">✓ Every pod is running or completed.</p>', "Pods not running")}
    ${aksPart("ev-oom", `OOM kills, ${span("oomkilled", 24)}`, oomBase.length, true, `<div id="oom-list">${oomBase.length
      ? oomByWorkloadHtml(oomBase, podLogsButton, "ci-oom", podButton, nodeLinkHtml)
      : `<p class="muted">${ci.available || apiOom.length ? "None." : k.available ? "None that Kubernetes still records." : "Container Insights isn't sending for this cluster, and the Kubernetes API couldn't be read."}</p>`}</div>
      ${apiOom.length ? '<p class="muted">From the Kubernetes API: each container\'s last stop only, so earlier kills, and those of pods since replaced, aren\'t here; Container Insights or a monitoring tool keeps the history.</p>' : ""}
      ${oomTool ? `<div id="oom-monitor" class="mon-status">${loading(`Adding ${state.selected[oomTool]}'s OOM kills to this list…`)}</div>` : ""}`, "OOM kills")}
    ${aksPart("ev-restarts", ci.available ? `Restarts, ${span("restarts", 1)}` : "Restarts", ci.available ? ciRows("restarts").length : apiRestarts.length, true, restartsHtml, "Restarts")}
    ${aksPart("ev-hot", "Containers near their limits, last 15 min", ciRows("hot_containers").length, true, ci.available
      ? table(["Namespace", "Pod", "Container", "CPU % of limit", "Memory % of limit", ""], ciRows("hot_containers").map((r) => [
        r.Namespace, markup(podButton(r.Namespace, r.Pod)), r.Container, markup(fmt(r.CpuPctOfLimit)), markup(fmt(r.MemPctOfLimit)), markup(podLogsButton(r.Namespace, r.Pod, r.Container))]), "ev-hot")
      : '<p class="muted">Needs Container Insights; the Kubernetes API\'s live readings are in <em>What\'s wrong now</em>.</p>', "Near limits")}
    ${aksPart("ev-events", ci.available ? `Warning events, ${span("events", 1)}` : "Warning events", eventRows.length, true,
      `${eventsHtml}${oomTool ? `<div id="events-monitor" class="mon-status">${loading(`Adding ${state.selected[oomTool]}'s warning events to this list…`)}</div>` : ""}`, "Warning events")}
    </section></div>`;
  return { html, oomBase, eventRows, evBase, evKey };
}

// A monitoring tool's warning events and OOM kills, added to Pods & events and What's wrong now once they arrive.
function addMonitorRows(body, node, tool, ev, problems, timings, shownNs, offerHidden, rewireNamespaces) {
  loadEventsMonitor(node, tool, ev.eventRows, shownNs, ev.evBase, ev.evKey).then((extra) => {
    if (!extra || !body.isConnected) return;
    setPartCount(body, "ev-events", ev.eventRows.length + extra.extra);
    offerHidden(extra.hiddenNamespaces);
    body.reapplyFilter();  // the merged list was drawn again
    if (!extra.rows.length || !$("aks-problems")) return;
    mergeMonitorEvents(problems, extra.rows, extra.label, extra.hours);
    renderProblems(body, problems, timings);
    body.reapplyFilter();
  });
  loadOomMonitor(node, tool, ev.oomBase, shownNs).then((extra) => {
    if (!extra || !body.isConnected) return;
    if (extra.byWorkload) extra.byWorkload = extra.byWorkload.filter(shownNs);
    setPartCount(body, "ev-oom", ev.oomBase.length + extra.extra);
    offerHidden(extra.hiddenNamespaces);
    body.reapplyFilter();  // the merged list was drawn again
    if (!extra.rows.length || !$("aks-problems")) return;
    mergeMonitorOom(problems, extra.rows, extra.label, extra.byWorkload);
    renderProblems(body, problems, timings);
    rewireNamespaces();
    body.reapplyFilter();
    renderTabTools(body);
  });
}

function workloadsClick(body, node, k, includeSystem, oomTool) {
  return (event) => {
      const all = event.target.closest("[data-all-export]");
      if (all) {
        exportFrom(all, "api/explore/workloads/export", { id: node.id, format: all.dataset.allExport, ...(includeSystem ? { system: "1" } : {}),
          ...(oomTool ? toolParams(oomTool) : {}) }, `workloads.${all.dataset.allExport}`);
        return;
      }
      const button = event.target.closest("[data-logs]");
      if (button) podLogsRow(button, node.id, JSON.parse(button.dataset.logs));
      if (event.target.closest("[data-wl-back]")) { leaveWorkloadPage(body); return; }
      const workload = event.target.closest("[data-workload]");
      if (workload) { openWorkloadPage(body, node, JSON.parse(workload.dataset.workload), { row: workload.closest("tr") }); return; }
      const changed = event.target.closest("[data-changed-workload]");  // over the hours What changed was looking at
      if (changed) { openWorkloadPage(body, node, JSON.parse(changed.dataset.changedWorkload), { view: "incident", row: changed.closest("tr") }); return; }
      const pod = event.target.closest("[data-pod]");
      if (pod) podDetailRow(pod, node.id, JSON.parse(pod.dataset.pod));
      const goNodes = event.target.closest("[data-goto-nodes]");
      if (goNodes) { openSub("nodes", nodesSub(JSON.parse(goNodes.dataset.gotoNodes))); return; }  // a pool's or node's page
      const by = event.target.closest("[data-top-by]");
      if (by) body.querySelector(".top-consumers").innerHTML = topConsumersHtml(k.top, k.pools || [], by.dataset.topBy);
      const more = event.target.closest("[data-evidence]");
      if (more) openWorkloadPage(body, node, JSON.parse(more.dataset.evidence), { view: "pods", row: more.closest("tr") });
    };
}

// A list read once per drawing, when its page is first opened.
const readOnce = (body, selector, read) => () => {
  const out = body.querySelector(selector);
  if (!out || out.dataset.read) return;
  out.dataset.read = "1";
  read(out);
};
// The workloads Go to offers: the API's, plus those other sources named, for clusters whose API can't be read.
function goToList(listed, groups) {
  const all = [...listed];
  for (const g of groups) {
    const at = g.workload.indexOf("/"), kind = g.workload.slice(0, at), name = g.workload.slice(at + 1);
    if (at > 0 && DEP_KINDS.includes(kind) && !all.some((w) => w.namespace === g.namespace && w.kind === kind && w.name === name)) {
      all.push({ namespace: g.namespace, kind, name });
    }
  }
  return all;
}

async function tabWorkloads(node, body, includeSystem = state.aksSystem || false) {
  body.wlPage = body.wlBack = body.redrawWorkloads = null;  // each drawing starts on the lists (the body outlives drawings)
  body.innerHTML = loading("Reading pods from platform metrics, Container Insights and the Kubernetes API…");
  const data = await exploreGet("workloads", node, { ...(includeSystem ? { system: "1" } : {}), ...(state.aksCiHours ? { ci_hours: state.aksCiHours } : {}) });
  const phases = Array.isArray(data.pod_phases) ? data.pod_phases : [];
  const ci = data.container_insights || {};
  const k = data.kubernetes || {};
  // A copy: New Relic's kills are merged into it, and the read itself is cached and drawn again (Reset, a toggle).
  const problems = structuredClone(data.problems || { groups: [], leftover: [], verdict: { read: [], missing: [], cluster: [], rolled_out: [], rolling: [], leftover: 0 } });
  const ciCutHtml = ciTruncatedHtml(ci);
  const oomTool = toolKinds().find((kind) => (state.selected || {})[kind]);
  const depList = Array.isArray(k.workloads) ? k.workloads : [];
  const depNamespaces = [...new Set(phases.map((r) => r.namespace).filter(Boolean))].sort();
  const visible = (k.findings || []).filter((f) => f.severity !== "INFO");
  const nowRows = visible.filter((f) => f.kind === "now"), configRows = visible.filter((f) => f.kind === "config");
  const clusterRows = nowRows.filter((f) => !f.workload);
  const evidence = wlEvidence(node, data, k, ci, problems, visible, oomTool, ciCutHtml);
  body.innerHTML = `${wlToolbarHtml(data, ci, k, includeSystem, oomTool)}
    <div class="aks-lists"><div class="aks-subnav"><span class="aks-subnav-label">Workloads ›</span><nav class="aks-subtabs" aria-label="Workloads">${AKS_SUBS.map(([key, label]) => `<button type="button" data-aks-sub="${key}">${label}<span class="tab-badge" data-sub-n="${key}" hidden></span></button>`).join("")}</nav></div>
    <div class="aks-sub" data-sub="problems"><section class="layer" id="aks-problems"><h4>What's wrong now</h4><div class="aks-verdict"></div>${ciCutHtml}
      <div class="aks-problem-list"></div><p class="muted">One row per workload, from every source this cluster has; each pod and event behind a line is under <em>Pods &amp; events</em> (<em>details ›</em>).</p></section></div>
    <div class="aks-sub" data-sub="changes"><section class="layer" data-jump="What changed"><h4>What changed</h4><p class="muted">Every workload now against another time, what moved first: a good
      first look when something broke and you don't know where.</p><div class="k-changes-out"></div></section></div>${wlAllSubHtml(k, data, includeSystem, problems.groups)}${wlCapacitySubHtml(k, clusterRows)}${wlMemorySetupHtml(k, configRows)}${evidence.html}</div><div class="wl-page hidden"></div>`;  // the lists, then one workload's page in their place
  pinUnder(body.querySelector(".tab-tools"), body, "--tools-h");
  renderProblems(body, problems, data.timings);
  body.redrawWorkloads = () => {  // a monitoring tool's kills or events joined the problems
    const all = body.querySelector('[data-k-view="workloads"]');
    if (all) all.innerHTML = allWorkloadsTable(k, problems.groups);
  };
  body.loadMemoryScaling = readOnce(body, ".k-memory-out", (out) => {
    out.innerHTML = loading("Reading the week: restarts, OOM kills, memory and HPA time at max…");
    api("api/explore/memory-scaling", { params: { id: node.id, ...(oomTool ? toolParams(oomTool) : {}) } })
      .catch((error) => ({ found: false, workloads: [], hpas: [], queries: [], reason: error.message }))
      .then((week) => { if (!out.isConnected) return; out.innerHTML = memoryScalingHtml(k, week); if (body.reapplyFilter) body.reapplyFilter(); });
  });
  // A tool's rows skip the server's system-namespace filter, so the same one applies here.
  const systemNs = new Set(k.available ? (k.system_namespaces || []).map((s) => s.namespace) : ["kube-system", "kube-public", "kube-node-lease"]);
  const shownNs = (r) => includeSystem || !systemNs.has(r.namespace ?? r.Namespace);
  body.loadChanges = readOnce(body, ".k-changes-out",
    (out) => loadChanges(out, node.id, shownNs, () => { if (body.reapplyFilter) body.reapplyFilter(); }));
  wireAksSubs(body, {
    problems: [troubledWorkloads(problems), worstTone(problems.groups)],
    workloads: [(k.workload_rows || []).length, null],
    capacity: [clusterRows.length, worstTone(clusterRows)],
    setup: [configRows.length, null],
  });
  body.recountAksSubs = () => recountAksSubs(body, worstTone(problems.groups));
  wireAksParts(body);
  wireKindPick(body);
  renderTabTools(body, () => { state.aksCiHours = ""; state.aksSystem = false; state.aksNsPick = null; tabWorkloads(node, body, false); });
  const namespaces = [...depNamespaces, ...depList.map((w) => w.namespace)];
  const nsChoice = { system: [...systemNs], includeSystem, reload: (system) => { state.aksSystem = system; tabWorkloads(node, body, system); } };
  const offerHidden = (names) => {  // a tool's system namespaces join the picker, so "including system" can show them
    const missing = names.filter((n) => !namespaces.includes(n));
    if (missing.length) { namespaces.push(...missing); wireNamespacePick(body, node, namespaces, nsChoice); }
  };
  if (oomTool) addMonitorRows(body, node, oomTool, evidence, problems, data.timings, shownNs, offerHidden,
    () => wireNamespacePick(body, node, namespaces, nsChoice));
  wireNamespacePick(body, node, namespaces, nsChoice);
  wireGoTo(body, node, goToList(depList, problems.groups), oomTool, depList.length > 0);

  const back = $("ci-look-back");
  if (back) back.addEventListener("change", () => { state.aksCiHours = back.value; tabWorkloads(node, body, includeSystem); });
  body.onclick = workloadsClick(body, node, k, includeSystem, oomTool);
  const opened = parseWorkloadKey((state.subPage || {}).wl);  // the address names a workload: its page, over the lists
  const landing = state.wlLanding || {};  // opened from another tab (a node's page): named in the trail, its pods outlined
  state.wlLanding = null;
  if (opened) openWorkloadPage(body, node, opened, { view: state.subPage.wlv, restoring: true, ...landing });
}

async function exportSnapshot(fmt) {
  try {
    await download(`api/snapshots/${state.jobId}/export`, { format: fmt }, `snapshot.${fmt}`);
  } catch (error) {
    showMessage(error.message, true);
  }
}

// Saves a server-made file (Markdown, CSV, PDF) under the name the server chose.
// The button last clicked: the export it started says on it that the file is being made (no caller has to pass it).
let lastClicked = null;
document.addEventListener("click", (event) => { lastClicked = event.target.closest && event.target.closest("button"); }, true);

async function download(path, params, fallback, body) {  // body: a POST, e.g. the rows a page's filters keep
  // A button already busy (a workload export says "Reading it again…") keeps its own words.
  const button = lastClicked && lastClicked.isConnected && !lastClicked.disabled ? lastClicked : null, label = button && button.textContent;
  lastClicked = null;
  let busy = null;  // said only when it isn't instant, from any view, with the seconds counting
  const slow = setTimeout(() => {
    busy = toast(`<span class="spinner" aria-hidden="true"></span> Making the export file… a long list can take a while; it
      downloads when ready. <span class="elapsed" data-start="${Date.now()}"></span>`, { ms: 0 });
  }, 400);
  if (button) { button.disabled = true; button.textContent = "Preparing…"; }
  try {
    const response = await api(path, { params, raw: true, ...(body ? { method: "POST", body } : {}) });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.error || `Export failed (${response.status}).`);
    }
    const blob = await response.blob();
    const name = (response.headers.get("Content-Disposition") || "").match(/filename="?([^";]+)"?/);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = name ? name[1] : fallback;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    toast(`✓ Exported <strong>${esc(link.download)}</strong>: it's in your browser's downloads.`, { ms: 6000 });
  } finally {
    clearTimeout(slow);
    if (busy) busy.remove();
    if (button) { button.disabled = false; button.textContent = label; }
  }
}


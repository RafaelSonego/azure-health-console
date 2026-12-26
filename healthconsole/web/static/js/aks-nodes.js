"use strict";

// ------------------------------------------------------------------ nodes (AKS)
// Every node with its pool, readiness and pressure, what's placed on it against what it holds, and its versions;
// the pools in total above. From the Kubernetes API, or Container Insights' inventory when the API can't be reached.

// A pool's mode as a tag: System pools run the cluster's own pods (CoreDNS, metrics-server…), User pools the team's.
const poolModeHtml = (mode) => (mode === "System"
  ? pillHtml("info", "System pool", { rank: null, title: "Runs the cluster's own pods (CoreDNS, metrics-server, konnectivity…). AKS needs at least one." })
  : mode ? `<span class="muted" title="Runs the team's workloads">${esc(mode.toLowerCase())} pool</span>` : "");

// One node's CPU or memory: reserved, used now (amber past the threshold), and what's still free to reserve. Reserved
// stays plain: the scheduler packs nodes on purpose; the reserve rule is the pool's (Pools).
function shareCell(x, unit, warn) {
  if (!x || x.requested_pct == null) return '<span class="muted">–</span>';
  const text = unit === "cores" ? coresText : gibText, tone = "", liveTone = reserveTone(x.used_pct, warn);
  return `<strong>Reserved ${x.requested_pct}%</strong> <span class="muted">· ${esc(text(x.requested))} of ${esc(text(x.allocatable))}</span>
    ${usageBar(x.requested_pct, tone, x.used_pct, liveTone)}
    ${x.used_pct != null ? `<div class="${liveTone ? `txt-${liveTone}` : ""}">Used now ${x.used_pct}%</div>` : '<div class="muted">used now: not read</div>'}
    <div class="muted">${esc(text(Math.max(0, x.allocatable - x.requested)))} free to reserve</div>`;
}
// "canadacentral-2" reads "zone 2": the region is the cluster's anyway.
const zoneText = (zone) => { const m = /-(\d+)$/.exec(zone || ""); return m ? `zone ${m[1]}` : zone || ""; };
const NODE_PILL_TITLE = "The node's own conditions: ready, no disk, memory or process pressure, not cordoned, node image not too old. How full it is shows under CPU and Memory.";
// A pod that isn't serving, the server's rule (`aks._not_ready`): a Failed one left over from long ago doesn't count.
const podNotReady = (p) => !p.leftover && (["Pending", "Unknown", "Failed"].includes(p.phase) || (p.phase === "Running" && p.ready < p.containers));
// Azure's own events about a node's VM (host-events, read after the list shows); one with a redeploy date still ahead.
const hostAhead = (r) => (r.host || []).some((e) => e.deadline && !e.deadline_passed);
// A node to look at: its own conditions, a pod on it not serving, a warning event about it or its pods, or Azure's events.
// Every pod the Overview counts: those on each node and those no node holds yet (Pending, not placed).
const clusterPods = (data) => (data.nodes || []).flatMap((r) => r.pod_list || []).concat(data.unplaced || []).filter((p) => !p.leftover);
const nodeAttention = (r) => r.problems.length > 0 || (r.pods && r.pods.not_ready > 0) || (r.events || []).length > 0 || (r.host || []).length > 0;
const nodeRank = (r) => (hostAhead(r) ? 0 : { critical: 0, warning: 1 }[r.status]
  ?? ((r.host || []).length ? 1.2 : r.pods && r.pods.not_ready ? 1.5 : (r.events || []).length ? 1.8 : 2));
// Pools past the reserve rule (the Nodes tab's, from aks.pool_requests_percent) and pools the autoscaler can't grow.
const poolsPastRule = (pools, warn) => pools.filter((p) => ["cpu", "mem"].some((key) => reserveTone(pctOf(p[`req_${key}`], p[`alloc_${key}`]), warn)));
const poolAtMax = (p) => !!(p.profile && p.profile.autoscale && p.profile.max != null && p.nodes >= p.profile.max);
// Workloads using more memory than they reserve, once each across pools (a DaemonSet is in every pool): the first
// evicted or OOM-killed when a node fills.
function overMemoryRows(byPool) {
  const seen = new Map();
  for (const [pool, w] of Object.entries(byPool || {})) {
    for (const r of w.over_memory || []) {
      const key = `${r.namespace}/${r.workload}`, row = seen.get(key) || { ...r, memory: 0, memory_request: 0, pools: [] };
      row.memory += r.memory || 0; row.memory_request += r.memory_request || 0; row.pools.push(pool);
      seen.set(key, row);
    }
  }
  return [...seen.values()].sort((a, b) => b.memory / (b.memory_request || 1) - a.memory / (a.memory_request || 1));
}
// Why each flagged pool is flagged, with the workloads reserving most of it, then the over-memory list: one folded
// section, closed, so Capacity opens as short as in 1.6.0.
function poolWhyHtml(pools, byPool, warn) {
  const rule = Math.round(100 * (warn || 0.8));
  const names = { cpu: "CPU", mem: "memory" }, text = { cpu: coresText, mem: gibText };
  const usesOf = (used, req, fmtFn) => (used == null ? '<span class="muted">not read</span>'
    : `${esc(fmtFn(used))}${req ? ` <span class="${used > req ? "txt-warning" : "muted"}">· ${pctOf(used, req)}% of it</span>` : ""}`);
  const reserversTable = (rows, first) => table(["Namespace", "Workload", "Pods", `Reserves ${names[first]}`, "Uses now",
    `Reserves ${names[first === "cpu" ? "mem" : "cpu"]}`, "Uses now"], rows.map((r) => {
    const [a, b] = first === "cpu" ? [["cpu_request", "cpu", coresText], ["memory_request", "memory", gibText]]
      : [["memory_request", "memory", gibText], ["cpu_request", "cpu", coresText]];
    return [r.namespace, markup(workloadButton(r.namespace, r.workload)), markup(fmt(r.pods)),
      markup(`<strong>${esc(a[2](r[a[0]]))}</strong>`), markup(usesOf(r[a[1]], r[a[0]], a[2])),
      markup(esc(b[2](r[b[0]]))), markup(usesOf(r[b[1]], r[b[0]], b[2]))];
  }), "k-pool-why");
  const flaggedPools = pools.map((p) => {
    const w = (byPool || {})[p.pool] || {};
    const flagged = ["cpu", "mem"].filter((key) => reserveTone(pctOf(p[`req_${key}`], p[`alloc_${key}`]), warn));
    const most = flagged.length ? w[flagged[0] === "cpu" ? "by_cpu" : "by_memory"] || [] : [];
    return flagged.length ? `<div class="pool-why"><p><strong>${esc(p.pool)}</strong>: pods reserve ${flagged.map((key) =>
      `<span class="txt-warning">${pctOf(p[`req_${key}`], p[`alloc_${key}`])}% of its ${names[key]}</span> (${esc(text[key](p[`req_${key}`]))} of ${esc(text[key](p[`alloc_${key}`]))})`).join(" and ")},
      over the ${rule}% rule.${most.length ? " Reserving most of it:" : ""}</p>${most.length ? reserversTable(most, flagged[0]) : ""}</div>` : "";
  }).filter(Boolean);
  const over = overMemoryRows(byPool);
  if (!flaggedPools.length && !over.length) return "";
  const overHtml = over.length ? `<h5>Using more memory than they reserve</h5><p class="muted">Allowed up to their limit, but nothing
    holds that room for them: when a node fills, Kubernetes evicts or OOM-kills pods using more than they reserve first.</p>
    ${table(["Namespace", "Workload", "Pools", "Uses now", "Reserves"], over.map((r) => [r.namespace, markup(workloadButton(r.namespace, r.workload)),
      r.pools.join(", "), markup(`${esc(gibText(r.memory))} <span class="txt-warning">· ${pctOf(r.memory, r.memory_request)}% of it</span>`),
      gibText(r.memory_request)]), "k-over-memory")}` : "";
  const counts = [flaggedPools.length ? `${fmt(flaggedPools.length)} pool${flaggedPools.length === 1 ? "" : "s"} over ${rule}% reserved` : "",
    over.length ? `${fmt(over.length)} workload${over.length === 1 ? "" : "s"} using more memory than ${over.length === 1 ? "it reserves" : "they reserve"}` : ""];
  return `<details class="aks-part pool-why-part"><summary><strong>Why pools are flagged</strong>
    <span class="muted">${counts.filter(Boolean).join(" · ")}</span> ${pill("warning")}</summary>${flaggedPools.join("")}${overHtml}</details>`;
}
// A node's name anywhere in Workloads: opens its page on the Nodes tab (its state, the pods running on it, its events).
const nodeLinkHtml = (name) => (name ? `<button type="button" class="link" data-goto-nodes="${esc(JSON.stringify({ node: name }))}"
  title="Open this node's page on the Nodes tab: its state, the pods running on it and its events">${esc(name)}</button>` : "");
// Where a link into Nodes lands: a node's page, a pool's page, or the tab itself (nodes to look at first).
const nodesSub = (pick) => (pick.node ? { node: pick.node } : pick.pool ? { pool: pick.pool } : {});

// One row per node; a row opens the node's page.
function nodesTableHtml(shown, data, fromInsights) {
  return `<table class="data-table nodes-table" data-list="nodes" data-nofilter><thead><tr><th>Node</th><th>State</th>
      ${fromInsights ? "" : "<th>CPU</th><th>Memory</th><th>Pods</th>"}<th>Versions</th><th>Created</th></tr></thead><tbody>${shown.map((r) => `
    <tr class="clickable" data-node-name="${esc(r.name)}" title="Open this node's page"><td data-v="${esc(r.name)}">${(state.nodesFollowed || new Set()).has(r.name) ? `${FOLLOWED_HTML} ` : ""}${pill(r.status, NODE_PILL_TITLE)} <strong>${esc(r.name)}</strong>
        <div class="muted">${esc([r.pool, r.vm_size, zoneText(r.zone)].filter(Boolean).join(" · "))} ${poolModeHtml(r.mode)}</div></td>
      <td data-v="${(r.ready ? 0 : 100) + r.problems.length}">${r.ready ? "Ready" : '<span class="txt-critical">NotReady</span>'}${r.problems.filter((x) => !x.startsWith("NotReady")).map((x) => `<div class="txt-warning">${esc(x)}</div>`).join("")}
        ${r.pods && r.pods.not_ready ? `<div class="txt-critical" title="The node itself is ${esc(r.status)}; pods on it are not">${fmt(r.pods.not_ready)} pod${r.pods.not_ready === 1 ? "" : "s"} on it not ready</div>` : ""}
        ${hostStateHtml(r)}
        ${(r.events || []).length ? `<div class="txt-warning" title="About the node or the pods on it">${fmt(r.events.length)} warning event${r.events.length === 1 ? "" : "s"}, last ${esc(hoursText(data.events_hours || 1))}</div>` : ""}
        ${r.taints && r.taints.length ? `<div class="muted">${r.taints.length} taint(s)</div>` : ""}</td>
      ${fromInsights ? "" : `<td data-v="${r.cpu?.requested_pct ?? ""}">${shareCell(r.cpu, "cores", data.pool_requests_warn)}</td><td data-v="${r.memory?.requested_pct ?? ""}">${shareCell(r.memory, "GiB", data.pool_requests_warn)}</td>
        <td data-v="${r.pods ? r.pods.placed : ""}">${r.pods ? `${fmt(r.pods.placed)} pods${r.pods.max ? `<div class="muted" title="The most pods this node accepts">max ${fmt(r.pods.max)}</div>` : ""}` : "–"}</td>`}
      <td>kubelet ${esc(r.kubelet || "?")}${r.node_image ? `<div class="muted">${esc(r.node_image)}${r.node_image_age != null ? `<br>image ${r.node_image_age} days old` : ""}</div>` : ""}</td>
      <td class="nowrap" data-v="${r.age_days ?? ""}">${r.age_days != null ? `${r.age_days} days ago` : r.last_seen ? `seen ${esc(new Date(r.last_seen).toLocaleTimeString())}` : "–"}</td></tr>`).join("")}</tbody></table>`;
}

// Nodes' pages, from state.subPage: the tab (pools, then the nodes to look at), {list: "all"} every node, {pool} one
// pool and its nodes, {node} one node with what runs on it, its events and Azure's.
async function tabNodes(node, body) {
  const data = await exploreGet("nodes", node);
  if (!data.available) {
    body.innerHTML = `<div class="notice partial"><strong>The nodes couldn't be read.</strong> ${esc(data.reason || "")}
        ${data.fallback ? `<div class="muted">${esc(data.fallback)}</div>` : ""}</div>${pimSlot(node.id, "Azure Kubernetes Service RBAC Reader")}`;
    fillPimHints(body);
    return;
  }
  const rows = [...data.nodes].sort((a, b) => nodeRank(a) - nodeRank(b));  // stable: the server's pool and name order within
  const pools = data.pools || [];
  const sub = state.subPage || {};
  const page = sub.node ? "node" : sub.pool ? "pool" : sub.list === "all" ? "all" : "tab";
  const ctx = { node, data, rows, pools, sub, page, fromInsights: data.source === "container_insights",
    picked: page === "node" ? rows.find((r) => r.name === sub.node) : null,
    pool: page === "pool" ? pools.find((p) => p.pool === sub.pool) : null, filters: page === "all" || page === "pool" };
  const trail = nodesTrail(ctx);
  if (trail.length) setSubTitle(trail.at(-1).label);
  if (state.nodesCluster !== node.id) Object.assign(state, { nodesCluster: node.id, nodesFollowed: new Set(), nodesLast: null });
  if (ctx.picked) { state.nodesFollowed.add(ctx.picked.name); state.nodesLast = ctx.picked.name; }  // the lists mark it: ✓ followed
  body.innerHTML = nodesPageHtml(ctx, trail);
  ctx.draw = () => drawNodes(ctx);
  body.querySelector(".nodes-page").onclick = (event) => nodesPageClick(event, ctx);
  if (ctx.filters) {
    $("nodes-filter").addEventListener("input", ctx.draw);
    $("nodes-problems").addEventListener("change", ctx.draw);
  }
  ctx.draw();
  landOnSub(body);
  joinHostEvents(ctx);
  fillPimHints(body);
}

const nodesPoolLabel = (name) => `Pool - ${name}`;

function nodesTrail({ page, sub, picked }) {
  const crumb = (label, to) => ({ label, attr: `data-sub="${esc(JSON.stringify({ tab: "nodes", sub: to }))}"` });
  return page === "tab" ? [] : [crumb("Nodes", {}),
    ...(page === "all" ? [{ label: "All nodes" }] : page === "pool" ? [{ label: nodesPoolLabel(sub.pool) }]
      : [...(picked && picked.pool ? [crumb(nodesPoolLabel(picked.pool), { pool: picked.pool })] : []), { label: sub.node }])];
}

function nodesHeadHtml({ page, rows, pools, data, fromInsights, node, sub, pool, picked }) {
  if (page === "tab") return nodesTabHtml(rows, pools, data, fromInsights, node);
  if (page === "all") return `<h4>All ${fmt(rows.length)} nodes ${kubeHowButton("nodes-list")}</h4>`;
  if (page === "pool") {
    return pool ? `<h4>${esc(nodesPoolLabel(pool.pool))} ${kubeHowButton("nodes-pools")}</h4>${fromInsights ? "" : poolRuleHtml(data.pool_requests_warn)}
      <div>${poolsTable([pool], rows.some((r) => r.cpu && r.cpu.used_pct != null), data.pool_requests_warn)}</div><h4 id="pool-nodes">Its nodes</h4>`
      : `<p class="muted">No pool named <strong>${esc(sub.pool)}</strong> in this cluster now.</p>`;
  }
  return picked ? `<h4>${esc(picked.name)} ${pill(picked.status, NODE_PILL_TITLE)}</h4>`
    : `<p class="muted"><strong>${esc(sub.node)}</strong> isn't in this cluster now: a pool may have replaced it. Its events from Azure, if any, are on ${subLinkHtml("the Nodes tab", "nodes", {})}.</p>`;
}

function nodesPageHtml(ctx, trail) {
  const { page, data, fromInsights, filters, pool, picked } = ctx;
  return `<div class="nodes-page">${trail.length ? `<nav class="trail wl-trail" aria-label="Where you are in Nodes">${trailHtml(trail)}</nav>` : ""}
    ${fromInsights ? `<div class="notice partial">The Kubernetes API couldn't be reached (${esc(data.reason || "")}), so this is Container Insights'
      node inventory from the last 30 minutes: readiness, pool and versions, without capacity, conditions or taints.</div>` : ""}
    ${nodesHeadHtml(ctx)}
    ${filters ? `<div class="table-tools filters"><input id="nodes-filter" type="search" placeholder="Filter by node, pool, VM size, zone or version">
      <label class="inline"><input type="checkbox" id="nodes-problems"> only nodes to look at <span class="muted">(the node, a pod on it, its events or Azure's)</span></label></div>` : ""}
    ${page === "pool" && !pool ? "" : '<div id="nodes-table"></div>'}
    ${picked ? '<div id="node-page" class="node-page"></div>' : ""}
    ${page === "tab" ? "" : '<div id="nodes-host" class="hidden"></div>'}</div>`;
}

function drawNodes({ page, rows, sub, picked, filters, data, fromInsights }) {
  const box = $("nodes-table");
  if (!box) return;
  const words = filters ? $("nodes-filter").value.toLowerCase().split(/\s+/).filter(Boolean) : [];
  const only = filters && $("nodes-problems").checked;
  const shown = (page === "tab" ? rows.filter(nodeAttention) : page === "pool" ? rows.filter((r) => r.pool === sub.pool) : page === "node" ? (picked ? [picked] : []) : rows)
    .filter((r) => (!only || nodeAttention(r))
      && words.every((w) => `${r.name} ${r.pool} ${r.vm_size} ${r.zone} ${zoneText(r.zone)} ${r.kubelet} ${r.node_image || ""}`.toLowerCase().includes(w)));
  box.innerHTML = shown.length ? nodesTableHtml(shown, data, fromInsights)
    : page === "tab" ? `<p><span class="ok">✓ No node needs a look</span> <span class="muted">(its own state, the pods on it, its events and Azure's)</span></p>`
    : page === "node" ? "" : '<p class="muted">No node matches.</p>';
  if (picked) $("node-page").innerHTML = nodeDetailHtml(picked, data);
  else if (state.nodesLast && box.querySelector) markCameFrom(box, box.querySelector(`tr[data-node-name="${CSS.escape(state.nodesLast)}"]`));  // Back outlines it (router)
}

// A pod or workload on a node's page opens like it does on Workloads.
function nodesPageClick(event, { node, page, sub, draw }) {
  const pod = event.target.closest("[data-pod]"), workload = event.target.closest("[data-workload]"), logs = event.target.closest("[data-logs]");
  if (pod) return podDetailRow(pod, node.id, JSON.parse(pod.dataset.pod));
  if (workload) {  // its page on Workloads, the pods of this row outlined; Back returns to this node
    const row = workload.closest("tr");
    state.wlLanding = { from: state.subTitle || "Nodes", away: true,
      pods: row ? [...row.querySelectorAll("[data-pod]")].map((b) => JSON.parse(b.dataset.pod).pod) : [] };
    return openSub("workloads", { wl: wlKey(JSON.parse(workload.dataset.workload)) });
  }
  if (logs) return podLogsRow(logs, node.id, JSON.parse(logs.dataset.logs));
  const go = event.target.closest("[data-goto-nodes]");
  if (go) {
    const pick = JSON.parse(go.dataset.gotoNodes);
    if (page !== "pool" || pick.node || pick.pool !== sub.pool) return openSub("nodes", nodesSub(pick));
    $("nodes-problems").checked = !!pick.problems;  // this pool's page already: its list, just below
    draw();
    const list = $("pool-nodes").closest("section, .card") || $("pool-nodes");
    scrollUnderPinned(list);
    return spotlight(list);
  }
  if (event.target.closest("button, a, summary, input, label")) return;
  const tr = event.target.closest("tr[data-node-name]");
  if (tr && page !== "node") openSub("nodes", { node: tr.dataset.nodeName });
}

// Azure's events about the nodes' VMs are their own read: the page shows first, then they join it.
function joinHostEvents({ node, rows, data, page, draw }) {
  exploreGet("host-events", node).then((host) => {
    if (!$("nodes-host") || !state.exploreNode || state.exploreNode.id !== node.id) return;
    for (const r of rows) r.host = ((host.nodes || {})[r.name.toLowerCase()] || {}).events || [];
    data.host = host;
    if (page === "tab") $("nodes-host").outerHTML = hostSummaryHtml(host, rows);
    if (!rows.some((r) => r.host.length)) return;
    rows.sort((a, b) => nodeRank(a) - nodeRank(b));
    draw();
  }).catch((error) => {
    if (page === "tab" && $("nodes-host")) $("nodes-host").innerHTML = `Azure's own events about the nodes' virtual machines couldn't be read: ${esc(error.message)}`;
  });
}

// The Nodes tab itself: how the nodes are, Azure's events about them, the pools, then only the nodes to look at.
function nodesTabHtml(rows, pools, data, fromInsights, node) {
  const count = (f) => rows.filter(f).length;
  const notReady = count((r) => !r.ready), cordoned = count((r) => r.unschedulable), problems = count(nodeAttention);
  const podsNotReady = rows.reduce((n, r) => n + ((r.pods && r.pods.not_ready) || 0), 0), podNodes = count((r) => r.pods && r.pods.not_ready);
  return `<p><strong>${rows.length} node(s)</strong>${pools.length ? ` in ${pools.length} pool(s)` : ""} ·
      ${notReady ? `${pill("critical")} ${notReady} not ready` : podsNotReady ? "every node Ready" : '<span class="ok">✓ every node Ready</span>'}
      ${cordoned ? ` · ${pill("warning")} ${cordoned} cordoned` : ""}
      ${podsNotReady ? ` · ${pill("critical")} ${fmt(podsNotReady)} pod${podsNotReady === 1 ? "" : "s"} on them not ready (on ${podNodes} node${podNodes === 1 ? "" : "s"})` : ""}
      ${data.via ? `<br><span class="muted" title="${esc(`via ${data.via}`)}">read from the Kubernetes API</span>` : ""}</p>
    <div id="nodes-host">${loading("Reading Azure's own events about each node's virtual machine…")}</div>
    ${unreadableHtml(data.unreadable, node.id)}
    ${pools.length ? `<h4>Node pools ${kubeHowButton("nodes-pools")}</h4>${fromInsights ? "" : `<details class="explain-fold"><summary>What Reserved and Used mean</summary>${reservedExplainHtml()}</details>${poolRuleHtml(data.pool_requests_warn)}`}
      <div id="nodes-pools">${poolsTable(pools, rows.some((r) => r.cpu && r.cpu.used_pct != null), data.pool_requests_warn)}</div>
      <p class="muted">Click a pool's nodes for its page. Why a pool is flagged, the workloads reserving most of it and those using more memory than they reserve:
        <button type="button" class="link" data-glance="${esc(JSON.stringify({ tab: "workloads", sub: "capacity" }))}">Workloads › Capacity</button></p>` : ""}
    <h4>${problems ? `Nodes to look at (${fmt(problems)})` : "Nodes to look at"} ${kubeHowButton("nodes-list")}</h4>
    <div id="nodes-table"></div>
    <p>${subLinkHtml(`All ${fmt(rows.length)} nodes ›`, "nodes", { list: "all" }, { title: "Every node, with a filter" })}</p>`;
}

// ------------------------------------------------------------------ the cluster now (AKS Overview)
// Where to start on a cluster's page, ordered by impact: 1 nodes (a bad one takes every pod on it), 2 the pods,
// 3 room to grow. Counts only, each opening the tab that explains it. Shares the Nodes tab's read (one per refresh).
const NODE_PRESSURES = ["MemoryPressure", "DiskPressure", "PIDPressure"];
const STUCK_REASONS = /CrashLoopBackOff|ImagePullBackOff|ErrImagePull|CreateContainerConfigError|CreateContainerError/;

async function renderAksGlance(node) {
  const data = await exploreGet("nodes", node).catch((error) => ({ available: false, reason: error.message }));
  const box = $("aks-glance");
  if (!box || !state.exploreNode || state.exploreNode.id !== node.id) return;
  box.innerHTML = aksGlanceHtml(data);
  // What's critical in the strip is also in Needs attention, so the two never disagree.
  const slot = $("ov-cluster"), rows = aksCriticalRows(data);
  const attention = (list) => {
    if (!slot || !list.length) return;
    slot.insertAdjacentHTML("beforeend", list.map(([text, what, target, status = "critical"]) => `<div class="attn-row">${pill(status)}<div class="attn-text">
      <strong><button type="button" class="link" data-glance="${esc(JSON.stringify(target))}">${esc(text)}</button></strong>
      <div class="muted">${esc(what)}</div></div></div>`).join(""));
    signalsNoneNote();
  };
  const trouble = (status) => {  // pods named one by one: the first few, then how many more
    const found = rows.filter((r) => r[3] === status), more = found.length - FINDINGS_SHOWN;
    return [...found.slice(0, FINDINGS_SHOWN), ...(more > 0 ? [[`${fmt(more)} more like ${more === 1 ? "it" : "these"}`, "All on Workloads", { tab: "workloads", sub: "problems" }, status]] : [])];
  };
  attention([...rows.filter((r) => !r[3]), ...trouble("critical"), ...trouble("warning")]);
  const onWorkloads = rows.filter(([, , target]) => target.tab === "workloads").map(([, , , status = "critical"]) => ({ status }));
  setTabBadge("workloads", onWorkloads.length, badgeTone(onWorkloads), { nodeId: node.id, title: `${onWorkloads.length} thing${onWorkloads.length === 1 ? "" : "s"} wrong now on this tab` });
  // Azure's own events about the node VMs: their own read after the strip shows (the Nodes tab reuses it).
  const host = await exploreGet("host-events", node).catch((error) => ({ available: false, reason: error.message }));
  if (!$("aks-glance-host") || !state.exploreNode || state.exploreNode.id !== node.id) return;
  $("aks-glance-host").outerHTML = hostGlanceHtml(host);
  attention(hostCriticalRows(host));
}

// Nodes Azure will move off a failing server, with the date: what to act on before Azure restarts them.
const hostAheadNodes = (host) => Object.entries(host.nodes || {}).filter(([, v]) => !v.gone && v.events.some((e) => e.deadline && !e.deadline_passed));
function hostCriticalRows(host) {
  return hostAheadNodes(host).map(([name]) => [`Azure will move ${name} off a failing server`, "Azure's own events about the node's virtual machine",
    { tab: "nodes", node: name }]);
}

// The strip's row under Nodes: what Azure itself said about the node VMs (a failing host, a redeploy), replaced nodes too.
function hostGlanceHtml(host) {
  const row = (status, body) => `<div class="glance-row" id="aks-glance-host"><span class="glance-num"></span>${pill(status)}<strong>Node VMs</strong><span>${body}</span></div>`;
  if (!host.available) return row("unknown", `<span class="muted">Azure's events about the node virtual machines couldn't be read: ${esc(host.reason || "")}</span>`);
  const nodes = Object.entries(host.nodes || {}), ahead = hostAheadNodes(host);
  const other = nodes.filter(([, v]) => !v.gone).length - ahead.length, gone = nodes.filter(([, v]) => v.gone).length;
  const go = (tone, text, target) => `<button type="button" class="link glance-n txt-${tone}" data-glance="${esc(JSON.stringify(target))}">${text}</button>`;
  const items = [
    ...ahead.map(([name, v]) => go("critical", `Azure moves <strong>${esc(name)}</strong> off a failing server by ${dueHtml(v.events.find((e) => e.deadline && !e.deadline_passed).deadline)}`,
      { tab: "nodes", node: name })),
    other > 0 && go("warning", `${fmt(other)} node${other === 1 ? "" : "s"} Azure reported problems with`, { tab: "nodes", problems: true }),
    gone > 0 && go("warning", `${fmt(gone)} node${gone === 1 ? "" : "s"} replaced after Azure's events`, { tab: "nodes" }),
  ].filter(Boolean);
  const when = ` <span class="muted">· from Azure, last ${fmt(host.days || 30)} days${host.failed ? ` · ${fmt(host.failed)} node${host.failed === 1 ? "" : "s"} couldn't be read` : ""}</span>`;
  if (!items.length) return row(host.failed ? "unknown" : "healthy", `${host.failed ? '<span class="muted">Azure reported no problem for the nodes read</span>'
    : '<span class="ok">✓ Azure reported no problem with any node\'s virtual machine</span>'}${when}`);
  return row(ahead.length ? "critical" : "warning", `${items.join(" · ")}${when}`);
}

// The strip's critical counts, then the pods in trouble by name (red at a limit, yellow when the HPA's average hides
// them), as Needs attention rows: [text, from where, the tab that explains it, the colour of a named one].
function aksCriticalRows(data) {
  if (!data.available || data.source !== "kubernetes") return [];
  const rows = data.nodes || [], pods = clusterPods(data);
  const notReadyNodes = rows.filter((r) => !r.ready).length;
  const notReady = pods.filter(podNotReady).length;
  const pending = pods.filter((p) => p.phase === "Pending").length, stuck = pods.filter((p) => STUCK_REASONS.test(p.reason || "")).length;
  const from = "The cluster now, from the Kubernetes API";
  return [
    notReadyNodes && [`${fmt(notReadyNodes)} of ${fmt(rows.length)} nodes not ready`, from, { tab: "nodes", problems: true }],
    notReady && [`${fmt(notReady)} of ${fmt(pods.length)} pods not ready`, from, { tab: "workloads", sub: "problems" }],
    pending && [`${fmt(pending)} pod${pending === 1 ? "" : "s"} Pending (not placed or not started)`, from, { tab: "workloads", sub: "problems" }],
    stuck && [`${fmt(stuck)} pod${stuck === 1 ? "" : "s"} crash-looping or unable to start`, from, { tab: "workloads", sub: "problems" }],
    ...(data.pod_trouble || []).map((f) => [`${f.namespace} / ${f.workload.split("/")[1]}: ${f.problem}`, f.why, { tab: "workloads", sub: "problems" },
      SEVERITY_STATUS[f.severity]]),
  ].filter(Boolean);
}

const HOST_GLANCE_LOADING = '<div class="glance-row" id="aks-glance-host"><span class="glance-num"></span><span></span><strong>Node VMs</strong><span class="muted">reading Azure\'s own events about them…</span></div>';
function aksGlanceHtml(data) {
  const head = '<h4>The cluster now <span class="muted">· start here: nodes first, since a bad node takes every pod on it</span></h4>';
  if (!data.available) return `${head}<p class="muted">The nodes couldn't be read: ${esc(data.reason || "")} The Nodes and Workloads tabs say what's missing and the role it needs.</p>${HOST_GLANCE_LOADING}`;
  const rows = data.nodes || [], api = data.source === "kubernetes", warn = data.pool_requests_warn, pools = data.pools || [];
  const count = (f) => rows.filter(f).length;
  const go = (n, tone, text, target) => (n ? `<button type="button" class="link glance-n txt-${tone}" data-glance="${esc(JSON.stringify(target))}">${fmt(n)} ${text}</button>` : "");
  const line = (num, title, items, fine, more = "") => {
    const shown = items.filter(([html]) => html);
    const worst = shown.some(([, tone]) => tone === "critical") ? "critical" : shown.length ? "warning" : "healthy";
    return `<div class="glance-row"><span class="glance-num">${num}</span>${pill(worst)}<strong>${title}</strong>
      <span>${shown.length ? shown.map(([html]) => html).join(" · ") : `<span class="ok">✓ ${fine}</span>`}${more}</span></div>`;
  };
  const toNodes = { tab: "nodes", problems: true };
  const nodesLine = line("1", "Nodes", [
    [go(count((r) => !r.ready), "critical", `of ${fmt(rows.length)} not ready`, toNodes), "critical"],
    [go(count((r) => r.problems.some((p) => NODE_PRESSURES.includes(p))), "warning", "under memory, disk or process pressure", toNodes), "warning"],
    [go(count((r) => r.unschedulable), "warning", "cordoned (no new pods)", toNodes), "warning"],
    [go(count((r) => (r.events || []).length), "warning", `with warning events, last ${esc(hoursText(data.events_hours || 1))}`, toNodes), "warning"],
  ], `${fmt(rows.length)} node${rows.length === 1 ? "" : "s"}, all ready, no pressure`) + HOST_GLANCE_LOADING;
  if (!api) {
    const why = `<span class="muted">needs the Kubernetes API, which couldn't be reached${data.reason ? `: ${esc(data.reason)}` : ""}</span>`;
    return `${head}${nodesLine}<div class="glance-row"><span class="glance-num">2</span><span></span><strong>Pods</strong>${why}</div>
      <div class="glance-row"><span class="glance-num">3</span><span></span><strong>Capacity</strong>${why}</div>`;
  }
  const pods = clusterPods(data);
  const notReady = pods.filter(podNotReady).length, onNodes = count((r) => r.pods && r.pods.not_ready);
  const inTrouble = (severity) => new Set((data.pod_trouble || []).filter((f) => f.severity === severity).map((f) => `${f.namespace}/${f.workload}`)).size;
  const full = inTrouble("HIGH"), hot = inTrouble("MEDIUM"), toProblems = { tab: "workloads", sub: "problems" };
  const podsLine = line("2", "Pods", [
    [go(notReady, "critical", `of ${fmt(pods.length)} not ready`, toProblems)
      + (onNodes ? ` <button type="button" class="link muted" data-glance="${esc(JSON.stringify(toNodes))}">on ${fmt(onNodes)} node${onNodes === 1 ? "" : "s"} ›</button>` : ""), "critical"],
    [go(pods.filter((p) => p.phase === "Pending").length, "critical", "Pending (not placed or not started)", toProblems), "critical"],
    [go(pods.filter((p) => STUCK_REASONS.test(p.reason || "")).length, "critical", "crash-looping or can't start", toProblems), "critical"],
    [go(full, "critical", `workload${full === 1 ? "" : "s"} with pods at their CPU or memory limit`, toProblems), "critical"],
    [go(hot, "warning", `workload${hot === 1 ? "" : "s"} with a pod far busier than the rest, which the HPA won't act on`, toProblems), "warning"],
  ], `${fmt(pods.length)} pod${pods.length === 1 ? "" : "s"}, all ready`);
  const toPools = { tab: "workloads", sub: "capacity" };
  const overMemory = overMemoryRows(data.pool_workloads).length;
  const capacityLine = line("3", "Capacity", [
    [go(poolsPastRule(pools, warn).length, "warning", `pool${poolsPastRule(pools, warn).length === 1 ? "" : "s"} over ${Math.round(100 * (warn || 0.8))}% reserved`, toPools), "warning"],
    [go(pools.filter(poolAtMax).length, "warning", "at the autoscaler's maximum", toPools), "warning"],
    [go(overMemory, "warning", overMemory === 1 ? "workload using more memory than it reserves" : "workloads using more memory than they reserve", toPools), "warning"],
  ], `${fmt(pools.length)} pool${pools.length === 1 ? "" : "s"} with room to grow`,
    ` <span class="muted">· HPAs: <button type="button" class="link" data-glance="${esc(JSON.stringify({ tab: "workloads", sub: "memory" }))}">Workloads › Memory &amp; scaling</button></span>`);
  return `${head}${nodesLine}${podsLine}${capacityLine}<p class="muted glance-note">Now, from the Kubernetes API. Click a count for the details; the tab's ↻ reads it again.</p>`;
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-glance]");
  const id = button && state.exploreNode && state.exploreNode.id;
  if (!id) return;
  const target = JSON.parse(button.dataset.glance);
  if (target.tab === "workloads") stored.set("ahc.aksSub", target.sub === "problems" ? null : target.sub);
  state.subLanding = true;
  showDetail(id, target.tab, { push: true, sub: target.tab === "nodes" ? nodesSub(target) : {} });
});

// A node opened: what runs on it (not serving first), what Kubernetes said about it and its pods, then its own state.
function nodeDetailHtml(r, data = {}) {
  const facts = [["OS image", r.os_image], ["Kernel", r.kernel], ["Container runtime", r.runtime], ["Node image", r.node_image]]
    .filter(([, v]) => v);
  return `${r.pod_list ? nodePodsHtml(r.pod_list, data.leftover_hours || 24) : ""}
    ${r.events ? nodeEventsHtml(r.events, data) : ""}
    ${r.host && r.host.length ? nodeHostHtml(r.host, data.host) : ""}
    ${r.conditions && r.conditions.length ? `<h5>Conditions</h5>${table(["Condition", "Status", "Reason", "Message"], r.conditions.map((c) => [
      c.type, markup((c.type === "Ready" ? c.status === "True" : c.status !== "True") ? '<span class="ok">' + esc(c.status) + "</span>" : `<span class="txt-critical">${esc(c.status)}</span>`),
      c.reason, c.message]))}` : ""}
    <h5>The node</h5><div class="node-facts">${facts.map(([k, v]) => `<div><span class="muted">${esc(k)}</span> ${esc(v)}</div>`).join("")}</div>
    ${r.taints && r.taints.length ? `<div><span class="muted">Taints</span> ${r.taints.map((t) => `<code>${esc(t)}</code>`).join(" ")}</div>` : ""}`;
}

// Azure's redeploy date: the date itself, then how far off ("30 Nov 2026, 7:14 a.m. (in 24 h)").
const dueHtml = (iso) => `<span title="${esc(iso)}">${esc(new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }))}</span> <span class="muted">(${esc(ago(iso))})</span>`;

// The node's line in the list: Azure's latest event about its VM, and the redeploy date when Azure gave one.
function hostStateHtml(r) {
  const first = (r.host || [])[0];
  if (!first) return "";
  const ahead = first.deadline && !first.deadline_passed;
  return `<div class="${ahead ? "txt-critical" : "txt-warning"}" title="An event Azure itself raised about this node's virtual machine">Azure: ${esc(first.title)}${
    r.host.length > 1 ? ` <span class="muted">+${r.host.length - 1} more from Azure</span>` : ""}${ahead ? `<br>Azure moves it to another server by ${dueHtml(first.deadline)}` : ""}</div>`;
}

// Above the list: what Azure said about the nodes' VMs over aks.host_events_days (or that it said nothing), the nodes
// already removed it said something about, and each pool's scale set with its health day by day (vmss.js).
function hostSummaryHtml(host, rows) {
  const how = kubeHowButton("nodes-host"), days = `last ${fmt(host.days || 30)} days`;
  if (!host.available) return `<div id="nodes-host"><p class="muted">Azure's own events about the nodes' virtual machines couldn't be read: ${esc(host.reason || "")} ${how}</p></div>`;
  const hit = rows.filter((r) => r.host && r.host.length), ahead = hit.filter(hostAhead);
  const gone = Object.entries(host.nodes || {}).filter(([, v]) => v.gone);
  const gaps = host.failed ? ` <span class="txt-warning">· ${fmt(host.failed)} node${host.failed === 1 ? "" : "s"} couldn't be read${host.errors && host.errors.length ? `: ${esc(host.errors[0])}` : ""}</span>` : "";
  const change = settingLink("aks.host_events_days", "change");
  const extra = goneNodesHtml(gone) + poolHealthHtml(host.scale_sets || [], host.days || 30);
  let line;
  if (!hit.length && !gone.length && host.failed) line = `<p class="muted">Azure reported no problem for the ${fmt((host.read || 0) - host.failed)} node${
    (host.read || 0) - host.failed === 1 ? "" : "s"} read (${esc(days)} · ${change})${gaps} ${how}</p>`;
  else if (!hit.length && !gone.length) line = `<p><span class="ok">✓ Azure reported no problem with any node's virtual machine</span> <span class="muted">(${esc(days)} · ${change})</span> ${how}</p>`;
  else if (!hit.length) line = `<p>${pill("warning")} <strong>Azure reported problems only with nodes that are gone now</strong> <span class="muted">(${esc(days)} · ${change})</span>${gaps} ${how}</p>`;
  else line = `<p>${pill(ahead.length ? "critical" : "warning")} <strong>Azure reported problems with ${hit.length === 1 ? "1 node's virtual machine" : `${fmt(hit.length)} nodes' virtual machines`}</strong>
    <span class="muted">(${esc(days)} · ${change})</span>${gaps} ${how}${ahead.map((r) => `<br><span class="txt-critical">Azure asks for <strong>${esc(r.name)}</strong> to be moved off its server by
    ${dueHtml(r.host.find((e) => e.deadline && !e.deadline_passed).deadline)}</span>`).join("")}
    <br><span class="muted">Click a node to read Azure's message. These come from Azure, not from anyone on your team.</span></p>`;
  return `<div id="nodes-host">${line}${extra}</div>`;
}

// Nodes removed since (a pool replaced them, often after the very events Azure raised): not in the list, so here.
function goneNodesHtml(gone) {
  if (!gone.length) return "";
  return `<details class="nodes-gone"><summary>${pill("warning")} ${gone.length === 1 ? "1 node that is gone now" : `${fmt(gone.length)} nodes that are gone now`} had
    events from Azure: ${gone.map(([name]) => `<strong>${esc(name)}</strong>`).join(", ")} <span class="muted">(click to read them)</span></summary>
    ${gone.map(([name, v]) => `<h5>${esc(name)} <span class="muted">· removed from the cluster since</span></h5>${azureEventsTable(v.events)}`).join("")}</details>`;
}

// Azure's events about the node's VM: a failing physical server, a redeploy, host maintenance. Azure's own words.
function nodeHostHtml(events, host = {}) {
  const ahead = events.find((e) => e.deadline && !e.deadline_passed);
  return `<h5>Azure's events about this node's virtual machine <span class="muted">· last ${fmt(host.days || 30)} days</span> ${kubeHowButton("nodes-host")}</h5>
    <p class="muted">Azure raised these itself (cause: platform). ${ahead ? `When Azure gives a date, it moves the virtual machine to another
      server by then on its own, and the node restarts with every pod on it. Moving the pods off first (drain the node, then let the pool
      replace it) avoids that restart.` : "Each row is one kind of event, with how many times it happened."}</p>
    ${azureEventsTable(events)}`;
}

// Azure's own events about one VM (vmss.platform_host_events rows), one row per kind; also a scale set's instances.
const longText = (text) => (text.length > 160 ? `<span title="${esc(text)}">${esc(text.slice(0, 160))}…</span>` : esc(text) || "–");
const azureEventsTable = (events) => table(["Last", "What Azure reported", "Times", "Since", "Health after", "Redeploy by", "Azure's message"],
  events.map((e) => [markup(agoHtml(e.last)), e.title, markup(fmt(e.count)), markup(agoHtml(e.first)), e.health || "–",
    markup(e.deadline ? `<span class="${e.deadline_passed ? "muted" : "txt-critical"}">${dueHtml(e.deadline)}</span>` : "–"),
    markup(longText(e.details || ""))]), "node-host");

// The pods on a node: those not serving listed, the ready ones folded behind one line (a node can hold 250).
function nodePodsHtml(pods, leftoverHours) {
  const cols = ["Namespace", "Pod", "Status", "Ready", "Restarts", "Since", "Workload"];
  const row = (p) => [p.namespace, markup(podButton(p.namespace, p.pod)), markup(podStatusHtml(p, leftoverHours)),
    markup(`<span data-v="${p.containers ? p.ready / p.containers : 1}">${fmt(p.ready)}/${fmt(p.containers)}</span>`), markup(fmt(p.restarts)),
    markup(seen(p.since)), markup(p.workload ? workloadButton(p.namespace, p.workload) : esc(p.owner) || '<span class="muted">none</span>')];
  const bad = pods.filter(podNotReady), fine = pods.filter((p) => !podNotReady(p));
  const head = `<h5>Pods on this node <span class="muted">${fmt(pods.length)}</span>${bad.length
    ? ` <span class="txt-critical">· ${fmt(bad.length)} not ready</span>` : pods.length ? ' <span class="ok">· all ready</span>' : ""}</h5>`;
  if (!pods.length) return `${head}<p class="muted">No pods run on it.</p>`;
  const rest = fine.length ? `<details class="more"><summary>${fmt(fine.length)} ${bad.length ? "other pods, ready" : "pods, all ready"}</summary>${table(cols, fine.map(row), "node-pods")}</details>` : "";
  return `${head}${bad.length ? table(cols, bad.map(row), "node-pods-bad") : ""}${rest}`;
}

// Warning events about the node itself and the pods on it, newest first (Kubernetes keeps them about an hour).
function nodeEventsHtml(events, data) {
  const span = hoursText(data.events_hours || 1);
  const head = `<h5>Warning events <span class="muted">· the node's and its pods', last ${esc(span)}</span></h5>`;
  if (data.events_error) return `${head}<p class="muted">The events couldn't be read: ${esc(data.events_error)}</p>`;
  if (!events.length) return `${head}<p class="muted">None.</p>`;
  return head + table(["Last seen", "Reason", "About", "Count", "Message"], events.map((e) => [
    markup(e.Last ? invTime(e.Last) : "–"), e.Reason,
    markup(e.ObjectKind === "Node" ? '<span class="muted">this node</span>' : `${podButton(e.Namespace, e.Object)} <span class="muted">${esc(e.Namespace)}</span>`),
    markup(fmt(e.Count)), (e.Message || "").slice(0, 200)]), "node-events");
}

// The Kubernetes lists a read couldn't get and what that leaves out, so a gap never reads as "healthy" (Workloads, Nodes).
function unreadableHtml(unreadable, resourceId) {
  if (!unreadable || !unreadable.length) return "";
  return `<div class="notice partial"><strong>Not everything was readable, so some checks didn't run</strong>
        (missing here doesn't mean healthy):<ul>${unreadable.map((u) => `<li><code>${esc(u.list)}</code>: ${esc(u.effect)}.
          <span class="muted">${esc(u.reason)}</span></li>`).join("")}</ul>${esc(PIM_TIP)}${pimSlot(resourceId, "Azure Kubernetes Service RBAC Reader")}</div>`;
}

// The kubectl behind each Workloads and Nodes section: one list, so the ⓘ next to a section and the kubectl tab agree.
const NOT_RUNNING = "kubectl get pods -A --field-selector=status.phase!=Running,status.phase!=Succeeded";
const KUBE_HOW = {
  platform: { title: "Pods by phase", from: "Azure platform metric kube_pod_status_phase, last 15 min. Closest kubectl:",
    cmd: "kubectl get pods -A --no-headers | awk '{print $4}' | sort | uniq -c" },
  "ci-not-running": { title: "Pods not running (Container Insights)", from: "Container Insights (KubePodInventory, last 15 min). Closest kubectl:", cmd: NOT_RUNNING },
  "ci-hot": { title: "Containers near their limits", from: "Container Insights (Perf, last 15 min). Now, and the limits to compare with:",
    cmd: String.raw`kubectl top pods -A --containers
kubectl get pods -A -o custom-columns='NS:.metadata.namespace,POD:.metadata.name,CPU_LIMIT:.spec.containers[*].resources.limits.cpu,MEM_LIMIT:.spec.containers[*].resources.limits.memory'` },
  "ci-restarts": { title: "Restarts", from: "Container Insights (last hour). kubectl's RESTARTS counts since the pod started:",
    cmd: "kubectl get pods -A --sort-by='.status.containerStatuses[0].restartCount'" },
  "ci-oom": { title: "OOMKilled", from: "Container Insights: each kill's pod and node (KubePodInventory), the kernel's message (KubeEvents OOMKilling on the node: \"Memory cgroup\" is the container's limit, \"Out of memory\" the node) and memory just before (Perf). With kubectl:",
    cmd: String.raw`kubectl get pods -A -o jsonpath='{range .items[*]}{.metadata.namespace}{"/"}{.metadata.name}{"\t"}{.spec.nodeName}{"\t"}{.status.containerStatuses[*].lastState.terminated.reason}{"\t"}{.status.containerStatuses[*].lastState.terminated.finishedAt}{"\n"}{end}' | grep OOMKilled
kubectl get events -A --field-selector reason=OOMKilling
kubectl logs -n <namespace> <pod> -c <container> --previous` },
  "ci-events": { title: "Warning events", from: "Container Insights (KubeEvents, last hour). Kubernetes keeps events about an hour:",
    cmd: "kubectl get events -A --field-selector type=Warning --sort-by=.lastTimestamp" },
  "k-not-running": { title: "Pods not running", from: "Kubernetes API, the pod list. The same with kubectl:", cmd: `${NOT_RUNNING} -o wide` },
  "k-now": { title: "Happening now", from: "Kubernetes API: pods, HPAs and nodes, with live usage from metrics-server:",
    cmd: "kubectl get pods -A | grep -vE 'Running|Completed'\nkubectl get hpa -A\nkubectl top pods -A --containers\nkubectl get nodes" },
  "k-workloads": { title: "All workloads", from: "Kubernetes API: Deployments, StatefulSets, DaemonSets, CronJobs, Jobs, pods, HPAs and ReplicaSets:",
    cmd: "kubectl get deploy,sts,ds,cronjob,job -A\nkubectl get pods -A -o wide\nkubectl get hpa -A\nkubectl describe deploy -n <namespace> <name>" },
  "k-pools": { title: "Node pools", from: "Allocatable and reserved (Requests): each node's Allocated resources. Used now: metrics-server.",
    cmd: "kubectl get nodes -L kubernetes.azure.com/agentpool\nkubectl describe nodes | grep -A 8 'Allocated resources'\nkubectl top nodes" },
  "k-config": { title: "Configuration risks", from: "Kubernetes API: replicas, requests and limits, PodDisruptionBudgets:",
    cmd: String.raw`kubectl get deploy,sts -A -o custom-columns='NS:.metadata.namespace,NAME:.metadata.name,REPLICAS:.spec.replicas'
kubectl get pods -A -o custom-columns='NS:.metadata.namespace,POD:.metadata.name,CPU_REQ:.spec.containers[*].resources.requests.cpu,MEM_REQ:.spec.containers[*].resources.requests.memory,MEM_LIMIT:.spec.containers[*].resources.limits.memory'
kubectl get pdb -A` },
  "nodes-pools": { title: "Node pools (Nodes tab)", from: "Reserved is a node's Allocated resources → Requests (what pods claim); used now is kubectl top:",
    cmd: "kubectl describe nodes | grep -A 8 'Allocated resources'\nkubectl top nodes" },
  "nodes-host": { title: "Azure's events about the node VMs (Nodes tab)", from: "Azure Activity Log: Resource Health events with cause PlatformInitiated, read per node VM over aks.host_events_days. With the Azure CLI:",
    cmd: String.raw`az vmss list-instances -g <node resource group> -n <scale set> --query "[].{node:osProfile.computerName, id:id}" -o table
az monitor activity-log list --resource-id <instance id> --offset 30d --query "[?category.value=='ResourceHealth' && properties.cause=='PlatformInitiated'].{when:eventTimestamp, what:properties.title, message:properties.details}" -o table` },
  "nodes-list": { title: "Nodes", from: "Kubernetes API, the node list:",
    cmd: "kubectl get nodes -o wide -L kubernetes.azure.com/agentpool,topology.kubernetes.io/zone,node.kubernetes.io/instance-type\nkubectl describe node <node>" },
};
// Pods & events' parts explain themselves with the source lists they merge (kubectl first, the closest one).
const EV_HOW = { "ev-not-running": "k-not-running", "ev-oom": "ci-oom", "ev-restarts": "ci-restarts", "ev-hot": "ci-hot", "ev-events": "ci-events" };
for (const [key, from] of Object.entries(EV_HOW)) Object.defineProperty(KUBE_HOW, key, { value: KUBE_HOW[from], enumerable: false });

// ⓘ for a section: a KUBE_HOW key, or its own { from, cmd, note } (commands with the real names filled in).
const kubeHowButton = (key, own = null) => `<button type="button" class="kube-info" data-kube-how="${esc(key)}"${own
  ? ` data-kube-from="${esc(own.from)}" data-kube-cmd="${esc(own.cmd)}" data-kube-note="${esc(own.note || "")}"` : ""} title="How to see this with kubectl" aria-label="How to see this with kubectl">ⓘ</button>`;
const SYSTEM_NOTE = "The console leaves system namespaces out of <em>All namespaces</em> unless you pick one, or <em>All namespaces, including system</em>; <code>-A</code> shows every namespace, <code>-n &lt;namespace&gt;</code> one. The kubectl tab has the rest.";

// ⓘ opens the command under its heading (and never toggles the fold it sits in).
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-kube-how]");
  if (!button) return;
  event.preventDefault();
  const anchor = button.closest("summary, h4, h5") || button;
  const next = anchor.nextElementSibling;
  if (next && next.classList.contains("kube-how")) { next.remove(); return; }
  const own = button.dataset.kubeCmd !== undefined, how = own ? { from: button.dataset.kubeFrom, cmd: button.dataset.kubeCmd } : KUBE_HOW[button.dataset.kubeHow];
  anchor.insertAdjacentHTML("afterend", `<div class="kube-how"><p class="muted">${esc(how.from)}</p>${cmdHtml(how.cmd)}
    <p class="muted">${own ? esc(button.dataset.kubeNote) : SYSTEM_NOTE}</p></div>`);
  const part = button.closest("details");
  if (part) part.open = true;
});

// Kubectl tab: commands to run in your own terminal, this cluster's name, group and subscription filled in.
async function tabKubectl(node) {
  const names = kubectlNames(node), { az, sub } = names;
  return `<p class="muted">Commands to run in your own terminal: the console only reads, never changes the cluster. Replace
      <code>&lt;namespace&gt;</code>, <code>&lt;pod&gt;</code>, <code>&lt;deployment&gt;</code>, <code>&lt;node&gt;</code> and the like;
      this cluster's name, group and subscription are filled in. Handy everywhere: <code>-o wide</code> (more columns),
      <code>-o yaml</code> (everything), <code>-l app=web</code> (by label), <code>-w</code> (watch for changes).</p>
    <div class="list-tools aks-tools"><button type="button" class="link" data-aks-parts="open">Expand all</button> · <button type="button" class="link" data-aks-parts="close">Collapse all</button></div>
    ${kubectlPart("1. Connect", "once per cluster", kubectlSteps("connect", [
      ["Get the credentials", `az aks get-credentials ${az} --subscription ${sub}`, "Adds the cluster to ~/.kube/config and makes it the current context."],
      ["Sign in with your Entra ID", "kubelogin convert-kubeconfig -l azurecli", "Clusters with Entra ID: reuse your az login (and the PIM roles you activated)."],
      ["Check where you are", "kubectl config current-context\nkubectl config get-contexts", "Before anything else: is this the cluster you mean?"],
      ["Switch cluster", "kubectl config use-context <context>", "Several clusters in your kubeconfig: pick one."],
      ["What you're allowed to do", "kubectl auth can-i --list\nkubectl auth can-i delete pods -n <namespace>", "Your role in this cluster: read only, or more."],
      ["A private API server", `az aks command invoke ${az} --command "kubectl get pods -A"`, "No network path to a private cluster: Azure runs the command for you (in a short-lived pod in the cluster)."]]), true)}
    ${kubectlPart("2. What the console shows", "the same as the ⓘ on Workloads and Nodes",
      table(["Section", "Command", "Where the console reads it"], Object.values(KUBE_HOW).map((h) => [h.title, markup(cmdHtml(h.cmd)), h.from]), "kubectl-how"), true)}
    ${kubectlLookParts()}
    ${kubectlMoreParts(names)}
    ${kubectlChangesPart(names)}`;
}

function kubectlNames(node) {
  const sub = shellArg(node.id.split("/")[2]), rg = shellArg(node.resource_group), name = shellArg(node.name);
  return { sub, az: `--resource-group ${rg} --name ${name}`, pools: `--resource-group ${rg} --cluster-name ${name}` };
}

const kubectlSteps = (key, rows) => table(["What", "Command", "When"], rows.map(([what, cmd, when]) => [what, markup(cmdHtml(cmd)), when]), `kubectl-${key}`);

// One folding part; open or closed as the reader last left it.
function kubectlPart(title, note, html, open = false) {
  const key = `kubectl-${title.split(".")[0]}`, kept = stored.json("ahc.aksParts", {})[key];
  return `<details class="aks-part kubectl-part" data-part="${key}" data-default="${open ? 1 : 0}" ${(kept ?? open) ? "open" : ""}><summary><strong>${esc(title)}</strong>
    ${note ? `<span class="muted">${esc(note)}</span>` : ""}</summary>${html}</details>`;
}

// Reading: finding your way around, then one workload up close.
function kubectlLookParts() {
  return `${kubectlPart("3. Find your way", "", kubectlSteps("find", [
      ["Namespaces", "kubectl get namespaces", "Where workloads live; most commands take -n <namespace>, or -A for all."],
      ["Everything in a namespace", "kubectl get all -n <namespace>", "Deployments, ReplicaSets, pods, services at once."],
      ["Which images run where", String.raw`kubectl get pods -A -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.metadata.name}{"\t"}{.spec.containers[*].image}{"\n"}{end}'`, "The image:tag behind each pod, e.g. to match a vulnerability."],
      ["Pods on one node", "kubectl get pods -A -o wide --field-selector spec.nodeName=<node>", "What a node problem affects."],
      ["Labels", "kubectl get pods -n <namespace> --show-labels", "The labels services, HPAs and selectors use."],
      ["Watch a rollout or a fix", "kubectl get pods -n <namespace> -w", "Live: pods appearing, getting ready, restarting."],
      ["What a field means", "kubectl explain deployment.spec.strategy\nkubectl api-resources", "The built-in docs for any field, and every resource type the cluster has."]]))}
    ${kubectlPart("4. Look closer at one workload", "", kubectlSteps("closer", [
      ["Why a pod is failing", "kubectl describe pod -n <namespace> <pod>", "Events at the bottom: scheduling, image pulls, probes, OOMKilled."],
      ["Its logs", "kubectl logs -n <namespace> <pod> --all-containers --tail=200", "What the app wrote. Add -f to follow, --since=1h for a window."],
      ["Logs before the last restart", "kubectl logs -n <namespace> <pod> --previous", "A crash loop: the run that crashed, not the new one."],
      ["Logs of every pod of a workload", "kubectl logs -n <namespace> -l app=<label> --all-containers --tail=50 --prefix", "Every replica at once, each line prefixed with its pod (the label from --show-labels)."],
      ["Events for one pod", "kubectl get events -n <namespace> --field-selector involvedObject.name=<pod>", "Only this pod's events."],
      ["A deployment's state", "kubectl describe deploy -n <namespace> <deployment>\nkubectl rollout status deploy -n <namespace> <deployment>", "Ready replicas, the rollout in progress, its conditions."],
      ["Its rollout history", "kubectl rollout history deploy -n <namespace> <deployment>", "Which revision runs, before an undo."],
      ["Usage against requests", "kubectl top pod -n <namespace> <pod> --containers\nkubectl get pod -n <namespace> <pod> -o jsonpath='{.spec.containers[*].resources}'", "Near its limit, or reserving far more than it uses?"],
      ["Why it won't scale", "kubectl describe hpa -n <namespace> <name>", "The HPA's events: missing metrics, at its max, no requests set."],
      ["One node", "kubectl describe node <node>", "Conditions (pressure, NotReady), taints, Allocated resources, the pods on it."],
      ["Cluster autoscaler", "kubectl get configmap -n kube-system cluster-autoscaler-status -o yaml", "Why nodes were or weren't added or removed."]]))}`;
}

// Network, config, jobs, debugging and the cluster as Azure sees it.
function kubectlMoreParts({ az, pools, sub }) {
  return `${kubectlPart("5. Network", "", kubectlSteps("network", [
      ["Services and their pods", "kubectl get svc -n <namespace>\nkubectl get endpointslices -n <namespace>", "A service with no endpoints has no ready pod behind it: traffic goes nowhere."],
      ["Ingress", "kubectl get ingress -A\nkubectl describe ingress -n <namespace> <name>", "Hosts, paths and the service each sends to."],
      ["Network policies", "kubectl get networkpolicy -A", "Rules that may block traffic between pods."],
      ["Reach a service from your machine", "kubectl port-forward -n <namespace> svc/<service> 8080:80", "Then open http://localhost:8080: tests the app without the ingress or load balancer."],
      ["DNS and reachability from inside", "kubectl run tmp-net -n <namespace> --rm -it --restart=Never --image=busybox:1.36 -- nslookup <service>.<namespace>.svc.cluster.local", "Starts a temporary pod (removed on exit): does the name resolve inside the cluster?"]]))}
    ${kubectlPart("6. Config, secrets and storage", "", kubectlSteps("config", [
      ["ConfigMaps", "kubectl get configmap -n <namespace>\nkubectl describe configmap -n <namespace> <name>", "Settings mounted into pods or set as environment."],
      ["Secrets (names only)", "kubectl get secrets -n <namespace>", "Which exist. -o yaml shows their values (base64 is not encryption): treat that output as secret."],
      ["Environment of a deployment", "kubectl set env deploy/<deployment> -n <namespace> --list", "Reads the variables; with --list it changes nothing."],
      ["Volumes", "kubectl get pvc -A\nkubectl get pv\nkubectl get storageclass", "A Pending claim keeps its pod Pending: describe it for the reason."]]))}
    ${kubectlPart("7. Jobs and CronJobs", "", kubectlSteps("jobs", [
      ["List them", "kubectl get cronjobs,jobs -A", "Schedules, the last run, and whether runs succeeded."],
      ["A job's logs", "kubectl logs -n <namespace> job/<job>", "What a run printed."],
      ["Why a job failed", "kubectl describe job -n <namespace> <job>", "Backoff limit, deadlines, the failed pods."]]))}
    ${kubectlPart("8. Debug inside a container", "these can change what runs: use with care", kubectlSteps("debug", [
      ["A shell in the container", "kubectl exec -it -n <namespace> <pod> -c <container> -- sh", "Look at files, env and the network from where the app runs."],
      ["A debug container next to it", "kubectl debug -it -n <namespace> <pod> --image=busybox:1.36 --target=<container>", "Images without a shell: adds a temporary container sharing its processes."],
      ["On a node", "kubectl debug node/<node> -it --image=mcr.microsoft.com/cbl-mariner/busybox:2.0", "A shell on the node (host files under /host). Delete the debug pod afterwards."]]))}
    ${kubectlPart("9. The cluster in Azure (az)", "", kubectlSteps("azure", [
      ["The cluster", `az aks show ${az} --subscription ${sub} -o table`, "Version, provisioning and power state, as Azure sees it."],
      ["Node pools", `az aks nodepool list ${pools} --subscription ${sub} -o table`, "Size, count, autoscaler min/max, version per pool."],
      ["Upgrades available", `az aks get-upgrades ${az} --subscription ${sub} -o table`, "Which Kubernetes versions you can move to."],
      ["Can it pull from a registry", `az aks check-acr ${az} --subscription ${sub} --acr <registry>.azurecr.io`, "ImagePullBackOff from ACR: checks the cluster's identity can pull."]]))}`;
}

function kubectlChangesPart({ az, pools, sub }) {
  return `${kubectlPart("10. Make changes", "you run these; check the context first", `<div class="notice partial">These change the cluster. Run them only
        where you're allowed to, and prefer the team's deployment pipeline for anything that should last: a change made here
        is undone by the next deploy.</div>${kubectlSteps("changes", [
      ["Restart a deployment", "kubectl rollout restart deploy -n <namespace> <deployment>", "Pods stuck or holding bad state: replaces them one by one, keeping the service up."],
      ["Roll back", "kubectl rollout undo deploy -n <namespace> <deployment>", "A bad release: back to the previous revision (--to-revision=N for an older one)."],
      ["Pause and resume a rollout", "kubectl rollout pause deploy -n <namespace> <deployment>\nkubectl rollout resume deploy -n <namespace> <deployment>", "Stop a release half way while you look."],
      ["Change the image", "kubectl set image deploy/<deployment> -n <namespace> <container>=<image>:<tag>", "A hotfix image now; the pipeline should follow."],
      ["Scale", "kubectl scale deploy -n <namespace> <deployment> --replicas=3", "More or fewer pods now. An HPA overrides this: change its min/max instead."],
      ["Change an HPA's range", String.raw`kubectl patch hpa -n <namespace> <name> -p '{"spec":{"minReplicas":3,"maxReplicas":10}}'`, "At its max during a peak: raise maxReplicas (if the nodes have room)."],
      ["Change requests or limits", "kubectl set resources deploy -n <namespace> <deployment> --requests=cpu=250m,memory=256Mi --limits=memory=512Mi", "To try a value now; then put it in the manifest."],
      ["Run a CronJob now", "kubectl create job -n <namespace> --from=cronjob/<cronjob> <cronjob>-manual", "Start one run outside its schedule."],
      ["Clean up old Failed pods", "kubectl delete pods -A --field-selector=status.phase=Failed", "The pods Workloads marks as leftover; their workloads already replaced them."],
      ["A pod stuck Terminating", "kubectl delete pod -n <namespace> <pod> --grace-period=0 --force", "Last resort: Kubernetes stops waiting for it; the node may still run it for a while."],
      ["Take a node out", "kubectl cordon <node>\nkubectl drain <node> --ignore-daemonsets --delete-emptydir-data", "A bad node: no new pods, then move the running ones (respects PodDisruptionBudgets)."],
      ["Put it back", "kubectl uncordon <node>", "After the fix: the node takes pods again."],
      ["Node pool size", `az aks nodepool update ${pools} --subscription ${sub} --name <pool> --update-cluster-autoscaler --min-count 2 --max-count 10`, "A pool at its max: let the autoscaler add nodes (check VM quota and subnet IPs)."],
      ["Upgrade", `az aks upgrade ${az} --subscription ${sub} --kubernetes-version <version>`, "Planned work: control plane, then pools; nodes are replaced one by one."]])}`)}`;
}

// Workloads' sections fold: with problems open (unless `openByDefault` is false), the rest closed, yours kept in this
// browser. An empty one is a closed grey line; each one is a stop on the tab's jump bar (`data-jump`).
// `problem`: true for a warning section, "critical" when what's in it is critical (its pill and toolbar chip go red).
function aksPart(key, title, count, problem, inner, jump = title.split(",")[0], openByDefault = !!problem) {
  const kept = stored.json("ahc.aksParts", {})[key];
  const open = count > 0 && (kept === undefined ? openByDefault : kept);
  return `<details class="aks-part${count ? "" : " empty"}" data-part="${esc(key)}" data-default="${openByDefault && count > 0 ? 1 : 0}" ${open ? "open" : ""}
    data-jump="${esc(jump)}" data-count="${count}" data-problem="${problem && count ? 1 : 0}"${problem === "critical" ? ' data-tone="critical"' : ""}>
    <summary><strong>${esc(title)}</strong> <span class="muted">${count ? fmt(count) : "none"}</span>${problem && count ? " " + pill(problem === "critical" ? "critical" : "warning") : ""}
      ${KUBE_HOW[key] ? kubeHowButton(key) : ""}</summary>${inner}</details>`;
}

// One filter over every table in the tab, by text and by namespace: sections with a match open, the rest hide. A
// section with no Namespace column stays for a namespace (node pools). Tables in a workload's own panel are left alone.
const tabLists = (root) => [...root.querySelectorAll("table[data-list]")].filter((t) => !t.closest(".logs-panel, #dep-out"));

function filterAksParts(body, text, ns = "") {
  for (const t of tabLists(body)) {
    t.dataset.filterText = text;
    t.dataset.filterNs = ns;
    t.dataset.shown = LIST_PAGE;
    pageList(t);
  }
  for (const part of body.querySelectorAll("details.aks-part")) {
    const matches = tabLists(part).reduce((n, t) => n + listGroups(t).filter((rows) => rowMatches(t, rows[0])).length, 0);
    const filtered = !!(text || ns);
    if (part.dataset.total === undefined) part.dataset.total = part.dataset.count;
    part.dataset.count = filtered && tabLists(part).length ? matches : part.dataset.total;
    part.classList.toggle("hidden", filtered && !matches);
    const open = filtered ? matches > 0 : stored.json("ahc.aksParts", {})[part.dataset.part] ?? part.dataset.default === "1";
    if (part.open !== open) { part.dataset.auto = "1"; part.open = open; }
  }
}

// Rows per namespace in the sections with problems, for the namespace picker's counts.
function namespaceProblems(body) {
  const counts = {};
  const merged = tabLists(body).filter((t) => t.dataset.list === "aks-problems");
  for (const t of merged.length ? merged : tabLists(body).filter((t) => t.closest('[data-problem="1"]') || t.dataset.list === "pod-phases")) {
    const col = namespaceColumn(t);
    if (col >= 0) for (const rows of listGroups(t)) {
      const ns = rows[0].cells[col] && rows[0].cells[col].textContent.trim();
      if (ns) counts[ns] = (counts[ns] || 0) + 1;
    }
  }
  return counts;
}

function wireAksParts(body) {
  if (!body.aksFoldsWired) {  // once per tab body (it outlives each drawing): any fold in it, drawn now or later
    body.aksFoldsWired = true;
    body.addEventListener("toggle", (event) => {
      const part = event.target;
      if (!part.matches || !part.matches("details.aks-part")) return;
      if (part.dataset.auto) { delete part.dataset.auto; return; }  // the filter moved it, not you
      if (!part.dataset.part) return;
      const parts = stored.json("ahc.aksParts", {});
      parts[part.dataset.part] = part.open;
      stored.set("ahc.aksParts", parts);
      renderTabTools(body);
    }, true);
  }
  const filter = $("aks-filter"), nsPick = $("aks-ns");
  const apply = () => {
    filterAksParts(body, filter ? filter.value.trim() : "", nsPick ? nsPick.value.replace(ALL_WITH_SYSTEM, "") : "");
    if (body.recountAksSubs) body.recountAksSubs();
    renderTabTools(body);
  };
  if (filter) filter.addEventListener("input", apply);
  if (nsPick) nsPick.addEventListener("change", apply);
  body.reapplyFilter = apply;
  for (const button of body.querySelectorAll("[data-aks-parts]")) button.addEventListener("click", () => {
    const open = button.dataset.aksParts === "open";
    body.querySelectorAll("details.aks-part:not(.hidden)").forEach((part) => { if (part.open !== open) { part.dataset.auto = "1"; part.open = open; } });
    forgetAksParts(body);  // for this visit only: the next one opens at the defaults again
  });
}

// Drop the open/close kept for this tab's sections, so they go back to their defaults (ones with problems open).
function forgetAksParts(body) {
  const parts = stored.json("ahc.aksParts", {});
  body.querySelectorAll("details.aks-part[data-part]").forEach((part) => delete parts[part.dataset.part]);
  stored.set("ahc.aksParts", Object.keys(parts).length ? parts : null);
}

const keptAksParts = (body) => {
  const parts = stored.json("ahc.aksParts", {});
  return [...body.querySelectorAll("details.aks-part[data-part]")].some((part) => parts[part.dataset.part] !== undefined);
};

// A tab's toolbar (`.tab-tools`, kept at the top while you scroll): "Showing:" what's in effect with Reset, and a jump
// bar to every `[data-jump]` section. `reset` puts the tab's own settings back; the filter and kept folds are cleared here.
function renderTabTools(body, reset) {
  const tools = body.querySelector(".tab-tools");
  if (!tools) return;
  if (reset) tools.reset = reset;
  const filter = tools.querySelector('input[type="search"]:not([role="combobox"])'), nsPick = tools.querySelector("[data-ns-filter]");
  const text = filter ? filter.value.trim() : "", ns = nsPick ? nsPick.value.replace(ALL_WITH_SYSTEM, "") : "";
  const folded = keptAksParts(body);
  const parts = [...JSON.parse(tools.dataset.showing || "[]"), ...(ns ? [`namespace ${esc(ns)}`] : []), ...(text ? [`filter “${esc(text)}”`] : []),
    ...(folded ? ["sections you opened or closed"] : [])];
  const changed = tools.dataset.changed === "1" || !!text || !!ns || folded;
  if (tools.querySelector(".showing")) tools.querySelector(".showing").innerHTML = parts.length
    ? `Showing: ${parts.join(" · ")}${changed ? ' · <button type="button" class="link" data-tools-reset>Reset</button>' : ""}` : "";
  const all = [...body.querySelectorAll("[data-jump]")];
  all.forEach((el) => delete el.dataset.jumpAt);
  tools.querySelector(".jump-bar").innerHTML = all.filter((el) => !el.closest(".hidden")).map((el, i) => {
    el.dataset.jumpAt = i;
    const n = el.dataset.count;
    return `<button type="button" class="jump${el.dataset.problem === "1" ? " problem" : ""}${el.dataset.tone === "critical" ? " critical" : ""}${n === "0" ? " none" : ""}" data-jump-to="${i}">${esc(el.dataset.jump)}${
      n !== undefined ? ` <span class="jump-n">${fmt(Number(n))}</span>` : ""}</button>`;
  }).join("");
  if (tools.wired) return;
  tools.wired = true;
  tools.addEventListener("click", (event) => {
    const stop = event.target.closest("[data-jump-to]");
    if (stop) {
      const el = body.querySelector(`[data-jump-at="${stop.dataset.jumpTo}"]`);
      if (!el) return;
      openForJump(el);
      el.style.scrollMarginTop = `${tools.offsetHeight + 8}px`;
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      spotlight(el);
      return;
    }
    if (!event.target.closest("[data-tools-reset]")) return;
    if (filter) filter.value = "";
    forgetAksParts(body);
    const redraws = tools.dataset.changed === "1" && tools.reset;
    if (nsPick && nsPick.value) { nsPick.value = ""; state.aksNsPick = null; if (!redraws) nsPick.dispatchEvent(new Event("change")); }
    if (redraws) tools.reset();
    else if (filter) filter.dispatchEvent(new Event("input"));
    else renderTabTools(body);
  });
}


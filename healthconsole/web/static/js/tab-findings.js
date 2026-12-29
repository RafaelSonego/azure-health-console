"use strict";

// ------------------------------------------------------------- tab findings
// What a resource's tabs found wrong now, so Overview never says "nothing" while a tab shows red: every red or
// yellow item a tab's read carries joins Needs attention and badges the tab, unless marked `setting` (how it's set up).

// The tabs read for it: [key, label, the read's params]; the same reads the tabs make, so they open from the cache.
const FINDING_TABS = [["details", "Details", () => ({})], ["network", "Network", () => ({ hours: timelineWindow() })]];
const FINDINGS_SHOWN = 5;  // per tab; the rest are counted, one click away

const findingText = (f) => (f.label != null ? `${f.label}: ${f.value}`
  : f.cells ? `${f.cells[0]}${f.note ? `: ${f.note}` : ` · ${f.cells.slice(1).join(" · ")}`}`
  : `${f.fqdn || f.name || ""}${f.note ? `: ${f.note}` : ""}`);

// Every red or yellow item in a tab's data, with the section or subnet it's in; `setting` items and their contents left out.
function findingsIn(value, where = "", out = []) {
  if (Array.isArray(value)) { value.forEach((v) => findingsIn(v, where, out)); return out; }
  if (!value || typeof value !== "object" || value.setting) return out;
  const here = value.title || (value.sections && value.name) || where;
  if (PROBLEM.has(value.status)) out.push({ status: value.status, text: findingText(value), note: value.label != null ? value.note || "" : "", where: here, signal: value.signal });
  if (PROBLEM.has(value.state_status)) out.push({ status: value.state_status, text: `${value.name}: connection ${value.state}`, note: "", where: here });
  Object.values(value).forEach((v) => { if (v && typeof v === "object") findingsIn(v, here, out); });
  return out;
}

// Problems first on every tab: what holds a red finding, then yellow, then the rest, each in its usual order.
function findingRank(value) {
  const found = findingsIn(value);
  return found.some((f) => f.status === "critical") ? 0 : found.length ? 1 : 2;
}
const worstFirst = (items, of = (item) => item) => items.map((item) => [findingRank(of(item)), item]).sort((a, b) => a[0] - b[0]).map(([, item]) => item);

// Details' sections: one read from the logs (`explains`: who failed, and why) goes with the problem above it.
function sectionsWorstFirst(sections) {
  const groups = [];
  for (const s of sections) {
    const problem = s.explains && findingRank(s) === 2 && groups.findLast((g) => findingRank(g[0]) < 2);
    if (problem) problem.push(s);
    else groups.push([s]);
  }
  return worstFirst(groups, (g) => g[0]).flat();
}

// One tab's findings, red first, each once; Details' key vault expiry, the states Overview's signals already show and
// an item naming a metric signal that's already red or yellow (its `signal`) are left out (listed once).
function tabFindings(key, data, signals = []) {
  const problems = signals.filter((s) => PROBLEM.has(s.status));
  const shown = new Set(problems.filter((s) => ["state", "provisioning"].includes(s.source)).map((s) => String(s.detail).toLowerCase()));
  const metrics = new Set(problems.map((s) => String(s.name).split(" (")[0]));
  const parts = key === "details" ? data.sections.filter((s) => !isVaultExpiry(s)) : data;
  const seen = new Set();
  return findingsIn(parts).filter((f) => {
    const value = f.text.split(": ").slice(1).join(": ").toLowerCase();
    if (seen.has(f.text) || (key === "details" && shown.has(value)) || (f.signal && metrics.has(f.signal))) return false;
    seen.add(f.text);
    return true;
  }).sort((a, b) => (SIGNAL_ORDER[a.status] ?? 5) - (SIGNAL_ORDER[b.status] ?? 5));
}

// A tab's findings as its badge, wherever they were read (the tab itself, or Overview for it); kept for the header pill.
function badgeFindings(node, key, data) {
  const found = tabFindings(key, data, node.signals);
  setTabBadge(key, found.length, badgeTone(found), { nodeId: node.id,
    title: `${found.length} thing${found.length === 1 ? "" : "s"} wrong now on this tab` });
  state.tabFindings = state.tabFindings || {};
  const before = shownStatus(node.id, node.status);
  (state.tabFindings[node.id] = state.tabFindings[node.id] || {})[key] = found;
  refreshResourcePill(node);
  if (before !== shownStatus(node.id, node.status)) redrawCheck();
  return found;
}

// A resource's colour changed by its tabs: the check's line and its table or graph (saying why) drawn again.
function redrawCheck() {
  const graph = $("graph"), s = state.snapshot;
  if (!s || !s.nodes.length || !graph) return;
  if ($("summary") && !$("summary").classList.contains("hidden")) renderSummary();
  if (graph.classList.contains("as-table") && graph.querySelector("table")) renderGroupTable(s);
  else if (graph.querySelector(".diagram svg")) drawGraph(s);
}

// The worst thing a resource's tabs found (with its tab's label), or null: the pill and the tree's dot go by it.
function worstFinding(id) {
  const found = Object.entries((state.tabFindings || {})[id] || {})
    .flatMap(([key, rows]) => rows.map((f) => ({ ...f, tab: FINDING_TABS.find(([k]) => k === key)[1] })));
  return found.find((f) => f.status === "critical") || found.find((f) => f.status === "warning") || null;
}

// The worse of a resource's own status and what its tabs found; `status` may be missing (never checked).
function shownStatus(id, status) {
  const worst = worstFinding(id);
  return worst && (SIGNAL_ORDER[status] ?? 5) > SIGNAL_ORDER[worst.status] ? worst.status : status;
}

// A snapshot whose resources carry that worse status, the finding added as a signal so the graph says why.
function withShownStatus(s) {
  return { ...s, nodes: s.nodes.map((n) => {
    const status = shownStatus(n.id, n.status), worst = worstFinding(n.id);
    return status === n.status ? n : { ...n, status,
      signals: [{ name: worst.tab, source: "tabs", status, detail: worst.text }, ...(n.signals || [])] };
  }) };
}

// The check's colour and counts with each resource at its shown status.
function shownSummary(s) {
  const counts = { ...s.counts };
  let status = s.status;
  for (const n of withShownStatus(s).nodes) {
    const was = s.nodes.find((o) => o.id === n.id).status;
    if (n.status === was) continue;
    counts[was] = (counts[was] || 1) - 1;
    counts[n.status] = (counts[n.status] || 0) + 1;
    if ((SIGNAL_ORDER[n.status] ?? 5) < (SIGNAL_ORDER[status] ?? 5)) status = n.status;
  }
  return { status, counts };
}

// The resource page's pill: the worse of its signals' colour and what its tabs found, saying why.
function resourcePill(node) {
  const worst = worstFinding(node.id);
  if (shownStatus(node.id, node.status) === node.status) return pill(node.status, whyStatus(node));
  return pill(worst.status, `${worst.tab}: ${worst.text}`.slice(0, 300));
}

// The header pill and the resource's dot in the tree, once a tab's findings are in.
function refreshResourcePill(node) {
  for (const h of document.querySelectorAll("#res-title h3, #detail .explore-head h3")) {
    const old = h.querySelector(".pill");
    if (old && state.exploreNode && state.exploreNode.id === node.id) old.outerHTML = resourcePill(node);
  }
  for (const row of document.querySelectorAll(".item.res[data-id]")) {
    const dot = sameId(row.dataset.id, node.id) && row.querySelector(".dot");
    if (dot) dot.className = `dot ${lastStatus(node.id)}`;
  }
}

function findingRowsHtml(key, label, found) {
  const row = (f) => attnRowHtml(f.status, `<button type="button" class="link" data-goto-tab="${key}">${esc(f.text)}</button>`,
    `${esc(label)}${f.where ? ` · ${esc(f.where)}` : ""}${f.note ? ` · ${esc(f.note)}` : ""}`);
  const more = found.length - FINDINGS_SHOWN;
  return found.slice(0, FINDINGS_SHOWN).map(row).join("")
    + (more > 0 ? `<p class="muted"><button type="button" class="link" data-goto-tab="${key}">${fmt(more)} more on ${esc(label)} ›</button></p>` : "");
}

// Overview: the tabs this resource shows read in the background; what they find joins Needs attention.
async function renderTabFindings(node, tabs) {
  const slot = $("ov-tabs");
  const reads = FINDING_TABS.filter(([key]) => tabs.includes(key));
  if (!slot || !reads.length) return;
  slot.innerHTML = loading(`Checking ${reads.map(([, label]) => label).join(" and ")} for problems…`);
  const results = await Promise.all(reads.map(([key, label, params]) => exploreGet(key, node, params())
    .then((data) => [key, label, badgeFindings(node, key, data)], (error) => [key, label, null, error])));
  if (!slot.isConnected || state.exploreNode !== node) return;
  slot.innerHTML = results.map(([key, label, found, error]) => (error
    ? `<p class="muted">${esc(label)} couldn't be checked: ${esc(error.message)}</p>` : findingRowsHtml(key, label, found))).join("");
  if (results.some(([, , found]) => found && found.length)) signalsNoneNote();
}

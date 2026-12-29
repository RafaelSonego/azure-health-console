"use strict";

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

const troubledWorkloads = (problems) => problems.groups.filter((g) => g.namespace || g.workload).length;
function renderProblems(body, problems, timings) {
  const box = body.querySelector("#aks-problems");
  if (!box) return;
  const count = troubledWorkloads(problems), id = (state.exploreNode || {}).id;
  if (id) (state.workloadsRead = state.workloadsRead || {})[id] = { count, tone: worstTone(problems.groups) || "warning" };
  workloadsBadge(count, worstTone(problems.groups) || "warning", id);
  box.querySelector(".aks-verdict").innerHTML = verdictHtml(problems.verdict, timings, count);
  box.querySelector(".aks-problem-list").innerHTML = problems.groups.length
    ? aksPart("problems", "One row per workload", problems.groups.length, worstTone(problems.groups) === "critical" ? "critical" : true,
      problemsTable(problems.groups), "What's wrong now") : "";
  if (body.redrawWorkloads) body.redrawWorkloads();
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
  const sent = queriesSentHtml({ label: data.label, queries: data.queries }, `Queries sent to ${label}`);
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
  const sent = queriesSentHtml({ label: data.label, queries: data.queries }, `Queries sent to ${label}`);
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

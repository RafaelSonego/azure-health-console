"use strict";
// A workload's "What happened": a few hours, pod by pod. Each pod's CPU and memory against the average its HPA scales
// on, the limit and the target, then the pods side by side. Container Insights, else the monitoring tool.
const INCIDENT_HOURS = [1, 3, 6, 24];
const INCIDENT_LINES = 40;  // pods drawn on a chart, the busiest; every pod is in the table
const incidentWindow = (cache) => ({ hours: (cache.window || {}).hours || 1, end: (cache.window || {}).end || "" });
// The time, with the day when it isn't today.
const incidentTime = (iso) => (new Date(iso).toDateString() === new Date().toDateString() ? clock(iso)
  : new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }));

// What one pod reserves, its limit and the HPA's target now: the history holds no old values, so the page says "today's".
function podCeiling(d, what) {
  const use = (d.pods || []).map((p) => (p.use || {})[what]).find(Boolean), parts = (d.containers || []).map((c) => c[what]);
  const metric = ((d.hpa || {}).metrics || []).find((m) => m.resource === what);
  return { request: use ? use.request : parts.reduce((sum, c) => sum + (c.request || 0), 0) || null,
    limit: use ? use.limit : parts.length && parts.every((c) => c.limit) ? parts.reduce((sum, c) => sum + c.limit, 0) : null,
    watched: !!metric, target: metric && metric.type === "Utilization" && typeof metric.target === "number" ? metric.target : null };
}

// The numbers behind the chart, in words: the highest pod and when, the average then, and for how long a pod was near its
// limit while the average gave the HPA nothing to do. {html, near}
function incidentFactsHtml(i, d, what) {
  const text = what === "cpu" ? cpuText : memText, name = what === "cpu" ? "CPU" : "memory", c = podCeiling(d, what);
  const top = i.pods.filter((p) => p[`${what}_peak`].at).sort((a, b) => b[`${what}_peak`].value - a[`${what}_peak`].value)[0];
  if (!top) return `<p class="muted">No ${name} readings in this time.</p>`;
  const peak = top[`${what}_peak`], average = new Map(i.average[what]), share = (v, of) => `${pctOf(v, of)}%`;
  const near = c.limit && peak.value / c.limit > i.near[what];
  const of = [c.limit && `${share(peak.value, c.limit)} of its limit`, c.request && `${share(peak.value, c.request)} of its request`].filter(Boolean).join(", ");
  const then = average.get(peak.at), scales = !d.hpa ? "it has no HPA" : c.target ? `its HPA adds pods when the average passes ${fmt(c.target)}%`
    : c.watched ? "" : `its HPA doesn't scale on ${name}`;
  const over = new Set(c.limit ? i.pods.flatMap((p) => p[what].filter(([, v]) => v / c.limit > i.near[what]).map(([t]) => t)) : []);
  const hidden = [...over].filter((t) => !d.hpa || !c.watched || (c.target && c.request && 100 * average.get(t) / c.request <= c.target)).length;
  return `<p>${near ? `${pill("critical")} ` : ""}<strong>Highest: ${esc(top.pod)}, ${text(peak.value)} at ${esc(incidentTime(peak.at))}</strong>${of ? ` (${of})` : ""}.
      The average over the pods was ${text(then)} then${c.request ? `, ${share(then, c.request)} of the request` : ""}${scales ? `; ${scales}` : ""}.</p>
    ${over.size ? `<p>At least one pod was over ${fmt(Math.round(100 * i.near[what]))}% of its ${name} limit for <strong>about ${fmt(over.size * i.step)} minute${over.size * i.step === 1 ? "" : "s"}</strong>${
      hidden ? `, and for ${hidden === over.size ? "all that time" : `${fmt(hidden * i.step)} of them`} the HPA had no reason to add a pod for it${!d.hpa ? " (there's no HPA)" : c.watched ? " (the average was under its target)" : ` (it doesn't scale on ${name})`}` : ""}.</p>` : ""}`;
}

function incidentKeyHtml(d, what) {
  const c = podCeiling(d, what), text = what === "cpu" ? cpuText : memText;
  return `<div class="inc-key muted"><span class="k-pod">one pod</span><span>average over the pods</span>
    ${c.limit ? `<span class="k-limit">a pod's limit, ${text(c.limit)}</span>` : ""}
    ${c.target && c.request ? `<span class="k-target">average at which the HPA adds pods, ${text(c.request * c.target / 100)}</span>` : ""}</div>`;
}

function drawIncidentCharts(box, i, d) {
  const tick = { hour: "2-digit", minute: "2-digit" }, ends = [i.start, i.end].map(chartMs);
  const level = (label, value, color) => (value ? [{ label, data: ends.map((x) => ({ x, y: value })), borderDash: [6, 4], borderWidth: 1.5, borderColor: cssVar(color), pointRadius: 0 }] : []);
  const line = (label, points) => ({ label, data: points.map(([t, v]) => ({ x: chartMs(t), y: v })), borderWidth: 3, borderColor: cssVar("--text"), pointRadius: 0 });
  for (const what of ["cpu", "memory"]) {
    const c = podCeiling(d, what);
    const lines = [...i.pods].sort((a, b) => (b[`${what}_peak`].value || 0) - (a[`${what}_peak`].value || 0)).slice(0, INCIDENT_LINES).map((p) => ({ ...p, points: p[what] }));
    timeLineChart(box.querySelector(`[data-inc-chart="${what}"]`), [line("average", i.average[what]), ...podLineSets(lines), ...podMarkSets(lines),
      ...level("a pod's limit", c.limit, "--critical"), ...level("HPA target", c.target && c.request && c.request * c.target / 100, "--warning")],
    what === "cpu" ? cpuText : memText, tick);
  }
  timeLineChart(box.querySelector('[data-inc-chart="running"]'), [{ ...line("pods running", i.running), stepped: true, borderWidth: 2 }], (v) => (Number.isInteger(v) ? fmt(v) : ""), tick);
}

// Every pod side by side: its peaks, restarts, what it served, and where it runs now. `t` is null while requests are read.
function incidentPodsHtml(i, d, t) {
  const now = new Map((d.pods || []).map((p) => [p.pod, p])), was = new Map(i.pods.map((p) => [p.pod, p]));
  const peakCell = (p, what) => {
    const peak = p && p[`${what}_peak`], c = podCeiling(d, what);
    if (!peak || !peak.at) return markup('<span class="muted">–</span>');
    return markup(`<span data-v="${peak.value}">${(what === "cpu" ? cpuText : memText)(peak.value)}</span>${c.limit && peak.value / c.limit > i.near[what] ? ` ${pill("critical")}` : ""}
      <div class="muted">${c.limit ? `${pctOf(peak.value, c.limit)}% of limit, ` : ""}${esc(incidentTime(peak.at))}</div>`);
  };
  const served = (pod, key) => {
    const r = t && t.found && t.pods[pod];
    if (!t) return markup('<span class="muted" data-v="-1">reading…</span>');
    if (!r) return markup('<span class="muted" data-v="-1">–</span>');
    if (key === "failed") return markup(`<span data-v="${r.failed}">${fmt(r.failed)}</span>${r.failed ? ` <span class="muted">(${pctOf(r.failed, r.requests) || "under 1"}%)</span>` : ""}`);
    return markup(`<span data-v="${r[key] ?? -1}">${r[key] == null ? "–" : key === "ms" ? `${fmt(Math.round(r.ms))} ms` : fmt(r[key])}</span>`);
  };
  const busy = (u) => [["CPU", u.cpu], ["memory", u.memory]].filter(([, v]) => v != null).map(([label, v]) => `${label} ${fmt(v)}%`).join(", ");
  const rows = [...was.keys(), ...[...now.keys()].filter((pod) => !was.has(pod))].map((pod) => {
    const h = was.get(pod), p = now.get(pod);
    const node = p && p.node ? markup(`${esc(p.node)}${p.pool ? ` <span class="muted">${esc(p.pool)}</span>` : ""}${p.node_use && busy(p.node_use) ? `<div class="muted">node now: ${busy(p.node_use)}</div>` : ""}`)
      : markup(`<span class="muted">${(d.pods || []).length ? "not running now" : "–"}</span>`);
    const restarts = h ? h.restarts.reduce((sum, [, n]) => sum + n, 0) : 0;
    return [p && d.overview.namespace ? markup(podButton(d.overview.namespace, pod)) : pod, peakCell(h, "cpu"), peakCell(h, "memory"),
      markup(restarts ? `<span class="near">${fmt(restarts)}</span>` : "0"), markup(h && h.oom.length ? `<span class="worse">${fmt(h.oom.length)}</span>` : "0"),
      served(pod, "requests"), served(pod, "failed"), served(pod, "ms"), node,
      markup(p && p.started ? `<span data-v="${chartMs(p.started)}">${esc(sinceText(p.started))}</span>` : "–")];
  });
  const from = !t ? "" : t.found ? `<p class="muted">Requests, failed and average time are from <strong>${esc(t.source)}</strong>, over the same time.</p>`
    : `<p class="muted">No requests per pod: ${esc(t.error || t.reason)}</p>`;
  return `${table(["Pod", "Highest CPU", "Highest memory", "Restarts", "OOM kills", "Requests", "Failed", "Average time", "Node", "Running for"], rows, "wl-incident-pods")}${from}
    ${t && (t.queries || []).length ? `<details class="mon-query"><summary>Queries sent for the requests</summary>${queryBlock({ queries: t.queries })}</details>` : ""}`;
}

function incidentHtml(i, d) {
  const sent = `<details class="mon-query"><summary>Queries sent</summary>${queryBlock({ queries: i.queries || [] })}</details>`;
  if (!i.found) return `<p>${esc(i.reason)}</p><p class="muted">Try a longer time, or an earlier end. Container Insights shows readings a few minutes after they happen.</p>${sent}`;
  const running = i.running.map(([, n]) => n), low = Math.min(...running), high = Math.max(...running), h = d.hpa;
  const chart = (what, small = "") => `<div class="wl-memory-chart${small}"><canvas data-inc-chart="${what}"></canvas></div>`;
  return `<p class="muted">From <strong>${esc(i.source)}</strong>. Each point is a pod's highest reading in ${i.step === 1 ? "a minute" : `${fmt(i.step)} minutes`}, its containers added
      up. ▲ marks a restart, ✕ an OOM kill. The limit, request and HPA target are today's: a change since then isn't in the history. The HPA averages its own readings, so its number can differ a little.
      ${i.pods.length > INCIDENT_LINES ? `The ${fmt(INCIDENT_LINES)} busiest of ${fmt(i.pods.length)} pods are drawn; the table has them all.` : ""}</p>
    <h5>CPU, pod by pod</h5>${incidentFactsHtml(i, d, "cpu")}${incidentKeyHtml(d, "cpu")}${chart("cpu")}
    <h5>Memory, pod by pod</h5>${incidentFactsHtml(i, d, "memory")}${incidentKeyHtml(d, "memory")}${chart("memory")}
    <h5>Pods running</h5><p>${low === high ? `<strong>${fmt(low)}</strong> the whole time` : `Between <strong>${fmt(low)}</strong> and <strong>${fmt(high)}</strong>`}${
      h ? ` <span class="muted">(its HPA allows ${fmt(h.min)} to ${fmt(h.max)})</span>` : ""}.</p>${chart("running", " small")}
    <h5>The pods side by side</h5>
    <p class="muted">One pod with far more requests than the others points at how traffic is shared; the same requests but slower points at the pod or its node.</p>
    <div class="inc-pods"></div>${sent}`;
}

function incidentBarHtml(cache) {
  const w = incidentWindow(cache), at = w.end ? new Date(w.end) : new Date();  // never empty: Safari shows a made-up time in an empty box
  const local = new Date(at - at.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  return `<form class="inc-bar"><span class="seg" role="group" aria-label="How long">${INCIDENT_HOURS.map((n) =>
    `<button type="button" class="${n === w.hours ? "active" : ""}" aria-pressed="${n === w.hours}" data-inc-hours="${n}">${n} hour${n === 1 ? "" : "s"}</button>`).join("")}</span>
    <label>ending <input type="datetime-local" name="end" value="${local}" aria-label="Ending at (your time)"></label><button type="submit">Show</button>
    ${w.end ? '<button type="button" class="link" data-inc-now>Back to now</button>' : '<span class="muted">Up to now. For something earlier, pick when it ended.</span>'}</form>`;
}

async function loadIncident(box, clusterId, params, d, cache) {
  const again = (change) => { cache.window = { ...incidentWindow(cache), ...change }; loadIncident(box, clusterId, params, d, cache); };
  box.innerHTML = `${incidentBarHtml(cache)}<div class="inc-body">${loading("Reading each pod's CPU and memory over that time…")}</div>`;
  const form = box.querySelector(".inc-bar"), body = box.querySelector(".inc-body");
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const value = form.elements.end.value;
    again(value === form.elements.end.defaultValue ? {} : { end: value ? new Date(value).toISOString() : "" });
  });
  form.addEventListener("click", (event) => {
    const hours = event.target.closest("[data-inc-hours]");
    if (hours) again({ hours: Number(hours.dataset.incHours) });
    else if (event.target.closest("[data-inc-now]")) again({ end: "" });
  });
  const w = incidentWindow(cache), tool = monitorTool(), asked = { ...params, ...w, ...(tool ? toolParams(tool) : {}) };
  const i = await api("api/workload/incident", { params: asked }).catch((error) => ({ found: false, reason: error.message }));
  if (!body.isConnected) return;  // another time or tab was picked meanwhile
  body.innerHTML = incidentHtml(i, d);
  if (!i.found) return;
  drawIncidentCharts(body, i, d);
  const pods = body.querySelector(".inc-pods");
  pods.innerHTML = incidentPodsHtml(i, d, null);
  const t = await api("api/workload/traffic", { params: { ...asked, pods: i.pods.map((p) => p.pod).slice(0, 60).join(",") } })
    .catch((error) => ({ found: false, error: error.message }));
  if (pods.isConnected) pods.innerHTML = incidentPodsHtml(i, d, t);
}

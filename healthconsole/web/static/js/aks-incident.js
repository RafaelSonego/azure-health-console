"use strict";
// A workload's "What happened": a few hours, pod by pod, against its HPA's average, the limit and another time (Container
// Insights, else the monitoring tool). Workloads' What changed shares its time bar, so a time picked on one stays on the other.
const INCIDENT_HOURS = [1, 3, 6, 24];
const INCIDENT_LINES = 40;  // pods drawn on a chart, the busiest; every pod is in the table
// What to compare with: the server's `with`, its label, and how it's called in a sentence. "pick" sends the time picked.
const COMPARE_WITH = [["week", "the same hours, a week earlier", "a week earlier"], ["day", "the same hours, a day earlier", "a day earlier"],
  ["before", "the hours just before", "the hours before"], ["pick", "a time I pick…", "the time picked"], ["", "nothing", ""]];
const incidentWindow = (cache) => {
  const w = cache.window || {}, against = w.with ?? "week";
  return { hours: w.hours || 1, end: w.end || "", with: against === "pick" ? w.other || "" : against };
};
const againstText = (cache) => (COMPARE_WITH.find(([key]) => key === ((cache.window || {}).with ?? "week")) || COMPARE_WITH[0])[2];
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

function incidentKeyHtml(i, d, what, against = "") {
  const c = podCeiling(d, what), text = what === "cpu" ? cpuText : memText;
  return `<div class="inc-key muted"><span class="k-pod">one pod</span><span>average over the pods</span>
    ${(i.then || {}).average ? `<span class="k-then">the average ${esc(against)}</span>` : ""}
    ${rolloutIn(i, d) ? `<span class="k-rollout">last rollout, ${esc(incidentTime(d.last_rollout))}</span>` : ""}
    ${c.limit ? `<span class="k-limit">a pod's limit, ${text(c.limit)}</span>` : ""}
    ${c.target && c.request ? `<span class="k-target">average at which the HPA adds pods, ${text(c.request * c.target / 100)}</span>` : ""}</div>`;
}

const HOUR_TICK = { hour: "2-digit", minute: "2-digit" };
const spanOf = (i) => [i.start, i.end].map(chartMs);
const wholeText = (v) => (Number.isInteger(v) ? fmt(v) : "");
const lineSet = (label, points, look = {}) => ({ label, data: points.map(([t, v]) => ({ x: chartMs(t), y: v })), borderWidth: 3, borderColor: cssVar("--text"), pointRadius: 0, ...look });

function drawIncidentCharts(box, i, d, against = "") {
  const ends = [i.start, i.end], then = (i.then || {}).average, late = then ? chartMs(i.end) - chartMs(i.then.end) : 0;
  const level = (label, value, color) => (value ? [lineSet(label, ends.map((t) => [t, value]), { borderDash: [6, 4], borderWidth: 1.5, borderColor: cssVar(color) })] : []);
  for (const what of ["cpu", "memory"]) {
    const c = podCeiling(d, what);
    const lines = [...i.pods].sort((a, b) => (b[`${what}_peak`].value || 0) - (a[`${what}_peak`].value || 0)).slice(0, INCIDENT_LINES).map((p) => ({ ...p, points: p[what] }));
    const was = then ? [lineSet(`average, ${against}`, then[what].map(([t, v]) => [chartMs(t) + late, v]), { borderDash: [2, 3], borderWidth: 2.5, borderColor: cssVar("--muted") })] : [];
    timeLineChart(box.querySelector(`[data-inc-chart="${what}"]`), [lineSet("average", i.average[what]), ...was, ...podLineSets(lines), ...podMarkSets(lines),
      ...level("a pod's limit", c.limit, "--critical"), ...level("HPA target", c.target && c.request && c.request * c.target / 100, "--warning"),
      ...rolloutSets(i, d, c.limit || Math.max(0, ...lines.map((p) => p[`${what}_peak`].value || 0)))], what === "cpu" ? cpuText : memText, HOUR_TICK, spanOf(i));
  }
}
// The last rollout as a line across a chart, when it was in the hours shown.
const rolloutIn = (i, d) => (d.last_rollout && chartMs(d.last_rollout) >= chartMs(i.start) && chartMs(d.last_rollout) <= chartMs(i.end) ? d.last_rollout : null);
const rolloutSets = (i, d, top) => (rolloutIn(i, d) ? [rolloutSet(d.last_rollout, top)] : []);

// Requests a minute, pod by pod: what each pod was asked to do while its CPU and memory did that.
function requestsHtml(i, t) {
  if (!t) return `<p class="muted">Reading what each pod served…</p>`;
  const pods = Object.entries(t.found ? t.pods : {}).filter(([, p]) => p.series.length);
  if (!pods.length) return `<p class="muted">No requests per pod: ${esc(t.error || t.reason || "")}</p>${sourceLineHtml(t)}`;
  const tops = pods.map(([pod, p]) => [pod, ...p.series.reduce((a, b) => (b[1] > a[1] ? b : a))]).sort((a, b) => b[2] - a[2]), [pod, at, most] = tops[0];
  const all = pods.flatMap(([, p]) => p.series.map(([, v]) => v)), mean = all.reduce((a, b) => a + b, 0) / all.length;
  return `${sourceLineHtml(t)}<p><strong>Busiest: ${esc(pod)}, ${fmt(Math.round(most))} requests a minute at ${esc(incidentTime(at))}</strong>. A pod served ${fmt(Math.round(mean))} a minute on average.
      <span class="muted">A pod that slows down or runs out of memory above a certain rate shows it here.</span></p>
    <div class="wl-memory-chart"><canvas data-inc-chart="requests"></canvas></div>`;
}
function drawRequests(box, i, d, t) {
  const pods = Object.entries((t && t.pods) || {}).map(([pod, p]) => ({ pod, points: p.series, top: Math.max(0, ...p.series.map(([, v]) => v)), ...marksOf(i, pod) }))
    .sort((a, b) => b.top - a.top).slice(0, INCIDENT_LINES);
  if (pods.length) timeLineChart(box.querySelector('[data-inc-chart="requests"]'), [...podLineSets(pods), ...podMarkSets(pods), ...rolloutSets(i, d, pods[0].top)], (v) => fmt(Math.round(v)), HOUR_TICK, spanOf(i));
}
const marksOf = (i, pod) => { const p = i.pods.find((x) => x.pod === pod) || {}; return { restarts: p.restarts, oom: p.oom }; };

// Its HPA over the same time: at its maximum for how long, asking for more pods than ran, and what somebody changed.
function hpaFactsHtml(h) {
  if (!h) return "";
  if (!h.found) return `<p class="muted">HPA history: ${esc(h.reason)}</p>`;
  const minutes = (n) => `<strong>about ${fmt(n)} minute${n === 1 ? "" : "s"}</strong>`;
  const facts = [h.at_max_minutes ? `At its maximum, so it could add no pod, for ${minutes(h.at_max_minutes)}.` : "Never held at its maximum.",
    h.waiting_minutes ? `It asked for more pods than were running for ${minutes(h.waiting_minutes)}.` : "It never asked for more pods than were running.",
    ...h.changes.map((c) => `Its ${esc(c.what)} was changed from ${fmt(c.before)} to <strong>${fmt(c.after)}</strong> at ${esc(incidentTime(c.at))}.`)];
  return `${sourceLineHtml(h)}<p>${facts.join(" ")}</p>
    <div class="inc-key muted"><span>pods running</span><span class="k-asked">pods the HPA asked for</span><span class="k-target">its minimum</span><span class="k-limit">its maximum</span></div>`;
}
function drawRunning(box, i, h) {
  const stepped = { stepped: true, borderWidth: 2 }, line = (label, at, look) => lineSet(label, h.points.filter((p) => p[at] != null).map((p) => [p[0], p[at]]), { ...stepped, ...look });
  const hpa = h && h.found ? [line("pods the HPA asked for", 2, { borderColor: cssVar("--accent"), borderWidth: 1.5 }), line("its minimum", 3, { borderColor: cssVar("--warning"), borderDash: [6, 4], borderWidth: 1.5 }),
    line("its maximum", 4, { borderColor: cssVar("--critical"), borderDash: [6, 4], borderWidth: 1.5 })] : [];
  timeLineChart(box.querySelector('[data-inc-chart="running"]'), [lineSet("pods running", i.running, stepped), ...hpa], wholeText, HOUR_TICK, spanOf(i));
}

// ---------------------------------------------------------------- against another time
const FACT_TEXT = { cpu: cpuText, memory: memText, percent: (v) => `${fmt(v)}%`, ms: (v) => `${fmt(Math.round(v))} ms`, number: (v) => fmt(v >= 100 ? Math.round(v) : v) };
const DIFFERENCE = new Set(["failed", "pods", "restarts", "oom"]);  // small counts and percentages: a difference says more than a ratio
const signed = (v, unit = "") => (v ? `${v > 0 ? "+" : "−"}${fmt(Math.abs(v))}${unit}` : "same");
function factChange(r) {
  if (r.now == null || r.then == null) return "–";
  if (DIFFERENCE.has(r.key)) return signed(Math.round(10 * (r.now - r.then)) / 10, r.unit === "percent" ? " points" : "");
  return r.change == null ? (r.now ? "none then" : "same") : signed(Math.round(r.change), "%");
}
// Both times' numbers in one table, requests first. `t` is null while the requests are read.
function compareHtml(i, t, against) {
  const w = i.then;
  if (!w) return "";
  const when = `${esc(incidentTime(w.start))} to ${esc(incidentTime(w.end))}`, title = `<h5>Against ${esc(against)}</h5>`;
  if (!w.found) return `${title}<p>Nothing to compare with from ${when}: ${esc(w.reason)}</p><p class="muted">Pick another time above. How far back it goes is how long the data is kept.</p>`;
  const rows = [...((t && t.rows) || []), ...w.rows], kills = ["oom", "restarts"].map((key) => rows.find((r) => r.key === key)).filter((r) => r && r.now !== r.then);
  const most = [...kills, ...[...rows].filter((r) => r.change != null && Math.round(r.change) && !DIFFERENCE.has(r.key))
    .sort((a, b) => Math.abs(b.change) - Math.abs(a.change)).slice(0, 3)];
  const cell = (r, side) => (r[side] == null ? "–" : FACT_TEXT[r.unit](r[side]));
  return `${title}<p>${most.length ? `Moved most: ${most.map((r) => `<strong>${esc(/^[A-Z]{2}/.test(r.label) ? r.label : r.label[0].toLowerCase() + r.label.slice(1))} ${factChange(r)}</strong>`).join("; ")}.` : "The numbers are the same."}
      <span class="muted">Compared with ${when}. ${w.both ? `${fmt(w.both)} of ${fmt(i.pods.length)} pods ran in both.` : "None of the pods ran in both: pods are replaced by every rollout, so the workload is compared, not pod by pod."}</span></p>
    ${table(["", "This time", against[0].toUpperCase() + against.slice(1), "Change"], rows.map((r) => [r.label, cell(r, "now"), cell(r, "then"), markup(`<strong>${factChange(r)}</strong>`)]), "wl-compare", { nofilter: true })}
    <p class="muted">${t ? "" : "Reading the requests of both times… "}${t && t.then_reason ? `Requests aren't compared: ${esc(t.then_reason)} ` : ""}${t && t.every_pod === false ? "Requests are of the 60 busiest pods. " : ""}Higher isn't always worse, so nothing is coloured here.
      CPU and memory are averages of each step's highest reading, the same way in both times.</p>`;
}

// Every pod side by side: its peaks, restarts, what it served, and where it runs now. `t` is null while requests are read.
function incidentPodsHtml(i, d, t, against = "") {
  const peaks = (i.then || {}).peaks || {};
  const now = new Map((d.pods || []).map((p) => [p.pod, p])), was = new Map(i.pods.map((p) => [p.pod, p]));
  const peakCell = (p, what) => {
    const peak = p && p[`${what}_peak`], c = podCeiling(d, what), then = p && (peaks[p.pod] || {})[what];
    if (!peak || !peak.at) return markup('<span class="muted">–</span>');
    return markup(`<span data-v="${peak.value}">${(what === "cpu" ? cpuText : memText)(peak.value)}</span>${c.limit && peak.value / c.limit > i.near[what] ? ` ${pill("critical")}` : ""}
      <div class="muted">${c.limit ? `${pctOf(peak.value, c.limit)}% of limit, ` : ""}${esc(incidentTime(peak.at))}</div>${
        then == null ? "" : `<div class="muted">${esc(against)}: ${(what === "cpu" ? cpuText : memText)(then)}</div>`}`);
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
  return `${table(["Pod", "Highest CPU", "Highest memory", "Restarts", "OOM kills", "Requests", "Failed", "Average time", "Node", "Running for"], rows, "wl-incident-pods")}${from}`;
}

function incidentHtml(i, d, against = "") {
  if (!i.found) return `<p>${esc(i.reason)}</p><p class="muted">Try a longer time, or an earlier end. Container Insights shows readings a few minutes after they happen.</p>${sourceLineHtml(i)}`;
  const running = i.running.map(([, n]) => n), low = Math.min(...running), high = Math.max(...running), h = d.hpa;
  const chart = (what, small = "") => `<div class="wl-memory-chart${small}"><canvas data-inc-chart="${what}"></canvas></div>`;
  return `${sourceLineHtml(i)}<div class="inc-compare">${compareHtml(i, null, against)}</div>
    <p class="muted">Each point is a pod's highest reading in ${i.step === 1 ? "a minute" : `${fmt(i.step)} minutes`}, its containers added
      up. ▲ marks a restart, ✕ an OOM kill. The limit, request and HPA target are today's: a change since then isn't in the history. The HPA averages its own readings, so its number can differ a little.
      ${i.pods.length > INCIDENT_LINES ? `The ${fmt(INCIDENT_LINES)} busiest of ${fmt(i.pods.length)} pods are drawn; the table has them all.` : ""}</p>
    <h5>Requests a minute, pod by pod</h5><div class="inc-requests">${requestsHtml(i, null)}</div>
    <h5>CPU, pod by pod</h5>${incidentFactsHtml(i, d, "cpu")}${incidentKeyHtml(i, d, "cpu", against)}${chart("cpu")}
    <h5>Memory, pod by pod</h5>${incidentFactsHtml(i, d, "memory")}${incidentKeyHtml(i, d, "memory", against)}${chart("memory")}
    <h5>Pods running</h5><p>${low === high ? `<strong>${fmt(low)}</strong> the whole time` : `Between <strong>${fmt(low)}</strong> and <strong>${fmt(high)}</strong>`}${
      h ? ` <span class="muted">(its HPA allows ${fmt(h.min)} to ${fmt(h.max)} now)</span>` : ""}.</p><div class="inc-hpa"></div>${chart("running", " small")}
    <h5>The pods side by side</h5>
    <p class="muted">One pod with far more requests than the others points at how traffic is shared; the same requests but slower points at the pod or its node.</p>
    <div class="inc-pods"></div>`;
}

const localInput = (when) => new Date(when - when.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

// The hours, when they end and what to compare them with. `cache.window` holds the picks. `none` offers no comparison too.
function incidentBarHtml(cache, none = true) {
  const w = incidentWindow(cache), kept = cache.window || {}, against = kept.with ?? "week", at = w.end ? new Date(w.end) : new Date();  // never empty: Safari shows a made-up time in an empty box
  const other = kept.other ? new Date(kept.other) : new Date(at - 7 * 864e5);
  return `<form class="inc-bar"><span class="seg" role="group" aria-label="How long">${INCIDENT_HOURS.map((n) =>
    `<button type="button" class="${n === w.hours ? "active" : ""}" aria-pressed="${n === w.hours}" data-inc-hours="${n}">${n} hour${n === 1 ? "" : "s"}</button>`).join("")}</span>
    <label>ending <input type="datetime-local" name="end" value="${localInput(at)}" aria-label="Ending at (your time)"></label>
    <label>compared with <select name="with" aria-label="Compared with">${COMPARE_WITH.filter(([key]) => key || none).map(([key, label]) =>
      `<option value="${key}"${key === against ? " selected" : ""}>${label}</option>`).join("")}</select></label>
    <label class="${against === "pick" ? "" : "hidden"}" data-inc-other>ending <input type="datetime-local" name="other" value="${localInput(other)}" aria-label="The time to compare with ends at (your time)"></label>
    <button type="submit">Show</button>
    ${w.end ? '<button type="button" class="link" data-inc-now>Back to now</button>' : '<span class="muted">Up to now. For something earlier, pick when it ended.</span>'}</form>`;
}
// Picking hours or what to compare with reads again at once; typed times wait for Show.
function wireIncidentBar(form, cache, reload) {
  const again = (change) => { cache.window = { ...(cache.window || {}), ...change }; reload(); };
  const typed = () => {
    const { end, other } = form.elements, iso = (box) => (box.value ? new Date(box.value).toISOString() : "");
    return { ...(end.value === end.defaultValue ? {} : { end: iso(end) }), ...(form.elements.with.value === "pick" ? { other: iso(other) } : {}) };
  };
  form.addEventListener("submit", (event) => { event.preventDefault(); again({ with: form.elements.with.value, ...typed() }); });
  form.elements.with.addEventListener("change", () => {
    const picked = form.elements.with.value;
    form.querySelector("[data-inc-other]").classList.toggle("hidden", picked !== "pick");
    if (picked !== "pick") again({ with: picked, ...typed() });
  });
  form.addEventListener("click", (event) => {
    const hours = event.target.closest("[data-inc-hours]");
    if (hours) again({ hours: Number(hours.dataset.incHours) });
    else if (event.target.closest("[data-inc-now]")) again({ end: "" });
  });
}

async function loadIncident(box, clusterId, params, d) {
  const cache = state.incident, against = againstText(cache);
  box.innerHTML = `${incidentBarHtml(cache)}<div class="inc-body">${loading("Reading each pod's CPU and memory over that time…")}</div>`;
  const body = box.querySelector(".inc-body");
  wireIncidentBar(box.querySelector(".inc-bar"), cache, () => loadIncident(box, clusterId, params, d));
  const w = incidentWindow(cache), tool = monitorTool(), asked = { ...params, ...w, ...(tool ? toolParams(tool) : {}) };
  const i = await api("api/workload/incident", { params: asked }).catch((error) => ({ found: false, reason: error.message }));
  if (!body.isConnected) return;  // another time or tab was picked meanwhile
  body.innerHTML = incidentHtml(i, d, against);
  if (!i.found) return;
  drawIncidentCharts(body, i, d, against);
  const pods = body.querySelector(".inc-pods"), hpa = (d.hpa || {}).name;
  pods.innerHTML = incidentPodsHtml(i, d, null, against);
  const scaled = hpa ? api("api/workload/hpa-history", { params: { ...asked, hpa } }).catch((error) => ({ found: false, reason: error.message })) : Promise.resolve(null);
  scaled.then((h) => {
    if (!body.isConnected || !pods.isConnected) return;
    body.querySelector(".inc-hpa").innerHTML = hpaFactsHtml(h);
    drawRunning(body, i, h);
  });
  const names = (list) => list.slice(0, 60).join(",");
  const t = await api("api/workload/traffic", { params: { ...asked, pods: names(i.pods.map((p) => p.pod)), then_pods: names(Object.keys((i.then || {}).peaks || {})) } })
    .catch((error) => ({ found: false, error: error.message }));
  if (!pods.isConnected) return;
  pods.innerHTML = incidentPodsHtml(i, d, t, against);
  body.querySelector(".inc-requests").innerHTML = requestsHtml(i, t);
  body.querySelector(".inc-compare").innerHTML = compareHtml(i, t, against);
  drawRequests(body, i, d, t);
}

// ---------------------------------------------------------------- What changed: every workload in the cluster, between two times
const CHANGE_NAMES = { oom_pods: "pods killed for memory", restarts: "restarts", pods: "pods", cpu: "CPU", memory: "memory" };
// What moved in one workload, in words.
function changeWords(r) {
  if (r.state) return r.state === "new" ? "Runs now, didn't then" : "Ran then, doesn't now";
  const words = Object.entries(r.moved).map(([k, way]) => (k === "restarts" || k === "oom_pods" ? `${way === "up" ? "more" : "fewer"} ${CHANGE_NAMES[k]}`
    : `${CHANGE_NAMES[k]} ${way === "up" ? "up" : way === "down" ? "down" : way === "new" ? "from nothing" : "to nothing"}`)).join(", ");
  return words ? words[0].toUpperCase() + words.slice(1) : "About the same";
}
// When its pods restarted: many pods within minutes of each other points at something they share.
function restartSpan(w) {
  if (!w || !w.restarts) return "";
  const [from, to] = [w.first_restart, w.last_restart].map((t) => (t ? incidentTime(t) : ""));
  return `<div class="muted">${fmt(w.restarted_pods)} of ${fmt(w.pods)} pods${from ? `, ${from === to ? `at ${esc(from)}` : `${esc(from)} to ${esc(to)}`}` : ""}</div>`;
}
function changesTable(rows, against, key) {
  const pair = (r, k, text = fmt) => {
    const [a, b] = [r.now, r.then].map((w) => (w && w[k] != null ? text(w[k]) : "–"));
    return `<span data-v="${(r.now || {})[k] ?? -1}">${k in r.moved ? `<strong>${a}</strong>` : a}</span>${a === b ? "" : ` <span class="muted inc-was">was ${b}</span>`}`;
  };
  return table(["Namespace", "Workload", "What changed", "Restarts", "Pods killed for memory", "Pods seen", "CPU, a pod's average", "Memory, highest pod"], rows.map((r) => [r.namespace,
    markup(workloadButton(r.namespace, `${r.kind}/${r.workload}`, r.workload).replace("data-workload=", "data-changed-workload=").replace("Open its details: HPA, requests against use, pods, events", "Open What happened over the same hours")),
    changeWords(r), markup(`${pair(r, "restarts")}${restartSpan(r.now)}`), markup(pair(r, "oom_pods")), markup(pair(r, "pods")),
    markup(pair(r, "cpu", (v) => cpuText(1000 * v))), markup(pair(r, "memory", (v) => memText(v / 2 ** 20)))]), key);
}
function changesHtml(c, against, shown = () => true) {
  const before = c.missing === "then" && c.with !== "before"
    ? '<p><button type="button" class="primary" data-inc-before>Compare with the hours just before</button></p>' : "";
  if (!c.found) return `<p>${esc(c.reason)}</p>${before}<p class="muted">Try a longer time, or another one to compare with. How far back it goes is how long the data is kept.</p>${sourceLineHtml(c)}`;
  const rows = c.rows.filter(shown), moved = rows.filter((r) => r.state || Object.keys(r.moved).length), quiet = rows.filter((r) => !moved.includes(r));
  return `${sourceLineHtml(c)}<p><strong>${fmt(moved.length)} of ${fmt(rows.length)} workloads changed</strong> between ${esc(incidentTime(c.start))} – ${esc(incidentTime(c.end))} and ${esc(against)}
      (${esc(incidentTime(c.then.start))} – ${esc(incidentTime(c.then.end))}). <span class="muted">A workload's name opens what happened to its pods over the same hours.</span></p>
    <details class="inc-quiet"><summary>What counts as changed</summary><p class="muted">More pods killed for memory come first, then more restarts, then the biggest moves. Restarts count at any difference; pods, CPU and memory at ${fmt(Math.round(100 * c.factor))}% of what they were or more, or as far below (${settingLink("health.baseline_change_percent", "change")}); under 50m of CPU or
      64 MiB isn't counted. Pods seen counts every pod that ran, so a rollout raises it.</p></details>
    ${moved.length ? changesTable(moved, against, "k-changes") : '<p class="ok">✓ Nothing moved: every workload is about where it was.</p>'}
    ${quiet.length ? `<details class="inc-quiet"><summary>${fmt(quiet.length)} about the same</summary>${changesTable(quiet, against, "k-changes-quiet")}</details>` : ""}`;
}
async function loadChanges(out, clusterId, shown, drawn) {
  const cache = state.incident;
  if ((cache.window || {}).with === "") cache.window = { ...cache.window, with: "week" };  // this page only compares
  out.innerHTML = `${incidentBarHtml(cache, false)}<div class="inc-body">${loading("Reading every workload in both times…")}</div>`;
  const body = out.querySelector(".inc-body"), tool = monitorTool(), against = againstText(cache);
  wireIncidentBar(out.querySelector(".inc-bar"), cache, () => loadChanges(out, clusterId, shown, drawn));
  const c = await api("api/explore/cluster-changes", { params: { id: clusterId, ...incidentWindow(cache), ...(tool ? toolParams(tool) : {}) } })
    .catch((error) => ({ found: false, reason: error.message }));
  if (!body.isConnected) return;
  body.innerHTML = changesHtml({ ...c, with: incidentWindow(cache).with }, against, shown);
  const before = body.querySelector("[data-inc-before]");
  if (before) before.addEventListener("click", () => { cache.window = { ...(cache.window || {}), with: "before" }; loadChanges(out, clusterId, shown, drawn); });
  drawn();
}

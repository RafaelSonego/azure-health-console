"use strict";

// ---------------------------------------------------------------- what a workload's page shows, section by section
// A workload's memory week: facts to read a memory problem from (a climb that resets on restart, a jump after a rollout),
// never a verdict. Container Insights, else the monitoring tool.
function workloadMemoryHtml(m, d) {
  if (!m.found) return `<p class="muted">${esc(m.reason || "No memory history for this workload.")}</p>${sourceLineHtml(m)}`;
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
  return `${sourceLineHtml(m)}<p class="muted">Each line is one pod's memory (working set, its containers added up), hour by hour.
      ▲ marks a restart, ✕ an OOM kill${r ? ", the dashed line the last rollout" : ""}. A pod whose memory climbs steadily and drops back when it
      restarts behaves differently from one that stays flat; <em>growth</em> is how fast each pod's memory rose over the hours shown
      (since it started, or since these 7 days began). Each point is an hourly average, so a spike shorter than an hour shows lower than it was:
      the true maximum is in <em>CPU and memory over time</em>.</p>
    <p><strong>Median growth ${m.median_growth_mib_h == null ? "–" : `${m.median_growth_mib_h > 0 ? "+" : ""}${fmt(m.median_growth_mib_h)} MiB/h`}</strong>
      <span class="muted">across ${fmt(m.pods.length)} pod(s) seen in 7 days${m.pods.length > m.chart.length ? `; the ${fmt(m.chart.length)} most recent are drawn` : ""}</span></p>
    <div class="wl-memory-chart"><canvas></canvas></div>${around}
    ${table(["Pod", "Started", "Memory now", "Highest hourly average", "Growth", "Restarts", "OOM kills"], rows, "wl-memory-pods")}`;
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
// `text` writes a value (memText, cpuText, fmt); `tick` is the time axis' own format; `span` its [from, to], so charts under each other line up.
function timeLineChart(canvas, datasets, text, tick = { month: "short", day: "numeric", hour: "2-digit" }, span = null) {
  if (!canvas || typeof Chart === "undefined") return;
  new Chart(canvas, {
    type: "line", data: { datasets },
    options: { responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
      plugins: { legend: { display: false }, tooltip: { callbacks: {
        title: (items) => (items.length ? new Date(items[0].parsed.x).toLocaleString() : ""),
        label: (ctx) => `${ctx.dataset.label}: ${text(ctx.parsed.y)}` } } },
      scales: { x: { type: "linear", ...(span ? { min: span[0], max: span[1] } : {}), ticks: { color: cssVar("--muted"), maxTicksLimit: 8, callback: (v) => new Date(v).toLocaleString([], tick) },
          grid: { display: false } },
        y: { beginAtZero: true, ticks: { color: cssVar("--muted"), callback: (v) => text(v) }, grid: { color: cssVar("--border") } } } },
  });
}

// The last rollout, as a line from the bottom of a chart to `top`.
const rolloutSet = (at, top) => ({ label: "last rollout", data: [{ x: chartMs(at), y: 0 }, { x: chartMs(at), y: top }], borderDash: [5, 4],
  borderColor: cssVar("--text"), borderWidth: 1, pointRadius: 0 });

function drawMemoryChart(canvas, m) {
  if (!canvas || typeof Chart === "undefined") return;
  const top = Math.max(0, ...m.chart.flatMap((p) => p.points.map(([, v]) => v)));
  const roll = m.rollout ? [rolloutSet(m.rollout.at, top)] : [];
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
    reservedText(c.cpu.request, c.cpu.limit, cpuText), markup(`${cpuText(c.cpu.used)}${ofRequest(c.cpu.of_request)}`),
    reservedText(c.memory.request, c.memory.limit, memText), markup(`${memText(c.memory.used)}${ofRequest(c.memory.of_request)}${c.memory.of_limit != null ? ` <span class="muted">${fmt(c.memory.of_limit)}% of limit</span>` : ""}`),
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
    ${table(["Container", "CPU request and limit", "CPU used, average per pod (of request)", "Memory request and limit", "Memory used, average per pod (of request)", "Probes", "Runtime memory cap"], rows, "wl-containers")}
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
      markup(`${p.ready < p.containers && p.phase !== "Succeeded" ? `${pill(podStuck({ reason: p.waiting }) ? "critical" : "warning")} ` : ""}${fmt(p.ready)}/${fmt(p.containers)}${p.waiting ? ` <span class="muted">${esc(p.waiting)}</span>` : ""}`),
      markup(fmt(p.restarts)), markup(lastExitHtml(p)),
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
  const runtime = r.found ? `${sourceLineHtml(r)}<p>App <strong>${esc(r.app)}</strong> <span class="muted">(${esc(r.why)})</span>:
      heap used ${memText(r.heap_used)} of ${memText(r.heap_max)} max (${memText(r.heap_committed)} committed), non-heap ${memText(r.non_heap_used)},
      process ${memText(r.process)}${known ? `; the pod's working set is ${memText(live)} now` : ""}.</p>
      ${heapDays.length ? `<p class="muted">Heap used per day over 30 days: ${memText(Math.min(...heapDays))} to ${memText(Math.max(...heapDays))}${Math.max(...heapDays) < 1.2 * Math.min(...heapDays) ? " (flat: no heap growth)" : ""}.</p>` : ""}
      ${known && r.process && live > 1.3 * r.process ? `<p class="notice partial">The pod holds ${memText(live - r.process)} more than the app's process. That memory is outside the runtime:
        usually files written in the container (logs, temp files, an emptyDir) kept as page cache, or another process. Kubernetes counts it, so the HPA does too.</p>` : ""}`
    : `<p class="muted">Runtime memory: ${esc(r.reason || "not read")}${r.app ? ` (app ${esc(r.app)})` : ""}</p>${sourceLineHtml(r)}`;
  return `${(h.notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("")}
    ${sourceLineHtml(u)}${u.found ? `<p class="muted">Per container and pod.</p>
      ${table(["Container", "CPU p95 / p99 / max, 7 days", "CPU max, 30 days", "Memory p95 / p99 / max, 7 days", "Memory max, 30 days"], rows, "wl-usage")}`
      : `<p class="muted">${esc(u.reason || "No CPU or memory history.")}</p>`}
    ${need.length ? `<p><strong>Requests for its HPA targets</strong> <span class="muted">(memory from its 30-day max, since memory seldom falls back;
      CPU from its 7-day p99, since its max is usually start-up, which the limit covers)</span></p><ul class="wl-notes">${need.join("")}</ul>` : ""}
    ${runtime}`;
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

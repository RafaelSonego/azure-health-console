"use strict";

// ----------------------------------------------------------------- capacity planning (AKS)
// Three paths: fix an API that's struggling (aks-capacity-fix.js), plan a new API, check a change; then the room on
// each node pool. Suggestions worked from the cluster's numbers, never applied; no red or yellow of its own.

const CAP_FIELDS = [["cpu_request", "CPU request", "e.g. 250m"], ["cpu_limit", "CPU limit", "none"],
  ["memory_request", "Memory request", "e.g. 256Mi"], ["memory_limit", "Memory limit", "none"]];
const CAP_NEW = () => ({ namespace: "", pool: "", replicas: { mode: "hpa", min: 2, max: 6, target_cpu: 70 }, containers: [{ name: "app" }],
  rollout: { max_surge: "25%", max_unavailable: "25%" }, sidecars: true });
const CAP_PATHS = [["fix", "Fix an API that's struggling", "Always at its maximum, slow, OOM-killed or waiting for room: why, and what to change"],
  ["new", "Plan a new API", "What to set, whether it fits and what it costs, before the first deploy"],
  ["change", "Check a change", "A running API with new values: now against after, before you deploy"]];
const capForms = new Map();  // cluster → the page's state, kept while the console is open

async function tabCapacity(node, body) {
  const data = await exploreGet("capacity", node);
  if (!data.available) {
    body.innerHTML = `<div class="notice partial"><strong>The cluster couldn't be read.</strong> ${esc(data.reason || "")}</div>
      ${pimSlot(node.id, "Azure Kubernetes Service RBAC Reader")}`;
    return;
  }
  if (!capForms.has(node.id)) {
    capForms.set(node.id, { path: data.attention.length ? "fix" : "new", inputs: CAP_NEW(), result: null, error: "", note: "", dx: null });
  }
  const ctx = { node, data, body, form: capForms.get(node.id) };
  body.innerHTML = `<div class="cap-page">${capIntroHtml(data)}<div class="cap-paths" role="group" aria-label="What do you want to do?"></div>
    <section class="cap-section" id="cap-path"></section>${capRoomHtml(data)}</div>`;
  capDrawPath(ctx);
  const page = body.querySelector(".cap-page");
  page.addEventListener("click", (event) => capClick(event, ctx));
  page.addEventListener("change", (event) => capChange(event, ctx));
}

function capIntroHtml(data) {
  return `<p class="desc">Kubernetes places and scales pods by what they <strong>request</strong> (the CPU and memory each one reserves), so
    the answers here are worked from requests, the pods' real use and the room on your nodes. They are suggestions: nothing is changed,
    and the values to copy are given at the end.</p><h3 class="cap-ask">What do you want to do?</h3>
    ${data.notes.length ? `<div class="notice partial">${data.notes.map(esc).join("<br>")}</div>` : ""}`;
}

function capDrawPath(ctx) {
  const { form } = ctx;
  ctx.body.querySelector(".cap-paths").innerHTML = CAP_PATHS.map(([key, label, hint]) =>
    `<button type="button" class="cap-path${form.path === key ? " active" : ""}" data-cap-path="${key}" aria-pressed="${form.path === key}">
      <strong>${esc(label)}</strong><span>${esc(hint)}</span></button>`).join("");
  $("cap-path").innerHTML = form.path === "fix" ? capFixHtml(ctx)
    : `<div id="cap-start"></div><div id="cap-form-section"></div><div id="cap-result" aria-live="polite"></div>`;
  if (form.path === "fix") { capDrawDx(ctx); return; }
  capDrawStart(ctx);
  capDrawForm(ctx);
  capDrawResult(ctx);
}

// What a path starts from: blank, a running API's real use or pasted YAML (new); the running API to change (change).
function capDrawStart(ctx) {
  const { data, form } = ctx, v = form.inputs;
  const options = (selected) => data.workloads.map((w) => { const key = `${w.namespace}|${w.kind}|${w.name}`;
    return `<option value="${esc(key)}" ${key === selected ? "selected" : ""}>${esc(w.namespace)} / ${esc(w.name)}</option>`; }).join("");
  const picked = v.workload ? `${v.workload.namespace}|${v.workload.kind}|${v.workload.name}` : "";
  $("cap-start").innerHTML = form.path === "change"
    ? `<div class="cap-row"><label>The API to change <select id="cap-target"><option value="">Pick a running API…</option>${options(picked)}</select></label></div>`
    : `<div class="cap-row cap-start"><span class="muted">Start from</span>
        <button type="button" data-cap-act="new">Blank values</button>
        <label>an API that runs here, sized from its real use <select id="cap-like"><option value="">Pick one…</option>${options("")}</select></label></div>
      <details class="explain-fold"><summary>Paste a Deployment (YAML or JSON)</summary><p class="muted">A Deployment or StatefulSet, and its HPA; nothing is applied.</p>
        <textarea id="cap-yaml" rows="8" spellcheck="false" aria-label="Deployment YAML or JSON"></textarea><div><button type="button" data-cap-act="yaml">Fill the form</button></div></details>
      ${form.note ? `<p class="notice">${esc(form.note)}</p>` : ""}`;
}


// ----------------------------------------------------------------- the form

function capDrawForm(ctx) {
  const { data, form } = ctx, v = form.inputs;
  if (form.path === "change" && !v.workload) { $("cap-form-section").innerHTML = ""; return; }
  $("cap-form-section").innerHTML = `<div class="cap-row">
      <label>Namespace <input id="cap-ns" list="cap-ns-list" value="${esc(v.namespace)}" spellcheck="false"></label>
      <datalist id="cap-ns-list">${data.namespaces.map((n) => `<option value="${esc(n)}">`).join("")}</datalist>
      <label>Node pool <select id="cap-pool"><option value="">The first User pool</option>${data.pools.map((p) =>
        `<option ${p.pool === v.pool ? "selected" : ""}>${esc(p.pool)}</option>`).join("")}</select></label>
      <label title="If you know how many pods it runs at its busiest; leave blank to have it worked out">Pods at the busy hour
        <input id="cap-busy" type="number" min="1" value="${esc(v.busy ?? "")}" placeholder="optional"></label></div>
    <div id="cap-replicas">${capReplicasHtml(v.replicas)}</div>${capContainersHtml(v.containers)}
    <div class="cap-row"><label title="How many extra pods a rolling update starts beside the old ones">Max surge <input id="cap-surge" value="${esc(v.rollout.max_surge)}" size="5"></label>
      <label title="How many pods may be down during a rolling update">Max unavailable <input id="cap-unavail" value="${esc(v.rollout.max_unavailable)}" size="5"></label>
      <span id="cap-sidecar-slot">${capSidecarsHtml(data, v)}</span></div>
    <div class="cap-row"><button type="button" class="primary" data-cap-act="plan">Check</button>
      ${form.error ? `<span class="error-text" role="alert">${esc(form.error)}</span>` : ""}</div>`;
}

function capSidecarsHtml(data, v) {
  const sidecars = data.sidecars[v.namespace] || [];
  return sidecars.length ? `<label class="inline"><input type="checkbox" id="cap-sidecars" ${v.sidecars !== false ? "checked" : ""}> add the containers
    ${esc(v.namespace)}'s pods get when they start (${esc(sidecars.map((s) => `${s.name} ${cpuText(s.cpu_request)} / ${memText(s.memory_request)}`).join(", "))})</label>` : "";
}

function capReplicasHtml(r) {
  const hpa = r.mode === "hpa";
  return `<fieldset class="cap-row"><legend>Replicas</legend>
    <label class="inline"><input type="radio" name="cap-mode" value="fixed" ${hpa ? "" : "checked"}> a fixed number</label>
    <label class="inline"><input type="radio" name="cap-mode" value="hpa" ${hpa ? "checked" : ""}> scaled by an HPA</label>
    ${hpa ? `<label>Minimum <input id="cap-min" type="number" min="1" value="${esc(r.min ?? 2)}"></label>
      <label>Maximum <input id="cap-max" type="number" min="1" value="${esc(r.max ?? 10)}"></label>
      <label title="The HPA adds pods when their CPU passes this share of what they request">CPU target % <input id="cap-target-cpu" type="number" min="1" max="100" value="${esc(r.target_cpu ?? "")}"></label>`
    : `<label>Replicas <input id="cap-count" type="number" min="0" value="${esc(r.count ?? 1)}"></label>`}
    ${r.double ? '<span class="muted">and twice today\'s replicas</span>' : ""}</fieldset>`;
}

function capContainersHtml(containers) {
  const rows = containers.map((c, i) => `<tr data-cap-c="${i}"><td><input data-f="name" value="${esc(c.name || "")}" aria-label="Container name" spellcheck="false"></td>
    ${CAP_FIELDS.map(([f, label, hint]) => `<td><input data-f="${f}" value="${esc(c[f] || "")}" placeholder="${hint}" aria-label="${label}" size="7"></td>`).join("")}
    <td>${containers.length > 1 ? `<button type="button" class="link" data-cap-drop="${i}">remove</button>` : ""}</td></tr>`).join("");
  return `<p class="muted">Each container's requests (reserved for it) and limits (the most it may use). CPU in cores or m (500m is half a core),
    memory in Mi or Gi. A blank limit means none.</p>
    <table class="data-table cap-containers"><thead><tr><th>Container</th>${CAP_FIELDS.map(([, l]) => `<th>${l}</th>`).join("")}<th></th></tr></thead>
    <tbody>${rows}</tbody></table><button type="button" class="link" data-cap-act="add">+ add a container</button>`;
}

// The form as the server reads it; kept on every change so a redraw (or the next visit) starts from it.
function capReadForm(ctx) {
  const v = ctx.form.inputs, val = (id) => ($(id) ? $(id).value.trim() : "");
  if (!$("cap-ns")) return v;
  const mode = (document.querySelector('input[name="cap-mode"]:checked') || {}).value || "fixed";
  const old = v.replicas;
  Object.assign(v, { namespace: val("cap-ns"), pool: val("cap-pool"), busy: val("cap-busy") || null,
    rollout: { max_surge: val("cap-surge") || "25%", max_unavailable: val("cap-unavail") || "25%" },
    replicas: mode === "hpa" ? { mode, min: val("cap-min") || old.min || 2, max: val("cap-max") || old.max || 10,
      target_cpu: $("cap-target-cpu") ? val("cap-target-cpu") || null : old.target_cpu ?? 70, double: old.double }
      : { mode, count: val("cap-count") || old.count || 1, double: old.double },
    containers: [...document.querySelectorAll("[data-cap-c]")].map((row) => Object.fromEntries([...row.querySelectorAll("input")].map((i) => [i.dataset.f, i.value.trim()]))) });
  if ($("cap-sidecars")) v.sidecars = $("cap-sidecars").checked;
  v.double = !!v.replicas.double;
  return v;
}

// The form's values with changes applied, as the server's capacity_fix.apply_changes does (CPU in m, memory in MiB,
// null clears a limit). Takes changes, or attention suggestions ({change}).
function capWithChanges(prefill, changes) {
  const inputs = structuredClone(prefill);
  for (const item of changes) {
    const ch = item.change !== undefined ? item.change : item;
    if (!ch) continue;
    if (["max_replicas", "min_replicas", "target_cpu"].includes(ch.field)) inputs.replicas[ch.field.replace("_replicas", "")] = ch.to;
    else if (["max_surge", "max_unavailable"].includes(ch.field)) inputs.rollout[ch.field] = ch.to;
    else if (ch.field === "count") inputs.replicas.count = ch.to;
    else if (ch.field === "pool") inputs.pool = ch.to;
    else {
      const c = inputs.containers.find((x) => x.name === ch.container);
      if (c) c[ch.field] = ch.to == null ? "" : ch.field.startsWith("cpu") ? `${ch.to}m` : `${ch.to}Mi`;
    }
  }
  return inputs;
}
function capRoomHtml(data) {
  const ratio = data.ratio ? `Of each node's size, Kubernetes can give pods about ${data.ratio.cpu}% of the CPU and ${data.ratio.memory}%
    of the memory on this cluster; the rest is kept for the node itself.` : "";
  return `<section class="cap-section"><h4>Room on each node pool</h4>
    <p class="muted">Free is what pods don't request yet. Click a pool for its nodes and what runs on them. ${esc(ratio)}</p>
    ${data.pools.length ? capPoolsTable(data.pools) : '<p class="muted">No node pools could be read.</p>'}
    ${capQuotaHtml(data.quota)}${capWhatIfHtml(data.pools)}</section>`;
}

function capPoolsTable(pools) {
  const rows = pools.map((p) => {
    const free = p.node_rows.reduce((t, n) => [t[0] + n.free_cpu, t[1] + n.free_mem], [0, 0]);
    const size = p.vcpus ? `${p.vcpus} vCPUs, ${fmt(p.memory_gb)} GiB` : "size not read";
    const nodes = p.autoscale ? `${p.nodes} of ${p.min ?? "?"}–${p.max}` : `${p.nodes} (fixed)`;
    const price = p.price && p.price.hourly != null ? `${capMoney(p.price.hourly * 730, p.price.currency)}` : "–";
    return `<tr><td><button type="button" class="link" data-cap-pool="${esc(p.pool)}" aria-expanded="false">${esc(p.pool)}</button>
      <div class="where">${esc(p.mode)}${p.spot ? " · Spot (Azure can take its nodes back)" : ""}</div></td>
      <td>${esc(p.vm_size)}<div class="where">${esc(size)}</div></td><td>${esc(nodes)}</td>
      <td>${cpuText(free[0])}</td><td>${memText(free[1])}</td>
      <td>${p.most_free ? `${cpuText(p.most_free.cpu)} / ${memText(p.most_free.memory)}` : "–"}</td>
      <td>${cpuText(p.daemonsets.cpu)} / ${memText(p.daemonsets.memory)}<div class="where">${p.daemonsets.pods} pod(s)</div></td>
      <td>${p.subnet ? `${fmt(p.subnet.free)} of ${fmt(p.subnet.usable)}<div class="where">${p.ips_per_node} per node</div>` : "–"}</td>
      <td>${price}</td></tr><tr class="cap-nodes hidden" data-cap-nodes="${esc(p.pool)}"><td colspan="9">${capNodesHtml(p)}</td></tr>`;
  }).join("");
  return `<div class="table-wrap"><table class="data-table cap-pools"><thead><tr><th>Pool</th><th>VM size</th><th>Nodes (now of min–max)</th>
    <th>Free CPU</th><th>Free memory</th><th>Most room on one node</th><th>DaemonSets on each node</th><th>Subnet IPs free</th>
    <th>List price a node a month</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function capNodesHtml(pool) {
  if (!pool.node_rows.length) return '<p class="muted">No nodes now: the pool is scaled to zero.</p>';
  const rows = pool.node_rows.map((n) => {
    const pods = n.pods.filter((p) => !p.daemonset);
    const state = !n.ready ? "not ready" : !n.schedulable ? "cordoned" : "";
    return `<tr><td>${esc(n.name)}${state ? ` <span class="muted">(${state})</span>` : ""}<div class="where">${esc(n.zone || "")}</div></td>
      <td>${cpuText(n.free_cpu)}</td><td>${memText(n.free_mem)}</td><td>${fmt(n.free_pods)}</td>
      <td>${n.limits_cpu_pct}% / ${n.limits_mem_pct}%</td>
      <td><details class="more"><summary>${pods.length} pod(s)</summary>${table(["Pod", "Workload", "Reserved", "Limits"],
        pods.map((p) => [p.pod, `${p.namespace} / ${p.workload}`, `CPU ${cpuText(p.cpu_request)}, memory ${memText(p.memory_request)}`,
          `CPU ${p.cpu_limit ? cpuText(p.cpu_limit) : "no limit"}, memory ${p.memory_limit ? memText(p.memory_limit) : "no limit"}`]), "cap-pods")}</details></td></tr>`;
  }).join("");
  return `<table class="data-table"><thead><tr><th>Node</th><th>Free CPU</th><th>Free memory</th><th>Free pod slots</th>
    <th title="Limits can add up to more than the node: fine until pods use them at once">Limits / node size (CPU / memory)</th><th>Pods</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function capQuotaHtml(quota) {
  if (!quota.families.length && quota.regional_free == null) return "";
  const families = [...new Map(quota.families.map((f) => [f.family, f])).values()];
  return `<p class="muted"><strong>vCPU quota in the region:</strong> ${families.map((f) => `${esc(f.family)} ${fmt(f.free)} free`).join(" · ")}
    ${quota.regional_free != null ? ` · ${fmt(quota.regional_free)} free across all families` : ""}.
    New nodes need quota as well as room in the pool's maximum.</p>`;
}

function capWhatIfHtml(pools) {
  return `<details class="explain-fold cap-whatif"><summary>Try another VM size or maximum for a pool</summary>
    <p class="muted">Packs the pool's pods as they request now onto nodes of another size: how many nodes they'd take and the list price.</p>
    <div class="cap-row"><label>Pool <select id="cap-wi-pool">${pools.map((p) => `<option>${esc(p.pool)}</option>`).join("")}</select></label>
      <label>VM size <input id="cap-wi-size" placeholder="e.g. Standard_D16ds_v5" spellcheck="false"></label>
      <label>Maximum nodes <input id="cap-wi-max" type="number" min="1" max="5000" placeholder="as now"></label>
      <button type="button" data-cap-act="whatif">Work it out</button></div><div id="cap-wi-out"></div></details>`;
}

function capWhatIfOut(r) {
  const price = r.price && r.price.now != null ? `List price a month: ${capMoney(r.price.now, r.price.currency)} now → ${capMoney(r.price.then, r.price.currency)}.`
    : r.price && r.price.error ? `Price not read: ${r.price.error}` : "";
  if (r.nodes_needed == null) {
    return `<p>${pill("critical")} Some pods are bigger than an empty ${esc(r.vm_size)} node: ${esc(r.too_big.join(", "))}.</p>`;
  }
  return `<p>Today's ${fmt(r.pods)} pod(s) on <strong>${esc(r.pool)}</strong> would take <strong>${fmt(r.nodes_needed)}</strong>
    ${esc(r.vm_size)} node(s) (${fmt(r.nodes_now)} now). At ${fmt(r.max_nodes)} nodes there'd be ${cpuText(r.room_at_max.cpu)} CPU and
    ${memText(r.room_at_max.memory)} free${r.shape.estimate ? " (an estimate: no node of that size runs here to measure)" : ""}.
    ${r.vcpus_at_max.then != null ? `At its maximum it would use ${fmt(r.vcpus_at_max.then)} vCPUs of quota (${fmt(r.vcpus_at_max.now ?? 0)} now).` : ""}
    ${esc(price)}</p>`;
}


// ----------------------------------------------------------------- the answer

function capDrawResult(ctx) {
  const r = ctx.form.result;
  $("cap-result").innerHTML = r ? `<h4>What it would need</h4>${capCompareHtml(r)}${capScenariosHtml(r)}${capPracticesHtml(r)}
    ${capPodHtml(r)}${capLimitsHtml(r)}${capMoreHtml(r)}
    <div class="cap-row"><span class="spacer"></span><button type="button" data-cap-export="md">Export Markdown</button>
      <button type="button" data-cap-export="pdf">Export PDF</button></div>` : "";
}

function capCompareHtml(r) {
  return r.compare ? `<p><strong>Now against the change</strong></p>${table(["", "Now", "With the change"], r.compare, "cap-compare")}` : "";
}

function capPracticesHtml(r) {
  if (!r.practices.length) return '<p class="ok">✓ These values follow the common practices the console checks.</p>';
  const items = r.practices.map((p, i) => `<li><strong>${esc(p.title)}</strong>
    ${p.changes ? ` <button type="button" class="link" data-cap-apply="${i}">Apply</button>` : ""}<div class="muted">${esc(p.why)}</div></li>`).join("");
  const can = r.practices.filter((p) => p.changes).length;
  return `<div class="cap-suggestions"><p><strong>Suggestions for these values</strong> <span class="muted">(suggestions, not rules: the form
    keeps what you typed until you apply one)</span>${can > 1 ? ` <button type="button" data-cap-apply="all">Apply all ${can}</button>` : ""}</p>
    <ul class="cap-suggest">${items}</ul></div>`;
}

function capScenarioText(s, r) {
  if (s.new_nodes == null) return [pill("critical"), "One pod is bigger than an empty node of this pool, so it can't run here."];
  if (!s.new_nodes) return [pill("healthy"), "Fits on the nodes running now."];
  if (!r.autoscale) return [pill("critical"), `Needs ${s.new_nodes} more node(s), and the pool doesn't autoscale: add nodes first.`];
  return s.within_autoscaler ? [pill("healthy"), `Needs ${s.new_nodes} new node(s); the autoscaler can add ${r.can_add}, so it adds them (a few minutes).`]
    : [pill("critical"), `Needs ${s.new_nodes} new node(s), but the autoscaler can add only ${r.can_add}: raise the pool's maximum.`];
}

function capScenariosHtml(r) {
  return `<p class="muted">On pool <strong>${esc(r.pool)}</strong>, each pod placed on the node with the most room, as the scheduler tends to.
    A new node holds ${fmt(r.per_new_node)} of these pods${r.node_shape && r.node_shape.estimate ? " (estimated: no node of this size runs to measure)" : ""}.</p>
    <table class="data-table"><thead><tr><th>When</th><th>Pods</th><th>Answer</th><th>Where they go</th></tr></thead><tbody>${r.scenarios.map((s) => {
      const [tone, text] = capScenarioText(s, r);
      const where = Object.entries(s.placed).map(([n, c]) => `${esc(n)}: ${c}`).join("<br>");
      return `<tr><td>${esc(s.label)}</td><td>${fmt(s.replicas)}</td><td>${tone} ${esc(text)}</td>
        <td>${where ? `<details class="more"><summary>${Object.keys(s.placed).length} running node(s)${s.left ? `, ${s.left} on new` : ""}</summary>${where}</details>` : s.left ? `${s.left} on new nodes` : "–"}</td></tr>`;
    }).join("")}</tbody></table><p>${esc(r.rollout.text)}</p>`;
}

function capPodHtml(r) {
  const p = r.pod, lim = (v, f) => (v ? f(v) : "none");
  return `<p><strong>One pod:</strong> requests ${cpuText(p.cpu_request)} CPU and ${memText(p.memory_request)}, limits ${lim(p.cpu_limit, cpuText)} and
    ${lim(p.memory_limit, memText)}${r.sidecars.length ? `, with ${esc(r.sidecars.join(", "))} added as its pods start` : ""}.
    Quality of service <strong>${esc(r.qos.class)}</strong>: it ${esc(r.qos.means)}.</p>`;
}

function capLimitsHtml(r) {
  if (!r.limits.length) return "";
  const amount = (what, v) => (/cpu/.test(what) ? cpuText(v) : /memory/.test(what) ? memText(v) : fmt(v));
  return `<p><strong>What else could run out</strong></p>${table(["", "What", "Needs", "Free", "How it's worked out"], r.limits.map((l) => [
    markup(pill(l.need > l.free ? "critical" : "healthy")), l.what, amount(l.what, l.need), amount(l.what, l.free), l.detail]), "cap-limits")}`;
}

function capMoreHtml(r) {
  const over = r.overcommit, cost = r.cost;
  const overText = over.cpu_pct != null ? `With it at its most, the pool's limits add up to ${over.cpu_pct}% of its CPU and ${over.memory_pct}% of its memory.
    ${Math.max(over.cpu_pct, over.memory_pct) > 100 ? "Over 100% is fine until the pods use their limits at once; then memory runs out first and pods are killed." : ""}` : "";
  const costText = cost && cost.monthly != null ? `${cost.nodes} new ${esc(cost.vm_size)} node(s) at list price: about ${capMoney(cost.monthly, cost.currency)} a month
    (pay-as-you-go Linux, before any discount your company has).` : cost && cost.error ? `Price not read: ${esc(cost.error)}` : "";
  return `${overText ? `<p class="muted">${esc(overText)}</p>` : ""}${costText ? `<p class="muted">${costText}</p>` : ""}
    ${r.notes.map((n) => `<p class="notice partial">${esc(n)}</p>`).join("")}
    <p class="muted">Not counted: ${esc(r.not_modelled.join(", "))}.</p>
    <p><strong>Values to copy into your manifests</strong></p>${cmdHtml(r.yaml)}`;
}

const capMoney = (amount, currency) => `${Number(amount).toLocaleString(undefined, { maximumFractionDigits: 0 })} ${esc(currency || "")}`;
const capKey = (w) => `${w.namespace}|${w.kind}|${w.name}`;
const capWorkloadParams = (ctx, key) => { const [namespace, kind, workload] = key.split("|"); return { cluster: ctx.node.id, namespace, kind, workload }; };

// ----------------------------------------------------------------- events

async function capClick(event, ctx) {
  const t = event.target, on = (sel) => t.closest(sel);
  if (on("[data-cap-path]")) return capGo(ctx, on("[data-cap-path]").dataset.capPath);
  if (on("[data-cap-pool]")) return capTogglePool(ctx, on("[data-cap-pool]"));
  if (on("[data-cap-look]")) return capLook(ctx, capKey(ctx.data.attention[Number(on("[data-cap-look]").dataset.capLook)]));
  if (on("[data-cap-try]")) return capTryOption(ctx, Number(on("[data-cap-try]").dataset.capTry));
  if (on("[data-cap-apply]")) return capApply(ctx, on("[data-cap-apply]").dataset.capApply);
  if (on("[data-cap-drop]")) { capReadForm(ctx).containers.splice(Number(on("[data-cap-drop]").dataset.capDrop), 1); capDrawForm(ctx); return; }
  if (on("[data-cap-export]")) return capExport(ctx, on("[data-cap-export]").dataset.capExport);
  if (on("[data-cap-dx-export]")) return capDxExport(ctx, on("[data-cap-dx-export]").dataset.capDxExport);
  if (on("[data-cap-act]")) return capAction(ctx, on("[data-cap-act]").dataset.capAct, on("[data-cap-act]"));
}

function capTogglePool(ctx, button) {
  const row = ctx.body.querySelector(`[data-cap-nodes="${CSS.escape(button.dataset.capPool)}"]`);
  button.setAttribute("aria-expanded", String(row.classList.toggle("hidden") === false));
}

function capGo(ctx, path) {
  if (ctx.form.path !== "fix") capReadForm(ctx);
  if (path !== ctx.form.path) Object.assign(ctx.form, { path, result: null, error: "", note: "", inputs: path === "change" ? { ...CAP_NEW(), workload: null } : CAP_NEW() });
  capDrawPath(ctx);
}

async function capAction(ctx, what, button) {
  if (what === "add") { capReadForm(ctx).containers.push({ name: "" }); capDrawForm(ctx); return; }
  if (what === "new") { Object.assign(ctx.form, { inputs: CAP_NEW(), result: null, error: "", note: "" }); capDrawPath(ctx); return; }
  if (what === "whatif") return capWhatIf(ctx, button);
  if (what === "yaml") return capFromYaml(ctx, button);
  return capPlan(ctx, button);
}

function capChange(event, ctx) {
  const id = event.target.id;
  if (id === "cap-target") return capPick(ctx, event.target.value);
  if (id === "cap-like") return capLike(ctx, event.target.value);
  if (id === "cap-fix-pick" && event.target.value) return capLook(ctx, event.target.value);
  if (event.target.name === "cap-mode") $("cap-replicas").innerHTML = capReplicasHtml(capReadForm(ctx).replicas);
  if (id === "cap-ns") $("cap-sidecar-slot").innerHTML = capSidecarsHtml(ctx.data, capReadForm(ctx));
}

function capApply(ctx, which) {
  const r = ctx.form.result, picked = which === "all" ? r.practices.filter((p) => p.changes) : [r.practices[Number(which)]];
  ctx.form.inputs = capWithChanges(capReadForm(ctx), picked.flatMap((p) => p.changes));
  capDrawForm(ctx);
  capPlan(ctx, null);
}

function capExport(ctx, format) {
  download("api/capacity/export", { cluster: ctx.node.id, format, plan: JSON.stringify(capReadForm(ctx)) }, `capacity.${format}`);
}

// A running API to change: its values as it runs now.
async function capPick(ctx, key) {
  Object.assign(ctx.form, { result: null, error: "" });
  if (!key) { ctx.form.inputs = { ...CAP_NEW(), workload: null }; capDrawPath(ctx); return; }
  await capBusy(ctx, null, "", async () => {
    ctx.form.inputs = (await api("api/capacity/workload", { params: capWorkloadParams(ctx, key) })).prefill;
  });
  capDrawStart(ctx);
}

// A new API started from a running one's real use (its busy hour when the history has it).
async function capLike(ctx, key) {
  if (!key) return;
  $("cap-form-section").innerHTML = loading("Reading its use over the last days…");
  await capBusy(ctx, null, "", async () => {
    const found = await api("api/capacity/like", { params: capWorkloadParams(ctx, key) });
    Object.assign(ctx.form, { inputs: found.inputs, note: found.note, result: null });
  });
  capDrawStart(ctx);
}

// Runs `work` with the button saying so; an error lands beside the form's buttons.
async function capBusy(ctx, button, label, work) {
  if (button) { button.disabled = true; button.textContent = label; }
  try {
    ctx.form.error = "";
    await work();
  } catch (error) {
    ctx.form.error = error.message;
    ctx.form.result = null;
  }
  capDrawForm(ctx);
  capDrawResult(ctx);
}

function capPlan(ctx, button) {
  const inputs = button ? capReadForm(ctx) : ctx.form.inputs;
  return capBusy(ctx, button, "Checking…", async () => {
    ctx.form.result = await api("api/capacity/plan", { method: "POST", body: { cluster: ctx.node.id, inputs: { ...inputs, double: !!inputs.replicas.double } } });
  });
}

function capFromYaml(ctx, button) {
  const text = $("cap-yaml").value;
  return capBusy(ctx, button, "Reading…", async () => {
    const found = await api("api/capacity/yaml", { method: "POST", body: { text } });
    Object.assign(ctx.form, { inputs: { ...CAP_NEW(), ...found }, note: "" });
  });
}

async function capWhatIf(ctx, button) {
  const out = $("cap-wi-out");
  button.disabled = true;
  try {
    const r = await api("api/capacity/pool", { method: "POST", body: { cluster: ctx.node.id, pool: $("cap-wi-pool").value,
      vm_size: $("cap-wi-size").value.trim(), max_nodes: $("cap-wi-max").value.trim() } });
    out.innerHTML = capWhatIfOut(r);
  } catch (error) {
    out.innerHTML = `<p class="error-text" role="alert">${esc(error.message)}</p>`;
  } finally {
    button.disabled = false;
  }
}

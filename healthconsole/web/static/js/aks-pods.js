"use strict";

// ---------------------------------------------------------------- pod details (Workloads)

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
// Red as in What's wrong now: a container that can't start (podStuck), or one killed for memory lately.
const containerTone = (c) => (podStuck(c) ? "critical" : CONTAINER_STATE[c.state] || "unknown");
// Kubernetes' "back-off 5m0s restarting failed container=…" in words; any other message as it is.
function stateDetailHtml(detail) {
  const wait = /^back-off (?:(\d+)m)?(?:(\d+)s)? restarting/.exec(detail || "");
  if (!wait) return detail ? `<div class="muted ai-msg">${esc(detail)}</div>` : "";
  const every = [Number(wait[1]) && `${wait[1]} min`, Number(wait[2]) && `${wait[2]} s`].filter(Boolean).join(" ");
  return `<div class="muted" title="${esc(detail)}">It keeps stopping, so Kubernetes waits ${every || "a little"} before each new try.</div>`;
}
function lastExitHtml(c) {
  const e = c.last_exit;
  if (!e) return "–";
  const at = e.at ? `<div class="muted">${seen(e.at)}</div>` : "", code = e.code != null ? `exit ${esc(e.code)}` : "";
  if (!e.oom) return `${esc(e.reason || "?")}${code ? ` <span class="muted">(${code})</span>` : ""}${at}`;
  const limit = !c.memory ? "" : c.memory.limit ? `Its memory limit is ${memText(c.memory.limit)}.` : "It has no memory limit.";
  return `<span${e.recent ? ' class="worse"' : ""}>Killed for memory</span> <span class="muted">(${["OOMKilled", code].filter(Boolean).join(", ")})</span>${limit ? `<div>${limit}</div>` : ""}${at}`;
}
function podDetailHtml(d, clusterId) {
  const s = d.summary;
  const where = [s.node && `node ${esc(s.node)}${s.pool ? ` <span class="muted">(${esc(s.pool)})</span>` : ""}`, s.zone && `zone ${esc(s.zone)}`,
    s.pod_ip && `IP ${esc(s.pod_ip)}`, s.qos && `QoS ${esc(s.qos)}`, s.started && `started ${seen(s.started)}`].filter(Boolean).join(" · ");
  const owner = s.owner && !s.owner.startsWith("Pod/") ? ` · owned by ${workloadButton(s.namespace, s.owner)}` : "";
  const gaps = d.missing.length ? noticeHtml(`The Kubernetes API couldn't be read (${d.why_not_api || "no reason given"}), so this comes from Container Insights: ${d.missing.join(", ")} aren't available from it.`) : "";
  const conditions = d.conditions.length ? `<h5>Conditions</h5>${table(["Condition", "Status", "Reason", "Since"], d.conditions.map((c) => [
    c.type, markup(c.status === "True" ? pillHtml("healthy", "True") : c.reason === "PodCompleted" ? esc(c.status) : pillHtml("warning", c.status || "?")),
    markup(`${esc(c.reason || "–")}${c.message ? `<div class="muted ai-msg">${esc(c.message)}</div>` : ""}`), markup(c.at ? seen(c.at) : "–")]), "pod-conditions")}` : "";
  const probes = (c) => Object.entries(c.probes || {}).filter(([, p]) => p).map(([k, p]) => `${k}: ${esc(p.how)}${p.periodSeconds ? ` every ${p.periodSeconds}s` : ""}`).join("<br>") || '<span class="muted">none</span>';
  const res = (c) => (c.memory ? [["CPU", c.cpu, cpuText], ["Memory", c.memory, memText]].map(([what, r, text]) =>
    `<div>${what}: ${reservedText(r.request, r.limit, text)}${r.used != null ? ` <span class="muted">(uses ${text(r.used)} now)</span>` : ""}</div>`).join("") : '<span class="muted">not known</span>');
  const containers = `<h5>Containers</h5>${table(["Container", "State now", "Ready", "Restarts", "Last exit", "Request and limit", "Probes", ""], d.containers.map((c) => [
    markup(`<strong>${esc(c.name)}</strong>${c.role !== "app" ? ` <span class="muted">${esc(c.role)}</span>` : ""}${c.image ? `<div class="muted ai-msg">${esc(c.image)}</div>` : ""}`),
    markup(`${pillHtml(containerTone(c), c.state || "?")} ${esc(c.reason)}${stateDetailHtml(c.detail)}`),
    markup(c.ready == null ? "–" : c.ready ? "yes" : s.phase === "Succeeded" ? "no" : pillHtml(podStuck(c) ? "critical" : "warning", "no")), markup(fmt(c.restarts || 0)), markup(lastExitHtml(c)), markup(res(c)), markup(d.missing.includes("probes") ? "–" : probes(c)),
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

"use strict";

// ---------------------------------------------------------------- YAML: a workload's tab, one object's view, what changed
// The YAML tab: a row of chips per group picks one thing, shown below in one place (never a scroll to find it).
const YAML_GROUPS = [["workload", "This workload"], ["config", "Config it uses"], ["traffic", "Traffic"], ["namespace", "Namespace rules"]];
function workloadYamlHtml(y) {
  const chip = (key, label, title = "") => `<button type="button" class="yaml-chip" data-yaml-pick="${esc(key)}"${title ? ` title="${esc(title)}"` : ""}>${label}</button>`;
  const kept = (y.history.kept || []).length;
  const rows = YAML_GROUPS.map(([group, label]) => {
    const chips = y.objects.map((o, i) => [o, i]).filter(([o]) => o.group === group).map(([o, i]) => chip(`o${i}`, `${esc(o.kind)} <span class="muted">${esc(o.name)}</span>`));
    if (group === "workload") {
      chips.splice(1, 0, chip("changes", `Changes between versions <span class="muted">${kept ? `${fmt(kept)} older kept` : "none kept"}</span>`, "What changed in the pod template from one revision to the next"));
      chips.push(chip("pods", "A running pod", "What actually runs: webhooks can add sidecars or default limits the template doesn't have"));
    }
    if (group === "config" && y.secrets.length) chips.push(`<span class="muted" title="A Secret's content is never read">Secrets, names only: ${esc(y.secrets.join(", "))}</span>`);
    if (group === "traffic" && !chips.length) chips.push('<span class="muted">No Service selects its pods, and no NetworkPolicy applies to them.</span>');
    if (group === "namespace" && !chips.length) chips.push('<span class="muted">No LimitRange or ResourceQuota in this namespace.</span>');
    return chips.length ? `<div class="yaml-group"><span class="muted">${label}</span><div>${chips.join("")}</div></div>` : "";
  }).join("");
  const unread = Object.entries(y.unreadable || {});
  return `${unread.length ? noticeHtml(`Not everything could be read (missing here doesn't mean absent): ${unread.map(([k, why]) => `${k}: ${why}`).join("; ")}`) : ""}
    <div class="yaml-picker">${rows}</div><div class="yaml-shown"></div>`;
}

function wireWorkloadYaml(box, y, d, clusterId, target) {
  const shown = box.querySelector(".yaml-shown");
  const pods = {};  // each pod's YAML, read once while this tab is open
  const showPod = async (pod) => {
    const out = shown.querySelector(".yaml-pod-out");
    if (!out) return;
    shown.querySelectorAll("[data-yaml-pod]").forEach((b) => { const on = b.dataset.yamlPod === pod; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); });
    out.dataset.pod = pod;
    out.innerHTML = loading(`Reading ${esc(pod)}'s YAML…`);
    const y = await once(pods, pod, () => api("api/kube/yaml", { params: { cluster: clusterId, namespace: d.overview.namespace, kind: "Pod", name: pod } }));
    if (out.isConnected && out.dataset.pod === pod) out.innerHTML = y.error || !y.available ? noticeHtml(y.error || y.reason) : yamlViewHtml(y, clusterId);
  };
  const show = (key) => {
    box.querySelectorAll("[data-yaml-pick]").forEach((b) => b.classList.toggle("on", b.dataset.yamlPick === key));
    shown.innerHTML = key === "changes" ? yamlChangesHtml(y.history, target)
      : key === "pods" ? yamlPodsHtml(d)
        : yamlObjectHtml(y.objects[Number(key.slice(1))], y, clusterId);
    const first = key === "pods" && shown.querySelector("[data-yaml-pod]");
    if (first) showPod(first.dataset.yamlPod);
  };
  shown.addEventListener("click", (event) => { const pod = event.target.closest("[data-yaml-pod]"); if (pod) showPod(pod.dataset.yamlPod); });
  box.querySelector(".yaml-picker").addEventListener("click", (event) => {
    const pick = event.target.closest("[data-yaml-pick]");
    if (pick) show(pick.dataset.yamlPick);
  });
  shown.addEventListener("change", (event) => {
    if (event.target.matches("[data-diff-against]")) shown.querySelector(".yaml-diff-out").innerHTML = diffHtml(y.history, Number(event.target.value), target);
  });
  show(y.objects.length ? "o0" : "changes");
}

function yamlObjectHtml(o, y, clusterId) {
  if (!o) return "";
  let extra = "";
  if (o.kind === "Service") {
    const svc = (y.services || []).find((s) => s.service === o.name) || { pods: [], ports: [] };
    const ready = svc.pods.filter((p) => p.ready).length;
    extra = `<p><strong>${fmt(ready)} of ${fmt(svc.pods.length)} pod(s) ready behind it</strong> <span class="muted">· ${esc(svc.type)}${svc.cluster_ip ? ` ${esc(svc.cluster_ip)}` : ""}
      · ports ${esc(svc.ports.join(", ") || "none")}</span></p>
      ${svc.pods.length ? table(["Pod behind it", "Ready", "Node"], svc.pods.map((p) => [p.pod,
        markup(p.ready ? '<span class="ok">ready</span>' : `<span class="txt-critical">not ready</span>${p.terminating ? ' <span class="muted">(terminating)</span>' : ""}`),
        p.node]), "yaml-endpoints") : '<p class="txt-warning">No pod behind it: traffic sent to it has nowhere to go.</p>'}`;
  }
  if (o.kind === "LimitRange" && (y.container_defaults || []).length) {
    extra = `<p class="muted">What a container gets when it sets none itself (why a request or limit can appear that the YAML above doesn't set):</p>
      <ul>${y.container_defaults.filter((f) => f.startsWith(`${o.name}:`)).map((f) => `<li>${esc(f.slice(o.name.length + 2))}</li>`).join("")}</ul>`;
  }
  return `<h5>${esc(o.kind)} ${esc(o.name)}${o.note ? ` <span class="muted">· ${esc(o.note)}</span>` : ""}</h5>${extra}${yamlViewHtml(o, clusterId)}`;
}

function yamlPodsHtml(d) {
  const pods = (d.pods || []).slice(0, 10);
  return `<h5>A running pod</h5><p class="muted">A pod's own YAML is what actually runs: admission webhooks can add containers (a service-mesh sidecar),
    default requests or limits, or volumes the template doesn't have. Pick a pod to see its YAML.</p>
    ${pods.length ? `<p>${pods.map((p) => `<button type="button" class="yaml-chip" data-yaml-pod="${esc(p.pod)}">${esc(p.pod)}</button>`).join(" ")}</p>${(d.pods || []).length > pods.length ? `<p class="muted">The first ${pods.length} of ${fmt(d.pods.length)}; all are on Pods &amp; events.</p>` : ""}<div class="yaml-pod-out"></div>`
      : '<p class="muted">No pod is running now.</p>'}`;
}

function yamlChangesHtml(hist, target) {
  if (!hist.current) {
    return `<h5>Changes between versions</h5><p class="muted">No revision of it could be read: Kubernetes keeps them as ReplicaSets (a Deployment) or
      ControllerRevisions (a StatefulSet or DaemonSet), and none were found for this ${esc(target.kind)}.</p>`;
  }
  const c = hist.current, when = (r) => (r.created ? `${seen(r.created)}` : "time unknown");
  const head = `<h5>Changes between versions</h5>
    <p>Now running <strong>revision ${fmt(c.revision)}</strong>, since ${when(c)} <span class="muted">(${esc(c.from)})</span>.</p>`;
  if (!hist.kept.length) {
    return `${head}<p class="muted">Only this revision is kept, so there's nothing to compare. Kubernetes keeps older ones up to the workload's
      <code>revisionHistoryLimit</code> (10 unless set).</p>`;
  }
  return `${head}<p><label>Compared with <select data-diff-against>${hist.kept.map((r) => `<option value="${r.revision}">revision ${fmt(r.revision)} · started ${esc(sinceText(r.created))} ago</option>`).join("")}</select></label></p>
    <p class="muted">Only the pod template is compared: images, env, requests and limits, probes, volumes, labels and annotations. Env values are never shown; one
      that changed reads <code>‹hidden: changed›</code>. Lines with − were in the older revision, lines with + are in the current one.</p>
    <div class="yaml-diff-out">${diffHtml(hist, hist.kept[0].revision, target)}</div>`;
}

function diffHtml(hist, revision, target) {
  const r = hist.kept.find((k) => k.revision === revision);
  if (!r) return "";
  const cmd = `kubectl rollout history ${target.kind.toLowerCase()}/${target.workload} -n ${target.namespace} --revision=`;
  const tools = `<p class="muted">The same with kubectl: <code>${esc(cmd)}${r.revision}</code> and <code>${esc(cmd)}${hist.current.revision}</code></p>`;
  if (!r.diff.lines.length) return `<p class="ok">✓ The pod templates of revisions ${fmt(r.revision)} and ${fmt(hist.current.revision)} are the same.</p>${tools}`;
  const cls = { "+": "d-add", "-": "d-del", "@": "d-hunk", " ": "d-ctx" };
  return `<pre class="yaml diff">${r.diff.lines.map(([op, text]) => (op === "@" ? '<span class="d-hunk">⋯</span>'
    : `<span class="${cls[op]}">${op === " " ? " " : op} ${esc(text)}</span>`)).join("")}</pre>
    ${r.diff.truncated ? '<p class="muted">The first 400 changed lines; the rest are left out.</p>' : ""}${tools}`;
}

// The real object as `kubectl get -o yaml` shows it. Env (and ConfigMap) values come hidden; Show values reads it again
// with them (`api/kube/yaml`, values=1), for this view only. Find marks every match and jumps to the first.
const yamlHiddenNote = (y) => (y.kind === "ConfigMap" ? "Its values are hidden (‹hidden›): config sometimes holds passwords."
  : "Env values are hidden (‹hidden›); references to Secrets and ConfigMaps show their names.");
function yamlViewHtml(y, clusterId) {
  if (!y) return "";
  const target = esc(JSON.stringify({ cluster: clusterId, namespace: y.namespace, kind: y.kind, name: y.name }));
  const hidden = yamlHiddenNote(y);
  return `<div class="yaml-one" data-yaml="${target}">
    <div class="yaml-tools"><input type="search" data-yaml-find placeholder="Find in this YAML" aria-label="Find in this YAML"> <span class="muted" data-yaml-hits></span>
      ${y.hides ? ` · <label class="inline"><input type="checkbox" data-yaml-values> Show ${y.kind === "ConfigMap" ? "" : "env "}values</label>` : ""}
      · <button type="button" class="link" data-yaml-copy>Copy</button> · <code class="muted" title="The same with kubectl">${esc(y.command)}</code></div>
    <p class="muted yaml-note" data-hidden="${esc(hidden)}">${y.hides ? esc(hidden) : "As the API returned it, less managedFields."}</p>
    <pre class="yaml">${esc(y.yaml)}</pre></div>`;
}

function findInYaml(view) {
  const pre = view.querySelector("pre.yaml"), input = view.querySelector("[data-yaml-find]"), hits = view.querySelector("[data-yaml-hits]");
  if (!pre || !input) return;
  const text = pre.textContent, word = input.value.trim();
  if (!word) { pre.textContent = text; hits.textContent = ""; return; }
  const safe = word.replace(/[.*+?^$|()[\]{}\\]/g, "\\$&");
  const parts = text.split(new RegExp(`(${safe})`, "i"));
  pre.innerHTML = parts.map((part, i) => (i % 2 ? `<mark>${esc(part)}</mark>` : esc(part))).join("");
  const n = (parts.length - 1) / 2;
  hits.textContent = n ? `${fmt(n)} match${n === 1 ? "" : "es"}` : "no match";
  pre.querySelector("mark")?.scrollIntoView({ block: "nearest" });
}
document.addEventListener("input", (event) => { if (event.target.matches("[data-yaml-find]")) findInYaml(event.target.closest("[data-yaml]")); });

document.addEventListener("change", async (event) => {
  const box = event.target.closest("[data-yaml-values]");
  if (!box) return;
  const fold = box.closest("[data-yaml]"), pre = fold.querySelector("pre.yaml"), note = fold.querySelector(".yaml-note");
  if (pre.masked == null) pre.masked = pre.textContent;
  if (!box.checked) { pre.textContent = pre.masked; note.textContent = note.dataset.hidden; findInYaml(fold); return; }
  pre.textContent = "Reading it again with its values…";
  const y = await api("api/kube/yaml", { params: { ...JSON.parse(fold.dataset.yaml), values: "1" } }).catch((error) => ({ available: false, reason: error.message }));
  if (!box.checked) return;
  if (!y.available) { box.checked = false; pre.textContent = pre.masked; note.textContent = y.reason; return; }
  pre.textContent = y.yaml;
  findInYaml(fold);
  note.innerHTML = `${pillHtml("warning", "values shown")} Anyone who can see this screen sees them: mind screen sharing. Unticking hides them again.`;
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-yaml-copy]");
  if (button) copyText(button.closest("[data-yaml]").querySelector("pre.yaml").textContent, button);
});

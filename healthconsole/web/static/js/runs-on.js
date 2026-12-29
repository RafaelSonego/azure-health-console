"use strict";

// What a resource runs on (core/explore/runs_on.py), on every resource's Overview: what sits in the resource group
// Azure manages for it and the hosting its settings name, with Resource Health now; then Azure's own events about the
// virtual machines and scale sets among them (a failing host, a redeploy). A problem underneath joins Needs attention.
const RUNS_ON_SHOWN = 12;  // rows before "Show N more"
const UNDER_STATE = { Unavailable: "critical", Degraded: "warning", Unknown: "unknown", Available: "healthy" };
// The same card both ways: what a resource runs on, and what runs on it (a plan's apps, an environment's container apps).
const UNDER_VIEW = {
  "runs-on": { title: "What it runs on", as: "it runs on", hint: "A problem underneath often shows up here first." },
  hosted: { title: "What runs on it", as: "running on it", hint: "Everything whose own settings name this as where it runs." },
};

// What runs on it: shown only when something does.
async function renderHosted(node) {
  const data = await exploreGet("hosted", node).catch((error) => ({ resources: [], groups: [], errors: [error.message] }));
  const box = $("ov-hosted");
  if (!box || !state.exploreNode || state.exploreNode.id !== node.id) return;
  if (!data.resources.length && !data.errors.length) return;
  box.classList.remove("hidden");
  box.innerHTML = runsOnHtml(data, false, "hosted");
  underAttention(runsOnAttentionRows(data, "hosted"));
}

async function renderRunsOn(node) {
  const data = await exploreGet("runs-on", node).catch((error) => ({ resources: [], groups: [], errors: [error.message] }));
  const box = $("ov-runs-on");
  if (!box || !state.exploreNode || state.exploreNode.id !== node.id) return;
  if (!data.resources.length && !data.errors.length) return;  // nothing underneath: the card stays hidden
  const asks = data.resources.some((r) => r.compute) && node.type !== AKS_TYPE;  // a cluster's are in Needs attention already
  box.classList.remove("hidden");
  box.innerHTML = runsOnHtml(data, asks);
  underAttention(runsOnAttentionRows(data));
  if (!asks) return;
  const host = await exploreGet("runs-on-events", node).catch((error) => ({ available: false, reason: error.message }));
  if (!$("ov-runs-on-events") || !state.exploreNode || state.exploreNode.id !== node.id) return;
  $("ov-runs-on-events").innerHTML = runsOnEventsHtml(host);
  underAttention(hostAheadNodes(host).map(([name, v]) => ["critical", `Azure will move ${name} off a failing server`,
    "Azure's own events about a virtual machine it runs on", vmTarget(v.vm_id)]));
}

// A scale-set instance opens its scale set's Instances tab; a plain VM its own page.
const vmTarget = (vmId) => (/\/virtualMachineScaleSets\/[^/]+\/virtualMachines\//i.test(vmId)
  ? { id: vmId.replace(/\/virtualMachines\/[^/]+$/i, ""), tab: "instances" } : { id: vmId, tab: "overview" });

const openUnder = (r) => ({ id: r.id, tab: r.type === SCALE_SET_TYPE ? "instances" : "overview" });
const openUnderButton = (target, text) => `<button type="button" class="link" data-open-under="${esc(JSON.stringify(target))}">${text}</button>`;

// Problems underneath, as Needs attention rows: [status, text, from where, what to open].
function runsOnAttentionRows(data, view = "runs-on") {
  return data.resources.filter((r) => ["Unavailable", "Degraded"].includes(r.health)).map((r) => [UNDER_STATE[r.health],
    `${r.name} is ${r.health.toLowerCase()} now`, `${r.display_type} ${UNDER_VIEW[view].as} · Resource Health: ${r.health_summary || r.health}`, openUnder(r)]);
}

function underAttention(rows) {
  const slot = $("ov-under");
  if (!slot || !rows.length) return;
  slot.insertAdjacentHTML("beforeend", rows.map(([status, text, what, target]) => attnRowHtml(status, openUnderButton(target, esc(text)), esc(what))).join(""));
  signalsNoneNote();
}

function runsOnHtml(data, asks, view = "runs-on") {
  const rows = data.resources, bad = rows.filter((r) => ["Unavailable", "Degraded"].includes(r.health)), text = UNDER_VIEW[view];
  const where = [data.groups.length ? `the resource group Azure manages for it (${data.groups.map(esc).join(", ")})` : "",
    rows.some((r) => r.via === "named") ? "its own settings" : ""].filter(Boolean).join(" and ");
  const line = (r) => [markup(openUnderButton(openUnder(r), `<strong>${esc(r.name)}</strong>`)), r.display_type,
    markup(r.health ? `<span title="${esc(r.health_summary)}">${pill(UNDER_STATE[r.health] || "unknown")} ${esc(r.health)}</span>` : '<span class="muted">not reported</span>'),
    ...(view === "hosted" ? [r.group] : [r.via === "managed" ? `managed group ${r.group}` : "named in its settings"])];
  const cols = ["Resource", "Type", "Health now", view === "hosted" ? "Resource group" : "Found in"];
  return `<h4>${text.title} <span class="muted">· ${fmt(rows.length)}${data.truncated ? "+" : ""} resource${rows.length === 1 ? "" : "s"}, health now from Azure</span></h4>
    ${noticesHtml(data.errors)}
    <p>${bad.length ? `${pill(bad.some((r) => r.health === "Unavailable") ? "critical" : "warning")} <strong>${fmt(bad.length)} with a problem now</strong>`
      : `<span class="ok">✓ No problem reported now for what ${view === "hosted" ? "runs on it" : "it runs on"}</span>`}
      <br><span class="muted">${text.hint} ${view === "hosted" ? "" : `Found from ${where || "Azure"}. `}Click one to open it.</span></p>
    ${table(cols, rows.slice(0, RUNS_ON_SHOWN).map(line), view)}
    ${rows.length > RUNS_ON_SHOWN ? `<details><summary>Show ${fmt(rows.length - RUNS_ON_SHOWN)} more</summary>${table(cols, rows.slice(RUNS_ON_SHOWN).map(line), `${view}-more`)}</details>` : ""}
    ${asks ? `<div id="ov-runs-on-events">${loading("Reading Azure's own events about the virtual machines underneath…")}</div>` : ""}`;
}

// Azure's own events about the VMs underneath: one it will move (and by when), others with events, ones replaced since.
function runsOnEventsHtml(host) {
  const days = `last ${fmt(host.days || 30)} days`;
  if (!host.available) return `<p class="muted">Azure's own events about the virtual machines underneath couldn't be read: ${esc(host.reason || "")}</p>`;
  const nodes = Object.entries(host.nodes || {}), ahead = hostAheadNodes(host);
  const failed = host.failed ? ` <span class="txt-warning">· ${fmt(host.failed)} couldn't be read${host.errors && host.errors.length ? `: ${esc(host.errors[0])}` : ""}</span>` : "";
  const sets = (host.scale_sets || []).filter((s) => s.events);
  const setLinks = sets.length ? `<br><span class="muted">Day by day:</span> ${sets.map((s) => `${openUnderButton({ id: s.id, tab: "instances" }, esc(s.name))}
    <span class="muted">${fmt(s.events)} event${s.events === 1 ? "" : "s"}${s.azure ? `, ${fmt(s.azure)} from Azure` : ""}</span>`).join(" · ")}` : "";
  if (!nodes.length) return `<h5>Azure's own events about its virtual machines <span class="muted">· ${esc(days)}</span></h5>
    <p>${host.failed ? '<span class="muted">Azure reported no problem for the ones read</span>' : `<span class="ok">✓ Azure reported no problem with any of the ${fmt(host.read || 0)} virtual machine${host.read === 1 ? "" : "s"}</span>`}${failed}${setLinks}</p>`;
  const open = nodes.some(([, v]) => !v.gone && !v.recovered);
  return `<h5>Azure's own events about its virtual machines <span class="muted">· ${esc(days)}</span></h5>
    <p>${pill(ahead.length ? "critical" : open ? "warning" : "info")} <strong>Azure reported problems with ${nodes.length === 1 ? "1 virtual machine" : `${fmt(nodes.length)} virtual machines`}</strong>${open ? "" : ": all over now"}${failed}
      ${ahead.map(([name, v]) => `<br><span class="txt-critical">Azure moves <strong>${esc(name)}</strong> off a failing server by ${dueHtml(v.events.find((e) => e.deadline && !e.deadline_passed).deadline)}</span>`).join("")}
      ${setLinks}<br><span class="muted">These come from Azure itself, not from anyone on your team.</span></p>
    ${nodes.map(([name, v]) => `<details><summary><strong>${esc(name)}</strong>${v.gone ? ' <span class="muted">· removed since</span>' : v.recovered ? ' <span class="muted">· healthy now</span>' : ""}
      <span class="muted">· ${esc(v.events[0].title)}${v.events.length > 1 ? ` +${v.events.length - 1}` : ""}</span></summary>${azureEventsTable(v.events)}</details>`).join("")}`;
}

// A resource underneath opens in its own check, on its Instances tab for a scale set.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-open-under]");
  if (!button) return;
  const { id, tab } = JSON.parse(button.dataset.openUnder);
  openResource({ kind: "resource", id, name: id.split("/").pop() }, { node: id.toLowerCase(), tab });
});

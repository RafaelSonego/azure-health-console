"use strict";

// A scale set's instances and its health day by day (core/explore/vmss.py): its Instances tab, and under a cluster's
// Nodes tab for each pool. Azure's own events (a failing host, a redeploy) come before anything else.
const DAY_WORDS = { critical: "unhealthy", warning: "degraded", unknown: "unknown", ok: "available" };
const RAISED_BY = { PlatformInitiated: "Azure", UserInitiated: "Your side: a person, AKS or the autoscaler" };

async function tabInstances(node, body) {
  body.innerHTML = scaleSetHealthHtml(await exploreGet("scale-set", node), node.id);
}

// Where it comes from, with the scale set's own names filled in.
function scaleSetHow(id) {
  const [, , sub, , group, , , , name] = id.split("/").map(shellArg);
  return { from: "Resource Health keeps the scale set's history; the scale set's Activity Log names the instance of each event, removed ones too. With the Azure CLI:",
    cmd: `az vmss list-instances --subscription ${sub} -g ${group} -n ${name} --expand instanceView -o table
az rest --method get --url ${shellArg(`https://management.azure.com${id}/providers/Microsoft.ResourceHealth/availabilityStatuses?api-version=2025-05-01`)}
az monitor activity-log list --subscription ${sub} --resource-id ${shellArg(id)} --offset 30d --query "[?category.value=='ResourceHealth'].{when:eventTimestamp, instance:resourceId, what:properties.title, cause:properties.cause}" -o table`,
    note: "Resource Health keeps no history for each instance, only for the scale set, so the instance comes from the Activity Log." };
}

const dayText = (day) => new Date(`${day}T00:00:00Z`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const instanceText = (i) => (i.instance === "" ? "The scale set as a whole" : i.name || `instance ${i.instance}`);

function scaleSetHealthHtml(data, id) {
  const days = data.days || 30, history = data.history || [], instances = data.instances || [], gone = data.gone || [];
  const azure = [...instances, ...gone].filter((r) => (r.azure || []).length);
  return `${noticesHtml(data.errors)}${data.partial ? noticeHtml("The Activity Log had more events than were read: the oldest days may miss some instances' events.") : ""}
    <p>${scaleSetNowHtml(data.now)}${azure.length ? `<br>${pill(azure.some((r) => !gone.includes(r) && !r.recovered) ? "warning" : "info")} Azure raised events itself about ${azure.map((r) => `<strong>${esc(r.name)}</strong>${gone.includes(r) ? " (removed since)" : r.recovered ? " (healthy now)" : ""}`).join(", ")}` : ""}</p>
    <h4>Instances now</h4>${instancesTable(instances, days)}
    ${gone.length ? removedHtml(gone, days) : ""}
    <h4>Day by day <span class="muted">(last ${fmt(days)} days)</span></h4>${scaleSetHistoryHtml(history, days, id)}`;
}

// What Resource Health says about the scale set now: what you came for, ahead of its history.
function scaleSetNowHtml(now) {
  if (!now) return '<span class="muted">Resource Health gave no state for it now.</span>';
  const status = UNDER_STATE[now.state] || "unknown";
  return `${pill(status)} <strong>${now.state === "Available" ? "Available now" : `${esc(now.state)} now`}</strong>${now.since
    ? ` <span class="muted">· since ${agoHtml(now.since)}</span>` : ""}${now.summary ? `<br><span class="muted">${esc(now.summary)}</span>` : ""}`;
}

// Instances replaced in these days: one row each, folded, since they're often many and none of them runs now.
function removedHtml(gone, days) {
  const azure = gone.filter((g) => (g.azure || []).length).length;
  return `<h4 data-fold>Removed since <span class="muted">(${fmt(gone.length)} instance${gone.length === 1 ? "" : "s"} replaced in ${fmt(days)} days${azure ? `, ${fmt(azure)} after Azure's own events` : ""})</span></h4>
    ${table(["Instance (node)", `Health events, ${days} days`, "Raised by Azure"], gone.map((g) => [markup(`<strong>${esc(g.name)}</strong>`),
      markup(fmt(g.events || 0)), markup(azureCell(g.azure, true))]), "scale-set-removed")}`;
}

function scaleSetHistoryHtml(history, days, id) {
  const bad = history.filter((d) => d.worst === "critical" || d.worst === "warning");
  const events = history.reduce((n, d) => n + d.count, 0);
  const head = bad.length
    ? `${pill("info")} <strong>Its health changed on ${fmt(bad.length)} of the last ${fmt(days)} days</strong>
      <span class="muted">· ${fmt(events)} health event${events === 1 ? "" : "s"}</span>`
    : `<span class="ok">✓ No health problem in the last ${fmt(days)} days</span>`;
  return `<p>${head} ${kubeHowButton("scale-set", scaleSetHow(id))}
      <br><span class="muted">A health event is Azure noting a change, such as one virtual machine becoming unavailable. Days are in UTC, like the portal's.</span></p>
    ${history.length ? `<p class="muted">Newest first, only days with something. Open a day to see which instance and what happened.</p>
      ${history.map(dayHtml).join("")}` : `<p class="muted">Nothing in the last ${fmt(days)} days.</p>`}`;
}

const azureCell = (azure, over) => ((azure || []).length ? `<details><summary class="${over ? "" : "txt-warning"}">${esc(azure[0].title)}${azure.length > 1 ? ` +${azure.length - 1}` : ""}</summary>${azureEventsTable(azure)}</details>`
  : '<span class="muted">nothing</span>');

function instancesTable(rows, days) {
  return table(["Instance (node)", "Power", "Health now", `Health events, ${days} days`, "Raised by Azure"], rows.map((r) => [
    markup(`<strong>${esc(r.name || `instance ${r.instance}`)}</strong> <span class="muted">#${esc(r.instance)}</span>`),
    markup(r.power === "running" ? esc(r.power) : `<span class="txt-warning">${esc(r.power || "unknown")}</span>`),
    markup(r.health ? `<span class="${r.health === "Available" ? "ok" : "txt-critical"}" title="${esc(r.health_summary || "")}">${esc(r.health)}</span>` : '<span class="muted">–</span>'),
    markup(fmt(r.events || 0)),
    markup(azureCell(r.azure, r.recovered))]),
  "scale-set-instances");
}

function dayHtml(day) {
  const named = day.instances.filter((i) => i.instance !== "");
  return `<details class="scale-set-day"><summary>${day.worst ? pill(day.worst === "ok" ? "healthy" : day.worst) : ""} <strong>${esc(dayText(day.day))}</strong>
      <span class="muted">· ${day.count ? `${fmt(day.count)} health event${day.count === 1 ? "" : "s"}, worst ${esc(DAY_WORDS[day.worst] || day.worst)}` : "the scale set itself stayed the same; events about an instance"}
      ${named.length ? `· ${named.slice(0, 3).map((i) => esc(instanceText(i))).join(", ")}${named.length > 3 ? ` +${named.length - 3}` : ""}` : ""}</span></summary>
    ${day.messages.length ? `<p class="muted">Resource Health said: ${day.messages.map((m) => `“${esc(m.text)}” ×${fmt(m.count)}`).join("; ")}</p>` : ""}
    ${day.instances.map((i) => `<h5>${esc(instanceText(i))}${i.gone ? ' <span class="muted">· removed since</span>' : ""}</h5>
      ${table(["What happened", "Raised by", "Times", "First", "Last", "Message"], i.events.map((e) => [e.title, RAISED_BY[e.cause] || "Unknown",
        markup(fmt(e.count)), markup(agoHtml(e.first)), markup(agoHtml(e.last)), markup(longText(e.details || ""))]), "scale-set-day")}`).join("")}</details>`;
}

// Under the Nodes tab: each pool's scale set, the busiest first; a click shows its health day by day below.
function poolHealthHtml(sets, days) {
  if (!sets.length) return "";
  const ranked = [...sets].sort((a, b) => (b.azure || 0) - (a.azure || 0) || (b.events || 0) - (a.events || 0));
  return `<div class="scale-sets"><p><strong>Each pool's health, last ${fmt(days)} days</strong> <span class="muted">(its virtual machine scale set: instances and health day by day)</span><br>
    ${ranked.map((s) => `<button type="button" class="link" data-scale-set="${esc(s.id)}" aria-expanded="false">${esc(s.pool || s.name)}</button>
      <span class="muted">${s.events === undefined ? "not read" : `${fmt(s.events)} event${s.events === 1 ? "" : "s"}${s.azure ? `, ${fmt(s.azure)} from Azure` : ""}`}</span>`).join(" · ")}</p>
    <div class="scale-set-slot"></div></div>`;
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-scale-set]");
  if (!button) return;
  const id = button.dataset.scaleSet, box = button.closest(".scale-sets"), slot = box.querySelector(".scale-set-slot");
  for (const other of box.querySelectorAll("[data-scale-set]")) other.setAttribute("aria-expanded", "false");
  if (slot.dataset.shown === id) { slot.dataset.shown = ""; slot.innerHTML = ""; return; }  // a second click closes it
  slot.dataset.shown = id;
  button.setAttribute("aria-expanded", "true");
  slot.innerHTML = loading(`Reading ${button.textContent}'s instances and health…`);
  try {
    const data = await exploreGet("scale-set", { id });
    if (slot.dataset.shown === id) slot.innerHTML = `<h4>${esc(button.textContent)} <span class="muted">· ${esc(id.split("/").pop())}</span></h4>${scaleSetHealthHtml(data, id)}`;
  } catch (error) {
    if (slot.dataset.shown === id) slot.innerHTML = errorHtml(error);
  }
});

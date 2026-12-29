"use strict";

function noticesHtml(texts) {
  return (texts || []).map(noticeHtml).join("");
}

// Keyed by the lower-case ID: Triage's matches and a check's resource can spell the same ID differently.
async function exploreGet(view, node, params = {}) {
  const key = `${node.id.toLowerCase()}|${view}|${JSON.stringify(params)}`;
  if (!exploreCache.has(key)) {
    exploreAt.set(key, Date.now());
    exploreCache.set(key, api(`api/explore/${view}`, { params: { id: node.id, ...params } })
      .catch((error) => { exploreCache.delete(key); throw error; }));
  }
  return exploreCache.get(key);
}

// A new check reads again, except detector answers under 10 minutes old: the server keeps them as long, and asking
// again would only wait on the ones that failed. The tab's Refresh still asks Azure.
const DIAG_KEEP_MS = 10 * 60000;
const exploreAt = new Map();
function clearExploreCache() {
  for (const key of [...exploreCache.keys()]) {
    if (key.split("|")[1] === "diagnostics" && Date.now() - (exploreAt.get(key) || 0) < DIAG_KEEP_MS) continue;
    exploreCache.delete(key);
    exploreAt.delete(key);
  }
}

const sameSub = (a, b) => JSON.stringify(a || {}) === JSON.stringify(b || {});
function showDetail(nodeId, tab = "overview", { push = false, sub = {} } = {}) {
  const node = state.snapshot.nodes.find((n) => n.id === nodeId);
  if (!node) return;
  state.exploreNode = node;
  const portal = `${PORTAL}/#@${state.snapshot.tenant_id}/resource${node.id}`;
  const tabs = personaTabs(allTabs());
  if (tab === "activity") tab = "timeline";  // the Activity tab became the Timeline
  if (!tabs.some(([key]) => key === tab)) tab = "overview";
  const visible = node.readable ? tabs.filter(([, , when]) => !when || when(node)) : [TABS[0]];
  if (!visible.some(([key]) => key === tab)) tab = "overview";
  const redraw = !push && state.detailNode === node.id && state.detailTab === tab && sameSub(state.subPage, sub);
  const scrolledPast = !redraw && startsAbovePinned($("tab-body"));  // the last tab was left scrolled down: this one starts at its top
  if (state.detailNode !== node.id) {  // a resource opens unfiltered, and on its first views unless page.remember_views
    Object.assign(state, { aksNsPick: null, aksSystem: false, aksCiHours: "" });
    forgetViews();
  }
  state.detailNode = node.id;
  state.detailTab = tab;
  state.subPage = { ...sub };
  state.subTitle = "";
  navRecord(push);
  const checked = state.target && state.target.kind !== "group" && sameId(node.id, state.snapshot.root_id);
  pageResource(checked ? node : null);
  $("detail").innerHTML = `${checked ? "" : `
    <div class="explore-head">
      <div>${resourceTitleHtml(node)}</div>
      <div class="explore-links"><button type="button" class="link" data-tab-refresh title="Read this tab again from Azure">Refresh</button>
        · <a href="${safeHref(portal)}" target="_blank" rel="noopener">Open in portal</a>
        ${node.readable ? ' · <a href="#" id="focus-node">Check from here</a>' : ""}
        ${watchButton({ id: node.id, name: node.name, kind: "resource" })}</div>
    </div>`}
    <nav class="tabs">${tabGroupsHtml(visible, tab)}</nav>
    <div id="tab-body" class="tab-body"></div>`;
  $("detail").classList.remove("hidden");
  pinUnder($("detail").querySelector(".tabs"), $("detail"), "--tabs-h");
  const focus = $("focus-node");
  if (focus) focus.addEventListener("click", (event) => {
    event.preventDefault();
    startSnapshot({ kind: "resource", id: node.id, name: node.name });
  });
  $("detail").querySelector(".tabs").addEventListener("click", (event) => {
    const key = event.target.closest("[data-tab]")?.dataset.tab;
    if (key) showDetail(node.id, key, { push: true });
  });
  for (const [key, badge] of Object.entries((state.tabBadges || {})[node.id] || {})) {
    const button = $("detail").querySelector(`.tabs [data-tab="${key}"]`);
    if (button) button.insertAdjacentHTML("beforeend", tabBadgeHtml(badge));
  }
  const body = $("tab-body"), drawn = renderTab(node, tab);
  if (scrolledPast) {
    body.style.minHeight = "100vh";  // a short "Loading…" can't pull the tabs down the screen
    scrollUnderPinned(body, 0, "auto");
    drawn.finally(() => { body.style.minHeight = ""; });
  }
  checkDiagnostics(node);
}

const resourceTitleHtml = (node, { group = true } = {}) => `<h3>${esc(node.name)} ${resourcePill(node)}</h3>
  <div class="muted">${esc([node.display_type, group && node.resource_group, node.location].filter(Boolean).join(" · "))}</div>`;

// The checked resource's name and actions join the page's header (D11); anything else open keeps its own header.
function pageResource(node) {
  $("res-title").innerHTML = node ? resourceTitleHtml(node, { group: false }) : "";
  for (const id of ["res-title", "res-refresh", "res-portal"]) $(id).classList.toggle("hidden", !node);
  if (node) $("res-portal").href = portalUrl({ resource: node.id });
}

document.addEventListener("click", (event) => {
  const node = state.exploreNode;
  if (!event.target.closest("[data-tab-refresh]") || !node) return;
  for (const key of [...exploreCache.keys()]) if (key.startsWith(`${node.id.toLowerCase()}|`)) exploreCache.delete(key);
  freshly(() => renderTab(node, state.detailTab));
});

async function renderTab(node, tab) {
  const body = $("tab-body");
  if (state.chart) { state.chart.destroy(); state.chart = null; }
  const renderers = { overview: tabOverview, metrics: tabMetrics, details: tabDetails, scaling: tabScaling,
    diagnostics: tabDiagnostics, timeline: tabTimeline, recommendations: tabRecommendations, vulnerabilities: tabVulnerabilities, workloads: tabWorkloads, nodes: tabNodes, instances: tabInstances, capacity: tabCapacity,
    kubectl: async (n, b) => { b.innerHTML = await tabKubectl(n); wireAksParts(b); },
    servicenow: tabServiceNow, appinsights: tabAppInsights, cost: tabCost, network: tabNetwork };
  body.innerHTML = loading("Loading…");
  try {
    await (tab.startsWith("tool-") ? tabTool(node, body, tab.slice(5)) : renderers[tab](node, body));
    fillPimHints(body);
    landOnTab(node, body);
  } catch (error) {
    const refused = error.payload && error.payload.kind === "access";
    if (refused) noteBlocked(node.id, node.name, error.payload.required);
    body.innerHTML = errorHtml(error) + (refused ? pimSlot(node.id, error.payload.required) : "");
    fillPimHints(body);
  }
}

// A signal's or event's links (alert_detail.links): the portal page of a resource or an alert, or a portal URL as given.
// A portal link without a directory opens in the browser's last one: with two tenants signed in, PIM could open in the other.
function tenantPortal(url) {
  const tenant = state.tenant || (state.snapshot && state.snapshot.tenant_id) || "";
  const here = (url || "").replace(/^https:\/\/portal\.azure\.com(?=[/#])/, PORTAL);
  return tenant && here.startsWith(`${PORTAL}/#`) && !here.startsWith(`${PORTAL}/#@`) ? here.replace(`${PORTAL}/#`, `${PORTAL}/#@${tenant}/`) : here;
}

function portalUrl(link) {
  const tenant = state.tenant || (state.snapshot && state.snapshot.tenant_id) || "";
  if (link.resource) return `${PORTAL}/#@${tenant}/resource${link.resource}`;
  if (link.health) return `${PORTAL}/#@${tenant}/blade/Microsoft_Azure_Health/AzureHealthBrowseBlade/${encodeURIComponent(link.health)}`;
  if (link.alert) return `${PORTAL}/#@${tenant}/blade/Microsoft_Azure_Monitoring_Alerts/AlertDetails.ReactView/alertId/${encodeURIComponent(link.alert)}`;
  return link.url || "";
}

// Rows and cards open only from a control in them, never from a stray click (selecting text, misclicks).
const browseButtonHtml = (label = "Open", { title = "Open its page in Browse" } = {}) => `<button type="button" class="link open-browse" data-go${
  title ? ` title="${esc(title)}"` : ""}>${esc(label)}</button>`;
document.addEventListener("click", (event) => {
  if (event.target.closest("tr[data-open], li[data-open], li[data-show-view]")
    && !event.target.closest("button, a, input, select, label, summary")) event.stopPropagation();
}, true);

// "↗" to a resource (or one of its pages) in the Azure portal, in a new tab; clicking it never opens the row it sits in.
function portalLinkHtml(id, { label = "↗", page = "", title = "Open in the Azure portal" } = {}) {
  if (!id || !id.startsWith("/subscriptions/")) return "";
  return `<a class="portal-link" href="${safeHref(portalUrl({ resource: id }) + (page ? `/${page}` : ""))}" target="_blank" rel="noopener"
    title="${esc(title)}">${esc(label)}</a>`;
}
document.addEventListener("click", (event) => { if (event.target.closest && event.target.closest(".portal-link")) event.stopPropagation(); }, true);

// " · Open <tool> ↗" after a tool tab's header line, to the connection's own home (instance or console).
const toolLink = (url, label) => (url ? ` · ${linksHtml([{ url, label: `Open ${label || "it"}` }])}` : "");

function linksHtml(links) {
  return (links || []).map((l) => `<a href="${safeHref(portalUrl(l))}" target="_blank" rel="noopener">${esc(l.label)} ↗</a>`).join(" · ");
}

// "Today 12:02", "Yesterday 18:30", "Mon 9 Nov 08:00": a time with its day, for lists that span days.
function dayTime(iso) {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return String(iso || "");
  const clockText = when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(when).setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return `Today ${clockText}`;
  if (days === 1) return `Yesterday ${clockText}`;
  return `${when.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })} ${clockText}`;
}

// dayTime inside a sentence: "since yesterday 11:58 AM".
const midSentence = (text) => text.replace(/^(Today|Yesterday)\b/, (word) => word.toLowerCase());

const SIGNAL_ORDER = { critical: 0, warning: 1, healthy: 2, info: 3, unknown: 4 };

const attnRowHtml = (status, title, what) => `<div class="attn-row">${pill(status)}<div class="attn-text"><strong>${title}</strong><div class="muted">${what}</div></div></div>`;
function attentionRow(sig) {
  return `<div class="attn-row">${pill(sig.status)}<div class="attn-text"><strong title="${esc(sig.name)}">${esc(signalName(sig))}</strong>
      ${sig.value != null ? ` ${signalValue(sig, sig.value)}${sig.baseline != null ? ` <span class="muted">(a week ago ${signalValue(sig, sig.baseline)})</span>` : ""}` : ""}
      ${sig.aggregation ? `<div class="muted">${esc(signalHow(sig))}</div>` : ""}
      ${sig.at ? ` <span class="muted" title="${esc(new Date(sig.at).toLocaleString())}">· ${esc(dayTime(sig.at))}</span>` : ""}
      ${sig.detail ? `<div class="muted">${escTimes(sig.detail)}</div>` : ""}
      ${(sig.links || []).length ? `<div class="attn-links">${linksHtml(sig.links)}${alertCheckFor(sig)}</div>` : ""}</div></div>`;
}

// The check for an Azure alert signal: its fired alert's ID is among its links.
function alertCheckFor(sig) {
  const fired = (sig.links || []).find((l) => l.alert);
  return fired ? ` · ${alertCheckButton({ source: "azure", id: fired.alert })}` : "";
}

// The resource's Defender totals under its settings, with the tab that lists them (the same rows Summary counts).
function overviewVulnsHtml(v) {
  if (!v) return "";
  if (v.error) return `<p class="muted">Vulnerabilities weren't read: ${esc(v.error)}</p>`;
  if (!v.findings) return '<p class="muted">No open vulnerability findings from Defender.</p>';
  return `<p>${pill(v.high ? "warning" : "info")} <strong>${v.findings.toLocaleString()} open vulnerability finding(s)</strong>
    <span class="muted">${v.high.toLocaleString()} high, worst CVSS ${esc(String(v.maxCvss ?? "–"))}${v.running ? `, ${v.running.toLocaleString()} in running containers` : ""}${
    v.findings ? `, ${Math.round((100 * v.fixable) / v.findings)}% with a fix` : ""}.</span>
    <button type="button" class="link" data-goto-tab="vulnerabilities">See them on the Vulnerabilities tab</button></p>`;
}

// Security lists the scope: outside it, say why this resource isn't there and offer to add it, instead of the link.
function securityLinkHtml() {
  const why = outsideReason(targetPlace(state.target));
  const inner = !why ? '<button type="button" class="link" data-goto-security>All resources in Security</button>'
    : `Security lists the resources in your scope; ${esc(why.what)}.${why.add
      ? ` <button type="button" class="link" data-add-scope>${esc(why.add)}</button>` : ""}`;
  return `<span data-security-link>${inner}</span>`;
}

document.addEventListener("click", async (event) => {
  const add = event.target.closest("[data-add-scope]");
  if (!add) return;
  const slot = add.closest("[data-security-link]");
  add.disabled = true;
  await addToScope(targetPlace(state.target));
  if (slot.isConnected) slot.outerHTML = securityLinkHtml();
});

// Overview's Security card: the same checks as Security → Exposure & configuration, for this one resource.
async function renderOverviewSecurity(node) {
  const slot = $("ov-security");
  try {
    const data = await exploreGet("security", node);
    if (!slot.isConnected) return;
    const problems = data.findings.filter((f) => f.severity !== "restricted");
    const fenced = data.findings.filter((f) => f.severity === "restricted");
    slot.innerHTML = `${noticesHtml(data.errors)}${problems.length ? `<ul class="sec-findings">${problems.map((f) =>
        `<li><span class="sec-dot ${esc(f.severity)}" title="${esc(f.severity)}"></span>${esc(f.what)}
          <span class="muted">· ${esc(data.categories[f.category] || f.category)}</span>${f.action ? `<div class="muted">${esc(f.action)}</div>` : ""}</li>`).join("")}</ul>`
      : `<p class="ok">✓ Nothing in its settings${data.errors.length ? " that could be read" : ""}.</p>`}
      ${overviewVulnsHtml(data.vulnerabilities)}
      ${fenced.map((f) => `<p class="muted">Public endpoint behind a firewall: ${esc(f.what)}.</p>`).join("")}
      <p class="muted">Checked: public access and firewall, keys and local auth, TLS and HTTPS, deletion protection${
        data.queries.length > 1 ? ", and its NSG rules or public IPs" : ""}. ${securityLinkHtml()}</p>`;
  } catch (error) {
    if (slot.isConnected) slot.innerHTML = noticeHtml(error);
  }
}

// Needs attention's App Insights line: the component's last hour (an app's or gateway's, by the tab's own lookup).
async function renderOverviewAppInsights(node) {
  const slot = $("ov-ai-now");
  const pick = node.type === AI_TYPE ? "" : aiPicks()[node.id.toLowerCase()];
  try {
    const data = await exploreGet("appinsights-now", node, pick ? { component: pick } : {});
    if (!slot.isConnected) return;
    if (data.now && data.now.status && $("ov-ok")) $("ov-ok").remove();
    slot.innerHTML = !data.available ? '<p class="muted">Application Insights: no component found for it (see its Application Insights tab).</p>'
      : data.now ? `<div class="ov-ai-label muted">Application Insights${data.link ? ` · ${esc(data.link.component_name)}` : ""}</div>${aiNowHtml(data)}`
      : noticesHtml(data.errors);
  } catch (error) {
    if (slot.isConnected) slot.innerHTML = noticeHtml(`Application Insights: ${error.message}`);
  }
}

// Roles this resource holds, itself or through the identity only it signs in as: on resources in the picture (the
// dashed arrows) and on whole groups or subscriptions (core/discovery._add_role_links).
// The identities a resource signs in to Azure as (system-assigned, every user-assigned one attached, an AKS cluster's
// kubelet) and the roles each holds, from GET api/explore/identity-roles: one read, shared by Overview and Details.
const roleCount = (n) => `${fmt(n)} Azure role${n === 1 ? "" : "s"}`;
const ROLES_TITLE = "Identities and the Azure roles they hold";
const ROLE_SCOPE_TYPES = { group: "Resource group", subscription: "Subscription", "management group": "Management group" };
const roleScopeType = (kind) => ROLE_SCOPE_TYPES[kind] || kind;
function identityRolesHtml(data, titled = true) {  // untitled: inside a section that already has the heading
  const head = titled ? `<h4>${ROLES_TITLE}</h4>` : "";
  const notes = (data.notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("");
  if (!(data.identities || []).length) return `${head}<p class="muted">No managed identity: this resource doesn't sign in to other Azure resources by itself.</p>${notes}`;
  return `${head}<p class="muted">What this resource can do in Azure when it signs in (pull images, read secrets, change a network…), not who
      may change it: your own roles on it are under <em>Your access here</em> on Overview.</p>
    ${table(["Identity", "Kind", "Roles"], data.identities.map((i) => [
      markup(`${esc(i.name)}${i.id ? ` ${portalLinkHtml(i.id, { label: "↗", title: "Open the identity in the Azure portal" })}` : ""}`), i.kind_label,
      markup(i.roles ? fmt(i.roles) : '<span class="muted">none found</span>')]), "identity-list")}
    ${data.roles.length ? table(["Role", "Type", "On", "Identity"], data.roles.map((r) => [r.role, roleScopeType(r.scope_kind), r.scope_name, r.identity]),
      "identity-roles", { filter: true })
      : '<p class="muted">None of them holds an Azure role in the subscriptions you can read.</p>'}${permissionsHtml(data.permissions || [])}${notes}`;
}

// Outside Azure roles: what each identity may do through Microsoft Graph and other APIs (yellow: tenant-wide changes).
const GRANTED_AS = { application: "application: as itself, nobody signed in", delegated: "delegated: for the person signed in" };
function permissionsHtml(rows) {
  if (!rows.length) return "";
  return `<h5>Permissions outside Azure: Microsoft Graph and other APIs</h5>
    <p class="muted">Granted in Microsoft Entra ID, not by an Azure role. Yellow: it can change data or access across the whole tenant as
      itself, nobody signed in.</p>
    ${table(["Permission", "API", "Granted as", "Identity", ""], rows.map((p) => [p.permission, p.api,
      `${GRANTED_AS[p.kind] || p.kind}${p.kind === "delegated" ? (p.everyone ? ", for every user" : ", for one user") : ""}`, p.identity,
      markup(p.status ? pill(p.status) : "")]), "identity-permissions", { filter: true })}`;
}

// Overview: one line pointing to Details (the whole list when this persona has no Details tab).
async function renderOverviewRoles(node) {
  const data = await exploreGet("identity-roles", node).catch((error) => ({ identities: [], roles: [], notes: [error.message] }));
  const box = $("ov-roles");
  if (!box || !state.exploreNode || state.exploreNode.id !== node.id || !(data.identities || []).length) return;
  if (!personaTabs(allTabs()).some(([key]) => key === "details")) { box.innerHTML = identityRolesHtml(data); return; }
  const kinds = [...new Set(data.identities.map((i) => i.kind_label.toLowerCase()))].join(", ");
  const n = data.identities.length;
  const outside = (data.permissions || []).length;
  box.innerHTML = `<p class="muted ov-roles">It signs in as ${fmt(n)} identit${n === 1 ? "y" : "ies"} (${esc(kinds)}) holding ${roleCount(data.roles.length)}${outside
    ? ` and ${fmt(outside)} permission${outside === 1 ? "" : "s"} outside Azure` : ""}
    · <button type="button" class="link" data-goto-tab="details">see them in Details ›</button></p>`;
}

// A signal in plain words: Azure's display name, then how it was measured and whose rule judged it (raw name on hover).
const SIGNAL_SOURCE = { profile: "the console's rule for this type", "alert rule": "your team's alert rule", heuristic: "compared with last week",
  state: "Azure's state of the resource", "resource health": "Azure Resource Health", detector: "Azure's diagnostics" };
const SIGNAL_AGG = { Average: "average", Maximum: "highest", Minimum: "lowest", Total: "total", Count: "count" };
const UNIT_TEXT = { Percent: "%", Count: "", CountPerSecond: "/s", Milliseconds: "ms", Seconds: "s", Bytes: "bytes", BytesPerSecond: "bytes/s" };
const signalName = (sig) => sig.label || sig.name;
const signalHow = (sig) => [sig.aggregation ? `${SIGNAL_AGG[sig.aggregation] || sig.aggregation.toLowerCase()}${sig.window_minutes ? ` over the last ${sig.window_minutes} min` : ""}` : "",
  SIGNAL_SOURCE[sig.source] || sig.source].filter(Boolean).join(" · ");
function signalValue(sig, v) {
  const unit = UNIT_TEXT[sig.unit] ?? sig.unit;
  return `${fmt(v)}${!unit ? "" : unit === "%" ? "%" : ` ${esc(unit)}`}`;
}

function tabOverview(node, body) {
  const signals = node.signals.map((sig) => [
    markup(`<span title="${esc(sig.name)}">${esc(signalName(sig))}</span><br><span class="muted">${esc(signalHow(sig))}</span>`), markup(pill(sig.status)),
    markup(`${sig.value != null ? signalValue(sig, sig.value) : "–"}${sig.baseline != null ? `<br><span class="muted">a week ago ${signalValue(sig, sig.baseline)}</span>` : ""}`),
    markup(`${esc(sig.threshold)}${sig.threshold ? "<br>" : ""}<span class="muted">${esc(sig.detail)}</span>${(sig.links || []).length ? `<div class="attn-links">${linksHtml(sig.links)}</div>` : ""}`)]);
  const isVault = node.type === "microsoft.keyvault/vaults" && node.readable;
  // Detectors look back 24 h and mix in best practices, so they get their own folded line, not Needs attention.
  const attention = node.signals.filter((sig) => PROBLEM.has(sig.status) && sig.source !== "detector")
    .sort((a, b) => (SIGNAL_ORDER[a.status] ?? 5) - (SIGNAL_ORDER[b.status] ?? 5));
  const diagnosed = node.signals.filter((sig) => sig.source === "detector" && PROBLEM.has(sig.status))
    .sort((a, b) => (b.at || "").localeCompare(a.at || ""));
  const diagTimed = diagnosed.filter((sig) => sig.at);
  const cluster = node.type === AKS_TYPE && node.readable;
  const slots = `<div id="ov-cluster">${cluster ? loading("Reading the nodes and the pods on them…") : ""}</div>` + '<div id="ov-under"></div><div id="ov-tabs"></div><div id="ov-external"></div>';
  const gone = !node.readable && (node.signals[0] || {}).name === "deleted";
  body.innerHTML = `${node.readable || gone ? "" : pimSlot(node.id, (node.signals[0] || {}).detail)}
    <div class="ov-cards">
      <div class="card ov-card ov-wide"><h4>Needs attention</h4>${cluster ? '<div id="ov-cluster-fine"></div>' : ""}<div class="attn-list">
        ${gone ? `<p class="notice">${esc(node.signals[0].detail)}</p>`
          : !node.readable ? `<p class="notice">This resource can't be read: it may no longer exist in Azure (Resource Graph can
            list a deleted resource for a while), or your access doesn't cover it. ${esc((node.signals[0] || {}).detail || "")}</p>`
          : attention.length ? slots + attention.map(attentionRow).join("")
          : `${slots}<p class="ok${cluster ? " hidden" : ""}" id="ov-ok">✓ Nothing needs attention${node.signals.length ? ` · ${node.signals.length} signal(s) checked, all below` : ": no signals for this type"}.</p>`}</div>${cluster ? '<div id="ov-cluster-notes"></div>' : ""}
        ${diagnosed.length ? `<details class="ov-diag"><summary>Azure's diagnostics found ${diagnosed.length} thing${diagnosed.length === 1 ? "" : "s"}
          <span class="muted">· last 24 h: ${diagTimed.length} happened${diagTimed.length ? `, latest ${esc(dayTime(diagTimed[0].at))}` : ""},
          ${diagnosed.length - diagTimed.length} without a time (settings, best practices)</span></summary>${diagnosed.map(attentionRow).join("")}
          <button type="button" class="link" data-goto-tab="diagnostics">All of Azure's diagnostics ›</button></details>` : ""}
        ${node.readable && [AI_TYPE, SITE_TYPE, APIM_TYPE].includes(node.type) ? `<div id="ov-ai-now">${loading("Reading the last hour from Application Insights…")}</div>` : ""}
        <h5 class="ov-sub">${esc(activityTitle())} <span class="muted">last 24 hours, newest first</span></h5>
        <div id="ov-timeline">${loading("Reading the last 24 hours…")}</div></div>
    </div>
    ${node.readable ? '<div class="card hidden" id="ov-hosted"></div><div class="card hidden" id="ov-runs-on"></div>' : ""}
    ${isVault ? `<div id="vault-expiry">${loading("Reading secret and key expiry dates…")}</div>` : ""}
    <details class="ov-signals"${attention.length ? " open" : ""}><summary><h4 id="signals">Signals</h4>
      <span class="muted">${node.signals.length} checked${attention.length ? `, ${attention.length} need attention (above)` : ", all fine"}</span></summary>
      ${table(["Signal", "Status", "Value", "Threshold / detail"], signals)}</details>
    <div class="ov-cards ov-more-cards">
      ${accessHereSlot(node.id)}
      ${node.readable ? `<div class="card ov-card"><h4>Security</h4><div id="ov-security">${loading("Checking its settings and vulnerabilities…")}</div></div>` : ""}
      ${state.snEnabled || toolKinds().length ? `<div class="card ov-card"><h4>Open elsewhere</h4><div id="ov-elsewhere">${loading("Reading ServiceNow and monitoring tools…")}</div></div>` : ""}
    </div>
    ${node.readable ? '<div id="ov-roles"></div>' : ""}
    ${state.snEnabled || toolKinds().length ? "" : `<p class="muted">ServiceNow incidents and monitoring-tool alerts would show here too; none is connected for this tenant (${paneLink("integrations", "Settings → Integrations")}).</p>`}
    <p class="muted ov-id"><code>${esc(node.id)}</code></p>`;
  if (isVault) renderVaultExpiry(node);
  if ($("ov-ai-now")) renderOverviewAppInsights(node);
  if (cluster) renderClusterAttention(node);
  if ($("ov-runs-on")) renderRunsOn(node);
  if ($("ov-hosted")) renderHosted(node);
  if ($("ov-security")) renderOverviewSecurity(node);
  fillAccessHere(body);
  if (node.readable) {
    renderOverviewEvents(node);
    renderOverviewRoles(node);
    renderTabFindings(node, personaTabs(allTabs()).filter(([, , when]) => !when || when(node)).map(([key]) => key));
  }
  else {
    noteBlocked(node.id, node.name, (node.signals[0] || {}).detail);
    const box = $("ov-timeline");  // nothing reads events for a resource that can't be read: say so instead of waiting
    if (box) box.innerHTML = '<p class="muted">Not read, because the resource itself can\'t be read.</p>';
  }
}

const PROBLEM = new Set(["critical", "warning"]);
// A badge's colour: red only when something it counts is critical.
const badgeTone = (items) => (items.some((i) => i.status === "critical") ? "critical" : "warning");
// Once something else fills Needs attention (an open incident, a node not ready), "Nothing needs attention" can't stay.
function signalsNoneNote() {
  const ok = $("ov-ok");
  if (ok) ok.outerHTML = '<p class="muted">Azure\'s own signals: none past its threshold.</p>';
}
// Overview's list, named in Azure's terms: its Activity log (alerts, changes, operations, Resource Health), with the
// other tools' items when they're connected. A cluster's Kubernetes events are on Workloads → Pods & events.
const activityTitle = () => {
  const others = [...(state.snEnabled ? ["ServiceNow"] : []), ...toolKinds().map(toolLabel)];
  return `Activity log${others.length ? `, with ${others.join(" and ")}` : ""}`;
};

// A tab's count, kept per resource ({count, tone, title}); `nodeId` for a read that may end after you moved on.
const tabBadgeHtml = (b) => {
  const { count, tone = "critical", title = "" } = typeof b === "object" && b ? b : { count: b };
  return count ? ` <span class="tab-badge ${esc(tone)}"${title ? ` title="${esc(title)}"` : ""}>${fmt(count)}</span>` : "";
};
function setTabBadge(key, count, tone = "critical", { nodeId = (state.exploreNode || {}).id, title = "" } = {}) {
  if (nodeId) {
    state.tabBadges = state.tabBadges || {};
    (state.tabBadges[nodeId] = state.tabBadges[nodeId] || {})[key] = { count, tone, title };
  }
  if (nodeId && nodeId !== state.detailNode) return;
  const button = $("detail").querySelector(`.tabs [data-tab="${key}"]`);
  if (!button) return;
  const old = button.querySelector(".tab-badge");
  if (old) old.remove();
  button.insertAdjacentHTML("beforeend", tabBadgeHtml({ count, tone, title }));
}

async function renderOverviewEvents(node) {
  const { all, results } = await timelineData(node, "24");
  if (!state.exploreNode || state.exploreNode.id !== node.id) return;
  // What ServiceNow and the monitoring tools have open for it, each with the key its timeline event carries.
  const open = [];
  const badgeOpen = (key, from) => { const items = open.slice(from); setTabBadge(key, items.length, badgeTone(items)); };
  for (const r of results) {
    const from = open.length;
    if (r.kind === "servicenow" && r.raw) {
      for (const i of r.raw.incidents) open.push({ key: snKey(i), status: snStatus(i.priority), badge: snPill(i),
        tool: "ServiceNow", what: `ServiceNow incident · ${[i.priority_label, i.state, i.group].filter(Boolean).join(" · ")}`,
        text: `${i.number} ${i.title}`, url: i.url });
      badgeOpen("servicenow", from);
    } else if (r.raw && r.kind !== "azure") {
      for (const i of r.raw.issues) open.push({ key: toolKey(r.kind, i), status: i.priority === "critical" ? "critical" : i.priority === "warning" ? "warning" : "info",
        tool: r.name, what: `${r.name} issue`, text: i.title || i.id, url: i.url,
        check: { source: "monitor", ...toolParams(r.kind), account: i.account_id ?? "", condition: i.condition || "", policy: i.policy || "", priority: i.priority_label || "" } });
      // An entity the tool holds in critical/warning with no matched open issue (Triage's card lists it too).
      // Skipped when an open issue covers it: by guid, or by name (New Relic also lists an issue as an entity).
      const covered = new Set(r.raw.issues.flatMap((i) => i.entity_ids || []));
      const titles = new Set(r.raw.issues.map((i) => (i.title || "").toLowerCase()));
      const alerting = (r.raw.entities || []).filter((e) => PROBLEM.has(e.severity) && !titles.has((e.name || "").toLowerCase())
        && !(e.ids || [e.id]).some((id) => covered.has(id)));
      for (const e of alerting) open.push({ key: `${r.kind}:entity:${e.id}`, status: e.severity, tool: r.name,
        what: `${r.name} entity in ${e.severity}${e.type ? ` · ${e.type}` : ""}`, text: e.name, url: e.url });
      badgeOpen(`tool-${r.kind}`, from);
    }
  }
  // Each item is shown once: whatever another tool has open for it goes in Needs attention, whatever its priority (the
  // page never says "nothing" while one is open), and the lists below leave out what's already there.
  const external = $("ov-external");
  const urgent = external ? open.slice().sort((a, b) => (SIGNAL_ORDER[a.status] ?? 5) - (SIGNAL_ORDER[b.status] ?? 5)) : [];
  const shown = new Set(urgent.map((o) => o.key));
  if (urgent.length) {
    external.innerHTML = urgent.map((o) => `<div class="attn-row">${o.badge || pill(o.status)}<div class="attn-text"><strong>${o.url ? monLink(o.url, o.text) : esc(o.text)}</strong>
        <div class="muted">${esc(o.what)}</div>${o.check ? `<div class="attn-links">${alertCheckButton(o.check)}</div>` : ""}</div></div>`).join("");
    signalsNoneNote();
  }
  const box = $("ov-timeline");
  if (box) {
    const listed = new Set(node.signals.filter((sig) => sig.source === "alert" && PROBLEM.has(sig.status)).map((sig) => sig.name));
    const others = all.filter((e) => !(e.source === "Alert" && listed.has(e.name)) && !(e.key && shown.has(e.key)));
    // Role assignments and PIM steps (often your own activation) fold into one line; the Timeline lists each.
    const access = others.filter((e) => e.access && e.status !== "critical");
    const recent = others.filter((e) => !access.includes(e));
    const callers = [...new Set(access.map((e) => e.caller).filter(Boolean))];
    if (access.length) recent.push({ at: access[0].at, status: "info", source: "Access",
      title: `${access.length} role assignment and PIM operation${access.length === 1 ? "" : "s"}${callers.length === 1 ? ` by ${callers[0]}` : callers.length ? ` by ${callers.length} people` : ""}` });
    recent.sort((a, b) => new Date(b.at) - new Date(a.at));
    box.innerHTML = recent.length ? `${recent.slice(0, 6).map((e) => `<div class="ov-row"><span class="ov-time" title="${esc(new Date(e.at).toLocaleString())}">${esc(dayTime(e.at))}</span>
        ${pill(e.status)} <span class="ov-text"><span class="muted">${esc(e.source)}</span> ${e.url ? monLink(e.url, e.title) : esc(e.title)}</span></div>`).join("")}
        <button type="button" class="link ov-more" data-goto-tab="timeline">Open the timeline (${all.length})</button>`
      : `<p class="muted">${all.length ? "Nothing else in the last 24 hours." : "Nothing in the last 24 hours."}</p>${all.length ? `<button type="button" class="link ov-more" data-goto-tab="timeline">Open the timeline (${all.length})</button>` : ""}`;
  }
  const elsewhere = $("ov-elsewhere");
  if (elsewhere && (state.snEnabled || toolKinds().length)) {
    const unavailable = results.filter((r) => r.unavailable && r.name !== "Azure");
    const rest = open.filter((o) => !shown.has(o.key));
    const above = Object.entries(urgent.reduce((by, o) => ({ ...by, [o.tool]: [...(by[o.tool] || []), o] }), {})).map(([tool, items]) =>
      `<p class="muted">${esc(tool)}: ${items.length} open, shown in Needs attention.</p>`).join("");
    elsewhere.innerHTML = above + (rest.length ? rest.slice(0, 5).map((o) => `<div class="ov-row">${pill(o.status)} <span><span class="muted">${esc(o.tool)}</span>
        ${o.url ? monLink(o.url, o.text) : esc(o.text)}</span></div>`).join("")
      : above ? '<p class="ok">✓ Nothing else open that names this resource.</p>' : '<p class="ok">✓ Nothing open that names this resource.</p>')
      + unavailable.map((r) => `<p class="muted">${esc(r.name)}: ${esc(r.unavailable)}</p>`).join("");
  }
  const problems = all.filter((e) => PROBLEM.has(e.status));
  const critical = problems.filter((e) => e.status === "critical").length;
  setTabBadge("timeline", problems.length, badgeTone(problems), { title: `${problems.length} warning or critical event(s) in the last 24 hours`
    + `${critical ? `, ${critical} of them critical` : ", none critical"}` });
}

$("detail").addEventListener("click", (event) => {
  const go = event.target.closest("[data-goto-tab]");
  if (go && state.exploreNode) { event.preventDefault(); openSub(go.dataset.gotoTab); }  // a step in the history, as a tab is
});

// Key Vaults lead with the list people open them for: every secret and key, expired first.
async function renderVaultExpiry(node) {
  const box = () => $("vault-expiry");
  try {
    const data = await exploreGet("details", node);
    if (!box()) return;
    box().innerHTML = data.sections.filter(isVaultExpiry).map((s) => `<h4>${esc(s.title)}</h4>${s.note ? `<p class="muted">${esc(s.note)}</p>` : ""}${vaultExpiryHtml(s, node)}`).join("")
      + noticesHtml(data.errors);
  } catch (error) {
    if (box()) box().innerHTML = noticeHtml(error);
  }
}

const isVaultExpiry = (s) => /^(Certificates|Secrets|Keys) \(/.test(s.title);

// Expired, critical and warning listed, each with the vault's list in the portal; fine or no-expiry items fold below.
function vaultExpiryHtml(section, node) {
  const items = section.facts.filter((f) => f.status), kind = section.title.split(" ")[0].toLowerCase();
  if (!items.length) return `<p class="muted">${esc((section.facts[0] || {}).value || "None.")}</p>`;
  const urgent = items.filter((f) => ["critical", "warning"].includes(f.status)), rest = items.filter((f) => !urgent.includes(f));
  const rows = (list) => table(["Status", "Name", "Expiry", ""], list.map((f) => [markup(pill(f.status)), f.label, f.value,
    markup(portalLinkHtml(node.id, { page: kind, label: "Open in portal ↗", title: `The vault's ${kind} in the Azure portal` }))]), undefined, { filter: true });
  const fine = rest.filter((f) => f.status === "healthy").length, other = rest.length - fine;
  const restText = [fine ? `${fmt(fine)} fine` : "", other ? `${fmt(other)} with no expiry date or disabled` : ""].filter(Boolean).join(", ");
  return (urgent.length ? rows(urgent) : `<p class="ok">✓ Nothing expired or expiring${restText ? ` (${restText})` : ""}.</p>`)
    + (rest.length ? `<details class="more"><summary>${urgent.length ? `${fmt(rest.length)} more: ${restText}` : "Show them"}</summary>${rows(rest)}</details>` : "");
}

function factsHtml(section) {
  const rows = section.table ? table(section.table.columns, section.table.rows.map((r) => r.map((cell) => markup(fmt(cell)))), undefined,
    { filter: true }) : "";
  return ((section.facts || []).length ? factsTableHtml(section) : "") + rows;
}

function factsTableHtml(section) {
  const kinds = section.facts.some((f) => f.kind);  // a list of things of several kinds names each one's kind first
  const notes = section.facts.some((f) => f.note);  // what a red or yellow value means, beside it
  const columns = 3 + kinds + notes;
  return table(Array(columns).fill(""), section.facts.map((f) => [...(kinds ? [markup(`<span class="muted">${esc(f.kind || "")}</span>`)] : []),
    markup(`<span class="fact-label">${esc(f.label)}</span>`), markup(fmt(f.value)), markup(f.status ? pill(f.status) : ""),
    ...(notes ? [f.note || ""] : [])]))
    .replace(/<tr>(<th><\/th>)+<\/tr>/, "");
}

// "this resource", "subscription sub-a", "resource group sub-a / rg"; management groups and the root name themselves.
const roleScopeText = (r) => (r.scope_kind.startsWith("this ") ? r.scope_kind
  : r.scope_kind === "inside" || ["management group", "tenant root"].includes(r.scope_kind) ? r.scope_label : `${r.scope_kind} ${r.scope_label}`);

// Inward: people, groups, apps and managed identities with a role on it, above it or (a group's or subscription's page)
// inside it, searchable and filtered by role; assignments to deleted ones fold into their own line (they give nobody access).
const HOLDERS_TITLE = "Who can act on it: people, groups, apps and managed identities";
const HOLDERS_WHERE = { "resource group": "this resource group, on a resource in it, or on its subscription or management group",
  subscription: "this subscription, on a resource group or resource in it, or on its management group" };
// A group's owners (who can change its members) and where an app signs in from without a secret.
function holderExtraHtml(i) {
  const owners = i.owners == null ? "" : `<div class="muted">${i.owners === "nobody"
    ? "no owner: only directory admins can change who's in it" : `owners, who can change who's in it: ${esc(i.owners)}`}</div>`;
  const federated = (i.federated || []).length ? `<div class="muted">signs in without a secret from: ${i.federated.map(esc).join("; ")}</div>` : "";
  return owners + federated;
}

const HOLDERS_SHOWN = 10, HOLDERS_STEP = 25, HOLDER_ROLES = 3;  // rows first, rows per "show more", roles per row unfolded

function holderRolesHtml(roles) {
  const line = (r) => `<div>${esc(r.role)}${r.scope_kind === "this resource" ? "" : ` <span class="muted">on ${esc(roleScopeText(r))}</span>`}</div>`;
  const rest = roles.slice(HOLDER_ROLES);
  return roles.slice(0, HOLDER_ROLES).map(line).join("")
    + (rest.length ? `<details class="more"><summary>+${fmt(rest.length)} more role${rest.length === 1 ? "" : "s"}</summary>${rest.map(line).join("")}</details>` : "");
}

// One filter pick: its options with how many each keeps, given every other pick.
function holdersPickHtml(attr, label, allText, options, picked, count) {
  return `<label class="inline">${label} <select ${attr} aria-label="${esc(label)}"><option value="">${allText}</option>
    ${options.map(([value, text]) => `<option value="${esc(value)}" ${value === picked ? "selected" : ""}>${esc(text)} (${fmt(count(value))})</option>`).join("")}</select></label>`;
}

function roleHoldersHtml(data, { role = "", text = "", kind = "", level = "" } = {}, titled = true) {
  const head = titled ? `<h4>${HOLDERS_TITLE}</h4>` : "";
  const notes = (data.notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("");
  const live = (data.identities || []).filter((i) => !i.deleted), gone = (data.identities || []).filter((i) => i.deleted);
  const labels = data.labels || {};
  const deleted = gone.length ? `<details class="more holders-deleted"><summary><strong>${fmt(gone.length)} assignment(s) to deleted people, groups or apps</strong>
      <span class="muted">give nobody access; worth removing</span></summary>
      ${table(["Deleted (object ID)", "Role", "On"], gone.flatMap((i) => i.roles.map((r) => [markup(`<code>${esc(i.id)}</code>`), r.role, roleScopeText(r)])), "role-holders-deleted")}</details>` : "";
  const above = data.above ? `<p class="muted">${fmt(data.above)} more hold a role above it (its resource group, subscription
      or management group), usually automation, Terraform or admins: <button type="button" class="link" data-goto-audit="people">Security → Access audit</button>
      lists them.</p>` : "";
  if (!live.length) return `${head}<p class="muted">No one holds a role ${HOLDERS_WHERE[data.target] ? "here" : "on this resource itself"}: no person, group, app or managed identity.</p>${above}${deleted}${notes}`;
  const roles = [...new Set(live.flatMap((i) => i.roles.map((r) => r.role)))].sort((a, b) => a.localeCompare(b));
  const kinds = [...new Set(live.map((i) => i.kind_label))].sort((a, b) => a.localeCompare(b));
  const levels = AUDIT_ORDER.filter((k) => live.some((i) => i.roles[0].level === k));
  const needle = text.trim().toLowerCase();  // name, sign-in name, app (client) ID, object ID or the resource it belongs to
  const keeps = (i, skip) => (!needle || `${i.name} ${i.upn || ""} ${i.app_id} ${i.id} ${i.resource_label}`.toLowerCase().includes(needle))
    && (skip === "kind" || !kind || i.kind_label === kind) && (skip === "level" || !level || i.roles[0].level === level)
    && (skip === "role" || !role || i.roles.some((r) => r.role === role));
  const shown = live.filter((i) => keeps(i)).map((i) => ({ ...i, roles: i.roles.filter((r) => !role || r.role === role) }));
  const count = (skip, test) => live.filter((i) => keeps(i, skip) && test(i)).length;  // each pick counts with the others applied
  return `${head}<p class="muted">Every person, group, app and managed identity with an Azure role on ${HOLDERS_WHERE[data.target]
      || "this resource itself or on something inside it"}, widest access first${data.readers ? `; the ${fmt(data.readers)} that only read are last` : ""}.
      A group's members get its roles; they aren't listed one by one. Roles waiting to be activated through PIM aren't listed.</p>
    <div class="table-tools filters"><input type="search" data-holders-text value="${esc(text)}" placeholder="Find someone: name, sign-in name, client ID or object ID"
      aria-label="Find someone by name, sign-in name, client ID or object ID">
      ${holdersPickHtml("data-holders-pick=\"kind\"", "Kind", `all kinds (${fmt(count("kind", () => true))})`, kinds.map((k) => [k, k]), kind,
        (k) => count("kind", (i) => i.kind_label === k))}
      ${holdersPickHtml("data-holders-pick=\"level\"", "Widest access", `any (${fmt(count("level", () => true))})`, levels.map((k) => [k, labels[k] || k]), level,
        (k) => count("level", (i) => i.roles[0].level === k))}
      ${holdersPickHtml("data-holders-pick=\"role\"", "Role", `all roles (${fmt(count("role", () => true))})`, roles.map((r) => [r, r]), role,
        (r) => count("role", (i) => i.roles.some((x) => x.role === r)))}</div>
    ${table(["Who", "Kind", "Widest access", "Roles"], shown.map((i) => [
      markup(`<strong>${esc(i.name || i.id)}</strong>${i.enabled === false ? ` ${pillHtml("unknown", "disabled")}` : ""}
        <div class="muted">${i.upn ? `${esc(i.upn)} · ` : ""}${i.app_id ? `client ID <code>${esc(i.app_id)}</code> · ` : ""}object ID <code>${esc(i.id)}</code></div>
        ${i.resource_id ? `<div class="muted">belongs to ${esc(i.resource_label)} ${portalLinkHtml(i.resource_id, { label: "↗", title: "Open the resource in the Azure portal" })}</div>` : ""}
        ${holderExtraHtml(i)}`),
      i.kind_label,
      markup(pillHtml(AUDIT_TONES[i.roles[0].level], labels[i.roles[0].level] || i.roles[0].level, { rank: AUDIT_ORDER.indexOf(i.roles[0].level) })),
      markup(`${holderRolesHtml(i.roles)}
        ${["person", "guest", "group", "other"].includes(i.kind) ? "" : `<button type="button" class="link" data-app-roles="${esc(JSON.stringify({ id: i.id, app_id: i.app_id, name: i.name }))}"
        title="Every Azure role it holds across the tenant, under Security → Access audit">All its roles</button>`}`)]),
      "role-holders", { shown: HOLDERS_SHOWN, step: HOLDERS_STEP, nofilter: true })}${!shown.length ? '<p class="muted">Nothing matches.</p>' : ""}${above}${deleted}${notes}`;
}

// Draws the list and redraws it when the search or a Kind, Widest access or Role pick changes (the read happens once).
function renderRoleHolders(box, data, titled = true) {
  const pick = { role: "", text: "", kind: "", level: "" };
  const draw = () => { box.innerHTML = roleHoldersHtml(data, pick, titled); };
  draw();
  box.addEventListener("change", (event) => {
    if (event.target.matches("[data-holders-pick]")) { pick[event.target.dataset.holdersPick] = event.target.value; draw(); }
  });
  box.addEventListener("input", (event) => {
    if (!event.target.matches("[data-holders-text]")) return;
    pick.text = event.target.value;
    const at = event.target.selectionStart;
    draw();
    const field = box.querySelector("[data-holders-text]");
    field.focus();
    field.setSelectionRange(at, at);
  });
}

// A resource group's or subscription's page: the same list, read when the page opens (one Azure read).
function holdersSlot(id) {
  return `<div class="card gs-holders" data-holders="${esc(id)}">${loading("Reading who can act on it…")}</div>`;
}

async function fillHolders(root) {
  for (const box of root.querySelectorAll("[data-holders]:not([data-filled])")) {
    box.dataset.filled = "1";
    try { renderRoleHolders(box, await exploreGet("role-holders", { id: box.dataset.holders })); }
    catch (error) { box.innerHTML = `<h4>${HOLDERS_TITLE}</h4>${noticeHtml(error)}`; }
  }
}

// Each section folds by its heading; one folded by hand stays folded on this type's next page (sections.js). The two
// read later keep their heading here, so their redraws (the holders' search) never rebuild the section.
const DETAILS_FOLD = 'data-fold="open" data-fold-key="details"';
function detailsSectionHtml(section, node) {
  return `<h4 data-fold="open" data-fold-key="details:${esc(node.type)}">${esc(section.title)}</h4>`
    + (section.note ? `<p class="muted">${esc(section.note)}</p>` : "") + factsHtml({ ...section, facts: worstFirst(section.facts || []) });
}

async function tabDetails(node, body) {
  const roles = exploreGet("identity-roles", node).catch((error) => ({ identities: [], roles: [], notes: [error.message] }));
  const holders = exploreGet("role-holders", node).catch((error) => ({ identities: [], notes: [error.message] }));
  const data = await exploreGet("details", node);
  badgeFindings(node, "details", data);
  const expiry = data.sections.filter(isVaultExpiry);  // listed once, on Overview
  body.innerHTML = sectionsWorstFirst(data.sections.filter((s) => !isVaultExpiry(s))).map((s) => detailsSectionHtml(s, node)).join("")
    + (expiry.length ? `<p class="muted">${esc(expiry.map((s) => s.title.split(":")[0]).join(", "))}: expiry dates are on
      <button type="button" class="link" data-goto-tab="overview">Overview</button>.</p>` : "")
    + noticesHtml(data.errors) + `<h4 ${DETAILS_FOLD}>${ROLES_TITLE}</h4><div id="details-roles">${loading("Reading its identities and their roles…")}</div>`
    + `<h4 ${DETAILS_FOLD}>${HOLDERS_TITLE}</h4><div id="details-holders">${loading("Reading who can act on it…")}</div>`;
  const current = () => state.exploreNode && state.exploreNode.id === node.id;
  roles.then((read) => { if ($("details-roles") && current()) $("details-roles").innerHTML = identityRolesHtml(read, false); });
  const held = await holders;
  if ($("details-holders") && current()) renderRoleHolders($("details-holders"), held, false);
}

async function tabScaling(node, body) {
  const data = await exploreGet("scaling", node);
  body.innerHTML = (data.note ? `<p class="muted">${esc(data.note)}</p>` : "")
    + table(["Kind", "Name", "Current", "Min", "Max", "Status", "Detail"], data.items.map((i) => [
      i.kind, i.name, markup(fmt(i.current)), markup(fmt(i.min)), markup(fmt(i.max)), markup(i.status ? pill(i.status) : ""), i.detail]))
    + (data.items.length ? "" : '<p class="muted">Nothing scales this resource: no autoscale setting, and nothing in its own settings.</p>')
    + data.items.map(scaleRulesHtml).join("") + noticesHtml(data.errors);
}

// Under the table, how each item scales: an autoscale setting's profiles and rules, or settings of its own.
function scaleRulesHtml(item) {
  const head = `<h4>${esc(item.kind)}: ${esc(item.name)}</h4>`;
  if (item.settings && item.settings.length) return head + table(item.kind === "replicas" ? ["Rule", "Scales by"] : ["Setting", "Value"], item.settings, `scale-${item.kind}`);
  if (!item.profiles || !item.profiles.length) return "";
  return head + item.profiles.map((p) => `<h5>${esc(p.name)} <span class="muted">· ${esc(p.when)} · ${fmt(p.min)} to ${fmt(p.max)} instances, ${fmt(p.default)} when the metrics can't be read</span></h5>
    ${p.rules.length ? table(["Metric", "Read from", "When", "Then", "Then waits"], p.rules.map((r) => [r.metric,
      r.of ? markup(`${esc(r.of)} ${portalArrow(r.of_id)}`) : "this resource", r.condition, r.then, r.cooldown]), "scale-rules")
      : '<p class="muted">No rules: it stays at the default count while this profile applies.</p>'}`).join("");
}

// Azure's detector text is Markdown with some HTML (tables). It's rebuilt from plain text only:
// tables cell by cell, Markdown with everything escaped, links only when http(s). Azure's markup never reaches the page.
const MARK = "\uE000";  // placeholder for a rebuilt table; private-use, so HTML parsing leaves it alone

function azureText(raw) {
  const blocks = [];
  let text = String(raw || "").replace(/<\/?markdown>/gi, "");
  text = text.replace(/<table[\s\S]*?<\/table>/gi, (html) => {
    blocks.push(safeTable(html));
    return `\n${MARK}${blocks.length - 1}${MARK}\n`;
  });
  text = text.replace(/<br\s*\/?>/gi, "\n").replace(/<\/(p|div|li|h\d|tr)>/gi, "\n").replace(/<[^>]+>/g, "");
  return markdownToHtml(decodeEntities(text)).replace(new RegExp(`${MARK}(\\d+)${MARK}`, "g"), (_, i) => blocks[Number(i)]);
}

function decodeEntities(text) {
  const area = document.createElement("textarea");
  area.innerHTML = text;  // a textarea's content is plain text: nothing in it runs
  return area.value;
}

function safeTable(html) {
  const doc = new DOMParser().parseFromString(html, "text/html");  // parsing only; scripts never run
  doc.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));  // keep line breaks inside cells
  const rows = [...doc.querySelectorAll("tr")].map((tr) => [...tr.querySelectorAll("th,td")].map((c) => c.textContent.trim()));
  if (!rows.length) return "";
  const [head, ...body] = doc.querySelector("th") ? rows : [[], ...rows];
  return table(head, body.map((r) => r.map((cell) => markup(esc(cell).replace(/\n+/g, "<br>")))));
}

function inlineMarkdown(text) {
  return esc(text)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => `<a href="${url}" target="_blank" rel="noopener">${label}</a>`);
}

function markdownToHtml(text) {
  const out = [];
  const lines = text.split(/\r?\n/);
  let paragraph = [];
  let list = null;
  const flush = () => {
    if (paragraph.length) out.push(`<p>${inlineMarkdown(paragraph.join(" "))}</p>`);
    if (list) out.push(`<ul>${list.map((li) => `<li>${inlineMarkdown(li)}</li>`).join("")}</ul>`);
    paragraph = [];
    list = null;
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (line.startsWith("```")) {
      flush();
      const code = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith("```"); i++) code.push(lines[i]);
      out.push(`<pre class="code">${esc(code.join("\n").trim())}</pre>`);
      continue;
    }
    if (new RegExp(`^${MARK}\\d+${MARK}$`).test(line)) { flush(); out.push(line); continue; }
    if (!line) { flush(); continue; }
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    if (heading) { flush(); out.push(`<h5>${inlineMarkdown(heading[1])}</h5>`); continue; }
    const bullet = /^(?:[-*]|\d+\.)\s+(.*)$/.exec(line);
    if (bullet) {
      if (paragraph.length) { out.push(`<p>${inlineMarkdown(paragraph.join(" "))}</p>`); paragraph = []; }
      (list = list || []).push(bullet[1]);
      continue;
    }
    if (list) flush();
    paragraph.push(line);
  }
  flush();
  return out.join("");
}

// Microsoft's troubleshooting catalogue (all reads): service → problem type → its self-help guides, shown here, and
// its solutions and checks, which only the portal opens.
async function helpGuides(node, box, portalLink) {
  box.innerHTML = loading("Listing Microsoft's troubleshooting guides…");
  const { services } = await exploreGet("guides", node);
  if (!services.length) { box.innerHTML = `<p class="muted">Microsoft lists no troubleshooting guides for this type.</p>`; return; }
  const serviceSelect = services.length > 1
    ? `<label class="inline">Service <select id="hg-service"><option value="">Pick one…</option>
        ${services.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("")}</select></label>` : "";
  box.innerHTML = `<h4>Troubleshooting guides</h4>
    <p class="muted">Microsoft's own guides for ${esc(services.length > 1 ? "this type" : services[0].name)}, by problem type,
      as the portal's form lists them.</p>
    ${serviceSelect}<span id="hg-problems"></span><div id="hg-solutions"></div>`;
  const problemsBox = box.querySelector("#hg-problems");
  const solutionsBox = box.querySelector("#hg-solutions");
  const showProblems = async (serviceId) => {
    solutionsBox.innerHTML = "";
    if (!serviceId) { problemsBox.innerHTML = ""; return; }
    problemsBox.innerHTML = loading("Listing problem types…");
    const { problems } = await exploreGet("guides", node, { service: serviceId });
    const groups = [...new Set(problems.map((p) => p.group))];
    problemsBox.innerHTML = `<label class="inline">Problem type <select id="hg-problem"><option value="">Pick one…</option>
      ${groups.map((g) => `<optgroup label="${esc(g)}">${problems.filter((p) => p.group === g)
        .map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</optgroup>`).join("")}</select></label>`;
    problemsBox.querySelector("#hg-problem").addEventListener("change", (event) =>
      showSolutions(event.target.value).catch((error) => { solutionsBox.innerHTML = errorHtml(error); }));
  };
  const showSolutions = async (problemId) => {
    if (!problemId) { solutionsBox.innerHTML = ""; return; }
    solutionsBox.innerHTML = loading("Asking Microsoft what it offers…");
    const { solutions } = await exploreGet("guides", node, { problem: problemId });
    const guides = solutions.filter((s) => s.kind === "guide");
    const checks = solutions.filter((s) => s.kind === "portal");
    solutionsBox.innerHTML = (solutions.length ? "" : `<p class="muted">Microsoft offers nothing for this problem type.</p>`)
      + guides.map((g) => `<details class="more" data-guide="${esc(g.id)}"><summary>${esc(g.description || g.id)}</summary>
          <div class="md">${loading("Reading the guide…")}</div></details>`).join("")
      + (checks.length ? `<h5>Only in the portal</h5>
          <p class="muted">Microsoft opens these solutions and checks by creating a Help resource (a write), so the console
            lists them: ${portalLink}.</p>
          <ul>${checks.map((c) => `<li>${esc(c.description || c.id)}</li>`).join("")}</ul>` : "");
    solutionsBox.querySelectorAll("details[data-guide]").forEach((item) => item.addEventListener("toggle", async () => {
      if (!item.open || item.dataset.read) return;
      item.dataset.read = "1";
      const text = item.querySelector(".md");
      try {
        const guide = await exploreGet("guides", node, { guide: item.dataset.guide });
        text.innerHTML = guide.text ? azureText(guide.text) : `<p class="muted">This guide has no text; the portal shows it.</p>`;
      } catch (error) { text.innerHTML = errorHtml(error); delete item.dataset.read; }
    }));
  };
  const serviceBox = box.querySelector("#hg-service");
  if (serviceBox) serviceBox.addEventListener("change", (event) =>
    showProblems(event.target.value).catch((error) => { problemsBox.innerHTML = errorHtml(error); }));
  else await showProblems(services[0].id);
}

const DETECTORS_AT_ONCE = 6;
const FLAGGED = new Set(["critical", "warning"]);

// A flagged detector "happened" when Azure gave its finding a time; one without is a setting, a best practice or no data.
const diagHappened = (r) => FLAGGED.has(r.status) && (r.times || []).length > 0;
const diagUntimed = (r) => FLAGGED.has(r.status) && !(r.times || []).length;
// What counts: what happened, plus what Azure rates critical without a time (a duplicate connection, 4xx over 24 h).
const diagCounted = (r) => diagHappened(r) || (diagUntimed(r) && r.status === "critical");
const diagLatest = (r) => (r.times || []).at(-1) || "";
const byLatest = (a, b) => diagLatest(b).localeCompare(diagLatest(a));
function diagTimesHtml(times) {
  const shown = [...times].reverse().slice(0, 3).map((t) => `<span title="${esc(new Date(t).toLocaleString())}">${esc(dayTime(t))}</span>`);
  return shown.join(", ") + (times.length > 3 ? ` <span class="muted">+${times.length - 3} earlier</span>` : "");
}

// The Diagnostics tab's count: what happened in the last 24 h and critical findings without a time; not untimed warnings.
function diagnosticsBadge(nodeId, results) {
  const counted = results.filter(diagCounted);
  const happened = results.filter(diagHappened).length;
  const untimed = results.filter((r) => diagUntimed(r) && !diagCounted(r)).length;
  setTabBadge("diagnostics", counted.length, badgeTone(counted),
    { nodeId, title: `${happened} of Azure's detectors found something that happened in the last 24 hours`
      + `${counted.length - happened ? `, ${counted.length - happened} a critical finding without a time` : ""}`
      + `${untimed ? `; not counted: ${untimed} warning(s) without a time (settings, best practices, missing data)` : ""}` });
}

// One resource's default detectors, `atOnce` at a time, through the tab's own reads (kept, so the tab then opens at once).
// Returns {supported, why, results}; `progress(done, total)` after each answer.
async function runDetectors(node, atOnce, progress = () => {}) {
  const plan = await exploreGet("diagnostics", node, { plan: "1" });
  if (plan.error) throw new Error(plan.error);
  if (!plan.supported) return { supported: false, why: plan.unavailable || "", results: [] };
  const queue = [...plan.detectors], results = [];
  const worker = async () => {
    while (queue.length) {
      const d = queue.shift();
      results.push(await exploreGet("diagnostics", node, { detector: d.name }).catch(() => ({ ...d, status: "unknown" })));
      progress(results.length, plan.detectors.length);
    }
  };
  await Promise.all(Array.from({ length: atOnce }, worker));
  return { supported: true, results };
}

// Opening a resource runs its default detectors in the background (the tab's own reads, so the tab then opens at once)
// and counts what they flag on the Diagnostics tab. Once per resource per session; types without detectors stop at the list.
async function checkDiagnostics(node) {
  state.diagChecked = state.diagChecked || new Set();
  if (state.diagChecked.has(node.id) || !$("detail").querySelector('.tabs [data-tab="diagnostics"]')) return;
  state.diagChecked.add(node.id);
  try {
    // fewer at once than the tab: it runs behind what you're reading
    const { supported, results } = await runDetectors(node, 3);
    if (!supported) return;
    diagnosticsBadge(node.id, results);
  } catch (error) {
    state.diagChecked.delete(node.id);  // a failed list is tried again on the next visit
  }
}

// The list first (one read), then each detector on its own, six at a time, drawn as it answers: one can take 25 s.
async function tabDiagnostics(node, body, all = false) {
  body.innerHTML = loading("Listing Azure's detectors…");
  const plan = await exploreGet("diagnostics", node, { plan: "1", ...(all ? { all: "1" } : {}) });
  if (plan.error) { body.innerHTML = noticeHtml(plan.error); return; }
  const portal = `${PORTAL}/#@${state.snapshot.tenant_id}/resource${node.id}/troubleshoot`;
  const portalLink = `<a href="${safeHref(portal)}" target="_blank" rel="noopener">Diagnose and solve problems in the portal</a>`;
  if (!plan.supported) {
    body.innerHTML = (plan.unavailable
      ? `<p class="notice">Azure has a detectors API for this resource type, but ${esc(plan.unavailable)}. The console tries
          again in 15 minutes. Meanwhile, ${portalLink} shows them.</p>`
      : `<p class="muted">Azure's API has no working detectors for this resource type, so the console can't run them. The portal's
          page can still offer checks: for many types it runs them through Microsoft's Help service, which starts a diagnostic
          run (a write), and the console only reads. ${portalLink}.</p>`) + `<div id="help-guides"></div>`;
    helpGuides(node, body.querySelector("#help-guides"), portalLink)
      .catch((error) => { body.querySelector("#help-guides").innerHTML = errorHtml(error); });
    return;
  }
  const results = new Map();
  const ORDER = { critical: 0, warning: 1, info: 2, healthy: 3, unknown: 4 };
  const insight = (i) => `<div class="insight">${pill(i.status)} ${esc(i.text)}
    ${i.details.length ? `<details class="more"><summary>View details</summary>
      ${i.details.map((d) => `<h5>${esc(d.name)}</h5><div class="md">${azureText(d.value)}</div>`).join("")}</details>` : ""}</div>`;
  const dataTable = (t) => `<details class="more"><summary>${esc(t.title)} <span class="muted">(${t.total} row${t.total === 1 ? "" : "s"})</span></summary>
    ${table(t.columns, t.rows.map((r) => r.map((v) => v ?? "")))}
    ${t.total > t.rows.length ? `<p class="muted">First ${t.rows.length} of ${t.total}; the portal has the rest.</p>` : ""}</details>`;
  const item = (r, open) => `<details class="detector" data-detector="${esc(r.name)}" ${open ? "open" : ""}>
    <summary>${pill(r.status)} ${esc(r.title)} <span class="muted">${esc(r.category)}</span>${(r.times || []).length ? ` <span class="diag-times">· ${diagTimesHtml(r.times)}</span>` : ""}</summary>
    ${r.description ? `<p class="muted">${esc(r.description)}</p>` : ""}
    ${(r.insights || []).length ? r.insights.map(insight).join("") : '<p class="muted">No findings text.</p>'}
    ${(r.notes || []).map((n) => `${n.title ? `<h5>${esc(n.title)}</h5>` : ""}<div class="md">${azureText(n.value)}</div>`).join("")}
    ${(r.tables || []).map(dataTable).join("")}
    ${r.error ? `<p class="muted">${r.failed_at ? `Azure didn't answer at ${esc(dayTime(r.failed_at))}: ` : ""}${esc(r.error)}
      ${r.failed_at ? " Kept for 5 minutes; the tab's Refresh asks again." : ""}</p>` : ""}</details>`;
  const draw = () => {
    if (!body.isConnected) return;
    const opened = new Set([...body.querySelectorAll("details[data-detector][open]")].map((d) => d.dataset.detector));
    const done = [...results.values()].sort((a, b) => (ORDER[a.status] ?? 5) - (ORDER[b.status] ?? 5) || (a.title || "").localeCompare(b.title || ""));
    const happened = done.filter(diagHappened).sort(byLatest);
    const critical = done.filter((r) => diagUntimed(r) && r.status === "critical");
    const untimed = done.filter((r) => diagUntimed(r) && r.status !== "critical");
    const quiet = done.filter((r) => !FLAGGED.has(r.status));
    const waiting = plan.detectors.length - results.size;
    if (!waiting) diagnosticsBadge(node.id, done);
    body.innerHTML = `<p class="muted">These are Azure's own checks, the same as the portal's ${portalLink.replace("Diagnose and solve problems in the portal", "Diagnose and solve problems")}
        (look under the category shown next to each one). They cover the <strong>last 24 hours</strong>, so a finding can be
        something that happened earlier today, not the current state, and the severity is Azure's own rating.</p>
      <p class="muted">${results.size} of ${plan.detectors.length} detectors answered${plan.total > plan.detectors.length ? ` (of ${plan.total} Azure offers${all ? "" : ": health, availability, performance and risk"})` : ""}.
        ${all ? "" : '<button type="button" id="run-all-detectors">Run all</button>'}</p>
      ${waiting ? loading(`${waiting} still answering (Azure's detectors take up to half a minute each)`) : ""}
      <h4 class="diag-head">Happened in the last 24 hours <span class="muted">· newest first, times from Azure's findings</span></h4>
      ${happened.length ? happened.map((r) => item(r, true)).join("") : results.size ? `<p class="ok">✓ No detector found something that happened${waiting ? " so far" : ""}.</p>` : ""}
      ${critical.length ? `<h4 class="diag-head">Critical, without a time <span class="muted">· Azure gave no time: a setting, or a count over the 24 hours</span></h4>
        ${critical.map((r) => item(r, true)).join("")}` : ""}
      ${untimed.length ? `<details ${opened.has("__untimed") ? "open" : ""} data-detector="__untimed"><summary class="muted">${untimed.length} warning(s) without a time:
        settings, best practices and missing data (not counted on the tab)</summary>${untimed.map((r) => item(r, opened.has(r.name))).join("")}</details>` : ""}
      ${quiet.length ? `<details ${opened.has("__quiet") ? "open" : ""} data-detector="__quiet"><summary class="muted">${quiet.length} other detector(s)</summary>${quiet.map((r) => item(r, opened.has(r.name))).join("")}</details>` : ""}`;
    const runAll = $("run-all-detectors");
    if (runAll) runAll.addEventListener("click", () => tabDiagnostics(node, body, true).catch((e) => { body.innerHTML = errorHtml(e); }));
  };
  draw();
  const queue = [...plan.detectors];
  const worker = async () => {
    while (queue.length && body.isConnected) {
      const d = queue.shift();
      try { results.set(d.name, await exploreGet("diagnostics", node, { detector: d.name })); }
      catch (error) { results.set(d.name, { ...d, status: "unknown", insights: [], error: error.message }); }
      draw();
    }
  };
  await Promise.all(Array.from({ length: DETECTORS_AT_ONCE }, worker));
}


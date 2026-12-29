"use strict";

// ------------------------------------------------------------------ security
// Sub-tabs: Exposure & configuration (core/security.py, one read for the scope) and Vulnerabilities (Defender's CVEs).

// Browse's chip for a resource open to all networks.
const exposureChip = (e) => (e ? `<span class="exp-chip ${esc(e.level)}" title="${esc(e.what)}">public</span>` : "");

const SEC_SUBS = ["config", "vulnerabilities", "audit"];
const SEC_TONE = { warning: "warning", info: "info", restricted: "healthy" };
state.secSub = stored.choice("ahc.secSub", SEC_SUBS, "config");
state.secCategories = new Set();
state.secSeverities = new Set(["warning", "info"]);
state.secGroup = stored.choice("ahc.secGroup", ["resource", "finding"], "resource");
const SEC_ORDER = ["warning", "info", "restricted"];

function showSecSub(sub) {
  state.secSub = sub;
  if (state.view === "security") navRecord(true);  // each sub-tab is a page: Back returns to the one before
  stored.set("ahc.secSub", sub);
  for (const b of $("sec-subtabs").querySelectorAll("[data-sec-sub]")) b.classList.toggle("active", b.dataset.secSub === sub);
  $("sec-config").classList.toggle("hidden", sub !== "config");
  $("sec-vulns").classList.toggle("hidden", sub !== "vulnerabilities");
  $("sec-audit").classList.toggle("hidden", sub !== "audit");
  if (sub === "audit" && state.auditLoaded !== JSON.stringify(currentScope())) loadAudit();
  if (sub === "audit" && auditTenant() && appRolesDue()) loadAppRoles();
  if (sub === "config" && state.secLoaded !== JSON.stringify(currentScope())) loadSecurity();
  if (sub === "vulnerabilities" && state.vulnLoaded !== JSON.stringify(currentScope())) loadVulnerabilities();
}

// ------------------------------------------------------------------ access audit
// People who can do more than read without PIM in the scope (Security → Access audit), and apps and managed identities
// with any role, readers last (the Apps & identities switch): one job, filtered on the page.
const AUDIT_ORDER = ["manage_access", "change_all", "credentials", "data_write", "data_read", "change_some", "unknown", "reads"];
const AUDIT_TONES = { manage_access: "critical", change_all: "critical", credentials: "critical", data_write: "critical",
  data_read: "warning", change_some: "warning", unknown: "unknown", reads: "info" };
const AUDIT_APPS_SHOWN = 500;  // the whole tenant can hold thousands: shown 500 at a time
state.auditAppsLimit = AUDIT_APPS_SHOWN;
const AUDIT_SECONDS_PER_SUB = 0.85;  // measured: 30 subscriptions in about 25 s
state.auditLevels = new Set();
state.auditView = stored.choice("ahc.auditView", ["people", "apps"], "people");
const auditApps = () => state.auditView === "apps";
const auditShown = () => !!state.audit || auditTenant();  // the whole tenant's list doesn't wait for the scope's audit

async function loadAudit(options = {}) {
  const scope = currentScope();
  state.auditLoaded = JSON.stringify(scope);
  const token = (state.auditToken = (state.auditToken || 0) + 1);
  state.audit = null;
  $("audit-counters").innerHTML = $("audit-notes").innerHTML = $("audit-saved").innerHTML = $("audit-meta").textContent = "";
  if (!scope.subscriptions.length) {
    if (auditTenant()) { renderAudit(); return; }
    $("audit-body").innerHTML = pickScopeHtml("The access audit reads the role assignments of the subscriptions in scope.");
    return;
  }
  $("audit-body").innerHTML = loading("Reading role assignments…");
  try {
    const started = await api("api/security/access-audit", { method: "POST", body: { subscriptions: scope.subscriptions,
      again: !!options.again, force: !!options.force, ...(scope.groups ? { groups: scope.groups, filtered: true } : {}) } });
    if (token !== state.auditToken) return;
    if (started.too_many) {
      $("audit-body").innerHTML = `<div class="notice partial">${fmt(started.too_many)} subscriptions are in scope, more than
        ${fmt(started.limit)}: the audit reads two lists in each, about ${Math.max(1, Math.round(started.too_many * AUDIT_SECONDS_PER_SUB / 60))}
        minute(s). <button type="button" data-audit-force>Run it anyway</button> or narrow the scope.</div>`;
      return;
    }
    const job = await pollJob(started.job_id, { isCurrent: () => token === state.auditToken, every: 800,
      onRunning: (j) => { if (!auditTenant()) $("audit-body").innerHTML = loading(`${j.phase || "Reading"}…`); } });
    if (!job) return;
    if (job.status !== "done") { $("audit-body").innerHTML = '<p class="muted">Stopped.</p>'; return; }
    state.audit = { jobId: started.job_id, result: job.result, at: started.saved_at ? new Date(started.saved_at) : new Date(),
      saved: Boolean(started.saved_at) };
    renderAudit();
  } catch (error) {
    if (token === state.auditToken && !error.signedOut) $("audit-body").innerHTML = noticeHtml(error);
  }
}

// The entries on screen: people, or apps and managed identities, with the items the filters keep.
function auditEntries() {
  return auditApps() ? auditAppRows() : auditPeople();
}

// Same key as the server's audit_item_key: the export keeps exactly these roles.
const auditItemKey = (it) => `${it.role_id || ""}|${it.scope}|${it.via || ""}`;

// Broad: manages access or changes everything on a whole subscription, management group or the root.
const AUDIT_BROAD = (it) => ["manage_access", "change_all"].includes(it.level) && ["subscription", "management group", "tenant root"].includes(it.scope_type);
const auditWhere = (it, where) => !where || (where === "inherited") === !!it.inherited;

// Every filter but the level tiles, so the tiles count what the other filters keep; widest access and Broad are
// worked out again from the roles kept (an app can be broad only through an inherited role). `skip` leaves one
// pick out, so that pick's counts follow every other filter.
// Subscription and Resource group filters: where a role is given, from its scope ID (a role on a management group has
// neither, so it drops out once one is picked).
const auditSubOf = (scope) => (/^\/subscriptions\/([^/]+)/i.exec(scope || "") || [])[1]?.toLowerCase() || "";
const auditRgOf = (scope) => (/^\/subscriptions\/[^/]+\/resourcegroups\/([^/]+)/i.exec(scope || "") || [])[1]?.toLowerCase() || "";
const auditPlace = (it, sub, rg) => (!sub || auditSubOf(it.scope) === sub) && (!rg || auditRgOf(it.scope) === rg);

// Fills both from `entriesFor(skip)` (each with `items`), counting the people or apps each choice would show; the
// group list only once a subscription is picked, since a tenant can hold thousands.
function fillAuditPlaces(entriesFor) {
  const fill = (select, all, counts, label) => {
    const chosen = select.value;
    if (chosen && !counts.has(chosen)) counts.set(chosen, 0);  // keep the pick visible, at 0
    const options = [...counts].map(([key, n]) => [key, label(key), n]).sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1]));
    select.innerHTML = `<option value="">${all}</option>${options.map(([key, name, n]) =>
      `<option value="${esc(key)}" ${key === chosen ? "selected" : ""}>${esc(name)} (${fmt(n)})</option>`).join("")}`;
  };
  const tally = (entries, keyOf) => {
    const counts = new Map();
    for (const e of entries) for (const key of new Set(e.items.map((it) => keyOf(it.scope)).filter(Boolean))) counts.set(key, (counts.get(key) || 0) + 1);
    return counts;
  };
  const sub = $("audit-sub").value, rg = $("audit-rg");
  fill($("audit-sub"), "all subscriptions", tally(entriesFor("audit-sub"), auditSubOf), (id) => subName(id) || id);
  rg.disabled = !sub;
  if (!sub) { rg.innerHTML = '<option value="">pick a subscription first</option>'; return; }
  fill(rg, "all resource groups", tally(entriesFor("audit-rg"), (scope) => (auditSubOf(scope) === sub ? auditRgOf(scope) : "")), (name) => name);
}

function auditAppBase(skip = "") {
  const apps = auditTenant() ? ((state.appRoles || {}).data || {}).apps || [] : state.audit.result.apps || [];
  const text = $("audit-filter").value.trim().toLowerCase();
  const pick = (id) => (id === skip || (skip === "audit-sub" && id === "audit-rg") ? "" : $(id).value);
  const sub = pick("audit-sub"), rg = pick("audit-rg");
  const role = pick("audit-role"), type = pick("audit-type"), kind = pick("audit-kind"), broad = $("audit-broad").checked;
  const where = auditTenant() ? "" : $("audit-where").value;  // the whole tenant: every role, wherever it's given
  return apps.map((a, i) => {
    // The text finds the app itself (all its roles) or a resource it has a role on (only those roles).
    const itself = !text || `${a.name} ${a.resource_label} ${a.app_id} ${a.id}`.toLowerCase().includes(text);
    const items = a.items.filter((it) => auditWhere(it, where) && (!role || it.role === role) && (!type || it.type_label === type)
      && auditPlace(it, sub, rg) && (itself || `${it.scope_label} ${it.scope}`.toLowerCase().includes(text)));
    const level = items.length ? AUDIT_ORDER[Math.min(...items.map((it) => AUDIT_ORDER.indexOf(it.level)))] : a.level;
    return { ...a, index: i, items, level, broad: items.filter(AUDIT_BROAD).length };
  }).filter((a) => a.items.length && (!kind || a.kind_label === kind) && (!broad || a.broad))
    .sort((a, b) => (b.broad > 0) - (a.broad > 0) || AUDIT_ORDER.indexOf(a.level) - AUDIT_ORDER.indexOf(b.level) || b.items.length - a.items.length);
}

function auditAppRows() {
  return auditAppBase().filter((a) => !state.auditLevels.size || state.auditLevels.has(a.level));
}

// Each option counts the people or apps it would show with the other filters as set; every value in `entries` stays
// listed, at 0 when the other filters rule it out, so a combination that shows nobody is seen before it's picked.
function fillAuditFacets(entries, entriesFor, picks) {
  for (const [id, key, all] of picks) {
    const select = $(id), chosen = select.value, holders = new Map();
    const names = (e) => new Set(key === "kind_label" ? [e.kind_label] : e.items.map((it) => it[key]));
    for (const e of entries) for (const name of names(e)) if (name) holders.set(name, 0);
    for (const e of entriesFor(id)) for (const name of names(e)) if (name) holders.set(name, (holders.get(name) || 0) + 1);
    if (chosen && !holders.has(chosen)) holders.set(chosen, 0);
    const options = [...holders].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    select.innerHTML = `<option value="">${all}</option>${options.map(([name, n]) =>
      `<option value="${esc(name)}" ${name === chosen ? "selected" : ""}>${esc(name)} (${fmt(n)})</option>`).join("")}`;
  }
}

// Where a managed identity's resource lives: tells apart identities with the same name in different subscriptions.
function auditBelongsTo(a) {
  const sub = /^\/subscriptions\/([^/]+)/i.exec(a.resource_id || "");
  return `${esc(a.resource_label)}${sub ? ` <span class="muted">in ${esc(subName(sub[1]))}</span>` : ""}`;
}

// "in scope (N)", "inherited from above (N)", "whole tenant (N)": how many apps each choice shows.
function fillAuditWhere() {
  const apps = (state.audit && state.audit.result.apps) || [], select = $("audit-where"), tenant = ((state.appRoles || {}).data || {}).apps;
  const n = (where) => (where === "tenant" ? tenant && tenant.length : apps.filter((a) => a.items.some((it) => auditWhere(it, where))).length);
  for (const option of select.options) {
    const count = n(option.value);
    option.textContent = `${{ scope: "in scope", inherited: "inherited from above", "": "both", tenant: "whole tenant" }[option.value]}${count == null ? "" : ` (${fmt(count)})`}`;
  }
}

// Apps & identities → whole tenant: every app's roles anywhere, kept on this machine (app_roles.refresh_hours). The
// kept list shows at once, an outdated one while a newer one is read; the first read shows its progress.
const auditTenant = () => auditApps() && $("audit-where").value === "tenant";
// The whole-tenant list on screen is past app_roles.refresh_hours: ask again (the server reads it in the background).
const appRolesDue = () => { const t = state.appRoles || {}; return !t.reading && !!t.data && pastDue(t.data.at, t.data.refresh_hours, t.asked); };

async function loadAppRoles(refresh = false) {
  const t = (state.appRoles = { ...(state.appRoles || {}), phase: "Starting", error: null, reading: true, asked: Date.now() });
  const redraw = () => { if (state.appRoles === t && auditTenant() && state.secSub === "audit") renderAudit(); };
  try {
    let data = await api("api/app-roles/apps", { method: "POST", body: { refresh } });
    if (data.apps) t.data = data;
    if (data.job_id) {
      redraw();
      await pollJob(data.job_id, { isCurrent: () => state.appRoles === t, every: 800,
        onRunning: (j) => { t.phase = j.phase; if (!t.data) redraw(); } });
      data = await api("api/app-roles/apps", { method: "POST", body: {} });
      if (data.apps) t.data = data;
    }
  } catch (error) { t.error = error.message; }
  t.reading = false;
  redraw();
}

function auditTenantHtml() {
  const t = state.appRoles, d = t.data;
  const when = d && new Date(d.at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const age = d ? `Roles across the whole tenant as of <strong>${esc(when)}</strong> (${esc(ago(d.at))}): ${fmt(d.subscriptions)}
    subscription(s)${d.refused ? `, ${fmt(d.refused)} not readable with your sign-in` : ""}. Kept on this machine and read again every
    ${fmt(d.refresh_hours)} hours (Settings → General).` : "";
  return `<div class="notice ${t.error ? "" : "partial"}">${t.error ? `Apps' roles couldn't be read: ${esc(t.error)}` : age}
    ${t.reading ? ` <span class="muted">Reading them again… ${esc(t.phase || "")}</span>`
      : ' <button type="button" class="link" data-app-roles-refresh>Read them again now</button>'}</div>`;
}

// Secrets' and the audit's app rows: that app's roles across the whole tenant, found by its app ID (or object ID).
// Where the jump came from, for "← Back to …": another view, or the audit's own filters as they were.
const AUDIT_KEPT = ["audit-where", "audit-filter", "audit-role", "audit-type", "audit-kind", "audit-sub", "audit-rg"];
function auditFrom() {
  if (state.view === "browse") {  // the page on screen: a resource group's or subscription's, else the resource open
    const page = document.querySelector("#view-browse main").classList.contains("showing-group");
    const group = page && state.groupSummary && groupAtKey(state.groupSummary);
    const label = page && state.groupSummary ? (group ? group.name : state.groupSummary.split("/").pop())
      : page && state.subSummary ? subName(state.subSummary) : state.exploreNode ? state.exploreNode.name : "";
    if (label) return { view: "browse", label };
  }
  if (state.view !== "security") {
    const tab = document.querySelector(`.views button[data-view="${state.view}"]`);
    return { view: state.view, label: tab ? tab.dataset.short || tab.textContent.trim() : state.view };
  }
  return { label: "the list you were on", kept: Object.fromEntries(AUDIT_KEPT.map((id) => [id, $(id).value])), broad: $("audit-broad").checked };
}

function openAppRoles(app) {
  const from = auditFrom();
  if (auditApps() === false) setAuditView("apps");
  $("audit-where").value = "tenant";
  for (const id of ["audit-role", "audit-type", "audit-kind", "audit-sub", "audit-rg"]) $(id).value = "";  // all its roles: no other filter
  $("audit-broad").checked = false;
  state.auditLevels.clear();
  $("audit-filter").value = app.app_id || app.id || app.name || "";
  state.auditFocus = { name: app.name, id: app.id, app_id: app.app_id, filter: $("audit-filter").value, from };
  state.auditAppsLimit = AUDIT_APPS_SHOWN;
  state.secSub = "audit";
  showView("security");
  renderAudit();
}
function auditGoBack() {
  const from = (state.auditFocus || {}).from;
  if (!from) return;
  if (from.view) { showView(from.view); return; }  // the audit stays as it is, for a second look later
  state.auditFocus = null;
  for (const [id, value] of Object.entries(from.kept)) $(id).value = value;
  $("audit-broad").checked = from.broad;
  state.auditAppsLimit = AUDIT_APPS_SHOWN;
  renderAudit();
}

document.addEventListener("click", (event) => {
  const link = event.target.closest && event.target.closest("[data-app-roles]");
  if (!link) return;
  event.preventDefault();
  openAppRoles(JSON.parse(link.dataset.appRoles));
});

// Widest access is worked out from the roles the filters keep; `overall` keeps the level across all their roles.
function auditPeopleBase(skip = "") {
  const people = state.audit.result.people;
  const pick = (id) => (id === skip || (skip === "audit-sub" && id === "audit-rg") ? "" : $(id).value);  // skip: counting that pick
  const sub = pick("audit-sub"), rg = pick("audit-rg"), text = $("audit-filter").value.trim().toLowerCase();
  const role = pick("audit-role"), group = pick("audit-group"), type = pick("audit-type");
  const direct = $("audit-direct").checked, eligible = $("audit-eligible").checked, guests = $("audit-guests").checked;
  return people.map((p, i) => {
    const items = p.items.filter((it) => (!direct || !it.via) && (!eligible || it.eligible_too)
      && (!role || it.role === role) && (!group || it.via === group) && (!type || it.type_label === type) && auditPlace(it, sub, rg));
    const level = items.length ? AUDIT_ORDER[Math.min(...items.map((it) => AUDIT_ORDER.indexOf(it.level)))] : p.level;
    return { ...p, index: i, items, level, overall: p.level };
  }).filter((p) => p.items.length && (!guests || p.guest) && (!text || `${p.name} ${p.upn}`.toLowerCase().includes(text)));
}

function auditPeople() {
  return auditPeopleBase().filter((p) => !state.auditLevels.size || state.auditLevels.has(p.level));
}

// "Open" for a role on a resource (a sub-resource opens its parent), a resource group or a subscription.
function auditOpenHtml(scope) {
  const parts = (scope || "").split("/");
  const open = parts.length >= 9 && /^resourcegroups$/i.test(parts[3]) ? { kind: "resource", id: parts.slice(0, 9).join("/"), name: parts[8] }
    : parts.length === 5 && /^resourcegroups$/i.test(parts[3]) ? { kind: "group", group: `${parts[2]}/${parts[4]}`, name: parts[4] } : null;
  if (parts.length === 3 && /^subscriptions$/i.test(parts[1])) {  // its page: costs, your access and who can act on it
    return ` <button type="button" class="link audit-open" data-audit-sub-page="${esc(parts[2].toLowerCase())}" title="Open its page in Browse">Open</button>`;
  }
  return open ? ` <button type="button" class="link audit-open" data-open="${esc(JSON.stringify(open))}" title="Open its page in Browse">Open</button>` : "";
}

function auditItemsHtml(items, labels, apps = false) {
  if (apps) {
    return `<table class="data-table audit-items apps"><thead><tr><th>Role</th><th>Can</th><th>Where</th></tr></thead><tbody>
      ${items.map((it) => `<tr><td>${esc(it.role)}</td><td>${pillHtml(AUDIT_TONES[it.level], labels[it.level])}
          ${it.condition ? `<details class="more"><summary>with a condition</summary><code class="audit-condition">${esc(it.condition)}</code></details>` : ""}</td>
        <td>${esc(it.scope_label)} ${portalLinkHtml(it.scope, { page: "users", title: "Its Access control (IAM) in the Azure portal" })}${auditOpenHtml(it.scope)}<div class="muted">${esc(it.type_label)}</div></td></tr>`).join("")}</tbody></table>`;
  }
  return `<table class="data-table audit-items people"><thead><tr><th>Role</th><th>Can</th><th>Where</th><th>How</th><th>Until</th><th title="They hold this role standing and can also activate the same role through PIM, so the standing assignment can be removed">Could use PIM instead</th></tr></thead><tbody>
    ${items.map((it) => `<tr><td>${esc(it.role)}</td><td>${pillHtml(AUDIT_TONES[it.level], labels[it.level])}
        ${it.note ? `<div class="muted">${esc(it.note)}</div>` : ""}
        ${it.condition ? `<details class="more"><summary>with a condition</summary><code class="audit-condition">${esc(it.condition)}</code>
          <div class="muted">A condition can limit what this role does (e.g. which roles it may assign): read it before deciding.</div></details>` : ""}</td>
      <td>${esc(it.scope_label)} ${portalLinkHtml(it.scope, { page: "users", title: "Its Access control (IAM) in the Azure portal" })}${auditOpenHtml(it.scope)}<div class="muted">${esc(it.type_label)}</div></td>
      <td>${it.via ? `via group <strong>${esc(it.via)}</strong>` : "assigned directly"}</td>
      <td>${it.until ? `active until ${esc(new Date(it.until).toLocaleDateString())}`
        : it.pim_unknown ? '<span class="muted" title="Neither the subscription nor this resource group lets you read Azure\'s PIM records">standing, or a PIM activation (can\'t tell here)</span>'
        : '<span class="muted">standing</span>'}</td>
      <td>${it.eligible_too ? '<span class="near">yes: they can also activate this role through PIM, so this standing assignment can be removed</span>' : ""}</td></tr>`).join("")}</tbody></table>`;
}

// The People | Apps & identities switch, its counts, and which filters apply to the list on screen.
function auditViewHtml() {
  const s = { ...(state.audit ? state.audit.result.summary : {}) }, tenant = auditTenant() && ((state.appRoles || {}).data || {}).apps;
  if (tenant) s.apps = tenant.length;  // the switch counts what's listed: the whole tenant's apps when that's picked
  for (const b of $("audit-view").querySelectorAll("[data-audit-view]")) {
    const apps = b.dataset.auditView === "apps";
    b.classList.toggle("active", apps === auditApps());
    b.textContent = apps ? `Apps & identities (${s.apps == null ? "–" : fmt(s.apps)})` : `People (${s.people == null ? "–" : fmt(s.people)})`;
  }
  for (const el of document.querySelectorAll(".audit-people-only")) el.classList.toggle("hidden", auditApps());
  for (const el of document.querySelectorAll(".audit-apps-only")) el.classList.toggle("hidden", !auditApps());
  $("audit-filter").placeholder = auditApps() ? "Name, app ID, or a resource it has a role on" : "Name or sign-in name";
}

// The empty "its roles" page: what the app may still do outside Azure roles, read once per app.
function focusPermissionsHtml(f) {
  const key = f.id || f.app_id;
  if (!key) return "";
  const kept = (state.appPermissions = state.appPermissions || {})[key];
  if (!kept) {
    state.appPermissions[key] = { reading: true };
    api("api/access/app/permissions", { method: "POST", body: { app: f.id ? { id: f.id } : { app_id: f.app_id } } })
      .then((data) => { state.appPermissions[key] = { data }; }, (error) => { state.appPermissions[key] = { error: error.message }; })
      .finally(() => { const box = $("audit-app-permissions"); if (box && state.auditFocus === f) box.innerHTML = focusPermissionsHtml(f); });
  }
  if (!kept || kept.reading) return '<p class="muted">Reading its permissions outside Azure (Microsoft Graph and other APIs)…</p>';
  if (kept.error) return `<p class="muted">Its permissions outside Azure couldn't be read: ${esc(kept.error)}</p>`;
  const { permissions, notes } = kept.data;
  return (permissions.length ? permissionsHtml(permissions)
    : '<p class="muted">It holds no permission outside Azure either: nothing in Microsoft Graph or any other API is granted to it.</p>')
    + (notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("");
}

function renderAudit() {
  drawAudit();
  const tenant = auditTenant(), source = tenant ? ((state.appRoles || {}).data || {}).apps : auditApps() ? state.audit.result.apps : state.audit.result.people;
  const bar = $("audit-filter").closest(".filters");  // whole tenant picks another list; inherited or both filter it
  const filtered = state.auditLevels.size > 0 || filtersOn(bar).some((c) => c.id !== "audit-where" || c.value !== "tenant");
  exportLabel($("audit-export-label"), filtered, auditEntries().length, (source || []).length, auditApps() ? "apps and identities" : "people");
}

function drawAudit() {
  if (auditTenant()) {
    auditViewHtml();
    $("audit-meta").textContent = "Whole tenant: every subscription your sign-in can read, not just the scope";
    renderAuditApps();
    return;
  }
  const r = state.audit.result, s = r.summary, labels = r.labels;
  auditViewHtml();
  const at = state.audit.at, when = at.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  $("audit-meta").textContent = `${currentScope().label} · ${s.subscriptions} subscription(s) · ${fmt(s.assignments)} role assignment(s) · read ${when}`;
  // A saved result is a snapshot: access may have changed since, so its age is said above everything else.
  $("audit-saved").innerHTML = state.audit.saved ? `<div class="notice partial">Saved result from <strong>${esc(when)}</strong>
    (${esc(ago(at.toISOString()))}), kept on this machine. Access added or removed since isn't in it:
    <button type="button" data-audit-again>Read it again from Azure</button></div>` : "";
  if (auditApps()) { renderAuditApps(); return; }
  fillAuditFacets(r.people, auditPeopleBase, [["audit-role", "role", "all roles"], ["audit-group", "via", "all groups"],
    ["audit-type", "type_label", "any kind of resource"]]);
  fillAuditPlaces(auditPeopleBase);
  const base = auditPeopleBase(), tally = (k) => base.filter((p) => p.level === k).length;
  $("audit-counters").innerHTML = AUDIT_ORDER.filter((k) => tally(k)).map((k) => `
    <button type="button" class="counter ${AUDIT_TONES[k]} ${state.auditLevels.has(k) ? "active" : ""}" data-audit-level="${k}"
      aria-pressed="${state.auditLevels.has(k)}" title="Show only the people whose widest access is this"><span class="n">${fmt(tally(k))}</span>
      <span class="label">${esc(labels[k])}</span></button>`).join("")
    + `<div class="counter ${s.eligible_too ? "warning" : "healthy"}"><span class="n">${fmt(s.eligible_too)}</span><span class="label">could use PIM instead</span></div>`
    + (s.guests ? `<div class="counter warning"><span class="n">${fmt(s.guests)}</span><span class="label">guest(s)</span></div>` : "");
  const people = auditPeople();
  $("audit-body").innerHTML = !s.people ? '<p class="ok">✓ Nobody in scope can do more than read without PIM.</p>'
    : !people.length ? '<p class="muted">Nobody matches the filters.</p>'
    : `<p class="muted">${fmt(people.length)} of ${fmt(s.people)} people. Widest access first; Show lists each role, where it applies and how they got it.</p>
    <table class="data-table" data-list="audit-people" data-nofilter><thead><tr><th>Person</th><th>Widest access</th><th>Roles</th><th>On</th>
      <th>How</th><th title="They hold this role standing and can also activate the same role through PIM, so the standing assignment can be removed">Could use PIM instead</th><th data-nosort></th></tr></thead><tbody>${people.map((p) => {
      const groups = [...new Set(p.items.filter((it) => it.via).map((it) => it.via))];
      const direct = p.items.filter((it) => !it.via).length;
      const eligible = p.items.filter((it) => it.eligible_too).length;
      return `<tr><td><strong>${esc(p.name || p.id)}</strong>${p.guest ? ' <span class="new-chip">guest</span>' : ""}${p.enabled === false ? ' <span class="muted">(disabled)</span>' : ""}
          <div class="muted">${esc(p.upn || "")}</div></td>
        <td>${pillHtml(AUDIT_TONES[p.level], labels[p.level], { rank: AUDIT_ORDER.indexOf(p.level) })}${p.overall !== p.level
          ? `<div class="muted">${esc(labels[p.overall] || p.overall)} with all roles</div>` : ""}</td>
        <td data-v="${p.items.length}">${fmt(p.items.length)} <span class="muted">${esc([...new Set(p.items.map((it) => it.role))].slice(0, 3).join(", "))}</span></td>
        <td class="muted">${esc([...new Set(p.items.map((it) => it.type_label))].slice(0, 3).join(", "))}</td>
        <td>${direct ? `${fmt(direct)} direct` : ""}${direct && groups.length ? " · " : ""}${groups.length ? `via ${esc(groups.slice(0, 2).join(", "))}${groups.length > 2 ? ` +${groups.length - 2}` : ""}` : ""}</td>
        <td data-v="${eligible}">${eligible ? `<span class="near">${fmt(eligible)} role(s)</span>` : ""}</td>
        <td><button type="button" class="link" data-audit-person="${p.index}">Show</button></td></tr>
      <tr class="hidden" data-attached data-audit-detail="${p.index}"><td colspan="7"></td></tr>`;
    }).join("")}</tbody></table>`;
  auditNotes();
}

function renderAuditApps() {
  const r = state.audit ? state.audit.result : {}, s = r.summary;
  if (!auditTenant() && !r.apps) {
    $("audit-counters").innerHTML = "";
    $("audit-body").innerHTML = `<p class="notice partial">This saved result is from before apps and managed identities were read.
      <button type="button" data-audit-again>Read it again from Azure</button></p>`;
    auditNotes();
    return;
  }
  if (auditTenant() && (!(state.appRoles && (state.appRoles.data || state.appRoles.reading || state.appRoles.error)) || appRolesDue())) loadAppRoles();
  const tenantView = auditTenant(), t = state.appRoles || {};
  if (tenantView) $("audit-saved").innerHTML = t.data || t.error ? auditTenantHtml() : "";
  if (tenantView && !t.data) {
    $("audit-counters").innerHTML = "";
    $("audit-body").innerHTML = t.error ? "" : loading(`${t.phase || "Reading every app's roles across the tenant"}…`)
      + '<p class="muted">One read per subscription you can see, 8 at a time; then it\'s kept on this machine. Other tabs keep working.</p>';
    return;
  }
  const labels = tenantView ? t.data.labels : r.labels;
  fillAuditWhere();
  fillAuditFacets(tenantView ? t.data.apps || [] : r.apps || [], auditAppBase, [["audit-role", "role", "all roles"], ["audit-type", "type_label", "any kind of resource"],
    ["audit-kind", "kind_label", "all kinds"]]);
  fillAuditPlaces(auditAppBase);
  const base = auditAppBase(), tally = (k) => base.filter((a) => a.level === k).length, broadCount = base.filter((a) => a.broad).length;
  $("audit-counters").innerHTML = AUDIT_ORDER.filter((k) => tally(k)).map((k) => `
    <button type="button" class="counter ${AUDIT_TONES[k]} ${state.auditLevels.has(k) ? "active" : ""}" data-audit-level="${k}"
      aria-pressed="${state.auditLevels.has(k)}" title="Show only the apps and identities whose widest access is this"><span class="n">${fmt(tally(k))}</span>
      <span class="label">${esc(labels[k])}</span></button>`).join("")
    + `<div class="counter ${broadCount ? "warning" : "healthy"}" title="Manages access or changes everything on a whole subscription or management group"><span class="n">${fmt(broadCount)}</span><span class="label">broad</span></div>`;
  const apps = auditAppRows();
  const f = state.auditFocus, focus = tenantView && f && $("audit-filter").value === f.filter
    ? `<p class="notice partial">Showing <strong>${esc(f.name || f.filter)}</strong> across the whole tenant ·
      ${f.from ? `<button type="button" class="link" data-audit-back>← Back to ${esc(f.from.label)}</button> · ` : ""}<button type="button" class="link" data-audit-unfocus>Show every app</button></p>` : "";
  const total = tenantView ? t.data.apps.length : s.apps, shown = Math.min(apps.length, state.auditAppsLimit);
  const more = apps.length > shown ? `<p class="notice partial">Showing <strong>${fmt(shown)} of ${fmt(apps.length)}</strong>.
    <button type="button" data-audit-more>Show ${fmt(Math.min(AUDIT_APPS_SHOWN, apps.length - shown))} more</button>
    <span class="muted">or narrow the list with the search, Kind or Role given on.</span></p>` : "";
  $("audit-body").innerHTML = !total ? `<p class="ok">✓ No app or managed identity holds an Azure role ${tenantView ? "you can read" : "in scope"}.</p>`
    : !apps.length && focus ? `${focus}<p class="muted"><strong>${esc(f.name || f.filter)}</strong> holds no Azure role you can read,
      anywhere in the tenant. That doesn't mean it's unused: other services can trust an app without giving it a role.</p>
      <div id="audit-app-permissions">${focusPermissionsHtml(f)}</div>`
    : !apps.length ? '<p class="muted">Nothing matches the filters.</p>'
    : `${focus}<p class="muted">${fmt(apps.length)} of ${fmt(total)} apps and managed identities${tenantView ? " across the whole tenant"
      : $("audit-where").value === "scope" ? ", by the roles given in the scope (Where it's assigned shows those inherited from above)" : ""}. Broad first, then widest access; Show lists each role and where it applies.${$("audit-filter").value.trim() && !focus
      ? " The search finds an app by name or ID, or every app with a role given on a resource it names (only those roles; roles given above it, on its resource group or subscription, show under that one's name)." : ""}</p>
    ${more}
    <table class="data-table" data-list="audit-apps" data-nofilter><thead><tr><th>App or identity</th><th>Kind</th><th>Widest access</th><th>Roles</th><th>On</th>
      <th title="Manages access or changes everything on a whole subscription or management group">Broad</th><th data-nosort></th></tr></thead><tbody>${apps.slice(0, state.auditAppsLimit).map((a) => `
      <tr><td><strong>${esc(a.name || a.id)}</strong>${a.enabled === false ? ' <span class="muted">(disabled)</span>' : ""}
          ${a.resource_id ? `<div class="muted">belongs to ${auditBelongsTo(a)} ${portalLinkHtml(a.resource_id, { label: "↗", title: "Open the resource in the Azure portal" })}</div>`
            : a.app_id ? `<div class="muted">app ID <code>${esc(a.app_id)}</code></div>` : `<div class="muted"><code>${esc(a.id)}</code></div>`}</td>
        <td${a.kind === "agent" ? ' title="An AI agent\'s identity (Copilot Studio, Azure AI Foundry, Security Copilot). Created when someone builds an agent; its owner manages it."' : ""}>${esc(a.kind_label)}</td>
        <td>${pillHtml(AUDIT_TONES[a.level], labels[a.level], { rank: AUDIT_ORDER.indexOf(a.level) })}</td>
        <td data-v="${a.items.length}">${fmt(a.items.length)} <span class="muted">${esc([...new Set(a.items.map((it) => it.role))].slice(0, 3).join(", "))}</span></td>
        <td class="muted">${esc([...new Set(a.items.map((it) => it.type_label))].slice(0, 3).join(", "))}</td>
        <td data-v="${a.broad}">${a.broad ? `<span class="near">${fmt(a.broad)} role(s)</span>` : ""}</td>
        <td><button type="button" class="link" data-audit-app="${a.index}">Show</button></td></tr>
      <tr class="hidden" data-attached data-audit-detail="${a.index}"><td colspan="7"></td></tr>`).join("")}</tbody></table>${more}`;
  if (tenantView) $("audit-notes").innerHTML = t.data.deleted ? noticesHtml([`${fmt(t.data.deleted)} app(s) or identities with a role no longer exist in Microsoft Graph (deleted); left out.`]) : "";
  else auditNotes();
}

function auditNotes() {
  const r = state.audit.result, labels = r.labels, orphaned = r.orphaned || [];
  $("audit-notes").innerHTML = (orphaned.length ? `<details class="more audit-orphaned"><summary><strong>${fmt(orphaned.length)} assignment(s)
      to deleted users, groups or apps</strong> <span class="muted">give nobody access; worth removing</span></summary>
      <table class="data-table" data-list="audit-orphaned"><thead><tr><th>Deleted</th><th>Role</th><th>Can</th><th>Where</th></tr></thead><tbody>
      ${orphaned.map((o) => `<tr><td><code>${esc(o.principal_id)}</code><div class="muted">${esc(o.principal_type)}</div></td><td>${esc(o.role)}</td>
        <td>${pillHtml(AUDIT_TONES[o.level], labels[o.level])}</td>
        <td>${esc(o.scope_label)} ${portalLinkHtml(o.scope, { page: "users", title: "Its Access control (IAM) in the Azure portal" })}<div class="muted">${esc(o.type_label)}</div></td></tr>`).join("")}
      </tbody></table></details>` : "")
    + (r.notes.length ? `<h4>Not shown or not checked</h4>${noticesHtml(r.notes)}` : "");
}

$("audit-body").addEventListener("click", (event) => {
  if (event.target.closest("[data-audit-more]")) { state.auditAppsLimit += AUDIT_APPS_SHOWN; renderAudit(); return; }
  if (event.target.closest("[data-audit-back]")) { auditGoBack(); return; }
  if (event.target.closest("[data-audit-unfocus]")) { $("audit-filter").value = ""; state.auditFocus = null; renderAudit(); return; }
  if (event.target.closest("[data-audit-force]")) { loadAudit({ force: true, again: true }); return; }
  if (event.target.closest("[data-audit-again]")) { freshly(() => loadAudit({ again: true })); return; }
  const subPage = event.target.closest("[data-audit-sub-page]");
  if (subPage) { showSubscriptionSummary(subPage.dataset.auditSubPage); return; }
  const browse = event.target.closest("[data-open]");
  if (browse) { openResource(JSON.parse(browse.dataset.open)); return; }
  const button = event.target.closest("[data-audit-person], [data-audit-app]");
  if (!button) return;
  const index = Number(button.dataset.auditPerson ?? button.dataset.auditApp), row = $("audit-body").querySelector(`[data-audit-detail="${index}"]`);
  const open = row.classList.toggle("hidden") === false;
  button.textContent = open ? "Hide" : "Show";
  if (open) {
    const entry = auditEntries().find((p) => p.index === index);
    const labels = auditTenant() ? state.appRoles.data.labels : state.audit.result.labels;
    row.cells[0].innerHTML = auditItemsHtml(entry ? entry.items : [], labels, auditApps())
      + (auditApps() && !auditTenant() && entry ? `<p class="muted">These are its roles in the scope.
        <button type="button" class="link" data-app-roles="${esc(JSON.stringify({ id: entry.id, app_id: entry.app_id, name: entry.name }))}">See its roles across the whole tenant →</button></p>` : "");
  }
});
function setAuditView(view) {
  if (view === state.auditView) return;
  state.auditView = view;
  stored.set("ahc.auditView", view);
  state.auditLevels.clear();
  state.auditAppsLimit = AUDIT_APPS_SHOWN;
  for (const id of ["audit-role", "audit-type"]) $(id).value = "";
  if (state.audit) renderAudit();
}
$("audit-view").addEventListener("click", (event) => {
  const b = event.target.closest("[data-audit-view]");
  if (b) setAuditView(b.dataset.auditView);
});
// "Security → Access audit" links elsewhere (Details, the graph) open it on People or Apps & identities.
document.addEventListener("click", (event) => {
  const go = event.target.closest && event.target.closest("[data-goto-audit]");
  if (!go) return;
  const from = auditFrom(), back = $("audit-return");
  setAuditView(go.dataset.gotoAudit === "apps" ? "apps" : "people");
  state.secSub = "audit";
  showView("security");
  back.innerHTML = from.view ? `<button type="button" class="link" data-audit-return="${esc(from.view)}">← Back to ${esc(from.label)}</button>` : "";
  back.classList.toggle("hidden", !from.view);
});
$("audit-return").addEventListener("click", (event) => {
  const b = event.target.closest("[data-audit-return]");
  if (b) showView(b.dataset.auditReturn);  // the page stays as it was: Browse keeps its group or resource
});
$("audit-counters").addEventListener("click", (event) => {
  const tile = event.target.closest("[data-audit-level]");
  if (!tile || !auditShown()) return;
  const key = tile.dataset.auditLevel;
  if (state.auditLevels.has(key)) state.auditLevels.delete(key); else state.auditLevels.add(key);
  state.auditAppsLimit = AUDIT_APPS_SHOWN;
  renderAudit();
});
$("audit-filter").addEventListener("input", debounce(() => { state.auditAppsLimit = AUDIT_APPS_SHOWN; if (auditShown()) renderAudit(); }, 200));
$("audit-sub").addEventListener("change", () => { $("audit-rg").value = ""; });  // a group belongs to one subscription
for (const id of ["audit-direct", "audit-eligible", "audit-guests", "audit-role", "audit-group", "audit-type", "audit-kind", "audit-broad", "audit-where",
  "audit-sub", "audit-rg"]) {
  $(id).addEventListener("change", () => { state.auditAppsLimit = AUDIT_APPS_SHOWN; if (auditShown()) renderAudit(); });
}
$("audit-where").addEventListener("change", () => {  // back from the whole tenant before the scope's audit is in
  if (auditShown()) return;
  $("audit-saved").innerHTML = $("audit-notes").innerHTML = $("audit-meta").textContent = "";
  if (currentScope().subscriptions.length) $("audit-body").innerHTML = loading("Reading role assignments…"); else loadAudit();
});
$("audit-refresh").addEventListener("click", () => freshly(() => loadAudit({ again: true })));
$("audit-saved").addEventListener("click", (event) => {
  if (event.target.closest("[data-app-roles-refresh]")) { loadAppRoles(true); return; }
  if (event.target.closest("[data-audit-again]")) freshly(() => loadAudit({ again: true }));
});
for (const fmtName of ["md", "csv", "pdf"]) {
  $(`audit-export-${fmtName}`).addEventListener("click", async () => {
    const tenant = auditApps() && auditTenant();
    if (tenant ? !(state.appRoles || {}).data : !state.audit) return;
    const keep = auditEntries().map((e) => [e.id, e.items.map(auditItemKey)]);
    const path = tenant ? "api/app-roles/export" : `api/security/access-audit/${state.audit.jobId}/export`;
    try { await download(path, { format: fmtName }, `access-audit.${fmtName}`, { view: state.auditView, keep }); }
    catch (error) { showMessage(error.message, true); }
  });
}

async function loadSecurity() {
  const scope = currentScope();
  state.secLoaded = JSON.stringify(scope);
  const token = (state.secToken = (state.secToken || 0) + 1);
  if (!scope.subscriptions.length) {
    $("sec-counters").innerHTML = "";
    $("sec-body").innerHTML = pickScopeHtml("Security reads the settings of every resource in scope.");
    return;
  }
  $("sec-counters").innerHTML = "";
  $("sec-body").innerHTML = loading("Reading settings, NSG rules, public IPs and recent changes…");
  try {
    const data = await api("api/security", { params: scopeParams(scope) });
    if (token !== state.secToken) return;
    state.security = data;
    $("sec-meta").innerHTML = `${esc(scope.label)} · ${asOfHtml()}`;
    renderSecurity();
  } catch (error) {
    if (token === state.secToken) { state.secLoaded = ""; $("sec-body").innerHTML = noticeHtml(error); }
  }
}

// Security's area tiles (findings, then how many are warnings), drawn the same on Security and on Summary.
function securityTilesHtml(data, active = new Set()) {
  return data.categories.map(({ key, label }) => {
    const c = data.counts[key];
    const tone = c.warning ? "warning" : c.info ? "info" : "healthy";
    const on = active.has(key);
    return `<button type="button" class="counter ${tone} ${on ? "active" : ""}" data-sec-category="${key}" aria-pressed="${on}"
      title="Show only ${esc(label)} on Security (click again there to show everything)"><span class="n">${c.warning + c.info}</span>
      <span class="label">${esc(label)}</span>${c.warning ? `<br><span class="label">${c.warning} warning${c.warning === 1 ? "" : "s"}</span>` : ""}</button>`;
  }).join("");
}

// Security on one area, from Summary's tiles or Triage's card (which counts the warnings only).
function openSecurityArea(category, { warningsOnly = false } = {}) {
  state.secCategories = new Set([category]);
  if (warningsOnly) {
    showEverything("sec-config");
    state.secSeverities = new Set(["warning"]);
    for (const box of $("sec-config").querySelectorAll("[data-sec-sev]")) box.checked = box.value === "warning";
    syncFilterBars();
  }
  state.secSub = "config";
  openRead("security", "secToken", renderSecurity);
}

function renderSecurity() {
  const data = state.security;
  if (!data) return;
  const recent = $("sec-recent").checked;
  const isRecent = (r) => r.created_at || r.changed_at;
  $("sec-counters").innerHTML = securityTilesHtml(data, state.secCategories);
  const text = $("sec-filter").value.trim().toLowerCase();
  const rows = data.rows.filter((r) => state.secSeverities.has(r.severity)
    && (!state.secCategories.size || state.secCategories.has(r.category)) && (!recent || isRecent(r))
    && (!text || [r.name, r.display_type, r.resource_group, r.what, subName(r.subscription_id)].some((v) => (v || "").toLowerCase().includes(text))));
  const label = Object.fromEntries(data.categories.map((c) => [c.key, c.label]));
  const who = (at, by, verb) => (at ? `<div>${verb} ${esc(dayTime(at))}</div><div class="muted">${esc(by || "unknown")}</div>` : "");
  const changed = (r) => (who(r.created_at, r.created_by, "Created") + who(r.changed_at, r.changed_by, "Setting changed")) || '<span class="muted">–</span>';
  const resourceCell = (r) => `<button type="button" class="link" data-open="${esc(JSON.stringify({ kind: "resource", id: r.id, name: r.name }))}"
    title="Open it in Browse"><strong>${esc(r.name)}</strong></button> ${portalLinkHtml(r.id)}<div class="muted">${esc(r.display_type)}</div>`;
  const whereCell = (r) => `${esc(r.resource_group)}<div class="muted">${esc(subName(r.subscription_id))}${r.location ? ` · ${esc(r.location)}` : ""}</div>`;
  const sevPill = (severity) => pillHtml(SEC_TONE[severity], severity, { rank: SEC_ORDER.indexOf(severity) });
  for (const b of $("sec-config").querySelectorAll("[data-sec-group]")) b.classList.toggle("active", b.dataset.secGroup === state.secGroup);
  let listHtml;
  if (state.secGroup === "resource") {
    const byId = new Map();
    for (const r of rows) {
      const key = r.id.toLowerCase();
      if (!byId.has(key)) byId.set(key, { ...r, findings: [] });
      byId.get(key).findings.push(r);
    }
    const groups = [...byId.values()].map((g) => ({ ...g, severity: SEC_ORDER[Math.min(...g.findings.map((f) => SEC_ORDER.indexOf(f.severity)))] }));
    groups.sort((a, b) => SEC_ORDER.indexOf(a.severity) - SEC_ORDER.indexOf(b.severity) || b.findings.length - a.findings.length
      || a.name.localeCompare(b.name));
    const tally = (g) => SEC_ORDER.map((s) => [s, g.findings.filter((f) => f.severity === s).length]).filter(([, n]) => n)
      .map(([s, n]) => `<span class="sec-dot ${s}"></span>${n} ${s}`).join(" &nbsp;");
    const types = new Set(groups.map((g) => g.display_type)).size;
    const resourceTable = (part) => `<table class="data-table" data-list="security-resources"><thead><tr><th></th><th>Resource</th><th>Where</th><th>Areas</th><th>Findings</th>
        <th>Created / changed (last ${data.change_days} days)</th></tr></thead><tbody>${part.map((g) => `
        <tr class="clickable" data-sec-row><td>${sevPill(g.severity)}</td><td>${resourceCell(g)}</td><td>${whereCell(g)}</td>
          <td>${esc([...new Set(g.findings.map((f) => label[f.category] || f.category))].join(", "))}</td>
          <td data-v="${g.findings.length}"><span class="sec-caret" aria-hidden="true">▸</span> ${tally(g)}</td><td>${changed(g)}</td></tr>
        <tr class="vuln-detail hidden" data-attached><td colspan="6"><ul class="sec-findings">${g.findings
          .sort((a, b) => SEC_ORDER.indexOf(a.severity) - SEC_ORDER.indexOf(b.severity)).map((f) =>
          `<li><span class="sec-dot ${esc(f.severity)}" title="${esc(f.severity)}"></span>${esc(f.what)}
            <span class="muted">· ${esc(label[f.category] || f.category)}</span>${f.action ? `<div class="muted">${esc(f.action)}</div>` : ""}</li>`).join("")}</ul></td></tr>`).join("")}
      </tbody></table>`;
    const warned = (part) => part.filter((g) => g.severity === "warning").length;
    listHtml = groups.length ? `<div class="table-tools"><span class="muted">${groups.length.toLocaleString()} resource(s) of ${types} type(s),
        ${rows.length.toLocaleString()} finding(s). Click a row to see its findings.</span><span class="spacer"></span>
        <button type="button" class="link" data-sec-expand="1">Expand all</button> · <button type="button" class="link" data-sec-expand="0">Collapse all</button></div>
      ${groupedHtml("security-types", groups, {
        groupOf: (g) => ({ key: (g.display_type || "").toLowerCase(), label: g.display_type || "Other" }),
        order: (a, b) => (warned(b.rows) > 0) - (warned(a.rows) > 0) || b.rows.length - a.rows.length || byName(a.label, b.label),
        note: (part) => (warned(part) ? ` <span class="sec-dot warning"></span><span class="muted">${warned(part)} with warnings</span>` : ""),
        body: resourceTable, filtering: !!text })}` : "";
  } else {
    listHtml = rows.length ? table(["", "Resource", "Where", "Area", "Finding", "What to do", `Created / changed (last ${data.change_days} days)`],
      rows.map((r) => [markup(sevPill(r.severity)), markup(resourceCell(r)), markup(whereCell(r)), label[r.category] || r.category, r.what, r.action || "",
        markup(changed(r))]), "security") : "";
  }
  $("sec-body").innerHTML = `${data.truncated ? errorHtml(`A read stopped at ${data.max_rows.toLocaleString()} rows: narrow the scope to see the rest.`) : ""}
    ${(data.risky_ports || []).length ? `<p class="muted rule">Ports that are a warning when open to the internet: ${esc(data.risky_ports.join(", "))} · ${settingLink("security.risky_ports", "change")}</p>` : ""}
    ${(data.errors || []).map((e) => noticeHtml(`Couldn't read ${e}`)).join("")}
    ${listHtml || `<p class="ok">✓ Nothing ${recent ? "created or changed in the last 14 days " : ""}matches what's picked.</p>`}
    ${queriesSentHtml(data)}`;
}

$("sec-subtabs").addEventListener("click", (event) => {
  const b = event.target.closest("[data-sec-sub]");
  if (b) showSecSub(b.dataset.secSub);
});
$("sec-counters").addEventListener("click", (event) => {
  const tile = event.target.closest("[data-sec-category]");
  if (!tile) return;
  const key = tile.dataset.secCategory;
  if (state.secCategories.has(key)) state.secCategories.clear(); else state.secCategories = new Set([key]);
  renderSecurity();
});
$("sec-config").addEventListener("change", (event) => {
  if (event.target.matches("[data-sec-sev]")) {
    if (event.target.checked) state.secSeverities.add(event.target.value); else state.secSeverities.delete(event.target.value);
  }
  if (event.target.matches("[data-sec-sev], #sec-recent")) renderSecurity();
});
$("sec-filter").addEventListener("input", debounce(() => renderSecurity(), 200));  // a redraw at ~6k findings takes 0.2-0.35 s
for (const b of $("sec-config").querySelectorAll("[data-sec-group]")) b.classList.toggle("active", b.dataset.secGroup === state.secGroup);
$("sec-config").addEventListener("click", (event) => {
  const b = event.target.closest("[data-sec-group]");
  if (!b) return;
  state.secGroup = b.dataset.secGroup;
  stored.set("ahc.secGroup", state.secGroup);
  renderSecurity();
});
$("sec-body").addEventListener("click", (event) => {
  const open = event.target.closest("[data-open]");
  if (open) { openResource(JSON.parse(open.dataset.open)); return; }
  const more = event.target.closest("[data-more]");
  if (more) { showMore(more); renderSecurity(); return; }
  const all = event.target.closest("[data-sec-expand]");
  if (all) {
    const open = all.dataset.secExpand === "1";
    for (const row of $("sec-body").querySelectorAll("[data-sec-row]")) toggleSecRow(row, open);
    for (const heading of $("sec-body").querySelectorAll("details.scope-group")) heading.open = open;
    return;
  }
  const row = event.target.closest("[data-sec-row]");
  if (row) toggleSecRow(row);
});

function toggleSecRow(row, open = null) {
  const detail = row.nextElementSibling;
  if (!detail || !("attached" in detail.dataset)) return;
  const show = open ?? detail.classList.contains("hidden");
  detail.classList.toggle("hidden", !show);
  row.querySelector(".sec-caret").textContent = show ? "▾" : "▸";
}
$("sec-refresh").addEventListener("click", () => freshly(loadSecurity));

async function loadNetwork() {
  const scope = currentScope();
  state.networkLoaded = true;
  const token = (state.networkToken = (state.networkToken || 0) + 1);
  if (!scope.subscriptions.length) {
    $("network-body").innerHTML = pickScopeHtml("Network reads the VNets and subnets in scope.");
    return;
  }
  $("network-body").innerHTML = loading("Reading VNets and subnets…");
  try {
    const data = await api("api/network", { params: scopeParams(scope) });
    if (token !== state.networkToken) return;
    state.network = data;
    $("network-meta").innerHTML = `${data.vnets.length} VNet(s) in ${esc(scope.label)} · ${asOfHtml()} · subnets turn yellow at ${data.warn_percent}% and red at ${data.critical_percent}% of usable IPs in use`;
    renderNetwork();
  } catch (error) {
    if (token === state.networkToken) $("network-body").innerHTML = noticeHtml(error);
  }
}

// With `live` (a share too), two layers: the light one is `percent` (reserved), the solid one what's used now.
function usageBar(percent, status, live = null, liveStatus = "", title = "") {
  if (percent == null) return '<span class="muted">–</span>';
  const tone = (t) => (t === "critical" || t === "warning" ? t : "");
  const width = (n) => `width:${Math.max(0, Math.min(100, n))}%`;
  if (live == null) {
    return `<div class="usage" title="${percent}%"><span class="used ${tone(status)}" style="${width(percent)}"></span></div>`;
  }
  return `<div class="usage layered" title="${esc(title || `${percent}% reserved · ${live}% used now`)}"><span class="used ${tone(status)}" style="${width(percent)}"></span>
    <span class="live ${tone(liveStatus)}" style="${width(live)}"></span></div>`;
}

function renderNetwork() {
  const data = state.network;
  if (!data) return;
  const text = $("network-filter").value.trim().toLowerCase();
  const rows = data.vnets.filter((v) => !text || [v.name, v.resource_group, subName(v.subscription_id), v.spaces.join(" ")]
    .some((x) => (x || "").toLowerCase().includes(text)));
  const note = data.usage_reported ? "" : `<p class="notice">Resource Graph didn't report IP usage for these subnets, so only
    address space is shown here. Open a VNet for Azure's own per-subnet usage.</p>`;
  $("network-body").innerHTML = note + (rows.length ? `<table class="data-table"><thead><tr><th>Status</th><th>VNet</th>
      <th>Subscription</th><th>Resource group</th><th>Address space</th><th>Allocated to subnets</th><th class="num">Subnets</th>
      <th>Fullest subnets (IPs in use)</th></tr></thead><tbody>${rows.map((v) => `
    <tr class="clickable ${state.vnetId === v.id ? "selected" : ""}" data-vnet="${esc(v.id)}">
      <td>${pill(v.status)}</td><td>${esc(v.name)}</td><td>${esc(subName(v.subscription_id))}</td><td>${esc(v.resource_group)}</td>
      <td>${esc(v.spaces.join(", "))}</td>
      <td>${usageBar(v.allocated_percent)} <span class="muted">${v.allocated_percent ?? "–"}%</span></td>
      <td class="num">${v.subnets}</td>
      <td>${v.fullest.map((f) => `${esc(f.name)} ${pillHtml(f.status, `${f.percent}%`)}`).join(" ") || '<span class="muted">–</span>'}</td>
    </tr>`).join("")}</tbody></table>` : '<p class="muted">No VNets in this scope.</p>');
}

async function loadVnet(id) {
  state.vnetId = id;
  renderNetwork();
  const box = $("vnet-detail");
  box.innerHTML = loading("Reading the VNet and Azure's subnet usage…");
  scrollUnderPinned(box);
  try {
    const v = await api("api/network/vnet", { params: { id } });
    if (state.vnetId !== id) return;
    renderVnet(v);
  } catch (error) {
    box.innerHTML = noticeHtml(error);
  }
}

function spaceBar(space, subnets) {
  const status = Object.fromEntries(subnets.map((s) => [s.name, s.status]));
  const start = (cidr) => cidr.split("/")[0];
  const base = ipToNumber(start(space.cidr));
  const size = space.total;
  const blocks = space.blocks.map((b) => {
    const offset = ipToNumber(start(b.cidr)) - base;
    const width = 2 ** ((space.cidr.includes(":") ? 128 : 32) - Number(b.cidr.split("/")[1]));
    return `<span class="block ${esc(status[b.subnet] || "")}" style="position:absolute;left:${(100 * offset / size).toFixed(3)}%;width:${Math.max(0.3, 100 * width / size).toFixed(3)}%"
      title="${esc(b.subnet)}: ${esc(b.cidr)}"></span>`;
  }).join("");
  return `<div class="space-bar" style="position:relative">${blocks}</div>`;
}

function ipToNumber(ip) {
  if (ip.includes(":")) return 0;  // IPv6 bars are drawn by order only
  return ip.split(".").reduce((n, part) => n * 256 + Number(part), 0);
}

function renderVnet(v) {
  state.vnet = v;
  const portal = `${PORTAL}/#@${state.tenant}/resource${v.id}`;
  // By name until a header is clicked (the shared list helper); CIDRs sort by address, Used by its percentage.
  const subnetRows = [...v.subnets].sort((a, b) => byName(a.name, b.name)).map((s) => `<tr>
    <td>${pill(s.status)}</td><td>${esc(s.name)}</td>
    <td data-v="${s.cidrs[0] ? ipToNumber(s.cidrs[0].split("/")[0]) : ""}">${esc(s.cidrs.join(", "))}</td>
    <td class="num">${s.usable}</td><td class="num">${s.used ?? "–"}</td>
    <td data-v="${s.percent ?? ""}">${s.percent != null ? `${usageBar(s.percent, s.status)} <span class="muted">${s.percent}%</span>` : `<span class="muted">${esc(s.note || "–")}</span>`}</td>
    <td>${esc(s.nsg)}</td><td>${esc(s.route_table)}</td><td>${esc(s.delegations)}</td></tr>`).join("");
  const exportButtons = ["md", "csv", "pdf"].map((fmt) =>
    `<button type="button" data-vnet-export="${fmt}">Export ${fmt === "md" ? "Markdown" : fmt.toUpperCase()}</button>`).join(" ");
  $("vnet-detail").innerHTML = `
    <div class="vnet-head"><h3>${esc(v.name)}</h3><span class="muted">${esc(v.resource_group)} · ${esc(v.location)} ·
      IP usage from ${esc(v.usage_source)}</span><span class="spacer"></span>
      <a href="${safeHref(portal)}" target="_blank" rel="noopener">Open in portal</a> ${exportButtons}</div>
    <h4>Address spaces</h4>
    ${v.spaces.map((sp) => `<div><strong>${esc(sp.cidr)}</strong> <span class="muted">${sp.allocated.toLocaleString()} of
      ${sp.total.toLocaleString()} addresses allocated to subnets (${sp.percent}%) · ${sp.free.toLocaleString()} free · hover a block for its subnet</span>
      ${spaceBar(sp, v.subnets)}</div>`).join("")}
    ${v.outside.length ? `<p class="notice">Subnet prefixes outside every address space: ${esc(v.outside.join(", "))}</p>` : ""}
    <h4>Subnets <span class="muted">(Azure reserves 5 addresses in every IPv4 subnet)</span></h4>
    <table class="data-table" data-list="subnets"><thead><tr><th>Status</th><th>Subnet</th><th>CIDR</th>
      <th class="num">Usable</th><th class="num">In use</th><th>Used</th>
      <th>NSG</th><th>Route table</th><th>Delegations</th></tr></thead><tbody>${subnetRows}</tbody></table>
    <h4>Free ranges</h4>
    ${v.spaces.some((sp) => sp.free_ranges.length) ? `<table class="data-table"><thead><tr><th>Address space</th><th>Free CIDR blocks</th></tr></thead><tbody>
      ${v.spaces.map((sp) => `<tr><td>${esc(sp.cidr)}</td><td>${esc(sp.free_ranges.join(", ") || "none")}</td></tr>`).join("")}</tbody></table>`
      : '<p class="muted">No free address space left.</p>'}
    <h4>Subnet sizes that still fit</h4>
    ${v.sizes.length ? `<table class="data-table"><thead><tr><th>Address space</th><th>Size</th><th>First free</th>
      <th class="num">How many fit</th><th class="num">Usable IPs each</th></tr></thead><tbody>${v.sizes.map((r) => `<tr>
      <td>${esc(r.address_space)}</td><td>${esc(r.prefix)}</td><td>${esc(r.next_cidr)}</td><td class="num">${r.count}</td>
      <td class="num">${r.usable_ips}</td></tr>`).join("")}</tbody></table>` : '<p class="muted">No room for another subnet.</p>'}`;
}

$("network-body").addEventListener("click", (event) => {
  const row = event.target.closest("tr[data-vnet]");
  if (row) loadVnet(row.dataset.vnet);
});
$("vnet-detail").addEventListener("click", async (event) => {
  const fmt = event.target.dataset && event.target.dataset.vnetExport;
  if (!fmt || !state.vnetId) return;
  try {
    await download("api/network/vnet/export", { id: state.vnetId, format: fmt }, `vnet.${fmt}`);
  } catch (error) {
    $("vnet-detail").insertAdjacentHTML("afterbegin", noticeHtml(error));
  }
});
$("network-filter").addEventListener("input", debounce(renderNetwork, 200));
$("network-refresh").addEventListener("click", () => freshly(loadNetwork));


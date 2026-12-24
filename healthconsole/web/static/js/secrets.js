"use strict";

// ------------------------------------------------------------------ secrets
// Every secret, key and certificate expiry in scope, plus the app registrations whose apps hold a role there. The scan
// starts in the background with the page (the tab's badge shows what's red); the server reuses it for 10 minutes.

const LONG_EXPIRED_DAYS = 90;
// Key Vaults (and App Service certificates) | App registrations: one scan, two lists, so a vault's rows and an app's
// credentials never share a table.
state.secretsView = stored.choice("ahc.secretsView", ["vaults", "apps"], "vaults");
const isAppRow = (r) => r.source === "App registration" || r.source === "Enterprise app";
const isSsoRow = (r) => r.source === "Enterprise app";
const appWord = (n) => (n === 1 ? "app" : "apps");
const appsText = (n) => `${fmt(n)} ${appWord(n)}`;
const inSecretsView = (r) => isAppRow(r) === (state.secretsView === "apps");
// App registrations' Show pick: "role" with a role in scope, "owned" the ones you own (an older scan has no flags),
// "all" every app registration in the tenant: its own read (loadTenantApps), started when picked.
const secretsWhich = (r, which = $("secrets-which").value) => !isAppRow(r) || which === "all"
  || (which === "role" ? r.role_in_scope !== false : !!r.owned);
const tenantPicked = () => state.secretsView === "apps" && $("secrets-which").value === "all";
const SECRETS_SHOWN = 500;  // the tenant can have tens of thousands of credentials: filter, or export them all
const SECRET_BUCKETS = ["expired", "critical", "warning", "healthy", "info"];

function secretBucket(r) {
  if (r.status === "critical") return r.days_left != null && r.days_left < 0 ? "expired" : "critical";
  return r.status;
}

// Expired is red; still valid but within the critical days is orange, so the two read apart at a glance.
const BUCKET_RANK = { expired: 0, critical: 1, warning: 2, healthy: 3, info: 4 };
const BUCKET_TONE = { expired: "critical", critical: "soon", warning: "warning", healthy: "healthy", info: "info" };

function secretPill(r) {
  const bucket = secretBucket(r);
  return pillHtml(BUCKET_TONE[bucket], bucket === "info" ? "no expiry" : bucket, { rank: BUCKET_RANK[bucket] });
}

function isLongExpired(r) {
  return secretBucket(r) === "expired" && -r.days_left > LONG_EXPIRED_DAYS;
}

async function loadSecrets(options = {}) {
  const scope = currentScope();
  state.secretsLoaded = JSON.stringify(scope);
  const token = (state.secretsToken = (state.secretsToken || 0) + 1);
  if (!scope.subscriptions.length) {
    state.secrets = { noScope: true };
    renderSecrets();
    return;
  }
  state.secrets = { scanning: "Counting vaults" };
  renderSecrets();
  try {
    const body = { subscriptions: scope.subscriptions, ...options };
    if (scope.groups) { body.groups = scope.groups; body.filtered = true; }
    const started = await api("api/secrets", { method: "POST", body });
    if (token !== state.secretsToken) return;
    if (started.too_many) {
      state.secrets = { tooMany: started.too_many, limit: started.limit };
      renderSecrets();
      return;
    }
    let lost = false;
    const job = await pollJob(started.job_id, {
      isCurrent: () => token === state.secretsToken, failed: "The scan failed.",
      onLost: () => { lost = true; return null; },  // the cached job was cleaned up
      onRunning: (j) => {  // the kept list at once, then vaults as they're read
        const fresh = j.partial && (!state.secrets.result || j.partial.rows.length !== state.secrets.result.rows.length);
        state.secrets = { ...state.secrets, scanning: j.phase, ...(j.partial ? { result: j.partial } : {}) };
        renderSecrets(!fresh);
      } });
    if (lost) return loadSecrets({ ...options, rescan: true });
    if (!job || job.status === "cancelled") return;  // a newer scope replaced it
    state.secrets = { result: job.result, jobId: started.job_id, at: new Date() };
    doneToast("secrets", "The Secrets scan finished");
    renderSecrets();
  } catch (error) {
    if (token === state.secretsToken) { state.secrets = { error: error.message }; renderSecrets(); }
  }
}

// Coming back to Secrets asks the server again once a vault list on screen is past secrets.refresh_hours.
function secretsDue() {
  const s = state.secrets || {}, kept = s.result && s.result.kept;
  if (!kept || !s.at || s.scanning) return false;
  return pastDue(Math.min(s.at.getTime(), kept.oldest ? new Date(kept.oldest).getTime() : Infinity), kept.refresh_hours, s.at.getTime());
}

// Above the list: the scan still reading vaults (the kept list shown meanwhile), or how old the kept lists are.
function secretsKeptHtml(s) {
  if (s.scanning && s.result) {
    return `${loading(`${s.scanning}…`, "secrets-phase")}<p class="muted">The list below is what's known so far: saved vault
      lists first, each vault updated as it's read. Exports wait until it finishes.</p>`;
  }
  const kept = s.result && s.result.kept;
  if (!kept || state.secretsView !== "vaults") return "";
  const again = '<button type="button" class="link" data-secrets-again>Read them again now</button>';
  if (!kept.vaults) {
    return `<p class="muted">Every Key Vault was read just now and is kept on this machine; opening Secrets reads a vault
      again once its list is over ${kept.refresh_hours} hour(s) old (Settings → General).</p>`;
  }
  return `<p class="muted">${fmt(kept.vaults)} Key Vault list(s) came from this machine, the oldest read
    <strong>${esc(ago(kept.oldest))}</strong>${kept.read ? `, ${fmt(kept.read)} read now` : ""}. Each is read again once
    over ${kept.refresh_hours} hour(s) old; a secret added since then shows after that. ${again}</p>`;
}

// The tenant-wide read: one Graph read of every app registration (names and dates), kept 10 minutes by the server.
async function loadTenantApps(options = {}) {
  const scope = currentScope(), key = JSON.stringify(scope);
  const t = (state.secretsTenant = { key, scanning: "Starting" });
  renderSecrets();
  try {
    const body = { subscriptions: scope.subscriptions, ...options };
    if (scope.groups) { body.groups = scope.groups; body.filtered = true; }
    const started = await api("api/secrets/tenant-apps", { method: "POST", body });
    const job = await pollJob(started.job_id, {
      isCurrent: () => state.secretsTenant === t, failed: "Reading the app registrations failed.",
      onRunning: (j) => { t.scanning = j.phase; renderSecrets(true); } });
    if (!job || job.status === "cancelled" || state.secretsTenant !== t) return;
    Object.assign(t, { scanning: null, result: job.result, jobId: started.job_id, at: new Date() });
  } catch (error) {
    if (state.secretsTenant !== t) return;
    Object.assign(t, { scanning: null, error: error.message });
  }
  renderSecrets();
}

function renderSecretsBadge() {
  const badge = $("secrets-badge");
  const result = state.secrets && state.secrets.result;
  if (!result) {
    badge.className = "badge warning";
    badge.textContent = state.secrets && state.secrets.scanning ? "…" : "";
    badge.classList.toggle("hidden", !(state.secrets && state.secrets.scanning));
    badge.title = "Scanning vaults…";
    return;
  }
  const rows = result.rows.filter((r) => !isLongExpired(r));
  const red = rows.filter((r) => r.status === "critical").length;
  const yellow = rows.filter((r) => r.status === "warning").length;
  const expired = rows.some((r) => secretBucket(r) === "expired");
  badge.className = `badge ${expired ? "" : red ? "soon" : "warning"}`;
  badge.textContent = String(red || yellow);
  badge.classList.toggle("hidden", !red && !yellow);
  badge.title = `${red} expired or expiring within ${result.critical_days} days, ${yellow} within ${result.warn_days} days`;
}

function sortedSecrets(rows) {
  // Red on top: the most recently expired, then what expires soonest; then yellow, soonest first.
  const rank = { expired: 0, critical: 1, warning: 2, healthy: 3, info: 4 };
  return [...rows].sort((a, b) => {
    const ba = secretBucket(a), bb = secretBucket(b);
    if (ba !== bb) return rank[ba] - rank[bb];
    if (ba === "expired") return b.days_left - a.days_left;
    return (a.days_left ?? 1e9) - (b.days_left ?? 1e9);
  });
}

function renderSecrets(progressOnly = false) {
  renderSecretsBadge();
  if (state.view !== "secrets") return;
  const s = state.secrets || {};
  const exportsOn = !!s.result && !s.scanning;
  for (const fmt of ["md", "csv", "pdf"]) $(`secrets-export-${fmt}`).disabled = !exportsOn;
  const phase = $("secrets-phase");
  if (s.scanning && progressOnly && phase) { phase.textContent = `${s.scanning}…`; return; }
  $("secrets-kept").innerHTML = secretsKeptHtml(s);
  if (secretsNotReady(s) || !s.result) return;
  const tenant = tenantPicked() ? state.secretsTenant : null;
  if (tenantPicked() && (!tenant || tenant.key !== JSON.stringify(currentScope()))) { loadTenantApps(); return; }
  if (tenant && (tenant.scanning || tenant.error)) { tenantAppsPending(tenant, progressOnly); return; }
  // Tenant-wide: its rows replace the scan's app rows; Key Vaults are always the scan's.
  const result = tenant ? { ...s.result, rows: [...s.result.rows.filter((r) => !isAppRow(r)), ...tenant.result.rows],
    errors: [...s.result.errors, ...tenant.result.errors] } : s.result;
  const includeOld = $("secrets-long-expired").checked;
  renderSecretsSwitch(result, includeOld);
  // What the list shows: the card picked, the 90-days box and the text. Show's counts are the apps that would be listed.
  const text = $("secrets-filter").value.trim().toLowerCase();
  const wanted = state.secretsFilter === "problems" ? ["expired", "critical", "warning"] : [state.secretsFilter];
  const listed = (r) => (includeOld || !isLongExpired(r)) && wanted.includes(secretBucket(r))
    && (!text || [r.name, r.vault, r.resource_group, subName(r.subscription_id), r.kind, r.app_id].some((v) => (v || "").toLowerCase().includes(text)));
  renderSecretsWhich(s, listed);
  const visible = result.rows.filter((r) => inSecretsView(r) && secretsWhich(r) && (includeOld || !isLongExpired(r)));
  const old = result.rows.filter((r) => inSecretsView(r) && secretsWhich(r) && isLongExpired(r)).length;
  const tiles = secretsTiles(result, visible, includeOld ? 0 : old);
  renderSecretsCounters(tiles, result);
  const readAt = (tenant || s).at;  // unset while the scan still reads vaults
  $("secrets-meta").textContent = `${tenant ?`${fmt(tenant.result.app_registrations)} app registration(s) in the tenant with a secret or certificate`
    : state.secretsView === "apps" ? `${s.result.app_registrations ?? 0} app registration(s): with a role here or yours`
    : `${result.vaults} Key Vault(s) and App Service certificates`} · ${readAt ? `read ${readAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : "reading now"}`;
  const rows = sortedSecrets(visible.filter(listed));
  state.secretsShown = { rows, job: tenant && state.secretsView === "apps" ? tenant : s };  // what Export sends
  renderSecretsList(result, rows, tiles.find((t) => t[0] === state.secretsFilter)[1], { text, hidden: includeOld ? 0 : old });
}

// Scanning with nothing to show yet, an error, no scope, or more vaults than scan by themselves: says so. True if it did.
function secretsNotReady(s) {
  const say = (html) => { $("secrets-counters").innerHTML = ""; $("secrets-body").innerHTML = html; return true; };
  if (s.scanning && !s.result) {
    $("secrets-kept").innerHTML = "";
    $("secrets-meta").textContent = "";
    return say(loading(`${s.scanning}…`, "secrets-phase")
      + '<p class="muted">One request per vault; large scopes take a minute or two. Other tabs keep working.</p>');
  }
  if (s.error) return say(noticeHtml(s.error));
  if (s.noScope) return say(pickScopeHtml("Secrets & certificates are read from the Key Vaults in scope."));
  if (!s.tooMany) return false;
  say(`<p>${s.tooMany} vaults in scope, more than the automatic limit of ${s.limit}
      (<code>triage.secret_scan_max_vaults</code> in Settings). Narrow the scope above, or scan them all.</p>
      <button type="button" id="secrets-scan-now">Scan ${s.tooMany} vaults now</button>`);
  $("secrets-scan-now").addEventListener("click", () => loadSecrets({ force: true }));
  return true;
}

function tenantAppsPending(tenant, progressOnly) {
  if (progressOnly && tenant.scanning && $("secrets-phase")) { $("secrets-phase").textContent = `${tenant.scanning}…`; return; }
  $("secrets-counters").innerHTML = "";
  $("secrets-meta").textContent = "";
  $("secrets-body").innerHTML = tenant.error ? noticeHtml(tenant.error) : loading(`${tenant.scanning}…`, "secrets-phase")
    + '<p class="muted">Every app registration in the tenant, about 2 seconds per thousand. Names and dates only. Other tabs keep working.</p>';
}

// The switch follows Show's pick and the over-90-days box; App registrations counts apps, Key Vaults counts items.
function renderSecretsSwitch(result, includeOld) {
  const needing = (rows) => rows.filter((r) => (includeOld || !isLongExpired(r)) && ["critical", "warning"].includes(r.status));
  for (const b of $("secrets-view").querySelectorAll("[data-secrets-view]")) {
    const apps = b.dataset.secretsView === "apps", rows = needing(result.rows.filter((r) => isAppRow(r) === apps && secretsWhich(r)));
    const n = apps ? new Set(rows.map((r) => r.app_id)).size : rows.length;
    b.classList.toggle("active", apps === (state.secretsView === "apps"));
    b.textContent = `${apps ? "App registrations" : "Key Vaults"}${n ? ` (${fmt(n)} ${apps ? appWord(n) : ""}${apps ? " " : ""}need action)` : ""}`;
  }
  for (const el of document.querySelectorAll(".secrets-apps-only")) el.classList.toggle("hidden", state.secretsView !== "apps");
}

// Show's options, each with how many apps it would list.
function renderSecretsWhich(s, listed) {
  const appsListed = (rows) => new Set(rows.filter((r) => isAppRow(r) && listed(r)).map((r) => r.app_id)).size;
  for (const option of $("secrets-which").options) {
    const loaded = state.secretsTenant && state.secretsTenant.result;
    option.textContent = option.value === "all"
      ? `all in the tenant${loaded ? ` (${appsText(appsListed(loaded.rows))})` : ""}`
      : `${{ role: "with a role in scope", owned: "you own" }[option.value]} (${appsText(appsListed(s.result.rows.filter((r) => secretsWhich(r, option.value))))})`;
  }
}

// [key, label, tone, count, extra] per counter; `old`: long-expired items hidden by the 90-days box.
function secretsTiles(result, visible, old) {
  const count = (bucket) => visible.filter((r) => secretBucket(r) === bucket).length;
  const needsAction = count("expired") + count("critical") + count("warning");
  const apps = state.secretsView === "apps";
  return [
    ["problems", `${apps ? "Secrets & certificates that need action" : "Needs action"}: expired, critical and warning`, count("expired") ? "critical" : count("critical") ? "soon" : "warning",
      needsAction, apps && needsAction
        ? `in ${appsText(new Set(visible.filter((r) => ["expired", "critical", "warning"].includes(secretBucket(r))).map((r) => r.app_id)).size)}` : ""],
    ["expired", "Expired", "critical", count("expired"), old ? `+${old} expired over ${LONG_EXPIRED_DAYS} days ago` : ""],
    ["critical", `Critical: within ${result.critical_days} days`, "soon", count("critical"), ""],
    ["warning", `Warning: within ${result.warn_days} days`, "warning", count("warning"), ""],
    ["healthy", "Healthy", "healthy", count("healthy"), ""],
    ["info", "No expiry date or disabled", "unknown", count("info"), ""],
  ];
}

function renderSecretsCounters(tiles, result) {
  $("secrets-counters").innerHTML = tiles.map(([key, label, tone, n, extra]) => `
    <button type="button" class="counter ${tone} ${state.secretsFilter === key ? "active" : ""}" data-bucket="${key}"
      aria-pressed="${state.secretsFilter === key}" title="Show ${key === "problems" ? "everything that needs action" : `only: ${esc(label)}`}">
      <span class="n">${fmt(n)}</span><span class="label">${esc(label)}</span>${extra ? `<br><span class="label">${esc(extra)}</span>` : ""}</button>`).join("")
    + (result.errors.length ? `<div class="counter unknown"><span class="n">${result.errors.length}</span>
      <span class="label">reason(s) some vaults couldn't be read (below)</span></div>` : "");
}

// The list under the counters; `hidden`: long-expired items the 90-days box leaves out.
function renderSecretsList(result, rows, heading, { text, hidden }) {
  const inView = result.rows.filter(inSecretsView), apps = state.secretsView === "apps";
  const unique = (list) => new Set(list.map((r) => r.app_id)).size;
  exportLabel($("secrets-export-label"), state.secretsFilter !== "problems" || filtersOn($("secrets-filter").closest(".filters")).length > 0,
    apps ? unique(rows) : rows.length, apps ? unique(inView) : inView.length, apps ? "app registrations" : "items");
  const notReadable = result.errors.length ? `<h4>Not readable</h4>${noticesHtml(result.errors)}` : "";
  if (apps && rows.length) {
    $("secrets-body").innerHTML = secretAppsHtml(heading, rows) + notReadable;
    return;
  }
  const columns = apps
    ? [["status", "Status"], ["vault", "App registration"], ["subscription", "Holds a role in"], ["kind", "Type"], ["name", "Name"],
      ["expires", "Expires"], ["days_left", "When"]]
    : [["status", "Status"], ["subscription", "Subscription"], ["resource_group", "Resource group"], ["vault", "Vault"],
      ["kind", "Type"], ["name", "Name"], ["expires", "Expires"], ["days_left", "When"]];
  $("secrets-body").innerHTML = `<h3>${esc(heading)} <span class="muted">(${fmt(rows.length)})</span></h3>
    ${rows.length > SECRETS_SHOWN ? `<p class="muted">The first ${SECRETS_SHOWN} shown, most urgent first: filter by name or app ID to find one, or export them all.</p>` : ""}
    ${rows.length ? `<table class="data-table" data-list="secrets" data-nofilter><thead><tr>${columns.map(([, label]) =>
      `<th>${label}</th>`).join("")}<th></th></tr></thead>
      <tbody>${rows.slice(0, SECRETS_SHOWN).map(secretRowHtml).join("")}</tbody></table>`
      : `<p class="ok">✓ Nothing ${state.secretsFilter === "problems" ? "expired or expiring" : "here"}${text ? " matching the filter" : ""}.</p>`
        + (hidden ? `<p class="muted">${fmt(hidden)} expired more than ${LONG_EXPIRED_DAYS} days ago and are hidden: tick
          <em>include items expired more than ${LONG_EXPIRED_DAYS} days ago</em> to see them.</p>` : "")}
    ${notReadable}`;
}

// App registrations: one row per app (its most urgent item leads), its listed secrets and certificates under Show.
function secretAppsHtml(heading, rows) {
  const groups = new Map();
  for (const r of rows) (groups.get(r.app_id) || groups.set(r.app_id, []).get(r.app_id)).push(r);  // rows come most urgent first
  const apps = [...groups.values()];
  const tally = (list) => ["expired", "critical", "warning", "healthy", "info"].map((b) => [b, list.filter((r) => secretBucket(r) === b).length])
    .filter(([, n]) => n).map(([b, n]) => `${fmt(n)} ${b === "info" ? "no expiry" : b}`).join(", ");
  const roleless = apps.filter((list) => !isSsoRow(list[0]) && !list[0].subscription_id && !list[0].role_level).length;
  return `<h3>${esc(heading)} <span class="muted">(${appsText(apps.length)}, ${fmt(rows.length)} secret(s) and certificate(s))</span></h3>
    ${roleless ? noRoleNoteHtml(roleless, apps.length) : ""}
    ${apps.length > SECRETS_SHOWN ? `<p class="muted">The first ${SECRETS_SHOWN} apps shown, most urgent first: filter by name or app ID to find one, or export them all.</p>` : ""}
    <table class="data-table" data-list="secrets-apps" data-nofilter><thead><tr><th>Status</th><th>App</th><th>Holds a role in</th>
      <th class="num">Secrets and certificates</th><th>Most urgent</th><th></th></tr></thead>
    <tbody>${apps.slice(0, SECRETS_SHOWN).map((list, i) => {
      const r = list[0];
      return `<tr title="${esc(r.note)}"><td>${secretPill(r)}</td>
        <td>${secretAppHtml(r)}</td>
        <td>${secretHeldHtml(r)}</td>
        <td class="num" data-v="${list.length}">${fmt(list.length)}<div class="muted">${esc(tally(list))}</div></td>
        <td data-v="${r.days_left ?? ""}">${esc(r.kind)} ${esc(r.name)}<div class="muted">${esc(r.expires || "no expiry date")}${r.days_left != null ? ` · ${daysText(r.days_left)}` : ""}</div></td>
        <td><button type="button" class="link" data-secrets-app="${i}" aria-expanded="false">Show</button>
          · ${secretAppActions(r)}</td></tr>
      <tr class="hidden" data-attached data-secrets-app-detail="${i}"><td colspan="6">${table(["Status", "Type", "Name", "Expires", "When"],
        list.map((x) => [markup(secretPill(x)), x.kind, x.name, x.expires || "–", markup(daysCell(x.days_left))]))}</td></tr>`;
    }).join("")}</tbody></table>`;
}

// Said once above the list, not on every row: an app with no Azure role can still be in use.
const noRoleNoteHtml = (n, total) => {
  const where = state.secretsTenant && tenantPicked() ? "you can see" : "in scope";
  const who = total === 1 ? "This app holds" : n === total ? `None of these ${appsText(n)} hold an` : `${fmt(n)} of these ${appsText(total)} hold`;
  return `<p class="notice" data-no-role-note><strong>${who}${n === total && total > 1 ? "" : " no"} Azure role ${where}, but that doesn't mean
    ${total === 1 ? "it's" : "they're"} unused.</strong> Other services can trust an app without giving it a role: API Management checking tokens
    issued for it (validate-jwt), a SQL server with it as its Microsoft Entra admin, a web app signing people in with it (App Service
    authentication), or code outside Azure. Ask the app's owners before you delete it or let its secret expire.</p>`;
};

// The app's cell: its name, yours, single sign-on, its app ID, and who owns it when that was read (rows needing action).
function secretAppHtml(r) {
  const owners = r.owners == null ? ""
    : `<div class="muted">${r.owners === "nobody" ? "no owner: nobody is set to rotate it" : `owners: ${esc(r.owners)}`}</div>`;
  return `${esc(r.vault)}${r.owned ? ` <span class="new-chip" title="You're an owner of this app">yours</span>` : ""}
    ${isSsoRow(r) ? ' <span class="new-chip" title="An enterprise app that signs people in with SAML: when its certificate expires, sign-in to it stops">single sign-on</span>' : ""}
    <div class="muted">app ID <code>${esc(r.app_id)}</code></div>${owners}`;
}

function secretHeldHtml(r) {
  if (isSsoRow(r)) return '<span class="muted">signs people in (SAML)</span>';
  const more = r.subscriptions > 1 ? ` <span class="muted">+${r.subscriptions - 1} more</span>` : "";
  const level = r.role_level ? `${pillHtml(AUDIT_TONES[r.role_level], (((state.secretsTenant || {}).result || {}).labels || {})[r.role_level] || r.role_level)} ` : "";
  return r.subscription_id ? `${level}${esc(subName(r.subscription_id))}${more}`
    : r.role_level ? `${level}<span class="muted">on a management group</span>`
    : `<span class="muted" title="No Azure role doesn't mean unused: see the note above the list">no role ${state.secretsTenant && tenantPicked() ? "you can read" : "in scope"}</span>`;
}

// A single sign-on app holds no Azure role: only its portal link.
const secretAppActions = (r) => `${isSsoRow(r) ? "" : `<button type="button" class="link" data-app-roles="${esc(JSON.stringify({ app_id: r.app_id, name: r.vault }))}"
    title="Every Azure role it holds across the tenant, under Security → Access audit">Its roles</button>
  · `}<a href="${safeHref(tenantPortal(r.portal))}" target="_blank" rel="noopener" title="${isSsoRow(r) ? "Its single sign-on settings" : "Its Certificates &amp; secrets"} in the Azure portal">Open in portal ↗</a>`;

// An app registration isn't an Azure resource: its row opens its Certificates & secrets page in the portal instead.
function secretRowHtml(r) {
  const cells = (where, actions) => `<td>${secretPill(r)}</td>${where}<td>${esc(r.kind)}</td><td>${esc(r.name)}</td>
    <td>${esc(r.expires || "–")}</td><td>${daysCell(r.days_left)}</td><td>${actions}</td>`;
  if (isAppRow(r)) {
    return `<tr title="${esc(r.note)}">${cells(`<td>${secretAppHtml(r)}</td><td>${secretHeldHtml(r)}</td>`, secretAppActions(r))}</tr>`;
  }
  return `<tr class="clickable" data-open="${esc(JSON.stringify({ kind: "resource", id: r.vault_id, name: r.source === "App Service" ? r.name : r.vault }))}"
    title="${esc(r.note)}">${cells(`<td>${esc(subName(r.subscription_id))}</td><td>${esc(r.resource_group)}</td>
    <td>${esc(r.source === "App Service" ? "(App Service)" : r.vault)}</td>`,
    `${browseButtonHtml()} ${watchButton({ id: r.vault_id, name: r.vault, kind: "resource" })}`)}</tr>`;
}

$("secrets-view").addEventListener("click", (event) => {
  const b = event.target.closest("[data-secrets-view]");
  if (!b || b.dataset.secretsView === state.secretsView) return;
  state.secretsView = b.dataset.secretsView;
  stored.set("ahc.secretsView", state.secretsView);
  renderSecrets();
});

$("secrets-counters").addEventListener("click", (event) => {
  const tile = event.target.closest("[data-bucket]");
  if (!tile) return;
  state.secretsFilter = tile.dataset.bucket;
  renderSecrets();
});
$("secrets-body").addEventListener("click", (event) => {
  const show = event.target.closest("[data-secrets-app]");
  if (show) {
    const detail = $("secrets-body").querySelector(`[data-secrets-app-detail="${show.dataset.secretsApp}"]`);
    const open = detail.classList.toggle("hidden") === false;
    show.textContent = open ? "Hide" : "Show";
    show.setAttribute("aria-expanded", String(open));
    return;
  }
  const row = event.target.closest("tr[data-open]");
  if (row) openResource(JSON.parse(row.dataset.open));
});
$("secrets-filter").addEventListener("input", debounce(() => renderSecrets(), 200));
$("secrets-long-expired").addEventListener("change", () => renderSecrets());
$("secrets-which").addEventListener("change", () => renderSecrets());
$("secrets-kept").addEventListener("click", (event) => {
  if (event.target.closest("[data-secrets-again]")) loadSecrets({ rescan: true });
});
$("secrets-refresh").addEventListener("click", () => { if (tenantPicked()) loadTenantApps({ rescan: true }); loadSecrets({ rescan: true }); });
for (const fmt of ["md", "csv", "pdf"]) {
  $(`secrets-export-${fmt}`).addEventListener("click", async () => {
    const shown = state.secretsShown, s = shown && shown.job;
    if (!s || !s.jobId) return;
    // The rows the page lists, by their place in the scan's result: the file holds exactly those, in the page's order.
    const at = new Map(s.result.rows.map((r, i) => [r, i]));
    try {
      await download(`api/secrets/${s.jobId}/export`, { format: fmt }, `secrets.${fmt}`,
        { view: state.secretsView, keep: shown.rows.map((r) => at.get(r)).filter((i) => i !== undefined) });
    } catch (error) {
      $("secrets-body").insertAdjacentHTML("afterbegin", noticeHtml(error));
    }
  });
}


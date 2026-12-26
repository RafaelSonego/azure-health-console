"use strict";

// ------------------------------------------------------------------ triage

const TRIAGE_ORDER = { critical: 0, warning: 1, info: 2 };

// Cards with something to show first (red, yellow, then any with items), then still loading, then empty. Cards that
// arrive later (App Insights, ServiceNow, monitoring tools) are put in place as they land.
function sortTriageCards() {
  const box = $("triage-cards");
  const rank = (el) => (el.classList.contains("critical") ? 0 : el.classList.contains("warning") ? 1
    : el.querySelector("li") ? 2 : el.querySelector(".loading") ? 3 : el.querySelector(".notice, .error") ? 4 : 5);
  const cards = [...box.children].filter((el) => el.classList.contains("card"));
  const sorted = [...cards].sort((a, b) => rank(a) - rank(b) || personaCardRank(a.dataset.card) - personaCardRank(b.dataset.card));
  if (sorted.some((el, i) => el !== cards[i])) for (const el of sorted) box.append(el);
}
new MutationObserver(() => requestAnimationFrame(sortTriageCards)).observe($("triage-cards"), { childList: true });

// Shown by every tab that reads the scope while none is applied: what the tab would read, and the saved scopes to start from.
function pickScopeHtml(reads) {
  if (Array.isArray(state.subscriptions) && !state.subscriptions.length) {
    return `<div class="start-hint"><h3>No subscriptions in this tenant</h3>
      <p>You're signed in to <strong>${esc(state.tenantName || state.tenant)}</strong>, but it has no subscription you can
        read, so there is nothing to pick. ${esc(reads)}</p>
      <div data-other-tenants>${otherTenantsHtml()}</div>
      <p class="muted">Access (your own roles) works without a subscription.</p></div>`;
  }
  const saved = state.savedScopes || [];
  return `<div class="start-hint"><h3>Pick what to look at</h3>
    <p>Nothing is selected yet, so nothing has been queried. ${esc(reads)} Choose <strong>Subscriptions</strong> in the Scope bar
      above and press <strong>Apply</strong>${saved.length ? ", or start from a saved scope:" : "."}</p>
    ${saved.length ? `<div class="start-saved">${saved.map((x, i) => `<button type="button" data-start-saved="${i}">${esc(x.name)}</button>`).join("")}</div>` : ""}
    <p class="muted">Search (top) and Access (your own roles) work without a scope.</p></div>`;
}

async function loadTriage(options = {}) {
  const scope = currentScope();
  const scopeKey = JSON.stringify(scope);
  // Same scope as last time: keep the cards up while loading, and mark what's new against them.
  const previous = state.triageScopeKey === scopeKey ? state.triageLast : null;
  const token = (state.triageToken || 0) + 1;
  state.triageToken = token;
  state.triageLoaded = true;
  if (state.triageScopeKey !== scopeKey) {  // a new scope makes an earlier pod check meaningless; Refresh keeps it, dated
    state.aksSweep = null;
    state.aksSweepToken = (state.aksSweepToken || 0) + 1;
  }
  state.triageScopeKey = scopeKey;
  $("triage-notice").innerHTML = scopeNotices();
  if (!scope.subscriptions.length) {
    $("triage-cards").innerHTML = pickScopeHtml("Triage checks the subscriptions in scope for problems.");
    return;
  }
  if (previous && options.inPlace) {
    $("triage-meta").innerHTML = `${esc(state.triageMetaText || "")} · ${loading("refreshing…")}`;
  } else {
    $("triage-meta").textContent = "";
    $("triage-cards").innerHTML = loading(`Checking ${scope.subscriptions.length} subscription(s) for problems…`);
  }
  state.triageBusy = true;
  try {
    const data = await api("api/triage", { params: scopeParams(scope) });
    if (token !== state.triageToken) return;
    const when = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    state.triageMetaText = `${data.subscriptions} subscription(s) in ${scope.label} · checked ${when}`;
    state.triageChecked = `${data.subscriptions} subscription(s)`;
    state.triageData = data;
    const marks = triageMarks(previous, data.cards);
    state.triageLast = { at: Date.now(), when, items: triageItemKeys(data.cards), status: Object.fromEntries(data.cards.map((c) => [c.key, c.status])) };
    renderTriageSummary();
    const cards = [...data.cards].sort((a, b) => triageRank(a) - triageRank(b));
    $("triage-cards").innerHTML = (data.changes_error ? noticeHtml(data.changes_error) : "") + cards.map((card) => renderCard(card, marks)).join("");
    renderTriageMeta();
    const aks = data.cards.find((c) => c.key === "aks");
    if (state.triagePodCheck && aks && aks.clusters && !(state.aksSweep || {}).running) runAksSweep();
    loadServiceNowCards(scope);
    loadMonitorCards(scope);
    loadAppInsightsCard(scope);
    loadAiModelsCard(scope);
  } catch (error) {
    if (token !== state.triageToken) return;
    if (previous && options.inPlace) $("triage-meta").innerHTML = `${esc(state.triageMetaText || "")} · <span class="stale">refresh failed: ${esc(error.message)}</span>`;
    else $("triage-cards").innerHTML = noticeHtml(error);
  } finally {
    if (token === state.triageToken) state.triageBusy = false;
  }
}

// ---- marks: what's new since the previous load of the same scope (no extra calls: the page compares its own results)

const triageItemKey = (card, item) => `${card.key}|${(item.id || "").toLowerCase()}|${item.name}`;
const STATUS_WEIGHT = { critical: 3, warning: 2, info: 1 };

function triageItemKeys(cards) {
  return new Set(cards.flatMap((card) => card.items.map((item) => triageItemKey(card, item))));
}

function triageMarks(previous, cards) {
  if (!previous) return null;
  return {
    since: previous.when,
    isNew: (card, item) => !previous.items.has(triageItemKey(card, item)),
    worse: (card) => (STATUS_WEIGHT[card.status] || 0) > (STATUS_WEIGHT[previous.status[card.key]] || 0),
  };
}

function renderTriageMeta() {
  const minutes = state.triageAuto || 0;
  let text = esc(state.triageMetaText || "");
  if (minutes && state.triageLast) {
    const next = Math.max(0, state.triageLast.at + minutes * 60000 - Date.now());
    text += ` · <span title="Refreshes by itself while this tab is open and visible">auto every ${minutes} min, next in ${Math.ceil(next / 60000)} min</span>`;
  }
  $("triage-meta").innerHTML = text;
}

// Auto-refresh: only on Triage, only while visible, never on top of a load still running.
function triageAutoTick() {
  const minutes = state.triageAuto || 0;
  if (!minutes || state.view !== "triage" || document.hidden || state.triageBusy || !state.triageLast) return;
  if (!currentScope().subscriptions.length) return;
  if (Date.now() - state.triageLast.at >= minutes * 60000) loadTriage({ inPlace: true });
  else renderTriageMeta();
}
setInterval(triageAutoTick, 15000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) triageAutoTick(); });

$("triage-auto").addEventListener("change", (event) => {
  state.triageAuto = Number(event.target.value);
  state.triageAutoOverride = true;  // this tab only; the default is in Settings
  renderTriageMeta();
  triageAutoTick();
});

// A card shows its worst few rows, then "Show all N" (style.css hides the rest by these counts).
const CARD_ITEMS = 5;
const SUMMARY_ITEMS = 3;  // a summary-level persona sees fewer
function cardListHtml(rows) {
  if (!rows.length) return "";
  const more = rows.length > SUMMARY_ITEMS ? `<button type="button" class="link show-all ${rows.length > CARD_ITEMS ? "past-card" : ""}"
    data-card-all>Show all ${rows.length}</button>` : "";
  return `<ul class="card-list">${rows.join("")}</ul>${more}`;
}

// Any page's cards (Triage, Security, Summary): "Show all N" opens its own card.
document.addEventListener("click", (event) => {
  const all = event.target.closest("[data-card-all]");
  if (all) { all.closest(".card").classList.add("show-all"); all.remove(); }
});

// One row, the same in every Triage card: severity and name, where it is, what's wrong, then one line of actions.
function cardRowHtml({ pill, title, links = "", where = "", body = "", actions = [], after = "", cls = "static", attrs = "" }) {
  const acts = actions.filter(Boolean);
  return `<li class="${cls}" ${attrs}><div class="row-head">${pill} ${title}${links}</div>${where ? `<div class="where">${where}</div>` : ""}
    ${body}${acts.length ? `<div class="row-actions">${acts.join("")}</div>` : ""}${after}</li>`;
}
// "↗" to a page outside the console (the record in the tool it came from, a status post); never opens its row.
const externalIcon = (url, title) => (url ? `<a class="portal-link" href="${safeHref(url)}" target="_blank" rel="noopener" title="${esc(title)}">↗</a>` : "");
const toolLinkIcon = (url, label) => externalIcon(url, `Open in ${label}`);

// A row's own list under its detail (an AI account's deployments), each line with its colour.
function itemLinesHtml(lines) {
  return (lines || []).length ? `<ul class="item-lines">${lines.map((l) => `<li>${pill(l.status)} ${esc(l.text)}</li>`).join("")}</ul>` : "";
}

// An alerting resource's alert names, folded when there are several.
function alertNamesHtml(names) {
  if (!(names || []).length) return "";
  if (names.length === 1) return `<div class="muted">Alert: ${esc(names[0])}</div>`;
  return `<details class="alert-names"><summary>Show ${names.length} alert names</summary>${names.map((n) => `<div>${esc(n)}</div>`).join("")}</details>`;
}

// "↗" on a card item that isn't a resource: a Service Health page in the portal, or a public status post.
function itemLinkHtml(link) {
  const url = portalUrl(link);
  return url.startsWith("https://") ? externalIcon(url, link.health ? "Open in Service Health" : "Open the status post") : "";
}

// A card with nothing to show sorts last, except AKS clusters whose pods are still to check.
function triageRank(card) {
  return TRIAGE_ORDER[card.status] ?? (card.items.length ? 2 : aksCardState(card)?.tone === "unknown" ? 2.5 : 3);
}

// The AKS card's colour counts the pod check: grey until it runs, then the worse of settings and pods.
// A check older than the cards (Refresh without the setting) still counts if it found problems, never as all clear.
function aksCardState(card) {
  if (card.key !== "aks" || !card.clusters || card.error) return null;
  const done = lastAksSweep();
  const count = aksFlagged(card, done);
  if (!done) return { tone: card.status || "unknown", count, line: card.items.length ? "" : `<p class="unchecked">Settings look fine, but pods and
    node machines aren't checked yet. Use <strong>Check pods and detectors</strong> below to know whether the clusters are healthy.</p>` };
  const found = done.result.rows.map((r) => r.status);
  const worst = ["critical", "warning"].find((s) => s === card.status || found.includes(s));
  const settings = card.items.length ? "" : '<p class="ok">✓ No problem in the clusters\' settings</p>';
  if (!aksSweepStale(done)) return { tone: worst || "clear", count, line: settings };
  const when = `${esc(clock(done.at))}, ${esc(ago(new Date(done.at).toISOString()))}`;
  return worst ? { tone: worst, count, line: `${settings}<p class="muted">Pods as checked at ${when}.</p>` }
    : { tone: card.status || "unknown", count, line: `${settings}<p class="unchecked">Pods had no problem when checked at ${when},
      but they may have changed since. Use <strong>Check again</strong> below to see them now.</p>` };
}

// The card's count: each cluster it flags once, from its settings or from the pod check.
function aksFlagged(card, done) {
  const ids = new Set(card.items.map((i) => (i.id || i.name || "").toLowerCase()));
  for (const r of done ? done.result.rows : []) if (r.status === "critical" || r.status === "warning") ids.add((r.id || r.name || "").toLowerCase());
  return ids.size;
}

// The last finished pod check, kept while the next one runs.
function lastAksSweep() {
  const sweep = state.aksSweep || {};
  return sweep.result ? sweep : sweep.last || null;
}
const aksSweepStale = (done) => !!state.triageLast && done.at < state.triageLast.at;


function paintAksCard() {
  const el = document.querySelector('[data-card="aks"]');
  const card = state.triageData && state.triageData.cards.find((c) => c.key === "aks");
  const aks = card && aksCardState(card);
  if (!el || !aks) return;
  el.classList.remove("critical", "warning", "clear", "healthy", "unknown");
  el.classList.add(aks.tone);
  const line = el.querySelector(".aks-state");
  if (line) line.innerHTML = aks.line;
  const count = el.querySelector("h3 .count");
  if (count) count.textContent = aks.count;  // the chip above reads it
}

function renderCard(card, marks = null) {
  const aks = aksCardState(card);
  const tone = aks ? aks.tone : card.status || (card.items.length ? "" : "clear");
  const rows = card.items.map((item) => {
    const where = [item.display_type, item.resource_group, item.subscription_id ? subName(item.subscription_id) : ""].filter(Boolean).join(" · ");
    const open = item.id ? `data-open="${esc(JSON.stringify({ kind: "resource", id: item.id, name: item.name }))}"` : "";
    const fresh = marks && marks.isNew(card, item);
    const diag = item.id && card.key === "alerts" ? diagQuickFor([{ id: item.id, name: item.name }]) : { button: "", box: "" };
    return cardRowHtml({ cls: `${item.id ? "" : "static"} ${fresh ? "is-new" : ""}`, attrs: open,
      pill: itemPill(item), title: `<strong>${esc(item.name)}</strong>`, where: esc(where),
      links: ` ${portalLinkHtml(item.id)}${item.link ? itemLinkHtml(item.link) : ""}${fresh ? ` <span class="new-chip" title="Not listed at the previous refresh (${esc(marks.since)})">new</span>` : ""}`,
      body: `<div>${escTimes(item.detail)}</div>${itemLinesHtml(item.lines)}${alertNamesHtml(item.names)}
        ${item.changed ? `<div class="changed" title="${esc(new Date(item.changed.at).toLocaleString())}">↻ ${esc(item.changed.text)} · ${esc(dayTime(item.changed.at))}</div>` : ""}`,
      actions: item.id ? [browseButtonHtml(), diag.button, watchButton({ id: item.id, name: item.name, kind: "resource" })] : [],
      after: diag.box });
  });
  const worse = marks && marks.worse(card);
  const fresh = marks ? card.items.filter((item) => marks.isNew(card, item)).length : 0;
  return `<div class="card ${tone} ${worse ? "got-worse" : ""}" data-card="${esc(card.key || "")}">
    <h3>${esc(card.title)}${fresh ? ` <span class="new-chip">${fresh} new</span>` : ""}${worse ? ' <span class="worse-chip">worse</span>' : ""}<span class="count">${aks ? aks.count : card.items.length}${card.items.length >= 100 ? "+" : ""}</span></h3>
    <p class="desc">${esc(card.description)}${CARD_SETTINGS[card.key] ? ` <span class="rule">· ${settingLink(CARD_SETTINGS[card.key], "set in Settings")}</span>` : ""}</p>
    ${card.error ? noticeHtml(card.error) : ""}
    ${card.note ? `<p class="muted card-note">${escTimes(card.note)}</p>` : ""}
    ${aks ? `<div class="aks-state">${aks.line}</div>` : ""}
    ${!aks && !card.error && !card.items.length ? `<p class="ok">✓ Nothing found${state.triageChecked ? ` in ${esc(state.triageChecked)}` : ""}</p>` : ""}
    ${cardListHtml(rows)}
    ${(card.links || []).length ? `<p class="card-links muted">${card.links.filter((l) => (l.url || "").startsWith("https://")).map((l) =>
      `<a href="${safeHref(l.url)}" target="_blank" rel="noopener">${esc(l.label)} ↗</a>`).join(" · ")}</p>` : ""}
    ${card.key === "aks" ? `<div class="card-actions" id="aks-sweep">${aksSweepHtml()}</div>` : ""}</div>`;
}

// "Azure's diagnostics" on an alerting item: that one resource's detectors, run on click, never on load or a timer.
// The answers are the Diagnostics tab's own reads, so the tab opens at once afterwards.
const diagQuickTarget = (id, name) => esc(JSON.stringify({ id, name }));
// A resource ID's type, nested ones included (microsoft.web/sites/slots).
function diagTypeOf(id) {
  const parts = String(id).toLowerCase().split("/providers/").pop().split("/");
  return [parts[0], ...parts.slice(1).filter((_, i) => i % 2 === 0)].join("/");
}
// Types that answered "no detectors" this session: their buttons are hidden after that first click.
const diagNoDetectors = (id) => (state.diagNoTypes || new Set()).has(diagTypeOf(id));
function diagQuickButton(id, name, label = "Run Azure's diagnostics") {
  if (diagNoDetectors(id)) return "";
  return `<button type="button" class="link diag-run" data-diag-quick="${diagQuickTarget(id, name)}"
    title="Run Azure's Diagnose and solve problems checks for ${esc(name)} now (up to a minute): what happened in the last 24 hours, with times">${esc(label)}</button>`;
}
// For a row (an alert, a tool's entity, an incident): its exact matches (the green chips: an Azure ID in the record or
// its tags), up to DIAG_QUICK_MAX, picked from one action; with none, the first name match. Never a group or subscription.
const DIAG_QUICK_MAX = 3;
function diagQuickFor(matches) {
  const resources = (matches || []).filter((m) => m.id && !["Resource group", "Subscription"].includes(m.display_type)
    && !diagNoDetectors(m.id));
  const exact = resources.filter((m) => m.confidence === "exact");
  const picked = exact.length ? exact : resources.slice(0, 1);
  const shown = picked.slice(0, DIAG_QUICK_MAX);
  const box = shown.map((m) => diagQuickBox(m.id)).join("");
  if (shown.length < 2) return { button: shown.length ? diagQuickButton(shown[0].id, shown[0].name) : "", box };
  const more = picked.length - shown.length;
  return { button: `<details class="diag-pick"><summary title="Pick which resource to check">Run Azure's diagnostics on… (${picked.length}) ▾</summary>
    <div class="diag-pick-list">${shown.map((m) => diagQuickButton(m.id, m.name, m.name)).join("")}${more > 0
      ? `<p class="muted">+${more} more: open them from the chips, each on its Diagnostics tab.</p>` : ""}</div></details>`, box };
}
const diagQuickBox = (id) =>`<div class="diag-quick" data-diag-for="${esc(id.toLowerCase())}">${diagQuickHtml(id.toLowerCase())}</div>`;

function diagQuickHtml(key) {
  const run = (state.diagQuick || {})[key];
  if (!run) return "";
  const open = `<button type="button" class="link" data-diag-open="${diagQuickTarget(run.id, run.name)}">Open its Diagnostics tab ›</button>`;
  if (run.running) return loading(`Azure's diagnostics for ${run.name}: ${run.running}…`);
  const what = `Azure's diagnostics for <strong>${esc(run.name)}</strong>`;
  if (run.error) return `<p class="muted">${what}:</p>${noticeHtml(run.error)}`;
  if (!run.supported) return `<p class="muted">${what}: ${run.why ? `couldn't be read for this resource type (${esc(run.why)})`
    : `none, Azure has no diagnostics for this resource type (${esc(diagTypeOf(run.id))})`}.</p>`;
  const found = (r) => esc(((r.insights || []).find((i) => i.status === r.status) || {}).text || r.title);
  const happened = run.results.filter(diagHappened).sort(byLatest);
  const critical = run.results.filter((r) => diagUntimed(r) && r.status === "critical");
  const untimed = run.results.filter((r) => diagUntimed(r) && r.status !== "critical").length;
  const rows = [
    ...happened.map((r) => `<li class="static">${pill(r.status)} <strong>${esc(r.title)}</strong> · ${diagTimesHtml(r.times)}<div class="muted">${found(r)}</div></li>`),
    ...critical.map((r) => `<li class="static">${pill(r.status)} <strong>${esc(r.title)}</strong> <span class="muted">· Azure gave no time</span><div class="muted">${found(r)}</div></li>`)];
  return `<p class="muted">${what}, last 24 hours, checked ${esc(clock(run.at))}${happened.length ? " · newest first" : ""}:</p>
    ${rows.length ? `<ul>${rows.join("")}</ul>` : '<p class="ok">✓ No detector found something that happened, or anything critical</p>'}
    <p class="muted">${untimed ? `+${untimed} warning(s) without a time (settings, best practices, missing data) · ` : ""}${open}</p>`;
}

function paintDiagQuick(key) {
  for (const box of document.querySelectorAll(`.diag-quick[data-diag-for="${CSS.escape(key)}"]`)) box.innerHTML = diagQuickHtml(key);
}

async function runDiagQuick(target) {
  const key = target.id.toLowerCase();
  state.diagQuick = state.diagQuick || {};
  if ((state.diagQuick[key] || {}).running) return;
  const run = state.diagQuick[key] = { id: target.id, name: target.name, running: "listing Azure's detectors" };
  paintDiagQuick(key);
  try {
    const out = await runDetectors({ id: target.id }, DETECTORS_AT_ONCE, (done, total) => {
      run.running = `${done} of ${total} detectors answered`;
      paintDiagQuick(key);
    });
    state.diagQuick[key] = { ...run, ...out, running: "", at: Date.now() };
    if (out.supported) {
      diagnosticsBadge(target.id, out.results);
      (state.diagChecked = state.diagChecked || new Set()).add(target.id);
    } else if (!out.why) {  // none offered; a refusal or an outage is tried again
      (state.diagNoTypes = state.diagNoTypes || new Set()).add(diagTypeOf(target.id));
      for (const button of document.querySelectorAll("[data-diag-quick]")) {
        if (!diagNoDetectors(JSON.parse(button.dataset.diagQuick).id)) continue;
        const pick = button.closest(".diag-pick");
        button.remove();
        if (pick && !pick.querySelector("[data-diag-quick]")) pick.remove();
      }
    }
  } catch (error) {
    state.diagQuick[key] = { ...run, running: "", error: error.message };
  }
  paintDiagQuick(key);
}

// Capture phase: these sit inside rows that open the resource on click.
document.addEventListener("click", (event) => {
  const quick = event.target.closest("[data-diag-quick]");
  const open = event.target.closest("[data-diag-open]");
  if (!quick && !open) return;
  event.stopPropagation();
  event.preventDefault();
  if (quick) {
    quick.closest(".diag-pick")?.removeAttribute("open");
    runDiagQuick(JSON.parse(quick.dataset.diagQuick));
  }
  else openResource({ kind: "resource", ...JSON.parse(open.dataset.diagOpen) }, { tab: "diagnostics" });
}, true);

// The AKS card's deeper sweep: one request per cluster for pods by phase, optionally Azure's detectors.
function aksSweepHtml() {
  const sweep = state.aksSweep;
  const done = lastAksSweep();
  const controls = `<button type="button" id="aks-sweep-run" class="${done && !aksSweepStale(done) ? "" : "primary"}">${done ? "Check again" : "Check pods and detectors"}</button>
    <label class="inline"><input type="checkbox" id="aks-sweep-detectors" ${sweep && sweep.detectors ? "checked" : ""}> include Azure's detectors (slower)</label>
    <p class="muted">The card above is one quick query about each cluster's settings. This asks every cluster in scope for
      its pods that aren't ready (crash-looping, failing their checks, not started), pods at their CPU or memory limit or far
      busier than the others where autoscaling won't help, and Azure's own events about its node machines, and optionally Azure's "Diagnose and solve problems" findings.</p>`;
  if (!sweep) return controls;
  if (sweep.running) return loading(`${sweep.running}…`, "aks-sweep-phase");
  if (sweep.error) return controls + noticeHtml(sweep.error);
  const r = sweep.result;
  const c = r.counts;
  const problems = r.rows.filter((row) => row.status !== "healthy");
  return `<p><strong>${r.clusters} cluster(s) checked at ${esc(clock(sweep.at))}:</strong> ${pill("critical")} ${c.critical} · ${pill("warning")} ${c.warning}
      · ${pill("unknown")} ${c.unknown} · ${pill("healthy")} ${c.healthy}</p>
    ${problems.length ? cardListHtml(problems.map((row) => cardRowHtml({ cls: "", pill: pill(row.status), title: `<strong>${esc(row.name)}</strong>`,
      attrs: `data-open="${esc(JSON.stringify({ kind: "resource", id: row.id, name: row.name }))}"`,
      where: `${esc(row.resource_group)} · Kubernetes ${esc(row.version || "?")} · ${esc(row.power || "?")}`,
      body: `<div>${row.problems.map(esc).join("<br>")}</div>`,
      actions: [browseButtonHtml(), watchButton({ id: row.id, name: row.name, kind: "resource" })] })))
      : r.clusters ? '<p class="ok">✓ Every pod ready and no problem from Azure with the node machines' + (sweep.detectors ? ", and no detector findings" : "") + "</p>" : ""}
    ${controls}`;
}

// checks.py words a pod-phase problem "2 failed in <namespace>[, …]"; those rows link to the Workloads tab.
const AKS_POD_PROBLEM = /^\d+ (failed|pending|unknown) in [^\s,]+(,.*)?$/;

// The same check as Triage's AKS card, for the one cluster whose page is open.
function aksOneHtml(clusterId) {
  const run = (state.aksOne || {})[clusterId.toLowerCase()];
  const controls = `<button type="button" data-aks-one>${run && run.result ? "Check again" : "Check pods and detectors"}</button>
    <label class="inline"><input type="checkbox" data-aks-one-detectors ${run && run.detectors ? "checked" : ""}> include Azure's detectors (slower)</label>`;
  const head = '<h4>Azure\'s view of the cluster</h4><p class="muted">Its version, power and provisioning state and Azure\'s pod counts, and optionally Azure\'s "Diagnose and solve problems" findings: the same check as Triage\'s AKS card. The Kubernetes API\'s view is in The cluster now, above.</p>';
  if (!run) return head + controls;
  if (run.running) return head + loading(`${run.running}…`);
  if (run.error) return head + noticeHtml(run.error) + controls;
  const row = run.result.rows[0];
  if (!row) return head + '<p class="muted">The cluster wasn\'t found in its resource group.</p>' + controls;
  return `${head}<p>${pill(row.status)} Kubernetes ${esc(row.version || "?")} · ${esc(row.power || "?")} · provisioning ${esc(row.provisioning || "?")}</p>
    ${row.problems.length ? `<ul class="aks-one-problems">${row.problems.map((p) => `<li class="static">${esc(p)}${AKS_POD_PROBLEM.test(p)
      ? ` <button type="button" class="link" data-aks-workloads="${esc(clusterId)}">see its pods in Workloads</button>` : ""}</li>`).join("")}</ul>`
      : `<p class="ok">✓ No pending or failed pods${run.detectors ? " and no detector findings" : ""}</p>`}${controls}`;
}

async function runAksOne(clusterId, detectors) {
  const key = clusterId.toLowerCase();
  state.aksOne = state.aksOne || {};
  state.aksOne[key] = { running: "Starting", detectors };
  const paint = () => { const box = $("aks-one"); if (box && box.dataset.cluster.toLowerCase() === key) box.innerHTML = aksOneHtml(clusterId); };
  paint();
  try {
    const { job_id } = await api("api/checks", { method: "POST", body: { check: "aks", id: clusterId, detectors } });
    const job = await pollJob(job_id, { onRunning: (j) => { state.aksOne[key].running = j.phase; paint(); } });
    if (!job || job.status === "cancelled") return;
    state.aksOne[key] = { result: job.result, detectors };
    paint();
  } catch (error) {
    state.aksOne[key] = { error: error.message, detectors };
    paint();
  }
}

document.addEventListener("click", (event) => {
  const workloads = event.target.closest("[data-aks-workloads]");
  if (workloads) { showDetail(workloads.dataset.aksWorkloads, "workloads", { push: true }); return; }
  const button = event.target.closest("[data-aks-one]");
  if (!button) return;
  const box = button.closest("#aks-one");
  runAksOne(box.dataset.cluster, !!box.querySelector("[data-aks-one-detectors]")?.checked);
});

function renderAksSweep() {
  const box = $("aks-sweep");
  if (box) box.innerHTML = aksSweepHtml();
  paintAksCard();
  renderTriageSummary();
}

// The line above the cards. Pods are read only by "Check pods and detectors", so until then it says they weren't.
function renderTriageSummary() {
  const data = state.triageData;
  if (!data || !$("triage-summary")) return;
  const problems = data.cards.flatMap((c) => c.items.filter((i) => ["critical", "warning"].includes(i.status)));
  const critical = problems.filter((i) => i.status === "critical").length;
  const clusters = (data.cards.find((c) => c.key === "aks") || {}).clusters || 0, done = lastAksSweep();
  const found = done ? done.result.rows.filter((r) => r.status === "critical" || r.status === "warning").length : 0;
  const at = done && aksSweepStale(done) ? ` at ${clock(done.at)}` : "";
  const pods = !clusters ? ""
    : !done ? ` Pods in ${clusters} AKS cluster(s) aren't checked yet: Check pods and detectors on the AKS clusters card.`
    : found ? ` The pod check${at} found problems in ${found} of ${clusters} cluster(s) (AKS clusters card).`
    : at ? ` The pod check${at} found no problem in ${clusters} cluster(s); pods may have changed since: Check again on the AKS clusters card.`
    : ` The pod check found no problem in ${clusters} cluster(s).`;
  $("triage-summary").textContent = (problems.length
    ? `${problems.length} problem(s) need attention${critical ? `, ${critical} critical` : ""}, in ${data.cards.filter((c) => c.status).length} of ${data.cards.length} areas below. More cards (App Insights, AI model retirements, ServiceNow, monitoring tools) may add to it as they load.`
    : `No problems in ${data.subscriptions} subscription(s) across ${data.cards.length} areas${clusters && (!done || at) ? " that were read" : ""}; cards still loading may add some.`) + pods;
}

async function runAksSweep() {
  const scope = currentScope();
  const token = state.aksSweepToken;
  const detectors = !!($("aks-sweep-detectors") && $("aks-sweep-detectors").checked);
  state.aksSweep = { running: "Starting", detectors, last: lastAksSweep() };
  renderAksSweep();
  try {
    const body = { check: "aks", subscriptions: scope.subscriptions, detectors };
    if (scope.groups) { body.groups = scope.groups; body.filtered = true; }
    const { job_id } = await api("api/checks", { method: "POST", body });
    const job = await pollJob(job_id, {
      isCurrent: () => token === state.aksSweepToken, failed: "The sweep failed.",
      onRunning: (j) => {
        state.aksSweep.running = j.phase;
        const phase = $("aks-sweep-phase");
        if (phase) phase.textContent = `${j.phase}…`; else renderAksSweep();
      } });
    if (!job || job.status === "cancelled") return;
    state.aksSweep = { result: job.result, detectors, at: Date.now() };
    renderAksSweep();
  } catch (error) {
    if (token === state.aksSweepToken) { state.aksSweep = { error: error.message, detectors, last: lastAksSweep() }; renderAksSweep(); }
  }
}

$("triage-cards").addEventListener("click", (event) => {
  if (event.target.id === "aks-sweep-run") { runAksSweep(); return; }
  const item = event.target.closest("li[data-open]");
  if (item && !event.target.closest("details")) openResource(JSON.parse(item.dataset.open));
});
$("triage-refresh").addEventListener("click", () => freshly(() => loadTriage({ inPlace: true })));


// Triage's bar: a chip per card in page order, its colour and count, kept in step as cards load or change.
const cardKey = (card) => card.dataset.card || card.id;
function triageChips() {
  const cards = [...$("triage-cards").children].filter((c) => c.classList.contains("card") && cardKey(c));
  $("triage-chips").innerHTML = cardChipsHtml(cards.map((c) => {
    const tone = ["critical", "warning", "unknown"].find((t) => c.classList.contains(t))
      || (c.classList.contains("clear") || c.classList.contains("healthy") ? "healthy" : "info");
    return { key: cardKey(c), title: sectionTitle(c.querySelector("h3")), tone, pressed: state.triageSpot === cardKey(c),
      count: (c.querySelector("h3 .count") || {}).textContent || "", word: STATUS_WORD[tone] || "for information" };
  }));
}
let triageChipsDue = false;
new MutationObserver(() => {
  if (triageChipsDue) return;
  triageChipsDue = true;
  requestAnimationFrame(() => { triageChipsDue = false; triageChips(); });
}).observe($("triage-cards"), { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
$("triage-chips").addEventListener("click", (event) => {
  const chip = event.target.closest("[data-card-jump]");
  if (!chip) return;
  state.triageSpot = chip.dataset.cardJump;
  spotlightCard([...$("triage-cards").children].find((c) => cardKey(c) === state.triageSpot), $("triage-chips"), state.triageSpot);
});

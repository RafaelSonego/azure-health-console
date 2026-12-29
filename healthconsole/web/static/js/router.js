"use strict";

// ------------------------------------------------------------------ pages and their addresses
// Every page has an address: #/triage, #/resource?id=…&tab=nodes&pool=…, #/group?rg=sub/name&open=…&tab=… (a group's
// check), #/resource-group?rg=sub/name and #/subscription?id=… (their pages in Browse).
// Back, Forward, "← Back to …", a reload and a bookmark all open a page through openRoute.
const SUB_KEYS = ["pool", "node", "list", "wl", "wlv"];  // a tab's own pages (Nodes › pool › node, a workload)
let navRestoring = false;
// A view's sub-tabs in its address (#/security?part=audit): the state key that holds it and the names it takes.
const VIEW_PARTS = { security: ["secSub", () => SEC_SUBS], cost: ["costSub", () => COST_SUBS], access: ["accessSub", () => ["mine", "someone", "needs"]],
  triage: ["triagePart", () => ({ includes: (key) => /^[\w-]{1,60}$/.test(key || "") })] };  // "all" or a card's key: cards depend on the connections
const sameTarget = (a, b) => !!a && !!b && a.kind === b.kind && (a.kind === "group" ? sameId(a.group, b.group) : sameId(a.id, b.id));

function currentRoute() {
  const t = state.target;
  if (state.view === "browse" && state.groupSummary) return { view: "browse", page: "group", rg: state.groupSummary };
  if (state.view === "browse" && state.subSummary) return { view: "browse", page: "subscription", subscription: state.subSummary };
  if (state.view === "investigate") return { view: "investigate", ...(invRoute() ? { inv: invRoute() } : {}) };
  if (VIEW_PARTS[state.view] && state[VIEW_PARTS[state.view][0]]) return { view: state.view, part: state[VIEW_PARTS[state.view][0]] };
  if (state.view !== "browse" || !t) return { view: state.view || "triage" };
  const route = { view: "browse", ...(t.kind === "group" ? { rg: t.group } : { id: t.id }) };
  if (t.kind !== "group" && t.depth > 0) route.depth = t.depth;
  if (state.detailNode) {
    if (t.kind === "group" || !sameId(state.detailNode, t.id)) route.open = state.detailNode;
    route.tab = state.detailTab || "overview";
    route.sub = { ...(state.subPage || {}) };
  }
  return route;
}

function routeHash(route) {
  if (route.page === "group") return `#/resource-group?rg=${encodeURIComponent(route.rg).replace(/%2F/gi, "/")}`;
  if (route.page === "subscription") return `#/subscription?id=${encodeURIComponent(route.subscription)}`;
  if (route.inv) {
    const p = new URLSearchParams({ app: route.inv.app });
    for (const key of ["op", "req", "pod"]) if (route.inv[key]) p.set(key, JSON.stringify(route.inv[key]));
    if (route.inv.all) p.set("all", "1");
    return `#/investigate?${String(p).replace(/%2F/gi, "/")}`;
  }
  if (route.part) return `#/${route.view}?part=${encodeURIComponent(route.part)}`;
  if (route.view !== "browse" || !(route.id || route.rg)) return `#/${route.view}`;
  const p = new URLSearchParams();
  if (route.id) p.set("id", route.id); else p.set("rg", route.rg);
  if (route.depth) p.set("depth", String(route.depth));
  if (route.open) p.set("open", route.open);
  if (route.tab && route.tab !== "overview") p.set("tab", route.tab);
  for (const key of SUB_KEYS) if ((route.sub || {})[key]) p.set(key, route.sub[key]);
  return `#/${route.id ? "resource" : "group"}?${String(p).replace(/%2F/gi, "/").replace(/%7C/gi, "|")}`;  // IDs stay readable
}

// An address typed, bookmarked or reloaded: only shapes the page can open; anything else is no route (Triage).
function parseRoute(hash) {
  const m = /^#\/([a-z][a-z0-9-]*)(?:\?(.*))?$/.exec(hash || "");
  if (!m) return null;
  const [, name, query] = m, p = new URLSearchParams(query || "");
  if (name === "resource-group") return /^[^/]+\/[^/]+$/.test(p.get("rg") || "") ? { view: "browse", page: "group", rg: p.get("rg") } : null;
  if (name === "subscription") return /^[0-9a-f-]{36}$/i.test(p.get("id") || "") ? { view: "browse", page: "subscription", subscription: p.get("id") } : null;
  if (name === "investigate" && p.get("app")) return parseInvRoute(p);
  if (VIEW_PARTS[name] && VIEW_PARTS[name][1]().includes(p.get("part"))) return { view: name, part: p.get("part") };
  if (name !== "resource" && name !== "group") return { view: name };
  const route = { view: "browse", tab: p.get("tab") || "overview", sub: {} };
  if (name === "resource") {
    if (!/^\/subscriptions\/[^/]+\//i.test(p.get("id") || "")) return null;
    route.id = p.get("id");
    const depth = Number(p.get("depth") || 0);
    if (depth >= 1 && depth <= 4) route.depth = Math.floor(depth);
  } else {
    if (!/^[^/]+\/[^/]+$/.test(p.get("rg") || "")) return null;
    route.rg = p.get("rg");
  }
  if (/^\/subscriptions\//i.test(p.get("open") || "")) route.open = p.get("open");
  for (const key of SUB_KEYS) if (p.get(key)) route.sub[key] = p.get(key);
  return route;
}

// Investigate's steps: the app, then each step's pick (an operation, a request, a pod), as small JSON objects.
function parseInvRoute(p) {
  if (!/^\/subscriptions\/[^/]+\//i.test(p.get("app"))) return null;
  const obj = (key) => { try { const v = JSON.parse(p.get(key)); return v && typeof v === "object" && !Array.isArray(v) ? v : null; } catch { return null; } };
  const inv = { app: p.get("app") };
  for (const key of ["op", "req", "pod"]) if (obj(key)) inv[key] = obj(key);
  if (p.get("all") === "1") inv.all = true;
  return { view: "investigate", inv };
}

// What a page is called in "← Back to …": its view, or its resource, tab and the tab's own page.
function pageTitle() {
  if (state.view !== "browse") {
    const button = document.querySelector(`[data-view="${CSS.escape(state.view || "")}"]`);
    return { view: (button && (button.dataset.short || button.textContent.trim())) || state.view };
  }
  if (state.groupSummary) return { resource: state.groupSummary.split("/").slice(1).join("/"), tab: "", sub: "" };
  if (state.subSummary) return { resource: subName(state.subSummary), tab: "", sub: "" };
  const node = state.exploreNode && state.detailNode && sameId(state.exploreNode.id, state.detailNode) ? state.exploreNode : null;
  const tab = node && (allTabs().find(([key]) => key === state.detailTab) || [])[1];
  return { resource: node ? node.name : (state.target || {}).name || "Browse", tab: tab || "", sub: state.subTitle || "" };
}

function backText(from, here = pageTitle()) {
  if (!from) return "the page before";
  if (from.view) return from.view;
  if (from.resource !== here.resource) return from.resource;
  if (from.tab !== here.tab || !from.sub) return from.tab || from.resource;
  return from.sub;
}

function navRecord(push) {
  if (navRestoring) return;
  recordPage(push);
  refreshBackLink();
}

function recordPage(push) {
  const route = currentRoute(), hash = routeHash(route), current = history.state, place = placeOf(route);
  const entry = { route, hash, place, title: pageTitle(), back: current && current.back || null, away: current && current.away || null };
  if (current && current.hash === hash) {  // same page: only its title may have arrived since
    history.replaceState({ ...current, title: entry.title }, "", addressWith(hash));
    return;
  }
  if (push && current && current.hash) {
    const away = current.place === place ? current.away && { ...current.away, steps: current.away.steps + 1 }
      : { hash: current.hash, title: current.title, steps: 1 };
    history.pushState({ ...entry, back: { hash: current.hash, title: current.title }, away }, "", addressWith(hash));
  } else history.replaceState(entry, "", addressWith(hash));
}
// One place: a resource (any tab or page inside it), a group's check, a group or subscription page, or a view.
// The header's Back leaves the place, so it names the page before it, never another tab.
const placeOf = (route) => route.view !== "browse" ? route.view
  : `browse|${route.page || ""}|${String(route.id || route.rg || route.subscription || "").toLowerCase()}`;

const addressWith = (hash) => {
  const url = new URL(location.href);
  url.hash = hash;
  return url.toString();
};

// The resource header's "← Back to …", kept in step when a tab's own page opens or Back restores one.
function refreshBackLink() {
  const slot = document.getElementById("nav-back");
  if (slot) slot.innerHTML = backLinkHtml();
}
const backLinkHtml = () => {
  const away = (history.state || {}).away;
  return away ? `<button type="button" class="link" data-nav-back title="Back to the page you came from">← Back to ${esc(backText(away.title))}</button> · ` : "";
};

document.addEventListener("click", (event) => {
  if (!event.target.closest("[data-nav-back]")) return;
  event.preventDefault();
  history.go(-(((history.state || {}).away || {}).steps || 1));
});

// A tab's own page on the resource open now (Nodes › a pool): its tab drawn again with `sub`, as a new page.
function openSub(tab, sub = {}) {
  if (!state.exploreNode) return;
  const from = lastControl && lastControl.isConnected && lastControl.closest("#tab-body") && Object.values(lastControl.dataset).find(Boolean);
  if (from && history.state && history.state.hash) history.replaceState({ ...history.state, leftTo: from, leftAt: leftAt(from) }, "");  // Back outlines it
  state.subLanding = true;
  showDetail(state.exploreNode.id, tab, { push: true, sub });
}
let lastControl = null;  // the control a page was opened by, for Back
document.addEventListener("click", (event) => { lastControl = event.target.closest ? event.target.closest("button, a") : null; }, true);
// Once that page is drawn. Opened from another view (Triage, Cost…): its top, on the tab the link named, nothing
// outlined. Back to a resource: the link you left it by, outlined.
function landOnTab(node, body) {
  const land = state.tabLanding;
  if (!land || !land.id || !sameId(land.id, node.id)) return;
  state.tabLanding = null;
  if (!land.left) { scrollerOf(body).scrollTop = 0; return; }
  const look = (n) => setTimeout(() => {
    if (!body.isConnected) return;
    const el = linkTo(body, land.left, land.at);
    if (!el) { if (n > 1) look(n - 1); return; }
    for (let n = el.parentElement; n && n !== body; n = n.parentElement) openForJump(n);  // it can be in a list closed again
    const target = el.closest("tr") || el;
    scrollUnderPinned(target);
    spotlight(target);
    holdUnderPinned(target, body);
  }, n === 25 ? 0 : 200);  // the link can sit in a card that reads after the tab is drawn
  look(25);
}
// Cards still reading above `el` push it down as they fill: keep it under the pinned header until the person
// scrolls, clicks or types, or 8 s pass.
function holdUnderPinned(el, body, ms = 8000) {
  if (typeof ResizeObserver === "undefined") return;
  const stops = ["wheel", "touchstart", "keydown", "pointerdown"];
  const watch = new ResizeObserver(() => { if (el.isConnected && body.isConnected) scrollUnderPinned(el, 8, "auto"); else stop(); });
  let done = false;
  const stop = () => { done = true; watch.disconnect(); clearTimeout(timer); stops.forEach((e) => removeEventListener(e, stop, true)); };
  stops.forEach((e) => addEventListener(e, stop, true));
  setTimeout(() => { if (!done && el.isConnected) watch.observe(body); }, 600);  // after the smooth scroll; observing aims once
  const timer = setTimeout(stop, ms);
}
// The controls on a page that open `id` (their data-* names it exactly, or as a JSON field); `linkTo` takes the
// `at`-th, the one that was clicked when several rows open the same thing (`leftAt`).
function linksTo(root, id) {
  const want = String(id).toLowerCase();
  return [...root.querySelectorAll("button, a, [data-open]")].filter((el) => Object.values(el.dataset)
    .some((v) => { const s = String(v).toLowerCase(); return s === want || s.includes(`"${want}"`); }));
}
function linkTo(root, id, at = 0) {
  const all = linksTo(root, id);
  return all[at] || all[0] || null;
}
// Which of the page's links to `left` the last click was on (see linksTo).
function leftAt(left) {
  const root = lastControl && lastControl.isConnected && (lastControl.closest("#tab-body, section.view") || document.body);
  const at = root ? linksTo(root, left).findIndex((el) => el === lastControl || el.contains(lastControl) || lastControl.contains(el)) : -1;
  return Math.max(at, 0);
}
// The page left by its link to `left`: Back outlines that link (landInView, landOnTab).
function leaveBy(left) {
  if (history.state && history.state.hash) history.replaceState({ ...history.state, leftTo: left, leftAt: leftAt(left) }, "");
}
function landOnSub(body) {
  if (!state.subLanding) return;
  state.subLanding = false;
  const trail = body.querySelector(".trail");
  if (!trail) return;
  setTimeout(() => {  // after the page's cards are built
    scrollUnderPinned(trail);
    spotlight(body.querySelector(".section"));
  }, 0);
}
document.addEventListener("click", (event) => {
  const link = event.target.closest("button[data-sub]");  // not Workloads' panels, whose data-sub names the panel
  if (!link) return;
  event.preventDefault();
  const { tab, sub } = JSON.parse(link.dataset.sub);
  openSub(tab || state.detailTab, sub || {});
});
// A tab's own page names itself once drawn (a pool, a node), for the trail and "← Back to …".
function setSubTitle(text) {
  state.subTitle = text || "";
  navRecord(false);
}
const subLinkHtml = (label, tab, sub, { cls = "link", title = "" } = {}) => `<button type="button" class="${cls}"
  data-sub="${esc(JSON.stringify({ tab, sub }))}"${title ? ` title="${esc(title)}"` : ""}>${esc(label)}</button>`;

// A link to a resource or group, from any page: its check from the last few minutes when there is one, else a new
// check. Back returns to the page it was opened from, with this link outlined.
function openResource(target, detail = {}) {
  target = targetOf(target);
  const id = target.kind === "group" ? target.group : target.id;
  leaveBy(id);
  if (target.kind !== "group" || detail.tab) state.pendingDetail = { node: detail.node || id, tab: detail.tab || "overview", sub: detail.sub || {} };
  if (state.view !== "browse" && target.kind !== "group") state.tabLanding = { id };  // from another view: its top
  if (!showKeptCheck(target)) startSnapshot(target);
}

function openRoute(route) {
  if (route.page === "group") { openGroup(route.rg, { page: true }); return; }
  if (route.page === "subscription") { showSubscriptionSummary(route.subscription); return; }
  if (route.inv) { showView("investigate"); restoreInvestigate(route.inv); return; }
  if (route.view === "browse") hideGroupSummary();  // a resource, a group's check or the bare list: no page over it
  if (route.part && VIEW_PARTS[route.view]) state[VIEW_PARTS[route.view][0]] = route.part;
  if (route.view !== "browse" || !(route.id || route.rg)) {
    showView(route.view);
    if (route.view === "triage") showTriagePart(route.part || "");
    if (route.part && route.view === "access") showAccessSub(route.part);  // Access doesn't redraw its sub-tab on open
    return;
  }
  const target = route.id ? { kind: "resource", id: route.id, name: route.id.split("/").pop(), depth: route.depth || 0 }
    : { kind: "group", group: route.rg, name: route.rg.split("/").slice(1).join("/") };
  const detail = { node: route.open || route.id || "", tab: route.tab || "overview", sub: route.sub || {} };
  const here = state.snapshot && sameTarget(state.target, target) && (state.target.depth || 0) === (target.depth || 0);
  if (here) {
    if (state.view !== "browse") showView("browse");
    const node = state.snapshot.nodes.find((n) => sameId(n.id, detail.node));
    const inPlace = node && sameId(state.detailNode, node.id) && state.detailTab === detail.tab
      && detail.tab === "workloads" && workloadSubInPlace(detail.sub);  // keeps the list's place
    if (node && !inPlace) showDetail(node.id, detail.tab, { sub: detail.sub });
    return;
  }
  state.pendingDetail = detail;
  if (!showKeptCheck(target)) startSnapshot(target, { depth: target.depth || 0 });
}

window.addEventListener("popstate", (event) => {
  const entry = event.state;
  if (!entry || !entry.route) return;
  if (state.busy) {  // a check is still running: stay on it (Cancel is the way out), its page back on top
    const route = currentRoute(), hash = routeHash(route);
    history.pushState({ route, hash, title: pageTitle(), back: { hash: entry.hash, title: entry.title } }, "", addressWith(hash));
    lockHint();
    return;
  }
  const id = entry.route.open || entry.route.id || entry.route.rg;
  state.tabLanding = entry.leftTo && id ? { id, left: entry.leftTo, at: entry.leftAt || 0 } : null;
  restoreRoute(entry.route);
  if (entry.leftTo && !id) landInView(entry.route.view, entry.leftTo, entry.leftAt || 0);
});

// Back to a view (Triage, Cost…): the row or item you left it by, in view and outlined. A view that reloads on
// return (Summary when due) draws it a moment later, so it's looked for a few times.
function landInView(view, left, at = 0, tries = 25) {
  const root = $(`view-${view === "exposure" || view === "vulnerabilities" ? "security" : view}`);
  const el = root && linkTo(root, left, at);
  const row = el && (el.closest("tr, li, .card") || el);
  if (!row || !row.offsetParent) { if (tries > 1) setTimeout(() => landInView(view, left, at, tries - 1), 200); return; }
  row.scrollIntoView({ block: "center" });
  if (row.matches("tr")) markCameFrom(row.closest("table"), row, { spot: true }); else spotlight(row);
}

// Back, Forward or a reload: the page opens without becoming a new step in the history.
function restoreRoute(route) {
  navRestoring = true;
  state.subLanding = false;  // Back keeps the page where it was
  try { openRoute(route); } finally { navRestoring = false; refreshBackLink(); }
}

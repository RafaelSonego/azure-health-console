"use strict";

// ------------------------------------------------------------------ Triage's dashboard
// A tile per check that needs attention; it opens the check's card under its row. Tiles are read off the cards, so both always agree.
// state.triagePart (the address's `part`): "" the tiles, "all" every card on one page, else the key of the card open.

const cardKey = (card) => card.dataset.card || card.id;
const triageCardEls = () => [...$("triage-cards").children].filter((c) => c.classList.contains("card"));
const cardTone = (c) => ["critical", "warning", "unknown"].find((t) => c.classList.contains(t))
  || (c.classList.contains("clear") || c.classList.contains("healthy") ? "healthy" : "info");

// A card that couldn't be read is grey and says why: never the green of a check that found nothing.
function unreadCard(holder, key, title, html) {
  holder.className = "card unknown";
  holder.dataset.card = key;
  holder.innerHTML = `<h3>${esc(title)}</h3>${html}`;
}

// What one card says: its rows by colour and the worst of them.
function readTriageCard(c) {
  const rows = [...c.querySelectorAll(".card-list > li")].map((li) => ({ li,
    tone: ["critical", "warning"].find((t) => li.querySelector(`.row-head .pill.${t}`)) || "" }));
  const worst = rows.find((r) => r.tone === "critical") || rows.find((r) => r.tone === "warning") || rows[0];
  const tidy = (text) => String(text ?? "").replace(/\s+/g, " ").trim(), text = (el) => tidy(el && el.textContent);
  const lines = (el) => (el ? tidy([...el.childNodes].map((n) => (n.nodeName === "BR" ? " · " : n.textContent)).join("")) : "");
  const count = text(c.querySelector("h3 .count")), of = (tone) => Number((c.dataset || {})[tone] ?? rows.filter((r) => r.tone === tone).length);
  return { key: cardKey(c), title: sectionTitle(c.querySelector("h3")), tone: cardTone(c), count, cut: (c.dataset || {}).critical !== undefined,
    critical: of("critical"), warning: of("warning"),
    name: worst ? text(worst.li.querySelector(".row-head strong")) : "",
    detail: worst ? lines([...worst.li.children].find((el) => el.tagName === "DIV" && !["row-head", "where", "row-actions"].some((k) => el.classList.contains(k)))) : "",
    unread: text(c.querySelector(".notice, .error")),
    fresh: text(c.querySelector("h3 .new-chip")), worse: !!c.querySelector("h3 .worse-chip") };
}

// What's still being read, in a line: the page's spinner and seconds counter (signin.js), counting from `start`.
const SPINNER = '<span class="spinner small" aria-hidden="true"></span>';
const waitHtml = (text, start) => `<span class="tri-wait muted">${SPINNER}${esc(text)}…${
  start ? ` <span class="elapsed" data-start="${esc(start)}"></span>` : ""}</span>`;

// The AKS tile also says whether pods were checked: Azure's answer about a cluster doesn't include them.
function aksTileNote() {
  const clusters = ((((state.triageData || {}).cards || []).find((c) => c.key === "aks")) || {}).clusters || 0;
  const done = lastAksSweep();
  if (!clusters) return null;
  if ((state.aksSweep || {}).running) return { text: "Checking pods", since: state.aksSweep.startedAt || "", busy: true };
  if ((state.aksSweep || {}).error) return { text: `The pod check failed: ${state.aksSweep.error}`, action: "Check pods again" };
  if (!done) return { text: `Pods in ${plural(clusters, "cluster")} aren't checked yet`, action: "Check pods now" };
  return aksSweepStale(done) ? { text: `Pods were checked at ${clock(done.at)}`, action: "Check pods again" } : null;
}

// Its number (none when it wasn't checked, "checking" while it is), colour, red and yellow apart, and what the last refresh changed.
function tileCountHtml(t, count, busy) {
  const word = t.tone !== "unknown" ? t.tone : busy ? "checking" : t.unread ? "not read" : "not checked";
  return `<span class="tri-count">${count ? `<span class="tri-n">${esc(count)}</span>` : ""}${pillHtml(t.tone, word)}${
    t.critical && t.warning ? `<span class="muted">${t.critical} critical, ${t.warning} warning</span>` : ""}${
    t.fresh ? `<span class="new-chip" title="Not listed at the previous refresh">${esc(t.fresh)}</span>` : ""}${
    t.worse ? '<span class="worse-chip">worse</span>' : ""}</span>`;
}

function tileNoteHtml(note, said) {  // `said`: the tile's own line has the text already
  if (!note || (said && !note.action)) return "";
  if (note.busy) return `<div class="tri-note">${waitHtml(note.text, note.since)}</div>`;
  return `<div class="tri-note">${said ? "" : `<span class="muted">${esc(note.text)}</span>`}${
    note.action ? `<button type="button" data-pods-check>${esc(note.action)}</button>` : ""}</div>`;
}

function triageTileHtml(t) {
  const note = t.key === "aks" ? aksTileNote() : null, unknown = t.tone === "unknown", busy = !!note && !!note.busy;
  const unchecked = busy ? "" : note ? note.text : t.unread && `Couldn't be read: ${t.unread}`;
  const why = t.detail || (unknown && unchecked) || "";
  const count = unknown ? "" : t.count, open = state.triagePart === t.key;
  const more = open ? "Hide details" : count > 1 && !t.cut ? `See all ${esc(count)} ›` : "See details ›";
  return `<div class="tri-tile ${esc(t.tone)}${open ? " open" : ""}" data-tile="${esc(t.key)}">
    <button type="button" class="tri-open" data-card-jump="${esc(t.key)}" aria-expanded="${open}">
      <span class="tri-title">${esc(t.title)}</span>
      ${tileCountHtml(t, count, busy)}
      ${t.name ? `<strong class="tri-name">${esc(t.name)}</strong>` : ""}${why ? `<span class="tri-why">${esc(why)}</span>` : ""}
      <span class="tri-more">${more}</span></button>
    ${tileNoteHtml(note, !!note && why === note.text)}</div>`;
}

// The line on top: how many checks need attention, then what the rest did. "Nothing wrong" only once all of them answered.
function triageHeadline(read, waiting) {
  const n = (tone) => read.filter((t) => t.tone === tone).length;
  const red = n("critical"), yellow = n("warning"), unknown = n("unknown");
  const open = [unknown ? `${unknown} not checked` : "", waiting ? `${waiting} still loading` : ""].filter(Boolean);
  const spin = waiting ? SPINNER : "";
  if (!read.length) return "";
  if (!red && !yellow) return open.length ? `<strong>Nothing wrong found so far</strong> <span class="muted">· ${esc(open.join(" · "))}</span>${spin}`
    : `<strong class="ok">✓ Nothing needs attention</strong> <span class="muted">· ${plural(read.length, "check")} answered</span>`;
  const rest = [n("healthy") ? `${n("healthy")} found nothing wrong` : "", ...open].filter(Boolean);
  return `<strong>${plural(red + yellow, "check needs", "checks need")} attention</strong> <span class="muted">· ${esc([red ? `${red} critical` : "",
    yellow ? `${yellow} warning` : "", ...rest].filter(Boolean).join(" · "))}</span>${spin}`;
}

function setHtml(el, html) {  // only when it changed: a card that loads doesn't take the focus or the hover away
  if (el.drawn === html) return;
  const at = el.contains(document.activeElement) && document.activeElement.dataset.cardJump;
  el.innerHTML = html;
  el.drawn = html;
  const same = at && [...el.querySelectorAll("[data-card-jump]")].find((b) => b.dataset.cardJump === at);
  if (same) same.focus({ preventScroll: true });
}
const triageChip = (t) => ({ key: t.key, title: t.title, tone: t.tone, count: ["healthy", "unknown"].includes(t.tone) ? "" : t.count,
  pressed: (state.triagePart === "all" ? state.triageSpot : state.triagePart) === t.key,
  word: STATUS_WORD[t.tone] || (t.tone === "unknown" ? "not checked" : "for information") });

// The cards on the page: those that answered, read, and those still loading.
function readTriageCards() {
  const cards = triageCardEls(), loads = (c) => !cardKey(c) || (c.id === "card-servicenow" && !!c.querySelector(".loading"));
  return { known: cards.filter((c) => !loads(c)).map(readTriageCard), waiting: cards.filter(loads).map((c) => ({ title: sectionTitle(c.querySelector("h3")), start: (c.querySelector(".loading .elapsed") || { dataset: {} }).dataset.start })) };
}

const checksIn = (known, ...tones) => tones.flatMap((tone) => known.filter((t) => t.tone === tone));  // in the order of `tones`
const triageTiles = (known) => checksIn(known, "critical", "warning", "unknown");

function triageTilesHtml(known, waiting) {
  const group = (label, html) => (html ? `<div class="tri-group"><span class="muted">${label}</span>${html}</div>` : "");
  const chips = (tone) => cardChipsHtml(checksIn(known, tone).map(triageChip));
  return `${triageTiles(known).map(triageTileHtml).join("")}${group("For information", chips("info"))}${group("Found nothing wrong", chips("healthy"))}${
    group("Still loading", waiting.map((w) => waitHtml(w.title, w.start)).join(""))}`;
}

// The page's mode, and which card is open; the guard keeps the observer below from seeing its own change.
function markTriagePart(part) {
  for (const [name, on] of [["tri-dash", !part], ["tri-one", part && part !== "all"], ["tri-all", part === "all"]]) $("view-triage").classList.toggle(name, !!on);
  for (const c of triageCardEls()) {
    const on = !!part && cardKey(c) === part;
    if (c.classList.contains("tri-on") !== on) c.classList.toggle("tri-on", on);
  }
}

function drawTriage() {
  const part = state.triagePart || "", all = part === "all", { known, waiting } = readTriageCards();
  const gone = part && !all && known.length && !waiting.length && !known.some((t) => t.key === part);
  markTriagePart(part);
  setHtml($("triage-summary"), triageHeadline(known, waiting.length));
  $("triage-all").classList.toggle("hidden", all || !known.length);
  setHtml($("triage-chips"), all && (known.length || waiting.length)
    ? `<button type="button" class="link" data-tri-dash>‹ Dashboard</button>${cardChipsHtml(known.map(triageChip))}` : "");
  setHtml($("triage-gone"), gone ? '<p class="notice">This check has nothing to show in the scope in use.</p>' : "");
  setHtml($("triage-tiles"), all ? "" : triageTilesHtml(known, waiting));
  const tiles = triageTiles(known);
  if (!all) placeTriageCard(tiles.findIndex((t) => t.key === part), tiles.length);
}

// Tiles and the open card share one grid: the card takes the row after its tile's (the last one, for a check without a tile).
function placeTriageCard(at, count) {
  [...$("triage-tiles").querySelectorAll(".tri-tile")].forEach((tile, i) => { tile.style.order = 2 * i; });
  for (const group of $("triage-tiles").querySelectorAll(".tri-group")) group.style.order = 2 * count;
  $("triage-cards").style.setProperty("--open-order", at < 0 ? 2 * count + 1 : 2 * at + 1);
}

let triageDue = false;
new MutationObserver(() => {
  if (triageDue) return;
  triageDue = true;
  requestAnimationFrame(() => { triageDue = false; drawTriage(); });
}).observe($("triage-cards"), { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });

// One check opens under its tile and the rest of the page stays: the address follows, but it's no step in the history.
// Every card on one page is a step, so Back returns to the tiles.
function showTriagePart(part, { push = false } = {}) {
  const before = state.triagePart || "", whole = (part === "all") !== (before === "all");
  const opener = () => [...$("triage-tiles").querySelectorAll("[data-card-jump]")].find((b) => b.dataset.cardJump === (part || before));
  const was = !whole && opener(), top = was ? was.getBoundingClientRect().top : 0;
  state.triagePart = part;
  state.triageSpot = null;
  drawTriage();
  if (push) navRecord(whole);
  if (whole) { scrollerOf($("triage-cards")).scrollTop = 0; return; }
  const now = opener(), card = part && triageCardEls().find((c) => cardKey(c) === part);  // a card still loading has no key
  if (!was || !now || before === part) return;
  scrollerOf(now).scrollBy({ top: now.getBoundingClientRect().top - top });  // closing one above doesn't move what was clicked
  if (!card) return;
  showUnderPinned(card, 8, now);
  spotlight(now.closest(".tri-tile") || now);  // the tile clicked flashes, then keeps its outline while open
}

$("view-triage").addEventListener("click", (event) => {
  if (event.target.closest("[data-pods-check]")) { runAksSweep(); return; }
  if (event.target.closest("[data-tri-dash]")) { showTriagePart("", { push: true }); return; }
  const jump = event.target.closest("[data-card-jump]");
  if (!jump) return;
  const key = jump.dataset.cardJump;
  if (state.triagePart !== "all") { showTriagePart(state.triagePart === key ? "" : key, { push: true }); return; }
  state.triageSpot = key;  // every card is on the page: go to it
  spotlightCard(triageCardEls().find((c) => cardKey(c) === key), $("triage-chips"), key);
});
$("triage-all").addEventListener("click", () => showTriagePart("all", { push: true }));

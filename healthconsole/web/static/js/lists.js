"use strict";

// ------------------------------------------------------------------ lists
// Any <table data-list="key">: a header click sorts it (up, down, then the list's own order; remembered per key in this
// browser), and a long one shows LIST_PAGE rows with "show more". A cell sorts by its own or a child's data-v, else its text.
// A row marked data-attached (a detail row) moves and hides with the row above it. A list over TABLE_BOX_ROWS rows
// scrolls in its own box, so its header stays in view. `filterNs` keeps the rows whose Namespace column is that one.
const LIST_PAGE = 100;
const TABLE_BOX_ROWS = 15;
const NUMBER_CELL = /^(-?[\d,]*\.?\d+)\s*(%|ms|s|m|GiB|MiB|cores)?(\s+(\(|of\b|\/|·).*)?$/i;

function listSorts() {
  return stored.json("ahc.listSort", {});
}

function saveListSort(key, sort) {
  const sorts = listSorts();
  if (sort) sorts[key] = sort; else delete sorts[key];
  stored.set("ahc.listSort", sorts);
}

function cellValue(cell) {
  if (!cell) return null;
  const text = String(cell.dataset.v ?? cell.querySelector("[data-v]")?.dataset.v ?? cell.textContent).trim();
  if (text === "" || text === "–") return null;
  const number = text.match(NUMBER_CELL);
  return number ? Number(number[1].replace(/,/g, "")) : text;
}

function compareValues(x, y) {
  if (typeof x === "number" && typeof y === "number") return x - y;
  if (typeof x !== typeof y) return typeof x === "number" ? -1 : 1;
  return x.localeCompare(y, undefined, { numeric: true, sensitivity: "base" });
}

// Each list row with the detail rows attached to it.
function listGroups(table) {
  const groups = [];
  for (const row of table.tBodies[0].rows) {
    if ("attached" in row.dataset && groups.length) groups[groups.length - 1].push(row); else groups.push([row]);
  }
  return groups;
}

function sortList(table, sort) {
  const col = sort ? sort.col : -1;
  const keyed = listGroups(table).map((rows) => ({ rows, i: Number(rows[0].dataset.i), v: sort ? cellValue(rows[0].cells[col]) : null }));
  keyed.sort((a, b) => {
    if (!sort || (a.v === null && b.v === null)) return a.i - b.i;
    if (a.v === null || b.v === null) return a.v === null ? 1 : -1;  // empty cells last, either way
    return sort.dir * compareValues(a.v, b.v) || a.i - b.i;
  });
  table.tBodies[0].append(...keyed.flatMap((k) => k.rows));
  table.querySelectorAll("th[data-col]").forEach((th) => th.setAttribute("aria-sort",
    sort && Number(th.dataset.col) === col ? (sort.dir > 0 ? "ascending" : "descending") : "none"));
  table.listSort = sort;
}

// The column with that heading, -1 when the list has none.
function headedColumn(table, name) {
  const head = table.tHead && table.tHead.rows[0];
  return head ? [...head.cells].findIndex((th) => th.textContent.trim() === name) : -1;
}
const namespaceColumn = (table) => headedColumn(table, "Namespace");

function rowMatches(table, row, { kind: byKind = true } = {}) {
  const text = (table.dataset.filterText || "").toLowerCase(), ns = table.dataset.filterNs || "";
  if (text && !row.textContent.toLowerCase().includes(text)) return false;
  const col = ns ? namespaceColumn(table) : -1;
  if (col >= 0 && !(row.cells[col] && row.cells[col].textContent.trim() === ns)) return false;
  const kind = byKind ? table.dataset.filterKind || "" : "", kcol = kind ? headedColumn(table, "Kind") : -1;
  return kcol < 0 || (row.cells[kcol] && row.cells[kcol].textContent.trim() === kind);
}

const listBox = (table) => (table.parentElement && table.parentElement.classList.contains("table-box") ? table.parentElement : table);

const listStep = (table) => Number(table.dataset.step) || LIST_PAGE;  // rows each "show more" adds

function pageList(table) {
  const groups = listGroups(table);
  const filtered = !!(table.dataset.filterText || table.dataset.filterNs);
  const matching = groups.filter((rows) => rowMatches(table, rows[0]));
  const shown = new Set(matching.slice(0, Number(table.dataset.shown || LIST_PAGE)));
  for (const rows of groups) rows.forEach((row) => row.classList.toggle("paged-out", !shown.has(rows)));
  const box = listBox(table);
  let more = box.nextElementSibling && box.nextElementSibling.classList.contains("list-more") ? box.nextElementSibling : null;
  const rest = matching.length - shown.size;
  if (!rest && !filtered) { if (more) more.remove(); return; }
  if (!more) { more = document.createElement("div"); more.className = "list-more muted"; box.after(more); }
  more.innerHTML = rest ? `Showing ${shown.size.toLocaleString()} of ${matching.length.toLocaleString()}${filtered ? " matching" : ""} ·
    <button type="button" class="link" data-list-more>show ${Math.min(rest, listStep(table)).toLocaleString()} more</button> ·
    <button type="button" class="link" data-list-all>show all</button>`
    : `${matching.length.toLocaleString()} of ${groups.length.toLocaleString()} match`;
}

// A row with a red or amber marker gets that colour's left edge, so trouble shows while scrolling. When every row has
// the same marker (a list of failures), the edge would say nothing, so none get it.
const ATTENTION = [["critical", ".pill.critical, .worse, .txt-critical"], ["warning", ".pill.warning, .near, .txt-warning"]];
function markAttention(table) {
  const groups = listGroups(table);
  const tones = groups.map(([row]) => (ATTENTION.find(([, sel]) => row.querySelector(sel)) || [""])[0]);
  if (tones.every((t) => t === tones[0])) return;
  groups.forEach(([row], i) => { if (tones[i]) row.classList.add(`attn-${tones[i]}`); });
}

function initList(table) {
  if (table.dataset.ready || !table.tBodies[0]) return;
  table.dataset.ready = "1";
  [...table.tBodies[0].rows].forEach((row, i) => { row.dataset.i = i; });
  const head = table.tHead && table.tHead.rows[0];
  if (head) [...head.cells].forEach((th, i) => {
    if (!th.textContent.trim() || "nosort" in th.dataset) return;
    th.dataset.col = i;
    th.innerHTML = `<button type="button" class="sort">${th.innerHTML}</button>`;
  });
  markAttention(table);
  const saved = listSorts()[table.dataset.list];
  if (saved && head && head.cells[saved.col] && "col" in head.cells[saved.col].dataset) sortList(table, saved);
  const count = listGroups(table).length;
  if (count > TABLE_BOX_ROWS && head && !table.closest(".table-box, .graph")) {
    const box = document.createElement("div");
    box.className = "table-box";
    table.before(box);
    box.append(table);
    const names = [...head.cells].map((th) => th.textContent.trim());
    for (const row of table.tBodies[0].rows) [...row.cells].forEach((td, i) => { if (names[i] && !td.title) td.title = names[i]; });
  }
  if ((count > LIST_PAGE || ("filter" in table.dataset && count > TABLE_BOX_ROWS)) && !("nofilter" in table.dataset)) {
    const tools = document.createElement("div");
    tools.className = "list-tools";
    tools.innerHTML = `<input type="search" data-list-filter placeholder="Filter these ${count.toLocaleString()} rows" aria-label="Filter this list">`;
    listBox(table).before(tools);
  }
  pageList(table);
}

const listOf = (control) => {
  const near = control.closest(".list-more, .list-tools");
  const next = near && (near.classList.contains("list-more") ? near.previousElementSibling : near.nextElementSibling);
  return next ? (next.classList.contains("table-box") ? next.querySelector("table[data-list]") : next) : control.closest("table[data-list]");
};

new MutationObserver((records) => {
  for (const record of records) for (const node of record.addedNodes) {
    if (node.nodeType !== 1) continue;
    if (node.matches("table[data-list]")) initList(node);
    node.querySelectorAll("table[data-list]").forEach(initList);
  }
}).observe(document.body, { childList: true, subtree: true });

document.addEventListener("click", (event) => {
  const th = event.target.closest("table[data-list] th[data-col]");
  if (th) {
    const table = listOf(th), col = Number(th.dataset.col), current = table.listSort;
    const sort = current && current.col === col ? (current.dir > 0 ? { col, dir: -1 } : null) : { col, dir: 1 };
    saveListSort(table.dataset.list, sort);
    sortList(table, sort);
    pageList(table);
    return;
  }
  const more = event.target.closest("[data-list-more], [data-list-all]");
  if (more) {
    const table = listOf(more);
    table.dataset.shown = "listAll" in more.dataset ? Infinity : Number(table.dataset.shown || LIST_PAGE) + listStep(table);
    pageList(table);
  }
});

document.addEventListener("input", (event) => {
  if (!("listFilter" in event.target.dataset)) return;
  const table = listOf(event.target);
  table.dataset.filterText = event.target.value.trim();
  table.dataset.shown = LIST_PAGE;
  pageList(table);
});


// ------------------------------------------------------------------ drilling in (Investigate, What's wrong now)
// Where you are as a trail of steps, `[{label, attr}]` (attr: the button's data-* that goes back there); the last is
// the current step. A row you've opened gets FOLLOWED_HTML and, while you're on it, the came-from tint.
function trailHtml(crumbs) {
  return crumbs.map(({ label, attr = "" }, i) => `${i ? '<span class="sep" aria-hidden="true">›</span>' : ""}<button type="button"
    ${attr} title="${esc(label)}" ${i === crumbs.length - 1 ? 'aria-current="step"' : ""}>${esc(label)}</button>`).join("");
}
const FOLLOWED_HTML = '<span class="seen-mark">✓ followed</span>';
function markCameFrom(root, row, { spot = false } = {}) {
  root.querySelectorAll("tr.came-from").forEach((r) => r.classList.remove("came-from"));
  if (row) row.classList.add("came-from");
  if (spot) spotlight(row);
}
// What a click led to, outlined for a moment so the eye finds it (Summary's cards, a list or row jumped to).
function spotlight(el, ms = 2400) {
  if (!el) return;
  el.classList.remove("spotlight");
  void el.offsetWidth;  // restarts the outline on a second click
  el.classList.add("spotlight");
  clearTimeout(el.spotTimer);
  el.spotTimer = setTimeout(() => el.classList.remove("spotlight"), ms);
}

// Card grids packed (class "packed"): each card spans as many CARD_ROW-px grid rows as it's tall, so a short card's neighbour below
// moves up under it, still placed left to right in order. Measured again whenever a card grows, shrinks or arrives.
const CARD_ROW = 4;
const CARD_GAP = 12;  // style.css .packed > * margin-bottom
const cardSpan = (height) => (height ? Math.ceil((height + CARD_GAP) / CARD_ROW) : 1);
function packCards(grid) {
  if (!grid || typeof ResizeObserver === "undefined") return;
  const sizes = new ResizeObserver((entries) => entries.forEach(({ target }) => {
    target.style.gridRowEnd = `span ${cardSpan(target.getBoundingClientRect().height)}`;
  }));
  const watch = () => [...grid.children].forEach((card) => sizes.observe(card));
  new MutationObserver(watch).observe(grid, { childList: true });
  watch();
}
document.querySelectorAll(".packed").forEach(packCards);

// A tool's page (ServiceNow, a monitoring tool): its own clicks first (`own` returns true when it took one), then
// "show the rest", a resource chip and a link to a view; Refresh reads again and the filters redraw.
function wireToolView({ body, refresh, filters, scopeOnly, remember, render, load, own = () => false }) {
  $(body).addEventListener("click", (event) => {
    if (own(event)) return;
    if (event.target.dataset && event.target.dataset.showAll !== undefined) {
      $(scopeOnly).checked = false;
      remember();
      render();
      return;
    }
    const chip = event.target.closest("[data-open]");
    if (chip) { openResource(JSON.parse(chip.dataset.open)); return; }
    if (event.target.dataset && event.target.dataset.goto) showView(event.target.dataset.goto);
  });
  $(refresh).addEventListener("click", () => load(true));
  for (const id of filters) $(id).addEventListener("input", debounce(render, 150));
}

// One chip per card, coloured by its status, with its count when it has one; a click shows the card. Summary's
// status line and Triage's bar.
function cardChipsHtml(chips) {
  return chips.map(({ key, title, tone, count, pressed, word }) => `<button type="button" class="status-chip ${esc(tone)}"
    data-card-jump="${esc(key)}" aria-pressed="${pressed ? "true" : "false"}" title="${esc(word)}: show its card">
    <span class="dot ${esc(tone)}" aria-hidden="true"></span>${esc(title)}${count ? ` <span class="chip-n">${esc(count)}</span>` : ""}</button>`).join("");
}

// A chip's card: scrolled to unless its heading is in view below the bar, outlined a moment, its chip marked.
function spotlightCard(card, bar, key) {
  if (!card) return;
  const top = card.getBoundingClientRect().top;
  if (top < Math.max(0, bar.getBoundingClientRect().bottom) || top > window.innerHeight * 0.6) card.scrollIntoView({ behavior: "smooth", block: "start" });
  spotlight(card);
  for (const chip of bar.querySelectorAll("[data-card-jump]")) chip.setAttribute("aria-pressed", String(chip.dataset.cardJump === key));
}

"use strict";

// ------------------------------------------------------------------ filter bars
// A `.filters` bar gets a heading, each control changed from its default is marked, and Clear filters puts them back.
const FILTER_CONTROLS = "select, input[type=search], input[type=text], input[type=checkbox]";
const PICK_MIN = 15;  // a dropdown with more choices than this gets a search box
const PICK_SHOWN = 300;

function filterDefault(control) {
  if ("default" in control.dataset) return control.dataset.default;
  if (control.type === "checkbox") return control.defaultChecked ? "1" : "0";
  if (control.tagName === "SELECT") return control.options.length ? control.options[0].value : "";
  return "";
}

const filterValue = (control) => control.type === "checkbox" ? (control.checked ? "1" : "0") : control.value.trim();

function filterShown(control, bar) {
  for (let node = control; node && node !== bar; node = node.parentElement) if (node.classList.contains("hidden")) return false;
  return true;
}

function filtersOn(bar) {
  return [...bar.querySelectorAll(FILTER_CONTROLS)].filter((c) => !("notFilter" in c.dataset) && filterShown(c, bar)
    && filterValue(c) !== filterDefault(c));
}

function syncFilterBar(bar) {
  if (!bar.querySelector(":scope > .filters-head")) {
    bar.insertAdjacentHTML("afterbegin", `<div class="filters-head"><span class="filters-title">Filter the list</span>
      ${"noClear" in bar.dataset ? "" : '<button type="button" class="link filters-clear hidden">Clear filters</button>'}</div>`);
  }
  const on = new Set(filtersOn(bar));
  bar.querySelectorAll(FILTER_CONTROLS).forEach((c) => {
    const mark = c.type === "checkbox" ? (c.closest("label") || c) : c;
    mark.classList.toggle("filter-on", on.has(c));
  });
  bar.querySelectorAll("select").forEach(syncPicker);
  bar.classList.toggle("filtered", on.size > 0);
  const clear = bar.querySelector(".filters-clear");
  if (!clear) return;
  clear.classList.toggle("hidden", !on.size);
  const text = on.size ? `Clear filters (${on.size})` : "Clear filters";
  if (clear.textContent !== text) clear.textContent = text;
}

function syncFilterBars() {
  document.querySelectorAll(".filters").forEach(syncFilterBar);
}

// A long dropdown: a button over the hidden <select>, which stays the one the page's own code reads and sets.
function syncPicker(select) {
  let button = select.nextElementSibling && select.nextElementSibling.classList.contains("pick-button") ? select.nextElementSibling : null;
  if (!button) {
    if (select.options.length <= PICK_MIN) return;
    select.classList.add("pick-native");
    select.insertAdjacentHTML("afterend", '<button type="button" class="pick-button" aria-haspopup="listbox" aria-expanded="false"></button>');
    button = select.nextElementSibling;
    button.setAttribute("aria-label", `${select.getAttribute("aria-label") || "Choose"}: type to find a choice`);
  }
  const label = (select.selectedOptions[0] || select.options[0] || {}).textContent || "";
  if (button.textContent !== label) { button.textContent = label; button.title = label; }
  button.disabled = select.disabled;
  button.classList.toggle("filter-on", select.classList.contains("filter-on"));
}

const picker = { box: null, select: null, button: null, active: 0 };

function openPicker(button, typed = "") {
  if (!picker.box) {
    document.body.insertAdjacentHTML("beforeend", `<div class="pick-panel hidden"><input type="search" autocomplete="off"
      placeholder="Type to find…" aria-label="Find a choice" aria-controls="pick-list"><div class="pick-list" id="pick-list" role="listbox"></div></div>`);
    picker.box = document.body.lastElementChild;
    const input = picker.box.querySelector("input");
    input.addEventListener("input", () => { picker.active = -1; renderPicker(); });
    input.addEventListener("keydown", pickerKey);
    picker.box.addEventListener("mousedown", (event) => { if (event.target !== input) event.preventDefault(); });  // focus stays in the box
    picker.box.addEventListener("click", (event) => { const item = event.target.closest("[data-pick]"); if (item) choosePick(Number(item.dataset.pick)); });
  }
  picker.button = button;
  picker.select = button.previousElementSibling;
  picker.active = -1;
  button.setAttribute("aria-expanded", "true");
  const at = button.getBoundingClientRect(), input = picker.box.querySelector("input");
  picker.box.style.left = `${Math.max(8, Math.min(at.left, innerWidth - 340))}px`;
  picker.box.style.top = `${at.bottom + 4}px`;
  picker.box.style.minWidth = `${Math.max(at.width, 280)}px`;
  picker.box.querySelector(".pick-list").style.maxHeight = `${Math.max(140, Math.min(360, innerHeight - at.bottom - 70))}px`;
  input.value = typed;
  picker.box.classList.remove("hidden");
  renderPicker();
  input.focus();
}

function closePicker(focusButton = false) {
  if (!picker.box || picker.box.classList.contains("hidden")) return;
  picker.box.classList.add("hidden");
  if (picker.button) {
    picker.button.setAttribute("aria-expanded", "false");
    if (focusButton && picker.button.isConnected) picker.button.focus();
  }
}

// The first choice ("all …") always stays on top; the rest match every word typed, anywhere in the name.
function pickerMatches() {
  const words = picker.box.querySelector("input").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const options = [...picker.select.options];
  return [options[0], ...options.slice(1).filter((o) => words.every((w) => o.textContent.toLowerCase().includes(w)))].filter(Boolean);
}

function renderPicker() {
  const matches = pickerMatches(), typed = picker.box.querySelector("input").value.trim();
  if (picker.active < 0) {
    const chosen = matches.findIndex((o) => o.selected);
    picker.active = typed ? Math.min(1, matches.length - 1) : Math.max(0, chosen);
  }
  picker.active = Math.max(0, Math.min(picker.active, matches.length - 1));
  const shown = matches.slice(0, PICK_SHOWN);
  picker.box.querySelector(".pick-list").innerHTML = shown.map((o, i) => `<div role="option" id="pick-${i}" data-pick="${o.index}"
      class="pick-item${o.selected ? " selected" : ""}${i === picker.active ? " active" : ""}" aria-selected="${o.selected}">${o.selected ? "✓ " : ""}${esc(o.textContent)}</div>`).join("")
    + (typed && matches.length === 1 ? `<div class="pick-empty">Nothing matches “${esc(typed)}”.</div>` : "")
    + (matches.length > PICK_SHOWN ? `<div class="pick-empty">${fmt(matches.length - PICK_SHOWN)} more: type to narrow the list.</div>` : "");
  picker.box.querySelector("input").setAttribute("aria-activedescendant", `pick-${picker.active}`);
  const list = picker.box.querySelector(".pick-list"), active = list.querySelector(".pick-item.active");
  if (active && active.offsetTop < list.scrollTop) list.scrollTop = active.offsetTop;  // the list scrolls, never the page
  else if (active && active.offsetTop + active.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = active.offsetTop + active.offsetHeight - list.clientHeight;
}

function choosePick(index) {
  const select = picker.select;
  closePicker(true);
  if (!select || !select.isConnected || select.selectedIndex === index) return;
  select.selectedIndex = index;
  select.dispatchEvent(new Event("input", { bubbles: true }));
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

function pickerKey(event) {
  const items = picker.box.querySelectorAll(".pick-item");
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    picker.active = Math.max(0, Math.min(items.length - 1, picker.active + (event.key === "ArrowDown" ? 1 : -1)));
    renderPicker();
  } else if (event.key === "Enter") {
    event.preventDefault();
    if (items[picker.active]) choosePick(Number(items[picker.active].dataset.pick));
  } else if (event.key === "Escape") {
    event.preventDefault();
    closePicker(true);
  } else if (event.key === "Tab") closePicker();
}

// An export holds what the filters show; its label says so, so a filtered file is never a surprise.
function exportLabel(label, filtered, shown, total, word) {
  if (!label) return;
  filtered = filtered || shown < total;
  label.textContent = filtered ? `Export the ${fmt(shown)} of ${fmt(total)} ${word} shown` : `Export all ${fmt(total)} ${word}`;
  label.title = filtered ? "The file holds only what the list shows. Clear filters to export everything." : "";
}

// One control at a time: a bar its own handler redraws is looked up again by its place among its parent's bars.
function clearFilters(bar) {
  const host = bar.parentElement, at = [...host.querySelectorAll(":scope > .filters")].indexOf(bar);
  for (let step = 0; step < 30; step += 1) {
    const now = host.querySelectorAll(":scope > .filters")[at];
    const control = now && filtersOn(now)[0];
    if (!control) break;
    const value = filterDefault(control);
    if (control.type === "checkbox") control.checked = value === "1"; else control.value = value;
    control.dispatchEvent(new Event("input", { bubbles: true }));
    control.dispatchEvent(new Event("change", { bubbles: true }));
  }
  syncFilterBars();
}

document.addEventListener("click", (event) => {
  const clear = event.target.closest(".filters-clear");
  if (clear) clearFilters(clear.closest(".filters"));
  const pick = event.target.closest(".pick-button");
  if (pick) { event.preventDefault(); if (picker.button === pick && !picker.box.classList.contains("hidden")) closePicker(); else openPicker(pick); }
});
document.addEventListener("keydown", (event) => {  // typing on a closed picker opens it with what was typed
  const pick = event.target.closest && event.target.closest(".pick-button");
  if (!pick) return;
  if (event.key === "ArrowDown") { event.preventDefault(); openPicker(pick); }
  else if (event.key.length === 1 && event.key !== " " && !event.metaKey && !event.ctrlKey && !event.altKey) { event.preventDefault(); openPicker(pick, event.key); }
});
document.addEventListener("mousedown", (event) => {
  if (picker.box && !picker.box.contains(event.target) && !event.target.closest(".pick-button")) closePicker();
});
addEventListener("resize", () => closePicker());
document.addEventListener("scroll", (event) => { if (picker.box && !picker.box.contains(event.target)) closePicker(); }, true);
for (const type of ["input", "change"]) {
  document.addEventListener(type, (event) => { const bar = event.target.closest?.(".filters"); if (bar) syncFilterBar(bar); });
}
// A redraw usually follows a filter set in code; its own marks change nothing more, so this settles after one pass.
new MutationObserver(syncFilterBars).observe(document.body, { childList: true, subtree: true });
syncFilterBars();

"use strict";
// Just enough of a browser for the page's real scripts to load and their functions to run in V8 (mini-racer).
// Elements accept any call; fetch answers from __answers; timers wait until a test runs them.

globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.structuredClone = (value) => JSON.parse(JSON.stringify(value));  // plain data is all the page clones
globalThis.__log = [];
globalThis.console = { log: (...a) => __log.push(a.join(" ")), warn: (...a) => __log.push(a.join(" ")),
  error: (...a) => __log.push(a.join(" ")), info() {}, debug() {} };

// ------------------------------------------------------------------ URL
// WHATWG basics: control characters and spaces trimmed, tabs and newlines dropped, scheme lower-cased, relative
// paths resolved against the base. Enough for safeHref and same-origin checks.
class URLSearchParams {
  constructor(init = "") {
    this._p = [];
    if (typeof init === "string") {
      for (const part of init.replace(/^\?/, "").split("&")) {
        if (!part) continue;
        const i = part.indexOf("=");
        const dec = (s) => decodeURIComponent(s.replace(/\+/g, " "));
        this._p.push(i < 0 ? [dec(part), ""] : [dec(part.slice(0, i)), dec(part.slice(i + 1))]);
      }
    } else if (init) {
      for (const [k, v] of (Array.isArray(init) ? init : Object.entries(init))) this._p.push([String(k), String(v)]);
    }
  }
  get(k) { const f = this._p.find((p) => p[0] === k); return f ? f[1] : null; }
  getAll(k) { return this._p.filter((p) => p[0] === k).map((p) => p[1]); }
  has(k) { return this._p.some((p) => p[0] === k); }
  set(k, v) { this.delete(k); this._p.push([String(k), String(v)]); }
  append(k, v) { this._p.push([String(k), String(v)]); }
  delete(k) { this._p = this._p.filter((p) => p[0] !== k); }
  forEach(fn) { for (const [k, v] of this._p) fn(v, k, this); }
  entries() { return this._p[Symbol.iterator](); }
  keys() { return this._p.map((p) => p[0])[Symbol.iterator](); }
  [Symbol.iterator]() { return this.entries(); }
  toString() {
    const enc = (s) => encodeURIComponent(s).replace(/%20/g, "+");
    return this._p.map(([k, v]) => `${enc(k)}=${enc(v)}`).join("&");
  }
}
globalThis.URLSearchParams = URLSearchParams;

class URL {
  constructor(input, base) {
    const text = String(input).replace(/^[\u0000- ]+|[\u0000- ]+$/g, "").replace(/[\t\n\r]/g, "");
    const scheme = /^([a-zA-Z][a-zA-Z0-9+.-]*):(.*)$/s.exec(text);
    if (scheme) {
      this.protocol = `${scheme[1].toLowerCase()}:`;
      const rest = scheme[2];
      const auth = /^\/\/([^/?#]*)([^?#]*)(\?[^#]*)?(#.*)?$/s.exec(rest);
      if (auth) { this.host = auth[1].toLowerCase(); this.pathname = auth[2] || "/"; this.search = auth[3] && auth[3] !== "?" ? auth[3] : ""; this.hash = auth[4] && auth[4] !== "#" ? auth[4] : ""; }
      else { this.host = ""; this.pathname = rest; this.search = ""; this.hash = ""; }
    } else {
      if (base === undefined) throw new TypeError(`Invalid URL: ${text}`);
      const b = new URL(base);
      this.protocol = b.protocol;
      const parts = /^(\/\/[^/?#]*)?([^?#]*)(\?[^#]*)?(#.*)?$/s.exec(text);
      if (parts[1]) { this.host = parts[1].slice(2).toLowerCase(); this.pathname = parts[2] || "/"; }
      else {
        this.host = b.host;
        const path = parts[2];
        this.pathname = path.startsWith("/") ? path : path ? b.pathname.replace(/[^/]*$/, "") + path : b.pathname;
      }
      this.search = parts[3] && parts[3] !== "?" ? parts[3] : (!parts[2] && !parts[1] ? b.search : "");
      this.hash = parts[4] && parts[4] !== "#" ? parts[4] : "";
    }
    this.hostname = this.host.replace(/:\d+$/, "");
    this.port = (/:(\d+)$/.exec(this.host) || [])[1] || "";
    this.searchParams = new URLSearchParams(this.search);
  }
  get origin() { return this.host ? `${this.protocol}//${this.host}` : "null"; }
  get href() {
    const q = this.searchParams.toString();
    return `${this.protocol}${this.host ? `//${this.host}` : ""}${this.pathname}${q ? `?${q}` : ""}${this.hash}`;
  }
  toString() { return this.href; }
  static createObjectURL() { return "blob:http://127.0.0.1:8765/fake"; }
  static revokeObjectURL() {}
}
globalThis.URL = URL;

// ------------------------------------------------------------------ storage, location, history
class Storage {
  constructor() { this._m = new Map(); }
  getItem(k) { return this._m.has(k) ? this._m.get(k) : null; }
  setItem(k, v) { this._m.set(k, String(v)); }
  removeItem(k) { this._m.delete(k); }
  clear() { this._m.clear(); }
  key(i) { return [...this._m.keys()][i] ?? null; }
  get length() { return this._m.size; }
}
globalThis.localStorage = new Storage();
globalThis.sessionStorage = new Storage();
globalThis.location = { href: "http://127.0.0.1:8765/", origin: "http://127.0.0.1:8765", protocol: "http:",
  host: "127.0.0.1:8765", hostname: "127.0.0.1", port: "8765", pathname: "/", search: "", hash: "",
  reload() {}, assign() {}, replace() {} };
// The session's pages: Back moves down the list and fires popstate, as a browser does.
globalThis.history = {
  entries: [{ state: null, url: location.href }], index: 0,
  get state() { return this.entries[this.index].state; },
  get length() { return this.entries.length; },
  pushState(state, _, url) { this.entries = this.entries.slice(0, this.index + 1); this.entries.push({ state, url }); this.index += 1; this._at(url); },
  replaceState(state, _, url) { this.entries[this.index] = { state, url: url ?? this.entries[this.index].url }; this._at(url); },
  _at(url) { if (url) { const u = new URL(url, location.href); location.href = u.href; location.search = u.search; location.hash = u.hash; } },
  go(step) {
    const to = this.index + step;
    if (to < 0 || to >= this.entries.length) return;
    this.index = to;
    this._at(this.entries[to].url);
    for (const fn of windowListeners.popstate || []) fn({ type: "popstate", state: this.entries[to].state });
  },
  back() { this.go(-1); }, forward() { this.go(1); },
};
globalThis.CSS = { escape: (s) => String(s).replace(/[^a-zA-Z0-9_-]/g, (c) => `\\${c}`) };
globalThis.navigator = { userAgent: "test", language: "en-CA", languages: ["en-CA"], clipboard: { writeText: async () => {} },
  platform: "MacIntel", onLine: true };
globalThis.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {} });
globalThis.getComputedStyle = () => new Proxy({}, { get: () => "" });

// ------------------------------------------------------------------ timers: kept until a test runs them
globalThis.__timers = [];
let timerId = 0;
globalThis.setTimeout = (fn, ms = 0, ...args) => { __timers.push({ id: ++timerId, fn, ms, args }); return timerId; };
globalThis.setInterval = (fn, ms = 0) => ++timerId;
globalThis.clearTimeout = (id) => { globalThis.__timers = __timers.filter((t) => t.id !== id); };
globalThis.clearInterval = () => {};
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
globalThis.cancelAnimationFrame = clearTimeout;
globalThis.queueMicrotask = (fn) => Promise.resolve().then(fn);
globalThis.__runTimers = () => { const due = __timers; globalThis.__timers = []; for (const t of due) t.fn(...t.args); };

// ------------------------------------------------------------------ elements: real fields, any method accepted
const FIELDS = { value: "", checked: false, disabled: false, hidden: false, textContent: "", innerHTML: "", title: "",
  className: "", type: "", name: "", href: "", src: "", open: false, selectedIndex: -1, scrollTop: 0, tabIndex: 0 };
function makeElement(tag = "div", id = "") {
  const classes = new Set();
  const target = { ...FIELDS, tagName: tag.toUpperCase(), id, dataset: {}, style: { setProperty() {}, removeProperty() {} },
    children: [], childNodes: [], options: [], attributes: {}, parentElement: null, isConnected: true,
    classList: { add: (...c) => c.forEach((x) => classes.add(x)), remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle: (c, on) => { const v = on === undefined ? !classes.has(c) : !!on; if (v) classes.add(c); else classes.delete(c); return v; },
      contains: (c) => classes.has(c), get length() { return classes.size; } },
    getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    removeAttribute(k) { delete this.attributes[k]; },
    hasAttribute(k) { return k in this.attributes; },
    querySelector: () => null, querySelectorAll: () => [], closest: () => null, matches: () => false,
    listeners: {}, addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },  // __fire runs them
    getBoundingClientRect: () => ({ top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }),
  };
  return new Proxy(target, {
    get(t, k) {
      if (k in t) return t[k];
      if (typeof k === "symbol") return undefined;
      return () => undefined;  // addEventListener, append, focus, scrollIntoView, ...
    },
    set(t, k, v) { t[k] = v; return true; },
  });
}
globalThis.__elements = new Map();
const docBody = makeElement("body");
globalThis.document = {
  currentScript: { src: "http://127.0.0.1:8765/static/js/core.js" },
  body: docBody, documentElement: makeElement("html"), head: makeElement("head"),
  readyState: "complete", visibilityState: "visible", hidden: false, title: "",
  getElementById(id) { if (!__elements.has(id)) __elements.set(id, makeElement("div", id)); return __elements.get(id); },
  createElement: (tag) => makeElement(tag), createElementNS: (ns, tag) => makeElement(tag),
  createTextNode: (text) => ({ textContent: text }), createDocumentFragment: () => makeElement("fragment"),
  querySelector(selector) {  // the page's fixed parts (".views", "#x") always exist: one element per selector
    const key = `?${selector}`;
    if (!__elements.has(key)) __elements.set(key, makeElement("div"));
    return __elements.get(key);
  },
  querySelectorAll: () => [],
  listeners: {}, addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
  removeEventListener() {}, dispatchEvent() { return true; },
  hasFocus: () => true, activeElement: null, execCommand: () => true,
};
for (const name of ["MutationObserver", "ResizeObserver", "IntersectionObserver"]) {
  globalThis[name] = class { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } };
}
class Event { constructor(type, init = {}) { this.type = type; this.defaultPrevented = false; Object.assign(this, init); } preventDefault() { this.defaultPrevented = true; } stopPropagation() {} }
globalThis.Event = Event;
// A click on an element matching `selector` (its dataset given), as the page's delegated handlers on `on` see it.
globalThis.__fire = (on, selector, dataset = {}) => {
  const hit = makeElement("button");
  Object.assign(hit.dataset, dataset);
  const matches = (s) => s === selector || s.split(",").some((x) => x.trim() === "button");  // the target is a button
  const event = new Event("click", { target: { closest: (s) => (matches(s) ? hit : null), matches, dataset: {} } });
  for (const fn of on.listeners.click || []) fn(event);
};
globalThis.CustomEvent = class extends Event {};
globalThis.KeyboardEvent = class extends Event {};
globalThis.MouseEvent = class extends Event {};
globalThis.Blob = class { constructor(parts = [], opts = {}) { this.parts = parts; this.type = opts.type || ""; } };
globalThis.DOMParser = class { parseFromString() { return document; } };
globalThis.HTMLElement = class {};
globalThis.Element = class {};
globalThis.Node = class {};
const windowListeners = {};  // popstate, pagehide…: history.back() runs popstate's
globalThis.addEventListener = (type, fn) => { (windowListeners[type] ||= []).push(fn); };
globalThis.removeEventListener = () => {};
globalThis.open = () => null;
globalThis.confirm = () => true;
globalThis.prompt = () => null;
globalThis.alert = () => {};
globalThis.scrollTo = () => {};
globalThis.innerWidth = 1600;
globalThis.innerHeight = 900;
globalThis.devicePixelRatio = 1;

// ------------------------------------------------------------------ fetch: answers set by a test
class Headers {
  constructor(init) { this._m = new Map(); if (init) for (const [k, v] of (init instanceof Headers ? init._m : Object.entries(init))) this._m.set(k.toLowerCase(), String(v)); }
  get(k) { return this._m.get(k.toLowerCase()) ?? null; }
  set(k, v) { this._m.set(k.toLowerCase(), String(v)); }
  has(k) { return this._m.has(k.toLowerCase()); }
}
globalThis.Headers = Headers;
globalThis.Request = class { constructor(url, init = {}) { this.url = String(url); this.headers = new Headers(init.headers); } };
class Response {
  constructor(body, init = {}) { this._body = body; this.status = init.status ?? 200; this.ok = this.status < 400; this.headers = new Headers(init.headers); }
  async json() { return typeof this._body === "string" ? JSON.parse(this._body) : this._body; }
  async text() { return typeof this._body === "string" ? this._body : JSON.stringify(this._body); }
  async blob() { return new Blob([await this.text()]); }
  clone() { return new Response(this._body, { status: this.status }); }
}
globalThis.Response = Response;
globalThis.__answers = {};   // "METHOD path" or "path" (no query) → JSON body, or {status, body}
globalThis.__sent = [];
globalThis.fetch = async (input, init = {}) => {
  const url = new URL(input instanceof Request ? input.url : String(input), location.href);
  const method = (init.method || "GET").toUpperCase();
  __sent.push({ method, path: url.pathname, query: url.search, body: init.body ?? null,
    key: init.headers ? new Headers(init.headers).get("X-AHC-Key") : null });
  const found = __answers[`${method} ${url.pathname}`] ?? __answers[url.pathname];
  if (found === undefined) return new Response({ error: `no answer for ${method} ${url.pathname}` }, { status: 404 });
  return found && found.__status ? new Response(found.body, { status: found.__status }) : new Response(found);
};

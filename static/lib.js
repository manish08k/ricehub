"use strict";
/* RiceHub front end: shared library. Vanilla JS, no build step.
   All user-provided text goes into the page with textContent (never innerHTML). */

const state = { user: null, meta: null, token: localStorage.getItem("rh_token"), lang: localStorage.getItem("rh_lang") || "en",
                unread: { notifications: 0, messages: 0 }, timer: null };
const $app = document.getElementById("app");
const $top = document.getElementById("topbar");
const $cats = document.getElementById("cats");

// DOM's replaceChildren turns null into the text "null"; skip empty children instead
const _replaceChildren = Element.prototype.replaceChildren;
Element.prototype.replaceChildren = function (...kids) { return _replaceChildren.apply(this, kids.flat(3).filter((k) => k != null && k !== false)); };

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(3)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

// ---------------------------------------------------------------- icons (plain line icons, drawn here so there is nothing to download)
const ICONS = {
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10", search: "M11 4a7 7 0 100 14 7 7 0 000-14zM20 20l-4-4", cart: "M3 4h2l2.5 11h10L20 7H6.5M9 20h.01M17 20h.01",
  store: "M4 9l1-5h14l1 5M4 9v11h16V9M4 9c0 2 3 2 4 0 1 2 4 2 4 0 1 2 4 2 4 0 1 2 4 2 4 0M10 20v-5h4v5", box: "M3 7l9-4 9 4v10l-9 4-9-4V7zM3 7l9 4 9-4M12 11v10",
  user: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21c0-4 4-6 8-6s8 2 8 6", bell: "M6 17V11a6 6 0 0112 0v6l2 2H4l2-2zM10 21h4", chat: "M4 5h16v11H9l-5 4V5z", mic: "M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM6 11a6 6 0 0012 0M12 17v4",
};
function icon(name, size = 20) {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": "1.7", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false" })) svg.setAttribute(k, v);
  p.setAttribute("d", ICONS[name]); svg.append(p); return svg;
}

// ---------------------------------------------------------------- formatting
const inr = (n) => "₹" + Number(n).toLocaleString("en-IN", { minimumFractionDigits: Number.isInteger(+n) ? 0 : 2, maximumFractionDigits: 2 });
const kg = (n) => (n >= 1000 ? (n / 1000).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " " + (n >= 2000 ? t("tonnes") : t("tonne"))
  : Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " kg");
const when = (ts) => new Date(ts * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const whenTime = (ts) => new Date(ts * 1000).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return t("justNow");
  if (s < 3600) return Math.round(s / 60) + " " + t("minAgo");
  if (s < 86400) return Math.round(s / 3600) + " " + t("hrAgo");
  return Math.round(s / 86400) + " " + t("dayAgo");
}
const go = (hash) => { location.hash = hash; };
const simple = () => !!(state.meta && state.meta.simple);   // "simple mode" hides the advanced features (default on; server RICEHUB_SIMPLE=0 shows everything)
const ROLES = ["farmer", "fpo", "miller", "retailer", "restaurant", "household"];
const roleLabel = (r) => t("role_" + r);
const statusLabel = (s) => t("st_" + s);

function priceFor(l, qty) {
  return l.wholesale_price && l.wholesale_min_kg && qty >= l.wholesale_min_kg ? { unit: l.wholesale_price, tier: "wholesale" } : { unit: l.retail_price, tier: "retail" };
}

// ---------------------------------------------------------------- i18n
function t(key, vars) {
  const dict = (typeof I18N !== "undefined" && I18N[state.lang]) || {};
  let s = dict[key] ?? (typeof I18N !== "undefined" ? I18N.en[key] : undefined) ?? key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll("{" + k + "}", v);
  return s;
}
function setLang(l) {
  state.lang = l; localStorage.setItem("rh_lang", l); document.documentElement.lang = l;
  route();
}

// ---------------------------------------------------------------- network
async function api(path, opts = {}) {
  const res = await fetch("/api" + path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: "Bearer " + state.token } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const ctype = res.headers.get("content-type") || "";
  if (opts.raw) { if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "Request failed"); return res; }
  const data = ctype.includes("json") ? await res.json().catch(() => ({})) : {};
  if (res.status === 401 && state.token && !opts.quiet) logout(true);
  if (!res.ok) throw Object.assign(new Error(data.error || "Request failed"), { status: res.status });
  return data;
}
async function openProtected(path, newTab = true) {   // fetch an authenticated file (invoice, KYC document) and show it
  const res = await api(path, { raw: true });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  window.open(url, newTab ? "_blank" : "_self");
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg; el.classList.add("show");
  clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("show"), 3200);
}
const fail = (e) => toast(e && e.message ? e.message : String(e));

// ---------------------------------------------------------------- session
function setSession(token, user) {
  state.token = token; state.user = user;
  localStorage.setItem("rh_token", token);
  if (user.lang && I18N[user.lang]) { state.lang = user.lang; localStorage.setItem("rh_lang", user.lang); document.documentElement.lang = user.lang; }
  pollUnread();
}
// ---- phone / browser alerts (Web Push). Works in Chrome, Edge, Firefox, the installed Android app, and iPhone once added to the Home Screen.
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
async function pushSub() { const reg = await navigator.serviceWorker.ready; return reg.pushManager.getSubscription(); }
async function pushStatus() {   // "unsupported" | "blocked" | "on" | "off"
  if (!pushSupported()) return "unsupported";
  if (Notification.permission === "denied") return "blocked";
  try { return (await pushSub()) ? "on" : "off"; } catch { return "unsupported"; }
}
async function pushOn() {
  if (await Notification.requestPermission() !== "granted") throw new Error(t("pushBlocked"));
  const reg = await navigator.serviceWorker.ready;
  const { key } = await api("/push/key");
  const raw = atob(key.replace(/-/g, "+").replace(/_/g, "/")), bytes = Uint8Array.from(raw, (c) => c.charCodeAt(0));
  const sub = (await reg.pushManager.getSubscription()) || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
  await api("/push/subscribe", { method: "POST", body: { endpoint: sub.endpoint } });
}
async function pushOff(token) {
  try {
    const sub = pushSupported() && await pushSub();
    if (!sub) return;
    await fetch("/api/push/unsubscribe", { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + (token || state.token) }, body: JSON.stringify({ endpoint: sub.endpoint }) });
    await sub.unsubscribe();
  } catch { /* nothing to turn off */ }
}
function pushCard(compact) {
  const box = h("div", { class: compact ? "card pushbar" : "" });
  const draw = async () => {
    const st = await pushStatus();
    if (st === "unsupported" || (compact && st !== "off")) { box.replaceChildren(); return; }
    const btn = h("button", { type: "button", class: "btn sm" + (st === "on" ? " ghost" : ""), onclick: async () => { try { if (st === "on") await pushOff(); else await pushOn(); } catch (e) { fail(e); } draw(); } }, st === "on" ? t("pushTurnOff") : t("pushTurnOn"));
    box.replaceChildren(h("div", { class: "row" }, h("span", {}, "" + (st === "on" ? t("pushIsOn") : st === "blocked" ? t("pushBlocked") : t("pushAsk"))), st === "blocked" ? null : btn));
  };
  draw();
  return box;
}
function logout(silent) {
  if (state.token) pushOff(state.token);
  if (state.token) fetch("/api/logout", { method: "POST", headers: { Authorization: "Bearer " + state.token } });
  state.token = null; state.user = null; state.unread = { notifications: 0, messages: 0 };
  localStorage.removeItem("rh_token");
  if (!silent) toast(t("loggedOut"));
  go("#/");
  renderHeader();
}
function requireLogin(next) {
  if (state.user) return true;
  sessionStorage.setItem("rh_next", next || location.hash || "#/");
  go("#/login");
  return false;
}

// ---------------------------------------------------------------- cart (kept in the browser so guests can shop first)
const cart = {
  get() { try { return JSON.parse(localStorage.getItem("rh_cart") || "[]"); } catch { return []; } },
  set(items) { localStorage.setItem("rh_cart", JSON.stringify(items)); renderHeader(); },
  add(id, qty) { const items = this.get(); const it = items.find((i) => i.id === id); if (it) it.qty += qty; else items.push({ id, qty }); this.set(items); },
  setQty(id, qty) { this.set(this.get().map((i) => (i.id === id ? { ...i, qty } : i))); },
  remove(id) { this.set(this.get().filter((i) => i.id !== id)); },
};

// ---------------------------------------------------------------- shared components
const PH_COLORS = ["#f3ead2", "#e6efd9", "#f7e3d3", "#e3ebf4", "#f1e1ea", "#dff0e8"];
function pic(l, small) {   // small = the lighter copy used in lists
  if (l.has_image) return h("img", { src: `/api/listings/${l.id}/image` + (small ? "?s=thumb" : ""), alt: l.title, loading: "lazy", decoding: "async", width: 400, height: 400 });
  const c = PH_COLORS[[...(l.variety || "x")].reduce((a, ch) => a + ch.charCodeAt(0), 0) % PH_COLORS.length];
  return h("div", { class: "ph", style: `background:${c}` }, "", h("small", {}, l.variety || ""));
}
function stars(avg, count, big) {
  if (!count) return h("span", { class: "stars none" }, t("noReviews"));
  return h("span", { class: "stars" + (big ? " big" : ""), title: avg + " / 5" }, h("b", {}, "★ " + avg), h("span", { class: "mute" }, ` (${count})`));
}
function relBadges(seller) { return (seller.badges || []).map((b) => h("span", { class: "rbadge" }, "" + t(b))); }
function badge(verified) { return verified ? h("span", { class: "vbadge", title: t("verifiedSeller") }, "✔ " + t("verified")) : null; }
function notFound(msg) {
  $app.replaceChildren(h("div", { class: "card empty" }, h("div", { class: "big" }, ""), msg || t("notFound"), h("p", {}, h("a", { href: "#/" }, t("backToShop")))));
}
function empty(icon, msg, action) { return h("div", { class: "card empty" }, h("div", { class: "big" }, icon), msg, action ? h("p", {}, action) : null); }
function field(label, input, hint) { return h("div", {}, h("label", {}, label), input, hint ? h("div", { class: "small mute" }, hint) : null); }
function inputEl(name, attrs = {}) { return h("input", { name, ...attrs }); }
function selectEl(options, value, attrs = {}) {
  const s = h("select", attrs, options.map((o) => (Array.isArray(o) ? h("option", { value: o[0] }, o[1]) : h("option", { value: o }, o))));
  if (value != null) s.value = value;
  return s;
}
function citiesDatalist() {
  if (!document.getElementById("cities")) document.body.append(h("datalist", { id: "cities" }, state.meta.cities.map((c) => h("option", { value: c }))));
  if (!document.getElementById("states")) document.body.append(h("datalist", { id: "states" }, state.meta.states.map((c) => h("option", { value: c }))));
}
function readFileAsDataUrl(file) {
  return new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(new Error("Could not read that file")); r.readAsDataURL(file); });
}
async function toJpeg(file, max = 800) {   // resize camera photos in the browser so uploads stay small
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error("Could not read that image")); i.src = url; });
    const k = Math.min(1, max / Math.max(img.width, img.height));
    const c = document.createElement("canvas"); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    let out = c.toDataURL("image/jpeg", 0.82);
    if (out.length > 600000) out = c.toDataURL("image/jpeg", 0.55);
    return out;
  } finally { URL.revokeObjectURL(url); }
}
async function fileForUpload(file) {     // images are shrunk, PDFs are sent as they are (500 KB limit is checked by the server)
  if (file.type === "application/pdf") { if (file.size > 480000) throw new Error("PDF is too large (max 500 KB)"); return readFileAsDataUrl(file); }
  return toJpeg(file, 1400);
}

function modal(title, body, opts = {}) {
  const prev = document.activeElement;
  const close = () => { overlay.remove(); document.removeEventListener("keydown", onKey); if (prev && prev.focus) prev.focus(); opts.onClose && opts.onClose(); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  const overlay = h("div", { class: "overlay", onclick: (e) => { if (e.target === overlay) close(); } },
    h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title },
      h("div", { class: "modal-head" }, h("h2", {}, title), h("button", { class: "x", "aria-label": t("close"), onclick: close }, "✕")), body));
  document.body.append(overlay);
  document.addEventListener("keydown", onKey);
  const first = overlay.querySelector("input,select,textarea,button:not(.x)");
  if (first) first.focus();
  return { close };
}

// ---------------------------------------------------------------- header
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const SPEECH_LANG = { en: "en-IN", hi: "hi-IN", kn: "kn-IN", ta: "ta-IN", te: "te-IN" };
const LANG_NAME = { en: "English", hi: "हिन्दी", kn: "ಕನ್ನಡ", ta: "தமிழ்", te: "తెలుగు" };

function renderBadges() {
  const set = (id, n) => { const el = document.getElementById(id); if (el) { el.textContent = n > 99 ? "99+" : n; el.hidden = !n; } };
  set("badge-n", state.unread.notifications); set("badge-m", state.unread.messages);
}
async function pollUnread() {
  if (!state.token) return;
  try { state.unread = await api("/unread", { quiet: true }); renderBadges(); } catch { /* offline or logged out */ }
}

async function toggleBell(btn) {
  const existing = document.getElementById("bellpanel");
  if (existing) { existing.remove(); return; }
  const panel = h("div", { id: "bellpanel", class: "bellpanel card" }, h("div", { class: "mute small", style: "padding:10px" }, t("loading")));
  btn.parentElement.append(panel);
  const closeOutside = (e) => { if (!panel.contains(e.target) && e.target !== btn) { panel.remove(); document.removeEventListener("click", closeOutside); } };
  setTimeout(() => document.addEventListener("click", closeOutside), 0);
  try {
    const d = await api("/notifications");
    panel.replaceChildren(h("div", { class: "bell-head" }, h("b", {}, t("notifications"))),
      d.notifications.length ? d.notifications.slice(0, 12).map((n) => h("a", { class: "bell-item" + (n.read ? "" : " unread"), href: n.link || "#/", onclick: () => panel.remove() },
        h("b", {}, n.title), n.body ? h("div", { class: "small mute" }, n.body) : null, h("div", { class: "small mute" }, ago(n.created_at))))
        : h("div", { class: "mute small", style: "padding:14px" }, t("nothingNew")));
    if (d.unread) { await api("/notifications/read", { method: "POST", body: {} }); state.unread.notifications = 0; renderBadges(); }
  } catch (e) { panel.replaceChildren(h("div", { class: "err", style: "padding:10px" }, e.message)); }
}

function renderHeader() {
  const u = state.user, p = parseHash(), n = cart.get().length;
  const q = h("input", { type: "search", placeholder: innerWidth < 420 ? t("searchPhShort") : t("searchPh"), value: p.params.get("q") || "", "aria-label": t("searchPh") });
  const submit = () => go("#/search" + (q.value.trim() ? "?" + new URLSearchParams({ q: q.value.trim() }) : ""));
  const mic = SR ? h("button", { type: "button", class: "mic", title: t("voiceSearch"), "aria-label": t("voiceSearch"), onclick: (e) => {
    const rec = new SR(); rec.lang = SPEECH_LANG[state.lang] || "en-IN"; rec.interimResults = false;
    e.currentTarget.classList.add("live");
    rec.onresult = (ev) => { q.value = ev.results[0][0].transcript; submit(); };
    rec.onend = rec.onerror = () => document.querySelectorAll(".mic.live").forEach((m) => m.classList.remove("live"));
    try { rec.start(); } catch { /* already listening */ }
  } }, icon("mic", 18)) : null;
  const lang = h("select", { class: "langsel", "aria-label": "Language", onchange: (e) => setLang(e.target.value) }, state.meta.langs.map((l) => h("option", { value: l }, LANG_NAME[l])));
  lang.value = state.lang;
  const bellWrap = h("div", { class: "bellwrap" }, h("button", { "aria-label": t("notifications"), onclick: (e) => toggleBell(e.currentTarget) }, icon("bell"), h("span", { class: "badge", id: "badge-n", hidden: true })));
  $top.replaceChildren(
    h("a", { class: "brand", href: "#/" }, "Rice", h("b", {}, "Hub")),
    h("form", { class: "search", onsubmit: (e) => { e.preventDefault(); submit(); } }, q, mic, h("button", { class: "go", "aria-label": t("search") }, icon("search", 19))),
    h("div", { class: "actions" }, lang,
      u ? [u.can_sell ? h("a", { href: "#/sell" }, t("sellerHub")) : null, u.is_admin ? h("a", { href: "#/admin" }, t("admin")) : null,
           h("a", { href: "#/chat", "aria-label": t("messages") }, icon("chat"), h("span", { class: "badge", id: "badge-m", hidden: true })), bellWrap,
           h("details", { class: "menu" }, h("summary", {}, u.name.split(" ")[0] + " ▾"),
             h("div", { class: "menu-body card", onclick: (e) => { if (e.target.closest("a,button")) e.currentTarget.parentElement.open = false; } },
               h("a", { href: "#/orders" }, t("myOrders")), simple() ? null : [h("a", { href: "#/rfq" }, t("requests")), h("a", { href: "#/recurring" }, t("subscriptions"))],
               !simple() || u.can_sell ? h("a", { href: "#/wallet" }, t("wallet")) : null, simple() ? null : h("a", { href: "#/prices" }, t("priceTrends")), h("a", { href: "#/account" }, t("profile")),
               h("button", { onclick: () => logout() }, t("logout"))))]
        : [simple() ? null : h("a", { href: "#/prices" }, t("priceTrends")), h("a", { href: "#/login?role=sell" }, t("sellOn")), h("a", { class: "join", href: "#/login" }, t("loginSignup"))],
      h("a", { href: "#/cart", class: "cartlink" }, icon("cart"), " ", t("cart"), n ? h("span", { class: "badge" }, n) : null)));
  renderAnnounce();
  const cur = p.params.get("variety");
  $cats.replaceChildren(h("a", { href: "#/search", class: p.page === "search" && !cur ? "on" : "" }, t("allRice")),
    ...state.meta.varieties.map((v) => h("a", { href: "#/search?" + new URLSearchParams({ variety: v }), class: cur === v ? "on" : "" }, v)));
  renderTabs(p);
  renderBadges();
}

function renderAnnounce() {
  const a = state.site && state.site.home && state.site.home.announcement;
  let bar = document.getElementById("announce");
  if (!a) { if (bar) bar.remove(); return; }
  const link = state.site.home.announcement_link;
  if (!bar) { bar = h("div", { id: "announce", class: "announce" }); document.querySelector("header.top").prepend(bar); }
  bar.replaceChildren(link ? h("a", { href: link, ...(link.startsWith("http") ? { rel: "noopener", target: "_blank" } : {}) }, a, " →") : a);
}

// Bottom tab bar (phones only, see features.css): the five things people do most.
function renderTabs(p) {
  const u = state.user, n = cart.get().length, el = document.getElementById("tabbar");
  if (!el) return;
  const tab = (href, icon, label, on, extra) => h("a", { href, class: on ? "on" : "", "aria-current": on ? "page" : null }, h("i", { "aria-hidden": "true" }, icon), h("span", {}, label), extra);
  el.replaceChildren(
    tab("#/", icon("home", 22), t("tab_home"), p.page === "home"),
    tab("#/search", icon("search", 22), t("tab_search"), p.page === "search" || p.page === "p"),
    tab("#/cart", icon("cart", 22), t("tab_cart"), p.page === "cart", n ? h("b", { class: "badge" }, n) : null),
    u && u.can_sell ? tab("#/sell", icon("store", 22), t("tab_sell"), p.page === "sell") : tab(u ? "#/orders" : "#/login", icon("box", 22), t("tab_orders"), p.page === "orders"),
    tab(u ? "#/account" : "#/login", icon("user", 22), u ? t("tab_me") : t("tab_login"), p.page === "account" || p.page === "login"));
}

// ---- new-version check: when a new version is deployed, every open site and installed app shows "Update" without any store release
const LOADED_BUILD = (document.querySelector("meta[name=build]") || {}).content || "";
async function checkForUpdate() {
  if (!LOADED_BUILD || document.getElementById("updatebar")) return;
  try {
    const m = await api("/meta", { quiet: true });
    if (!m.build || m.build === LOADED_BUILD) return;
  } catch { return; }                                           // offline: try again later
  const bar = h("div", { id: "updatebar", class: "installbar", role: "status" }, h("div", {}, h("b", {}, "" + t("updateReady")), h("div", { class: "small" }, t("updateText"))),
    h("button", { class: "btn sm", onclick: async () => { bar.querySelector("button").disabled = true; try { await fetch("/", { cache: "reload" }); const r = await navigator.serviceWorker?.getRegistration(); if (r) await r.update(); } catch { /* reload anyway */ } location.reload(); } }, t("updateNow")),
    h("button", { class: "btn ghost sm", onclick: () => bar.remove() }, t("notNow")));
  document.body.append(bar);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") checkForUpdate(); });
window.addEventListener("online", checkForUpdate);
setInterval(checkForUpdate, 10 * 60 * 1000);

// "Install the app" banner. Browsers that support installing a web app send this event; others simply never show it.
let installEvent = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault(); installEvent = e;
  let seen = null; try { seen = localStorage.getItem("rh_install_dismissed"); } catch { /* storage blocked */ }
  if (seen || document.getElementById("installbar")) return;
  const bar = h("div", { id: "installbar", class: "installbar", role: "dialog", "aria-label": t("installTitle") },
    h("div", {}, h("b", {}, "" + t("installTitle")), h("div", { class: "small" }, t("installText"))),
    h("button", { class: "btn sm", onclick: async () => { bar.remove(); installEvent.prompt(); try { await installEvent.userChoice; } catch { /* ignore */ } installEvent = null; } }, t("install")),
    h("button", { class: "btn ghost sm", onclick: () => { bar.remove(); try { localStorage.setItem("rh_install_dismissed", "1"); } catch { /* ignore */ } } }, t("notNow")));
  document.body.append(bar);
});
window.addEventListener("appinstalled", () => { const b = document.getElementById("installbar"); if (b) b.remove(); });

// ---------------------------------------------------------------- router
const Views = {};
function parseHash() {
  const raw = (location.hash || "#/").slice(1);
  const [path, qs = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  return { parts, page: parts[0] || "home", params: new URLSearchParams(qs) };
}
// Routes run one at a time. If you navigate while a screen is still loading, the latest destination runs next,
// so a slow earlier screen can never paint over a newer one.
let routing = false, routeAgain = false;
async function route() {
  if (routing) { routeAgain = true; return; }
  routing = true;
  try { do { routeAgain = false; await runRoute(); } while (routeAgain); } finally { routing = false; }
}
// Screens that most visitors never open (selling, admin, requests/chat) are downloaded only when first needed.
const LAZY = { sell: "/v_seller.js", admin: "/v_admin.js", rfq: "/v_trade.js", chat: "/v_trade.js" };
const loadedScripts = {};
function ensureViews(page) {
  const src = LAZY[page];
  if (!src || Views[page]) return Promise.resolve();
  return loadedScripts[src] || (loadedScripts[src] = new Promise((ok, no) => {
    const el = document.createElement("script"); const b = (document.querySelector("meta[name=build]") || {}).content; el.src = b ? `${src}?v=${b}` : src; el.onload = ok; el.onerror = () => { delete loadedScripts[src]; no(new Error("Could not load this page. Check your connection.")); };
    document.head.append(el);
  }));
}
async function runRoute() {
  clearInterval(state.timer);
  const p = parseHash();
  renderHeader();
  window.scrollTo(0, 0);
  document.title = "RiceHub";
  const slow = setTimeout(() => { if ($app.querySelector(".seo") === null) $app.replaceChildren(skeleton()); }, 150);   // only if the screen is slow to arrive
  try { await ensureViews(p.page); await (Views[p.page] || Views.notfound)(p); } catch (e) { $app.replaceChildren(h("div", { class: "card empty" }, e.message || String(e))); } finally { clearTimeout(slow); }
}
function skeleton() { return h("div", { class: "grid", "aria-hidden": "true" }, Array.from({ length: 8 }, () => h("div", { class: "pcard sk" }, h("div", { class: "pimg" }), h("div", { class: "pbody" }, h("div", { class: "skl" }), h("div", { class: "skl s" }))))); }
Views.notfound = () => notFound();

"use strict";
/* Start-up: load shared data, restore the session, start the router, register the offline shell. */
(async function boot() {
  try {
    {   // /p/12, /s/3, /rice/Ponni are real, shareable, crawlable addresses; the app shows them through its own routes
      const m = location.pathname.match(/^\/(p|s|rice)\/([^/]+)$/);
      if (m) history.replaceState(null, "", "/#" + (m[1] === "p" ? "/p/" + m[2] : m[1] === "s" ? "/store/" + m[2] : "/search?variety=" + m[2]));
    }
    document.addEventListener("click", (e) => {
      const a = e.target.closest && e.target.closest("a[href^='/p/'],a[href^='/s/'],a[href^='/rice/']");
      if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      const m = a.getAttribute("href").match(/^\/(p|s|rice)\/(.+)$/);
      location.hash = m[1] === "p" ? "#/p/" + m[2] : m[1] === "s" ? "#/store/" + m[2] : "#/search?variety=" + m[2];
    });
    { const m = (location.hash.match(/[?&]ref=([A-Za-z0-9]+)/) || [])[1]; if (m) sessionStorage.setItem("rh_ref", m); }
    state.meta = await api("/meta");
    state.site = await api("/site", { quiet: true }).catch(() => null);
    if (state.token) { try { state.user = (await api("/me", { quiet: true })).user; } catch { state.token = null; localStorage.removeItem("rh_token"); } }
    if (state.user && state.user.lang && I18N[state.user.lang] && !localStorage.getItem("rh_lang")) state.lang = state.user.lang;
    document.documentElement.lang = state.lang;
    window.addEventListener("hashchange", route);
    // Guides, prices and similar pages are already readable HTML from the server, so keep them as they are until the person clicks into the app
    const contentPage = /^\/(about|help|how-it-works|rice-prices|guides(\/[^/]+)?|rice-in\/[^/]+)$/.test(location.pathname) && !location.hash.replace("#", "").replace("/", "");
    if (contentPage) renderHeader(); else await route();
    pollUnread();
    setInterval(pollUnread, 45000);
  } catch (e) {
    $app.replaceChildren(h("div", { class: "card empty" }, h("div", { class: "big" }, ""), "RiceHub could not start. Check your connection and refresh.", h("p", { class: "small mute" }, String(e.message || e))));
  }
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
    navigator.serviceWorker.addEventListener("message", (e) => { if (e.data && e.data.go) location.hash = e.data.go.replace(/^\/?#?/, "#"); });   // tapped a notification while the app is open
  }
})();

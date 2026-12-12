"use strict";
/* Shop screens: home, search, product page, seller shop, cart, checkout, sandbox payment, price trends. */

async function run(fn, ok) { try { const r = await fn(); if (ok) toast(ok); return r === undefined ? true : r; } catch (e) { fail(e); return null; } }

function productCard(l) {
  const lowStock = l.stock_kg < 200;
  return h("a", { class: "pcard", href: "/p/" + l.id },
    h("div", { class: "pimg" }, pic(l, true), l.promoted ? h("span", { class: "ribbon spons" }, t("sponsored")) : (l.wholesale_price ? h("span", { class: "ribbon" }, t("bulkPrice")) : null)),
    h("div", { class: "pbody" },
      h("div", { class: "ptitle" }, l.title),
      h("div", { class: "pseller one" }, h("span", { class: "sn" }, l.seller.name), badge(l.seller.verified)),
      h("div", { class: "prow" }, stars(l.avg_rating, l.review_count), (l.seller.badges || []).length ? h("span", { class: "rb", title: l.seller.badges.map((b) => t(b)).join(", "), "aria-label": l.seller.badges.map((b) => t(b)).join(", ") }, "") : null),
      h("div", { class: "pprice" }, inr(l.retail_price), h("small", {}, " / kg")),
      l.wholesale_price ? h("div", { class: "pbulk" }, `${inr(l.wholesale_price)}/kg ${t("for")} ${kg(l.wholesale_min_kg)}+`) : null,
      h("div", { class: "pseller" }, [l.city, l.state].filter(Boolean).join(", "), l.distance_km != null ? ` · ${l.distance_km} km` : ""),
      l.sample_kg > 0 ? h("div", { class: "psample" }, "" + t("sampleAvail")) : null,
      lowStock ? h("div", { class: "pstock" }, t("onlyLeft", { n: kg(l.stock_kg) })) : null));
}
// Shows 24 products, then fetches the next 24 only when the person scrolls near the end, so long result lists stay light.
function infiniteGrid(first, q, page) {
  const g = h("div", { class: "grid" }, first.listings.map(productCard)), sentinel = h("div", { class: "more", "aria-hidden": "true" });
  let offset = first.listings.length, busy = false;
  const total = first.total;
  const wrap = h("div", {}, g, offset < total ? sentinel : null);
  if (offset < total && "IntersectionObserver" in window) {
    const io = new IntersectionObserver(async (es) => {
      if (!es[0].isIntersecting || busy) return;
      busy = true;
      try {
        const r = await api("/listings?" + new URLSearchParams({ ...q, limit: page, offset }));
        g.append(...r.listings.map(productCard)); offset += r.listings.length;
        if (!r.listings.length || offset >= total) { io.disconnect(); sentinel.remove(); }
      } catch { io.disconnect(); sentinel.replaceWith(h("button", { class: "btn ghost block", onclick: () => route() }, t("retry"))); }
      busy = false;
    }, { rootMargin: "600px" });
    io.observe(sentinel);
  } else if (offset < total) { sentinel.replaceWith(h("a", { class: "btn ghost block", href: "#/search?" + new URLSearchParams({ ...q, limit: 120 }) }, t("showMore"))); }
  return wrap;
}
const grid = (ls) => h("div", { class: "grid" }, ls.map(productCard));

// ---------------------------------------------------------------- home
const BANNER_TONE = { green: "p1", gold: "p2", dark: "p3" };
Views.home = async () => {
  const shelves = [["newArrivals", {}, ""], ["bulkDeals", { type: "wholesale", sort: "wholesale_asc" }, "bulk"], ["topRated", { sort: "rating", min_rating: "4" }, "rated"]];
  if (state.user && state.user.city) shelves.unshift(["nearYou", { near: [state.user.city, state.user.state].filter(Boolean).join(","), sort: "distance" }, "near"]);
  const [res, site] = await Promise.all([Promise.all(shelves.map(([, q]) => api("/listings?" + new URLSearchParams(q)).catch(() => ({ listings: [] })))), api("/site").catch(() => state.site)]);
  state.site = site; renderAnnounce();
  const hm = (site && site.home) || { banners: [] }, offers = (site && site.offers) || [], featured = (site && site.featured) || [];
  const copy = async (code) => { try { await navigator.clipboard.writeText(code); toast(t("codeCopied")); } catch { toast(code); } };
  const defaults = [h("a", { class: "promo p1", href: "#/search?type=wholesale" }, h("b", {}, t("promoBulk")), h("span", {}, t("promoBulkSub"))),
    simple() ? null : h("a", { class: "promo p2", href: "#/rfq/new" }, h("b", {}, t("promoRfq")), h("span", {}, t("promoRfqSub"))),
    h("a", { class: "promo p3", href: state.user ? "#/sell" : "#/login?role=sell" }, h("b", {}, t("promoSell")), h("span", {}, t("promoSellSub")))];
  $app.replaceChildren(
    hm.hero_title ? h("section", { class: "hero" }, h("h1", {}, hm.hero_title), hm.hero_sub ? h("p", {}, hm.hero_sub) : null) : null,
    h("div", { class: "promos" }, hm.banners.length ? hm.banners.map((b) => h(b.link ? "a" : "div", { class: "promo " + (BANNER_TONE[b.tone] || "p1"), ...(b.link ? { href: b.link, ...(b.link.startsWith("http") ? { rel: "noopener", target: "_blank" } : {}) } : {}) }, h("b", {}, b.title), b.text ? h("span", {}, b.text) : null)) : defaults),
    offers.length ? h("section", { class: "offers" }, h("h2", {}, t("offersShelf")), h("div", { class: "offerrow" }, offers.map((o) => h("div", { class: "ofr card" }, h("b", {}, o.label), h("span", { class: "small mute" }, o.text),
      h("button", { class: "codebtn", title: t("copyCode"), onclick: () => copy(o.code) }, o.code), h("span", { class: "small mute" }, t("useAtCheckout")))))) : null,
    featured.length ? h("section", { class: "shelf" }, h("div", { class: "shelf-head" }, h("h2", {}, t("featuredShelf"))), grid(featured.slice(0, 5))) : null,
    h("div", { class: "trust card" }, ["trust1", "trust2", "trust3", "trust4"].map((k) => h("div", {}, h("b", {}, t(k)), h("span", { class: "mute small" }, t(k + "s"))))),
    shelves.map(([title, q], i) => res[i].listings.length ? h("section", { class: "shelf" },
      h("div", { class: "shelf-head" }, h("h2", {}, t(title)), h("a", { href: "#/search?" + new URLSearchParams(q) }, t("seeAll") + " →")),
      grid(res[i].listings.slice(0, 5))) : null));
};

// ---------------------------------------------------------------- search
const SORTS = [["", "sortRelevance"], ["price_asc", "sortPriceLow"], ["price_desc", "sortPriceHigh"], ["wholesale_asc", "sortBulk"], ["rating", "sortRating"], ["newest", "sortNewest"], ["distance", "sortNearest"]];
Views.search = async (p) => {
  const q = Object.fromEntries(p.params);
  const near = q.near || "";
  const PAGE = 24;
  const res = await api("/listings?" + new URLSearchParams({ ...q, limit: PAGE }));
  citiesDatalist();
  const setQ = (k, v) => { const n = new URLSearchParams(p.params); if (v === "" || v == null) n.delete(k); else n.set(k, v); go("#/search" + (n.toString() ? "?" + n : "")); };
  const sortHref = (v) => { const n = new URLSearchParams(p.params); if (v) n.set("sort", v); else n.delete("sort"); return "#/search" + (n.toString() ? "?" + n : ""); };
  const chk = (k, label, val = "1") => h("label", { class: "chk" }, h("input", { type: "checkbox", checked: q[k] === val, onchange: (e) => setQ(k, e.target.checked ? val : "") }), label);
  const nearIn = h("input", { list: "cities", placeholder: t("yourCity"), value: near });
  const radius = selectEl([["", t("anyDistance")], ["100", "100 km"], ["250", "250 km"], ["500", "500 km"], ["1000", "1000 km"]], q.radius || "", { onchange: (e) => setQ("radius", e.target.value) });
  const maxp = h("input", { type: "number", min: "1", placeholder: "₹ / kg", value: q.max_price || "", onchange: (e) => setQ("max_price", e.target.value) });
  const roles = [["", t("anyone")], ["farmer", roleLabel("farmer")], ["fpo", roleLabel("fpo")], ["miller", roleLabel("miller")]];
  const side = h("aside", { class: "side card", id: "filters" },
    h("div", { class: "fgroup first" }, h("h4", {}, t("deliverNear")), nearIn, radius,
      h("button", { class: "btn sm block", style: "margin-top:6px", onclick: () => { const n = new URLSearchParams(p.params); if (nearIn.value.trim()) { n.set("near", nearIn.value.trim()); if (!n.get("sort")) n.set("sort", "distance"); } else { n.delete("near"); n.delete("radius"); } go("#/search?" + n); } }, t("apply")),
      near && !res.near_found ? h("div", { class: "err" }, t("cityUnknown")) : null),
    h("div", { class: "fgroup" }, h("h4", {}, t("trust")), chk("verified", "✔ " + t("verifiedOnly")), simple() ? null : chk("samples", "" + t("samplesOnly")), chk("type", t("bulkOnly"), "wholesale"),
      chk("min_rating", "★ 4+", "4")),
    h("div", { class: "fgroup" }, h("h4", {}, t("grade")), selectEl([["", t("any")], ...state.meta.grades], q.grade || "", { onchange: (e) => setQ("grade", e.target.value) })),
    h("div", { class: "fgroup" }, h("h4", {}, t("soldBy")), selectEl(roles, q.seller_role || "", { onchange: (e) => setQ("seller_role", e.target.value) })),
    h("div", { class: "fgroup" }, h("h4", {}, t("maxPrice")), maxp),
    h("div", { class: "fgroup" }, h("a", { href: "#/search", class: "small" }, t("clearAll"))));
  const chips = [q.variety, q.q && `“${q.q}”`, q.seller_id && t("oneSeller")].filter(Boolean);
  $app.replaceChildren(
    h("div", { class: "crumbs" }, h("a", { href: "#/" }, t("home")), " › ", t("rice"), chips.length ? " › " + chips.join(" › ") : ""),
    h("div", { class: "browse" }, side, h("div", {},
      h("div", { class: "sortbar card" }, h("button", { class: "btn sm ghost filtbtn", onclick: () => document.getElementById("filters").classList.toggle("open") }, "" + t("filters")),
        h("b", {}, t("nResults", { n: res.total })), h("span", { class: "grow" }),
        SORTS.filter(([v]) => v !== "distance" || near).map(([v, k]) => h("a", { href: sortHref(v), class: (q.sort || "") === v ? "on" : "" }, t(k)))),
      res.listings.length ? infiniteGrid(res, { ...q }, PAGE) : empty("", t("noResults"), simple() ? null : h("a", { href: "#/rfq/new", class: "btn" }, t("postRequest"))))));
};

// ---------------------------------------------------------------- product page
Views.p = async (p) => {
  const id = +p.parts[1];
  let l;
  try { l = (await api("/listings/" + id)).listing; } catch { return notFound(t("productGone")); }
  const [rv, tr] = await Promise.all([api(`/listings/${id}/reviews`).catch(() => ({ reviews: [], total: 0, counts: {} })), api("/prices?variety=" + encodeURIComponent(l.variety)).catch(() => null)]);
  document.title = l.title + " · RiceHub";
  const own = state.user && state.user.id === l.seller_id;
  let qty = Math.max(l.min_order_kg, 25);
  const qIn = h("input", { type: "number", min: l.min_order_kg, max: l.stock_kg, step: "any", value: qty, "aria-label": t("quantity") });
  const total = h("div", { class: "total" }), unit = h("div", {}), est = h("div", { class: "est small" });
  const cityIn = h("input", { list: "cities", placeholder: t("city"), value: state.user ? state.user.city : "" });
  const stIn = h("input", { list: "states", placeholder: t("state"), value: state.user ? state.user.state : "" });
  citiesDatalist();
  let estTimer;
  async function estimate() {
    clearTimeout(estTimer);
    estTimer = setTimeout(async () => {
      if (!cityIn.value.trim() && !stIn.value.trim()) { est.replaceChildren(); return; }
      try {
        const e = await api(`/listings/${id}/estimate?` + new URLSearchParams({ city: cityIn.value, state: stIn.value, qty: qIn.value || 0 }));
        est.replaceChildren(e.known ? h("div", {}, "", t("estLine", { km: e.distance_km, days: e.eta_days, from: e.from }), e.freight_est ? " " + t("freightLine", { amt: inr(e.freight_est) }) : "", h("div", { class: "mute" }, t("estNote")))
          : h("div", { class: "mute" }, t("estUnknown")));
      } catch { est.replaceChildren(); }
    }, 300);
  }
  function refresh() {
    qty = parseFloat(qIn.value) || 0;
    const pr = priceFor(l, qty), valid = qty >= l.min_order_kg && qty <= l.stock_kg;
    unit.replaceChildren(h("span", { class: "tag " + (pr.tier === "wholesale" ? "gold" : "") }, pr.tier === "wholesale" ? t("bulkRate") : t("retailRate")), " ", inr(pr.unit), " / kg");
    total.replaceChildren(h("span", {}, t("total")), h("span", {}, valid ? inr(qty * pr.unit) : "—"));
    document.querySelectorAll(".tiers tr[data-tier]").forEach((r) => r.classList.toggle("on", r.dataset.tier === pr.tier));
    document.querySelectorAll(".qtychips button").forEach((b) => b.classList.toggle("on", +b.dataset.q === qty));
    estimate();
  }
  qIn.addEventListener("input", refresh); cityIn.addEventListener("input", estimate); stIn.addEventListener("input", estimate);
  const chipVals = [...new Set([l.min_order_kg, 25, 50, 100, l.wholesale_min_kg].filter((v) => v && v >= l.min_order_kg && v <= l.stock_kg))].sort((a, b) => a - b);
  const chips = h("div", { class: "qtychips" }, chipVals.map((v) => h("button", { type: "button", "data-q": v, onclick: () => { qIn.value = v; refresh(); } }, kg(v))));
  const checkQty = () => { if (!(qty >= l.min_order_kg && qty <= l.stock_kg)) { toast(t("qtyRange", { min: kg(l.min_order_kg), max: kg(l.stock_kg) })); return false; } return true; };
  const buy = (sample) => () => {
    if (sample) { if (!requireLogin("#/p/" + id)) return; modalSample(l); return; }
    if (!checkQty()) return;
    cart.add(id, qty); toast(t("addedCart"));
  };
  const buyNow = () => { if (!checkQty()) return; cart.add(id, qty); go("#/checkout"); };

  const tiers = l.wholesale_price ? h("table", { class: "tiers" }, h("tr", { "data-tier": "retail" }, h("td", {}, t("retailRate")), h("td", {}, `${kg(l.min_order_kg)}+`), h("td", {}, inr(l.retail_price) + "/kg")),
    h("tr", { "data-tier": "wholesale" }, h("td", {}, t("bulkRate")), h("td", {}, `${kg(l.wholesale_min_kg)}+`), h("td", {}, inr(l.wholesale_price) + "/kg"))) : null;
  const m = l.market;
  const mref = !simple() && m && (m.ref || m.platform_avg) ? h("div", { class: "marketbox" }, h("b", {}, t("marketRef")),
    m.platform_avg ? h("div", {}, t("platformAvg", { p: inr(m.platform_avg) }), " ", l.retail_price <= m.platform_avg ? h("span", { class: "save" }, "✓ " + t("belowAvg")) : null) : null,
    m.ref ? h("div", {}, t("mandiLine", { p: inr(m.ref.price), s: m.ref.state || "", d: m.ref.date }), m.ref.demo ? h("span", { class: "tag" }, t("demoData")) : null) : null) : null;
  const spec = (k, v) => (v == null || v === "" ? null : h("tr", {}, h("td", {}, k), h("td", {}, v)));
  const specs = h("table", { class: "specs" }, spec(t("variety"), l.variety), spec(t("grade"), l.grade), spec(t("harvest"), l.harvest_year),
    spec(t("moisture"), l.moisture_pct != null ? l.moisture_pct + " %" : null), spec(t("broken"), l.broken_pct != null ? l.broken_pct + " %" : null),
    spec(t("grainLen"), l.grain_length_mm != null ? l.grain_length_mm + " mm" : null), spec(t("minOrder"), kg(l.min_order_kg)), spec(t("inStock"), kg(l.stock_kg)),
    spec(t("gst"), l.gst_rate ? l.gst_rate + "% (" + t("taxInvoice") + ")" : t("gstNone")), spec(t("shipsFrom"), [l.city, l.state].filter(Boolean).join(", ")));

  const buybox = own ? h("div", { class: "card buybox" }, t("yourOwnProduct"), h("p", {}, h("a", { class: "btn", href: "#/sell/product/" + id }, t("edit")))) : h("div", { class: "card buybox" },
    h("label", {}, t("quantityKg")), h("div", { class: "row" }, h("div", { class: "qty" }, h("button", { onclick: () => { qIn.value = Math.max(l.min_order_kg, (parseFloat(qIn.value) || 0) - 5); refresh(); } }, "−"), qIn,
      h("button", { onclick: () => { qIn.value = Math.min(l.stock_kg, (parseFloat(qIn.value) || 0) + 5); refresh(); } }, "+")), h("span", { class: "mute" }, "kg")),
    chips, unit, total,
    h("div", { class: "small mute", style: "margin-top:4px" }, t("deliverTo")), h("div", { class: "row" }, cityIn, stIn), est,
    h("div", { class: "row", style: "margin-top:12px" }, h("button", { class: "btn cart grow", onclick: buy(false) }, "" + t("addToCart")), h("button", { class: "btn buy grow", onclick: buyNow }, t("buyNow"))),
    l.sample_kg > 0 && !simple() ? h("button", { class: "btn ghost block", style: "margin-top:8px", onclick: buy(true) }, "" + t("orderSample", { n: kg(l.sample_kg) })) : null,
    h("div", { class: "row", style: "margin-top:8px" },
      h("button", { class: "btn ghost sm grow", onclick: () => { if (requireLogin("#/p/" + id)) modalChat(l); } }, "" + (simple() ? t("chatSeller") : t("chatOffer"))),
      simple() ? null : h("button", { class: "btn ghost sm grow", onclick: () => { if (requireLogin("#/p/" + id)) modalSubscribe(l, qIn.value, cityIn.value, stIn.value); } }, "" + t("subscribe"))),
    h("div", { class: "small mute", style: "margin-top:10px" }, "" + t("escrowNote", { days: state.meta.auto_confirm_days })));

  const trendBlock = !simple() && tr && (tr.weekly.length >= 2 || tr.mandi.length >= 2) ? h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, t("priceTrend", { v: l.variety })), priceChart(tr), h("p", { class: "small" }, h("a", { href: "#/prices?variety=" + encodeURIComponent(l.variety) }, t("morePrices") + " →"))) : null;

  $app.replaceChildren(
    h("div", { class: "crumbs" }, h("a", { href: "#/" }, t("home")), " › ", h("a", { href: "#/search?variety=" + encodeURIComponent(l.variety) }, l.variety), " › ", l.title),
    h("div", { class: "pp" },
      h("div", {}, h("div", { class: "pimg" }, pic(l), l.promoted ? h("span", { class: "ribbon spons" }, t("sponsored")) : null)),
      h("div", {}, h("h1", {}, l.title), stars(l.avg_rating, l.review_count, true),
        h("div", { class: "price-big" }, inr(l.retail_price), h("small", {}, " / kg")), tiers,
        h("div", { class: "tags" }, l.sample_kg > 0 && !simple() ? h("span", { class: "tag blue" }, "" + t("sampleAvail")) : null, l.gst_rate ? h("span", { class: "tag" }, "GST " + l.gst_rate + "%") : null,
          l.has_lab ? h("a", { class: "tag gold", href: `/api/listings/${id}/lab`, target: "_blank", rel: "noopener" }, "" + t("labReport")) : null),
        mref,
        h("a", { class: "sellerbox", href: "/s/" + l.seller_id }, h("div", { class: "avatar" }, l.seller.name[0]),
          h("div", {}, h("b", {}, l.seller.name, " ", badge(l.seller.verified)), h("div", {}, relBadges(l.seller)), h("div", { class: "small mute" }, roleLabel(l.seller.role), " · ", [l.seller.city, l.seller.state].filter(Boolean).join(", ")),
            stars(l.seller.rating, l.seller.reviews))),
        l.description ? h("p", {}, l.description) : null),
      buybox),
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, t("specs")), specs),
    trendBlock,
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, t("reviews")), reviewsBlock(rv)));
  refresh();
};

function reviewsBlock(rv) {
  if (!rv.total) return h("div", { class: "mute" }, t("noReviewsYet"));
  return h("div", { class: "revwrap" },
    h("div", { class: "revsum" }, h("div", { class: "bigstar" }, "★ " + rv.average), h("div", { class: "mute small" }, t("nReviews", { n: rv.total })),
      hbars([5, 4, 3, 2, 1].map((i) => ({ label: i + " ★", value: rv.counts[i] || 0 })), (v) => String(v))),
    revList(rv.reviews));
}
function revList(all) {                                   // show 5 first; the rest on request
  const box = h("div", { class: "revlist" });
  const draw = (n) => box.replaceChildren(all.slice(0, n).map((r) => h("div", { class: "rev" },
    h("div", {}, h("b", {}, "★".repeat(r.rating) + "☆".repeat(5 - r.rating)), " ", h("span", { class: "mute small" }, `${r.buyer} · ${when(r.created_at)}`)),
    r.body ? h("div", {}, r.body) : null,
    r.seller_reply ? h("div", { class: "reply" }, h("b", {}, t("sellerReply") + ": "), r.seller_reply) : null)),
    all.length > n ? h("button", { class: "btn ghost sm", onclick: () => draw(all.length) }, t("showAllReviews", { n: all.length })) : null);
  draw(5);
  return box;
}

function priceChart(tr) {
  const ws = tr.weekly.map((w) => ({ t: new Date(w.week + "T00:00:00").getTime(), v: w.avg }));
  const ms = tr.mandi.map((w) => ({ t: new Date(w.date + "T00:00:00").getTime(), v: w.price }));
  const series = [ws.length ? { name: t("riceHubAvg"), color: "var(--series-1)", points: ws } : null, ms.length ? { name: t("mandiRef") + (tr.demo ? " (" + t("demoData") + ")" : ""), color: "var(--series-2)", points: ms } : null].filter(Boolean);
  return lineChart({ series, aria: t("priceTrend", { v: tr.variety }), format: (v) => inr(v) + "/kg", yLabel: t("perKg") });
}

// ---------------------------------------------------------------- modals on the product page
function addrFields(defaults = {}) {
  citiesDatalist();
  return { address: h("textarea", { rows: 2, placeholder: t("addressPh") }, defaults.address || (state.user && state.user.address) || ""),
           city: h("input", { list: "cities", value: defaults.city || (state.user && state.user.city) || "" }), st: h("input", { list: "states", value: defaults.state || (state.user && state.user.state) || "" }) };
}
function modalSample(l) {
  const a = addrFields(), err = h("div", { class: "err" });
  const pay = selectEl([["online", t("payOnline")], ["cod", t("payCod")]], "online");
  const m = modal(t("orderSample", { n: kg(l.sample_kg) }), h("div", { class: "form" },
    h("p", { class: "mute small" }, t("sampleHelp")), field(t("deliveryAddress"), a.address), h("div", { class: "cols2" }, field(t("city"), a.city), field(t("state"), a.st)), field(t("payment"), pay), err,
    h("button", { class: "btn block", onclick: async () => {
      try { const o = await api("/orders", { method: "POST", body: { listing_id: l.id, qty_kg: l.sample_kg, address: a.address.value, city: a.city.value, state: a.st.value, payment_method: pay.value, sample: true } });
        m.close(); go(pay.value === "online" ? "#/pay?ids=" + o.id : "#/orders"); } catch (e) { err.textContent = e.message; } } }, t("placeSample"))));
}
function modalChat(l) {
  const msg = h("textarea", { rows: 3, placeholder: t("chatPh") }), op = h("input", { type: "number", step: "any", min: "0", placeholder: "₹ / kg" }), oq = h("input", { type: "number", min: l.min_order_kg, placeholder: "kg", value: Math.max(l.min_order_kg, l.wholesale_min_kg || 100) });
  const a = addrFields(), pay = selectEl([["online", t("payOnline")], ["cod", t("payCod")]], "online"), err = h("div", { class: "err" });
  const offerBox = h("details", { class: "offerbox" }, h("summary", {}, "" + t("makeOffer")), h("p", { class: "small mute" }, t("offerHelp", { price: inr(l.retail_price) })),
    h("div", { class: "cols2" }, field(t("yourPrice"), op), field(t("quantityKg"), oq)), field(t("deliveryAddress"), a.address), h("div", { class: "cols2" }, field(t("city"), a.city), field(t("state"), a.st)), field(t("payment"), pay));
  const m = modal(t("chatWith", { n: l.seller.name }), h("div", { class: "form" }, msg, simple() ? null : offerBox, err,
    h("button", { class: "btn block", onclick: async () => {
      try {
        const withOffer = !simple() && offerBox.open;
        const body = msg.value.trim() || (withOffer ? t("offerDefaultMsg") : "");
        const c = await api("/chats", { method: "POST", body: { seller_id: l.seller_id, listing_id: l.id, body } });
        if (withOffer && op.value) await api(`/chats/${c.id}/messages`, { method: "POST", body: { body: "", offer: { price: op.value, qty_kg: oq.value, payment_method: pay.value, address: a.address.value, city: a.city.value, state: a.st.value } } });
        m.close(); go("#/chat/" + c.id);
      } catch (e) { err.textContent = e.message; } } }, t("send"))));
}
function modalSubscribe(l, q0, city0, st0) {
  const q = h("input", { type: "number", min: l.min_order_kg, value: q0 || l.min_order_kg }), f = selectEl([["weekly", t("weekly")], ["monthly", t("monthly")]], "monthly");
  const a = addrFields({ city: city0, state: st0 }), pay = selectEl([["online", t("payOnline")], ["cod", t("payCod")]], "online"), err = h("div", { class: "err" });
  const m = modal(t("subscribeTitle"), h("div", { class: "form" }, h("p", { class: "mute small" }, t("subscribeHelp")), h("div", { class: "cols2" }, field(t("quantityKg"), q), field(t("repeat"), f)),
    field(t("deliveryAddress"), a.address), h("div", { class: "cols2" }, field(t("city"), a.city), field(t("state"), a.st)), field(t("payment"), pay), err,
    h("button", { class: "btn block", onclick: async () => {
      try { await api("/recurring", { method: "POST", body: { listing_id: l.id, qty_kg: q.value, frequency: f.value, address: a.address.value, city: a.city.value, state: a.st.value, payment_method: pay.value } });
        m.close(); toast(t("subscribed")); go("#/recurring"); } catch (e) { err.textContent = e.message; } } }, t("startSubscription"))));
}

// ---------------------------------------------------------------- seller shop page
Views.store = async (p) => {
  const id = +p.parts[1];
  let s;
  try { s = (await api("/sellers/" + id)).seller; } catch { return notFound(t("sellerGone")); }
  const [ls, rv] = await Promise.all([api("/listings?seller_id=" + id), api(`/sellers/${id}/reviews`)]);
  document.title = s.name + " · RiceHub";
  $app.replaceChildren(
    h("div", { class: "card storehead" }, h("div", { class: "avatar" }, s.name[0]),
      h("div", { class: "grow" }, h("h1", { style: "margin:0" }, s.name, " ", badge(s.verified)), h("div", { class: "mute" }, roleLabel(s.role), " · ", [s.city, s.state].filter(Boolean).join(", ")),
        h("div", { class: "row small" }, stars(s.rating, s.reviews), h("span", { class: "mute" }, t("sellerSince", { d: when(s.since) })), h("span", { class: "mute" }, t("completedN", { n: s.completed_orders })))),
      state.user && state.user.id !== s.id ? h("button", { class: "btn ghost", onclick: async () => { if (!requireLogin("#/store/" + id)) return;
        const msg = prompt(t("chatPh")); if (!msg) return; const r = await run(() => api("/chats", { method: "POST", body: { seller_id: s.id, listing_id: 0, body: msg } })); if (r) go("#/chat/" + r.id); } }, "" + t("message")) : null),
    h("section", { class: "shelf" }, h("h2", {}, t("products") + ` (${ls.listings.length})`), ls.listings.length ? grid(ls.listings) : empty("", t("noProducts"))),
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, t("sellerReviews")), reviewsBlock(rv)));
};

// ---------------------------------------------------------------- cart + checkout
async function cartLines() {
  const items = cart.get(), lines = [];
  for (const it of items) {
    try { const l = (await api("/listings/" + it.id)).listing; lines.push({ it, l }); } catch { cart.remove(it.id); }
  }
  return lines;
}
Views.cart = async () => {
  const lines = await cartLines();
  if (!lines.length) return $app.replaceChildren(empty("", t("cartEmpty"), h("a", { class: "btn", href: "#/" }, t("startShopping"))));
  const draw = () => {
    let sum = 0, saved = 0;
    const rows = lines.map(({ it, l }) => {
      const pr = priceFor(l, it.qty), line = pr.unit * it.qty; sum += line; saved += (l.retail_price - pr.unit) * it.qty;
      const q = h("input", { type: "number", min: l.min_order_kg, max: l.stock_kg, step: "any", value: it.qty, onchange: (e) => { const v = parseFloat(e.target.value);
        if (!(v >= l.min_order_kg && v <= l.stock_kg)) { toast(t("qtyRange", { min: kg(l.min_order_kg), max: kg(l.stock_kg) })); e.target.value = it.qty; return; } it.qty = v; cart.setQty(it.id, v); draw(); } });
      return h("div", { class: "citem" }, h("a", { class: "pimg", href: "/p/" + l.id }, pic(l, true)),
        h("div", {}, h("a", { href: "#/p/" + l.id }, h("b", {}, l.title)), h("div", { class: "small mute" }, l.seller.name, " ", badge(l.seller.verified)),
          h("div", {}, inr(pr.unit), "/kg ", pr.tier === "wholesale" ? h("span", { class: "tag gold" }, t("bulkRate")) : null), h("div", { class: "qty", style: "margin-top:6px" }, q, h("span", { class: "mute", style: "padding:0 10px" }, "kg")),
          h("div", {}, h("button", { class: "linkbtn", onclick: () => { cart.remove(it.id); lines.splice(lines.findIndex((x) => x.it.id === it.id), 1); lines.length ? draw() : route(); } }, t("remove")))),
        h("div", { class: "pprice" }, inr(line)));
    });
    $app.replaceChildren(h("div", { class: "cartwrap" }, h("div", { class: "card" }, h("h2", { style: "margin-top:0" }, t("cart") + ` (${lines.length})`), rows),
      h("div", { class: "card" }, h("h3", { style: "margin-top:0" }, t("summary")), h("div", { class: "sumrow" }, h("span", {}, t("items")), h("span", {}, inr(sum))),
        saved > 0 ? h("div", { class: "sumrow save" }, h("span", {}, t("bulkSavings")), h("span", {}, "−" + inr(saved))) : null, h("div", { class: "sumrow" }, h("span", {}, t("delivery")), h("span", { class: "mute" }, t("deliveryCalc"))),
        h("div", { class: "sumrow t" }, h("span", {}, t("total")), h("span", {}, inr(sum))),
        h("p", { class: "small mute" }, t("separateOrders")), h("a", { class: "btn buy block", href: "#/checkout" }, t("checkout")))));
  };
  draw();
};

Views.checkout = async () => {
  if (!requireLogin("#/checkout")) return;
  const lines = await cartLines();
  if (!lines.length) return go("#/cart");
  citiesDatalist();
  const u = state.user;
  const a = addrFields(), note = h("input", { placeholder: t("notePh"), maxlength: 300 }), err = h("div", { class: "err" });
  let pay = "online";
  const payOpt = (v, title, sub) => h("label", { class: "payopt" }, h("input", { type: "radio", name: "pay", value: v, checked: v === pay, onchange: () => { pay = v; applyCode(); } }), h("div", {}, h("b", {}, title), h("div", { class: "small mute" }, sub)));
  const sum = lines.reduce((s, { it, l }) => s + priceFor(l, it.qty).unit * it.qty, 0);
  // An offer code applies to the biggest item in the cart; the server re-checks every rule when the order is placed.
  const big = lines.reduce((m, x) => (priceFor(x.l, x.it.qty).unit * x.it.qty > priceFor(m.l, m.it.qty).unit * m.it.qty ? x : m), lines[0]);
  let applied = null;
  const codeIn = h("input", { placeholder: t("offerCodeQ"), maxlength: 20, style: "text-transform:uppercase", "aria-label": t("offerCodeQ") }), codeMsg = h("div", { class: "small" }), totals = h("div");
  const drawTotals = () => totals.replaceChildren(applied && pay === "online" ? [h("div", { class: "sumrow" }, h("span", {}, t("offerDiscount") + " (" + applied.code + ")"), h("span", { class: "pos" }, "−" + inr(applied.discount))),
    h("div", { class: "sumrow t" }, h("span", {}, t("youPay")), h("span", {}, inr(sum - applied.discount)))] : h("div", { class: "sumrow t" }, h("span", {}, t("total")), h("span", {}, inr(sum))));
  const applyCode = async () => {
    applied = null; codeMsg.className = "small"; codeMsg.textContent = "";
    if (!codeIn.value.trim()) return drawTotals();
    if (pay !== "online") { codeMsg.className = "small err"; codeMsg.textContent = t("offerOnlineOnly"); return drawTotals(); }
    try { applied = await api("/coupons/check", { method: "POST", body: { code: codeIn.value, subtotal: priceFor(big.l, big.it.qty).unit * big.it.qty, payment_method: "online" }, quiet: true }); codeMsg.className = "small pos"; codeMsg.textContent = t("offerApplied", { c: applied.code, a: inr(applied.discount) }); }
    catch (e) { codeMsg.className = "small err"; codeMsg.textContent = e.message; }
    drawTotals();
  };
  const btn = h("button", { class: "btn buy block", onclick: async () => {
    btn.disabled = true; err.textContent = "";
    const made = [], failed = [];
    for (const { it, l } of lines) {
      const withCode = applied && pay === "online" && l.id === big.l.id ? { coupon: applied.code } : {};
      try { const o = await api("/orders", { method: "POST", body: { listing_id: l.id, qty_kg: it.qty, address: a.address.value, city: a.city.value, state: a.st.value, payment_method: pay, note: note.value, ...withCode } }); made.push(o); cart.remove(it.id); }
      catch (e) { failed.push(`${l.title}: ${e.message}`); }
    }
    btn.disabled = false;
    if (failed.length) { err.textContent = failed.join(" · "); if (!made.length) return; }
    if (made.length) go(pay === "online" ? "#/pay?ids=" + made.map((o) => o.id).join(",") : "#/orders");
  } }, t("placeOrder"));
  $app.replaceChildren(h("div", { class: "cartwrap" }, h("div", { class: "card form" }, h("h2", { style: "margin-top:0" }, t("checkout")),
    field(t("deliveryAddress"), a.address), h("div", { class: "cols2" }, field(t("city"), a.city), field(t("state"), a.st)), field(t("noteToSeller"), note),
    h("h3", {}, t("payment")), payOpt("online", t("payOnline"), t("payOnlineSub")), payOpt("cod", t("payCod"), t("payCodSub")),
    h("div", { class: "coderow" }, codeIn, h("button", { type: "button", class: "btn ghost sm", onclick: applyCode }, t("applyCode"))), codeMsg, err, btn),
    h("div", { class: "card" }, h("h3", { style: "margin-top:0" }, t("yourItems")), lines.map(({ it, l }) => h("div", { class: "sumrow" }, h("span", {}, `${l.title} × ${kg(it.qty)}`), h("span", {}, inr(priceFor(l, it.qty).unit * it.qty)))),
      totals, h("p", { class: "small mute" }, "" + t("escrowNote", { days: state.meta.auto_confirm_days })))));
  drawTotals();
};

// ---------------------------------------------------------------- sandbox payment
Views.pay = async (p) => {
  if (!requireLogin(location.hash)) return;
  const ids = (p.params.get("ids") || "").split(",").map(Number).filter(Boolean);
  const orders = (await Promise.all(ids.map((i) => api("/orders/" + i).then((r) => r.order).catch(() => null)))).filter((o) => o && o.payment_status === "unpaid" && o.payment_method === "online");
  if (!orders.length) { toast(t("nothingToPay")); return go("#/orders"); }
  const total = orders.reduce((s, o) => s + (o.payable ?? o.subtotal), 0), fail1 = h("input", { type: "checkbox" }), err = h("div", { class: "err" });
  const live = state.meta.payments === "live";
  const loadCheckout = () => new Promise((ok, no) => {
    if (window.Razorpay) return ok();
    const sc = h("script", { src: "https://checkout.razorpay.com/v1/checkout.js" }); sc.onload = ok; sc.onerror = () => no(new Error(t("checkoutLoadFail"))); document.head.append(sc);
  });
  const payLive = async () => {
    const st = await api("/payments/start", { method: "POST", body: { ids: orders.map((o) => o.id) } });
    await loadCheckout();
    await new Promise((done, stop) => {
      const rz = new window.Razorpay({ key: st.key_id, amount: st.amount, currency: st.currency, order_id: st.order_id, name: "RiceHub", description: t("orderN") + st.ids.map((i) => "#" + i).join(", "),
        prefill: { name: st.name, email: st.email, contact: st.phone || undefined }, theme: { color: "#1f4d3a" },
        config: { display: { blocks: { upi: { name: t("payUpi"), instruments: [{ method: "upi" }] }, other: { name: t("payOther"), instruments: [{ method: "card" }, { method: "netbanking" }, { method: "wallet" }] } }, sequence: ["block.upi", "block.other"], preferences: { show_default_blocks: false } } },
        handler: async (resp) => { try { await api("/payments/verify", { method: "POST", body: resp }); done(); } catch (e) { stop(e); } },
        modal: { ondismiss: () => stop(new Error(t("paymentCancelled"))) } });
      rz.on("payment.failed", (r) => stop(new Error((r.error && r.error.description) || t("paymentFailed"))));
      rz.open();
    });
  };
  const btn = h("button", { class: "btn buy block", onclick: async () => {
    btn.disabled = true; err.textContent = "";
    try {
      if (live) await payLive(); else await api("/orders/pay", { method: "POST", body: { ids: orders.map((o) => o.id), simulate: fail1.checked ? "fail" : null } });
      toast(t("paymentDone")); go("#/orders");
    } catch (e) { err.textContent = e.message; btn.disabled = false; }
  } }, t("payAmount", { a: inr(total) }));
  $app.replaceChildren(h("div", { class: "auth card" }, h("h2", { style: "margin-top:0" }, t("securePayment")),
    live ? null : h("div", { class: "sandbox" }, "" + t("sandboxBanner")),
    orders.map((o) => h("div", { class: "sumrow" }, h("span", {}, `#${o.id} · ${o.listing_title}`), h("span", {}, inr(o.payable ?? o.subtotal)))), h("div", { class: "sumrow t" }, h("span", {}, t("total")), h("span", {}, inr(total))),
    h("p", { class: "small mute" }, "" + t("escrowExplain", { days: state.meta.auto_confirm_days })),
    live ? null : h("label", { class: "chk" }, fail1, t("simulateFail")), err, btn, h("p", { class: "small" }, h("a", { href: "#/orders" }, t("payLater")))));
};

// ---------------------------------------------------------------- price trends page
Views.prices = async (p) => {
  const v = p.params.get("variety") || state.meta.varieties[0];
  const tr = await api("/prices?variety=" + encodeURIComponent(v) + "&days=" + (p.params.get("days") || 90));
  const sel = selectEl(state.meta.varieties, v, { onchange: (e) => go("#/prices?variety=" + encodeURIComponent(e.target.value)) });
  const l = tr.latest;
  $app.replaceChildren(h("div", { class: "hubhead" }, h("h1", { style: "margin:0" }, t("priceTrends")), sel),
    h("div", { class: "card" }, (tr.weekly.length >= 2 || tr.mandi.length >= 2) ? priceChart(tr) : h("div", { class: "mute" }, t("notEnoughData")),
      h("div", { class: "row", style: "margin-top:10px" }, l.platform_avg ? h("span", { class: "tag" }, t("platformAvg", { p: inr(l.platform_avg) })) : null,
        l.ref ? h("span", { class: "tag blue" }, t("mandiLine", { p: inr(l.ref.price), s: l.ref.state || "", d: l.ref.date })) : null),
      h("p", { class: "small mute" }, t("pricesNote"), tr.demo ? " " + t("demoPricesNote") : "")),
    h("p", {}, h("a", { class: "btn", href: "#/search?variety=" + encodeURIComponent(v) }, t("shopVariety", { v }))));
};

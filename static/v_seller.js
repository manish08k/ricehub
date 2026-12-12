"use strict";
/* Seller hub: orders, products, analytics, reviews, wallet, verification, plan. */

const SELL_TABS = [["orders", "orders"], ["products", "products"], ["analytics", "analytics"], ["reviews", "reviews"], ["wallet", "wallet"], ["verify", "verification"], ["plan", "plan"]];

Views.sell = async (p) => {
  if (!requireLogin(location.hash)) return;
  if (!state.user.can_sell) return notFound(t("sellersOnly"));
  const tab = p.parts[1] || "orders";
  if (tab === "product") return productForm(p.parts[2]);
  const shown = SELL_TABS.filter(([k]) => !simple() || ["orders", "products", "wallet", "reviews", "verify"].includes(k));
  const tabs = h("div", { class: "tabs scroll" }, shown.map(([k, label]) => h("a", { href: "#/sell/" + k, class: tab === k ? "on" : "" }, t(k === "wallet" && simple() ? "myMoney" : label))), simple() ? null : h("a", { href: "#/rfq" }, t("openRequests")), h("a", { href: "#/chat" }, t("messages")));
  const u = state.user;
  const head = h("div", { class: "hubhead" }, h("div", {}, h("h1", { style: "margin:0" }, t("sellerHub")), h("div", { class: "mute" }, u.name, " ", badge(u.verified), " · ", t("planName", { n: u.plan_name }))),
    h("div", { class: "row" }, h("a", { class: "btn ghost", href: "#/store/" + u.id }, t("viewMyShop")), h("a", { class: "btn", href: "#/sell/product/new" }, "+ " + t("addProduct"))));
  const out = h("div"); $app.replaceChildren(head, tabs, out);
  const R = { orders: tabOrders, products: tabProducts, analytics: tabAnalytics, reviews: tabReviews, wallet: tabWallet, verify: tabVerify, plan: tabPlan }[tab] || tabOrders;
  await R(out, p);
};

async function tabOrders(out, p) {
  const f = p.params.get("f") || "active";
  const flt = (o) => (f === "active" ? ["placed", "accepted", "shipped"].includes(o.status) : !["placed", "accepted", "shipped"].includes(o.status));
  await ordersPage("seller", (cards, all) => {
    const todo = all.filter((o) => o.status === "placed" && ["held", "cod"].includes(o.payment_status)).length;
    out.replaceChildren(h("div", { class: "sortbar card" }, h("a", { href: "#/sell/orders?f=active", class: f === "active" ? "on" : "" }, t("inProgress")), h("a", { href: "#/sell/orders?f=done", class: f === "done" ? "on" : "" }, t("completed")),
      todo ? h("span", { class: "tag gold" }, t("needAction", { n: todo })) : null), cards);
  }, flt);
}

async function tabProducts(out) {
  const draw = async () => {
    const { listings } = await api("/my/listings");
    out.replaceChildren(listings.length ? listings.map((l) => h("div", { class: "card order" }, h("div", { class: "obody prod" },
      h("div", { class: "pimg thumb" }, pic(l)), h("div", {}, h("a", { href: "#/p/" + l.id }, h("b", {}, l.title)), h("div", { class: "small mute" }, `${l.variety} · ${l.grade}`),
        h("div", {}, inr(l.retail_price), "/kg", l.wholesale_price ? ` · ${inr(l.wholesale_price)}/kg ${t("for")} ${kg(l.wholesale_min_kg)}+` : ""),
        h("div", { class: "small" }, `${t("inStock")}: ${kg(l.stock_kg)} · 👁 ${l.views} ${t("views")}`, l.hidden ? h("span", { class: "status bad", style: "margin-left:6px" }, t("hiddenByAdmin")) : null,
          l.promoted ? h("span", { class: "tag gold", style: "margin-left:6px" }, t("promotedUntil", { d: when(l.promoted_until) })) : null)),
      h("div", { class: "obtns" }, h("a", { class: "btn ghost sm", href: "#/sell/product/" + l.id }, t("edit")), simple() ? null : h("button", { class: "btn cart sm", onclick: () => modalPromote(l, draw) }, "📣 " + t("promote")),
        h("button", { class: "btn ghost sm", onclick: async () => { if (confirm(t("confirmDelete")) && await run(() => api("/listings/" + l.id, { method: "DELETE" }), t("deleted"))) draw(); } }, t("delete")))))) : empty("", t("noProductsSell"), h("a", { class: "btn", href: "#/sell/product/new" }, t("addProduct"))));
  };
  await draw();
}

async function modalPromote(l, reload) {
  const w = await api("/wallet");
  const days = h("input", { type: "number", min: 1, max: 30, value: 7 }), cost = h("div", { class: "statv" }), err = h("div", { class: "err" });
  const upd = () => cost.textContent = inr((parseInt(days.value) || 0) * w.promo_rate);
  days.addEventListener("input", upd); upd();
  const m = modal(t("promote") + ": " + l.title, h("div", { class: "form" }, h("p", { class: "small mute" }, t("promoteHelp", { r: inr(w.promo_rate) })), field(t("days"), days), h("div", {}, t("cost"), cost),
    h("div", { class: "small mute" }, t("walletHas", { a: inr(Math.max(w.earnings, 0) + w.credit) })), err,
    h("button", { class: "btn block", onclick: async () => { try { await api(`/listings/${l.id}/promote`, { method: "POST", body: { days: days.value } }); m.close(); toast(t("promoted")); reload(); } catch (e) { err.textContent = e.message; } } }, t("payPromote"))));
}

// ---------------------------------------------------------------- product form (add / edit)
async function productForm(idArg) {
  const isNew = idArg === "new";
  let l = { variety: state.meta.varieties[0], grade: state.meta.grades[0], min_order_kg: 25, stock_kg: 100, gst_rate: 0, sample_kg: 0, city: state.user.city, state: state.user.state };
  if (!isNew) { const found = (await api("/my/listings")).listings.find((x) => x.id === +idArg); if (!found) return notFound(t("productGone")); l = found; }
  citiesDatalist();
  const v = (x) => (x == null ? "" : x);
  const num = (k, attrs = {}) => h("input", { type: "number", step: "any", min: 0, value: v(l[k]), ...attrs });
  const f = { title: h("input", { value: v(l.title), required: true, maxlength: 100, placeholder: t("titlePh") }), variety: selectEl(state.meta.varieties, l.variety), grade: selectEl(state.meta.grades, l.grade),
    retail: num("retail_price", { required: true }), ws: num("wholesale_price"), wsMin: num("wholesale_min_kg"), min: num("min_order_kg"), stock: num("stock_kg"), year: num("harvest_year", { step: 1, min: 2000 }),
    moist: num("moisture_pct"), broken: num("broken_pct"), glen: num("grain_length_mm"), gst: selectEl([["0", t("gst0")], ["5", t("gst5")]], String(l.gst_rate || 0)), sample: num("sample_kg", { max: 10 }),
    city: h("input", { list: "cities", value: v(l.city) }), st: h("input", { list: "states", value: v(l.state) }), desc: h("textarea", { rows: 3, maxlength: 1000 }, v(l.description)),
    photo: h("input", { type: "file", accept: "image/*" }), lab: h("input", { type: "file", accept: "application/pdf,image/*" }) };
  const prev = h("div", { class: "pimg thumb" }, l.id ? pic(l) : h("div", { class: "ph" }, ""));
  f.photo.addEventListener("change", async () => { if (f.photo.files[0]) { try { const u = await toJpeg(f.photo.files[0]); prev.replaceChildren(h("img", { src: u, alt: "" })); } catch (e) { fail(e); } } });
  const err = h("div", { class: "err" }), btn = h("button", { class: "btn" }, t("save"));
  const form = h("form", { class: "card form", style: "max-width:820px", onsubmit: async (e) => { e.preventDefault(); err.textContent = ""; btn.disabled = true;
    try {
      const body = { title: f.title.value, variety: f.variety.value, grade: f.grade.value, description: f.desc.value, city: f.city.value, state: f.st.value, retail_price: f.retail.value, wholesale_price: f.ws.value || null,
        wholesale_min_kg: f.wsMin.value || null, min_order_kg: f.min.value, stock_kg: f.stock.value, harvest_year: f.year.value || null, moisture_pct: f.moist.value || null, broken_pct: f.broken.value || null,
        grain_length_mm: f.glen.value || null, gst_rate: +f.gst.value, sample_kg: f.sample.value || 0 };
      const id = isNew ? (await api("/listings", { method: "POST", body })).id : (await api("/listings/" + idArg, { method: "PUT", body }), +idArg);
      if (f.photo.files[0]) await api(`/listings/${id}/image`, { method: "POST", body: { data: await toJpeg(f.photo.files[0]), thumb: await toJpeg(f.photo.files[0], 360) } });
      if (f.lab.files[0]) await api(`/listings/${id}/lab`, { method: "POST", body: { data: await fileForUpload(f.lab.files[0]), name: f.lab.files[0].name } });
      toast(t("saved")); go("#/sell/products");
    } catch (x) { err.textContent = x.message; btn.disabled = false; } } },
    h("h2", { style: "margin-top:0" }, isNew ? t("addProduct") : t("editProduct")),
    field(t("productTitle"), f.title), h("div", { class: "cols2" }, field(t("variety"), f.variety), field(t("grade"), f.grade)),
    h("div", { class: "uploader" }, prev, h("div", {}, h("b", {}, t("photo")), f.photo, h("div", { class: "small mute" }, t("photoHint")))),
    h("h3", {}, t("pricing")), h("div", { class: "cols2" }, field(t("retailPrice"), f.retail), field(t("stockKg"), f.stock)), h("div", { class: "cols2" }, field(t("bulkPriceOpt"), f.ws), field(t("bulkMinKg"), f.wsMin)),
    field(t("minOrder") + " (kg)", f.min),
    h("h3", {}, t("qualityDetails")), h("p", { class: "small mute" }, t("qualityHelp")), h("div", { class: "cols2" }, field(t("moisture") + " %", f.moist), field(t("broken") + " %", f.broken)),
    h("div", { class: "cols2" }, field(t("grainLen") + " (mm)", f.glen), field(t("harvest"), f.year)),
    h("div", { class: "uploader" }, h("div", {}, h("b", {}, t("labReport")), f.lab, h("div", { class: "small mute" }, t("labHint") + (l.has_lab ? " " + t("labExists") : "")))),
    h("h3", {}, simple() ? t("tax") : t("tax") + " & " + t("samples")), h("div", { class: "cols2" }, field("GST", f.gst, t("gstHelp")), simple() ? null : field(t("sampleKg"), f.sample, t("sampleKgHint"))),
    h("h3", {}, t("location")), h("div", { class: "cols2" }, field(t("city"), f.city), field(t("state"), f.st)), field(t("description"), f.desc), err,
    h("div", { class: "row" }, btn, h("a", { class: "btn ghost", href: "#/sell/products" }, t("cancel"))));
  $app.replaceChildren(h("div", { class: "crumbs" }, h("a", { href: "#/sell/products" }, t("products")), " › ", isNew ? t("addProduct") : l.title), form);
}

// ---------------------------------------------------------------- analytics
async function tabAnalytics(out, p) {
  const days = +(p.params.get("days") || 30);
  const a = await api("/seller/analytics?days=" + days);
  const range = h("div", { class: "sortbar card" }, [7, 30, 90].map((d) => h("a", { href: "#/sell/analytics?days=" + d, class: d === days ? "on" : "" }, t("lastNDays", { n: d }))));
  const nonEmpty = a.orders > 0;
  const fmtDay = (s, o) => new Date(s + "T00:00:00").toLocaleDateString("en-IN", o);
  out.replaceChildren(range, h("div", { class: "stats" }, stat(t("revenue"), inr(a.revenue)), stat(t("ordersCol"), a.orders), stat(t("riceSold"), kg(a.kg)), stat(t("avgOrder"), inr(a.avg_order)), stat(t("repeatBuyers"), a.repeat_rate + "%", t("repeatSub", { r: a.repeat_buyers, b: a.buyers }))),
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("dailySales")),
      nonEmpty ? barChart({ data: a.daily.map((d) => ({ label: fmtDay(d.date, { day: "numeric", month: "short" }), full: fmtDay(d.date, { weekday: "short", day: "numeric", month: "short", year: "numeric" }), value: d.revenue, sub: t("nOrders", { n: d.orders }) })), aria: t("dailySales"), valueName: t("revenue") })
        : h("div", { class: "mute" }, t("noSalesYet"))),
    h("div", { class: "cols2 wide", style: "margin-top:14px" },
      h("div", { class: "card" }, h("h3", { style: "margin-top:0" }, t("topProducts")), a.top_products.length ? hbars(a.top_products.map((x) => ({ label: x.title, sub: `${kg(x.kg)} · ${t("nOrders", { n: x.orders })}`, value: x.revenue }))) : h("div", { class: "mute" }, t("noSalesYet"))),
      h("div", { class: "card" }, h("h3", { style: "margin-top:0" }, t("topBuyers")), a.top_buyers.length ? hbars(a.top_buyers.map((x) => ({ label: x.name, sub: t("nOrders", { n: x.orders }), value: x.revenue }))) : h("div", { class: "mute" }, t("noSalesYet")))),
    a.low_stock.length ? h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, "" + t("lowStock")), a.low_stock.map((s) => h("div", { class: "sumrow" }, h("a", { href: "#/sell/product/" + s.id }, s.title), h("span", { class: s.out ? "neg" : "" }, s.out ? t("outOfStock") : kg(s.stock_kg))))) : null,
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("viewsToOrders")), a.funnel.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, [t("product"), t("views"), t("ordersCol"), t("conversion")].map((x) => h("th", {}, x)))),
      h("tbody", {}, a.funnel.map((x) => h("tr", {}, h("td", {}, x.title), h("td", {}, x.views), h("td", {}, x.orders), h("td", {}, x.conversion == null ? "—" : x.conversion + "%")))))) : null));
}

// ---------------------------------------------------------------- reviews
async function tabReviews(out) {
  const draw = async () => {
    const rv = await api(`/sellers/${state.user.id}/reviews`);
    out.replaceChildren(h("div", { class: "card" }, reviewsBlock(rv)), rv.reviews.filter((r) => !r.seller_reply).length ? h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("awaitingReply")),
      rv.reviews.filter((r) => !r.seller_reply).map((r) => h("div", { class: "sumrow" }, h("span", {}, `${"★".repeat(r.rating)} ${r.buyer}: ${r.body || "—"}`),
        h("button", { class: "btn ghost sm", onclick: async () => { const x = prompt(t("replyPh")); if (x && await run(() => api(`/reviews/${r.id}/reply`, { method: "POST", body: { reply: x } }), t("saved"))) draw(); } }, t("replyReview"))))) : null);
  };
  await draw();
}

// ---------------------------------------------------------------- wallet
async function tabWallet(out) {
  const draw = async () => { const w = await api("/wallet"); out.replaceChildren(await walletBody(w, draw), h("p", { class: "small mute" }, t("walletNote"))); };
  await draw();
}

// ---------------------------------------------------------------- verification (KYC)
async function tabVerify(out) {
  const k = await api("/kyc");
  const d = k.data || {};
  const F = { legal: h("input", { value: d.legal_name || state.user.name }), type: selectEl(["individual_farmer", "proprietorship", "partnership", "fpo", "company"].map((x) => [x, t("ent_" + x)]), d.entity_type || "individual_farmer"),
    gstin: h("input", { value: d.gstin || state.user.gstin, maxlength: 15 }), fssai: h("input", { value: d.fssai || "", maxlength: 14, inputmode: "numeric" }), holder: h("input", { value: d.bank_holder || "" }),
    ifsc: h("input", { value: d.ifsc || "", maxlength: 11, placeholder: "SBIN0001234" }), acct: h("input", { inputmode: "numeric", autocomplete: "off", placeholder: d.account_last4 ? "•••••" + d.account_last4 : "", maxlength: 18 }), doc: h("input", { type: "file", accept: "application/pdf,image/*" }) };
  const err = h("div", { class: "err" });
  const banner = k.status === "approved" ? h("div", { class: "banner ok" }, "✔ " + t("kycApproved")) : k.status === "pending" ? h("div", { class: "banner" }, "" + t("kycPending"))
    : k.status === "rejected" ? h("div", { class: "banner bad" }, "✖ " + t("kycRejected") + (d.admin_note ? ": " + d.admin_note : "")) : h("div", { class: "banner" }, t("kycIntro"));
  out.replaceChildren(banner, h("form", { class: "card form", style: "max-width:640px;margin-top:14px", onsubmit: async (e) => { e.preventDefault(); err.textContent = "";
    try { if (!F.doc.files[0]) throw new Error(t("attachDoc")); await api("/kyc", { method: "POST", body: { legal_name: F.legal.value, entity_type: F.type.value, gstin: F.gstin.value, fssai: F.fssai.value, bank_holder: F.holder.value, ifsc: F.ifsc.value, account_number: F.acct.value, doc: await fileForUpload(F.doc.files[0]) } });
      toast(t("kycSubmitted")); state.user = (await api("/me")).user; route(); } catch (x) { err.textContent = x.message; } } },
    h("h3", { style: "margin-top:0" }, t("verification")), h("p", { class: "small mute" }, t("kycWhy")), field(t("legalName"), F.legal), h("div", { class: "cols2" }, field(t("businessType"), F.type), field("GSTIN " + t("optional"), F.gstin)),
    field("FSSAI " + t("optional"), F.fssai), h("h3", {}, t("bankDetails")), h("div", { class: "cols2" }, field(t("accountHolder"), F.holder), field("IFSC", F.ifsc)), field(t("accountNumber"), F.acct, t("last4Only")),
    field(t("idDocument"), F.doc, t("idDocHint")), err, h("button", { class: "btn" }, k.status === "none" ? t("submitForReview") : t("resubmit"))));
}

// ---------------------------------------------------------------- plan
async function tabPlan(out) {
  const u = state.user;
  out.replaceChildren(h("p", { class: "mute" }, t("planIntro")), h("div", { class: "plans" }, Object.entries(state.meta.plans).map(([k, pl]) => h("div", { class: "card plan" + (u.plan === k ? " cur" : "") },
    h("h3", { style: "margin-top:0" }, pl.name), h("div", { class: "p" }, pl.price ? inr(pl.price) : t("free"), pl.price ? h("small", { class: "mute" }, " / " + t("month")) : null), h("ul", {}, pl.perks.map((x) => h("li", {}, x))),
    u.plan === k ? h("span", { class: "tag" }, "✔ " + t("currentPlan")) : h("button", { class: "btn block", onclick: async () => { const r = await run(() => api("/plan", { method: "POST", body: { plan: k } }), t("planChanged")); if (r) { state.user = r.user; route(); } } }, t("switchTo", { n: pl.name }))))),
    h("p", { class: "small mute" }, t("planDemoNote")));
}

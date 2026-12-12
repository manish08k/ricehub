"use strict";
/* Admin panel. Reachable only for admin accounts (server enforces it too). */

const ADMIN_TABS = ["overview", "kyc", "disputes", "withdrawals", "users", "listings", "mandi", "outbox", "visibility", "settings", "offers", "homepage"];

Views.admin = async (p) => {
  if (!requireLogin(location.hash)) return;
  if (!state.user.is_admin) return notFound(t("adminOnly"));
  const tab = p.parts[1] || "overview";
  const out = h("div");
  $app.replaceChildren(h("h1", { style: "margin-top:0" }, t("admin")), h("div", { class: "tabs scroll" }, ADMIN_TABS.map((k) => h("a", { href: "#/admin/" + k, class: tab === k ? "on" : "" }, t("adm_" + k)))), out);
  await ({ overview: admOverview, kyc: admKyc, disputes: admDisputes, withdrawals: admWithdrawals, users: admUsers, listings: admListings, mandi: admMandi, outbox: admOutbox, visibility: admVisibility, settings: admSettings, offers: admOffers, homepage: admHomepage }[tab] || admOverview)(out);
};

const tbl = (heads, rows) => h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x) => h("th", {}, x)))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, c)))))));

async function admOverview(out) {
  const o = await api("/admin/overview");
  const todo = [["pending_kyc", "kyc"], ["open_disputes", "disputes"], ["pending_withdrawals", "withdrawals"]];
  out.replaceChildren(h("div", { class: "stats" }, stat(t("users"), o.users, t("sellersN", { n: o.sellers, v: o.verified_sellers })), stat(t("activeListings"), o.listings), stat(t("ordersCol"), o.orders, t("last30", { n: o.orders_30d })),
    stat("GMV (" + t("delivered") + ")", inr(o.gmv), t("last30v", { v: inr(o.gmv_30d) })), stat(t("escrowHeld"), inr(o.escrow_held), t("escrowSub"))),
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("platformRevenue")), h("div", { class: "sumrow" }, h("span", {}, t("saleFees")), h("span", {}, inr(o.revenue.fees))),
      h("div", { class: "sumrow" }, h("span", {}, t("promotionsRev")), h("span", {}, inr(o.revenue.promotions))), h("div", { class: "sumrow" }, h("span", {}, t("referralCost")), h("span", {}, "−" + inr(Math.abs(o.revenue.referral_cost)))),
      h("div", { class: "sumrow t" }, h("span", {}, t("netRevenue")), h("span", {}, inr(o.revenue.net)))),
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("needsAttention")),
      todo.map(([k, tab]) => h("div", { class: "sumrow" }, h("a", { href: "#/admin/" + tab }, t("adm_" + tab)), h("b", { class: o[k] ? "neg" : "mute" }, o[k]))), h("div", { class: "sumrow" }, h("span", {}, t("unpaidOrders")), h("b", {}, o.unpaid_orders)),
      h("div", { class: "sumrow" }, h("span", {}, t("openRfqs")), h("b", {}, o.open_rfqs))));
}

async function admKyc(out) {
  const draw = async () => {
    const { items } = await api("/admin/kyc");
    out.replaceChildren(items.length ? items.map((k) => h("div", { class: "card order" }, h("div", { class: "obody" }, h("div", {},
      h("b", {}, k.legal_name), " ", h("span", { class: "tag" }, t("ent_" + k.entity_type)), h("span", { class: "status" + (k.status === "rejected" ? " bad" : "") }, t("kyc_" + k.status)),
      h("div", { class: "small mute" }, `${k.name} · ${k.email} · ${roleLabel(k.role)} · ${[k.city, k.state].filter(Boolean).join(", ")}`),
      h("div", { class: "small" }, `GSTIN: ${k.gstin || "—"} · FSSAI: ${k.fssai || "—"} · ${t("bank")}: ${k.bank_holder}, ${k.ifsc}, ••••${k.account_last4}`), k.admin_note ? h("div", { class: "small mute" }, k.admin_note) : null, h("div", { class: "small mute" }, whenTime(k.submitted_at))),
      h("div", { class: "obtns" }, h("button", { class: "btn ghost sm", onclick: () => run(() => openProtected(`/admin/kyc/${k.user_id}/doc`)) }, "" + t("viewDoc")),
        k.status === "pending" ? [h("button", { class: "btn sm", onclick: async () => { if (await run(() => api(`/admin/kyc/${k.user_id}/decide`, { method: "POST", body: { decision: "approved" } }), t("approved"))) draw(); } }, t("approve")),
          h("button", { class: "btn danger sm", onclick: async () => { const n = prompt(t("rejectReason")); if (n && await run(() => api(`/admin/kyc/${k.user_id}/decide`, { method: "POST", body: { decision: "rejected", note: n } }), t("rejected"))) draw(); } }, t("reject"))] : null)))) : empty("✔", t("nothingPending")));
  };
  await draw();
}

async function admDisputes(out) {
  const draw = async () => {
    const { items } = await api("/admin/disputes");
    out.replaceChildren(items.length ? items.map((d) => h("div", { class: "card order" }, h("div", { class: "obody" }, h("div", {},
      h("b", {}, `#${d.order_id} · ${d.listing_title}`), " ", h("span", { class: "status" + (d.status === "open" ? " bad" : "") }, d.status === "open" ? t("open") : t("resolved")),
      h("div", { class: "small mute" }, `${d.buyer} → ${d.seller} · ${kg(d.qty_kg)} · ${inr(d.subtotal)} · ${t("pay_" + d.payment_status)}`), h("div", {}, h("b", {}, t("reason_" + d.reason)), ": ", d.details),
      d.seller_response ? h("div", {}, h("b", {}, t("sellerSays") + ": "), d.seller_response) : h("div", { class: "small mute" }, t("noSellerResponse")),
      d.status !== "open" ? h("div", { class: "small" }, `${t("res_" + d.resolution)} — ${d.admin_note}`) : null),
      d.status === "open" ? h("div", { class: "obtns" }, h("button", { class: "btn sm", onclick: () => modalResolve(d, draw) }, t("resolve"))) : null))) : empty("✔", t("nothingPending")));
  };
  await draw();
}
function modalResolve(d, reload) {
  const res = selectEl([["refund", t("res_refund")], ["release", t("res_release")], ["partial", t("res_partial")]], "refund"), amt = h("input", { type: "number", step: "any", min: 0, max: d.subtotal, placeholder: "₹", disabled: true }), note = h("textarea", { rows: 3, placeholder: t("adminNotePh") }), err = h("div", { class: "err" });
  res.addEventListener("change", () => { amt.disabled = res.value !== "partial"; });
  const m = modal(t("resolve") + " #" + d.order_id, h("div", { class: "form" }, h("p", { class: "small mute" }, t("resolveHelp", { a: inr(d.subtotal) })), field(t("decision"), res), field(t("refundAmount"), amt), field(t("note"), note), err,
    h("button", { class: "btn block", onclick: async () => { try { await api(`/admin/disputes/${d.id}/resolve`, { method: "POST", body: { resolution: res.value, refund_amount: amt.value, note: note.value } }); m.close(); toast(t("resolved")); reload(); } catch (e) { err.textContent = e.message; } } }, t("confirm"))));
}

async function admWithdrawals(out) {
  const draw = async () => {
    const { items } = await api("/admin/withdrawals");
    out.replaceChildren(h("p", { class: "small mute" }, t("withdrawAdminNote")), items.length ? tbl([t("date"), t("seller"), t("amount"), t("bank"), t("status"), ""], items.map((w) => [when(w.created_at), `${w.name} (${w.email})`, inr(w.amount),
      w.bank_holder ? `${w.bank_holder}, ${w.ifsc}, ••••${w.account_last4}` : "—", t("wd_" + w.status),
      w.status === "requested" ? h("span", { class: "row" }, h("button", { class: "btn sm", onclick: async () => { if (confirm(t("confirmPaid")) && await run(() => api(`/admin/withdrawals/${w.id}/decide`, { method: "POST", body: { decision: "paid" } }), t("saved"))) draw(); } }, t("markPaid")),
        h("button", { class: "btn ghost sm", onclick: async () => { const n = prompt(t("rejectReason")); if (n !== null && await run(() => api(`/admin/withdrawals/${w.id}/decide`, { method: "POST", body: { decision: "rejected", note: n } }), t("saved"))) draw(); } }, t("reject"))) : (w.note || "")])) : empty("✔", t("nothingPending")));
  };
  await draw();
}

async function admUsers(out) {
  const q = h("input", { type: "search", placeholder: t("searchNameEmail") });
  const body = h("div");
  const draw = async () => {
    const { items } = await api("/admin/users?q=" + encodeURIComponent(q.value));
    body.replaceChildren(tbl([t("name"), "Email", t("role"), t("plan"), t("ordersCol"), ""], items.map((u) => [h("span", {}, u.name, u.verified ? " ✔" : "", u.is_admin ? h("span", { class: "tag" }, "admin") : null, u.suspended ? h("span", { class: "status bad" }, t("suspended")) : null),
      u.email, roleLabel(u.role), u.plan, u.orders, u.is_admin ? "" : h("button", { class: "btn ghost sm", onclick: async () => { if (confirm(u.suspended ? t("confirmUnsuspend") : t("confirmSuspend")) && await run(() => api(`/admin/users/${u.id}/suspend`, { method: "POST", body: { suspend: !u.suspended } }), t("saved"))) draw(); } }, u.suspended ? t("unsuspend") : t("suspend"))])));
  };
  q.addEventListener("input", () => { clearTimeout(q.t); q.t = setTimeout(draw, 250); });
  out.replaceChildren(h("div", { class: "card", style: "margin-bottom:12px" }, q), body); await draw();
}

async function admListings(out) {
  const q = h("input", { type: "search", placeholder: t("searchProduct") }), body = h("div");
  const draw = async () => {
    const { items } = await api("/admin/listings?q=" + encodeURIComponent(q.value));
    body.replaceChildren(tbl([t("product"), t("seller"), t("price"), t("inStock"), ""], items.filter((l) => l.active).map((l) => [h("a", { href: "#/p/" + l.id }, l.title), l.seller, inr(l.retail_price), kg(l.stock_kg),
      h("button", { class: "btn ghost sm", onclick: async () => { if (await run(() => api(`/admin/listings/${l.id}/hide`, { method: "POST", body: { hide: !l.hidden } }), t("saved"))) draw(); } }, l.hidden ? t("unhide") : t("hide"))])));
  };
  q.addEventListener("input", () => { clearTimeout(q.t); q.t = setTimeout(draw, 250); });
  out.replaceChildren(h("div", { class: "card", style: "margin-bottom:12px" }, q), body); await draw();
}

async function admMandi(out) {
  const draw = async () => {
    const { items } = await api("/admin/mandi");
    const f = { v: selectEl(state.meta.varieties), st: h("input", { list: "states" }), p: h("input", { type: "number", step: "any", min: 0, placeholder: "₹ / kg" }), d: h("input", { type: "date", value: new Date().toISOString().slice(0, 10) }), s: h("input", { placeholder: t("sourcePh"), value: "Agmarknet" }) };
    const bulk = h("textarea", { rows: 4, placeholder: "Basmati, Punjab, 92.5, 2026-11-30, Agmarknet" }), err = h("div", { class: "err" });
    citiesDatalist();
    out.replaceChildren(h("div", { class: "card" }, h("h3", { style: "margin-top:0" }, t("addRate")), h("p", { class: "small mute" }, t("mandiHelp")),
      h("div", { class: "row" }, f.v, f.st, f.p, f.d, f.s, h("button", { class: "btn sm", onclick: async () => { if (await run(() => api("/admin/mandi", { method: "POST", body: { rows: [{ variety: f.v.value, state: f.st.value, price_per_kg: f.p.value, rate_date: f.d.value, source: f.s.value }] } }), t("saved"))) draw(); } }, t("add"))),
      h("details", { style: "margin-top:10px" }, h("summary", {}, t("bulkPaste")), h("p", { class: "small mute" }, t("bulkFormat")), bulk, err, h("button", { class: "btn sm", onclick: async () => {
        try { const rows = bulk.value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const [variety, state_, price, date, source] = l.split(",").map((x) => x.trim()); return { variety, state: state_, price_per_kg: price, rate_date: date, source: source || "manual" }; });
          await api("/admin/mandi", { method: "POST", body: { rows } }); toast(t("saved")); draw(); } catch (e) { err.textContent = e.message; } } }, t("addAll")))),
      h("div", { class: "card", style: "margin-top:14px" }, tbl([t("date"), t("variety"), t("state"), t("price"), t("source"), ""], items.slice(0, 60).map((r) => [r.rate_date, r.variety, r.state, inr(r.price_per_kg), r.source + (r.is_demo ? " (demo)" : ""),
        h("button", { class: "linkbtn", onclick: async () => { if (await run(() => api(`/admin/mandi/${r.id}/delete`, { method: "POST", body: {} }))) draw(); } }, t("delete"))]))));
  };
  await draw();
}

async function admOutbox(out) {
  const { items } = await api("/admin/outbox");
  out.replaceChildren(h("div", { class: "banner" }, "" + t("outboxNote")), items.length ? tbl([t("date"), t("channel"), t("to"), t("message"), t("status")], items.map((m) => [whenTime(m.created_at), m.channel, m.to_addr, m.body, m.status])) : empty("", t("nothingYet")));
}

async function admVisibility(out) {
  const d = await api("/admin/traffic");
  const part = (rows) => rows.length ? tbl([t("name"), t("visits")], rows.map((r) => [r.name, r.n])) : h("p", { class: "mute" }, t("noneYet"));
  out.replaceChildren(h("div", { class: "banner" }, "" + t("visibilityNote")),
    h("h3", {}, t("crawlersTitle")), part(d.bots), h("h3", {}, t("sourcesTitle")), part(d.sources));
}

// ---------------------------------------------------------------- owner controls: fees and timings, offers, homepage
async function admSettings(out) {
  const draw = async () => {
    const d = await api("/admin/settings");
    const inputs = {};
    const save = async () => {
      const values = {};
      for (const [k, el] of Object.entries(inputs)) if (el.value !== el.dataset.start) values[k] = el.value;
      if (!Object.keys(values).length) return toast(t("nothingChanged"));
      if (await run(() => api("/admin/settings", { method: "PUT", body: { values } }), t("saved"))) draw();
    };
    out.replaceChildren(h("div", { class: "banner" }, t("settingsNote")),
      d.groups.map((g) => h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, g.name),
        g.items.map((i) => { const el = inputs[i.key] = h("input", { type: "number", step: i.whole ? "1" : "any", min: i.min, max: i.max, value: i.value, "aria-label": i.label }); el.dataset.start = String(i.value);
          return h("div", { class: "setrow" }, h("label", {}, i.label, h("span", { class: "small mute" }, " " + t("standard") + ": " + i.default)), el,
            i.changed ? h("button", { class: "linkbtn", onclick: async () => { if (await run(() => api("/admin/settings/reset", { method: "POST", body: { key: i.key } }), t("saved"))) draw(); } }, t("resetStandard")) : h("span")); }))),
      h("button", { class: "btn", style: "margin-top:14px", onclick: save }, t("saveChanges")),
      h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("recentChanges")),
        d.log.length ? tbl([t("date"), t("name"), t("was"), t("now"), t("by")], d.log.map((r) => [whenTime(r.created_at), r.k, r.old, r.new, r.admin])) : h("p", { class: "mute" }, t("noneYet"))));
  };
  await draw();
}

async function admOffers(out) {
  const draw = async () => {
    const { coupons } = await api("/admin/coupons");
    const f = { code: h("input", { placeholder: "DIWALI10", maxlength: 20, style: "text-transform:uppercase" }), label: h("input", { placeholder: t("offerLabelPh"), maxlength: 60 }),
      kind: selectEl([["percent", t("percentOff")], ["flat", t("flatOff")]], "percent"), value: h("input", { type: "number", min: "0", step: "any", placeholder: t("offerValue") }),
      min: h("input", { type: "number", min: "0", placeholder: t("minOrder") }), cap: h("input", { type: "number", min: "0", placeholder: t("maxDiscount") }),
      starts: h("input", { type: "date" }), ends: h("input", { type: "date" }), uses: h("input", { type: "number", min: "0", placeholder: t("totalUses") }), per: h("input", { type: "number", min: "0", value: "1" }),
      pub: h("input", { type: "checkbox" }) };
    const create = async () => {
      const body = { code: f.code.value, label: f.label.value, kind: f.kind.value, value: f.value.value, min_order: f.min.value, max_discount: f.cap.value, starts: f.starts.value, ends: f.ends.value, max_uses: f.uses.value, per_user: f.per.value, public: f.pub.checked };
      if (await run(() => api("/admin/coupons", { method: "POST", body }), t("saved"))) draw();
    };
    const act = (c, what, label, danger) => h("button", { class: "linkbtn" + (danger ? " neg" : ""), onclick: async () => { if (what === "delete" && !confirm(t("deleteOfferQ", { c: c.code }))) return; if (await run(() => api(`/admin/coupons/${c.code}/${what}`, { method: "POST", body: {} }), t("saved"))) draw(); } }, label);
    out.replaceChildren(h("div", { class: "banner" }, t("offersNote")),
      h("div", { class: "card form" }, h("h3", { style: "margin-top:0" }, t("newOffer")),
        h("div", { class: "cols2" }, field(t("offerCode"), f.code), field(t("offerLabel"), f.label)),
        h("div", { class: "cols2" }, field(t("offerType"), f.kind), field(t("offerValue"), f.value)),
        h("div", { class: "cols2" }, field(t("minOrder"), f.min), field(t("maxDiscount"), f.cap, t("maxDiscountHint"))),
        h("div", { class: "cols2" }, field(t("startDate"), f.starts), field(t("endDate"), f.ends)),
        h("div", { class: "cols2" }, field(t("totalUses"), f.uses, t("zeroUnlimited")), field(t("usesPerPerson"), f.per, t("zeroUnlimited"))),
        h("label", { class: "chk" }, f.pub, t("showOnHome")), h("button", { class: "btn", onclick: create }, t("createOffer"))),
      h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("yourOffers")),
        coupons.length ? tbl([t("offerCode"), t("offer"), t("used"), t("validity"), t("status"), ""], coupons.map((c) => [h("b", {}, c.code), c.text + (c.public ? " · " + t("onHome") : ""), c.used + (c.max_uses ? " / " + c.max_uses : ""),
          (c.starts_at ? when(c.starts_at) : "—") + " → " + (c.ends_at ? when(c.ends_at) : "—"), c.active ? t("live") : t("off"),
          h("span", { class: "row" }, act(c, c.active ? "off" : "on", c.active ? t("switchOff") : t("switchOn")), c.used ? null : act(c, "delete", t("delete"), true))])) : h("p", { class: "mute" }, t("noOffersYet"))));
  };
  await draw();
}

async function admHomepage(out) {
  const d = (await api("/site")).home, { listings } = await api("/listings?limit=40");
  const f = { title: h("input", { maxlength: 90, value: d.hero_title }), sub: h("input", { maxlength: 220, value: d.hero_sub }), ann: h("input", { maxlength: 140, value: d.announcement }), annLink: h("input", { placeholder: "#/search  " + t("or") + "  https://…", value: d.announcement_link }),
    offers: h("input", { type: "checkbox", checked: d.show_offers }) };
  const bn = Array.from({ length: 3 }, (_, i) => { const b = d.banners[i] || {}; return { title: h("input", { maxlength: 50, value: b.title || "" }), text: h("input", { maxlength: 100, value: b.text || "" }), link: h("input", { placeholder: "#/search?type=wholesale", value: b.link || "" }), tone: selectEl([["green", t("toneGreen")], ["gold", t("toneGold")], ["dark", t("toneDark")]], b.tone || "green") }; });
  const picked = new Set(d.featured_ids);
  const save = async () => {
    const home = { hero_title: f.title.value, hero_sub: f.sub.value, announcement: f.ann.value, announcement_link: f.annLink.value, show_offers: f.offers.checked,
      banners: bn.map((b) => ({ title: b.title.value, text: b.text.value, link: b.link.value, tone: b.tone.value })), featured_ids: [...picked] };
    await run(() => api("/admin/site", { method: "PUT", body: { home } }), t("saved"));
  };
  out.replaceChildren(h("div", { class: "banner" }, t("homeNote")),
    h("div", { class: "card form" }, h("h3", { style: "margin-top:0" }, t("topOfHome")), field(t("headline"), f.title, t("leaveBlankStd")), field(t("subline"), f.sub), field(t("announcementBar"), f.ann, t("announceHint")), field(t("announcementLink"), f.annLink),
      h("label", { class: "chk" }, f.offers, t("showLiveOffers"))),
    h("div", { class: "card form", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("banners")), h("p", { class: "small mute" }, t("bannersHint")),
      bn.map((b, i) => h("div", { class: "bnrow" }, h("b", {}, t("bannerN", { n: i + 1 })), h("div", { class: "cols2" }, field(t("title"), b.title), field(t("text"), b.text)), h("div", { class: "cols2" }, field(t("link"), b.link), field(t("colour"), b.tone))))),
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("featuredProducts")), h("p", { class: "small mute" }, t("featuredHint")),
      listings.length ? listings.map((l) => h("label", { class: "chk" }, h("input", { type: "checkbox", checked: picked.has(l.id), onchange: (e) => { if (e.target.checked) { if (picked.size >= 10) { e.target.checked = false; return toast(t("max10")); } picked.add(l.id); } else picked.delete(l.id); } }), `${l.title} · ${inr(l.retail_price)}/kg · ${(l.seller && l.seller.name) || ""}`)) : h("p", { class: "mute" }, t("noneYet"))),
    h("button", { class: "btn", style: "margin-top:14px", onclick: save }, t("saveChanges")), " ", h("a", { class: "btn ghost", href: "#/" }, t("viewHome")));
}

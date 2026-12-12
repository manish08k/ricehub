"use strict";
/* Wholesale trade: requests for quote (RFQ) and chat with price offers. */

const rfqStatus = (s) => h("span", { class: "status" + (["closed"].includes(s) ? " bad" : "") }, t("rfq_" + s));

Views.rfq = async (p) => {
  if (!requireLogin(location.hash)) return;
  const sub = p.parts[1];
  if (sub === "new") return rfqNew();
  if (sub) return rfqDetail(+sub);
  const u = state.user;
  const tab = p.params.get("tab") || (u.can_sell ? "open" : "mine");
  const tabs = h("div", { class: "tabs" }, u.can_sell ? h("a", { href: "#/rfq?tab=open", class: tab === "open" ? "on" : "" }, t("openRequests")) : null, h("a", { href: "#/rfq?tab=mine", class: tab === "mine" ? "on" : "" }, t("myRequests")));
  const head = h("div", { class: "hubhead" }, h("h1", { style: "margin:0" }, t("requests")), h("a", { class: "btn", href: "#/rfq/new" }, "+ " + t("postRequest")));
  const { rfqs } = await api("/rfqs" + (tab === "mine" ? "?mine=1" : ""));
  $app.replaceChildren(head, h("p", { class: "mute" }, t("rfqIntro")), tabs, rfqs.length ? rfqs.map((r) => h("a", { class: "card rfqcard", href: "#/rfq/" + r.id },
    h("div", { class: "row" }, h("b", {}, `${kg(r.qty_kg)} ${r.variety}${r.grade ? " · " + r.grade : ""}`), rfqStatus(r.status), r.recurring !== "none" ? h("span", { class: "tag" }, "" + t(r.recurring)) : null),
    h("div", { class: "small mute" }, [r.city, r.state].filter(Boolean).join(", "), r.deliver_by ? ` · ${t("deliverBy")} ${r.deliver_by}` : "", r.target_price ? ` · ${t("target")} ${inr(r.target_price)}/kg` : "", r.buyer_name ? ` · ${r.buyer_name}` : ""),
    h("div", { class: "small" }, tab === "mine" ? t("quotesN", { n: r.quote_count }) + (r.best_price ? ` · ${t("best")} ${inr(r.best_price)}/kg` : "") : (r.my_quote ? "✔ " + t("youQuoted", { p: inr(r.my_quote.price_per_kg) }) : t("quotesN", { n: r.quote_count }))),
    h("div", { class: "small mute" }, ago(r.created_at)))) : empty("", t("noRequests"), h("a", { class: "btn", href: "#/rfq/new" }, t("postRequest"))));
};

function rfqNew() {
  citiesDatalist();
  const u = state.user;
  const f = { variety: selectEl(state.meta.varieties), grade: selectEl([["", t("any")], ...state.meta.grades]), qty: h("input", { type: "number", min: 1, step: "any", required: true, placeholder: "kg" }),
              target: h("input", { type: "number", min: 0, step: "any", placeholder: "₹ / kg " + t("optional") }), by: h("input", { type: "date" }), rec: selectEl([["none", t("oneTime")], ["weekly", t("weekly")], ["monthly", t("monthly")]]),
              addr: h("textarea", { rows: 2 }, u.address), city: h("input", { list: "cities", value: u.city }), st: h("input", { list: "states", value: u.state }), notes: h("textarea", { rows: 2, placeholder: t("rfqNotesPh") }) };
  const err = h("div", { class: "err" });
  $app.replaceChildren(h("form", { class: "auth card form", style: "max-width:600px", onsubmit: async (e) => { e.preventDefault(); err.textContent = "";
    try { const r = await api("/rfqs", { method: "POST", body: { variety: f.variety.value, grade: f.grade.value, qty_kg: f.qty.value, target_price: f.target.value, deliver_by: f.by.value, recurring: f.rec.value, address: f.addr.value, city: f.city.value, state: f.st.value, notes: f.notes.value } });
      toast(t("rfqPosted", { n: r.notified })); go("#/rfq/" + r.id); } catch (x) { err.textContent = x.message; } } },
    h("h2", { style: "margin-top:0" }, t("postRequest")), h("p", { class: "mute small" }, t("rfqHelp")),
    h("div", { class: "cols2" }, field(t("variety"), f.variety), field(t("grade"), f.grade)), h("div", { class: "cols2" }, field(t("quantityKg"), f.qty), field(t("targetPrice"), f.target)),
    h("div", { class: "cols2" }, field(t("deliverBy"), f.by), field(t("repeat"), f.rec)), field(t("deliveryAddress"), f.addr, t("addrPrivate")), h("div", { class: "cols2" }, field(t("city"), f.city), field(t("state"), f.st)),
    field(t("notes"), f.notes), err, h("button", { class: "btn block" }, t("postRequest"))));
}

async function rfqDetail(id) {
  const draw = async () => {
    let r;
    try { r = (await api("/rfqs/" + id)).rfq; } catch { return notFound(t("requestGone")); }
    const head = h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { style: "margin:0" }, `${kg(r.qty_kg)} ${r.variety}`), rfqStatus(r.status)),
      h("div", { class: "mute" }, [r.grade, [r.city, r.state].filter(Boolean).join(", "), r.deliver_by && `${t("deliverBy")} ${r.deliver_by}`, r.target_price && `${t("target")} ${inr(r.target_price)}/kg`, r.recurring !== "none" && "" + t(r.recurring)].filter(Boolean).join(" · ")),
      r.notes ? h("p", {}, r.notes) : null, h("div", { class: "small mute" }, t("filledN", { a: kg(r.accepted_qty), b: kg(r.qty_kg) })),
      r.is_buyer && r.status === "open" ? h("button", { class: "btn ghost sm", onclick: async () => { if (confirm(t("confirmCloseRfq")) && await run(() => api(`/rfqs/${id}/close`, { method: "POST", body: {} }))) draw(); } }, t("closeRequest")) : null);
    let body;
    if (r.is_buyer) {
      const pay = selectEl([["online", t("payOnline")], ["cod", t("payCod")]], "online");
      body = h("div", {}, h("h3", {}, t("quotes") + ` (${r.quotes.length})`), r.status === "open" && r.quotes.length ? h("div", { class: "row small" }, t("payment") + ":", pay) : null,
        r.quotes.length ? r.quotes.map((q, i) => h("div", { class: "card quote" + (i === 0 && q.status === "pending" ? " best" : "") },
          h("div", { class: "row" }, h("b", {}, inr(q.price_per_kg) + " / kg"), i === 0 && q.status === "pending" ? h("span", { class: "tag gold" }, t("lowestPrice")) : null, h("span", { class: "status" + (q.status === "rejected" ? " bad" : "") }, t("q_" + q.status))),
          h("div", {}, h("a", { href: "#/store/" + q.seller.id }, q.seller.name), " ", badge(q.seller.verified), " ", stars(q.seller.rating, q.seller.reviews), h("span", { class: "small mute" }, ` · ${[q.seller.city, q.seller.state].filter(Boolean).join(", ")} · ${t("completedN", { n: q.seller.completed })}`)),
          h("div", { class: "small" }, `${kg(q.qty_kg)} · ${t("deliveryIn", { d: q.delivery_days })} · ${t("total")} ${inr(q.qty_kg * q.price_per_kg)}`), q.note ? h("div", { class: "small mute" }, q.note) : null,
          q.status === "pending" && r.status === "open" ? h("div", { class: "row", style: "margin-top:8px" },
            h("button", { class: "btn sm", onclick: async () => { const res = await run(() => api(`/quotes/${q.id}/accept`, { method: "POST", body: { payment_method: pay.value } })); if (res) { toast(t("quoteAccepted")); go(pay.value === "online" ? "#/orders" : "#/orders"); } } }, t("acceptQuote")),
            h("button", { class: "btn ghost sm", onclick: async () => { if (await run(() => api(`/quotes/${q.id}/reject`, { method: "POST", body: {} }))) draw(); } }, t("decline"))) : null,
          q.order_id ? h("a", { class: "small", href: "#/orders" }, t("orderN") + "#" + q.order_id) : null)) : h("div", { class: "card mute" }, t("noQuotesYet")));
    } else {
      const mine = r.quotes[0];
      const price = h("input", { type: "number", step: "any", min: 0, value: mine ? mine.price_per_kg : "", required: true }), qty = h("input", { type: "number", min: 1, max: r.qty_kg, step: "any", value: mine ? mine.qty_kg : r.qty_kg }),
            days = h("input", { type: "number", min: 0, max: 90, value: mine ? mine.delivery_days : 5 }), note = h("input", { value: mine ? mine.note : "", placeholder: t("quoteNotePh") }), err = h("div", { class: "err" });
      body = r.status !== "open" ? h("div", { class: "card mute" }, t("rfqClosedNote")) : h("form", { class: "card form", onsubmit: async (e) => { e.preventDefault(); err.textContent = "";
        try { await api(`/rfqs/${id}/quotes`, { method: "POST", body: { price_per_kg: price.value, qty_kg: qty.value, delivery_days: days.value, note: note.value } }); toast(t("quoteSent")); draw(); } catch (x) { err.textContent = x.message; } } },
        h("h3", { style: "margin-top:0" }, mine ? t("updateQuote") : t("sendQuote")), mine ? h("div", { class: "small mute" }, t("q_" + mine.status)) : null,
        h("div", { class: "cols2" }, field(t("pricePerKg"), price), field(t("canSupplyKg"), qty)), h("div", { class: "cols2" }, field(t("deliveryDays"), days), field(t("note"), note)), err, h("button", { class: "btn" }, mine ? t("updateQuote") : t("sendQuote")));
    }
    $app.replaceChildren(h("div", { class: "crumbs" }, h("a", { href: "#/rfq" }, t("requests")), " › #" + id), head, body);
  };
  await draw();
}

// ---------------------------------------------------------------- chat
Views.chat = async (p) => {
  if (!requireLogin(location.hash)) return;
  const cid = +p.parts[1];
  if (cid) return chatThread(cid);
  const { chats } = await api("/chats");
  $app.replaceChildren(h("h1", { style: "margin-top:0" }, t("messages")), chats.length ? h("div", { class: "card", style: "padding:0" }, chats.map((c) => h("a", { class: "chatrow", href: "#/chat/" + c.id },
    h("div", { class: "avatar" }, (c.other_name || "?")[0]), h("div", { class: "grow" }, h("b", {}, c.other_name), c.listing_title ? h("span", { class: "mute small" }, " · " + c.listing_title) : null,
      h("div", { class: "small mute clip" }, c.last_kind === "offer" ? "" + t("offer") : (c.last_body || ""))), h("div", { class: "small mute" }, ago(c.last_at)), c.unread ? h("span", { class: "badge inl" }, c.unread) : null)))
    : empty("", t("noChats")));
};

async function chatThread(cid) {
  let data;
  try { data = await api("/chats/" + cid); } catch { return notFound(t("chatGone")); }
  const draw = (d) => {
    const cv = d.conversation, me = d.me;
    const box = h("div", { class: "msgs", tabindex: "0", "aria-live": "polite" }, d.messages.map((m) => {
      if (m.kind === "system") return h("div", { class: "msg sys" }, m.body);
      const mine = m.sender_id === me;
      if (m.kind === "offer") return h("div", { class: "msg offer " + (mine ? "me" : "them") }, h("b", {}, "" + t("offer")), h("div", { class: "statv" }, `${kg(m.offer_qty)} × ${inr(m.offer_price)}`),
        h("div", { class: "small" }, `${t("total")} ${inr(m.offer_qty * m.offer_price)} · ${m.offer_pay === "cod" ? t("payCod") : t("payOnline")}`), m.body ? h("div", {}, m.body) : null,
        h("div", { class: "small mute" }, t("os_" + m.offer_status), " · ", ago(m.created_at)),
        m.offer_status === "pending" && cv.is_seller ? h("div", { class: "row" }, h("button", { class: "btn sm", onclick: async () => { const r = await run(() => api(`/messages/${m.id}/respond`, { method: "POST", body: { accept: true } }), t("offerAccepted")); if (r) refresh(); } }, t("accept")),
          h("button", { class: "btn ghost sm", onclick: async () => { if (await run(() => api(`/messages/${m.id}/respond`, { method: "POST", body: { accept: false } }))) refresh(); } }, t("decline"))) : null,
        m.offer_status === "pending" && mine ? h("button", { class: "btn ghost sm", onclick: async () => { if (await run(() => api(`/messages/${m.id}/withdraw`, { method: "POST", body: {} }))) refresh(); } }, t("withdraw")) : null,
        m.order_id ? h("a", { class: "small", href: "#/orders" }, t("orderN") + "#" + m.order_id) : null);
      return h("div", { class: "msg " + (mine ? "me" : "them") }, m.body, h("div", { class: "small mute" }, ago(m.created_at)));
    }));
    const inp = h("input", { placeholder: t("typeMessage"), maxlength: 1000, "aria-label": t("typeMessage") });
    const form = h("form", { class: "row chatform", onsubmit: async (e) => { e.preventDefault(); if (!inp.value.trim()) return; const v = inp.value; inp.value = ""; if (!(await run(() => api(`/chats/${cid}/messages`, { method: "POST", body: { body: v } })))) inp.value = v; else refresh(); } },
      inp, h("button", { class: "btn" }, t("send")));
    $app.replaceChildren(h("div", { class: "crumbs" }, h("a", { href: "#/chat" }, t("messages")), " › ", cv.other.name),
      h("div", { class: "card chat" }, h("div", { class: "chathead" }, h("div", { class: "avatar" }, cv.other.name[0]), h("div", {}, h("b", {}, cv.other.name, " ", badge(cv.other.verified)), cv.listing ? h("div", { class: "small" }, h("a", { href: "#/p/" + cv.listing.id }, cv.listing.title)) : null)),
        box, form), h("div", { class: "small mute", style: "margin-top:8px" }, t("offerNote", { h: 48 })));
    box.scrollTop = box.scrollHeight;
  };
  async function refresh() { try { draw(await api("/chats/" + cid)); pollUnread(); } catch { /* ignore */ } }
  draw(data); pollUnread();
  state.timer = setInterval(() => { const a = document.activeElement; if (!(a && a.tagName === "INPUT" && a.value)) refresh(); }, 8000);
}

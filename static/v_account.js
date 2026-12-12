"use strict";
/* Accounts, orders (buyer and seller views share one card), subscriptions, wallet. */

// ---------------------------------------------------------------- login / register
function afterAuth() { const n = sessionStorage.getItem("rh_next"); sessionStorage.removeItem("rh_next"); go(n || "#/"); }
// Main entry: mobile number + one-time code. Same screen signs up new people and signs in returning ones.
Views.login = async (p) => {
  if (p.params.get("mode") === "email") return emailLogin();
  const sellSide = ["farmer", "fpo", "miller"], buySide = ["retailer", "restaurant", "household"];
  let phone = "", devCode = "", role = p.params.get("role") === "sell" ? "farmer" : "retailer", resendTimer;
  const box = h("div"), err = h("div", { class: "err", role: "alert" });
  const finish = (r) => { setSession(r.token, r.user); toast(t("welcome", { n: r.user.name.split(" ")[0] })); sessionStorage.setItem("rh_next", sessionStorage.getItem("rh_next") || (r.new && r.user.can_sell ? "#/sell/products" : "#/")); afterAuth(); };
  const step1 = () => {
    clearInterval(resendTimer); err.textContent = "";
    const inp = h("input", { type: "tel", inputmode: "numeric", autocomplete: "tel-national", maxlength: 12, placeholder: "98450 12345", value: phone, "aria-label": t("mobileNumber") });
    const send = async () => { err.textContent = ""; btn.disabled = true;
      try { const r = await api("/otp/request", { method: "POST", body: { phone: inp.value }, quiet: true }); phone = inp.value; devCode = r.dev_code || ""; step2(r.resend_in || 30); } catch (e) { err.textContent = e.message; btn.disabled = false; } };
    const btn = h("button", { class: "btn block", onclick: send }, t("sendCode"));
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
    box.replaceChildren(h("label", {}, t("enterMobile")), h("div", { class: "phonebox" }, h("span", {}, "+91"), inp), err, btn);
    inp.focus();
  };
  const step2 = (wait) => {
    err.textContent = ""; let needProfile = false, name = "", city = "";
    const code = h("input", { inputmode: "numeric", autocomplete: "one-time-code", maxlength: 6, placeholder: "••••••", class: "otpin", "aria-label": t("code") });
    const profile = h("div", { hidden: true, class: "form" });
    const drawProfile = () => {
      const nameIn = h("input", { value: name, placeholder: t("yourName"), oninput: (e) => (name = e.target.value) }), cityIn = h("input", { list: "cities", value: city, placeholder: t("city"), oninput: (e) => (city = e.target.value) });
      citiesDatalist();
      profile.replaceChildren(h("h3", { style: "margin:10px 0 4px" }, t("tellAboutYou")), nameIn,
        h("div", { class: "roles two" }, [["farmer", t("sellRice")], ["retailer", t("buyRice")]].map(([r, label]) => h("div", { class: "rolecard" + ((sellSide.includes(role) ? "farmer" : "retailer") === r ? " on" : ""), role: "radio", tabindex: "0",
          onclick: () => { role = r; drawProfile(); }, onkeydown: (e) => { if (e.key === "Enter") { role = r; drawProfile(); } } }, h("b", {}, label)))),
        sellSide.includes(role) ? field(t("iAm"), selectEl(sellSide.map((r) => [r, roleLabel(r)]), role, { onchange: (e) => (role = e.target.value) })) : field(t("iAm"), selectEl(buySide.map((r) => [r, roleLabel(r)]), role, { onchange: (e) => (role = e.target.value) })), cityIn);
      profile.hidden = false;
    };
    const verify = async () => { err.textContent = ""; btn.disabled = true;
      try {
        const body = { phone, code: code.value.trim(), lang: state.lang, ref: sessionStorage.getItem("rh_ref") || "" };
        if (needProfile) Object.assign(body, { name, role, city });
        const r = await api("/otp/verify", { method: "POST", body, quiet: true });
        if (r.need_profile) { needProfile = true; if (!name) { drawProfile(); btn.disabled = false; return; } }
        else return finish(r);
      } catch (e) { err.textContent = e.message; }
      btn.disabled = false; };
    const btn = h("button", { class: "btn block", onclick: verify }, t("verify"));
    const resend = h("button", { class: "linkbtn", disabled: true, onclick: step1Resend }, "");
    async function step1Resend() { try { const r = await api("/otp/request", { method: "POST", body: { phone }, quiet: true }); devCode = r.dev_code || ""; toast(t("codeSent")); tick(r.resend_in || 30); } catch (e) { err.textContent = e.message; } }
    const tick = (s) => { clearInterval(resendTimer); resend.disabled = true; const run = () => { resend.textContent = s > 0 ? t("resendIn", { s }) : t("resendCode"); resend.disabled = s > 0; s--; if (s < -1) clearInterval(resendTimer); }; run(); resendTimer = setInterval(run, 1000); };
    code.addEventListener("keydown", (e) => { if (e.key === "Enter") verify(); });
    box.replaceChildren(h("label", {}, t("enterCode", { p: "+91 " + phone })), code, devCode ? h("div", { class: "demobox small" }, "" + t("demoCodeNote", { c: devCode })) : null, profile, err, btn,
      h("div", { class: "row small", style: "margin-top:6px" }, resend, h("button", { class: "linkbtn", onclick: step1 }, t("changeNumber"))));
    tick(wait); code.focus();
    if (devCode) code.value = "";
  };
  step1();
  $app.replaceChildren(h("div", { class: "auth card form" }, h("h2", { style: "margin-top:0" }, t("loginSignup")), h("p", { class: "mute small", style: "margin-top:0" }, t("loginSub")), box,
    h("p", { class: "small", style: "margin-top:16px" }, h("a", { href: "#/login?mode=email" }, t("useEmail"))),
    state.meta.demo ? h("div", { class: "demobox small" }, h("b", {}, t("demoAccounts")), h("div", {}, t("demoPhoneHint"))) : null));
};

async function emailLogin() {
  const email = h("input", { type: "text", inputmode: "email", autocapitalize: "none", autocomplete: "username", required: true }), pw = h("input", { type: "password", autocomplete: "current-password", required: true }), err = h("div", { class: "err" });
  $app.replaceChildren(h("form", { class: "auth card form", onsubmit: async (e) => { e.preventDefault(); err.textContent = "";
    try { const r = await api("/login", { method: "POST", body: { email: email.value, password: pw.value }, quiet: true }); setSession(r.token, r.user); toast(t("welcome", { n: r.user.name.split(" ")[0] })); afterAuth(); } catch (x) { err.textContent = x.message; } } },
    h("h2", { style: "margin-top:0" }, t("login")), field(t("email"), email), field(t("password"), pw), err, h("button", { class: "btn block" }, t("login")),
    h("p", { class: "small" }, h("a", { href: "#/login" }, t("usePhone")), " · ", h("a", { href: "#/register" }, t("createAccount"))),
    state.meta.demo ? h("div", { class: "demobox small" }, h("b", {}, t("demoAccounts")), h("div", {}, "quick: manish / 1234 (buyer + admin) · buyer: retailer@demo.com · seller: mill@demo.com"), h("div", {}, "admin: admin@demo.com"), h("div", {}, t("demoPw") + ": demo1234")) : null));
}

Views.register = async (p) => {
  let role = p.params.get("role") === "sell" ? "farmer" : "retailer";
  const sellSide = ["farmer", "fpo", "miller"], buySide = ["retailer", "restaurant", "household"];
  const f = { name: h("input", { required: true }), email: h("input", { type: "email", required: true }), pw: h("input", { type: "password", minlength: 8, required: true, autocomplete: "new-password" }),
              phone: h("input", { type: "tel", placeholder: "+91 …" }), city: h("input", { list: "cities" }), st: h("input", { list: "states" }), ref: h("input", { value: p.params.get("ref") || "", placeholder: t("optional") }) };
  citiesDatalist();
  const err = h("div", { class: "err" }), box = h("div");
  const drawRoles = () => box.replaceChildren(h("label", {}, t("iWantTo")),
    h("div", { class: "roles" }, [...sellSide, ...buySide].map((r) => h("div", { class: "rolecard" + (r === role ? " on" : ""), role: "radio", tabindex: "0", "aria-checked": r === role, onclick: () => { role = r; drawRoles(); },
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); role = r; drawRoles(); } } }, h("b", {}, roleLabel(r)), h("span", {}, sellSide.includes(r) ? t("sellRice") : t("buyRice"))))));
  drawRoles();
  $app.replaceChildren(h("form", { class: "auth card form", style: "max-width:520px", onsubmit: async (e) => { e.preventDefault(); err.textContent = "";
    try { const r = await api("/register", { method: "POST", body: { name: f.name.value, email: f.email.value, password: f.pw.value, role, phone: f.phone.value, city: f.city.value, state: f.st.value, lang: state.lang, ref: f.ref.value } });
      setSession(r.token, r.user); toast(t("accountCreated")); sessionStorage.setItem("rh_next", sellSide.includes(role) ? "#/sell/verify" : "#/"); afterAuth(); } catch (x) { err.textContent = x.message; } } },
    h("h2", { style: "margin-top:0" }, t("createAccount")), box, field(t("yourName"), f.name), field(t("email"), f.email), field(t("password"), f.pw, t("pwHint")), field(t("phone"), f.phone),
    h("div", { class: "cols2" }, field(t("city"), f.city), field(t("state"), f.st)), field(t("referralCode"), f.ref, t("referralHint", { a: inr(state.meta.referee_bonus) })), err, h("button", { class: "btn block" }, t("createAccount")),
    h("p", { class: "small" }, t("haveAccount"), " ", h("a", { href: "#/login" }, t("login")))));
};

// ---------------------------------------------------------------- account
Views.account = async () => {
  if (!requireLogin("#/account")) return;
  const u = (await api("/me")).user; state.user = u;
  const ref = await api("/referrals");
  citiesDatalist();
  const f = { name: h("input", { value: u.name }), phone: h("input", { value: u.phone }), city: h("input", { list: "cities", value: u.city }), st: h("input", { list: "states", value: u.state }),
              address: h("textarea", { rows: 2 }, u.address), gstin: h("input", { value: u.gstin, maxlength: 15, placeholder: "22AAAAA0000A1Z5" }), lang: selectEl(state.meta.langs.map((l) => [l, LANG_NAME[l]]), u.lang),
              wa: h("input", { type: "checkbox", checked: u.notify_whatsapp }), sms: h("input", { type: "checkbox", checked: u.notify_sms }) };
  const err = h("div", { class: "err" });
  const link = location.origin + "/#/register?ref=" + ref.code;
  $app.replaceChildren(h("div", { class: "hubhead" }, h("h1", { style: "margin:0" }, t("profile")), h("span", { class: "tag" }, roleLabel(u.role))),
    h("div", { class: "cols2 wide" }, h("form", { class: "card form", onsubmit: async (e) => { e.preventDefault(); err.textContent = "";
      try { const r = await api("/me", { method: "PUT", body: { name: f.name.value, phone: f.phone.value, city: f.city.value, state: f.st.value, address: f.address.value, gstin: f.gstin.value, lang: f.lang.value, notify_whatsapp: f.wa.checked, notify_sms: f.sms.checked } });
        state.user = r.user; if (r.user.lang !== state.lang) setLang(r.user.lang); toast(t("saved")); renderHeader(); } catch (x) { err.textContent = x.message; } } },
      field(t("yourName"), f.name), field(t("phone"), f.phone), h("div", { class: "cols2" }, field(t("city"), f.city), field(t("state"), f.st)), field(t("deliveryAddress"), f.address),
      field("GSTIN " + t("optional"), f.gstin, t("gstinHint")), field(t("language"), f.lang),
      h("h3", {}, t("alerts")), pushCard(false), h("label", { class: "chk" }, f.wa, "WhatsApp"), h("label", { class: "chk" }, f.sms, "SMS"), h("p", { class: "small mute" }, t("alertsNote")), err, h("button", { class: "btn" }, t("save"))),
      h("div", {}, simple() ? null : h("div", { class: "card" }, h("h3", { style: "margin-top:0" }, "" + t("referAndEarn")), h("p", {}, t("referText", { a: inr(ref.referrer_bonus), b: inr(ref.referee_bonus) })),
        h("div", { class: "reflink" }, h("code", {}, link), h("button", { class: "btn sm", onclick: async () => { try { await navigator.clipboard.writeText(link); toast(t("copied")); } catch { toast(link); } } }, t("copy"))),
        h("div", { class: "row small mute" }, t("refStats", { j: ref.joined, r: ref.rewarded, e: inr(ref.earned) }))),
        u.can_sell ? h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("seller")), h("p", {}, u.verified ? "✔ " + t("verifiedSeller") : t("notVerified")),
          h("a", { class: "btn ghost", href: "#/sell/verify" }, t("verification")), " ", simple() ? null : h("a", { class: "btn ghost", href: "#/sell/plan" }, t("planName", { n: u.plan_name }))) : null)));
};

// ---------------------------------------------------------------- orders
const STEPS = ["placed", "accepted", "shipped", "delivered"];
function steps(o) {
  const i = STEPS.indexOf(o.status);
  if (i < 0) return h("div", {}, h("span", { class: "status bad" }, statusLabel(o.status)));
  return h("div", { class: "steps" }, STEPS.map((s, k) => h("div", { class: "step" + (k <= i ? " done" : "") }, h("i"), statusLabel(s))));
}
const payLabel = (o) => t("pay_" + o.payment_status);

const helpUrl = (text) => state.meta && state.meta.support_whatsapp ? `https://wa.me/${state.meta.support_whatsapp}?text=${encodeURIComponent(text)}` : null;
function orderCard(o, reload) {
  const seller = o.viewer_is_seller, cp = o.counterparty;
  const act = (fn, ok) => async () => { if (await run(fn, ok)) reload(); };
  const status = (s, extra = {}) => act(() => api(`/orders/${o.id}/status`, { method: "POST", body: { status: s, ...extra } }), t("updated"));
  const btns = [];
  if (!seller) {
    if (o.status === "placed" && o.payment_method === "online" && o.payment_status === "unpaid") btns.push(h("a", { class: "btn buy sm", href: "#/pay?ids=" + o.id }, t("payNow")));
    if (o.status === "placed") btns.push(h("button", { class: "btn ghost sm", onclick: () => confirm(t("confirmCancel")) && status("cancelled")() }, t("cancelOrder")));
    if (o.status === "shipped") {
      btns.push(h("button", { class: "btn sm", disabled: o.dispute && o.dispute.status === "open", onclick: () => confirm(t("confirmReceived")) && status("delivered")() }, "✔ " + t("confirmDelivery")));
      if (!o.dispute) btns.push(h("button", { class: "btn ghost sm danger-t", onclick: () => modalDispute(o, reload) }, t("reportProblem")));
    }
    if (o.can_review) btns.push(h("button", { class: "btn sm cart", onclick: () => modalReview(o, reload) }, "★ " + t("rateOrder")));
    if (o.listing_id && ["delivered"].includes(o.status)) btns.push(h("a", { class: "btn ghost sm", href: "#/p/" + o.listing_id }, t("buyAgain")));
  } else {
    if (o.status === "placed") {
      const ready = o.payment_status === "held" || o.payment_status === "cod";
      btns.push(h("button", { class: "btn sm", disabled: !ready, title: ready ? "" : t("waitPayment"), onclick: status("accepted") }, t("accept")));
      btns.push(h("button", { class: "btn ghost sm", onclick: () => { const r = prompt(t("rejectReason")); if (r !== null) status("rejected", { reason: r })(); } }, t("reject")));
    }
    if (o.status === "accepted") { btns.push(h("button", { class: "btn sm", onclick: () => modalShip(o, reload) }, "" + t("markShipped"))); }
    if (o.status === "shipped" && !(o.dispute && o.dispute.status === "open")) btns.push(h("button", { class: "btn sm", onclick: () => modalCode(o, reload) }, "" + t("enterCode")));
    if (o.status === "accepted" || o.status === "shipped") btns.push(h("button", { class: "btn ghost sm", onclick: act(async () => { const n = prompt(t("trackingPh")); if (!n) throw new Error(t("cancelled")); await api(`/orders/${o.id}/track`, { method: "POST", body: { note: n } }); }, t("updated")) }, "" + t("addUpdate")));
    if (o.status === "accepted") btns.push(h("button", { class: "btn ghost sm", onclick: () => confirm(t("confirmReject")) && status("rejected", { reason: "Seller cancelled" })() }, t("cancelOrder")));
    if (o.dispute && o.dispute.status === "open") btns.push(h("button", { class: "btn sm danger", onclick: () => modalRespond(o, reload) }, t("respondProblem")));
    if (o.review && !o.review.seller_reply) btns.push(h("button", { class: "btn ghost sm", onclick: act(async () => { const r = prompt(t("replyPh")); if (!r) throw new Error(t("cancelled")); await api(`/reviews/${o.review.id}/reply`, { method: "POST", body: { reply: r } }); }, t("saved")) }, t("replyReview")));
  }
  if (helpUrl("RiceHub order #" + o.id)) btns.push(h("a", { class: "btn ghost sm", href: helpUrl("Hi, I need help with RiceHub order #" + o.id), target: "_blank", rel: "noopener" }, "" + t("needHelp")));
  if (o.can_invoice) btns.push(h("button", { class: "btn ghost sm", onclick: () => run(() => openProtected(`/orders/${o.id}/invoice`)) }, "" + t("invoice")));
  const d = o.dispute;
  return h("div", { class: "card order", id: "o" + o.id },
    h("div", { class: "ohead" }, h("div", {}, t("orderN"), h("b", {}, "#" + o.id)), h("div", {}, t("placedOn"), h("b", {}, when(o.created_at))), h("div", {}, t("total"), h("b", {}, inr(o.payable ?? o.subtotal))),
      h("div", {}, seller ? t("buyer") : t("seller"), h("b", {}, cp.name, " ", badge(cp.verified))), h("div", {}, t("payment"), h("b", {}, payLabel(o))),
      o.is_sample ? h("span", { class: "tag blue" }, "" + t("sample")) : null, o.source && o.source !== "cart" ? h("span", { class: "tag" }, t("src_" + o.source)) : null),
    h("div", { class: "obody" }, h("div", {},
      h("div", {}, o.listing_id ? h("a", { href: "#/p/" + o.listing_id }, h("b", {}, o.listing_title)) : h("b", {}, o.listing_title), ` · ${kg(o.qty_kg)} × ${inr(o.unit_price)}`, o.discount ? h("div", { class: "small pos" }, `${t("offerDiscount")} ${o.offer_code}: −${inr(o.discount)}`) : null),
      steps(o),
      !seller && o.delivery_code ? h("div", { class: "codebox" }, h("div", { class: "small mute" }, "" + t("deliveryCode")), h("div", { class: "code", "aria-label": o.delivery_code.split("").join(" ") }, o.delivery_code), h("div", { class: "small" }, t("giveCode"))) : null,
      o.expected_by ? h("div", { class: "small" }, "" + t("arrivesBy", { d: when(o.expected_by) }), " ", o.late ? h("span", { class: "tag warn" }, "" + t("lateTag")) : null) : null,
      o.accept_by ? h("div", { class: "small mute" }, "" + t("acceptBy", { d: whenTime(o.accept_by) })) : null,
      o.ship_by ? h("div", { class: "small mute" }, "" + t("shipBy", { d: when(o.ship_by) })) : null,
      h("div", { class: "small mute" }, "", o.address, o.ship_city ? ` (${[o.ship_city, o.ship_state].filter(Boolean).join(", ")})` : "", cp.phone ? ` · ${cp.phone}` : ""),
      o.distance_km != null ? h("div", { class: "small mute" }, `${o.distance_km} km${o.eta_days != null ? " · " + t("etaDays", { d: o.eta_days }) : ""}${o.carrier || o.tracking_no ? " · " + [o.carrier, o.tracking_no].filter(Boolean).join(" ") : ""}`) : null,
      seller && o.platform_fee != null ? h("div", { class: "small" }, t("yourPayout", { p: inr(o.seller_payout), f: inr(o.platform_fee) })) : null,
      !seller && o.payment_status === "held" && o.status !== "delivered" ? h("div", { class: "small escrow" }, "" + t("heldNote")) : null,
      d ? h("div", { class: "dispute" }, h("b", {}, "" + t("problemReport") + " — " + t("reason_" + d.reason)), h("div", {}, d.details),
        d.photos ? photoRow(d) : null,
        d.reply_by && !seller ? h("div", { class: "small" }, "" + t("replyBy", { d: whenTime(d.reply_by) })) : null,
        d.seller_response ? h("div", {}, h("b", {}, t("sellerSays") + ": "), d.seller_response) : null,
        h("div", { class: "small" }, d.status === "open" ? t("disputeOpenNote") : t("disputeResolved", { r: t("res_" + d.resolution), n: d.admin_note })) ) : null,
      o.review ? h("div", { class: "small" }, "★".repeat(o.review.rating), " ", o.review.body, o.review.seller_reply ? h("div", { class: "reply" }, t("sellerReply") + ": " + o.review.seller_reply) : null) : null,
      h("details", { class: "events" }, h("summary", {}, t("history")), o.events.map((e) => h("div", { class: "small" }, h("span", { class: "mute" }, whenTime(e.created_at) + " · "), h("b", {}, e.title), e.note ? " — " + e.note : "")))),
      h("div", { class: "obtns" }, btns)));
}

const PHOTO_REASONS = ["quality_issue", "short_quantity", "wrong_item"];
function photoRow(d) {   // evidence photos are private, so they are fetched with the login token and shown from memory
  const row = h("div", { class: "evids" });
  for (let i = 1; i <= d.photos; i++) {
    const img = h("img", { alt: t("evidence") + " " + i, width: 72, height: 72 });
    row.append(h("button", { type: "button", class: "evid", onclick: () => run(() => openProtected(`/disputes/${d.id}/photos/${i}`)) }, img));
    api(`/disputes/${d.id}/photos/${i}`, { raw: true, quiet: true }).then((r) => r.blob()).then((b) => { img.src = URL.createObjectURL(b); }).catch(() => {});
  }
  return row;
}
function modalDispute(o, reload) {
  const reason = selectEl(["not_delivered", "quality_issue", "short_quantity", "wrong_item", "other"].map((r) => [r, t("reason_" + r)]), "quality_issue"), det = h("textarea", { rows: 4, placeholder: t("detailsPh") }), err = h("div", { class: "err" });
  const photos = [], strip = h("div", { class: "evids" }), hint = h("div", { class: "small mute" }, t("photoNeeded"));
  const draw = () => strip.replaceChildren(...photos.map((p, i) => h("div", { class: "evid" }, h("img", { src: p, alt: "" }), h("button", { type: "button", "aria-label": t("removePhoto"), onclick: () => { photos.splice(i, 1); draw(); } }, "×"))));
  const pick = h("input", { type: "file", accept: "image/*", capture: "environment", hidden: true, onchange: async (e) => {
    const f = e.target.files[0]; e.target.value = ""; if (!f || photos.length >= 3) return;
    try { photos.push(await toJpeg(f, 900)); draw(); } catch (x) { err.textContent = x.message; } } });
  const sync = () => { hint.hidden = !PHOTO_REASONS.includes(reason.value); }; reason.addEventListener("change", sync); sync();
  const m = modal(t("reportProblem"), h("div", { class: "form" }, h("p", { class: "small mute" }, t("disputeHelp")), field(t("whatWrong"), reason), field(t("details"), det),
    h("div", {}, h("button", { type: "button", class: "btn ghost sm", onclick: () => { if (photos.length < 3) pick.click(); } }, "" + t("addPhotos")), pick, hint, strip), err,
    h("button", { class: "btn danger block", onclick: async () => { try { await api(`/orders/${o.id}/dispute`, { method: "POST", body: { reason: reason.value, details: det.value, photos } }); m.close(); toast(t("reported")); reload(); } catch (e) { err.textContent = e.message; } } }, t("submit"))));
}
function modalCode(o, reload) {
  const code = h("input", { class: "otpin", inputmode: "numeric", maxlength: 4, autocomplete: "one-time-code", placeholder: "• • • •", "aria-label": t("codePh") }), err = h("div", { class: "err" });
  const m = modal(t("enterCode"), h("div", { class: "form" }, h("p", { class: "small mute" }, t("codeAsk")), code, err,
    h("button", { class: "btn block", onclick: async () => { try { await api(`/orders/${o.id}/deliver`, { method: "POST", body: { code: code.value } }); m.close(); toast(t("deliveredOk")); reload(); } catch (e) { err.textContent = e.message; } } }, t("confirm"))));
}
function modalRespond(o, reload) {
  const det = h("textarea", { rows: 4, placeholder: t("yourSide") }), err = h("div", { class: "err" });
  const m = modal(t("respondProblem"), h("div", { class: "form" }, h("p", { class: "small" }, `${t("reason_" + o.dispute.reason)}: ${o.dispute.details}`), det, err,
    h("button", { class: "btn block", onclick: async () => { try { await api(`/disputes/${o.dispute.id}/respond`, { method: "POST", body: { response: det.value } }); m.close(); toast(t("saved")); reload(); } catch (e) { err.textContent = e.message; } } }, t("send"))));
}
function modalReview(o, reload) {
  let r = 5; const body = h("textarea", { rows: 3, placeholder: t("reviewPh") }), err = h("div", { class: "err" }), starRow = h("div", { class: "starpick", role: "radiogroup" });
  const draw = () => starRow.replaceChildren(...[1, 2, 3, 4, 5].map((i) => h("button", { type: "button", role: "radio", "aria-checked": i === r, "aria-label": i + " ★", class: i <= r ? "on" : "", onclick: () => { r = i; draw(); } }, "★")));
  draw();
  const m = modal(t("rateOrder"), h("div", { class: "form" }, h("div", { class: "mute" }, o.listing_title), starRow, body, err,
    h("button", { class: "btn block", onclick: async () => { try { await api(`/orders/${o.id}/review`, { method: "POST", body: { rating: r, body: body.value } }); m.close(); toast(t("thanksReview")); reload(); } catch (e) { err.textContent = e.message; } } }, t("submit"))));
}
function modalShip(o, reload) {
  const car = h("input", { placeholder: t("carrierPh") }), trk = h("input", { placeholder: t("trackingNoPh") }), eta = h("input", { type: "number", min: 0, max: 60, value: o.eta_days != null ? o.eta_days : "" }), err = h("div", { class: "err" });
  const m = modal(t("markShipped"), h("div", { class: "form" }, h("p", { class: "small mute" }, t("shipHelp")), field(t("carrier"), car), field(t("trackingNo"), trk), field(t("deliveryDays"), eta), err,
    h("button", { class: "btn block", onclick: async () => { try { await api(`/orders/${o.id}/status`, { method: "POST", body: { status: "shipped", carrier: car.value, tracking_no: trk.value, eta_days: eta.value } }); m.close(); toast(t("updated")); reload(); } catch (e) { err.textContent = e.message; } } }, t("markShipped"))));
}

async function ordersPage(as, target, filter) {
  const draw = async () => {
    const { orders } = await api("/orders?as=" + as);
    const list = filter ? orders.filter(filter) : orders;
    target(list.length ? list.map((o) => orderCard(o, draw)) : empty("", t("noOrders"), as === "buyer" ? h("a", { class: "btn", href: "#/" }, t("startShopping")) : null), orders);
  };
  await draw();
  state.timer = setInterval(() => { if (!document.querySelector(".overlay")) draw().catch(() => {}); }, 30000);
}
Views.orders = async (p) => {
  if (!requireLogin("#/orders")) return;
  await ordersPage("buyer", (cards) => $app.replaceChildren(h("h1", { style: "margin-top:0" }, t("myOrders")), pushCard(true), cards));
};

// ---------------------------------------------------------------- subscriptions
Views.recurring = async () => {
  if (!requireLogin("#/recurring")) return;
  const draw = async () => {
    const { recurring } = await api("/recurring");
    $app.replaceChildren(h("h1", { style: "margin-top:0" }, t("subscriptions")), h("p", { class: "mute" }, t("subscriptionsHelp")),
      recurring.length ? recurring.map((r) => h("div", { class: "card order" }, h("div", { class: "obody" }, h("div", {},
        h("b", {}, r.title), ` · ${kg(r.qty_kg)} · ${t(r.frequency)}`, h("div", { class: "small mute" }, `${r.counterparty} · ${t("nextOn")} ${r.active ? when(r.next_ts) : "—"} · ${t("runsN", { n: r.runs })} · ${t(r.payment_method === "cod" ? "payCod" : "payOnline")}`),
        h("span", { class: "status" + (r.active ? "" : " bad") }, r.active ? t("active") : t("paused"))),
        h("div", { class: "obtns" }, h("button", { class: "btn ghost sm", onclick: async () => { if (await run(() => api(`/recurring/${r.id}/toggle`, { method: "POST", body: {} }))) draw(); } }, r.active ? t("pause") : t("resume")),
          h("button", { class: "btn ghost sm", onclick: async () => { if (confirm(t("confirmDelete")) && await run(() => api(`/recurring/${r.id}`, { method: "DELETE" }))) draw(); } }, t("delete"))))))
        : empty("", t("noSubscriptions"), h("a", { class: "btn", href: "#/" }, t("startShopping"))));
  };
  await draw();
};

// ---------------------------------------------------------------- wallet (buyers see bonus credit; sellers see earnings, escrow, withdrawals)
async function walletBody(w, reload) {
  const u = state.user;
  const amt = h("input", { type: "number", min: w.min_withdrawal, step: "any", placeholder: "₹", value: Math.floor(w.earnings) >= w.min_withdrawal ? Math.floor(w.earnings) : "" });
  return h("div", {},
    h("div", { class: "stats" }, u.can_sell ? [stat(t("available"), inr(w.earnings)), stat(t("inEscrow"), inr(w.in_escrow), t("inEscrowSub"))] : null, simple() ? null : stat(t("bonusCredit"), inr(w.credit), t("bonusSub"))),
    u.can_sell ? h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("withdraw")),
      w.verified ? h("div", { class: "row" }, amt, h("button", { class: "btn", onclick: async () => { if (await run(() => api("/wallet/withdraw", { method: "POST", body: { amount: amt.value } }), t("withdrawRequested"))) reload(); } }, t("withdraw")))
        : h("div", {}, t("verifyToWithdraw"), " ", h("a", { href: "#/sell/verify" }, t("verification"))),
      h("div", { class: "small mute" }, t("withdrawNote", { m: inr(w.min_withdrawal) })),
      w.withdrawals.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, [t("date"), t("amount"), t("status"), ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, w.withdrawals.map((x) => h("tr", {}, h("td", {}, when(x.created_at)), h("td", {}, inr(x.amount)), h("td", {}, t("wd_" + x.status)), h("td", {}, x.note || "")))))) : null) : null,
    h("div", { class: "card", style: "margin-top:14px" }, h("h3", { style: "margin-top:0" }, t("history")),
      w.ledger.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, [t("date"), t("detailsCol"), t("account"), t("amount")].map((x) => h("th", {}, x)))),
        h("tbody", {}, w.ledger.map((x) => h("tr", {}, h("td", {}, when(x.created_at)), h("td", {}, x.note || x.kind.replaceAll("_", " ")), h("td", {}, t("bucket_" + x.bucket)),
          h("td", { class: x.amount < 0 ? "neg" : "pos" }, (x.amount < 0 ? "−" : "+") + inr(Math.abs(x.amount)))))))) : h("div", { class: "mute" }, t("nothingYet"))));
}
const stat = (label, value, sub) => h("div", { class: "stat card" }, h("div", { class: "mute small" }, label), h("div", { class: "statv" }, value), sub ? h("div", { class: "small mute" }, sub) : null);
Views.wallet = async () => {
  if (!requireLogin("#/wallet")) return;
  const draw = async () => { const w = await api("/wallet"); $app.replaceChildren(h("h1", { style: "margin-top:0" }, t("wallet")), await walletBody(w, draw)); };
  await draw();
};

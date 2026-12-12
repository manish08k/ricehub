"""Order routes: checkout, payment (sandbox or live Razorpay), status flow, tracking, GST invoice, recurring orders."""
import html
import time

from core import R, route, Raw, ApiError, need, num, text, choice, now, notify, PAY_METHODS
import integrations
from core import DELIVERY_CODE_TRIES
from orders_core import (discount_of, payable_of, delivery_code, code_matches, place_order, pay_order, cancel_order, complete_order, add_event, GATEWAY, LIVE)

ORDER_FLOW = {True: {"placed": {"accepted", "rejected"}, "accepted": {"shipped", "rejected"}},    # seller
              False: {"placed": {"cancelled"}, "shipped": {"delivered"}}}                           # buyer


def order_out(c, o, viewer_id):
    is_seller = viewer_id == o["seller_id"]
    d = {k: o[k] for k in o.keys()}
    if not is_seller:
        d.pop("platform_fee"), d.pop("seller_payout")
    other = c.execute("SELECT name, city, state, phone, verified FROM users WHERE id=?", (o["buyer_id"] if is_seller else o["seller_id"],)).fetchone()
    show_phone = is_seller or o["status"] in ("accepted", "shipped", "delivered", "refunded")
    d["counterparty"] = {"id": o["buyer_id"] if is_seller else o["seller_id"], "name": other["name"], "city": other["city"], "state": other["state"],
                         "phone": other["phone"] if show_phone else "", "verified": bool(other["verified"])}
    d["viewer_is_seller"] = is_seller
    d["events"] = [dict(e) for e in c.execute("SELECT title, note, created_at FROM order_events WHERE order_id=? ORDER BY id", (o["id"],)).fetchall()]
    dp = c.execute("SELECT * FROM disputes WHERE order_id=? ORDER BY id DESC LIMIT 1", (o["id"],)).fetchone()
    d["dispute"] = dict(dp) if dp else None
    rv = c.execute("SELECT id, rating, body, seller_reply FROM reviews WHERE order_id=?", (o["id"],)).fetchone()
    d["review"] = dict(rv) if rv else None
    d["expected_by"] = o["shipped_at"] + o["eta_days"] * 86400 if o["status"] == "shipped" and o["shipped_at"] and o["eta_days"] is not None else None
    d["late"] = bool(d["expected_by"] and now() > d["expected_by"] + 86400)
    d["accept_by"] = o["created_at"] + R["accept_hours"] * 3600 if o["status"] == "placed" and o["payment_status"] in ("held", "cod") else None
    d["ship_by"] = o["updated_at"] + R["ship_days"] * 86400 if o["status"] == "accepted" else None
    if o["status"] == "shipped" and o["shipped_at"] and not is_seller:
        d["delivery_code"] = delivery_code(c, o)      # only the buyer ever sees this; the seller must be told it at the door
    if dp:
        d["dispute"]["photos"] = c.execute("SELECT COUNT(*) FROM dispute_photos WHERE dispute_id=?", (dp["id"],)).fetchone()[0]
        d["dispute"]["reply_by"] = dp["created_at"] + R["dispute_reply_hours"] * 3600 if dp["status"] == "open" and not dp["seller_response"] else None
    if not is_seller:
        dr = c.execute("SELECT code, amount FROM order_discounts WHERE order_id=?", (o["id"],)).fetchone()
        d["offer_code"], d["discount"] = (dr["code"], dr["amount"]) if dr else ("", 0)
        d["payable"] = round(o["subtotal"] - d["discount"], 2)
    d["can_invoice"] = o["status"] not in ("rejected", "cancelled")
    d["can_review"] = (not is_seller) and o["status"] == "delivered" and rv is None
    return d


@route("POST", r"/api/orders")
def create_order(ctx):
    u, b = ctx.auth(), ctx.body
    lid = int(num(b.get("listing_id"), "Product", 1, 10**12))
    with ctx.tx():
        l = ctx.c.execute("SELECT * FROM listings WHERE id=?", (lid,)).fetchone()
        need(l, "Product not found", 404)
        res = place_order(ctx.c, u, b.get("qty_kg"), b.get("address"), b.get("payment_method"), listing=l, sample=bool(b.get("sample")),
                          ship_city=b.get("city") or u["city"], ship_state=b.get("state") or u["state"], note=b.get("note"), coupon=b.get("coupon"))
    return res


@route("GET", r"/api/orders")
def list_orders(ctx):
    u = ctx.auth()
    col = "seller_id" if ctx.q.get("as") == "seller" else "buyer_id"
    rows = ctx.c.execute(f"SELECT * FROM orders WHERE {col}=? ORDER BY id DESC LIMIT 200", (u["id"],)).fetchall()
    return {"orders": [order_out(ctx.c, o, u["id"]) for o in rows]}


@route("GET", r"/api/orders/(\d{1,12})")
def get_order(ctx):
    u = ctx.auth()
    o = ctx.c.execute("SELECT * FROM orders WHERE id=?", (ctx.id,)).fetchone()
    need(o and u["id"] in (o["buyer_id"], o["seller_id"]), "Order not found", 404)
    return {"order": order_out(ctx.c, o, u["id"])}


@route("POST", r"/api/orders/pay")
def pay_orders(ctx):
    """Sandbox checkout: pay one or more of your unpaid online orders. body: {ids:[..], simulate:'fail'|null}"""
    u = ctx.auth()
    ids = ctx.body.get("ids")
    need(isinstance(ids, list) and 0 < len(ids) <= 50 and all(isinstance(i, int) for i in ids), "Choose orders to pay")
    total = 0.0
    with ctx.tx():
        for oid in dict.fromkeys(ids):
            o = ctx.c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=?", (oid, u["id"])).fetchone()
            need(o, "Order not found", 404)
            pay_order(ctx.c, o, ctx.body.get("simulate"))
            total += payable_of(ctx.c, o)
    return {"paid": ids, "total": round(total, 2), "provider": GATEWAY.name}


def _payable(ctx, ids, buyer_id):
    """Loads the orders for a live payment and returns (orders, total). All must be this buyer's unpaid online orders."""
    need(isinstance(ids, list) and 0 < len(ids) <= 50 and all(isinstance(i, int) for i in ids), "Choose orders to pay")
    ids = list(dict.fromkeys(ids))
    orders = []
    for oid in ids:
        o = ctx.c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=?", (oid, buyer_id)).fetchone()
        need(o, "Order not found", 404)
        need(o["payment_method"] == "online" and o["status"] == "placed" and o["payment_status"] == "unpaid", "This order cannot be paid now", 409)
        orders.append(o)
    return orders, round(sum(payable_of(ctx.c, o) for o in orders), 2)


def _gateway_call(fn, *a):
    try:
        return fn(*a)
    except integrations.IntegrationError as e:
        raise ApiError(e.status, "The payment provider is not available right now. No money was taken. Please try again.")


@route("POST", r"/api/payments/start")
def payment_start(ctx):
    """Step 1 of live checkout. Creates the provider order on the server for the exact total of these orders."""
    u = ctx.auth()
    need(LIVE, "Online payments are in test mode", 400)
    orders, total = _payable(ctx, ctx.body.get("ids"), u["id"])
    ids = [o["id"] for o in orders]
    rz = _gateway_call(GATEWAY.create_order, total, "rh-" + "-".join(map(str, ids)), {"buyer": str(u["id"]), "orders": ",".join(map(str, ids))})
    return {"provider": GATEWAY.name, "key_id": GATEWAY.key_id, "order_id": rz["id"], "amount": rz["amount"], "currency": "INR", "ids": ids, "name": u["name"], "email": u["email"], "phone": u["phone"]}


def _settle(ctx, rz_order_id, rz_payment_id, buyer_id=None):
    """Confirms with the provider that this payment is real, captured, for the right amount and for these orders, then marks them paid.
    Safe to call twice (browser verify and webhook both do): orders that are already paid are skipped."""
    order = _gateway_call(GATEWAY.fetch_order, rz_order_id)
    pay = _gateway_call(GATEWAY.fetch_payment, rz_payment_id)
    need(pay.get("order_id") == rz_order_id and pay.get("status") == "captured", "Payment not completed", 402)
    notes = order.get("notes") or {}
    ids = [int(x) for x in str(notes.get("orders", "")).split(",") if x.isdigit()]
    need(ids, "Unknown payment", 400)
    paid = []
    with ctx.tx():
        orders = [ctx.c.execute("SELECT * FROM orders WHERE id=?", (i,)).fetchone() for i in ids]
        need(all(orders), "Unknown payment", 400)
        need(all(str(o["buyer_id"]) == str(notes.get("buyer")) for o in orders), "Unknown payment", 400)
        need(buyer_id is None or all(o["buyer_id"] == buyer_id for o in orders), "Order not found", 404)
        total = round(sum(payable_of(ctx.c, o) for o in orders), 2)
        need(order.get("amount") == GATEWAY.paise(total) and pay.get("amount") == GATEWAY.paise(total), "Payment amount does not match", 400)
        for o in orders:
            if o["payment_status"] == "unpaid" and o["status"] == "placed":
                pay_order(ctx.c, o, provider_ref=rz_payment_id)
                paid.append(o["id"])
    return ids, paid


@route("POST", r"/api/payments/verify")
def payment_verify(ctx):
    """Step 2 of live checkout, called by the browser after the provider's window reports success."""
    u = ctx.auth()
    need(LIVE, "Online payments are in test mode", 400)
    b = ctx.body
    oid, pid, sig = (str(b.get("razorpay_order_id") or ""), str(b.get("razorpay_payment_id") or ""), str(b.get("razorpay_signature") or ""))
    need(oid and pid and GATEWAY.verify_signature(oid, pid, sig), "Payment could not be verified", 400)
    ids, paid = _settle(ctx, oid, pid, u["id"])
    return {"paid": ids, "provider": GATEWAY.name}


@route("POST", r"/api/webhooks/razorpay")
def razorpay_webhook(ctx):
    """Safety net: if the buyer closes the tab right after paying, the provider tells us here. Authenticated by signature only."""
    need(LIVE and GATEWAY.verify_webhook(ctx.raw, ctx.headers.get("X-Razorpay-Signature", "")), "Bad signature", 400)
    ev = ctx.body.get("event")
    p = ((ctx.body.get("payload") or {}).get("payment") or {}).get("entity") or {}
    if ev in ("payment.captured", "order.paid") and p.get("id") and p.get("order_id"):
        try:
            _settle(ctx, p["order_id"], p["id"])
        except ApiError:
            pass   # already settled, unknown or mismatching payment: acknowledge so the provider stops retrying
    return {"ok": True}


@route("POST", r"/api/orders/(\d{1,12})/status")
def set_status(ctx):
    u, new = ctx.auth(), ctx.body.get("status")
    with ctx.tx():
        o = ctx.c.execute("SELECT * FROM orders WHERE id=?", (ctx.id,)).fetchone()
        need(o and u["id"] in (o["buyer_id"], o["seller_id"]), "Order not found", 404)
        is_seller = u["id"] == o["seller_id"]
        need(new in ORDER_FLOW[is_seller].get(o["status"], set()), f"You cannot move this order from '{o['status']}' to '{new}'", 409)
        t = now()
        if new == "accepted":
            need(o["payment_status"] in ("held", "cod"), "The buyer has not paid yet. Wait for the payment before accepting.", 409)
            ctx.c.execute("UPDATE orders SET status='accepted', updated_at=? WHERE id=?", (t, o["id"]))
            add_event(ctx.c, o["id"], "Accepted by seller", "", u["id"])
            notify(ctx.c, o["buyer_id"], "order_accepted", f"Order #{o['id']} accepted", "The seller is preparing your rice.", "#/orders")
        elif new == "shipped":
            carrier = text(ctx.body.get("carrier"), "Transporter", 60, False)
            tracking = text(ctx.body.get("tracking_no"), "Tracking or vehicle number", 60, False)
            eta = ctx.body.get("eta_days")
            eta = int(num(eta, "Delivery days", 0, 60)) if eta not in (None, "") else o["eta_days"]
            ctx.c.execute("UPDATE orders SET status='shipped', carrier=?, tracking_no=?, eta_days=?, shipped_at=?, updated_at=? WHERE id=?",
                          (carrier, tracking, eta, t, t, o["id"]))
            add_event(ctx.c, o["id"], "Shipped", " · ".join(x for x in (carrier, tracking) if x), u["id"])
            notify(ctx.c, o["buyer_id"], "order_shipped", f"Order #{o['id']} is on its way",
                   (f"{carrier} {tracking}. " if carrier or tracking else "") + "Confirm when it arrives so the seller gets paid.", "#/orders")
        elif new in ("rejected", "cancelled"):
            cancel_order(ctx.c, o, new, u["id"], text(ctx.body.get("reason"), "Reason", 200, False))
        elif new == "delivered":
            open_dispute = ctx.c.execute("SELECT 1 FROM disputes WHERE order_id=? AND status='open'", (o["id"],)).fetchone()
            need(not open_dispute, "There is an open problem report on this order. It must be resolved first.", 409)
            complete_order(ctx.c, o, u["id"], "Buyer confirmed receipt")
    return {"ok": True, "status": new}


@route("POST", r"/api/orders/(\d{1,12})/deliver")
def deliver_with_code(ctx):
    """Seller completes delivery by typing the 4-digit code the buyer shows at the door. Wrong guesses are limited."""
    u = ctx.seller()
    wrong = None
    with ctx.tx():
        o = ctx.c.execute("SELECT * FROM orders WHERE id=? AND seller_id=?", (ctx.id, u["id"])).fetchone()
        need(o, "Order not found", 404)
        need(o["status"] == "shipped", "This order is not on its way", 409)
        need(not ctx.c.execute("SELECT 1 FROM disputes WHERE order_id=? AND status='open'", (o["id"],)).fetchone(),
             "There is an open problem report on this order", 409)
        t = ctx.c.execute("SELECT n FROM delivery_tries WHERE order_id=?", (o["id"],)).fetchone()
        need(not t or t["n"] < DELIVERY_CODE_TRIES, "Too many wrong codes. Ask the buyer to confirm delivery in the app.", 429)
        if not code_matches(ctx.c, o, ctx.body.get("code")):
            ctx.c.execute("INSERT INTO delivery_tries(order_id,n) VALUES(?,1) ON CONFLICT(order_id) DO UPDATE SET n=n+1", (o["id"],))
            wrong = DELIVERY_CODE_TRIES - (t["n"] if t else 0) - 1     # commit the counter, then report the error
        else:
            complete_order(ctx.c, o, u["id"], "Delivered. The buyer's delivery code was entered")
    if wrong is not None:
        raise ApiError(400, f"That code is not right. {wrong} tries left.")
    return {"ok": True, "status": "delivered"}


@route("POST", r"/api/orders/(\d{1,12})/track")
def add_tracking(ctx):
    u = ctx.seller()
    o = ctx.c.execute("SELECT * FROM orders WHERE id=? AND seller_id=?", (ctx.id, u["id"])).fetchone()
    need(o, "Order not found", 404)
    need(o["status"] in ("accepted", "shipped"), "Tracking updates can be added once the order is accepted", 409)
    note = text(ctx.body.get("note"), "Update", 200)
    add_event(ctx.c, o["id"], "Tracking update", note, u["id"])
    notify(ctx.c, o["buyer_id"], "tracking", f"Order #{o['id']}: {note}", "", "#/orders")
    return {"ok": True}


# ---------------------------------------------------------------- GST invoice / bill of supply
_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
         "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _below_100(n):
    return _ONES[n] if n < 20 else _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")


def _below_1000(n):
    s = (_ONES[n // 100] + " hundred") if n >= 100 else ""
    return (s + (" " if s and n % 100 else "") + (_below_100(n % 100) if n % 100 else "")).strip()


def rupees_in_words(amount):
    rupees, paise = int(amount), int(round((amount - int(amount)) * 100))
    parts = []
    for div, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand")):
        if rupees >= div:
            parts.append(_below_100(rupees // div) + " " + name)
            rupees %= div
    if rupees:
        parts.append(_below_1000(rupees))
    words = " ".join(parts) or "zero"
    out = "Rupees " + words.title() + (f" and {_below_100(paise).title()} Paise" if paise else "") + " Only"
    return out


@route("GET", r"/api/orders/(\d{1,12})/invoice")
def invoice(ctx):
    u = ctx.auth()
    c = ctx.c
    o = c.execute("SELECT * FROM orders WHERE id=?", (ctx.id,)).fetchone()
    need(o and u["id"] in (o["buyer_id"], o["seller_id"]), "Order not found", 404)
    need(o["status"] not in ("rejected", "cancelled"), "No invoice for a cancelled order", 409)
    seller = c.execute("SELECT * FROM users WHERE id=?", (o["seller_id"],)).fetchone()
    buyer = c.execute("SELECT * FROM users WHERE id=?", (o["buyer_id"],)).fetchone()
    kyc = c.execute("SELECT legal_name, gstin FROM kyc WHERE user_id=? AND status='approved'", (seller["id"],)).fetchone()
    seller_name = kyc["legal_name"] if kyc else seller["name"]
    seller_gstin = kyc["gstin"] if kyc else ""
    e = html.escape
    d = time.localtime(o["created_at"])
    fy = d.tm_year if d.tm_mon >= 4 else d.tm_year - 1
    inv_no = f"RH/{fy}-{(fy + 1) % 100:02d}/{o['id']:06d}"
    taxable_invoice = o["gst_rate"] > 0 and bool(seller_gstin)
    total = o["subtotal"]
    rows, kind = "", "BILL OF SUPPLY"
    tax_rows = ""
    if taxable_invoice:
        kind = "TAX INVOICE"
        rate = o["gst_rate"]
        taxable = round(total / (1 + rate / 100), 2)
        tax = round(total - taxable, 2)
        same_state = (seller["state"] or "").strip().lower() == (o["ship_state"] or buyer["state"] or "").strip().lower() and bool(seller["state"])
        if same_state:
            tax_rows = f"<tr><td>CGST @ {rate / 2:g}%</td><td class=r>{tax / 2:,.2f}</td></tr><tr><td>SGST @ {rate / 2:g}%</td><td class=r>{tax - tax / 2:,.2f}</td></tr>"
        else:
            tax_rows = f"<tr><td>IGST @ {rate:g}%</td><td class=r>{tax:,.2f}</td></tr>"
        rows = f"<tr><td>Taxable value</td><td class=r>{taxable:,.2f}</td></tr>" + tax_rows
    disc = discount_of(c, o["id"])
    offer_html = (f'<table style="width:50%;margin-left:auto"><tr><td>Offer discount (paid by RiceHub)</td><td class=r>-{disc:,.2f}</td></tr>'
                  f'<tr class=tot><td>Amount paid by buyer</td><td class=r>{total - disc:,.2f}</td></tr></table>') if disc else ""
    pay_txt = {"held": "Paid online (held in escrow)", "released": "Paid online", "cod": "Cash on delivery", "unpaid": "Payment pending",
               "refunded": "Refunded"}.get(o["payment_status"], o["payment_status"])
    body = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{kind} {e(inv_no)}</title><style>
body{{font:14px/1.5 system-ui,Arial,sans-serif;color:#111;max-width:780px;margin:24px auto;padding:0 16px}}
h1{{font-size:20px;margin:0}} .top{{display:flex;justify-content:space-between;gap:16px;border-bottom:2px solid #111;padding-bottom:10px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}} .box{{border:1px solid #ccc;padding:10px;border-radius:6px}}
table{{width:100%;border-collapse:collapse;margin:8px 0}} th,td{{border:1px solid #ccc;padding:6px 8px;text-align:left}} .r{{text-align:right}}
.tot td{{font-weight:700;background:#f5f5f5}} small,.muted{{color:#555}} button{{padding:8px 16px;margin:12px 0}}
@media print{{button{{display:none}}}}</style></head><body>
<button onclick="window.print()">Print / Save as PDF</button>
<div class=top><div><h1>{kind}</h1><div class=muted>Invoice no. {e(inv_no)}<br>Date: {time.strftime('%d %b %Y', d)}</div></div>
<div style="text-align:right"><b>RiceHub marketplace</b><br><span class=muted>Sold directly by the seller</span></div></div>
<div class=grid><div class=box><b>Seller</b><br>{e(seller_name)}<br>{e(', '.join(x for x in (seller['city'], seller['state']) if x))}<br>
GSTIN: {e(seller_gstin) or 'Not provided'}</div>
<div class=box><b>Buyer</b><br>{e(buyer['name'])}<br>{e(o['address'])}<br>GSTIN: {e(buyer['gstin']) or 'Not provided'}</div></div>
<table><tr><th>Description</th><th>HSN</th><th class=r>Qty (kg)</th><th class=r>Rate (Rs/kg)</th><th class=r>Amount (Rs)</th></tr>
<tr><td>{e(o['listing_title'])}{' (sample)' if o['is_sample'] else ''}</td><td>1006</td><td class=r>{o['qty_kg']:g}</td><td class=r>{o['unit_price']:,.2f}</td><td class=r>{total:,.2f}</td></tr></table>
<table style="width:50%;margin-left:auto">{rows}<tr class=tot><td>Total (incl. all taxes)</td><td class=r>{total:,.2f}</td></tr></table>
{offer_html}<p><b>{e(rupees_in_words(total))}</b></p>
<p class=muted>Order #{o['id']} · {e(pay_txt)}.<br>
{'Prices are inclusive of GST. ' if taxable_invoice else 'Issued as a bill of supply: no GST charged (loose or unbranded rice is generally exempt, or the seller has no GST registration on file). '}
This is a computer generated document based on what the seller entered. Please confirm GST treatment with your tax advisor.</p>
</body></html>"""
    return Raw(body.encode(), "text/html; charset=utf-8",
               {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"})


# ---------------------------------------------------------------- recurring orders
@route("GET", r"/api/recurring")
def list_recurring(ctx):
    u = ctx.auth()
    col = "seller_id" if ctx.q.get("as") == "seller" else "buyer_id"
    rows = ctx.c.execute(f"""SELECT r.*, (SELECT name FROM users WHERE id=r.{'buyer_id' if col == 'seller_id' else 'seller_id'}) AS counterparty
                             FROM recurring r WHERE r.{col}=? ORDER BY r.id DESC""", (u["id"],)).fetchall()
    return {"recurring": [dict(r) for r in rows]}


@route("POST", r"/api/recurring")
def create_recurring(ctx):
    """Repeat an order weekly or monthly. The first order is placed right away."""
    u, b = ctx.auth(), ctx.body
    freq = choice(b.get("frequency"), ("weekly", "monthly"), "frequency")
    pay = choice(b.get("payment_method"), PAY_METHODS, "payment method")
    lid = int(num(b.get("listing_id"), "Product", 1, 10**12))
    with ctx.tx():
        l = ctx.c.execute("SELECT * FROM listings WHERE id=?", (lid,)).fetchone()
        need(l, "Product not found", 404)
        city, state = text(b.get("city") or u["city"], "City", 60, False), text(b.get("state") or u["state"], "State", 60, False)
        res = place_order(ctx.c, u, b.get("qty_kg"), b.get("address"), pay, listing=l, source="recurring", ship_city=city, ship_state=state)
        step = 7 * 86400 if freq == "weekly" else 30 * 86400
        qty = round(float(b["qty_kg"]), 3)
        cur = ctx.c.execute("""INSERT INTO recurring(buyer_id,seller_id,listing_id,title,variety,qty_kg,frequency,next_ts,address,ship_city,ship_state,
                               payment_method,runs,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
                            (u["id"], l["seller_id"], l["id"], l["title"], l["variety"], qty, freq, now() + step, text(b.get("address"), "Address", 300),
                             city, state, pay, now()))
    return {"id": cur.lastrowid, "first_order": res["id"]}


@route("POST", r"/api/recurring/(\d{1,12})/toggle")
def toggle_recurring(ctx):
    u = ctx.auth()
    r = ctx.c.execute("SELECT * FROM recurring WHERE id=? AND buyer_id=?", (ctx.id, u["id"])).fetchone()
    need(r, "Not found", 404)
    new = 0 if r["active"] else 1
    nxt = r["next_ts"] if r["next_ts"] > now() else now() + (7 if r["frequency"] == "weekly" else 30) * 86400
    ctx.c.execute("UPDATE recurring SET active=?, next_ts=? WHERE id=?", (new, nxt, ctx.id))
    return {"active": new}


@route("DELETE", r"/api/recurring/(\d{1,12})")
def delete_recurring(ctx):
    u = ctx.auth()
    cur = ctx.c.execute("DELETE FROM recurring WHERE id=? AND buyer_id=?", (ctx.id, u["id"]))
    need(cur.rowcount, "Not found", 404)
    return {"ok": True}

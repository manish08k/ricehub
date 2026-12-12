"""Order engine: placing orders, escrow, refunds, completion, referral rewards and background jobs.

Money model (all amounts in rupees, tracked in the `ledger` table):
  online order  -> buyer pays            : platform 'escrow' +subtotal             (payment_status = held)
  delivered     -> escrow released       : escrow -subtotal, seller 'earnings' +payout, platform 'revenue' +fee
  cancel/reject -> escrow refunded       : escrow -subtotal                        (payment_status = refunded)
  cash on delivery: no escrow; on delivery the seller's earnings are debited the fee (may go negative until netted off)
"""
import hashlib
import hmac
import secrets
import sys

import geo
from core import (R, PLANS, PAY_METHODS, 
                  ApiError, need, num, text, now, ledger_add, notify, process_outbox, transaction)


# ---------------------------------------------------------------- pricing
def price_for(l, qty):
    """Wholesale price applies once qty reaches the seller's wholesale minimum."""
    if l["wholesale_price"] and l["wholesale_min_kg"] and qty >= l["wholesale_min_kg"]:
        return l["wholesale_price"], "wholesale"
    return l["retail_price"], "retail"


def add_event(c, order_id, title, note="", actor_id=None):
    c.execute("INSERT INTO order_events(order_id,title,note,actor_id,created_at) VALUES(?,?,?,?,?)",
              (order_id, title, note, actor_id, now()))


# ---------------------------------------------------------------- delivery code
def _secret(c):
    r = c.execute("SELECT v FROM meta WHERE k='delivery_secret'").fetchone()
    if not r:
        c.execute("INSERT OR IGNORE INTO meta(k,v) VALUES('delivery_secret',?)", (secrets.token_hex(32),))
        r = c.execute("SELECT v FROM meta WHERE k='delivery_secret'").fetchone()
    return r["v"].encode()


def delivery_code(c, o):
    """4-digit code the BUYER sees once the order ships. The seller must be given it at the door. Derived, so nothing extra is stored."""
    mac = hmac.new(_secret(c), f"{o['id']}:{o['shipped_at']}".encode(), hashlib.sha256).digest()
    return f"{int.from_bytes(mac[:4], 'big') % 10000:04d}"


def code_matches(c, o, given):
    return hmac.compare_digest(delivery_code(c, o), str(given or "").strip())


# ---------------------------------------------------------------- payment gateway (SANDBOX)
class SandboxGateway:
    """Simulated payment gateway. No real money moves. To go live, write a class with the same two methods that calls
    your provider (e.g. Razorpay Orders/Route or Cashfree) and assign it to GATEWAY below. Note: holding customers'
    money for a marketplace normally needs a licensed payment aggregator / nodal or escrow account (Razorpay Route does this)."""
    name = "sandbox"

    def charge(self, amount, order_id, simulate=None):
        if simulate == "fail":
            raise ApiError(402, "Payment failed (simulated). No money was taken. Please try again.")
        return "sbx_" + secrets.token_hex(6)

    def refund(self, provider_ref, amount):
        return "sbx_rf_" + secrets.token_hex(6)


import integrations
import webpush
GATEWAY = integrations.make_gateway() or SandboxGateway()   # RICEHUB_PAYMENTS=razorpay switches to the live gateway
LIVE = GATEWAY.name != "sandbox"



# ---------------------------------------------------------------- placing orders
def place_order(c, buyer, qty, address, pay, *, listing=None, seller_id=None, unit_price=None, title="", variety="",
                source="cart", ship_city="", ship_state="", note="", sample=False, coupon=""):
    """Create an order. Call inside a transaction. All validation happens before any write."""
    need(pay in PAY_METHODS, "Choose a payment method")
    address = text(address, "Delivery address", 300)
    ship_city, ship_state = text(ship_city, "City", 60, False), text(ship_state, "State", 60, False)
    note = text(note, "Note", 300, False)
    qty = round(num(qty, "Quantity", 0.5, 1_000_000), 3)
    gst_rate = 0.0
    if listing is not None:
        need(listing["active"] and not listing["hidden"], "Product not found", 404)
        need(listing["seller_id"] != buyer["id"], "You cannot buy your own product")
        need(qty <= listing["stock_kg"], f"Only {listing['stock_kg']:g} kg in stock")
        if sample:
            need(listing["sample_kg"] > 0, "This seller does not offer samples")
            need(qty <= listing["sample_kg"], f"Samples are limited to {listing['sample_kg']:g} kg")
            prior = c.execute("SELECT 1 FROM orders WHERE buyer_id=? AND listing_id=? AND is_sample=1 AND status NOT IN ('rejected','cancelled')",
                              (buyer["id"], listing["id"])).fetchone()
            need(not prior, "You have already ordered a sample of this product")
            unit, tier = listing["retail_price"], "sample"
        else:
            need(qty >= listing["min_order_kg"], f"Minimum order is {listing['min_order_kg']:g} kg")
            unit, tier = price_for(listing, qty)
        if unit_price is not None:
            unit, tier = unit_price, source
        seller_id, title, variety, gst_rate = listing["seller_id"], listing["title"], listing["variety"], listing["gst_rate"]
        loc_seller = geo.lookup(listing["city"], listing["state"])
    else:
        need(seller_id and unit_price and unit_price > 0, "Missing price or seller")
        unit, tier = unit_price, source
        loc_seller = None
    seller = c.execute("SELECT * FROM users WHERE id=?", (seller_id,)).fetchone()
    need(seller and not seller["suspended"], "This seller is not available", 404)
    need(seller["id"] != buyer["id"], "You cannot buy from yourself")
    if loc_seller is None:
        loc_seller = geo.lookup(seller["city"], seller["state"])
    loc_buyer = geo.lookup(ship_city or buyer["city"], ship_state or buyer["state"])
    km = geo.distance_km(loc_seller, loc_buyer)

    subtotal = round(unit * qty, 2)
    fee = round(subtotal * PLANS[seller["plan"]]["commission_pct"] / 100, 2)
    cp, disc = None, 0.0
    if str(coupon or "").strip():
        from m_site import coupon_discount          # checked before any write, so a bad code never half-creates an order
        cp, disc = coupon_discount(c, coupon, buyer["id"], subtotal, pay, sample)
    t = now()
    if listing is not None:
        c.execute("UPDATE listings SET stock_kg=stock_kg-? WHERE id=?", (qty, listing["id"]))
    cur = c.execute(
        """INSERT INTO orders(listing_id,buyer_id,seller_id,listing_title,variety,qty_kg,unit_price,tier,subtotal,platform_fee,seller_payout,
           gst_rate,address,ship_city,ship_state,payment_method,note,source,is_sample,status,payment_status,eta_days,distance_km,freight_est,
           created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'placed',?,?,?,?,?,?)""",
        (listing["id"] if listing is not None else None, buyer["id"], seller_id, title, variety, qty, unit, tier, subtotal, fee,
         round(subtotal - fee, 2), gst_rate, address, ship_city, ship_state, pay, note, source, 1 if sample else 0,
         "cod" if pay == "cod" else "unpaid", geo.eta_days(km), km, geo.freight_estimate(km, qty), t, t))
    oid = cur.lastrowid
    if cp:
        c.execute("INSERT INTO order_discounts(order_id,code,amount) VALUES(?,?,?)", (oid, cp["code"], disc))
    add_event(c, oid, "Order placed", f"{qty:g} kg at ₹{unit:g}/kg" + (f" · offer {cp['code']} −₹{disc:g}" if cp else ""), buyer["id"])
    notify(c, seller_id, "order_new", f"New order #{oid}", f"{qty:g} kg of {title}. "
           + ("Waiting for the buyer's payment." if pay == "online" else "Cash on delivery."), "#/sell/orders")
    return {"id": oid, "subtotal": subtotal, "discount": disc, "payable": round(subtotal - disc, 2), "unit_price": unit, "tier": tier, "payment_status": "cod" if pay == "cod" else "unpaid"}


# ---------------------------------------------------------------- payments / escrow
def discount_of(c, order_id):
    r = c.execute("SELECT amount FROM order_discounts WHERE order_id=?", (order_id,)).fetchone()
    return r["amount"] if r else 0.0


def payable_of(c, o):
    """What the buyer actually pays: the order value minus any offer. The seller is always paid on the full order value."""
    return round(o["subtotal"] - discount_of(c, o["id"]), 2)


def pay_order(c, o, simulate=None, provider_ref=None):
    """Mark an unpaid online order as paid and hold the money in escrow. With the sandbox gateway this "charges" instantly;
    with a live gateway the caller passes the already verified provider payment id as provider_ref."""
    need(o["payment_method"] == "online", "This order is cash on delivery")
    need(o["status"] == "placed" and o["payment_status"] == "unpaid", "This order cannot be paid now", 409)
    disc = discount_of(c, o["id"])
    due = round(o["subtotal"] - disc, 2)
    if provider_ref is None:
        need(not LIVE, "Use the checkout window to pay", 400)
        ref = GATEWAY.charge(due, o["id"], simulate)
    else:
        ref = provider_ref
    t = now()
    c.execute("INSERT INTO payments(order_id,amount,provider,provider_ref,status,created_at) VALUES(?,?,?,?,'captured',?)",
              (o["id"], due, GATEWAY.name, ref, t))
    ledger_add(c, None, "escrow", o["subtotal"], "escrow_in", "order", o["id"])
    if disc:     # RiceHub pays for the offer out of its own revenue, never the seller's money
        ledger_add(c, None, "revenue", -disc, "offer_cost", "order", o["id"], "Offer paid by RiceHub")
    c.execute("UPDATE orders SET payment_status='held', paid_at=?, updated_at=? WHERE id=?", (t, t, o["id"]))
    add_event(c, o["id"], "Payment received", "Held safely by RiceHub until you confirm delivery", o["buyer_id"])
    notify(c, o["seller_id"], "order_paid", f"Order #{o['id']} is paid", "Payment is held in escrow. Accept the order and ship it.", "#/sell/orders")


def refund_held(c, o, amount=None):
    """amount is in order value (escrow) terms. The buyer gets back their share of it; RiceHub takes back its share of any offer."""
    total = o["subtotal"]
    amount = round(total if amount is None else amount, 2)
    disc = discount_of(c, o["id"])
    buyer_part = round(amount * (total - disc) / total, 2) if total else amount
    pay = c.execute("SELECT * FROM payments WHERE order_id=? AND status='captured' ORDER BY id DESC LIMIT 1", (o["id"],)).fetchone()
    if pay:
        GATEWAY.refund(pay["provider_ref"], buyer_part)
        c.execute("UPDATE payments SET status=? WHERE id=?", ("refunded" if amount >= total else "partially_refunded", pay["id"]))
    ledger_add(c, None, "escrow", -amount, "escrow_refund", "order", o["id"])
    if amount > buyer_part:
        ledger_add(c, None, "revenue", round(amount - buyer_part, 2), "offer_returned", "order", o["id"], "Offer share of a refund")
    notify(c, o["buyer_id"], "refund", f"Refund of ₹{buyer_part:g} on order #{o['id']}", "It goes back to your original payment method.", "#/orders")


def cancel_order(c, o, new_status, actor_id=None, reason=""):
    """Reject or cancel an order that has not shipped: restores stock, refunds any held payment."""
    need(new_status in ("rejected", "cancelled"), "Invalid status")
    if o["listing_id"]:
        c.execute("UPDATE listings SET stock_kg=stock_kg+? WHERE id=?", (o["qty_kg"], o["listing_id"]))
    pay_status = o["payment_status"]
    if pay_status == "held":
        refund_held(c, o)
        pay_status = "refunded"
    c.execute("UPDATE orders SET status=?, payment_status=?, updated_at=? WHERE id=?", (new_status, pay_status, now(), o["id"]))
    add_event(c, o["id"], "Rejected by seller" if new_status == "rejected" else "Cancelled", reason, actor_id)
    other = o["buyer_id"] if actor_id == o["seller_id"] else o["seller_id"]
    if actor_id is None:  # system action: tell both sides
        for uid in (o["buyer_id"], o["seller_id"]):
            notify(c, uid, "order_cancelled", f"Order #{o['id']} cancelled", reason, "#/orders")
    else:
        notify(c, other, "order_cancelled", f"Order #{o['id']} {new_status}", reason, "#/orders")


def complete_order(c, o, actor_id=None, how="buyer confirmed"):
    """Mark delivered and release the money to the seller."""
    fee, payout, pay_status = o["platform_fee"], o["seller_payout"], o["payment_status"]
    if pay_status == "held":
        ledger_add(c, None, "escrow", -o["subtotal"], "escrow_release", "order", o["id"])
        ledger_add(c, o["seller_id"], "earnings", payout, "sale_payout", "order", o["id"])
        ledger_add(c, None, "revenue", fee, "sale_fee", "order", o["id"])
        pay_status = "released"
    elif pay_status == "cod":
        ledger_add(c, o["seller_id"], "earnings", -fee, "cod_fee", "order", o["id"], "Platform fee on a cash-on-delivery sale")
        ledger_add(c, None, "revenue", fee, "sale_fee", "order", o["id"])
    t = now()
    c.execute("UPDATE orders SET status='delivered', payment_status=?, delivered_at=?, updated_at=? WHERE id=?", (pay_status, t, t, o["id"]))
    add_event(c, o["id"], "Delivered", how, actor_id)
    msg = f"₹{payout:g} added to your wallet." if pay_status == "released" else "Cash order completed."
    notify(c, o["seller_id"], "order_done", f"Order #{o['id']} delivered", msg, "#/sell/wallet")
    notify(c, o["buyer_id"], "review_ask", f"How was order #{o['id']}?", "Rate the rice and the seller. It helps other buyers.", "#/orders")
    reward_referrals(c, o)


def resolve_dispute_money(c, o, resolution, refund_amount=0.0):
    """Apply an admin decision. resolution: 'refund' | 'release' | 'partial'. Returns the new order status."""
    total = o["subtotal"]
    t = now()
    if resolution == "release":
        complete_order(c, o, None, "Dispute resolved in the seller's favour")
        return "delivered"
    if o["payment_status"] != "held":  # cash orders: nothing to move; record the decision
        new = "refunded" if resolution == "refund" else "delivered"
        c.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?", (new, t, o["id"]))
        add_event(c, o["id"], "Dispute resolved", "Cash on delivery: the seller must refund the buyer directly" if resolution == "refund" else "Partial refund agreed")
        return new
    if resolution == "refund":
        refund_held(c, o)
        c.execute("UPDATE orders SET status='refunded', payment_status='refunded', updated_at=? WHERE id=?", (t, o["id"]))
        add_event(c, o["id"], "Refunded in full", "Dispute resolved in the buyer's favour")
        return "refunded"
    refund_amount = round(refund_amount, 2)
    need(0 < refund_amount < total, "Partial refund must be more than 0 and less than the order total")
    seller = c.execute("SELECT plan FROM users WHERE id=?", (o["seller_id"],)).fetchone()
    kept = round(total - refund_amount, 2)
    fee = round(kept * PLANS[seller["plan"]]["commission_pct"] / 100, 2)
    payout = round(kept - fee, 2)
    refund_held(c, o, refund_amount)
    ledger_add(c, None, "escrow", -kept, "escrow_release", "order", o["id"])
    ledger_add(c, o["seller_id"], "earnings", payout, "sale_payout", "order", o["id"], "After partial refund")
    ledger_add(c, None, "revenue", fee, "sale_fee", "order", o["id"])
    c.execute("UPDATE orders SET status='delivered', payment_status='released', platform_fee=?, seller_payout=?, delivered_at=?, updated_at=? WHERE id=?",
              (fee, payout, t, t, o["id"]))
    add_event(c, o["id"], "Partly refunded", f"₹{refund_amount:g} returned to the buyer, ₹{payout:g} paid to the seller")
    return "delivered"


# ---------------------------------------------------------------- referral rewards
def reward_referrals(c, o):
    """When a referred member completes their first real order (>= minimum value), credit both people once."""
    if o["subtotal"] < R["referral_min_order"]:
        return
    for uid, other in ((o["buyer_id"], o["seller_id"]), (o["seller_id"], o["buyer_id"])):
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u or not u["referred_by"] or u["referral_rewarded"] or u["referred_by"] == other:
            continue
        ref = c.execute("SELECT * FROM users WHERE id=? AND suspended=0", (u["referred_by"],)).fetchone()
        if not ref:
            continue
        ledger_add(c, ref["id"], "credit", R["referrer_bonus"], "referral_bonus", "user", uid, f"{u['name']} completed their first order")
        ledger_add(c, uid, "credit", R["referee_bonus"], "welcome_bonus", "user", ref["id"], "Welcome bonus")
        ledger_add(c, None, "revenue", -(R["referrer_bonus"] + R["referee_bonus"]), "referral_cost", "user", uid)
        c.execute("UPDATE users SET referral_rewarded=1 WHERE id=?", (uid,))
        notify(c, ref["id"], "referral", f"You earned ₹{R['referrer_bonus']} credit", f"{u['name']} completed their first order.", "#/sell/wallet")
        notify(c, uid, "referral", f"₹{R['referee_bonus']} welcome credit added", "Use it to promote your products.", "#/sell/wallet")


# ---------------------------------------------------------------- recurring orders
def run_recurring(c, r):
    step = 7 * 86400 if r["frequency"] == "weekly" else 30 * 86400
    nxt = r["next_ts"]
    while nxt <= now():
        nxt += step
    buyer = c.execute("SELECT * FROM users WHERE id=?", (r["buyer_id"],)).fetchone()
    c.execute("SAVEPOINT rec")
    try:
        need(buyer and not buyer["suspended"], "Buyer account unavailable")
        if r["listing_id"]:
            l = c.execute("SELECT * FROM listings WHERE id=?", (r["listing_id"],)).fetchone()
            need(l and l["active"], "The product is no longer available")
            res = place_order(c, buyer, r["qty_kg"], r["address"], r["payment_method"], listing=l, source="recurring",
                              ship_city=r["ship_city"], ship_state=r["ship_state"])
        else:
            res = place_order(c, buyer, r["qty_kg"], r["address"], r["payment_method"], seller_id=r["seller_id"], unit_price=r["unit_price"],
                              title=r["title"], variety=r["variety"], source="recurring", ship_city=r["ship_city"], ship_state=r["ship_state"])
        c.execute("UPDATE recurring SET next_ts=?, runs=runs+1 WHERE id=?", (nxt, r["id"]))
        c.execute("RELEASE rec")
        tail = " Please pay within 24 hours to confirm it." if r["payment_method"] == "online" else ""
        notify(c, r["buyer_id"], "recurring_placed", f"Your {r['frequency']} order #{res['id']} was placed", r["title"] + "." + tail, "#/orders")
    except ApiError as e:
        c.execute("ROLLBACK TO rec")
        c.execute("RELEASE rec")
        c.execute("UPDATE recurring SET next_ts=? WHERE id=?", (nxt, r["id"]))
        notify(c, r["buyer_id"], "recurring_skipped", f"Your {r['frequency']} order was skipped", f"{r['title']}: {e.message}", "#/recurring")


# ---------------------------------------------------------------- background jobs
def update_seller_stats(c):
    """Reliability per seller over the last 90 days. Used for badges and to rank/hide sellers who keep buyers waiting."""
    t = now()
    since = t - 90 * 86400
    for sid in [r["seller_id"] for r in c.execute("SELECT DISTINCT seller_id FROM orders WHERE created_at>? AND is_sample=0", (since,)).fetchall()]:
        rows = c.execute("SELECT * FROM orders WHERE seller_id=? AND created_at>? AND is_sample=0", (sid, since)).fetchall()
        n = len(rows)
        ev = {}
        for e in c.execute("""SELECT order_id, title, MIN(created_at) AS ts FROM order_events WHERE title IN ('Accepted by seller','Shipped')
                              AND order_id IN (SELECT id FROM orders WHERE seller_id=? AND created_at>?) GROUP BY order_id, title""", (sid, since)).fetchall():
            ev[(e["order_id"], e["title"])] = e["ts"]
        replied = [(ev[(o["id"], "Accepted by seller")] - o["created_at"]) for o in rows if (o["id"], "Accepted by seller") in ev]
        answered = len(replied) + sum(1 for o in rows if o["status"] == "rejected")
        fast = sum(1 for x in replied if x <= 6 * 3600)
        shipped = [(o, ev[(o["id"], "Shipped")] - ev[(o["id"], "Accepted by seller")]) for o in rows
                   if (o["id"], "Shipped") in ev and (o["id"], "Accepted by seller") in ev]
        ontime = sum(1 for o, d in shipped if d <= 3 * 86400)
        bad = sum(1 for o in rows if o["status"] == "cancelled" and o["payment_status"] in ("refunded",)
                  and c.execute("SELECT 1 FROM order_events WHERE order_id=? AND actor_id IS NULL AND title='Cancelled'", (o["id"],)).fetchone())
        bad += sum(1 for o in rows if o["status"] in ("rejected", "refunded"))
        fast_pct = round(100 * fast / answered) if answered else None
        ontime_pct = round(100 * ontime / len(shipped)) if shipped else None
        problem_pct = round(100 * bad / n) if n else 0
        parts = [x / 100 for x in (fast_pct, ontime_pct) if x is not None]
        score = round((sum(parts) / len(parts) if parts else 0.5) * 0.6 + (1 - problem_pct / 100) * 0.4, 3)
        slow = 1 if n >= 5 and (problem_pct >= 50 or score < 0.3) else 0
        c.execute("""INSERT INTO seller_stats(seller_id,orders,fast_reply_pct,on_time_pct,problem_pct,score,slow,updated_at) VALUES(?,?,?,?,?,?,?,?)
                     ON CONFLICT(seller_id) DO UPDATE SET orders=excluded.orders, fast_reply_pct=excluded.fast_reply_pct, on_time_pct=excluded.on_time_pct,
                     problem_pct=excluded.problem_pct, score=excluded.score, slow=excluded.slow, updated_at=excluded.updated_at""",
                  (sid, n, fast_pct, ontime_pct, problem_pct, score, slow, t))


def tick(c):
    """Housekeeping. The server runs this every minute; tests call it directly."""
    t = now()
    for o in c.execute("SELECT * FROM orders WHERE status='placed' AND payment_status='unpaid' AND created_at<?",
                       (t - R["unpaid_cancel_hours"] * 3600,)).fetchall():
        with transaction(c):
            cancel_order(c, o, "cancelled", None, f"Payment was not received within {R['unpaid_cancel_hours']} hours")
    for o in c.execute("SELECT * FROM orders WHERE status='placed' AND payment_status IN ('held','cod') AND created_at<?",
                       (t - R["accept_hours"] * 3600,)).fetchall():
        with transaction(c):
            cancel_order(c, o, "cancelled", None, f"The seller did not accept within {R['accept_hours']} hours. Any payment is refunded.")
    for o in c.execute("SELECT * FROM orders WHERE status='accepted' AND updated_at<?", (t - R["ship_days"] * 86400,)).fetchall():
        with transaction(c):
            cancel_order(c, o, "cancelled", None, f"The seller did not ship within {R['ship_days']} days. Any payment is refunded.")
    for d in c.execute("""SELECT d.id, d.order_id FROM disputes d WHERE d.status='open' AND d.seller_response='' AND d.created_at<?""",
                       (t - R["dispute_reply_hours"] * 3600,)).fetchall():
        with transaction(c):
            o = c.execute("SELECT * FROM orders WHERE id=?", (d["order_id"],)).fetchone()
            resolve_dispute_money(c, o, "refund")
            c.execute("UPDATE disputes SET status='resolved', resolution='refund', refund_amount=?, admin_note=?, resolved_at=? WHERE id=?",
                      (o["subtotal"], f"Refunded automatically: the seller did not respond within {R['dispute_reply_hours']} hours", t, d["id"]))
            for uid in (o["buyer_id"], o["seller_id"]):
                notify(c, uid, "dispute_resolved", f"Order #{o['id']}: buyer refunded",
                       f"The seller did not respond within {R['dispute_reply_hours']} hours.", "#/orders")
    for o in c.execute("""SELECT * FROM orders WHERE status='shipped' AND shipped_at<? AND NOT EXISTS
                          (SELECT 1 FROM disputes d WHERE d.order_id=orders.id AND d.status='open')""",
                       (t - R["auto_confirm_days"] * 86400,)).fetchall():
        with transaction(c):
            complete_order(c, o, None, f"Auto-confirmed after {R['auto_confirm_days']} days with no problem reported")
    for r in c.execute("SELECT * FROM recurring WHERE active=1 AND next_ts<=?", (t,)).fetchall():
        with transaction(c):
            run_recurring(c, r)
    with transaction(c):
        c.execute("UPDATE messages SET offer_status='expired' WHERE kind='offer' AND offer_status='pending' AND created_at<?",
                  (t - R["offer_ttl_hours"] * 3600,))
        c.execute("DELETE FROM sessions WHERE expires_at<?", (t,))
    with transaction(c):
        update_seller_stats(c)
    process_outbox(c)   # outside any transaction: sending can take seconds and must not hold the database lock
    webpush.process_queue(c)

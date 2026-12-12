"""Wholesale trade tools: requests for quote (RFQ) with seller bids, and negotiation chat with price offers."""
import re

from core import (R, route, ApiError, need, num, text, choice, now, notify, transaction, VARIETIES, GRADES, PAY_METHODS, SELLER_ROLES, )
from orders_core import place_order

DATE_RX = re.compile(r"\d{4}-\d{2}-\d{2}")


def _seller_card(c, sid):
    s = c.execute("""SELECT id, name, role, city, state, verified, plan,
                     (SELECT ROUND(AVG(rating),1) FROM reviews WHERE seller_id=users.id) AS rating,
                     (SELECT COUNT(*) FROM reviews WHERE seller_id=users.id) AS reviews,
                     (SELECT COUNT(*) FROM orders WHERE seller_id=users.id AND status='delivered') AS completed FROM users WHERE id=?""", (sid,)).fetchone()
    d = dict(s)
    d["verified"] = bool(d["verified"])
    return d


# ---------------------------------------------------------------- RFQ
@route("POST", r"/api/rfqs")
def create_rfq(ctx):
    u, b, c = ctx.auth(), ctx.body, ctx.c
    variety = choice(b.get("variety"), VARIETIES, "variety")
    grade = b.get("grade") or ""
    need(grade == "" or grade in GRADES, "Choose a valid grade")
    recurring = choice(b.get("recurring") or "none", ("none", "weekly", "monthly"), "repeat option")
    deliver_by = text(b.get("deliver_by"), "Deliver by", 10, False)
    need(not deliver_by or DATE_RX.fullmatch(deliver_by), "Use the date picker for the delivery date")
    target = num(b.get("target_price"), "Target price", 0.01, 100000, allow_none=True)
    qty = num(b.get("qty_kg"), "Quantity", 1, 100_000_000)
    with ctx.tx():
        cur = c.execute("""INSERT INTO rfqs(buyer_id,variety,grade,qty_kg,target_price,city,state,address,deliver_by,recurring,notes,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (u["id"], variety, grade, qty, target, text(b.get("city") or u["city"], "City", 60, False),
                         text(b.get("state") or u["state"], "State", 60, False), text(b.get("address"), "Delivery address", 300), deliver_by,
                         recurring, text(b.get("notes"), "Notes", 600, False), now()))
        sellers = c.execute("SELECT DISTINCT seller_id FROM listings WHERE variety=? AND active=1 AND seller_id<>?", (variety, u["id"])).fetchall()
        for s in sellers:
            notify(c, s["seller_id"], "rfq_new", f"Buyer wants {qty:g} kg of {variety}", "Send your best price.", "#/rfq")
    return {"id": cur.lastrowid, "notified": len(sellers)}


@route("GET", r"/api/rfqs")
def list_rfqs(ctx):
    u, c = ctx.auth(), ctx.c
    if ctx.q.get("mine") == "1":
        rows = c.execute("""SELECT r.*, (SELECT COUNT(*) FROM quotes q WHERE q.rfq_id=r.id) AS quote_count,
                            (SELECT MIN(price_per_kg) FROM quotes q WHERE q.rfq_id=r.id AND q.status<>'withdrawn') AS best_price
                            FROM rfqs r WHERE r.buyer_id=? ORDER BY r.id DESC LIMIT 100""", (u["id"],)).fetchall()
        return {"rfqs": [dict(r) for r in rows]}
    need(u["role"] in SELLER_ROLES, "Only sellers can browse requests", 403)
    where, args = ["r.status='open'", "r.buyer_id<>?"], [u["id"]]
    if ctx.q.get("variety"):
        where.append("r.variety=?")
        args.append(ctx.q["variety"])
    rows = c.execute(f"""SELECT r.*, (SELECT name FROM users WHERE id=r.buyer_id) AS buyer_name,
                         (SELECT COUNT(*) FROM quotes q WHERE q.rfq_id=r.id) AS quote_count
                         FROM rfqs r WHERE {' AND '.join(where)} ORDER BY r.id DESC LIMIT 100""", args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.pop("address")                      # exact address is shared only after a quote is accepted
        mine = c.execute("SELECT * FROM quotes WHERE rfq_id=? AND seller_id=?", (r["id"], u["id"])).fetchone()
        d["my_quote"] = dict(mine) if mine else None
        out.append(d)
    return {"rfqs": out}


@route("GET", r"/api/rfqs/(\d{1,12})")
def get_rfq(ctx):
    u, c = ctx.auth(), ctx.c
    r = c.execute("SELECT * FROM rfqs WHERE id=?", (ctx.id,)).fetchone()
    need(r, "Request not found", 404)
    d = dict(r)
    if r["buyer_id"] == u["id"]:
        qs = c.execute("SELECT * FROM quotes WHERE rfq_id=? AND status<>'withdrawn' ORDER BY price_per_kg", (r["id"],)).fetchall()
        d["quotes"] = [{**dict(q), "seller": _seller_card(c, q["seller_id"])} for q in qs]
        d["is_buyer"] = True
    else:
        need(u["role"] in SELLER_ROLES, "Request not found", 404)
        d.pop("address")
        d["buyer_name"] = c.execute("SELECT name FROM users WHERE id=?", (r["buyer_id"],)).fetchone()["name"]
        mine = c.execute("SELECT * FROM quotes WHERE rfq_id=? AND seller_id=?", (r["id"], u["id"])).fetchone()
        d["quotes"] = [dict(mine)] if mine else []
        d["is_buyer"] = False
    d["accepted_qty"] = c.execute("SELECT COALESCE(SUM(qty_kg),0) FROM quotes WHERE rfq_id=? AND status='accepted'", (r["id"],)).fetchone()[0]
    return {"rfq": d}


@route("POST", r"/api/rfqs/(\d{1,12})/quotes")
def send_quote(ctx):
    u, b, c = ctx.seller(), ctx.body, ctx.c
    with ctx.tx():
        r = c.execute("SELECT * FROM rfqs WHERE id=?", (ctx.id,)).fetchone()
        need(r and r["status"] == "open", "This request is closed", 409)
        need(r["buyer_id"] != u["id"], "You cannot quote on your own request")
        price = num(b.get("price_per_kg"), "Price", 0.01, 100000)
        qty = num(b.get("qty_kg"), "Quantity you can supply", 1, r["qty_kg"])
        days = int(num(b.get("delivery_days"), "Delivery days", 0, 90))
        note = text(b.get("note"), "Note", 400, False)
        old = c.execute("SELECT * FROM quotes WHERE rfq_id=? AND seller_id=?", (r["id"], u["id"])).fetchone()
        need(not old or old["status"] in ("pending", "withdrawn", "rejected"), "Your quote was already accepted", 409)
        if old:
            c.execute("UPDATE quotes SET price_per_kg=?, qty_kg=?, delivery_days=?, note=?, status='pending', created_at=? WHERE id=?",
                      (price, qty, days, note, now(), old["id"]))
            qid = old["id"]
        else:
            qid = c.execute("INSERT INTO quotes(rfq_id,seller_id,price_per_kg,qty_kg,delivery_days,note,created_at) VALUES(?,?,?,?,?,?,?)",
                            (r["id"], u["id"], price, qty, days, note, now())).lastrowid
        notify(c, r["buyer_id"], "quote_new", f"New quote: ₹{price:g}/kg for {r['variety']}", f"From {u['name']}, {qty:g} kg, {days} days.", f"#/rfq/{r['id']}")
    return {"id": qid}


@route("POST", r"/api/quotes/(\d{1,12})/accept")
def accept_quote(ctx):
    u, c = ctx.auth(), ctx.c
    pay = choice(ctx.body.get("payment_method"), PAY_METHODS, "payment method")
    with ctx.tx():
        q = c.execute("SELECT * FROM quotes WHERE id=?", (ctx.id,)).fetchone()
        need(q, "Quote not found", 404)
        r = c.execute("SELECT * FROM rfqs WHERE id=? AND buyer_id=?", (q["rfq_id"], u["id"])).fetchone()
        need(r, "Quote not found", 404)
        need(q["status"] == "pending" and r["status"] == "open", "This quote can no longer be accepted", 409)
        res = place_order(c, u, q["qty_kg"], r["address"], pay, seller_id=q["seller_id"], unit_price=q["price_per_kg"],
                          title=f"{r['variety']} (request #{r['id']})", variety=r["variety"], source="rfq", ship_city=r["city"], ship_state=r["state"])
        c.execute("UPDATE quotes SET status='accepted', order_id=? WHERE id=?", (res["id"], q["id"]))
        filled = c.execute("SELECT COALESCE(SUM(qty_kg),0) FROM quotes WHERE rfq_id=? AND status='accepted'", (r["id"],)).fetchone()[0]
        if filled >= r["qty_kg"]:
            c.execute("UPDATE rfqs SET status='awarded' WHERE id=?", (r["id"],))
            for o in c.execute("SELECT * FROM quotes WHERE rfq_id=? AND status='pending'", (r["id"],)).fetchall():
                c.execute("UPDATE quotes SET status='rejected' WHERE id=?", (o["id"],))
                notify(c, o["seller_id"], "quote_lost", f"Request #{r['id']} was filled", "Thanks for quoting.", "#/rfq")
        if r["recurring"] != "none":
            step = 7 * 86400 if r["recurring"] == "weekly" else 30 * 86400
            c.execute("""INSERT INTO recurring(buyer_id,seller_id,listing_id,title,variety,qty_kg,unit_price,frequency,next_ts,address,ship_city,ship_state,
                         payment_method,runs,source,created_at) VALUES(?,?,NULL,?,?,?,?,?,?,?,?,?,?,1,'rfq',?)""",
                      (u["id"], q["seller_id"], f"{r['variety']} (request #{r['id']})", r["variety"], q["qty_kg"], q["price_per_kg"], r["recurring"],
                       now() + step, r["address"], r["city"], r["state"], pay, now()))
        notify(c, q["seller_id"], "quote_won", f"Your quote was accepted: order #{res['id']}", f"{q['qty_kg']:g} kg at ₹{q['price_per_kg']:g}/kg", "#/sell/orders")
    return {"order_id": res["id"], "rfq_status": "awarded" if filled >= r["qty_kg"] else "open"}


@route("POST", r"/api/quotes/(\d{1,12})/reject")
def reject_quote(ctx):
    u, c = ctx.auth(), ctx.c
    q = c.execute("SELECT q.*, r.buyer_id FROM quotes q JOIN rfqs r ON r.id=q.rfq_id WHERE q.id=?", (ctx.id,)).fetchone()
    need(q and q["buyer_id"] == u["id"] and q["status"] == "pending", "Quote not found", 404)
    c.execute("UPDATE quotes SET status='rejected' WHERE id=?", (ctx.id,))
    notify(c, q["seller_id"], "quote_lost", f"Your quote on request #{q['rfq_id']} was declined", "", "#/rfq")
    return {"ok": True}


@route("POST", r"/api/rfqs/(\d{1,12})/close")
def close_rfq(ctx):
    u, c = ctx.auth(), ctx.c
    with ctx.tx():
        r = c.execute("SELECT * FROM rfqs WHERE id=? AND buyer_id=?", (ctx.id, u["id"])).fetchone()
        need(r and r["status"] == "open", "Request not found", 404)
        c.execute("UPDATE rfqs SET status='closed' WHERE id=?", (r["id"],))
        c.execute("UPDATE quotes SET status='rejected' WHERE rfq_id=? AND status='pending'", (r["id"],))
    return {"ok": True}


# ---------------------------------------------------------------- chat + offers
def _conv(ctx, cid):
    u = ctx.auth()
    cv = ctx.c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
    need(cv and u["id"] in (cv["buyer_id"], cv["seller_id"]), "Conversation not found", 404)
    return u, cv


@route("POST", r"/api/chats")
def start_chat(ctx):
    u, b, c = ctx.auth(), ctx.body, ctx.c
    sid = int(num(b.get("seller_id"), "Seller", 1, 10**12))
    lid = int(num(b.get("listing_id") or 0, "Product", 0, 10**12))
    body = text(b.get("body"), "Message", 1000)
    with ctx.tx():
        s = c.execute("SELECT * FROM users WHERE id=? AND suspended=0", (sid,)).fetchone()
        need(s and s["role"] in SELLER_ROLES, "Seller not found", 404)
        need(s["id"] != u["id"], "You cannot message yourself")
        if lid:
            need(c.execute("SELECT 1 FROM listings WHERE id=? AND seller_id=?", (lid, sid)).fetchone(), "Product not found", 404)
        cv = c.execute("SELECT * FROM conversations WHERE buyer_id=? AND seller_id=? AND listing_id=?", (u["id"], sid, lid)).fetchone()
        cid = cv["id"] if cv else c.execute("INSERT INTO conversations(buyer_id,seller_id,listing_id,created_at,last_at) VALUES(?,?,?,?,?)",
                                            (u["id"], sid, lid, now(), now())).lastrowid
        c.execute("INSERT INTO messages(conv_id,sender_id,body,created_at) VALUES(?,?,?,?)", (cid, u["id"], body, now()))
        c.execute("UPDATE conversations SET last_at=? WHERE id=?", (now(), cid))
        notify(c, sid, "chat_new", f"Message from {u['name']}", body[:120], f"#/chat/{cid}")
    return {"id": cid}


@route("GET", r"/api/chats")
def list_chats(ctx):
    u, c = ctx.auth(), ctx.c
    rows = c.execute("""SELECT cv.*, (SELECT name FROM users WHERE id=CASE WHEN cv.buyer_id=:u THEN cv.seller_id ELSE cv.buyer_id END) AS other_name,
        (SELECT title FROM listings WHERE id=cv.listing_id) AS listing_title,
        (SELECT body FROM messages m WHERE m.conv_id=cv.id ORDER BY m.id DESC LIMIT 1) AS last_body,
        (SELECT kind FROM messages m WHERE m.conv_id=cv.id ORDER BY m.id DESC LIMIT 1) AS last_kind,
        (SELECT COUNT(*) FROM messages m WHERE m.conv_id=cv.id AND m.sender_id<>:u AND m.read_at IS NULL) AS unread
        FROM conversations cv WHERE cv.buyer_id=:u OR cv.seller_id=:u ORDER BY cv.last_at DESC LIMIT 100""", {"u": u["id"]}).fetchall()
    return {"chats": [dict(r) for r in rows]}


@route("GET", r"/api/chats/(\d{1,12})")
def get_chat(ctx):
    u, cv = _conv(ctx, ctx.id)
    c = ctx.c
    c.execute("UPDATE messages SET read_at=? WHERE conv_id=? AND sender_id<>? AND read_at IS NULL", (now(), cv["id"], u["id"]))
    msgs = c.execute("SELECT * FROM messages WHERE conv_id=? ORDER BY id LIMIT 300", (cv["id"],)).fetchall()
    other_id = cv["seller_id"] if u["id"] == cv["buyer_id"] else cv["buyer_id"]
    other = c.execute("SELECT id, name, role, verified FROM users WHERE id=?", (other_id,)).fetchone()
    listing = c.execute("SELECT id, title, retail_price, wholesale_price, wholesale_min_kg, min_order_kg, stock_kg FROM listings WHERE id=?", (cv["listing_id"],)).fetchone()
    t = now()
    out = []
    for m in msgs:
        d = dict(m)
        if d["kind"] == "offer" and d["offer_status"] == "pending" and t - d["created_at"] > R["offer_ttl_hours"] * 3600:
            d["offer_status"] = "expired"
        out.append(d)
    return {"conversation": {"id": cv["id"], "is_seller": u["id"] == cv["seller_id"], "other": dict(other) | {"verified": bool(other["verified"])},
                             "listing": dict(listing) if listing else None}, "messages": out, "me": u["id"]}


@route("POST", r"/api/chats/(\d{1,12})/messages")
def send_message(ctx):
    u, cv = _conv(ctx, ctx.id)
    c, b = ctx.c, ctx.body
    other = cv["seller_id"] if u["id"] == cv["buyer_id"] else cv["buyer_id"]
    with ctx.tx():
        if b.get("offer"):
            o = b["offer"]
            need(isinstance(o, dict), "Invalid offer")
            need(u["id"] == cv["buyer_id"] and cv["listing_id"], "Only the buyer can make an offer on a product")
            l = c.execute("SELECT * FROM listings WHERE id=? AND active=1", (cv["listing_id"],)).fetchone()
            need(l, "This product is no longer available", 409)
            price = num(o.get("price"), "Offer price", 0.01, 100000)
            qty = num(o.get("qty_kg"), "Quantity", 0.5, 100_000_000)
            need(qty >= l["min_order_kg"], f"Minimum order is {l['min_order_kg']:g} kg")
            need(qty <= l["stock_kg"], f"Only {l['stock_kg']:g} kg in stock")
            need(price <= l["retail_price"], "An offer must not be above the listed retail price")
            pay = choice(o.get("payment_method"), PAY_METHODS, "payment method")
            c.execute("UPDATE messages SET offer_status='withdrawn' WHERE conv_id=? AND kind='offer' AND offer_status='pending' AND sender_id=?", (cv["id"], u["id"]))
            c.execute("""INSERT INTO messages(conv_id,sender_id,kind,body,offer_price,offer_qty,offer_address,offer_city,offer_state,offer_pay,offer_status,created_at)
                         VALUES(?,?,'offer',?,?,?,?,?,?,?,'pending',?)""",
                      (cv["id"], u["id"], text(b.get("body"), "Message", 500, False), price, qty, text(o.get("address"), "Delivery address", 300),
                       text(o.get("city") or u["city"], "City", 60, False), text(o.get("state") or u["state"], "State", 60, False), pay, now()))
            summary = f"Offer: {qty:g} kg at ₹{price:g}/kg"
        else:
            body = text(b.get("body"), "Message", 1000)
            c.execute("INSERT INTO messages(conv_id,sender_id,body,created_at) VALUES(?,?,?,?)", (cv["id"], u["id"], body, now()))
            summary = body[:120]
        c.execute("UPDATE conversations SET last_at=? WHERE id=?", (now(), cv["id"]))
        notify(c, other, "chat_new", f"Message from {u['name']}", summary, f"#/chat/{cv['id']}")
    return {"ok": True}


def _offer_msg(ctx, mid):
    u, c = ctx.auth(), ctx.c
    m = c.execute("SELECT * FROM messages WHERE id=? AND kind='offer'", (mid,)).fetchone()
    need(m, "Offer not found", 404)
    cv = c.execute("SELECT * FROM conversations WHERE id=?", (m["conv_id"],)).fetchone()
    need(u["id"] in (cv["buyer_id"], cv["seller_id"]), "Offer not found", 404)
    need(m["offer_status"] == "pending", f"This offer is already {m['offer_status']}", 409)
    need(now() - m["created_at"] <= R["offer_ttl_hours"] * 3600, "This offer has expired", 409)
    return u, m, cv


@route("POST", r"/api/messages/(\d{1,12})/respond")
def respond_offer(ctx):
    """Seller accepts or declines a buyer's price offer. Accepting creates the order at the offered price."""
    c = ctx.c
    with ctx.tx():
        u, m, cv = _offer_msg(ctx, ctx.id)
        need(u["id"] == cv["seller_id"], "Only the seller can respond to an offer", 403)
        if ctx.body.get("accept"):
            l = c.execute("SELECT * FROM listings WHERE id=?", (cv["listing_id"],)).fetchone()
            buyer = c.execute("SELECT * FROM users WHERE id=?", (cv["buyer_id"],)).fetchone()
            res = place_order(c, buyer, m["offer_qty"], m["offer_address"], m["offer_pay"], listing=l, unit_price=m["offer_price"], source="offer",
                              ship_city=m["offer_city"] or "", ship_state=m["offer_state"] or "")
            c.execute("UPDATE messages SET offer_status='accepted', order_id=? WHERE id=?", (res["id"], m["id"]))
            c.execute("INSERT INTO messages(conv_id,sender_id,kind,body,created_at) VALUES(?,?,'system',?,?)",
                      (cv["id"], u["id"], f"Offer accepted. Order #{res['id']} created at ₹{m['offer_price']:g}/kg.", now()))
            notify(c, cv["buyer_id"], "offer_accepted", f"Your offer was accepted: order #{res['id']}",
                   "Pay now to confirm it." if m["offer_pay"] == "online" else "Cash on delivery.", "#/orders")
            out = {"accepted": True, "order_id": res["id"]}
        else:
            c.execute("UPDATE messages SET offer_status='declined' WHERE id=?", (m["id"],))
            c.execute("INSERT INTO messages(conv_id,sender_id,kind,body,created_at) VALUES(?,?,'system','Offer declined.',?)", (cv["id"], u["id"], now()))
            notify(c, cv["buyer_id"], "offer_declined", "Your offer was declined", "You can send a new one.", f"#/chat/{cv['id']}")
            out = {"accepted": False}
        c.execute("UPDATE conversations SET last_at=? WHERE id=?", (now(), cv["id"]))
    return out


@route("POST", r"/api/messages/(\d{1,12})/withdraw")
def withdraw_offer(ctx):
    with ctx.tx():
        u, m, cv = _offer_msg(ctx, ctx.id)
        need(u["id"] == m["sender_id"], "Only the buyer can withdraw their offer", 403)
        ctx.c.execute("UPDATE messages SET offer_status='withdrawn' WHERE id=?", (m["id"],))
    return {"ok": True}

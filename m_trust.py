"""Trust: seller verification (KYC), reviews and replies, problem reports (disputes)."""
import re

from core import (route, Raw, need, num, text, choice, data_url, now, notify, gstin_ok, ENTITY_TYPES)

PHOTO_REASONS = ("quality_issue", "short_quantity", "wrong_item")   # the buyer must show a photo for these
DISPUTE_REASONS = ("not_delivered", "quality_issue", "short_quantity", "wrong_item", "other")


def _notify_admins(c, kind, title, body, link):
    for a in c.execute("SELECT id FROM users WHERE is_admin=1 AND suspended=0").fetchall():
        notify(c, a["id"], kind, title, body, link)


# ---------------------------------------------------------------- KYC
@route("GET", r"/api/kyc")
def kyc_status(ctx):
    u = ctx.seller()
    k = ctx.c.execute("SELECT legal_name, entity_type, gstin, fssai, bank_holder, ifsc, account_last4, status, admin_note, submitted_at, reviewed_at "
                      "FROM kyc WHERE user_id=?", (u["id"],)).fetchone()
    return {"status": k["status"] if k else "none", "data": dict(k) if k else None, "verified": bool(u["verified"])}


@route("POST", r"/api/kyc")
def kyc_submit(ctx):
    """Seller verification. Only the LAST 4 digits of the bank account are kept: a payment gateway holds the full account number."""
    u, b = ctx.seller(), ctx.body
    legal = text(b.get("legal_name"), "Legal or business name", 120)
    entity = choice(b.get("entity_type"), ENTITY_TYPES, "business type")
    gstin = text(b.get("gstin"), "GSTIN", 15, False).upper()
    need(not gstin or gstin_ok(gstin), "That GSTIN is not valid. Check all 15 characters.")
    fssai = text(b.get("fssai"), "FSSAI number", 14, False)
    need(not fssai or re.fullmatch(r"\d{14}", fssai), "An FSSAI licence number has 14 digits")
    holder = text(b.get("bank_holder"), "Account holder name", 100)
    ifsc = text(b.get("ifsc"), "IFSC", 11).upper()
    need(re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc), "IFSC looks wrong (example: SBIN0001234)")
    acct = re.sub(r"\s", "", str(b.get("account_number") or ""))
    need(re.fullmatch(r"\d{9,18}", acct), "Account number must be 9 to 18 digits")
    mime, raw = data_url(b.get("doc"), ("application/pdf", "image/jpeg", "image/png"), "document")
    ctx.c.execute("""INSERT OR REPLACE INTO kyc(user_id,legal_name,entity_type,gstin,fssai,bank_holder,ifsc,account_last4,doc_mime,doc_data,status,
                     admin_note,submitted_at,reviewed_at) VALUES(?,?,?,?,?,?,?,?,?,?,'pending','',?,NULL)""",
                  (u["id"], legal, entity, gstin, fssai, holder, ifsc, acct[-4:], mime, raw, now()))
    ctx.c.execute("UPDATE users SET verified=0 WHERE id=?", (u["id"],))
    _notify_admins(ctx.c, "kyc_new", "New seller verification", f"{u['name']} submitted documents", "#/admin/kyc")
    return {"status": "pending"}


# ---------------------------------------------------------------- reviews
@route("POST", r"/api/orders/(\d{1,12})/review")
def add_review(ctx):
    u = ctx.auth()
    o = ctx.c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=?", (ctx.id, u["id"])).fetchone()
    need(o, "Order not found", 404)
    need(o["status"] == "delivered", "You can review an order after it is delivered", 409)
    need(not ctx.c.execute("SELECT 1 FROM reviews WHERE order_id=?", (o["id"],)).fetchone(), "You already reviewed this order", 409)
    rating = int(num(ctx.body.get("rating"), "Rating", 1, 5))
    body = text(ctx.body.get("body"), "Review", 600, False)
    ctx.c.execute("INSERT INTO reviews(order_id,listing_id,buyer_id,seller_id,rating,body,created_at) VALUES(?,?,?,?,?,?,?)",
                  (o["id"], o["listing_id"], u["id"], o["seller_id"], rating, body, now()))
    notify(ctx.c, o["seller_id"], "review_new", f"New {rating}-star review", body[:100], "#/sell/reviews")
    return {"ok": True}


@route("POST", r"/api/reviews/(\d{1,12})/reply")
def reply_review(ctx):
    u = ctx.seller()
    r = ctx.c.execute("SELECT * FROM reviews WHERE id=? AND seller_id=?", (ctx.id, u["id"])).fetchone()
    need(r, "Review not found", 404)
    ctx.c.execute("UPDATE reviews SET seller_reply=? WHERE id=?", (text(ctx.body.get("reply"), "Reply", 400), ctx.id))
    notify(ctx.c, r["buyer_id"], "review_reply", "The seller replied to your review", "", "#/orders")
    return {"ok": True}


def _reviews(c, where, arg):
    rows = c.execute(f"""SELECT r.id, r.rating, r.body, r.seller_reply, r.created_at, r.listing_id, o.listing_title,
                         (SELECT name FROM users WHERE id=r.buyer_id) AS buyer FROM reviews r JOIN orders o ON o.id=r.order_id
                         WHERE {where} ORDER BY r.id DESC LIMIT 100""", (arg,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["buyer"] = (r["buyer"] or "Buyer").split()[0]     # first name only, for privacy
        out.append(d)
    counts = {i: sum(1 for r in out if r["rating"] == i) for i in range(1, 6)}
    avg = round(sum(r["rating"] for r in out) / len(out), 1) if out else None
    return {"reviews": out, "average": avg, "total": len(out), "counts": counts}


@route("GET", r"/api/listings/(\d{1,12})/reviews")
def listing_reviews(ctx):
    return _reviews(ctx.c, "r.listing_id=?", ctx.id)


@route("GET", r"/api/sellers/(\d{1,12})/reviews")
def seller_reviews(ctx):
    return _reviews(ctx.c, "r.seller_id=?", ctx.id)


# ---------------------------------------------------------------- disputes (problem reports)
@route("POST", r"/api/orders/(\d{1,12})/dispute")
def open_dispute(ctx):
    """Buyer reports a problem BEFORE confirming delivery. For online orders the money stays frozen in escrow until an admin decides."""
    u = ctx.auth()
    with ctx.tx():
        o = ctx.c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=?", (ctx.id, u["id"])).fetchone()
        need(o, "Order not found", 404)
        need(o["status"] == "shipped", "You can report a problem while the order is shipped, before you confirm delivery", 409)
        need(not ctx.c.execute("SELECT 1 FROM disputes WHERE order_id=?", (o["id"],)).fetchone(), "A problem was already reported for this order", 409)
        reason = choice(ctx.body.get("reason"), DISPUTE_REASONS, "reason")
        details = text(ctx.body.get("details"), "Details", 800)
        photos = ctx.body.get("photos") or []
        need(isinstance(photos, list) and len(photos) <= 3, "You can add up to 3 photos")
        need(photos or reason not in PHOTO_REASONS, "Please add a photo of the problem. It gets you a faster refund.")
        decoded = [data_url(p_, ("image/jpeg", "image/png", "image/webp"), "photo") for p_ in photos]
        cur = ctx.c.execute("INSERT INTO disputes(order_id,opened_by,reason,details,created_at) VALUES(?,?,?,?,?)", (o["id"], u["id"], reason, details, now()))
        for mime, raw in decoded:
            ctx.c.execute("INSERT INTO dispute_photos(dispute_id,mime,data) VALUES(?,?,?)", (cur.lastrowid, mime, raw))
        from orders_core import add_event
        add_event(ctx.c, o["id"], "Problem reported", reason.replace("_", " "), u["id"])
        notify(ctx.c, o["seller_id"], "dispute_new", f"Problem reported on order #{o['id']}", "Please respond with your side. Payment stays held meanwhile.", "#/sell/orders")
        _notify_admins(ctx.c, "dispute_new", f"New dispute on order #{o['id']}", reason.replace("_", " "), "#/admin/disputes")
    return {"id": cur.lastrowid}


@route("GET", r"/api/disputes/(\d{1,12})/photos/(\d)")
def dispute_photo(ctx):
    """Evidence photo: only the buyer, the seller on that order, or an admin can see it. Photo number is 1..3."""
    u = ctx.auth()
    d = ctx.c.execute("SELECT d.id, o.buyer_id, o.seller_id FROM disputes d JOIN orders o ON o.id=d.order_id WHERE d.id=?", (ctx.id,)).fetchone()
    need(d and (u["id"] in (d["buyer_id"], d["seller_id"]) or u["is_admin"]), "Not found", 404)
    rows = ctx.c.execute("SELECT mime, data FROM dispute_photos WHERE dispute_id=? ORDER BY id", (ctx.id,)).fetchall()
    n = int(ctx.m.group(2))
    need(1 <= n <= len(rows), "Not found", 404)
    return Raw(bytes(rows[n - 1]["data"]), rows[n - 1]["mime"], {"Cache-Control": "no-store"})


@route("POST", r"/api/disputes/(\d{1,12})/respond")
def dispute_respond(ctx):
    u = ctx.seller()
    d = ctx.c.execute("SELECT d.*, o.seller_id, o.buyer_id FROM disputes d JOIN orders o ON o.id=d.order_id WHERE d.id=?", (ctx.id,)).fetchone()
    need(d and d["seller_id"] == u["id"], "Not found", 404)
    need(d["status"] == "open", "This problem report is already closed", 409)
    ctx.c.execute("UPDATE disputes SET seller_response=? WHERE id=?", (text(ctx.body.get("response"), "Response", 800), ctx.id))
    notify(ctx.c, d["buyer_id"], "dispute_reply", f"Seller replied on order #{d['order_id']}", "", "#/orders")
    _notify_admins(ctx.c, "dispute_reply", f"Seller responded on order #{d['order_id']}", "", "#/admin/disputes")
    return {"ok": True}

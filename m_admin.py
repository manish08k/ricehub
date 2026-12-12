"""Admin panel API: overview, seller verification, disputes, withdrawals, users, moderation, market rates, message outbox."""
import re

from core import (route, Raw, need, num, text, choice, now, notify, ledger_add, balance, VARIETIES, PLANS, transaction)
from orders_core import resolve_dispute_money


@route("GET", r"/api/admin/overview")
def overview(ctx):
    ctx.admin()
    c = ctx.c
    one = lambda sql, *a: c.execute(sql, a).fetchone()[0]
    return {
        "users": one("SELECT COUNT(*) FROM users"), "sellers": one("SELECT COUNT(*) FROM users WHERE role IN ('farmer','fpo','miller')"),
        "verified_sellers": one("SELECT COUNT(*) FROM users WHERE verified=1"), "listings": one("SELECT COUNT(*) FROM listings WHERE active=1"),
        "orders": one("SELECT COUNT(*) FROM orders"), "orders_30d": one("SELECT COUNT(*) FROM orders WHERE created_at>?", now() - 30 * 86400),
        "gmv": round(one("SELECT COALESCE(SUM(subtotal),0) FROM orders WHERE status='delivered'"), 2),
        "gmv_30d": round(one("SELECT COALESCE(SUM(subtotal),0) FROM orders WHERE status='delivered' AND created_at>?", now() - 30 * 86400), 2),
        "escrow_held": balance(c, None, "escrow"),
        "revenue": {"fees": round(one("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id IS NULL AND kind='sale_fee'"), 2),
                    "promotions": round(one("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id IS NULL AND kind='promotion'"), 2),
                    "referral_cost": round(one("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id IS NULL AND kind='referral_cost'"), 2),
                    "net": balance(c, None, "revenue")},
        "pending_kyc": one("SELECT COUNT(*) FROM kyc WHERE status='pending'"), "open_disputes": one("SELECT COUNT(*) FROM disputes WHERE status='open'"),
        "pending_withdrawals": one("SELECT COUNT(*) FROM withdrawals WHERE status='requested'"),
        "unpaid_orders": one("SELECT COUNT(*) FROM orders WHERE status='placed' AND payment_status='unpaid'"),
        "open_rfqs": one("SELECT COUNT(*) FROM rfqs WHERE status='open'"),
    }


@route("GET", r"/api/admin/traffic")
def traffic(ctx):
    """Last 30 days of page loads on the public pages: which crawlers (Google, ChatGPT search, Perplexity, Claude...) read the site, and where people came from."""
    ctx.admin()
    import time
    since = time.strftime("%Y-%m-%d", time.gmtime(now() - 30 * 86400))
    rows = ctx.c.execute("SELECT kind, name, SUM(n) AS n FROM visits WHERE day>=? GROUP BY kind, name ORDER BY n DESC", (since,)).fetchall()
    return {"days": 30, "bots": [{"name": r["name"], "n": r["n"]} for r in rows if r["kind"] == "bot"],
            "sources": [{"name": r["name"], "n": r["n"]} for r in rows if r["kind"] == "visit"]}


# ---------------------------------------------------------------- seller verification
@route("GET", r"/api/admin/kyc")
def kyc_queue(ctx):
    ctx.admin()
    rows = ctx.c.execute("""SELECT k.user_id, k.legal_name, k.entity_type, k.gstin, k.fssai, k.bank_holder, k.ifsc, k.account_last4, k.doc_mime, k.status,
                            k.admin_note, k.submitted_at, u.name, u.email, u.role, u.city, u.state FROM kyc k JOIN users u ON u.id=k.user_id
                            ORDER BY (k.status='pending') DESC, k.submitted_at DESC LIMIT 100""").fetchall()
    return {"items": [dict(r) for r in rows]}


@route("GET", r"/api/admin/kyc/(\d{1,12})/doc")
def kyc_doc(ctx):
    ctx.admin()
    r = ctx.c.execute("SELECT doc_mime, doc_data FROM kyc WHERE user_id=?", (ctx.id,)).fetchone()
    need(r, "Not found", 404)
    return Raw(bytes(r["doc_data"]), r["doc_mime"], {"Cache-Control": "no-store", "Content-Disposition": "inline"})


@route("POST", r"/api/admin/kyc/(\d{1,12})/decide")
def kyc_decide(ctx):
    ctx.admin()
    decision = choice(ctx.body.get("decision"), ("approved", "rejected"), "decision")
    note = text(ctx.body.get("note"), "Note", 300, decision == "rejected")
    with ctx.tx():
        k = ctx.c.execute("SELECT * FROM kyc WHERE user_id=?", (ctx.id,)).fetchone()
        need(k, "Not found", 404)
        ctx.c.execute("UPDATE kyc SET status=?, admin_note=?, reviewed_at=? WHERE user_id=?", (decision, note, now(), ctx.id))
        ctx.c.execute("UPDATE users SET verified=? WHERE id=?", (1 if decision == "approved" else 0, ctx.id))
        notify(ctx.c, ctx.id, "kyc_decision", "You are now a verified seller ✔" if decision == "approved" else "Verification needs changes",
               note or "Buyers will now see your verified badge and you can withdraw earnings.", "#/sell/verify")
    return {"ok": True}


# ---------------------------------------------------------------- disputes
@route("GET", r"/api/admin/disputes")
def disputes(ctx):
    ctx.admin()
    rows = ctx.c.execute("""SELECT d.*, o.listing_title, o.subtotal, o.payment_status, o.payment_method, o.status AS order_status, o.qty_kg,
                            (SELECT name FROM users WHERE id=o.buyer_id) AS buyer, (SELECT name FROM users WHERE id=o.seller_id) AS seller,
                            (SELECT COUNT(*) FROM dispute_photos p WHERE p.dispute_id=d.id) AS photos
                            FROM disputes d JOIN orders o ON o.id=d.order_id ORDER BY (d.status='open') DESC, d.id DESC LIMIT 100""").fetchall()
    return {"items": [dict(r) for r in rows]}


@route("POST", r"/api/admin/disputes/(\d{1,12})/resolve")
def resolve(ctx):
    ctx.admin()
    resolution = choice(ctx.body.get("resolution"), ("refund", "release", "partial"), "decision")
    note = text(ctx.body.get("note"), "Note", 400)
    with ctx.tx():
        d = ctx.c.execute("SELECT * FROM disputes WHERE id=?", (ctx.id,)).fetchone()
        need(d and d["status"] == "open", "Dispute not found or already closed", 404)
        o = ctx.c.execute("SELECT * FROM orders WHERE id=?", (d["order_id"],)).fetchone()
        amount = num(ctx.body.get("refund_amount") or 0, "Refund amount", 0, o["subtotal"]) if resolution == "partial" else 0
        resolve_dispute_money(ctx.c, o, resolution, amount)
        ctx.c.execute("UPDATE disputes SET status='resolved', resolution=?, refund_amount=?, admin_note=?, resolved_at=? WHERE id=?",
                      (resolution, amount if resolution == "partial" else (o["subtotal"] if resolution == "refund" else 0), note, now(), d["id"]))
        for uid in (o["buyer_id"], o["seller_id"]):
            notify(ctx.c, uid, "dispute_resolved", f"Problem on order #{o['id']} was resolved", note, "#/orders")
    return {"ok": True}


# ---------------------------------------------------------------- withdrawals
@route("GET", r"/api/admin/withdrawals")
def withdrawals(ctx):
    ctx.admin()
    rows = ctx.c.execute("""SELECT w.*, u.name, u.email, k.bank_holder, k.ifsc, k.account_last4 FROM withdrawals w JOIN users u ON u.id=w.user_id
                            LEFT JOIN kyc k ON k.user_id=w.user_id ORDER BY (w.status='requested') DESC, w.id DESC LIMIT 100""").fetchall()
    return {"items": [dict(r) for r in rows]}


@route("POST", r"/api/admin/withdrawals/(\d{1,12})/decide")
def withdrawal_decide(ctx):
    ctx.admin()
    decision = choice(ctx.body.get("decision"), ("paid", "rejected"), "decision")
    with ctx.tx():
        w = ctx.c.execute("SELECT * FROM withdrawals WHERE id=?", (ctx.id,)).fetchone()
        need(w and w["status"] == "requested", "Request not found or already handled", 404)
        ctx.c.execute("UPDATE withdrawals SET status=?, note=?, updated_at=? WHERE id=?", (decision, text(ctx.body.get("note"), "Note", 200, False), now(), w["id"]))
        if decision == "rejected":   # give the money back
            ledger_add(ctx.c, w["user_id"], "earnings", w["amount"], "withdrawal_reversed", "withdrawal", w["id"], "Withdrawal was not processed")
        notify(ctx.c, w["user_id"], "withdrawal", f"Withdrawal of ₹{w['amount']:g} {decision}", "", "#/sell/wallet")
    return {"ok": True}


# ---------------------------------------------------------------- users + moderation
@route("GET", r"/api/admin/users")
def users(ctx):
    ctx.admin()
    q = f"%{ctx.q.get('q', '').strip()}%"
    rows = ctx.c.execute("""SELECT id, name, email, role, city, state, plan, verified, suspended, is_admin, created_at,
                            (SELECT COUNT(*) FROM orders WHERE buyer_id=users.id OR seller_id=users.id) AS orders FROM users
                            WHERE name LIKE ? OR email LIKE ? ORDER BY id DESC LIMIT 100""", (q, q)).fetchall()
    return {"items": [dict(r) for r in rows]}


@route("POST", r"/api/admin/users/(\d{1,12})/suspend")
def suspend(ctx):
    a = ctx.admin()
    need(ctx.id != a["id"], "You cannot suspend yourself")
    on = 1 if ctx.body.get("suspend") else 0
    with ctx.tx():
        t = ctx.c.execute("SELECT is_admin FROM users WHERE id=?", (ctx.id,)).fetchone()
        need(t and not t["is_admin"], "User not found", 404)
        ctx.c.execute("UPDATE users SET suspended=? WHERE id=?", (on, ctx.id))
        if on:
            ctx.c.execute("DELETE FROM sessions WHERE user_id=?", (ctx.id,))
    return {"ok": True}


@route("GET", r"/api/admin/listings")
def admin_listings(ctx):
    ctx.admin()
    q = f"%{ctx.q.get('q', '').strip()}%"
    rows = ctx.c.execute("""SELECT l.id, l.title, l.variety, l.retail_price, l.stock_kg, l.hidden, l.active, l.promoted_until, u.name AS seller
                            FROM listings l JOIN users u ON u.id=l.seller_id WHERE l.title LIKE ? OR u.name LIKE ? ORDER BY l.id DESC LIMIT 100""", (q, q)).fetchall()
    return {"items": [dict(r) for r in rows]}


@route("POST", r"/api/admin/listings/(\d{1,12})/hide")
def hide_listing(ctx):
    ctx.admin()
    ctx.c.execute("UPDATE listings SET hidden=? WHERE id=?", (1 if ctx.body.get("hide") else 0, ctx.id))
    return {"ok": True}


# ---------------------------------------------------------------- mandi reference rates
@route("GET", r"/api/admin/mandi")
def mandi_list(ctx):
    ctx.admin()
    rows = ctx.c.execute("SELECT * FROM mandi_rates ORDER BY rate_date DESC, id DESC LIMIT 200").fetchall()
    return {"items": [dict(r) for r in rows]}


@route("POST", r"/api/admin/mandi")
def mandi_add(ctx):
    """Add reference rates by hand or in bulk (e.g. copied from Agmarknet). body: {rows:[{variety,state,price_per_kg,rate_date,source}]}"""
    ctx.admin()
    rows = ctx.body.get("rows")
    need(isinstance(rows, list) and 0 < len(rows) <= 500, "Send between 1 and 500 rows")
    clean = []
    for r in rows:
        need(isinstance(r, dict), "Invalid row")
        date = text(r.get("rate_date"), "Date", 10)
        need(re.fullmatch(r"\d{4}-\d{2}-\d{2}", date), "Dates must look like 2026-11-30")
        clean.append((choice(r.get("variety"), VARIETIES, "variety"), text(r.get("state"), "State", 60, False),
                      num(r.get("price_per_kg"), "Price", 0.01, 100000), date, text(r.get("source"), "Source", 80)))
    with ctx.tx():
        ctx.c.executemany("INSERT INTO mandi_rates(variety,state,price_per_kg,rate_date,source,is_demo) VALUES(?,?,?,?,?,0)", clean)
    return {"added": len(clean)}


@route("POST", r"/api/admin/mandi/(\d{1,12})/delete")
def mandi_delete(ctx):
    ctx.admin()
    ctx.c.execute("DELETE FROM mandi_rates WHERE id=?", (ctx.id,))
    return {"ok": True}


# ---------------------------------------------------------------- message outbox
@route("GET", r"/api/admin/outbox")
def outbox(ctx):
    ctx.admin()
    rows = ctx.c.execute("SELECT * FROM outbox ORDER BY id DESC LIMIT 100").fetchall()
    return {"items": [dict(r) for r in rows]}

"""Growth features: wallet, promotions, seller analytics, price trends, notifications, referrals."""
import datetime

from core import (R, route, need, num, text, now, notify, ledger_add, balance, )
from m_market import market_info

IST = 19800  # India Standard Time offset in seconds. Dates in analytics are shown in IST.


def promo_rate(user):
    disc = {"free": 0.0, "pro": R["promo_discount_pro"] / 100, "business": R["promo_discount_business"] / 100}[user["plan"]]
    return round(R["promo_per_day"] * (1 - disc), 2)


# ---------------------------------------------------------------- notifications
@route("GET", r"/api/notifications")
def notifications(ctx):
    u = ctx.auth()
    rows = ctx.c.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50", (u["id"],)).fetchall()
    unread = ctx.c.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", (u["id"],)).fetchone()[0]
    return {"notifications": [dict(r) for r in rows], "unread": unread}


@route("POST", r"/api/notifications/read")
def mark_read(ctx):
    u = ctx.auth()
    ctx.c.execute("UPDATE notifications SET read=1 WHERE user_id=?", (u["id"],))
    return {"ok": True}


@route("GET", r"/api/unread")
def unread(ctx):
    u = ctx.auth()
    n = ctx.c.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", (u["id"],)).fetchone()[0]
    m = ctx.c.execute("""SELECT COUNT(*) FROM messages m JOIN conversations cv ON cv.id=m.conv_id WHERE m.read_at IS NULL AND m.sender_id<>?
                         AND (cv.buyer_id=? OR cv.seller_id=?)""", (u["id"], u["id"], u["id"])).fetchone()[0]
    return {"notifications": n, "messages": m}


# ---------------------------------------------------------------- wallet
@route("GET", r"/api/wallet")
def wallet(ctx):
    u, c = ctx.auth(), ctx.c
    held = c.execute("SELECT COALESCE(SUM(seller_payout),0) FROM orders WHERE seller_id=? AND payment_status='held'", (u["id"],)).fetchone()[0]
    ledger = c.execute("SELECT kind, bucket, amount, note, ref_type, ref_id, created_at FROM ledger WHERE user_id=? ORDER BY id DESC LIMIT 60", (u["id"],)).fetchall()
    wd = c.execute("SELECT * FROM withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 20", (u["id"],)).fetchall()
    return {"earnings": balance(c, u["id"], "earnings"), "credit": balance(c, u["id"], "credit"), "in_escrow": round(held, 2),
            "ledger": [dict(r) for r in ledger], "withdrawals": [dict(r) for r in wd], "verified": bool(u["verified"]),
            "promo_rate": promo_rate(u), "min_withdrawal": R["min_withdrawal"]}


@route("POST", r"/api/wallet/withdraw")
def withdraw(ctx):
    u = ctx.seller()
    need(u["verified"], "Complete seller verification before withdrawing", 403)
    amount = round(num(ctx.body.get("amount"), "Amount", R["min_withdrawal"]), 2)
    with ctx.tx():
        need(amount <= balance(ctx.c, u["id"], "earnings"), "That is more than your available balance", 409)
        wid = ctx.c.execute("INSERT INTO withdrawals(user_id,amount,created_at,updated_at) VALUES(?,?,?,?)", (u["id"], amount, now(), now())).lastrowid
        ledger_add(ctx.c, u["id"], "earnings", -amount, "withdrawal", "withdrawal", wid, "Withdrawal to your bank account")
        for a in ctx.c.execute("SELECT id FROM users WHERE is_admin=1").fetchall():
            notify(ctx.c, a["id"], "withdrawal_new", f"Withdrawal request ₹{amount:g}", u["name"], "#/admin/withdrawals")
    return {"id": wid}


# ---------------------------------------------------------------- promotions
@route("POST", r"/api/listings/(\d{1,12})/promote")
def promote(ctx):
    """Pay to show a product first in search results (marked 'Sponsored'). Paid from bonus credit first, then earnings."""
    u = ctx.seller()
    days = int(num(ctx.body.get("days"), "Days", 1, R["max_promo_days"]))
    with ctx.tx():
        l = ctx.c.execute("SELECT * FROM listings WHERE id=? AND seller_id=? AND active=1", (ctx.id, u["id"])).fetchone()
        need(l, "Product not found", 404)
        cost = round(days * promo_rate(u), 2)
        credit, earn = balance(ctx.c, u["id"], "credit"), max(balance(ctx.c, u["id"], "earnings"), 0)
        need(credit + earn >= cost, f"You need ₹{cost:g} in your wallet. Earnings and bonus credit add up to ₹{credit + earn:g}.", 402)
        from_credit = min(credit, cost)
        if from_credit:
            ledger_add(ctx.c, u["id"], "credit", -from_credit, "promotion", "listing", l["id"], f"Promoted '{l['title']}' for {days} days")
        if cost - from_credit:
            ledger_add(ctx.c, u["id"], "earnings", -(cost - from_credit), "promotion", "listing", l["id"], f"Promoted '{l['title']}' for {days} days")
        ledger_add(ctx.c, None, "revenue", cost, "promotion", "listing", l["id"])
        until = max(now(), l["promoted_until"]) + days * 86400
        ctx.c.execute("UPDATE listings SET promoted_until=? WHERE id=?", (until, l["id"]))
    return {"promoted_until": until, "cost": cost}


# ---------------------------------------------------------------- seller analytics
@route("GET", r"/api/seller/analytics")
def analytics(ctx):
    u, c = ctx.seller(), ctx.c
    days = int(num(ctx.q.get("days") or 30, "days", 7, 180))
    today = datetime.datetime.utcfromtimestamp(now() + IST).date()
    first = today - datetime.timedelta(days=days - 1)
    since = int(datetime.datetime.combine(first, datetime.time()).replace(tzinfo=datetime.timezone.utc).timestamp()) - IST
    live = "status NOT IN ('rejected','cancelled','refunded') AND seller_id=?"
    rows = c.execute(f"""SELECT date(created_at+{IST},'unixepoch') d, COUNT(*) n, SUM(subtotal) rev FROM orders
                         WHERE {live} AND created_at>=? GROUP BY d""", (u["id"], since)).fetchall()
    by_day = {r["d"]: r for r in rows}
    daily = []
    for i in range(days):
        d = (first + datetime.timedelta(days=i)).isoformat()
        r = by_day.get(d)
        daily.append({"date": d, "orders": r["n"] if r else 0, "revenue": round(r["rev"], 2) if r else 0})
    tot = c.execute(f"SELECT COUNT(*) n, COALESCE(SUM(subtotal),0) rev, COALESCE(SUM(qty_kg),0) kg FROM orders WHERE {live} AND created_at>=?", (u["id"], since)).fetchone()
    top = c.execute(f"""SELECT COALESCE(listing_id,0) listing_id, listing_title title, SUM(subtotal) revenue, SUM(qty_kg) kg, COUNT(*) orders
                        FROM orders WHERE {live} AND created_at>=? GROUP BY COALESCE(listing_id,0), listing_title ORDER BY revenue DESC LIMIT 6""", (u["id"], since)).fetchall()
    buyers = c.execute(f"SELECT buyer_id, COUNT(*) n, SUM(subtotal) rev FROM orders WHERE {live} GROUP BY buyer_id", (u["id"],)).fetchall()
    repeat = [b for b in buyers if b["n"] >= 2]
    top_buyers = c.execute(f"""SELECT (SELECT name FROM users WHERE id=buyer_id) name, COUNT(*) orders, SUM(subtotal) revenue FROM orders WHERE {live}
                               GROUP BY buyer_id ORDER BY revenue DESC LIMIT 5""", (u["id"],)).fetchall()
    stock = c.execute("""SELECT id, title, stock_kg, min_order_kg, views,
                         (SELECT COUNT(*) FROM orders o WHERE o.listing_id=listings.id AND o.status NOT IN ('rejected','cancelled')) AS orders
                         FROM listings WHERE seller_id=? AND active=1 ORDER BY stock_kg""", (u["id"],)).fetchall()
    low = [dict(s) | {"out": s["stock_kg"] <= 0} for s in stock if s["stock_kg"] < max(100, s["min_order_kg"] * 4)]
    funnel = [{"id": s["id"], "title": s["title"], "views": s["views"], "orders": s["orders"],
               "conversion": round(100 * s["orders"] / s["views"], 1) if s["views"] else None} for s in stock]
    return {"days": days, "daily": daily, "orders": tot["n"], "revenue": round(tot["rev"], 2), "kg": tot["kg"],
            "avg_order": round(tot["rev"] / tot["n"], 2) if tot["n"] else 0, "top_products": [dict(r) for r in top],
            "buyers": len(buyers), "repeat_buyers": len(repeat), "repeat_rate": round(100 * len(repeat) / len(buyers)) if buyers else 0,
            "top_buyers": [dict(r) for r in top_buyers], "low_stock": low, "funnel": funnel}


# ---------------------------------------------------------------- price trends
@route("GET", r"/api/prices")
def prices(ctx):
    """Weekly average price actually paid on RiceHub (weighted by quantity), plus mandi reference rates entered by the admin."""
    c = ctx.c
    variety = text(ctx.q.get("variety"), "Variety", 40)
    days = int(num(ctx.q.get("days") or 90, "days", 14, 365))
    since = now() - days * 86400
    weekly = c.execute("""SELECT date(created_at,'unixepoch','weekday 0','-6 days') AS week, SUM(unit_price*qty_kg)/SUM(qty_kg) AS avg, COUNT(*) AS orders
                          FROM orders WHERE variety=? AND is_sample=0 AND status NOT IN ('rejected','cancelled') AND created_at>=?
                          GROUP BY week HAVING COUNT(*)>=2 ORDER BY week""", (variety, since)).fetchall()
    mandi = c.execute("""SELECT rate_date AS date, AVG(price_per_kg) AS price, MAX(is_demo) AS demo FROM mandi_rates WHERE variety=? AND rate_date>=?
                         GROUP BY rate_date ORDER BY rate_date""", (variety, datetime.date.fromtimestamp(since).isoformat())).fetchall()
    return {"variety": variety, "weekly": [{"week": r["week"], "avg": round(r["avg"], 2), "orders": r["orders"]} for r in weekly],
            "mandi": [{"date": r["date"], "price": round(r["price"], 2)} for r in mandi], "demo": any(r["demo"] for r in mandi),
            "latest": market_info(c, variety)}


# ---------------------------------------------------------------- referrals
@route("GET", r"/api/referrals")
def referrals(ctx):
    u, c = ctx.auth(), ctx.c
    joined = c.execute("SELECT COUNT(*) FROM users WHERE referred_by=?", (u["id"],)).fetchone()[0]
    rewarded = c.execute("SELECT COUNT(*) FROM users WHERE referred_by=? AND referral_rewarded=1", (u["id"],)).fetchone()[0]
    earned = c.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id=? AND kind='referral_bonus'", (u["id"],)).fetchone()[0]
    return {"code": u["ref_code"], "joined": joined, "rewarded": rewarded, "earned": round(earned, 2),
            "referrer_bonus": R["referrer_bonus"], "referee_bonus": R["referee_bonus"]}

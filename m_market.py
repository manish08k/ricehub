"""Accounts, profiles, listings (quality details, samples, GST), search with distance, photos, lab reports, seller pages."""
import os
import re

import geo
from buildid import build_id
from core import (R, route, ApiError, Raw, need, num, text, choice, data_url, now, db, hash_pw, check_pw, new_session, new_ref_code,
                  login_throttle, user_public, gstin_ok, meta_get, PLANS, VARIETIES, GRADES, ALL_ROLES, SELLER_ROLES, BUYER_ROLES, LANGS,
                  PAY_METHODS, )

PHONE_RX = re.compile(r"[+0-9 \-]{7,20}")


# ---------------------------------------------------------------- meta
@route("GET", r"/api/meta")
def meta(ctx):
    return {"varieties": VARIETIES, "grades": GRADES, "plans": PLANS, "seller_roles": sorted(SELLER_ROLES), "buyer_roles": sorted(BUYER_ROLES),
            "langs": list(LANGS), "cities": geo.CITY_NAMES, "states": geo.STATE_NAMES, "demo": meta_get(ctx.c, "demo") == "1",
            "promo_per_day": R["promo_per_day"], "auto_confirm_days": R["auto_confirm_days"], "unpaid_cancel_hours": R["unpaid_cancel_hours"],
            "simple": os.environ.get("RICEHUB_SIMPLE", "1") != "0", "build": build_id(), "support_whatsapp": "".join(ch for ch in os.environ.get("RICEHUB_SUPPORT_WHATSAPP", "") if ch.isdigit())[:15], "referrer_bonus": R["referrer_bonus"], "referee_bonus": R["referee_bonus"], "payments": "sandbox" if not __import__("orders_core").LIVE else "live"}


# ---------------------------------------------------------------- accounts
def _phone(v):
    v = text(v, "Phone", 20, False)
    need(not v or PHONE_RX.fullmatch(v), "Enter a valid phone number")
    return v


@route("POST", r"/api/register")
def register(ctx):
    b, c = ctx.body, ctx.c
    name, email = text(b.get("name"), "Name", 80), text(b.get("email"), "Email", 120).lower()
    need(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email), "Enter a valid email")
    pw = b.get("password") or ""
    need(isinstance(pw, str) and len(pw) >= 8, "Password must be at least 8 characters")
    role = choice(b.get("role"), ALL_ROLES, "account type")
    lang = b.get("lang") if b.get("lang") in LANGS else "en"
    referrer = None
    if b.get("ref"):
        referrer = c.execute("SELECT id FROM users WHERE ref_code=?", (str(b["ref"]).strip().upper(),)).fetchone()
    try:
        cur = c.execute(
            "INSERT INTO users(name,email,pw_hash,role,phone,city,state,address,lang,ref_code,referred_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (name, email, hash_pw(pw), role, _phone(b.get("phone")), text(b.get("city"), "City", 60, False), text(b.get("state"), "State", 60, False),
             text(b.get("address"), "Address", 300, False), lang, new_ref_code(c), referrer["id"] if referrer else None, now()))
    except Exception as e:
        if "UNIQUE" in str(e):
            raise ApiError(409, "An account with this email already exists")
        raise
    u = c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return {"token": new_session(c, u["id"]), "user": user_public(u)}


@route("POST", r"/api/login")
def login(ctx):
    email = text(ctx.body.get("email"), "Email", 120).lower()
    key = (ctx.ip, email)
    login_throttle(key)
    u = ctx.c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    pw = ctx.body.get("password")
    if not (u and isinstance(pw, str) and check_pw(pw, u["pw_hash"])):
        login_throttle(key, failed=True)
        raise ApiError(401, "Wrong email or password")
    need(not u["suspended"], "This account has been suspended. Contact support.", 403)
    return {"token": new_session(ctx.c, u["id"]), "user": user_public(u)}


@route("POST", r"/api/logout")
def logout(ctx):
    if ctx.token:
        ctx.c.execute("DELETE FROM sessions WHERE token=?", (ctx.token,))
    return {"ok": True}


@route("GET", r"/api/me")
def me(ctx):
    return {"user": user_public(ctx.auth())}


@route("PUT", r"/api/me")
def update_me(ctx):
    u, b = ctx.auth(), ctx.body
    gstin = text(b.get("gstin"), "GSTIN", 15, False).upper()
    need(not gstin or gstin_ok(gstin), "That GSTIN is not valid. Check all 15 characters.")
    lang = b.get("lang") if b.get("lang") in LANGS else u["lang"]
    ctx.c.execute("UPDATE users SET name=?, phone=?, city=?, state=?, address=?, gstin=?, lang=?, notify_whatsapp=?, notify_sms=? WHERE id=?",
                  (text(b.get("name"), "Name", 80), _phone(b.get("phone")), text(b.get("city"), "City", 60, False), text(b.get("state"), "State", 60, False),
                   text(b.get("address"), "Address", 300, False), gstin, lang, 1 if b.get("notify_whatsapp") else 0,
                   1 if b.get("notify_sms") else 0, u["id"]))
    return {"user": user_public(ctx.c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone())}


@route("POST", r"/api/plan")
def change_plan(ctx):
    u = ctx.seller()
    plan = choice(ctx.body.get("plan"), PLANS, "plan")
    limit = PLANS[plan]["listing_limit"]
    n = ctx.c.execute("SELECT COUNT(*) FROM listings WHERE seller_id=? AND active=1", (u["id"],)).fetchone()[0]
    need(limit is None or n <= limit, f"You have more than {limit} active listings. Remove some before downgrading.", 409)
    # DEMO: plan changes are instant and free. Connect subscription billing here before going live.
    ctx.c.execute("UPDATE users SET plan=? WHERE id=?", (plan, u["id"]))
    return {"user": user_public(ctx.c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone())}


# ---------------------------------------------------------------- listings
LISTING_SELECT = """
SELECT l.*, u.name AS seller_name, u.role AS seller_role, u.plan AS seller_plan, u.verified AS seller_verified,
  u.city AS seller_city, u.state AS seller_state,
  EXISTS(SELECT 1 FROM listing_images i WHERE i.listing_id=l.id) AS has_image,
  EXISTS(SELECT 1 FROM listing_files f WHERE f.listing_id=l.id) AS has_lab,
  (SELECT ROUND(AVG(rating),1) FROM reviews r WHERE r.listing_id=l.id) AS avg_rating,
  (SELECT COUNT(*) FROM reviews r WHERE r.listing_id=l.id) AS review_count,
  (SELECT ROUND(AVG(rating),1) FROM reviews r WHERE r.seller_id=l.seller_id) AS seller_rating,
  (SELECT COUNT(*) FROM reviews r WHERE r.seller_id=l.seller_id) AS seller_reviews,
  st.orders AS st_orders, st.fast_reply_pct AS st_fast, st.on_time_pct AS st_ontime, st.score AS st_score, COALESCE(st.slow,0) AS st_slow
FROM listings l JOIN users u ON u.id=l.seller_id LEFT JOIN seller_stats st ON st.seller_id=l.seller_id
"""
PUBLIC_FIELDS = ("id", "seller_id", "title", "variety", "grade", "description", "city", "state", "retail_price", "wholesale_price",
                 "wholesale_min_kg", "min_order_kg", "stock_kg", "harvest_year", "moisture_pct", "broken_pct", "grain_length_mm",
                 "gst_rate", "sample_kg", "has_image", "has_lab", "avg_rating", "review_count", "created_at")


def seller_badges(r):
    """Plain-language reliability badges, shown only when there is enough history to be fair (3+ orders)."""
    out = []
    if (r["st_orders"] or 0) >= 3:
        if r["st_fast"] is not None and r["st_fast"] >= 80:
            out.append("fast_replies")
        if r["st_ontime"] is not None and r["st_ontime"] >= 80:
            out.append("ships_on_time")
    return out


def listing_out(r, owner=False):
    d = {k: r[k] for k in PUBLIC_FIELDS}
    d["has_image"], d["has_lab"] = bool(d["has_image"]), bool(d["has_lab"])
    d["promoted"] = r["promoted_until"] > now()
    d["seller"] = {"id": r["seller_id"], "name": r["seller_name"], "role": r["seller_role"], "plan": r["seller_plan"],
                   "verified": bool(r["seller_verified"]), "rating": r["seller_rating"], "reviews": r["seller_reviews"],
                   "city": r["seller_city"], "state": r["seller_state"], "badges": seller_badges(r)}
    if owner:
        d.update(views=r["views"], promoted_until=r["promoted_until"], active=r["active"], hidden=r["hidden"])
    return d


def market_info(c, variety, state=""):
    """Reference price context: latest mandi rate entered by admin, and the RiceHub 30-day average (only shown with 3+ orders)."""
    ref = None
    if state:
        ref = c.execute("SELECT * FROM mandi_rates WHERE variety=? AND state=? ORDER BY rate_date DESC, id DESC LIMIT 1", (variety, state)).fetchone()
    ref = ref or c.execute("SELECT * FROM mandi_rates WHERE variety=? ORDER BY rate_date DESC, id DESC LIMIT 1", (variety,)).fetchone()
    a = c.execute("""SELECT SUM(unit_price*qty_kg)/SUM(qty_kg) AS p, COUNT(*) AS n FROM orders WHERE variety=? AND is_sample=0
                     AND status NOT IN ('rejected','cancelled') AND created_at>?""", (variety, now() - 30 * 86400)).fetchone()
    return {"ref": {"price": ref["price_per_kg"], "date": ref["rate_date"], "source": ref["source"], "state": ref["state"], "demo": bool(ref["is_demo"])} if ref else None,
            "platform_avg": round(a["p"], 2) if a["n"] >= 3 and a["p"] else None, "platform_orders": a["n"]}


@route("GET", r"/api/listings")
def listings(ctx):
    q = ctx.q
    where, args = ["l.active=1", "l.hidden=0", "l.stock_kg>0", "u.suspended=0"], []
    if not q.get("seller_id"):
        where.append("COALESCE(st.slow,0)=0")     # sellers who keep cancelling or never reply drop out of search (their own shop page still works)
    if q.get("q"):
        like = f"%{q['q'].strip()}%"
        where.append("(l.title LIKE ? OR l.variety LIKE ? OR l.city LIKE ? OR l.state LIKE ? OR l.description LIKE ? OR u.name LIKE ?)")
        args += [like] * 6
    for key, col in (("variety", "l.variety"), ("grade", "l.grade"), ("seller_role", "u.role"), ("seller_id", "l.seller_id")):
        if q.get(key):
            where.append(f"{col}=?")
            args.append(q[key])
    if q.get("state"):
        where.append("l.state LIKE ?")
        args.append(q["state"])
    if q.get("type") == "wholesale":
        where.append("l.wholesale_price IS NOT NULL")
    if q.get("samples") == "1":
        where.append("l.sample_kg>0")
    if q.get("verified") == "1":
        where.append("u.verified=1")
    if q.get("max_price"):
        where.append("l.retail_price<=?")
        args.append(num(q["max_price"], "max_price", 0))
    if q.get("min_rating"):
        where.append("(SELECT AVG(rating) FROM reviews r WHERE r.listing_id=l.id)>=?")
        args.append(num(q["min_rating"], "min_rating", 0, 5))
    sort = q.get("sort", "")
    t = now()
    promo = f"(l.promoted_until>{t}) DESC, (u.plan='business') DESC, COALESCE(st.score,0.5) DESC, "
    order = {"price_asc": "l.retail_price ASC", "price_desc": "l.retail_price DESC", "newest": "l.created_at DESC",
             "wholesale_asc": "COALESCE(l.wholesale_price, l.retail_price) ASC",
             "rating": "COALESCE((SELECT AVG(rating) FROM reviews r WHERE r.listing_id=l.id),0) DESC"}.get(sort)
    order = order or (promo + "l.created_at DESC")   # default relevance: sponsored, then Business plan, then newest
    rows = ctx.c.execute(f"{LISTING_SELECT} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT 600", args).fetchall()
    out = [listing_out(r) for r in rows]
    near = q.get("near", "").strip()
    origin = None
    if near:
        parts = [p.strip() for p in near.split(",")]
        origin = geo.lookup(parts[0], parts[1] if len(parts) > 1 else "")
        radius = num(q.get("radius") or 0, "radius", 0, 5000)
        for d in out:
            d["distance_km"] = geo.distance_km(origin, geo.lookup(d["city"], d["state"]) or geo.lookup(d["seller"]["city"], d["seller"]["state"]))
        if radius and origin:
            out = [d for d in out if d["distance_km"] is not None and d["distance_km"] <= radius]
        if sort == "distance":
            out.sort(key=lambda d: (d["distance_km"] is None, d["distance_km"] or 0))
    total = len(out)
    limit = int(num(q.get("limit") or 120, "limit", 1, 120))
    offset = int(num(q.get("offset") or 0, "offset", 0, 100000))
    return {"listings": out[offset:offset + limit], "total": min(total, 1000), "near_found": origin is not None}


@route("GET", r"/api/listings/(\d{1,12})")
def listing(ctx):
    r = ctx.c.execute(f"{LISTING_SELECT} WHERE l.id=?", (ctx.id,)).fetchone()
    need(r and r["active"] and not r["hidden"], "Product not found", 404)
    own = ctx.user is not None and ctx.user["id"] == r["seller_id"]
    if not own:
        ctx.c.execute("UPDATE listings SET views=views+1 WHERE id=?", (ctx.id,))
    d = listing_out(r, owner=own)
    d["market"] = market_info(ctx.c, r["variety"], r["state"])
    return {"listing": d}


@route("GET", r"/api/listings/(\d{1,12})/estimate")
def estimate(ctx):
    r = ctx.c.execute("SELECT city, state, seller_id FROM listings WHERE id=?", (ctx.id,)).fetchone()
    need(r, "Product not found", 404)
    seller = ctx.c.execute("SELECT city, state FROM users WHERE id=?", (r["seller_id"],)).fetchone()
    src = geo.lookup(r["city"], r["state"]) or geo.lookup(seller["city"], seller["state"])
    dst = geo.lookup(ctx.q.get("city", ""), ctx.q.get("state", ""))
    km = geo.distance_km(src, dst)
    qty = num(ctx.q.get("qty") or 0, "qty", 0, 1_000_000)
    return {"known": km is not None, "distance_km": km, "eta_days": geo.eta_days(km), "freight_est": geo.freight_estimate(km, qty) if qty else None,
            "from": ", ".join(x for x in (r["city"], r["state"]) if x)}


def _fields(b):
    retail = num(b.get("retail_price"), "Retail price", 0.01, 100000)
    ws = num(b.get("wholesale_price"), "Bulk price", 0.01, 100000, allow_none=True)
    ws_min = num(b.get("wholesale_min_kg"), "Bulk minimum", 1, 10_000_000, allow_none=True)
    need((ws is None) == (ws_min is None), "Set both the bulk price and the bulk minimum, or neither")
    if ws is not None:
        need(ws <= retail, "The bulk price should not be higher than the retail price")
    year = num(b.get("harvest_year"), "Harvest year", 2000, 2100, allow_none=True)
    gst = num(b.get("gst_rate") or 0, "GST rate", 0, 28)
    need(gst in (0, 5), "GST rate must be 0% (loose rice) or 5% (branded, packed rice)")
    return {
        "title": text(b.get("title"), "Title", 100), "variety": choice(b.get("variety"), VARIETIES, "variety"),
        "grade": choice(b.get("grade"), GRADES, "grade"), "description": text(b.get("description"), "Description", 1000, False),
        "city": text(b.get("city"), "City", 60, False), "state": text(b.get("state"), "State", 60, False),
        "retail_price": retail, "wholesale_price": ws, "wholesale_min_kg": ws_min,
        "min_order_kg": num(b.get("min_order_kg") or 1, "Minimum order", 0.5, 1_000_000),
        "stock_kg": num(b.get("stock_kg"), "Stock", 0, 100_000_000), "harvest_year": int(year) if year else None,
        "moisture_pct": num(b.get("moisture_pct"), "Moisture", 0, 40, allow_none=True),
        "broken_pct": num(b.get("broken_pct"), "Broken grain", 0, 100, allow_none=True),
        "grain_length_mm": num(b.get("grain_length_mm"), "Grain length", 0, 15, allow_none=True),
        "gst_rate": gst, "sample_kg": num(b.get("sample_kg") or 0, "Sample size", 0, 10),
    }


def _active_count(c, uid):
    return c.execute("SELECT COUNT(*) FROM listings WHERE seller_id=? AND active=1", (uid,)).fetchone()[0]


@route("POST", r"/api/listings")
def create_listing(ctx):
    u = ctx.seller()
    limit = PLANS[u["plan"]]["listing_limit"]
    need(limit is None or _active_count(ctx.c, u["id"]) < limit,
         f"Your {PLANS[u['plan']]['name']} plan allows {limit} active products. Upgrade to add more.", 402)
    f = _fields(ctx.body)
    cur = ctx.c.execute(f"INSERT INTO listings(seller_id,{','.join(f)},created_at) VALUES(?,{','.join('?' * len(f))},?)", (u["id"], *f.values(), now()))
    return {"id": cur.lastrowid}


def _own(ctx, lid):
    u = ctx.seller()
    l = ctx.c.execute("SELECT * FROM listings WHERE id=? AND seller_id=? AND active=1", (lid, u["id"])).fetchone()
    need(l, "Product not found", 404)
    return u, l


@route("PUT", r"/api/listings/(\d{1,12})")
def update_listing(ctx):
    _own(ctx, ctx.id)
    f = _fields(ctx.body)
    ctx.c.execute(f"UPDATE listings SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), ctx.id))
    return {"ok": True}


@route("DELETE", r"/api/listings/(\d{1,12})")
def delete_listing(ctx):
    _own(ctx, ctx.id)
    ctx.c.execute("UPDATE listings SET active=0 WHERE id=?", (ctx.id,))
    return {"ok": True}


@route("GET", r"/api/my/listings")
def my_listings(ctx):
    u = ctx.seller()
    rows = ctx.c.execute(f"{LISTING_SELECT} WHERE l.seller_id=? AND l.active=1 ORDER BY l.created_at DESC", (u["id"],)).fetchall()
    return {"listings": [listing_out(r, owner=True) for r in rows]}


@route("POST", r"/api/listings/(\d{1,12})/image")
def upload_image(ctx):
    _own(ctx, ctx.id)
    mime, raw = data_url(ctx.body.get("data"), ("image/jpeg", "image/png", "image/webp"), "photo")
    ctx.c.execute("INSERT OR REPLACE INTO listing_images(listing_id,mime,data) VALUES(?,?,?)", (ctx.id, mime, raw))
    if ctx.body.get("thumb"):       # small copy made on the phone; product cards load this one so lists stay light
        tm, traw = data_url(ctx.body["thumb"], ("image/jpeg", "image/png", "image/webp"), "thumbnail")
        need(len(traw) <= 120_000, "Thumbnail is too large")
        ctx.c.execute("INSERT OR REPLACE INTO listing_thumbs(listing_id,mime,data) VALUES(?,?,?)", (ctx.id, tm, traw))
    else:
        ctx.c.execute("DELETE FROM listing_thumbs WHERE listing_id=?", (ctx.id,))
    return {"ok": True}


@route("GET", r"/api/listings/(\d{1,12})/image")
def get_image(ctx):
    r = None
    if ctx.q.get("s") == "thumb":
        r = ctx.c.execute("SELECT i.mime, i.data FROM listing_thumbs i JOIN listings l ON l.id=i.listing_id WHERE i.listing_id=? AND l.active=1 AND l.hidden=0", (ctx.id,)).fetchone()
    r = r or ctx.c.execute("SELECT i.mime, i.data FROM listing_images i JOIN listings l ON l.id=i.listing_id WHERE i.listing_id=? AND l.active=1 AND l.hidden=0",
                           (ctx.id,)).fetchone()
    need(r, "No photo", 404)
    return Raw(bytes(r["data"]), r["mime"], {"Cache-Control": "public, max-age=3600"})


@route("POST", r"/api/listings/(\d{1,12})/lab")
def upload_lab(ctx):
    _own(ctx, ctx.id)
    mime, raw = data_url(ctx.body.get("data"), ("application/pdf", "image/jpeg", "image/png"), "lab report")
    ctx.c.execute("INSERT OR REPLACE INTO listing_files(listing_id,mime,name,data) VALUES(?,?,?,?)",
                  (ctx.id, mime, text(ctx.body.get("name") or "lab-report", "File name", 80), raw))
    return {"ok": True}


@route("GET", r"/api/listings/(\d{1,12})/lab")
def get_lab(ctx):
    r = ctx.c.execute("SELECT f.mime, f.data, f.name FROM listing_files f JOIN listings l ON l.id=f.listing_id WHERE f.listing_id=? AND l.active=1 AND l.hidden=0",
                      (ctx.id,)).fetchone()
    need(r, "No lab report", 404)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", r["name"])[:60] or "lab-report"
    return Raw(bytes(r["data"]), r["mime"], {"Content-Disposition": f'inline; filename="{safe}"'})


# ---------------------------------------------------------------- seller shop page
@route("GET", r"/api/sellers/(\d{1,12})")
def seller_page(ctx):
    c = ctx.c
    r = c.execute("SELECT * FROM users WHERE id=?", (ctx.id,)).fetchone()
    need(r and r["role"] in SELLER_ROLES and not r["suspended"], "Seller not found", 404)
    rating = c.execute("SELECT ROUND(AVG(rating),1) a, COUNT(*) n FROM reviews WHERE seller_id=?", (ctx.id,)).fetchone()
    done = c.execute("SELECT COUNT(*) FROM orders WHERE seller_id=? AND status='delivered'", (ctx.id,)).fetchone()[0]
    products = c.execute("SELECT COUNT(*) FROM listings WHERE seller_id=? AND active=1 AND hidden=0 AND stock_kg>0", (ctx.id,)).fetchone()[0]
    return {"seller": {"id": r["id"], "name": r["name"], "role": r["role"], "city": r["city"], "state": r["state"], "verified": bool(r["verified"]),
                       "since": r["created_at"], "products": products, "rating": rating["a"], "reviews": rating["n"], "completed_orders": done}}

"""Owner controls: settings (fees, timings, delivery rates), homepage content, and offer codes."""
import json
import re

from core import R, SETTINGS_SPEC, route, need, num, text, now, transaction, settings_apply, ApiError
from m_market import LISTING_SELECT, listing_out

HOME_FIELDS = {"hero_title": 90, "hero_sub": 220, "announcement": 140}
LINK_RX = re.compile(r"^(#/[\w\-/?=&%.,+ ]{0,200}|https://[^\s<>\"']{4,300})$")
TONES = ("green", "gold", "dark")


def _link(v, what="Link"):
    v = (v or "").strip()
    need(not v or LINK_RX.match(v), f"{what} must start with #/ (a page in RiceHub) or https://")
    return v


def home_content(c):
    r = c.execute("SELECT v FROM meta WHERE k='home'").fetchone()
    try:
        d = json.loads(r["v"]) if r else {}
    except ValueError:
        d = {}
    out = {k: str(d.get(k, ""))[:n] for k, n in HOME_FIELDS.items()}
    out["announcement_link"] = d.get("announcement_link", "") if LINK_RX.match(d.get("announcement_link", "") or "") else ""
    out["banners"] = [{"title": str(b.get("title", ""))[:50], "text": str(b.get("text", ""))[:100], "link": b.get("link", "") if LINK_RX.match(b.get("link", "") or "") else "",
                       "tone": b.get("tone") if b.get("tone") in TONES else "green"} for b in (d.get("banners") or [])[:4] if isinstance(b, dict) and b.get("title")]
    out["featured_ids"] = [int(i) for i in (d.get("featured_ids") or [])[:10] if isinstance(i, int)]
    out["show_offers"] = bool(d.get("show_offers", True))
    return out


def live_offers(c):
    t = now()
    rows = c.execute("SELECT * FROM coupons WHERE public=1 AND active=1 AND (starts_at=0 OR starts_at<=?) AND (ends_at=0 OR ends_at>=?) ORDER BY created_at DESC LIMIT 6", (t, t)).fetchall()
    return [{"code": r["code"], "label": r["label"] or coupon_text(r), "text": coupon_text(r), "ends_at": r["ends_at"]} for r in rows]


def coupon_text(r):
    off = f"{r['value']:g}% off" if r["kind"] == "percent" else f"₹{r['value']:g} off"
    extra = []
    if r["max_discount"] and r["kind"] == "percent":
        extra.append(f"up to ₹{r['max_discount']:g}")
    if r["min_order"]:
        extra.append(f"on orders of ₹{r['min_order']:g}+")
    return off + (" " + ", ".join(extra) if extra else "") + " · online payment"


@route("GET", r"/api/site")
def site(ctx):
    h = home_content(ctx.c)
    featured = []
    if h["featured_ids"]:
        ids = h["featured_ids"]
        rows = ctx.c.execute(f"{LISTING_SELECT} WHERE l.id IN ({','.join('?' * len(ids))}) AND l.active=1 AND l.hidden=0 AND l.stock_kg>0 AND u.suspended=0", ids).fetchall()
        byid = {r["id"]: listing_out(r) for r in rows}
        featured = [byid[i] for i in ids if i in byid]
    return {"home": h, "offers": live_offers(ctx.c) if h["show_offers"] else [], "featured": featured}


@route("PUT", r"/api/admin/site")
def save_site(ctx):
    ctx.admin()
    b = ctx.body.get("home") or {}
    need(isinstance(b, dict), "Bad request")
    d = {k: text(b.get(k), k.replace("_", " "), n, False) for k, n in HOME_FIELDS.items()}
    d["announcement_link"] = _link(b.get("announcement_link"), "Announcement link")
    banners = b.get("banners") or []
    need(isinstance(banners, list) and len(banners) <= 4, "Up to 4 banners")
    d["banners"] = []
    for x in banners:
        need(isinstance(x, dict), "Bad banner")
        if not str(x.get("title", "")).strip():
            continue
        d["banners"].append({"title": text(x.get("title"), "Banner title", 50), "text": text(x.get("text"), "Banner text", 100, False),
                             "link": _link(x.get("link"), "Banner link"), "tone": x.get("tone") if x.get("tone") in TONES else "green"})
    ids = b.get("featured_ids") or []
    need(isinstance(ids, list) and len(ids) <= 10 and all(isinstance(i, int) for i in ids), "Choose up to 10 products")
    d["featured_ids"] = list(dict.fromkeys(ids))
    d["show_offers"] = bool(b.get("show_offers", True))
    with ctx.tx():
        ctx.c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('home',?)", (json.dumps(d),))
    return {"home": home_content(ctx.c)}


# ---------------------------------------------------------------- settings
def _setting_rows(c):
    saved = {r["k"]: r["v"] for r in c.execute("SELECT k, v FROM settings")}
    groups = {}
    for k, (default, label, group, lo, hi, whole) in SETTINGS_SPEC.items():
        groups.setdefault(group, []).append({"key": k, "label": label, "value": R[k], "default": default, "min": lo, "max": hi, "whole": whole, "changed": k in saved and R[k] != default})
    return [{"name": g, "items": items} for g, items in groups.items()]


@route("GET", r"/api/admin/settings")
def get_settings(ctx):
    ctx.admin()
    log = ctx.c.execute("""SELECT l.k, l.old, l.new, l.created_at, COALESCE(u.name,'') admin FROM settings_log l LEFT JOIN users u ON u.id=l.admin_id ORDER BY l.id DESC LIMIT 15""").fetchall()
    return {"groups": _setting_rows(ctx.c), "log": [dict(r) for r in log]}


@route("PUT", r"/api/admin/settings")
def put_settings(ctx):
    u = ctx.admin()
    vals = ctx.body.get("values")
    need(isinstance(vals, dict) and vals, "Nothing to save")
    clean = {}
    for k, v in vals.items():
        need(k in SETTINGS_SPEC, "Unknown setting")
        _d, label, _g, lo, hi, whole = SETTINGS_SPEC[k]
        n = num(v, label, lo, hi)
        need(not whole or float(n).is_integer(), f"{label} must be a whole number")
        clean[k] = int(n) if whole else float(n)
    with ctx.tx():
        for k, n in clean.items():
            if n == R[k]:
                continue
            ctx.c.execute("INSERT INTO settings_log(k,old,new,admin_id,created_at) VALUES(?,?,?,?,?)", (k, str(R[k]), str(n), u["id"], now()))
            ctx.c.execute("INSERT OR REPLACE INTO settings(k,v,updated_at) VALUES(?,?,?)", (k, str(n), now()))
        settings_apply(ctx.c)
    return {"groups": _setting_rows(ctx.c)}


@route("POST", r"/api/admin/settings/reset")
def reset_setting(ctx):
    u = ctx.admin()
    k = ctx.body.get("key")
    need(k in SETTINGS_SPEC, "Unknown setting")
    with ctx.tx():
        ctx.c.execute("INSERT INTO settings_log(k,old,new,admin_id,created_at) VALUES(?,?,?,?,?)", (k, str(R[k]), str(SETTINGS_SPEC[k][0]), u["id"], now()))
        ctx.c.execute("DELETE FROM settings WHERE k=?", (k,))
        settings_apply(ctx.c)
    return {"groups": _setting_rows(ctx.c)}


# ---------------------------------------------------------------- offer codes
def coupon_usage(c, code, buyer_id=None):
    sql = "SELECT COUNT(*) FROM order_discounts d JOIN orders o ON o.id=d.order_id WHERE d.code=? AND o.status NOT IN ('rejected','cancelled')"
    args = [code]
    if buyer_id is not None:
        sql += " AND o.buyer_id=?"
        args.append(buyer_id)
    return c.execute(sql, args).fetchone()[0]


def coupon_discount(c, code, buyer_id, subtotal, pay, sample=False):
    """Returns (coupon row, discount rupees) or raises a plain-language error. Offers are paid for by RiceHub, never by the seller."""
    code = str(code or "").strip().upper()
    need(code, "Enter an offer code")
    cp = c.execute("SELECT * FROM coupons WHERE code=?", (code,)).fetchone()
    need(cp and cp["active"], "This code is not valid")
    t = now()
    need(not cp["starts_at"] or t >= cp["starts_at"], "This offer has not started yet")
    need(not cp["ends_at"] or t <= cp["ends_at"], "This offer has ended")
    need(pay == "online", "Offers work with online payment")
    need(not sample, "Offers do not apply to samples")
    need(subtotal >= cp["min_order"], f"Spend ₹{cp['min_order']:g} or more to use this offer")
    need(not cp["max_uses"] or coupon_usage(c, code) < cp["max_uses"], "This offer has been fully used")
    need(not cp["per_user"] or coupon_usage(c, code, buyer_id) < cp["per_user"], "You have already used this offer")
    disc = subtotal * cp["value"] / 100 if cp["kind"] == "percent" else cp["value"]
    if cp["max_discount"]:
        disc = min(disc, cp["max_discount"])
    disc = round(min(disc, subtotal * 0.5), 2)        # never more than half the order
    need(disc > 0, "This offer does not apply to this order")
    return cp, disc


@route("POST", r"/api/coupons/check")
def check_coupon(ctx):
    u = ctx.auth()
    sub = num(ctx.body.get("subtotal"), "Order value", 0, 100_000_000)
    cp, disc = coupon_discount(ctx.c, ctx.body.get("code"), u["id"], sub, ctx.body.get("payment_method") or "online")
    return {"code": cp["code"], "discount": disc, "text": coupon_text(cp)}


def _coupon_row(c, r):
    d = dict(r)
    d["used"] = coupon_usage(c, r["code"])
    d["text"] = coupon_text(r)
    return d


@route("GET", r"/api/admin/coupons")
def list_coupons(ctx):
    ctx.admin()
    return {"coupons": [_coupon_row(ctx.c, r) for r in ctx.c.execute("SELECT * FROM coupons ORDER BY created_at DESC LIMIT 200")]}


def _ts(v, what):
    v = str(v or "").strip()
    if not v:
        return 0
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v)
    need(m, f"{what} must be a date like 2026-12-31")
    import calendar
    import datetime
    try:
        d = datetime.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        raise ApiError(400, f"{what} is not a real date")
    return calendar.timegm(d.timetuple()) - 19800      # midnight India time


@route("POST", r"/api/admin/coupons")
def save_coupon(ctx):
    ctx.admin()
    b = ctx.body
    code = str(b.get("code", "")).strip().upper()
    need(re.fullmatch(r"[A-Z0-9]{3,20}", code), "Code: 3 to 20 letters or numbers")
    kind = b.get("kind")
    need(kind in ("percent", "flat"), "Choose percent or flat amount")
    value = num(b.get("value"), "Value", 0.01, 50 if kind == "percent" else 100000)
    start = _ts(b.get("starts"), "Start date")
    end = _ts(b.get("ends"), "End date")
    if end:
        end += 86399                                    # valid through the end of that day
        need(not start or end > start, "End date must be after the start date")
    row = (code, text(b.get("label"), "Label", 60, False), kind, value, num(b.get("min_order") or 0, "Minimum order", 0, 10_000_000), num(b.get("max_discount") or 0, "Maximum discount", 0, 10_000_000),
           start, end, int(num(b.get("max_uses") or 0, "Total uses", 0, 10_000_000)), int(num(b.get("per_user") if b.get("per_user") not in (None, "") else 1, "Uses per person", 0, 1000)), 1 if b.get("public") else 0)
    with ctx.tx():
        ctx.c.execute("""INSERT INTO coupons(code,label,kind,value,min_order,max_discount,starts_at,ends_at,max_uses,per_user,public,active,created_at)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?) ON CONFLICT(code) DO UPDATE SET label=excluded.label, kind=excluded.kind, value=excluded.value, min_order=excluded.min_order,
                         max_discount=excluded.max_discount, starts_at=excluded.starts_at, ends_at=excluded.ends_at, max_uses=excluded.max_uses, per_user=excluded.per_user, public=excluded.public""", row + (now(),))
    return _coupon_row(ctx.c, ctx.c.execute("SELECT * FROM coupons WHERE code=?", (code,)).fetchone())


@route("POST", r"/api/admin/coupons/([A-Z0-9]{3,20})/(on|off|delete)")
def coupon_action(ctx):
    ctx.admin()
    code, what = ctx.m.group(1), ctx.m.group(2)
    with ctx.tx():
        need(ctx.c.execute("SELECT 1 FROM coupons WHERE code=?", (code,)).fetchone(), "Code not found", 404)
        if what == "delete":
            need(not ctx.c.execute("SELECT 1 FROM order_discounts WHERE code=?", (code,)).fetchone(), "This code has been used, so it can only be switched off", 409)
            ctx.c.execute("DELETE FROM coupons WHERE code=?", (code,))
        else:
            ctx.c.execute("UPDATE coupons SET active=? WHERE code=?", (1 if what == "on" else 0, code))
    return {"ok": True}

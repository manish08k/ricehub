"""Push alert endpoints: the browser registers its address, and the service worker asks what the news is."""
from core import route, need, ApiError, now
import webpush


@route("GET", r"/api/push/key")
def push_key(ctx):
    return {"key": webpush.public_b64(ctx.c)}


@route("POST", r"/api/push/subscribe")
def push_subscribe(ctx):
    u = ctx.auth()
    ep = ctx.body.get("endpoint")
    need(isinstance(ep, str) and webpush.endpoint_ok(ep), "This browser's push address is not supported")
    n = ctx.c.execute("SELECT COUNT(*) FROM push_subs WHERE user_id=?", (u["id"],)).fetchone()[0]
    need(n < 10, "Too many devices. Turn alerts off on one first.", 409)
    with ctx.tx():
        ctx.c.execute("INSERT INTO push_subs(user_id,endpoint,created_at) VALUES(?,?,?) ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id", (u["id"], ep, now()))
    return {"ok": True}


@route("POST", r"/api/push/unsubscribe")
def push_unsubscribe(ctx):
    u = ctx.auth()
    with ctx.tx():
        ctx.c.execute("DELETE FROM push_subs WHERE user_id=? AND endpoint=?", (u["id"], str(ctx.body.get("endpoint") or "")))
    return {"ok": True}


@route("POST", r"/api/push/peek")
def push_peek(ctx):
    """Called by the service worker when a push arrives. It cannot log in, so the secret push address proves which device is asking.
    Returns only the newest unread notification's title and text."""
    ep = str(ctx.body.get("endpoint") or "")
    s = ctx.c.execute("SELECT user_id FROM push_subs WHERE endpoint=?", (ep,)).fetchone()
    need(s, "Unknown device", 404)
    n = ctx.c.execute("SELECT title, body, link FROM notifications WHERE user_id=? AND read=0 ORDER BY id DESC LIMIT 1", (s["user_id"],)).fetchone()
    return {"title": n["title"], "body": n["body"], "link": n["link"]} if n else {"title": "RiceHub", "body": "You have a new update.", "link": "#/"}

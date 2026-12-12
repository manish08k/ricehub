"""Phone-number login with a one-time code (OTP). Works for new and returning users; no email or password needed.
Safety rules: codes are random, stored hashed, expire in 10 minutes, allow 5 wrong tries, one resend per 30 s, 5 codes per phone per hour,
30 per IP per hour. A phone is linked to an account only after its owner proves it with a code, so nobody can claim someone else's number."""
import hashlib
import hmac
import os
import secrets

import integrations
from core import (route, ApiError, need, text, choice, now, hash_pw, new_session, new_ref_code, user_public, send_message,
                  meta_get, ALL_ROLES, LANGS)

OTP_TTL = 600
MAX_TRIES = 5
RESEND_WAIT = 30
PER_PHONE_HOUR = 5
PER_IP_HOUR = 30


def _hash(phone, code):
    return hashlib.sha256(f"{phone}:{code}".encode()).hexdigest()


def _dev_codes_visible(c):
    """Only a demo database (or an explicit RICEHUB_DEV_OTP=1) may show the code on screen, because no real phone receives it."""
    return os.environ.get("RICEHUB_DEV_OTP") == "1" or meta_get(c, "demo") == "1"


def _phone(raw):
    p = integrations.normalize_phone(text(raw, "Phone number", 20))
    need(p, "Enter a valid 10-digit mobile number")
    return p


@route("POST", r"/api/otp/request")
def otp_request(ctx):
    c, phone, t = ctx.c, _phone(ctx.body.get("phone")), now()
    last = c.execute("SELECT created_at FROM otps WHERE phone=? ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
    need(not last or t - last["created_at"] >= RESEND_WAIT, f"Please wait {RESEND_WAIT} seconds before asking for a new code", 429)
    need(c.execute("SELECT COUNT(*) FROM otps WHERE phone=? AND created_at>?", (phone, t - 3600)).fetchone()[0] < PER_PHONE_HOUR, "Too many codes for this number. Try again in an hour.", 429)
    need(c.execute("SELECT COUNT(*) FROM otps WHERE ip=? AND created_at>?", (ctx.ip, t - 3600)).fetchone()[0] < PER_IP_HOUR, "Too many requests. Try again later.", 429)
    code = f"{secrets.randbelow(1_000_000):06d}"
    c.execute("INSERT INTO otps(phone,code_hash,ip,created_at,expires_at) VALUES(?,?,?,?,?)", (phone, _hash(phone, code), ctx.ip, t, t + OTP_TTL))
    sent = True
    try:
        sent = send_message("sms", phone, f"{code} is your RiceHub code. Do not share it with anyone.")
    except Exception as e:      # provider down: the person can ask again
        import sys
        sys.stderr.write(f"otp send error: {e}\n")
        raise ApiError(502, "We could not send the code right now. Please try again in a minute.")
    need(sent, "We could not send the code right now. Please try again in a minute.", 502)
    out = {"sent": True, "expires_in": OTP_TTL, "resend_in": RESEND_WAIT}
    if _dev_codes_visible(c):
        out["dev_code"] = code
    return out


@route("POST", r"/api/otp/verify")
def otp_verify(ctx):
    c, b, t = ctx.c, ctx.body, now()
    phone, code = _phone(b.get("phone")), str(b.get("code") or "").strip()
    row = c.execute("SELECT * FROM otps WHERE phone=? AND used=0 AND expires_at>? ORDER BY id DESC LIMIT 1", (phone, t)).fetchone()
    need(row, "That code has expired. Ask for a new one.", 400)
    need(row["attempts"] < MAX_TRIES, "Too many wrong tries. Ask for a new code.", 429)
    if not (code.isdigit() and len(code) == 6 and hmac.compare_digest(_hash(phone, code), row["code_hash"])):
        c.execute("UPDATE otps SET attempts=attempts+1 WHERE id=?", (row["id"],))
        raise ApiError(400, "Wrong code")
    link = c.execute("SELECT user_id FROM phones WHERE phone=?", (phone,)).fetchone()
    if link:
        u = c.execute("SELECT * FROM users WHERE id=?", (link["user_id"],)).fetchone()
        need(not u["suspended"], "This account has been suspended. Contact support.", 403)
        c.execute("UPDATE otps SET used=1 WHERE id=?", (row["id"],))
        return {"token": new_session(c, u["id"]), "user": user_public(u), "new": False}
    # first time on this phone: we need a name and what they want to do
    if not (b.get("name") and b.get("role")):
        return {"need_profile": True}
    name, role = text(b.get("name"), "Name", 80), choice(b.get("role"), ALL_ROLES, "account type")
    lang = b.get("lang") if b.get("lang") in LANGS else "en"
    referrer = c.execute("SELECT id FROM users WHERE ref_code=?", (str(b["ref"]).strip().upper(),)).fetchone() if b.get("ref") else None
    c.execute("UPDATE otps SET used=1 WHERE id=?", (row["id"],))
    cur = c.execute(
        "INSERT INTO users(name,email,pw_hash,role,phone,city,state,lang,notify_whatsapp,notify_sms,ref_code,referred_by,created_at) VALUES(?,?,?,?,?,?,?,?,1,1,?,?,?)",
        (name, f"{phone}@phone.ricehub", hash_pw(secrets.token_hex(24)), role, "+" + phone, text(b.get("city"), "City", 60, False), text(b.get("state"), "State", 60, False),
         lang, new_ref_code(c), referrer["id"] if referrer else None, t))
    c.execute("INSERT INTO phones(phone,user_id,verified_at) VALUES(?,?,?)", (phone, cur.lastrowid, t))
    u = c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return {"token": new_session(c, u["id"]), "user": user_public(u), "new": True}


@route("POST", r"/api/otp/link")
def otp_link(ctx):
    """A logged-in email user proves their phone, so they can also sign in with it later."""
    u = ctx.auth()
    c, phone, code, t = ctx.c, _phone(ctx.body.get("phone")), str(ctx.body.get("code") or "").strip(), now()
    row = c.execute("SELECT * FROM otps WHERE phone=? AND used=0 AND expires_at>? ORDER BY id DESC LIMIT 1", (phone, t)).fetchone()
    need(row and row["attempts"] < MAX_TRIES, "That code has expired. Ask for a new one.", 400)
    if not (code.isdigit() and len(code) == 6 and hmac.compare_digest(_hash(phone, code), row["code_hash"])):
        c.execute("UPDATE otps SET attempts=attempts+1 WHERE id=?", (row["id"],))
        raise ApiError(400, "Wrong code")
    other = c.execute("SELECT user_id FROM phones WHERE phone=?", (phone,)).fetchone()
    need(not other or other["user_id"] == u["id"], "This number is already used by another account", 409)
    c.execute("UPDATE otps SET used=1 WHERE id=?", (row["id"],))
    c.execute("INSERT OR REPLACE INTO phones(phone,user_id,verified_at) VALUES(?,?,?)", (phone, u["id"], t))
    c.execute("UPDATE users SET phone=? WHERE id=?", ("+" + phone, u["id"]))
    return {"linked": True}

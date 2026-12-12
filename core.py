"""RiceHub core: database schema, request helpers, route registry, ledger and notifications.

Standard library only. Domain logic lives in orders_core.py; HTTP routes live in the m_*.py modules.
"""
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).parent.resolve()
DB_PATH = os.environ.get("RICEHUB_DB", str(BASE / "ricehub.db"))
SCHEMA_VERSION = 3

SELLER_ROLES = {"farmer", "fpo", "miller"}
BUYER_ROLES = {"retailer", "restaurant", "household"}
ALL_ROLES = SELLER_ROLES | BUYER_ROLES
LANGS = ("en", "hi", "kn", "ta", "te")

PLANS = {
    "free":     {"name": "Starter",  "price": 0,    "listing_limit": 5,    "commission_pct": 3.0,
                 "perks": ["Up to 5 active listings", "3% fee per completed sale", "Orders, chat and quotes"]},
    "pro":      {"name": "Growth",   "price": 499,  "listing_limit": 50,   "commission_pct": 1.5,
                 "perks": ["Up to 50 active listings", "1.5% fee per completed sale", "Sales analytics", "20% off promotions"]},
    "business": {"name": "Business", "price": 1999, "listing_limit": None, "commission_pct": 0.5,
                 "perks": ["Unlimited listings", "0.5% fee per completed sale", "Priority placement in search", "30% off promotions"]},
}
VARIETIES = ["Basmati", "Sona Masoori", "Ponni", "Matta (Rosematta)", "IR64", "BPT 5204 (Samba)",
             "Jeera Samba", "Kolam", "Black Rice", "Brown Rice", "Parboiled", "Raw Rice", "Paddy (unmilled)"]
GRADES = ["Premium", "Grade A", "Grade B", "Standard"]
PAY_METHODS = ("online", "cod")
ENTITY_TYPES = ("individual_farmer", "fpo", "proprietorship", "partnership", "company")

# Business rules (all in one place so they are easy to change)
UNPAID_CANCEL_HOURS = 24       # online-pay orders not paid within this time are cancelled
AUTO_CONFIRM_DAYS = 7          # shipped orders with no dispute are auto-confirmed (and paid out) after this
PROMO_PER_DAY = 49             # rupees per day to promote a listing
MAX_PROMO_DAYS = 30
REFERRER_BONUS = 100           # credit for the person who referred
REFEREE_BONUS = 50             # credit for the new member
REFERRAL_MIN_ORDER = 500       # first completed order must be at least this much to earn rewards
OFFER_TTL_HOURS = 48
ACCEPT_WITHIN_HOURS = 48       # a paid order the seller has not accepted by then is cancelled and refunded
SHIP_WITHIN_DAYS = 5           # an accepted order not shipped by then is cancelled and refunded
DISPUTE_REPLY_HOURS = 48       # if the seller does not answer a problem report by then, the buyer is refunded in full
DELIVERY_CODE_TRIES = 5        # wrong delivery codes allowed before the seller must wait for the buyer to confirm
MAX_UPLOAD = 500_000           # bytes, decoded

# Rules the owner can change from the admin Settings page. Code reads R["..."] each time, so a change is live at once.
# (value, label, group, minimum, maximum, whole number?)
SETTINGS_SPEC = {
    "commission_free":     (3.0,  "Fee on each sale, Starter plan (%)", "Fees and plans", 0, 30, False),
    "commission_pro":      (1.5,  "Fee on each sale, Growth plan (%)", "Fees and plans", 0, 30, False),
    "commission_business": (0.5,  "Fee on each sale, Business plan (%)", "Fees and plans", 0, 30, False),
    "price_pro":           (499,  "Growth plan price (₹ per month)", "Fees and plans", 0, 100000, True),
    "price_business":      (1999, "Business plan price (₹ per month)", "Fees and plans", 0, 100000, True),
    "listing_limit_free":  (5,    "Active products, Starter plan", "Fees and plans", 1, 10000, True),
    "listing_limit_pro":   (50,   "Active products, Growth plan", "Fees and plans", 1, 10000, True),
    "promo_per_day":       (49,   "Promote a product (₹ per day)", "Promotions and bonuses", 1, 10000, False),
    "max_promo_days":      (30,   "Longest promotion (days)", "Promotions and bonuses", 1, 365, True),
    "promo_discount_pro":      (20, "Promotion discount, Growth plan (%)", "Promotions and bonuses", 0, 90, False),
    "promo_discount_business": (30, "Promotion discount, Business plan (%)", "Promotions and bonuses", 0, 90, False),
    "referrer_bonus":      (100,  "Referral bonus for the person who invites (₹)", "Promotions and bonuses", 0, 100000, False),
    "referee_bonus":       (50,   "Welcome bonus for the new member (₹)", "Promotions and bonuses", 0, 100000, False),
    "referral_min_order":  (500,  "First order must be at least (₹) to earn the bonus", "Promotions and bonuses", 0, 10000000, False),
    "min_withdrawal":      (100,  "Smallest withdrawal (₹)", "Payouts", 1, 1000000, False),
    "unpaid_cancel_hours": (24,   "Cancel an unpaid online order after (hours)", "Order timing", 1, 720, True),
    "accept_hours":        (48,   "Seller must accept within (hours)", "Order timing", 1, 720, True),
    "ship_days":           (5,    "Seller must ship within (days)", "Order timing", 1, 60, True),
    "auto_confirm_days":   (7,    "Auto-confirm delivery after (days)", "Order timing", 1, 60, True),
    "dispute_reply_hours": (48,   "Seller must answer a problem within (hours)", "Order timing", 1, 720, True),
    "offer_ttl_hours":     (48,   "Price offers expire after (hours)", "Order timing", 1, 720, True),
    "freight_small_base":  (3.0,  "Small orders: base rate (₹ per kg)", "Delivery estimate", 0, 1000, False),
    "freight_small_per_km": (0.006, "Small orders: extra per kg per km (₹)", "Delivery estimate", 0, 10, False),
    "freight_small_min":   (150,  "Small orders: minimum charge (₹)", "Delivery estimate", 0, 100000, False),
    "freight_big_per_tonne_km": (3.2, "Truck loads (1 tonne or more): ₹ per tonne per km", "Delivery estimate", 0, 1000, False),
    "freight_big_min":     (1500, "Truck loads: minimum charge (₹)", "Delivery estimate", 0, 1000000, False),
    "km_per_day":          (450,  "Delivery distance covered per day (km)", "Delivery estimate", 50, 3000, True),
}
R = {k: v[0] for k, v in SETTINGS_SPEC.items()}
R.update(listing_limit_business=None)


def settings_apply(c):
    """Load the owner's saved settings into R (and the plan table). Called at start-up and after every change."""
    saved = {r["k"]: r["v"] for r in c.execute("SELECT k, v FROM settings")}
    for k, (default, *_rest) in SETTINGS_SPEC.items():
        try:
            R[k] = float(saved[k]) if k in saved and not SETTINGS_SPEC[k][5] else int(float(saved[k])) if k in saved else default
        except (ValueError, TypeError):
            R[k] = default
    for key, name in (("free", "free"), ("pro", "pro"), ("business", "business")):
        PLANS[key]["commission_pct"] = R["commission_" + name]
    PLANS["pro"]["price"], PLANS["business"]["price"] = R["price_pro"], R["price_business"]
    PLANS["free"]["listing_limit"], PLANS["pro"]["listing_limit"] = R["listing_limit_free"], R["listing_limit_pro"]
    f, p, b = PLANS["free"], PLANS["pro"], PLANS["business"]
    f["perks"] = [f"Up to {f['listing_limit']} active listings", f"{f['commission_pct']:g}% fee per completed sale", "Orders, chat and quotes"]
    p["perks"] = [f"Up to {p['listing_limit']} active listings", f"{p['commission_pct']:g}% fee per completed sale", "Sales analytics", f"{R['promo_discount_pro']:g}% off promotions"]
    b["perks"] = ["Unlimited listings", f"{b['commission_pct']:g}% fee per completed sale", "Priority placement in search", f"{R['promo_discount_business']:g}% off promotions"]
    import geo
    geo.FREIGHT.update(small_base=R["freight_small_base"], small_per_km=R["freight_small_per_km"], small_min=R["freight_small_min"],
                       big_per_tonne_km=R["freight_big_per_tonne_km"], big_min=R["freight_big_min"], km_per_day=R["km_per_day"])


def now():
    return int(time.time())


# ---------------------------------------------------------------- database
def db():
    conn = sqlite3.connect(DB_PATH, timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS settings_log (id INTEGER PRIMARY KEY AUTOINCREMENT, k TEXT NOT NULL, old TEXT, new TEXT, admin_id INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS coupons (
  code TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL, value REAL NOT NULL, min_order REAL NOT NULL DEFAULT 0, max_discount REAL NOT NULL DEFAULT 0,
  starts_at INTEGER NOT NULL DEFAULT 0, ends_at INTEGER NOT NULL DEFAULT 0, max_uses INTEGER NOT NULL DEFAULT 0, per_user INTEGER NOT NULL DEFAULT 1,
  public INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS order_discounts (order_id INTEGER PRIMARY KEY, code TEXT NOT NULL, amount REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_od_code ON order_discounts(code);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, pw_hash TEXT NOT NULL, role TEXT NOT NULL,
  phone TEXT DEFAULT '', city TEXT DEFAULT '', state TEXT DEFAULT '', address TEXT DEFAULT '', gstin TEXT DEFAULT '',
  plan TEXT NOT NULL DEFAULT 'free', is_admin INTEGER NOT NULL DEFAULT 0, suspended INTEGER NOT NULL DEFAULT 0,
  verified INTEGER NOT NULL DEFAULT 0, lang TEXT NOT NULL DEFAULT 'en',
  notify_whatsapp INTEGER NOT NULL DEFAULT 1, notify_sms INTEGER NOT NULL DEFAULT 0,
  ref_code TEXT UNIQUE, referred_by INTEGER REFERENCES users(id), referral_rewarded INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL, variety TEXT NOT NULL, grade TEXT NOT NULL, description TEXT DEFAULT '',
  city TEXT DEFAULT '', state TEXT DEFAULT '',
  retail_price REAL NOT NULL, wholesale_price REAL, wholesale_min_kg REAL,
  min_order_kg REAL NOT NULL DEFAULT 1, stock_kg REAL NOT NULL, harvest_year INTEGER,
  moisture_pct REAL, broken_pct REAL, grain_length_mm REAL,
  gst_rate REAL NOT NULL DEFAULT 0, sample_kg REAL NOT NULL DEFAULT 0,
  promoted_until INTEGER NOT NULL DEFAULT 0, views INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1, hidden INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_listings_active ON listings(active, variety);
CREATE TABLE IF NOT EXISTS listing_thumbs (listing_id INTEGER PRIMARY KEY REFERENCES listings(id) ON DELETE CASCADE, mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS visits (day TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day, kind, name));
CREATE TABLE IF NOT EXISTS listing_images (listing_id INTEGER PRIMARY KEY REFERENCES listings(id) ON DELETE CASCADE, mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS listing_files (listing_id INTEGER PRIMARY KEY REFERENCES listings(id) ON DELETE CASCADE, mime TEXT NOT NULL, name TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER REFERENCES listings(id), buyer_id INTEGER NOT NULL REFERENCES users(id), seller_id INTEGER NOT NULL REFERENCES users(id),
  listing_title TEXT NOT NULL, variety TEXT NOT NULL DEFAULT '',
  qty_kg REAL NOT NULL, unit_price REAL NOT NULL, tier TEXT NOT NULL,
  subtotal REAL NOT NULL, platform_fee REAL NOT NULL, seller_payout REAL NOT NULL, gst_rate REAL NOT NULL DEFAULT 0,
  address TEXT NOT NULL, ship_city TEXT DEFAULT '', ship_state TEXT DEFAULT '', payment_method TEXT NOT NULL, note TEXT DEFAULT '',
  source TEXT NOT NULL DEFAULT 'cart', is_sample INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'placed', payment_status TEXT NOT NULL DEFAULT 'unpaid',
  carrier TEXT DEFAULT '', tracking_no TEXT DEFAULT '', eta_days INTEGER, distance_km INTEGER, freight_est REAL,
  paid_at INTEGER, shipped_at INTEGER, delivered_at INTEGER, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_buyer ON orders(buyer_id);
CREATE INDEX IF NOT EXISTS idx_orders_seller ON orders(seller_id);
CREATE TABLE IF NOT EXISTS order_events (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  title TEXT NOT NULL, note TEXT DEFAULT '', actor_id INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id),
  amount REAL NOT NULL, provider TEXT NOT NULL, provider_ref TEXT NOT NULL, status TEXT NOT NULL, created_at INTEGER NOT NULL);
-- ledger: user_id NULL = the platform. buckets: earnings (withdrawable), credit (bonus, spendable on promotions),
-- escrow (platform only: customer money held), revenue (platform only: fees earned)
CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users(id), bucket TEXT NOT NULL,
  amount REAL NOT NULL, kind TEXT NOT NULL, ref_type TEXT, ref_id INTEGER, note TEXT DEFAULT '', created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger(user_id, bucket);
CREATE TABLE IF NOT EXISTS withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id),
  amount REAL NOT NULL, status TEXT NOT NULL DEFAULT 'requested', note TEXT DEFAULT '', created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS kyc (user_id INTEGER PRIMARY KEY REFERENCES users(id), legal_name TEXT NOT NULL, entity_type TEXT NOT NULL,
  gstin TEXT DEFAULT '', fssai TEXT DEFAULT '', bank_holder TEXT NOT NULL, ifsc TEXT NOT NULL, account_last4 TEXT NOT NULL,
  doc_mime TEXT NOT NULL, doc_data BLOB NOT NULL, status TEXT NOT NULL DEFAULT 'pending', admin_note TEXT DEFAULT '',
  submitted_at INTEGER NOT NULL, reviewed_at INTEGER);
CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),
  listing_id INTEGER, buyer_id INTEGER NOT NULL, seller_id INTEGER NOT NULL, rating INTEGER NOT NULL, body TEXT DEFAULT '',
  seller_reply TEXT DEFAULT '', created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS disputes (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id),
  opened_by INTEGER NOT NULL, reason TEXT NOT NULL, details TEXT DEFAULT '', seller_response TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open', resolution TEXT DEFAULT '', refund_amount REAL DEFAULT 0, admin_note TEXT DEFAULT '',
  created_at INTEGER NOT NULL, resolved_at INTEGER);
CREATE TABLE IF NOT EXISTS dispute_photos (id INTEGER PRIMARY KEY AUTOINCREMENT, dispute_id INTEGER NOT NULL REFERENCES disputes(id) ON DELETE CASCADE,
  mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS delivery_tries (order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE, n INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS seller_stats (seller_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, orders INTEGER NOT NULL DEFAULT 0,
  fast_reply_pct INTEGER, on_time_pct INTEGER, problem_pct INTEGER, score REAL NOT NULL DEFAULT 0.5, slow INTEGER NOT NULL DEFAULT 0, updated_at INTEGER);
CREATE TABLE IF NOT EXISTS rfqs (id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER NOT NULL REFERENCES users(id),
  variety TEXT NOT NULL, grade TEXT DEFAULT '', qty_kg REAL NOT NULL, target_price REAL, city TEXT DEFAULT '', state TEXT DEFAULT '',
  address TEXT NOT NULL, deliver_by TEXT DEFAULT '', recurring TEXT NOT NULL DEFAULT 'none', notes TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open', created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS quotes (id INTEGER PRIMARY KEY AUTOINCREMENT, rfq_id INTEGER NOT NULL REFERENCES rfqs(id),
  seller_id INTEGER NOT NULL REFERENCES users(id), price_per_kg REAL NOT NULL, qty_kg REAL NOT NULL, delivery_days INTEGER NOT NULL,
  note TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', order_id INTEGER, created_at INTEGER NOT NULL, UNIQUE(rfq_id, seller_id));
CREATE TABLE IF NOT EXISTS conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER NOT NULL REFERENCES users(id),
  seller_id INTEGER NOT NULL REFERENCES users(id), listing_id INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, last_at INTEGER NOT NULL,
  UNIQUE(buyer_id, seller_id, listing_id));
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id INTEGER NOT NULL REFERENCES conversations(id),
  sender_id INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'text', body TEXT DEFAULT '', offer_price REAL, offer_qty REAL,
  offer_address TEXT, offer_city TEXT, offer_state TEXT, offer_pay TEXT, offer_status TEXT, order_id INTEGER, created_at INTEGER NOT NULL, read_at INTEGER);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id);
CREATE TABLE IF NOT EXISTS recurring (id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER NOT NULL REFERENCES users(id),
  seller_id INTEGER NOT NULL, listing_id INTEGER, title TEXT NOT NULL, variety TEXT NOT NULL DEFAULT '', qty_kg REAL NOT NULL, unit_price REAL,
  frequency TEXT NOT NULL, next_ts INTEGER NOT NULL, address TEXT NOT NULL, ship_city TEXT DEFAULT '', ship_state TEXT DEFAULT '',
  payment_method TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, runs INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'subscription',
  created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT DEFAULT '', link TEXT DEFAULT '', read INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, read);
CREATE TABLE IF NOT EXISTS push_subs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_push_subs_user ON push_subs(user_id);
CREATE TABLE IF NOT EXISTS push_queue (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, to_addr TEXT NOT NULL, body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', created_at INTEGER NOT NULL, sent_at INTEGER);
-- phone login: codes are stored hashed; a phone is linked to an account only after its owner proved it with a code
CREATE TABLE IF NOT EXISTS otps (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT NOT NULL, code_hash TEXT NOT NULL, ip TEXT NOT NULL DEFAULT '',
  attempts INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_otps_phone ON otps(phone, created_at);
CREATE TABLE IF NOT EXISTS phones (phone TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), verified_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS mandi_rates (id INTEGER PRIMARY KEY AUTOINCREMENT, variety TEXT NOT NULL, state TEXT DEFAULT '',
  price_per_kg REAL NOT NULL, rate_date TEXT NOT NULL, source TEXT NOT NULL, is_demo INTEGER NOT NULL DEFAULT 0);
"""


def init_db():
    """Create tables. A database from an older RiceHub version is moved aside (never deleted) and a fresh one started."""
    conn = db()
    has_users = conn.execute("SELECT 1 FROM sqlite_master WHERE name='users'").fetchone()
    ver = 0
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
        r = conn.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
        ver = int(r["v"]) if r else 0
    if has_users and ver != SCHEMA_VERSION:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
        backup = f"{DB_PATH}.old-{now()}"
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(DB_PATH + suffix):
                shutil.move(DB_PATH + suffix, backup + suffix)
        print(f"NOTE: found a database from an older RiceHub version. Saved as {backup}; starting a fresh one.")
        conn = db()
    conn.executescript(SCHEMA)
    conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
    settings_apply(conn)
    conn.close()


def meta_get(c, key, default=None):
    r = c.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return r["v"] if r else default


# ---------------------------------------------------------------- errors, validation
class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class Raw:
    """Non-JSON response (images, files, HTML)."""
    def __init__(self, body, ctype, headers=None):
        self.body, self.ctype, self.headers = body, ctype, headers or {}


def need(cond, message, status=400):
    if not cond:
        raise ApiError(status, message)


def num(v, name, minimum=None, maximum=None, allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ApiError(400, f"{name} must be a number")
    if f != f or f in (float("inf"), float("-inf")):
        raise ApiError(400, f"{name} must be a number")
    if minimum is not None and f < minimum:
        raise ApiError(400, f"{name} must be at least {minimum:g}")
    if maximum is not None and f > maximum:
        raise ApiError(400, f"{name} must be at most {maximum:g}")
    return f


def text(v, name, maxlen=200, required=True):
    v = v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())
    if required:
        need(v, f"{name} is required")
    need(len(v) <= maxlen, f"{name} is too long")
    return v


def choice(v, options, name):
    need(v in options, f"Choose a valid {name}")
    return v


MAGIC = {
    "image/jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "image/png": lambda b: b.startswith(b"\x89PNG"),
    "image/webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
    "application/pdf": lambda b: b.startswith(b"%PDF-"),
}


def data_url(v, allowed, what="file"):
    """Decode and verify a base64 data URL. Returns (mime, bytes). Checks size and real file signature."""
    import base64
    m = re.fullmatch(r"data:([a-z]+/[a-z]+);base64,([A-Za-z0-9+/=]+)", v or "")
    need(m and m[1] in allowed, f"Upload a {' / '.join(a.split('/')[1].upper() for a in allowed)} {what}")
    try:
        raw = base64.b64decode(m[2], validate=True)
    except Exception:
        raise ApiError(400, f"The {what} could not be read")
    need(len(raw) <= MAX_UPLOAD, f"The {what} is too large (max 500 KB)")
    need(MAGIC[m[1]](raw), f"That is not a valid {what}")
    return m[1], raw


_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_ok(g):
    """True if g is a structurally valid GSTIN (format + check character). Does NOT confirm it is registered."""
    g = (g or "").strip().upper()
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g):
        return False
    total = 0
    for i, ch in enumerate(g[:14]):
        p = _B36.index(ch) * (1 if i % 2 == 0 else 2)
        total += p // 36 + p % 36
    return _B36[(36 - total % 36) % 36] == g[14]


def make_gstin(state_code, pan):
    """Build a valid-format GSTIN (used by demo seed data only)."""
    body = f"{state_code}{pan}1Z"
    total = 0
    for i, ch in enumerate(body):
        p = _B36.index(ch) * (1 if i % 2 == 0 else 2)
        total += p // 36 + p % 36
    return body + _B36[(36 - total % 36) % 36]


# ---------------------------------------------------------------- passwords, sessions, rate limit
def hash_pw(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000).hex()


def check_pw(password, stored):
    salt_hex, dk_hex = stored.split("$")
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 200_000)
    return hmac.compare_digest(dk.hex(), dk_hex)


def new_session(c, user_id):
    token = secrets.token_urlsafe(32)
    c.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES(?,?,?)", (token, user_id, now() + 7 * 86400))
    return token


_FAILS = {}


def login_throttle(key, failed=None):
    """Allow 8 failed logins per 15 minutes per (ip,email). Call with failed=None to check, True to record a failure."""
    t = now()
    hits = [x for x in _FAILS.get(key, []) if t - x < 900]
    if failed:
        hits.append(t)
    _FAILS[key] = hits
    need(len(hits) < 8 or failed, "Too many failed attempts. Please wait 15 minutes and try again.", 429)


def new_ref_code(c):
    while True:
        code = secrets.token_hex(4).upper()
        if not c.execute("SELECT 1 FROM users WHERE ref_code=?", (code,)).fetchone():
            return code


def user_public(u):
    p = PLANS[u["plan"]]
    return {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"], "can_sell": u["role"] in SELLER_ROLES,
            "phone": u["phone"], "city": u["city"], "state": u["state"], "address": u["address"], "gstin": u["gstin"],
            "plan": u["plan"], "plan_name": p["name"], "commission_pct": p["commission_pct"], "listing_limit": p["listing_limit"],
            "is_admin": bool(u["is_admin"]), "verified": bool(u["verified"]), "lang": u["lang"],
            "notify_whatsapp": bool(u["notify_whatsapp"]), "notify_sms": bool(u["notify_sms"]), "ref_code": u["ref_code"]}


# ---------------------------------------------------------------- request context + routing
class Ctx:
    def __init__(self, c, user, body, q, m, token, ip, raw=b"", headers=None):
        self.c, self.user, self.body, self.q, self.m, self.token, self.ip, self.raw = c, user, body, q, m, token, ip, raw
        self.headers = headers if headers is not None else {}

    @property
    def id(self):
        return int(self.m.group(1))

    @property
    def id2(self):
        return int(self.m.group(2))

    def auth(self):
        need(self.user, "Please log in", 401)
        return self.user

    def seller(self):
        u = self.auth()
        need(u["role"] in SELLER_ROLES, "Only farmers, farmer groups and mills can do this", 403)
        return u

    def admin(self):
        u = self.auth()
        need(u["is_admin"], "Admins only", 403)
        return u

    def tx(self):
        return transaction(self.c)


@contextmanager
def transaction(c):
    """All-or-nothing block. Raise inside it to roll everything back."""
    c.execute("BEGIN IMMEDIATE")
    try:
        yield
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


ROUTES = []


def route(method, pattern):
    rx = re.compile(pattern)

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn
    return deco


# ---------------------------------------------------------------- ledger + notifications
def ledger_add(c, user_id, bucket, amount, kind, ref_type=None, ref_id=None, note=""):
    c.execute("INSERT INTO ledger(user_id,bucket,amount,kind,ref_type,ref_id,note,created_at) VALUES(?,?,?,?,?,?,?,?)",
              (user_id, bucket, round(amount, 2), kind, ref_type, ref_id, note, now()))


def balance(c, user_id, bucket):
    return round(c.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id IS ? AND bucket=?", (user_id, bucket)).fetchone()[0], 2)


def notify(c, user_id, kind, title, body="", link=""):
    """In-app notification, plus a queued WhatsApp/SMS message if the user opted in and has a phone number."""
    c.execute("INSERT INTO notifications(user_id,kind,title,body,link,created_at) VALUES(?,?,?,?,?,?)",
              (user_id, kind, title[:120], body[:300], link, now()))
    if c.execute("SELECT 1 FROM push_subs WHERE user_id=? LIMIT 1", (user_id,)).fetchone():
        c.execute("INSERT INTO push_queue(user_id,created_at) VALUES(?,?)", (user_id, now()))      # phone/browser alert, sent within seconds
    u = c.execute("SELECT phone, notify_whatsapp, notify_sms FROM users WHERE id=?", (user_id,)).fetchone()
    if u and u["phone"]:
        msg = f"RiceHub: {title}. {body}".strip()[:300]
        for channel, flag in (("whatsapp", u["notify_whatsapp"]), ("sms", u["notify_sms"])):
            if flag:
                c.execute("INSERT INTO outbox(channel,to_addr,body,created_at) VALUES(?,?,?,?)", (channel, u["phone"], msg, now()))


def send_message(channel, to_addr, body):
    """Delivery hook. Provider comes from RICEHUB_MSG_PROVIDER: 'log' (default, prints only), 'msg91', 'whatsapp' or 'webhook'
    (see integrations.py). Returns True if the provider accepted the message, False if this provider does not handle the channel."""
    provider = os.environ.get("RICEHUB_MSG_PROVIDER", "log")
    if provider == "log":
        sys.stderr.write(f"[outbox:{channel}] to {to_addr}: {body}\n")
        return True
    import integrations
    return integrations.send_via_provider(provider, channel, to_addr, body)


def process_outbox(c, limit=50):
    """Sends queued alerts. Statuses: sent, logged (log provider), skipped (this provider does not handle the channel),
    failed (provider refused or bad number). A provider/network outage keeps the message queued and retried for up to an hour."""
    provider = os.environ.get("RICEHUB_MSG_PROVIDER", "log")
    for r in c.execute("SELECT * FROM outbox WHERE status='queued' ORDER BY id LIMIT ?", (limit,)).fetchall():
        try:
            ok = send_message(r["channel"], r["to_addr"], r["body"])
            status = "logged" if provider == "log" else ("sent" if ok else "skipped")
        except Exception as e:
            sys.stderr.write(f"outbox error: {e}\n")
            transient = getattr(e, "status", 0) == 502 and now() - r["created_at"] < 3600
            if transient:
                continue
            status = "failed"
        c.execute("UPDATE outbox SET status=?, sent_at=? WHERE id=?", (status, now(), r["id"]))

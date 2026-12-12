"""End-to-end API tests. Starts a real server on a temporary database.   Run:  python3 -m unittest discover -s tests -v"""
import base64
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from itertools import count
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="ricehub-test-")
os.environ["RICEHUB_DB"] = str(Path(TMP) / "test.db")
os.environ["RICEHUB_DEV_OTP"] = "1"          # test servers may return the one-time code in the response
sys.path.insert(0, str(ROOT))
import core          # noqa: E402
import orders_core   # noqa: E402
import seed          # noqa: E402

PNG = "data:image/png;base64," + base64.b64encode(seed.grain_png(1, [(255, 255, 255)], 6, 6, n=1, size=8)).decode()
SEQ = count(1)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        core.init_db()
        cls.port = free_port()
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--port", str(cls.port)], env=os.environ.copy(),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                socket.create_connection(("127.0.0.1", cls.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    # ---- helpers
    def api(self, method, path, body=None, token=None, raw=False):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{urllib.parse.quote(path, safe='/?&=%:,')}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req) as r:
                data = r.read()
                return r.status, (data if raw else json.loads(data))
        except urllib.error.HTTPError as e:
            data = e.read()
            return e.code, (data if raw else json.loads(data))

    def ok(self, *a, **k):
        st, d = self.api(*a, **k)
        self.assertEqual(st, 200, f"{a[0]} {a[1]} -> {st} {d}")
        return d

    def err(self, status, *a, **k):
        st, d = self.api(*a, **k)
        self.assertEqual(st, status, f"{a[0]} {a[1]} -> {st} {d}")
        return d

    def user(self, role="retailer", **extra):
        n = next(SEQ)
        d = self.ok("POST", "/api/register", {"name": f"User{n}", "email": f"u{n}@test.com", "password": "password1", "role": role,
                                               "city": "Bengaluru", "state": "Karnataka", **extra})
        return {"token": d["token"], "id": d["user"]["id"], "email": f"u{n}@test.com", "name": f"User{n}"}

    def admin(self):
        a = self.user()
        con = sqlite3.connect(os.environ["RICEHUB_DB"])
        con.execute("UPDATE users SET is_admin=1 WHERE id=?", (a["id"],))
        con.commit(); con.close()
        return a

    def listing(self, seller, **o):
        body = {"title": "Test rice", "variety": "Ponni", "grade": "Grade A", "retail_price": 60, "wholesale_price": 50, "wholesale_min_kg": 500,
                "min_order_kg": 5, "stock_kg": 5000, "city": "Mandya", "state": "Karnataka", **o}
        return self.ok("POST", "/api/listings", body, seller["token"])["id"]

    def order(self, buyer, lid, qty=10, pay="online", **o):
        return self.ok("POST", "/api/orders", {"listing_id": lid, "qty_kg": qty, "address": "12 Main Road, Bengaluru 560001", "payment_method": pay,
                                               "city": "Bengaluru", "state": "Karnataka", **o}, buyer["token"])

    def status(self, who, oid, st, **extra):
        return self.ok("POST", f"/api/orders/{oid}/status", {"status": st, **extra}, who["token"])

    def wallet(self, u):
        return self.ok("GET", "/api/wallet", token=u["token"])

    def overview(self, admin):
        return self.ok("GET", "/api/admin/overview", token=admin["token"])

    def sql(self, q, *a):
        con = sqlite3.connect(os.environ["RICEHUB_DB"])
        con.execute(q, a); con.commit(); con.close()

    def tick(self):
        c = core.db()
        try:
            orders_core.tick(c)
        finally:
            c.close()

    def full_order(self, buyer, seller, lid, qty=10):
        o = self.order(buyer, lid, qty)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, buyer["token"])
        self.status(seller, o["id"], "accepted")
        self.status(seller, o["id"], "shipped", carrier="VRL", tracking_no="KA01")
        return o["id"]


class TestAccounts(Base):
    def test_register_login_and_throttle(self):
        u = self.user()
        self.err(409, "POST", "/api/register", {"name": "x", "email": u["email"], "password": "password1", "role": "retailer"})
        self.err(400, "POST", "/api/register", {"name": "x", "email": "a@b.com", "password": "short", "role": "retailer"})
        self.err(400, "POST", "/api/register", {"name": "x", "email": "a@b.com", "password": "password1", "role": "admin"})
        self.ok("POST", "/api/login", {"email": u["email"], "password": "password1"})
        for _ in range(8):
            self.err(401, "POST", "/api/login", {"email": u["email"], "password": "wrong-password"})
        self.err(429, "POST", "/api/login", {"email": u["email"], "password": "password1"})

    def test_auth_required_and_admin_only(self):
        for path in ("/api/me", "/api/orders", "/api/wallet", "/api/notifications", "/api/chats"):
            self.err(401, "GET", path)
        b = self.user()
        self.err(403, "GET", "/api/admin/overview", token=b["token"])
        self.err(403, "POST", "/api/admin/kyc/1/decide", {"decision": "approved"}, b["token"])
        self.err(403, "POST", "/api/listings", {}, b["token"])           # buyers cannot sell

    def test_profile_gstin_validation(self):
        u = self.user()
        base = {"name": "Me", "phone": "", "city": "Pune", "state": "Maharashtra", "address": "x"}
        self.err(400, "PUT", "/api/me", {**base, "gstin": "27AAPFU0939F1ZX"}, u["token"])    # wrong check character
        d = self.ok("PUT", "/api/me", {**base, "gstin": "27AAPFU0939F1ZV", "lang": "hi"}, u["token"])
        self.assertEqual(d["user"]["gstin"], "27AAPFU0939F1ZV")
        self.assertEqual(d["user"]["lang"], "hi")


class TestListings(Base):
    def test_validation_photos_and_privacy(self):
        s, b = self.user("farmer"), self.user()
        self.err(400, "POST", "/api/listings", {"title": "x", "variety": "Ponni", "grade": "Grade A", "retail_price": 50, "wholesale_price": 60, "wholesale_min_kg": 10, "stock_kg": 10}, s["token"])
        self.err(400, "POST", "/api/listings", {"title": "x", "variety": "Nope", "grade": "Grade A", "retail_price": 50, "stock_kg": 10}, s["token"])
        self.err(400, "POST", "/api/listings", {"title": "x", "variety": "Ponni", "grade": "Grade A", "retail_price": 50, "stock_kg": 10, "gst_rate": 12}, s["token"])
        lid = self.listing(s, moisture_pct=12.5, sample_kg=2)
        self.ok("POST", f"/api/listings/{lid}/image", {"data": PNG}, s["token"])
        self.err(400, "POST", f"/api/listings/{lid}/image", {"data": "data:image/png;base64," + base64.b64encode(b"not an image").decode()}, s["token"])
        self.err(400, "POST", f"/api/listings/{lid}/image", {"data": "data:text/html;base64,PGI+"}, s["token"])
        self.err(404, "POST", f"/api/listings/{lid}/image", {"data": PNG}, self.user("farmer")["token"])   # someone else's product
        d = self.ok("GET", f"/api/listings/{lid}")["listing"]
        self.assertTrue(d["has_image"])
        self.assertEqual(d["moisture_pct"], 12.5)
        self.assertNotIn("views", d)                          # owner-only analytics are not public

    def test_distance_search_and_estimate(self):
        s = self.user("farmer")
        lid = self.listing(s, city="Thanjavur", state="Tamil Nadu", title="Far rice")
        near = self.ok("GET", "/api/listings?near=Bangalore&radius=100&q=Far rice")
        self.assertEqual([l["id"] for l in near["listings"]], [])
        far = self.ok("GET", "/api/listings?near=Bangalore&radius=800&q=Far rice")
        self.assertEqual([l["id"] for l in far["listings"]], [lid])
        self.assertTrue(300 < far["listings"][0]["distance_km"] < 450)
        est = self.ok("GET", f"/api/listings/{lid}/estimate?city=Bengaluru&state=Karnataka&qty=1000")
        self.assertTrue(est["known"] and est["freight_est"] >= 1500 and est["eta_days"] >= 2)

    def test_sample_orders(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s, sample_kg=2, min_order_kg=25)
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 2, "address": "x", "payment_method": "cod"}, b["token"])   # below minimum
        o = self.order(b, lid, 2, pay="cod", sample=True)
        self.assertEqual(o["tier"], "sample")
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 2, "address": "x", "payment_method": "cod", "sample": True}, b["token"])  # one per buyer
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 3, "address": "x", "payment_method": "cod", "sample": True}, self.user()["token"])

    def test_hidden_listing_not_visible(self):
        s, a = self.user("farmer"), self.admin()
        lid = self.listing(s, title="Hide me please")
        self.ok("POST", f"/api/admin/listings/{lid}/hide", {"hide": True}, a["token"])
        self.err(404, "GET", f"/api/listings/{lid}")
        self.assertEqual(self.ok("GET", "/api/listings?q=Hide me please")["listings"], [])


class TestMoney(Base):
    def test_escrow_happy_path(self):
        s, b, a = self.user("farmer"), self.user(), self.admin()
        lid = self.listing(s)
        before = self.overview(a)
        o = self.order(b, lid, 600)
        self.assertEqual((o["tier"], o["unit_price"], o["subtotal"]), ("wholesale", 50, 30000))
        self.err(409, "POST", f"/api/orders/{o['id']}/status", {"status": "accepted"}, s["token"])        # not paid yet
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
        self.assertEqual(self.overview(a)["escrow_held"] - before["escrow_held"], 30000)
        self.assertEqual(self.wallet(s)["in_escrow"], 29100)
        self.status(s, o["id"], "accepted")
        self.status(s, o["id"], "shipped", carrier="VRL", tracking_no="KA01AB")
        self.err(409, "POST", f"/api/orders/{o['id']}/status", {"status": "delivered"}, s["token"])        # only the buyer confirms
        self.status(b, o["id"], "delivered")
        w, after = self.wallet(s), self.overview(a)
        self.assertEqual(w["earnings"], 29100)
        self.assertEqual(after["escrow_held"], before["escrow_held"])
        self.assertAlmostEqual(after["revenue"]["fees"] - before["revenue"]["fees"], 900)
        mine = self.ok("GET", "/api/orders", token=b["token"])["orders"][0]
        self.assertNotIn("platform_fee", mine)                                                              # buyers never see the fee
        self.assertEqual(mine["payment_status"], "released")

    def test_cancel_refunds_and_restores_stock(self):
        s, b, a = self.user("farmer"), self.user(), self.admin()
        lid = self.listing(s, stock_kg=100)
        before = self.overview(a)["escrow_held"]
        o = self.order(b, lid, 40)
        self.assertEqual(self.ok("GET", f"/api/listings/{lid}")["listing"]["stock_kg"], 60)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
        self.status(b, o["id"], "cancelled")
        self.assertEqual(self.ok("GET", f"/api/listings/{lid}")["listing"]["stock_kg"], 100)
        self.assertEqual(self.overview(a)["escrow_held"], before)
        self.assertEqual(self.ok("GET", "/api/orders", token=b["token"])["orders"][0]["payment_status"], "refunded")

    def test_failed_payment_changes_nothing(self):
        s, b = self.user("farmer"), self.user()
        o = self.order(b, self.listing(s), 10)
        self.err(402, "POST", "/api/orders/pay", {"ids": [o["id"]], "simulate": "fail"}, b["token"])
        self.assertEqual(self.ok("GET", "/api/orders", token=b["token"])["orders"][0]["payment_status"], "unpaid")
        self.err(404, "POST", "/api/orders/pay", {"ids": [o["id"]]}, self.user()["token"])               # not your order

    def test_cod_charges_fee_to_seller(self):
        s, b = self.user("farmer"), self.user()
        o = self.order(b, self.listing(s), 100, pay="cod")                        # 100 kg x 60 = 6000, fee 3% = 180
        self.status(s, o["id"], "accepted"); self.status(s, o["id"], "shipped"); self.status(b, o["id"], "delivered")
        self.assertEqual(self.wallet(s)["earnings"], -180)

    def test_stock_and_minimums(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s, stock_kg=50, min_order_kg=10)
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 5, "address": "x", "payment_method": "cod"}, b["token"])
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 51, "address": "x", "payment_method": "cod"}, b["token"])
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 10, "address": "x", "payment_method": "bitcoin"}, b["token"])
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": "abc", "address": "x", "payment_method": "cod"}, b["token"])
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 10, "address": "x", "payment_method": "cod"}, s["token"])   # own product

    def test_unpaid_order_auto_cancels(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s, stock_kg=100)
        o = self.order(b, lid, 30)
        self.sql("UPDATE orders SET created_at=created_at-? WHERE id=?", 25 * 3600, o["id"])
        self.tick()
        self.assertEqual(self.ok("GET", "/api/orders", token=b["token"])["orders"][0]["status"], "cancelled")
        self.assertEqual(self.ok("GET", f"/api/listings/{lid}")["listing"]["stock_kg"], 100)

    def test_auto_confirm_after_seven_days(self):
        s, b = self.user("farmer"), self.user()
        oid = self.full_order(b, s, self.listing(s), 100)
        self.sql("UPDATE orders SET shipped_at=shipped_at-? WHERE id=?", 8 * 86400, oid)
        self.tick()
        self.assertEqual(self.ok("GET", f"/api/orders/{oid}", token=b["token"])["order"]["status"], "delivered")
        self.assertEqual(self.wallet(s)["earnings"], 5820)                        # 6000 - 3%

    def test_orders_are_private(self):
        s, b, x = self.user("farmer"), self.user(), self.user()
        o = self.order(b, self.listing(s), 10)
        self.err(404, "GET", f"/api/orders/{o['id']}", token=x["token"])
        self.err(404, "POST", f"/api/orders/{o['id']}/status", {"status": "cancelled"}, x["token"])
        self.err(404, "GET", f"/api/orders/{o['id']}/invoice", token=x["token"])


class TestDisputes(Base):
    def setUp(self):
        self.s, self.b, self.a = self.user("farmer"), self.user(), self.admin()
        self.lid = self.listing(self.s)

    def open(self, qty=100):
        oid = self.full_order(self.b, self.s, self.lid, qty)
        d = self.ok("POST", f"/api/orders/{oid}/dispute", {"reason": "short_quantity", "details": "10 kg short", "photos": [PNG]}, self.b["token"])
        return oid, d["id"]

    def test_dispute_freezes_money(self):
        oid, did = self.open()
        self.err(409, "POST", f"/api/orders/{oid}/status", {"status": "delivered"}, self.b["token"])
        self.err(409, "POST", f"/api/orders/{oid}/dispute", {"reason": "other", "details": "again"}, self.b["token"])
        self.sql("UPDATE orders SET shipped_at=shipped_at-? WHERE id=?", 9 * 86400, oid)
        self.tick()                                                                # auto-confirm must NOT fire on a disputed order
        self.assertEqual(self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]["status"], "shipped")
        self.ok("POST", f"/api/disputes/{did}/respond", {"response": "We weighed it."}, self.s["token"])
        self.err(404, "POST", f"/api/disputes/{did}/respond", {"response": "x"}, self.user("farmer")["token"])

    def test_partial_refund(self):
        oid, did = self.open(100)                                                  # 6000
        before = self.overview(self.a)["escrow_held"]
        self.err(400, "POST", f"/api/admin/disputes/{did}/resolve", {"resolution": "partial", "refund_amount": 6000, "note": "n"}, self.a["token"])
        self.ok("POST", f"/api/admin/disputes/{did}/resolve", {"resolution": "partial", "refund_amount": 1500, "note": "Short delivery"}, self.a["token"])
        self.assertEqual(self.wallet(self.s)["earnings"], 4365)                    # 4500 kept - 3% fee
        self.assertEqual(self.overview(self.a)["escrow_held"], before - 6000)
        self.err(404, "POST", f"/api/admin/disputes/{did}/resolve", {"resolution": "refund", "note": "again"}, self.a["token"])

    def test_full_refund_and_release(self):
        oid, did = self.open(100)
        self.ok("POST", f"/api/admin/disputes/{did}/resolve", {"resolution": "refund", "note": "Buyer is right"}, self.a["token"])
        o = self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]
        self.assertEqual((o["status"], o["payment_status"]), ("refunded", "refunded"))
        self.assertEqual(self.wallet(self.s)["earnings"], 0)
        oid2, did2 = self.open(100)
        self.ok("POST", f"/api/admin/disputes/{did2}/resolve", {"resolution": "release", "note": "Seller is right"}, self.a["token"])
        self.assertEqual(self.wallet(self.s)["earnings"], 5820)


class TestVerificationAndWallet(Base):
    def kyc(self, **o):
        return {"legal_name": "Test Farms", "entity_type": "proprietorship", "gstin": "27AAPFU0939F1ZV", "bank_holder": "Test Farms", "ifsc": "SBIN0001234",
                "account_number": "123456789012", "doc": PNG, **o}

    def test_kyc_flow_and_withdrawals(self):
        s, b, a = self.user("farmer"), self.user(), self.admin()
        self.err(403, "POST", "/api/wallet/withdraw", {"amount": 500}, s["token"])                      # not verified yet
        self.err(400, "POST", "/api/kyc", self.kyc(gstin="27AAPFU0939F1ZX"), s["token"])
        self.err(400, "POST", "/api/kyc", self.kyc(ifsc="BAD"), s["token"])
        self.err(400, "POST", "/api/kyc", self.kyc(doc="data:image/png;base64," + base64.b64encode(b"nope").decode()), s["token"])
        self.err(403, "POST", "/api/kyc", self.kyc(), b["token"])
        self.ok("POST", "/api/kyc", self.kyc(), s["token"])
        st = self.ok("GET", "/api/kyc", token=s["token"])
        self.assertEqual(st["status"], "pending")
        self.assertNotIn("account_number", json.dumps(st))
        self.assertEqual(st["data"]["account_last4"], "9012")
        queue = self.ok("GET", "/api/admin/kyc", token=a["token"])["items"]
        self.assertTrue(any(i["user_id"] == s["id"] for i in queue))
        self.err(400, "POST", f"/api/admin/kyc/{s['id']}/decide", {"decision": "rejected"}, a["token"])  # a reason is required
        self.ok("POST", f"/api/admin/kyc/{s['id']}/decide", {"decision": "approved"}, a["token"])
        lid = self.listing(s)
        self.assertTrue(self.ok("GET", f"/api/listings/{lid}")["listing"]["seller"]["verified"])
        self.ok("POST", "/api/kyc", self.kyc(), s["token"])                                               # editing details sends it back for review
        self.assertFalse(self.ok("GET", f"/api/listings/{lid}")["listing"]["seller"]["verified"])
        self.ok("POST", f"/api/admin/kyc/{s['id']}/decide", {"decision": "approved"}, a["token"])
        self.full_done(s, b, lid)
        self.err(409, "POST", "/api/wallet/withdraw", {"amount": 999999}, s["token"])
        w = self.ok("POST", "/api/wallet/withdraw", {"amount": 1000}, s["token"])["id"]
        self.assertEqual(self.wallet(s)["earnings"], 4820)
        self.ok("POST", f"/api/admin/withdrawals/{w}/decide", {"decision": "rejected", "note": "bank mismatch"}, a["token"])
        self.assertEqual(self.wallet(s)["earnings"], 5820)
        self.err(404, "POST", f"/api/admin/withdrawals/{w}/decide", {"decision": "paid"}, a["token"])

    def full_done(self, s, b, lid, qty=100):
        oid = self.full_order(b, s, lid, qty)
        self.status(b, oid, "delivered")
        return oid

    def test_promotion_uses_wallet(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s, title="Promote me")
        self.err(402, "POST", f"/api/listings/{lid}/promote", {"days": 3}, s["token"])                  # nothing in the wallet
        self.full_done(s, b, lid)                                                                          # earns 5820
        r = self.ok("POST", f"/api/listings/{lid}/promote", {"days": 3}, s["token"])
        self.assertEqual(r["cost"], 147)
        self.assertEqual(self.wallet(s)["earnings"], 5820 - 147)
        self.err(400, "POST", f"/api/listings/{lid}/promote", {"days": 99}, s["token"])
        self.assertTrue(self.ok("GET", "/api/listings?q=Promote me")["listings"][0]["promoted"])

    def test_referral_rewards(self):
        s, a = self.user("farmer"), self.user()
        code = self.ok("GET", "/api/referrals", token=a["token"])["code"]
        b = self.user(ref=code)
        lid = self.listing(s, retail_price=100)
        self.status(b, self.full_order(b, s, lid, 10), "delivered")                                          # 1000 >= minimum
        self.assertEqual(self.wallet(a)["credit"], 100)
        self.assertEqual(self.wallet(b)["credit"], 50)
        oid = self.full_order(b, s, lid, 10)
        self.status(b, oid, "delivered")
        self.assertEqual(self.wallet(a)["credit"], 100)                                                    # paid once only


class TestTrade(Base):
    def test_rfq_to_order_and_recurring(self):
        s1, s2, b, x = self.user("farmer"), self.user("miller"), self.user(), self.user()
        self.listing(s1, variety="Basmati"); self.listing(s2, variety="Basmati")
        r = self.ok("POST", "/api/rfqs", {"variety": "Basmati", "qty_kg": 1000, "target_price": 100, "address": "Shop 1, Bengaluru", "recurring": "weekly"}, b["token"])
        self.assertEqual(r["notified"], len(self.sellers_with("Basmati")))
        self.err(403, "GET", "/api/rfqs", token=b["token"])                     # buyers browse their own requests with ?mine=1
        q1 = self.ok("POST", f"/api/rfqs/{r['id']}/quotes", {"price_per_kg": 98, "qty_kg": 600, "delivery_days": 3}, s1["token"])["id"]
        q2 = self.ok("POST", f"/api/rfqs/{r['id']}/quotes", {"price_per_kg": 95, "qty_kg": 400, "delivery_days": 2}, s2["token"])["id"]
        self.err(400, "POST", f"/api/rfqs/{r['id']}/quotes", {"price_per_kg": 95, "qty_kg": 5000, "delivery_days": 2}, s1["token"])  # more than requested
        seen = self.ok("GET", f"/api/rfqs/{r['id']}", token=s1["token"])["rfq"]
        self.assertEqual(len(seen["quotes"]), 1)                                # a seller sees only their own quote
        self.assertNotIn("address", seen)                                       # and not the buyer's address
        self.err(404, "GET", f"/api/rfqs/{r['id']}", token=x["token"])          # unrelated buyers cannot open it
        mine = self.ok("GET", f"/api/rfqs/{r['id']}", token=b["token"])["rfq"]
        self.assertEqual([q["price_per_kg"] for q in mine["quotes"]], [95, 98])    # cheapest first
        self.err(404, "POST", f"/api/quotes/{q1}/accept", {"payment_method": "cod"}, x["token"])
        a1 = self.ok("POST", f"/api/quotes/{q1}/accept", {"payment_method": "cod"}, b["token"])
        self.assertEqual(a1["rfq_status"], "open")                              # 600 of 1000 filled
        o = self.ok("GET", f"/api/orders/{a1['order_id']}", token=b["token"])["order"]
        self.assertEqual((o["unit_price"], o["qty_kg"], o["source"]), (98, 600, "rfq"))
        a2 = self.ok("POST", f"/api/quotes/{q2}/accept", {"payment_method": "cod"}, b["token"])
        self.assertEqual(a2["rfq_status"], "awarded")
        self.assertEqual(len(self.ok("GET", "/api/recurring", token=b["token"])["recurring"]), 2)   # weekly supply set up per supplier

    def sellers_with(self, variety):
        con = sqlite3.connect(os.environ["RICEHUB_DB"])
        rows = con.execute("SELECT DISTINCT seller_id FROM listings WHERE variety=? AND active=1", (variety,)).fetchall()
        con.close()
        return rows

    def test_chat_and_offer(self):
        s, b, x = self.user("farmer"), self.user(), self.user()
        lid = self.listing(s, retail_price=60)
        c = self.ok("POST", "/api/chats", {"seller_id": s["id"], "listing_id": lid, "body": "Is this fresh?"}, b["token"])["id"]
        self.err(404, "GET", f"/api/chats/{c}", token=x["token"])                                 # strangers cannot read it
        self.ok("POST", f"/api/chats/{c}/messages", {"body": "Yes, this month."}, s["token"])
        self.assertEqual(self.ok("GET", "/api/unread", token=b["token"])["messages"], 1)
        thread = self.ok("GET", f"/api/chats/{c}", token=b["token"])
        self.assertEqual(len(thread["messages"]), 2)
        self.assertEqual(self.ok("GET", "/api/unread", token=b["token"])["messages"], 0)
        offer = {"price": 55, "qty_kg": 100, "address": "Shop 1, Bengaluru", "payment_method": "cod"}
        self.err(400, "POST", f"/api/chats/{c}/messages", {"offer": {**offer, "price": 61}}, b["token"])   # above list price
        self.err(400, "POST", f"/api/chats/{c}/messages", {"offer": offer}, s["token"])                    # sellers cannot make offers
        self.ok("POST", f"/api/chats/{c}/messages", {"offer": offer}, b["token"])
        mid = [m for m in self.ok("GET", f"/api/chats/{c}", token=s["token"])["messages"] if m["kind"] == "offer"][0]["id"]
        self.err(403, "POST", f"/api/messages/{mid}/respond", {"accept": True}, b["token"])               # buyer cannot accept own offer
        r = self.ok("POST", f"/api/messages/{mid}/respond", {"accept": True}, s["token"])
        o = self.ok("GET", f"/api/orders/{r['order_id']}", token=b["token"])["order"]
        self.assertEqual((o["unit_price"], o["subtotal"], o["source"]), (55, 5500, "offer"))
        self.err(409, "POST", f"/api/messages/{mid}/respond", {"accept": True}, s["token"])               # already accepted

    def test_expired_offer(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s)
        c = self.ok("POST", "/api/chats", {"seller_id": s["id"], "listing_id": lid, "body": "Hi"}, b["token"])["id"]
        self.ok("POST", f"/api/chats/{c}/messages", {"offer": {"price": 50, "qty_kg": 20, "address": "x", "payment_method": "cod"}}, b["token"])
        mid = [m for m in self.ok("GET", f"/api/chats/{c}", token=s["token"])["messages"] if m["kind"] == "offer"][0]["id"]
        self.sql("UPDATE messages SET created_at=created_at-? WHERE id=?", 49 * 3600, mid)
        self.err(409, "POST", f"/api/messages/{mid}/respond", {"accept": True}, s["token"])

    def test_recurring_subscription_runs(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s, stock_kg=1000)
        r = self.ok("POST", "/api/recurring", {"listing_id": lid, "qty_kg": 50, "frequency": "weekly", "address": "Shop 1", "payment_method": "cod"}, b["token"])
        self.assertEqual(len(self.ok("GET", "/api/orders", token=b["token"])["orders"]), 1)
        self.sql("UPDATE recurring SET next_ts=? WHERE id=?", int(time.time()) - 10, r["id"])
        self.tick()
        self.assertEqual(len(self.ok("GET", "/api/orders", token=b["token"])["orders"]), 2)
        self.assertEqual(self.ok("GET", f"/api/listings/{lid}")["listing"]["stock_kg"], 900)
        self.tick()
        self.assertEqual(len(self.ok("GET", "/api/orders", token=b["token"])["orders"]), 2)             # not run twice
        self.assertFalse(self.ok("POST", f"/api/recurring/{r['id']}/toggle", {}, b["token"])["active"])
        self.ok("DELETE", f"/api/recurring/{r['id']}", token=b["token"])


class TestReviewsInvoicesAnalytics(Base):
    def test_reviews(self):
        s, b, x = self.user("farmer"), self.user(), self.user()
        lid = self.listing(s)
        oid = self.full_order(b, s, lid, 20)
        self.err(409, "POST", f"/api/orders/{oid}/review", {"rating": 5}, b["token"])                   # not delivered yet
        self.status(b, oid, "delivered")
        self.err(404, "POST", f"/api/orders/{oid}/review", {"rating": 5}, x["token"])
        self.err(400, "POST", f"/api/orders/{oid}/review", {"rating": 9}, b["token"])
        self.ok("POST", f"/api/orders/{oid}/review", {"rating": 4, "body": "Good"}, b["token"])
        self.err(409, "POST", f"/api/orders/{oid}/review", {"rating": 5}, b["token"])
        rv = self.ok("GET", f"/api/listings/{lid}/reviews")
        self.assertEqual((rv["total"], rv["average"]), (1, 4.0))
        self.assertTrue(rv["reviews"][0]["buyer"].startswith("User") and " " not in rv["reviews"][0]["buyer"])
        self.ok("POST", f"/api/reviews/{rv['reviews'][0]['id']}/reply", {"reply": "Thanks!"}, s["token"])
        self.err(404, "POST", f"/api/reviews/{rv['reviews'][0]['id']}/reply", {"reply": "x"}, self.user("farmer")["token"])
        self.assertEqual(self.ok("GET", f"/api/listings/{lid}")["listing"]["avg_rating"], 4.0)

    def test_invoices(self):
        s, b, a = self.user("farmer", name="<b>Evil</b> Farms"), self.user(), self.admin()
        self.ok("POST", "/api/kyc", {"legal_name": "<script>x</script> Farms", "entity_type": "company", "gstin": "27AAPFU0939F1ZV", "bank_holder": "x", "ifsc": "SBIN0001234",
                                     "account_number": "123456789012", "doc": PNG}, s["token"])
        self.ok("POST", f"/api/admin/kyc/{s['id']}/decide", {"decision": "approved"}, a["token"])
        s_gst, s_free = self.listing(s, gst_rate=5, retail_price=100), self.listing(s, gst_rate=0, retail_price=100)
        o1 = self.order(b, s_gst, 50, pay="cod")["id"]                                                      # 5000 incl. 5% GST
        html = self.api("GET", f"/api/orders/{o1}/invoice", token=b["token"], raw=True)[1].decode()
        self.assertIn("TAX INVOICE", html)
        self.assertIn("CGST @ 2.5%", html)                                                                  # same state
        self.assertIn("4,761.90", html)
        self.assertIn("Five Thousand Only", html)
        self.assertNotIn("<script>x", html)                                                                 # escaped
        self.assertIn("&lt;script&gt;", html)
        o2 = self.order(b, s_gst, 50, pay="cod", state="Tamil Nadu")["id"]
        self.assertIn("IGST @ 5%", self.api("GET", f"/api/orders/{o2}/invoice", token=s["token"], raw=True)[1].decode())
        o3 = self.order(b, s_free, 50, pay="cod")["id"]
        self.assertIn("BILL OF SUPPLY", self.api("GET", f"/api/orders/{o3}/invoice", token=b["token"], raw=True)[1].decode())
        self.status(b, o3, "cancelled")
        self.err(409, "GET", f"/api/orders/{o3}/invoice", token=b["token"])

    def test_analytics_prices_and_notifications(self):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s, variety="Kolam")
        for _ in range(3):
            self.status(b, self.full_order(b, s, lid, 100), "delivered")
        an = self.ok("GET", "/api/seller/analytics?days=14", token=s["token"])
        self.assertEqual((an["orders"], an["revenue"], len(an["daily"])), (3, 18000, 14))
        self.assertEqual(an["repeat_rate"], 100)
        self.err(403, "GET", "/api/seller/analytics", token=b["token"])
        pr = self.ok("GET", "/api/prices?variety=Kolam")
        self.assertEqual(pr["weekly"][-1]["avg"], 60.0)
        n = self.ok("GET", "/api/notifications", token=s["token"])
        self.assertGreater(n["unread"], 0)
        self.ok("POST", "/api/notifications/read", {}, s["token"])
        self.assertEqual(self.ok("GET", "/api/unread", token=s["token"])["notifications"], 0)

    def test_message_outbox_queue(self):
        s = self.user("farmer", phone="+91 0000012345")
        b = self.user()
        self.order(b, self.listing(s), 10, pay="cod")
        self.tick()
        a = self.admin()
        items = self.ok("GET", "/api/admin/outbox", token=a["token"])["items"]
        self.assertTrue(any(i["to_addr"] == "+91 0000012345" and i["status"] == "logged" for i in items))


class TestLimits(Base):
    def test_upload_and_body_limits(self):
        s = self.user("farmer")
        lid = self.listing(s)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/listings/{lid}/image", method="POST", data=b"a" * 900_000,
                                     headers={"Authorization": f"Bearer {s['token']}"})
        with self.assertRaises((urllib.error.HTTPError, ConnectionError, urllib.error.URLError)) as cm:
            urllib.request.urlopen(req)
        if isinstance(cm.exception, urllib.error.HTTPError):
            self.assertEqual(cm.exception.code, 413)
        self.err(404, "GET", "/api/nope")
        self.err(405, "DELETE", "/api/me")

    def test_path_traversal(self):
        st, body = self.api("GET", "/..%2fcore.py", raw=True)
        self.assertNotIn(b"def db(", body)


if __name__ == "__main__":
    unittest.main()

"""Owner controls: live settings, homepage content, offer codes and their money."""
import os
import sqlite3
import time

import core
from test_api import Base, PNG


def platform(bucket):
    con = sqlite3.connect(os.environ["RICEHUB_DB"])
    v = con.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id IS NULL AND bucket=?", (bucket,)).fetchone()[0]
    con.close()
    return round(v, 2)


class TestSettings(Base):
    def test_admin_only(self):
        u = self.user()
        self.err(403, "GET", "/api/admin/settings", token=u["token"])
        self.err(403, "PUT", "/api/admin/settings", {"values": {"commission_free": 1}}, u["token"])
        self.err(403, "PUT", "/api/admin/site", {"home": {}}, u["token"])
        self.err(403, "GET", "/api/admin/coupons", token=u["token"])
        self.err(401, "POST", "/api/admin/coupons", {"code": "ABC"})

    def test_commission_change_applies_and_resets(self):
        a, s, b = self.admin(), self.user("farmer"), self.user()
        lid = self.listing(s)
        self.ok("PUT", "/api/admin/settings", {"values": {"commission_free": 5}}, a["token"])
        try:
            oid = self.full_order(b, s, lid, 100)                          # 6000 at 5%
            self.status(b, oid, "delivered")
            self.assertEqual(self.wallet(s)["earnings"], 5700)
        finally:
            d = self.ok("POST", "/api/admin/settings/reset", {"key": "commission_free"}, a["token"])
        flat = {i["key"]: i for g in d["groups"] for i in g["items"]}
        self.assertEqual(flat["commission_free"]["value"], 3.0)
        o = self.order(b, lid, 100)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
        self.assertEqual(self.sql_one("SELECT platform_fee FROM orders WHERE id=?", o["id"]), 180)
        log = self.ok("GET", "/api/admin/settings", token=a["token"])["log"]
        self.assertTrue(any(r["k"] == "commission_free" and r["new"] == "5.0" for r in log))

    def sql_one(self, q, *a):
        con = sqlite3.connect(os.environ["RICEHUB_DB"])
        v = con.execute(q, a).fetchone()[0]
        con.close()
        return v

    def test_validation(self):
        a = self.admin()
        for bad in ({"commission_free": 99}, {"commission_free": -1}, {"commission_free": "abc"}, {"ship_days": 2.5}, {"nope": 1}, {"ship_days": 0}):
            self.err(400, "PUT", "/api/admin/settings", {"values": bad}, a["token"])
        self.err(400, "PUT", "/api/admin/settings", {"values": {}}, a["token"])
        self.err(400, "POST", "/api/admin/settings/reset", {"key": "nope"}, a["token"])

    def test_timing_change_applies(self):
        a, s, b = self.admin(), self.user("farmer"), self.user()
        self.ok("PUT", "/api/admin/settings", {"values": {"unpaid_cancel_hours": 2}}, a["token"])
        try:
            o = self.order(b, self.listing(s), 10)
            self.sql("UPDATE orders SET created_at=created_at-? WHERE id=?", 3 * 3600, o["id"])
            c = core.db(); core.settings_apply(c); c.close()      # the test process runs its own tick, so load the new value here
            self.tick()
            self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["status"], "cancelled")
        finally:
            self.ok("POST", "/api/admin/settings/reset", {"key": "unpaid_cancel_hours"}, a["token"])
            c = core.db(); core.settings_apply(c); c.close()


class TestHome(Base):
    def test_content_and_safety(self):
        a, s = self.admin(), self.user("farmer")
        lid = self.listing(s)
        home = {"hero_title": "Rice <b>direct</b>", "announcement": "Free tips", "announcement_link": "javascript:alert(1)", "banners": [], "featured_ids": [lid], "show_offers": True}
        self.err(400, "PUT", "/api/admin/site", {"home": home}, a["token"])             # unsafe link refused
        home["announcement_link"] = "#/search"
        home["banners"] = [{"title": "Harvest", "text": "New crop", "link": "https://example.com/x", "tone": "gold"}]
        self.ok("PUT", "/api/admin/site", {"home": home}, a["token"])
        d = self.ok("GET", "/api/site")
        self.assertEqual(d["home"]["announcement"], "Free tips")
        self.assertEqual([f["id"] for f in d["featured"]], [lid])
        page = self.api("GET", "/", raw=True)[1].decode()
        self.assertNotIn("<b>direct</b>", page)                                         # never injected as markup
        self.err(400, "PUT", "/api/admin/site", {"home": {**home, "banners": [{"title": "x", "link": "ftp://x"}]}}, a["token"])


class TestOffers(Base):
    def coupon(self, a, **o):
        n = next(__import__("itertools").count(1)) + int(time.time() * 1000) % 100000
        body = {"code": f"T{n}X", "kind": "percent", "value": 10, "min_order": 0, "max_discount": 0, "per_user": 1, "public": False, **o}
        return self.ok("POST", "/api/admin/coupons", body, a["token"])["code"]

    def test_discount_money_flow(self):
        a, s, b = self.admin(), self.user("farmer"), self.user()
        lid = self.listing(s)
        code = self.coupon(a, value=10, max_discount=500)
        r0, e0 = platform("revenue"), platform("escrow")
        o = self.order(b, lid, 100, coupon=code.lower())                    # 6000, 10% = 600 capped at 500
        self.assertEqual((o["subtotal"], o["discount"], o["payable"]), (6000, 500, 5500))
        mine = self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]
        self.assertEqual((mine["discount"], mine["payable"], mine["offer_code"]), (500, 5500, code))
        self.assertNotIn("discount", self.ok("GET", f"/api/orders/{o['id']}", token=s["token"])["order"])
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
        self.assertEqual(self.sql_pay(o["id"]), 5500)                        # buyer is charged the reduced amount
        self.assertEqual(platform("escrow") - e0, 6000)                     # seller's money is the full order value
        self.status(s, o["id"], "accepted"); self.status(s, o["id"], "shipped"); self.status(b, o["id"], "delivered")
        self.assertEqual(self.wallet(s)["earnings"], 5820)                   # seller unaffected by the offer
        self.assertAlmostEqual(platform("revenue") - r0, 180 - 500)          # RiceHub paid for it
        self.assertEqual(platform("escrow") - e0, 0)
        inv = self.api("GET", f"/api/orders/{o['id']}/invoice", token=b["token"], raw=True)[1].decode()
        self.assertIn("Offer discount", inv)

    def sql_pay(self, oid):
        con = sqlite3.connect(os.environ["RICEHUB_DB"])
        v = con.execute("SELECT amount FROM payments WHERE order_id=?", (oid,)).fetchone()[0]
        con.close()
        return v

    def test_cancel_refunds_buyer_share_and_platform_recovers(self):
        a, s, b = self.admin(), self.user("farmer"), self.user()
        code = self.coupon(a, kind="flat", value=200)
        r0, e0 = platform("revenue"), platform("escrow")
        o = self.order(b, self.listing(s), 100, coupon=code)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
        self.status(b, o["id"], "cancelled")
        self.assertEqual(platform("escrow"), e0)
        self.assertEqual(platform("revenue"), r0)                            # offer cost fully returned
        self.assertEqual(self.sql_one2("SELECT status FROM payments WHERE order_id=?", o["id"]), "refunded")

    def sql_one2(self, q, *a):
        con = sqlite3.connect(os.environ["RICEHUB_DB"])
        v = con.execute(q, a).fetchone()[0]
        con.close()
        return v

    def test_rules(self):
        a, s, b = self.admin(), self.user("farmer"), self.user()
        lid = self.listing(s, min_order_kg=1)
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 10, "address": "12 Main Road, Bengaluru", "payment_method": "online", "coupon": "NOPE"}, b["token"])
        code = self.coupon(a, min_order=1000, per_user=1)
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 10, "address": "12 Main Road, Bengaluru", "payment_method": "online", "coupon": code}, b["token"])   # 600 < 1000
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 100, "address": "12 Main Road, Bengaluru", "payment_method": "cod", "coupon": code}, b["token"])    # online only
        chk = self.ok("POST", "/api/coupons/check", {"code": code, "subtotal": 6000}, b["token"])
        self.assertEqual(chk["discount"], 600)
        o = self.order(b, lid, 100, coupon=code)
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 100, "address": "12 Main Road, Bengaluru", "payment_method": "online", "coupon": code}, b["token"])   # once each
        self.status(b, o["id"], "cancelled")                                 # cancelling gives the use back
        self.order(b, lid, 100, coupon=code)
        # a failed coupon never leaves a half-created order or removes stock
        before = self.ok("GET", f"/api/listings/{lid}")["listing"]["stock_kg"]
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 100, "address": "12 Main Road, Bengaluru", "payment_method": "online", "coupon": "ZZZ999"}, b["token"])
        self.assertEqual(self.ok("GET", f"/api/listings/{lid}")["listing"]["stock_kg"], before)

    def test_limits_dates_and_admin(self):
        a, s, b, c = self.admin(), self.user("farmer"), self.user(), self.user()
        lid = self.listing(s)
        code = self.coupon(a, max_uses=1, per_user=0)
        self.order(b, lid, 10, coupon=code)
        self.err(400, "POST", "/api/orders", {"listing_id": lid, "qty_kg": 10, "address": "12 Main Road, Bengaluru", "payment_method": "online", "coupon": code}, c["token"])
        ended = self.coupon(a, ends="2020-01-01")
        self.err(400, "POST", "/api/coupons/check", {"code": ended, "subtotal": 1000}, b["token"])
        self.err(400, "POST", "/api/admin/coupons", {"code": "x", "kind": "percent", "value": 10}, a["token"])
        self.err(400, "POST", "/api/admin/coupons", {"code": "OKAY1", "kind": "percent", "value": 80}, a["token"])
        self.err(400, "POST", "/api/admin/coupons", {"code": "OKAY1", "kind": "percent", "value": 10, "ends": "2026-02-31"}, a["token"])
        self.err(409, "POST", f"/api/admin/coupons/{code}/delete", {}, a["token"])      # used codes can only be switched off
        self.ok("POST", f"/api/admin/coupons/{code}/off", {}, a["token"])
        self.err(400, "POST", "/api/coupons/check", {"code": code, "subtotal": 1000}, c["token"])
        pub = self.coupon(a, public=True, label="Festival offer")
        self.assertIn(pub, [x["code"] for x in self.ok("GET", "/api/site")["offers"]])
        self.ok("POST", f"/api/admin/coupons/{pub}/delete", {}, a["token"])
        self.assertNotIn(pub, [x["code"] for x in self.ok("GET", "/api/site")["offers"]])

    def test_partial_dispute_refund_proportional(self):
        a, s, b = self.admin(), self.user("farmer"), self.user()
        code = self.coupon(a, kind="flat", value=600)                        # 10% of 6000
        r0, e0 = platform("revenue"), platform("escrow")
        o = self.order(b, self.listing(s), 100, coupon=code)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
        self.status(s, o["id"], "accepted"); self.status(s, o["id"], "shipped")
        d = self.ok("POST", f"/api/orders/{o['id']}/dispute", {"reason": "short_quantity", "details": "10 kg short", "photos": [PNG]}, b["token"])
        did = d.get("id") or self.sql_one2("SELECT id FROM disputes WHERE order_id=?", o["id"])
        self.ok("POST", f"/api/admin/disputes/{did}/resolve", {"resolution": "partial", "refund_amount": 1000, "note": "part"}, a["token"])
        self.assertEqual(platform("escrow"), e0)                            # nothing stuck in escrow
        # kept 5000: seller gets 4850; RiceHub keeps 150 fee, paid 600 offer, got 100 of it back on the 1000 refund
        self.assertEqual(self.wallet(s)["earnings"], 4850)
        self.assertAlmostEqual(platform("revenue") - r0, 150 - 600 + 100)

"""Delivery code, seller deadlines (auto-cancel / auto-refund), dispute photos, reliability ranking."""
import unittest

from test_api import Base, PNG


class TestDeliveryCode(Base):
    def setUp(self):
        self.s, self.b = self.user("farmer"), self.user()
        self.lid = self.listing(self.s)

    def test_code_flow(self):
        oid = self.full_order(self.b, self.s, self.lid, 10)
        bo = self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]
        so = self.ok("GET", f"/api/orders/{oid}", token=self.s["token"])["order"]
        code = bo["delivery_code"]
        self.assertRegex(code, r"^\d{4}$")
        self.assertNotIn("delivery_code", so)                                   # the seller must never see it
        wrong = "0000" if code != "0000" else "1111"
        d = self.err(400, "POST", f"/api/orders/{oid}/deliver", {"code": wrong}, self.s["token"])
        self.assertIn("4 tries left", d["error"])
        self.err(403, "POST", f"/api/orders/{oid}/deliver", {"code": code}, self.b["token"])        # buyer is not a seller
        self.ok("POST", f"/api/orders/{oid}/deliver", {"code": code}, self.s["token"])
        self.assertEqual(self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]["status"], "delivered")
        self.assertGreater(self.wallet(self.s)["earnings"], 0)
        self.err(409, "POST", f"/api/orders/{oid}/deliver", {"code": code}, self.s["token"])     # only once

    def test_guessing_is_limited(self):
        oid = self.full_order(self.b, self.s, self.lid, 10)
        code = self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]["delivery_code"]
        wrong = "0000" if code != "0000" else "1111"
        for _ in range(5):
            self.err(400, "POST", f"/api/orders/{oid}/deliver", {"code": wrong}, self.s["token"])
        self.err(429, "POST", f"/api/orders/{oid}/deliver", {"code": code}, self.s["token"])      # even the right code is refused now
        self.ok("POST", f"/api/orders/{oid}/status", {"status": "delivered"}, self.b["token"])    # the buyer can still confirm

    def test_expected_date_and_late(self):
        oid = self.order(self.b, self.lid, 10)["id"]
        self.ok("POST", "/api/orders/pay", {"ids": [oid]}, self.b["token"])
        self.status(self.s, oid, "accepted")
        self.status(self.s, oid, "shipped", carrier="VRL", eta_days=2)
        o = self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]
        self.assertEqual(o["expected_by"], o["shipped_at"] + 2 * 86400)
        self.assertFalse(o["late"])
        self.sql("UPDATE orders SET shipped_at=shipped_at-? WHERE id=?", 5 * 86400, oid)
        self.assertTrue(self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]["late"])


class TestDeadlines(Base):
    def setUp(self):
        self.s, self.b = self.user("farmer"), self.user()
        self.lid = self.listing(self.s)

    def test_unaccepted_order_is_cancelled_and_refunded(self):
        o = self.order(self.b, self.lid, 10)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, self.b["token"])
        self.tick()
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=self.b["token"])["order"]["status"], "placed")
        self.sql("UPDATE orders SET created_at=created_at-? WHERE id=?", 49 * 3600, o["id"])
        self.tick()
        x = self.ok("GET", f"/api/orders/{o['id']}", token=self.b["token"])["order"]
        self.assertEqual((x["status"], x["payment_status"]), ("cancelled", "refunded"))

    def test_unshipped_order_is_cancelled(self):
        o = self.order(self.b, self.lid, 10)
        self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, self.b["token"])
        self.status(self.s, o["id"], "accepted")
        self.sql("UPDATE orders SET updated_at=updated_at-? WHERE id=?", 6 * 86400, o["id"])
        self.tick()
        x = self.ok("GET", f"/api/orders/{o['id']}", token=self.b["token"])["order"]
        self.assertEqual((x["status"], x["payment_status"]), ("cancelled", "refunded"))

    def test_unanswered_dispute_refunds_buyer(self):
        oid = self.full_order(self.b, self.s, self.lid, 10)
        d = self.ok("POST", f"/api/orders/{oid}/dispute", {"reason": "quality_issue", "details": "bad", "photos": [PNG]}, self.b["token"])
        self.tick()
        self.assertEqual(self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]["status"], "shipped")
        self.sql("UPDATE disputes SET created_at=created_at-? WHERE id=?", 49 * 3600, d["id"])
        self.tick()
        x = self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]
        self.assertEqual((x["status"], x["payment_status"]), ("refunded", "refunded"))
        self.assertEqual(self.wallet(self.s)["earnings"], 0)

    def test_answered_dispute_waits_for_admin(self):
        oid = self.full_order(self.b, self.s, self.lid, 10)
        d = self.ok("POST", f"/api/orders/{oid}/dispute", {"reason": "other", "details": "hm"}, self.b["token"])
        self.ok("POST", f"/api/disputes/{d['id']}/respond", {"response": "We disagree"}, self.s["token"])
        self.sql("UPDATE disputes SET created_at=created_at-? WHERE id=?", 49 * 3600, d["id"])
        self.tick()
        self.assertEqual(self.ok("GET", f"/api/orders/{oid}", token=self.b["token"])["order"]["status"], "shipped")


class TestPhotos(Base):
    def setUp(self):
        self.s, self.b = self.user("farmer"), self.user()
        self.lid = self.listing(self.s)

    def test_photo_rules_and_privacy(self):
        oid = self.full_order(self.b, self.s, self.lid, 10)
        self.err(400, "POST", f"/api/orders/{oid}/dispute", {"reason": "wrong_item", "details": "x"}, self.b["token"])          # photo required
        self.err(400, "POST", f"/api/orders/{oid}/dispute", {"reason": "wrong_item", "details": "x", "photos": [PNG] * 4}, self.b["token"])
        self.err(400, "POST", f"/api/orders/{oid}/dispute", {"reason": "wrong_item", "details": "x", "photos": ["data:image/png;base64,AAAA"]}, self.b["token"])
        d = self.ok("POST", f"/api/orders/{oid}/dispute", {"reason": "wrong_item", "details": "x", "photos": [PNG, PNG]}, self.b["token"])
        o = self.ok("GET", f"/api/orders/{oid}", token=self.s["token"])["order"]
        self.assertEqual(o["dispute"]["photos"], 2)
        self.assertIsNotNone(o["dispute"]["reply_by"])
        for who in (self.b, self.s):
            st, raw = self.api("GET", f"/api/disputes/{d['id']}/photos/2", token=who["token"], raw=True)
            self.assertEqual((st, raw[:4]), (200, b"\x89PNG"))
        self.err(404, "GET", f"/api/disputes/{d['id']}/photos/3", token=self.b["token"], raw=True)
        self.err(404, "GET", f"/api/disputes/{d['id']}/photos/1", token=self.user()["token"], raw=True)   # a stranger
        self.err(401, "GET", f"/api/disputes/{d['id']}/photos/1", raw=True)

    def test_not_delivered_needs_no_photo(self):
        oid = self.full_order(self.b, self.s, self.lid, 10)
        self.ok("POST", f"/api/orders/{oid}/dispute", {"reason": "not_delivered", "details": "never came"}, self.b["token"])


class TestReliability(Base):
    def test_slow_seller_drops_from_search_and_good_one_gets_badge(self):
        good, slow, b = self.user("farmer"), self.user("farmer"), self.user()
        lg = self.listing(good, title="GoodSeller rice", variety="Sona Masoori")
        ls = self.listing(slow, title="SlowSeller rice", variety="Sona Masoori")
        for _ in range(5):                       # slow seller: five paid orders that expire unanswered
            o = self.order(b, ls, 10)
            self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
            self.sql("UPDATE orders SET created_at=created_at-? WHERE id=?", 49 * 3600, o["id"])
        for _ in range(3):                       # good seller: quick accept and ship
            o = self.order(b, lg, 10)
            self.ok("POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])
            self.status(good, o["id"], "accepted")
            self.status(good, o["id"], "shipped", carrier="VRL")
        self.tick()
        found = self.ok("GET", "/api/listings?variety=Sona%20Masoori")["listings"]
        ids = [x["id"] for x in found]
        self.assertIn(lg, ids)
        self.assertNotIn(ls, ids)
        g = next(x for x in found if x["id"] == lg)
        self.assertEqual(set(g["seller"]["badges"]), {"fast_replies", "ships_on_time"})
        shop = self.ok("GET", f"/api/listings?seller_id={slow['id']}")["listings"]       # their own shop page still works
        self.assertEqual([x["id"] for x in shop], [ls])


if __name__ == "__main__":
    unittest.main()

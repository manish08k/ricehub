"""Integration tests: the live payment flow and message providers, run against a fake provider server (no network, no real keys).
Run:  python3 -m unittest discover -s tests -v"""
import base64
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from test_api import Base, ROOT, free_port, core

KEY, SECRET, WH = "rzp_test_key", "rzp_test_secret", "whsec_test"


class Fake(BaseHTTPRequestHandler):
    """Pretends to be Razorpay, MSG91 and the WhatsApp Cloud API. State lives on the class so tests can inspect it."""
    orders, payments, refunds, sms, wa, hook = {}, {}, [], [], [], []
    fail_sms = False

    def log_message(self, *a):
        pass

    def _reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _authed(self):
        want = "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
        return self.headers.get("Authorization") == want

    def do_POST(self):
        b = self._body()
        if self.path == "/rzp/orders":
            if not self._authed():
                return self._reply(401, {"error": {"description": "bad key"}})
            oid = f"order_{len(Fake.orders) + 1}"
            Fake.orders[oid] = {"id": oid, **b}
            return self._reply(200, Fake.orders[oid])
        if self.path.startswith("/rzp/payments/") and self.path.endswith("/refund"):
            Fake.refunds.append((self.path.split("/")[3], b["amount"]))
            return self._reply(200, {"id": f"rfnd_{len(Fake.refunds)}"})
        if self.path == "/msg91/flow/":
            if Fake.fail_sms:
                return self._reply(503, {"error": "down"})
            Fake.sms.append((self.headers.get("authkey"), b)); return self._reply(200, {"type": "success"})
        if self.path.endswith("/messages"):
            Fake.wa.append((self.headers.get("Authorization"), b)); return self._reply(200, {"messages": [{"id": "wamid.1"}]})
        if self.path == "/hook":
            Fake.hook.append((self.headers.get("Authorization"), b)); return self._reply(200, {})
        self._reply(404, {})

    def do_GET(self):
        if not self._authed():
            return self._reply(401, {"error": {"description": "bad key"}})
        parts = self.path.split("/")
        if self.path.startswith("/rzp/orders/"):
            return self._reply(200, Fake.orders[parts[3]]) if parts[3] in Fake.orders else self._reply(404, {})
        if self.path.startswith("/rzp/payments/"):
            return self._reply(200, Fake.payments[parts[3]]) if parts[3] in Fake.payments else self._reply(404, {})
        self._reply(404, {})


def sign(order_id, payment_id, secret=SECRET):
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


class Live(Base):
    """The API server runs with RICEHUB_PAYMENTS=razorpay pointed at the fake provider."""
    @classmethod
    def setUpClass(cls):
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.fake.server_port}"
        cls.saved = dict(os.environ)
        os.environ.update({"RICEHUB_PAYMENTS": "razorpay", "RAZORPAY_KEY_ID": KEY, "RAZORPAY_KEY_SECRET": SECRET, "RAZORPAY_WEBHOOK_SECRET": WH,
                           "RAZORPAY_API_BASE": base + "/rzp", "RICEHUB_MSG_PROVIDER": "msg91", "MSG91_AUTHKEY": "ak", "MSG91_TEMPLATE_ID": "tpl1", "MSG91_API_BASE": base + "/msg91"})
        super().setUpClass()
        cls.base = base

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.fake.shutdown()
        os.environ.clear(); os.environ.update(cls.saved)

    def pay_in_provider(self, rz_order_id, status="captured"):
        pid = f"pay_{len(Fake.payments) + 1}"
        Fake.payments[pid] = {"id": pid, "order_id": rz_order_id, "status": status, "amount": Fake.orders[rz_order_id]["amount"]}
        return pid

    def setup_order(self, qty=10):
        s, b = self.user("farmer"), self.user()
        lid = self.listing(s)
        o = self.order(b, lid, qty)
        return s, b, o

    def test_meta_and_sandbox_endpoint_closed(self):
        self.assertEqual(self.ok("GET", "/api/meta")["payments"], "live")
        s, b, o = self.setup_order()
        self.err(400, "POST", "/api/orders/pay", {"ids": [o["id"]]}, b["token"])         # no free "pay" button in live mode

    def test_full_payment_flow_and_refund(self):
        s, b, o = self.setup_order(10)
        st = self.ok("POST", "/api/payments/start", {"ids": [o["id"]]}, b["token"])
        self.assertEqual((st["provider"], st["key_id"], st["amount"]), ("razorpay", KEY, 60000))          # 10 kg x 60 = 600 rupees = 60000 paise, computed on the server
        pid = self.pay_in_provider(st["order_id"])
        self.err(400, "POST", "/api/payments/verify", {"razorpay_order_id": st["order_id"], "razorpay_payment_id": pid, "razorpay_signature": "forged"}, b["token"])
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["payment_status"], "unpaid")
        self.ok("POST", "/api/payments/verify", {"razorpay_order_id": st["order_id"], "razorpay_payment_id": pid, "razorpay_signature": sign(st["order_id"], pid)}, b["token"])
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["payment_status"], "held")
        # paying again with the same proof must not double count escrow
        self.ok("POST", "/api/payments/verify", {"razorpay_order_id": st["order_id"], "razorpay_payment_id": pid, "razorpay_signature": sign(st["order_id"], pid)}, b["token"])
        self.assertEqual(self.wallet(s)["in_escrow"], 582)
        # seller rejects -> real refund call goes to the provider for the full amount
        self.status(s, o["id"], "rejected", reason="out of stock")
        self.assertEqual(Fake.refunds[-1], (pid, 60000))

    def test_cannot_pay_someone_elses_order_or_wrong_amount(self):
        s, b, o = self.setup_order(10)
        other = self.user()
        self.err(404, "POST", "/api/payments/start", {"ids": [o["id"]]}, other["token"])
        st = self.ok("POST", "/api/payments/start", {"ids": [o["id"]]}, b["token"])
        pid = self.pay_in_provider(st["order_id"])
        self.err(404, "POST", "/api/payments/verify", {"razorpay_order_id": st["order_id"], "razorpay_payment_id": pid, "razorpay_signature": sign(st["order_id"], pid)}, other["token"])
        # provider says the payment was for less than the order total -> refuse
        Fake.payments[pid]["amount"] = 100
        self.err(400, "POST", "/api/payments/verify", {"razorpay_order_id": st["order_id"], "razorpay_payment_id": pid, "razorpay_signature": sign(st["order_id"], pid)}, b["token"])
        # a payment that is only authorized, not captured
        st2 = self.ok("POST", "/api/payments/start", {"ids": [o["id"]]}, b["token"])
        pid2 = self.pay_in_provider(st2["order_id"], status="authorized")
        self.err(402, "POST", "/api/payments/verify", {"razorpay_order_id": st2["order_id"], "razorpay_payment_id": pid2, "razorpay_signature": sign(st2["order_id"], pid2)}, b["token"])
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["payment_status"], "unpaid")

    def test_webhook_settles_and_rejects_bad_signature(self):
        s, b, o = self.setup_order(10)
        st = self.ok("POST", "/api/payments/start", {"ids": [o["id"]]}, b["token"])
        pid = self.pay_in_provider(st["order_id"])
        body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": pid, "order_id": st["order_id"]}}}}).encode()

        def hook(sig):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/webhooks/razorpay", data=body, method="POST", headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        self.assertEqual(hook("nope"), 400)
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["payment_status"], "unpaid")
        self.assertEqual(hook(hmac.new(WH.encode(), body, hashlib.sha256).hexdigest()), 200)
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["payment_status"], "held")
        self.assertEqual(hook(hmac.new(WH.encode(), body, hashlib.sha256).hexdigest()), 200)           # a retry changes nothing
        self.assertEqual(self.wallet(s)["in_escrow"], 582)

    def test_provider_outage_takes_no_money(self):
        s, b, o = self.setup_order(10)
        orig = Fake.orders
        self.fake.shutdown(); self.fake.server_close()
        try:
            self.err(502, "POST", "/api/payments/start", {"ids": [o["id"]]}, b["token"])
        finally:      # restart on the same port for later tests
            type(self).fake = ThreadingHTTPServer(("127.0.0.1", int(self.base.rsplit(":", 1)[1])), Fake)
            threading.Thread(target=self.fake.serve_forever, daemon=True).start()
            Fake.orders = orig
        self.assertEqual(self.ok("GET", f"/api/orders/{o['id']}", token=b["token"])["order"]["payment_status"], "unpaid")

    def test_sms_is_really_sent_to_valid_numbers_only(self):
        Fake.sms.clear()
        s = self.user("farmer", phone="+91 98450 12345")
        self.ok("PUT", "/api/me", {"name": s["name"], "phone": "+91 98450 12345", "city": "Mandya", "state": "Karnataka", "address": "x", "notify_sms": True, "lang": "en"}, s["token"])
        demo = self.user("farmer", phone="+91 0000000123")
        self.ok("PUT", "/api/me", {"name": demo["name"], "phone": "+91 0000000123", "city": "Mandya", "state": "Karnataka", "address": "x", "notify_sms": True, "lang": "en"}, demo["token"])
        b = self.user()
        for seller in (s, demo):
            lid = self.listing(seller)
            self.order(b, lid, 10, pay="cod")
        self.tick()
        self.tick()
        tos = [r["recipients"][0]["mobiles"] for _, r in Fake.sms]
        self.assertIn("919845012345", tos)
        self.assertEqual(len([t for t in tos if t == "919845012345"]), 1)               # sent once, not on every tick
        self.assertFalse(any("0000000" in t for t in tos))                                # fake demo number never reaches the provider
        self.assertEqual(Fake.sms[0][0], "ak")


class TestMessageProviders(unittest.TestCase):
    """The adapters themselves, in-process."""
    @classmethod
    def setUpClass(cls):
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.fake.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()

    def setUp(self):
        self.saved = dict(os.environ)
        Fake.wa.clear(); Fake.hook.clear(); Fake.sms.clear(); Fake.fail_sms = False
        import integrations
        self.i = integrations

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_phone_normalisation(self):
        n = self.i.normalize_phone
        self.assertEqual(n("98450 12345"), "919845012345")
        self.assertEqual(n("+91 98450-12345"), "919845012345")
        self.assertEqual(n("09845012345"), "919845012345")
        self.assertIsNone(n("+91 0000000123"))
        self.assertIsNone(n("12345"))
        self.assertIsNone(n("5845012345"))          # Indian mobiles start with 6-9

    def test_whatsapp_template_message(self):
        os.environ.update({"WHATSAPP_TOKEN": "tok", "WHATSAPP_PHONE_ID": "555", "WHATSAPP_TEMPLATE": "order_update", "WHATSAPP_API_BASE": self.base})
        self.assertTrue(self.i.send_via_provider("whatsapp", "whatsapp", "9845012345", "Order #5 is paid"))
        auth, body = Fake.wa[0]
        self.assertEqual(auth, "Bearer tok")
        self.assertEqual((body["to"], body["template"]["name"]), ("919845012345", "order_update"))
        self.assertEqual(body["template"]["components"][0]["parameters"][0]["text"], "Order #5 is paid")
        self.assertFalse(self.i.send_via_provider("whatsapp", "sms", "9845012345", "x"))   # not this provider's channel -> skipped

    def test_webhook_provider_and_errors(self):
        os.environ.update({"RICEHUB_MSG_URL": self.base + "/hook", "RICEHUB_MSG_TOKEN": "t"})
        self.assertTrue(self.i.send_via_provider("webhook", "sms", "+91 98450 12345", "hello"))
        self.assertEqual(Fake.hook[0], ("Bearer t", {"channel": "sms", "to": "+91 98450 12345", "body": "hello"}))
        with self.assertRaises(self.i.IntegrationError):
            self.i.send_via_provider("nonsense", "sms", "9845012345", "x")
        os.environ.pop("MSG91_AUTHKEY", None)
        with self.assertRaises(self.i.IntegrationError):
            self.i.send_via_provider("msg91", "sms", "9845012345", "x")

    def test_signature_helpers(self):
        g = self.i.RazorpayGateway(KEY, SECRET, WH)
        self.assertTrue(g.verify_signature("o1", "p1", sign("o1", "p1")))
        self.assertFalse(g.verify_signature("o1", "p2", sign("o1", "p1")))
        self.assertFalse(g.verify_signature("o1", "p1", ""))
        self.assertFalse(self.i.RazorpayGateway(KEY, SECRET, "").verify_webhook(b"{}", "anything"))   # webhook disabled without a secret
        self.assertEqual(g.paise(599.995), 60000)


if __name__ == "__main__":
    unittest.main()

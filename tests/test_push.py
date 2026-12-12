"""Phone/browser push alerts: signing, safety of the address, delivery, clean-up."""
import base64
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import webpush
from test_api import Base


class FakePush(BaseHTTPRequestHandler):
    hits, status = [], 201

    def do_POST(self):
        FakePush.hits.append((self.path, dict(self.headers)))
        self.send_response(FakePush.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class TestPush(Base):
    @classmethod
    def setUpClass(cls):
        cls.fake = HTTPServer(("127.0.0.1", 0), FakePush)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        os.environ["RICEHUB_PUSH_ALLOW_ANY"] = "1"          # tests only: lets the server call our local fake
        try:
            super().setUpClass()
        finally:
            del os.environ["RICEHUB_PUSH_ALLOW_ANY"]

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        super().tearDownClass()

    def setUp(self):
        FakePush.hits.clear()
        FakePush.status = 201
        self.s, self.b = self.user("farmer"), self.user()
        self.lid = self.listing(self.s)
        self.ep = f"http://127.0.0.1:{self.fake.server_port}/push/{next(__import__('test_api').SEQ)}"

    def wait_hits(self, n=1, secs=10):
        end = time.time() + secs
        while time.time() < end and len(FakePush.hits) < n:
            time.sleep(0.2)
        return self.mine()

    def mine(self):                                           # a slow alert from an earlier test must not be counted here
        path = self.ep.replace(f"http://127.0.0.1:{self.fake.server_port}", "")
        return [h for h in FakePush.hits if h[0] == path]

    def test_new_order_pushes_to_seller(self):
        self.ok("POST", "/api/push/subscribe", {"endpoint": self.ep}, self.s["token"])
        self.order(self.b, self.lid, 10)
        hits = self.wait_hits()
        self.assertEqual(len(hits), 1)
        path, hdr = hits[0]
        self.assertEqual(path, self.ep.replace(f"http://127.0.0.1:{self.fake.server_port}", ""))
        self.assertEqual(hdr.get("Content-Length"), "0")
        # the signed header proves it is us
        auth = hdr["Authorization"]
        self.assertTrue(auth.startswith("vapid t="))
        jwt, key = auth[len("vapid t="):].split(", k=")
        self.assertEqual(key, self.ok("GET", "/api/push/key")["key"])
        head, body, sig = jwt.split(".")
        claims = json.loads(b64d(body))
        self.assertEqual(claims["aud"], f"http://127.0.0.1:{self.fake.server_port}")
        self.assertGreater(claims["exp"], time.time())
        self.assertLess(claims["exp"], time.time() + 24 * 3600)
        self.assertTrue(claims["sub"].startswith("mailto:"))
        try:
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import ec
            from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        except ImportError:
            return
        raw = b64d(sig)
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64d(key))
        pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))

    def test_peek_returns_latest_news_and_rejects_strangers(self):
        self.ok("POST", "/api/push/subscribe", {"endpoint": self.ep}, self.s["token"])
        o = self.order(self.b, self.lid, 10)
        n = self.ok("POST", "/api/push/peek", {"endpoint": self.ep})
        self.assertIn(f"#{o['id']}", n["title"] + n["body"])
        self.err(404, "POST", "/api/push/peek", {"endpoint": "http://127.0.0.1:1/nope"})

    def test_expired_address_is_removed(self):
        self.ok("POST", "/api/push/subscribe", {"endpoint": self.ep}, self.s["token"])
        FakePush.status = 410
        self.order(self.b, self.lid, 10)
        self.wait_hits()
        time.sleep(1)
        FakePush.hits.clear()
        self.order(self.b, self.lid, 10)
        time.sleep(5)
        self.assertEqual(len(self.mine()), 0)                  # the dead address is not called again

    def test_unsubscribe_stops_alerts_and_other_user_cannot_hijack(self):
        self.ok("POST", "/api/push/subscribe", {"endpoint": self.ep}, self.s["token"])
        self.ok("POST", "/api/push/unsubscribe", {"endpoint": self.ep}, self.b["token"])      # someone else's call changes nothing
        self.order(self.b, self.lid, 10)
        self.assertEqual(len(self.wait_hits()), 1)
        FakePush.hits.clear()
        self.ok("POST", "/api/push/unsubscribe", {"endpoint": self.ep}, self.s["token"])
        self.order(self.b, self.lid, 10)
        time.sleep(5)
        self.assertEqual(len(self.mine()), 0)

    def test_needs_login_and_valid_address(self):
        self.err(401, "POST", "/api/push/subscribe", {"endpoint": self.ep})
        self.err(400, "POST", "/api/push/subscribe", {"endpoint": "javascript:alert(1)"}, self.s["token"])
        self.err(400, "POST", "/api/push/subscribe", {"endpoint": 5}, self.s["token"])


class TestPushSafety(Base):
    """Without the test switch the server will only call the real browser push services (it must never fetch arbitrary addresses)."""

    def test_only_real_push_services(self):
        u = self.user()
        for bad in ("https://evil.example.com/x", "http://fcm.googleapis.com/x", "http://127.0.0.1:9/x", "https://169.254.169.254/latest",
                    "https://fcm.googleapis.com.evil.com/x"):
            self.err(400, "POST", "/api/push/subscribe", {"endpoint": bad}, u["token"])
        for good in ("https://fcm.googleapis.com/fcm/send/abc", "https://updates.push.services.mozilla.com/wpush/v2/abc",
                     "https://web.push.apple.com/abc", "https://wns2-par02p.notify.windows.com/w/?token=abc"):
            self.ok("POST", "/api/push/subscribe", {"endpoint": good}, u["token"])

    def test_signing_known_answer(self):
        d = 0xC9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721      # RFC 6979 P-256 test key
        self.assertEqual(webpush.public_key(d)[1:33].hex(), "60fed4ba255a9d31c961eb74c6356d68c049b8923b61fa6ce669622e60f29fb6")


if __name__ == "__main__":
    unittest.main()

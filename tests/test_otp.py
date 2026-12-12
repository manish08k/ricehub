"""Phone-number (OTP) login tests."""
import unittest
from itertools import count

from test_api import Base

NUM = count(9845000100)


class TestOtp(Base):
    def phone(self):
        return str(next(NUM))

    def request(self, phone):
        return self.ok("POST", "/api/otp/request", {"phone": phone})["dev_code"]

    def test_new_user_signup_and_return_login(self):
        p = self.phone()
        code = self.request(p)
        self.err(400, "POST", "/api/otp/verify", {"phone": p, "code": "000000" if code != "000000" else "111111"})
        r = self.ok("POST", "/api/otp/verify", {"phone": p, "code": code})
        self.assertTrue(r.get("need_profile"))                                          # unknown phone: ask who they are, code stays valid
        r = self.ok("POST", "/api/otp/verify", {"phone": p, "code": code, "name": "Ravi Kumar", "role": "retailer", "city": "Mysuru", "state": "Karnataka"})
        self.assertTrue(r["new"])
        self.assertEqual((r["user"]["name"], r["user"]["role"]), ("Ravi Kumar", "retailer"))
        me = self.ok("GET", "/api/me", token=r["token"])["user"]
        self.assertEqual(me["phone"], "+91" + p)
        self.err(400, "POST", "/api/otp/verify", {"phone": p, "code": code})              # a code works once
        # later: same phone, no profile needed, same account
        import time
        from core import now
        self.sql("UPDATE otps SET created_at=created_at-100 WHERE phone=?", "91" + p)       # skip the 30 s resend wait
        code2 = self.request(p)
        r2 = self.ok("POST", "/api/otp/verify", {"phone": p, "code": code2})
        self.assertFalse(r2["new"])
        self.assertEqual(r2["user"]["id"], r["user"]["id"])

    def test_phone_user_can_order_and_get_alerts_setup(self):
        p = self.phone()
        code = self.request(p)
        r = self.ok("POST", "/api/otp/verify", {"phone": p, "code": code, "name": "Seller Sam", "role": "farmer", "city": "Mandya", "state": "Karnataka"})
        self.assertTrue(r["user"]["can_sell"])
        lid = self.listing({"token": r["token"]})
        self.assertGreater(lid, 0)

    def test_limits(self):
        self.err(400, "POST", "/api/otp/request", {"phone": "12345"})
        self.err(400, "POST", "/api/otp/request", {"phone": "5845012345"})
        p = self.phone()
        code = self.request(p)
        self.err(429, "POST", "/api/otp/request", {"phone": p})                           # resend too fast
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.err(400, "POST", "/api/otp/verify", {"phone": p, "code": wrong})
        self.err(429, "POST", "/api/otp/verify", {"phone": p, "code": code})              # locked even with the right code
        self.err(400, "POST", "/api/otp/verify", {"phone": self.phone(), "code": "123456"})   # no code was requested for this number

    def test_hourly_cap_per_phone(self):
        p = self.phone()
        for _ in range(5):
            self.request(p)
            self.sql("UPDATE otps SET created_at=created_at-100 WHERE phone=?", "91" + p)
        self.err(429, "POST", "/api/otp/request", {"phone": p})

    def test_suspended_phone_user_blocked(self):
        p = self.phone()
        r = self.ok("POST", "/api/otp/verify", {"phone": p, "code": self.request(p), "name": "Bad Actor", "role": "retailer"})
        self.sql("UPDATE users SET suspended=1 WHERE id=?", r["user"]["id"])
        self.sql("UPDATE otps SET created_at=created_at-100 WHERE phone=?", "91" + p)
        self.err(403, "POST", "/api/otp/verify", {"phone": p, "code": self.request(p)})

    def test_registering_with_a_phone_does_not_claim_it(self):
        victim = self.phone()
        attacker = self.user("retailer", phone="+91" + victim)                              # typed into a profile, never proven
        r = self.ok("POST", "/api/otp/verify", {"phone": victim, "code": self.request(victim), "name": "Real Owner", "role": "retailer"})
        self.assertNotEqual(r["user"]["id"], attacker["id"])                                # the real owner gets a fresh account, not the attacker's

    def test_link_phone_to_email_account(self):
        u = self.user("retailer")
        p = self.phone()
        code = self.request(p)
        self.err(401, "POST", "/api/otp/link", {"phone": p, "code": code})
        self.ok("POST", "/api/otp/link", {"phone": p, "code": code}, token=u["token"])
        self.sql("UPDATE otps SET created_at=created_at-100 WHERE phone=?", "91" + p)
        r = self.ok("POST", "/api/otp/verify", {"phone": p, "code": self.request(p)})
        self.assertEqual(r["user"]["id"], u["id"])                                           # now signs in to the same account
        other = self.user("retailer")
        self.sql("UPDATE otps SET created_at=created_at-100 WHERE phone=?", "91" + p)
        self.err(409, "POST", "/api/otp/link", {"phone": p, "code": self.request(p)}, token=other["token"])


if __name__ == "__main__":
    unittest.main()

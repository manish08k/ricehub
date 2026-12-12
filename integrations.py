"""Real-world integrations, all configured by environment variables and all optional.

Payments  : RICEHUB_PAYMENTS=razorpay  + RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET
Messages  : RICEHUB_MSG_PROVIDER=msg91 | whatsapp | webhook | log (default)
            msg91    : MSG91_AUTHKEY, MSG91_TEMPLATE_ID (DLT-approved template with one variable named VAR1)
            whatsapp : WHATSAPP_TOKEN, WHATSAPP_PHONE_ID, WHATSAPP_TEMPLATE (approved template with one body variable), WHATSAPP_LANG (default en)
            webhook  : RICEHUB_MSG_URL (receives JSON {channel,to,body}); optional RICEHUB_MSG_TOKEN (sent as Bearer)
Base URLs can be overridden (RAZORPAY_API_BASE, MSG91_API_BASE, WHATSAPP_API_BASE) which is how the tests run against a fake server.
Standard library only."""
import base64
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.request


class IntegrationError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.message, self.status = message, status


def _http(method, url, headers=None, body=None, timeout=15):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"error": {"description": raw[:200].decode("utf-8", "replace")}}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise IntegrationError(f"Could not reach the provider: {e}")


# ------------------------------------------------------------------ Razorpay
class RazorpayGateway:
    """Collects the buyer's money into the platform's Razorpay account; RiceHub's ledger holds it as escrow and pays sellers
    by withdrawal. Holding third-party funds this way needs a licensed payment aggregator arrangement (check with Razorpay and
    your CA/lawyer; Razorpay Route is the usual product). Orders are created server-side, the amount is never taken from the browser,
    and a payment is accepted only after its signature, amount, buyer and order ids all match."""
    name = "razorpay"

    def __init__(self, key_id, secret, webhook_secret=""):
        self.key_id, self.secret, self.webhook_secret = key_id, secret, webhook_secret
        self.base = os.environ.get("RAZORPAY_API_BASE", "https://api.razorpay.com/v1").rstrip("/")

    def _call(self, method, path, body=None):
        auth = base64.b64encode(f"{self.key_id}:{self.secret}".encode()).decode()
        status, data = _http(method, self.base + path, {"Authorization": "Basic " + auth}, body)
        if status >= 400:
            raise IntegrationError((data.get("error") or {}).get("description") or "Payment provider error", 502)
        return data

    @staticmethod
    def paise(amount):
        return int(round(float(amount) * 100))

    def create_order(self, amount, receipt, notes):
        return self._call("POST", "/orders", {"amount": self.paise(amount), "currency": "INR", "receipt": receipt[:40], "notes": notes, "payment_capture": 1})

    def fetch_order(self, order_id):
        return self._call("GET", "/orders/" + order_id)

    def fetch_payment(self, payment_id):
        return self._call("GET", "/payments/" + payment_id)

    def verify_signature(self, order_id, payment_id, signature):
        want = hmac.new(self.secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, str(signature or ""))

    def verify_webhook(self, raw_body, signature):
        if not self.webhook_secret:
            return False
        want = hmac.new(self.webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, str(signature or ""))

    def refund(self, provider_ref, amount):
        data = self._call("POST", f"/payments/{provider_ref}/refund", {"amount": self.paise(amount)})
        return data.get("id", "")


def make_gateway():
    """Returns a RazorpayGateway when configured, otherwise None (the caller falls back to the sandbox)."""
    if os.environ.get("RICEHUB_PAYMENTS", "sandbox") == "razorpay":
        kid, sec = os.environ.get("RAZORPAY_KEY_ID", ""), os.environ.get("RAZORPAY_KEY_SECRET", "")
        if not kid or not sec:
            raise SystemExit("RICEHUB_PAYMENTS=razorpay needs RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET")
        return RazorpayGateway(kid, sec, os.environ.get("RAZORPAY_WEBHOOK_SECRET", ""))
    return None


# ------------------------------------------------------------------ messages
def normalize_phone(raw):
    """Returns digits with country code (India by default), or None if it is not a plausible real mobile number."""
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 10:
        d = "91" + d
    elif len(d) == 11 and d.startswith("0"):
        d = "91" + d[1:]
    if not (11 <= len(d) <= 15):
        return None
    if d.startswith("91") and (len(d) != 12 or d[2] not in "6789" or len(set(d[2:])) < 3):   # Indian mobiles start 6-9; also rejects 0000000-style demo numbers
        return None
    return d


def send_via_provider(provider, channel, to_addr, body):
    """Returns True when the provider accepted the message. Raises IntegrationError on provider/network problems."""
    if provider == "webhook":
        url = os.environ.get("RICEHUB_MSG_URL", "")
        if not url:
            raise IntegrationError("RICEHUB_MSG_URL is not set")
        hdr = {"Authorization": "Bearer " + os.environ["RICEHUB_MSG_TOKEN"]} if os.environ.get("RICEHUB_MSG_TOKEN") else {}
        status, _ = _http("POST", url, hdr, {"channel": channel, "to": to_addr, "body": body})
        return status < 300
    to = normalize_phone(to_addr)
    if not to:
        raise IntegrationError("Not a valid mobile number", 422)
    if provider == "msg91":
        if channel != "sms":
            return False   # this provider only does SMS; WhatsApp rows are left for a WhatsApp provider
        key, tpl = os.environ.get("MSG91_AUTHKEY", ""), os.environ.get("MSG91_TEMPLATE_ID", "")
        if not key or not tpl:
            raise IntegrationError("MSG91_AUTHKEY and MSG91_TEMPLATE_ID are required")
        base = os.environ.get("MSG91_API_BASE", "https://control.msg91.com/api/v5").rstrip("/")
        status, data = _http("POST", base + "/flow/", {"authkey": key}, {"template_id": tpl, "short_url": "0", "recipients": [{"mobiles": to, "VAR1": body[:160]}]})
        return status < 300 and data.get("type", "success") != "error"
    if provider == "whatsapp":
        if channel != "whatsapp":
            return False
        tok, pid, tpl = os.environ.get("WHATSAPP_TOKEN", ""), os.environ.get("WHATSAPP_PHONE_ID", ""), os.environ.get("WHATSAPP_TEMPLATE", "")
        if not (tok and pid and tpl):
            raise IntegrationError("WHATSAPP_TOKEN, WHATSAPP_PHONE_ID and WHATSAPP_TEMPLATE are required")
        base = os.environ.get("WHATSAPP_API_BASE", "https://graph.facebook.com/v19.0").rstrip("/")
        payload = {"messaging_product": "whatsapp", "to": to, "type": "template", "template": {"name": tpl, "language": {"code": os.environ.get("WHATSAPP_LANG", "en")},
                   "components": [{"type": "body", "parameters": [{"type": "text", "text": body[:500].replace("\n", " ")}]}]}}
        status, data = _http("POST", f"{base}/{pid}/messages", {"Authorization": "Bearer " + tok}, payload)
        return status < 300 and bool(data.get("messages"))
    raise IntegrationError(f"Unknown message provider '{provider}'")

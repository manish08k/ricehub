#!/usr/bin/env python3
"""RiceHub server: HTTP + JSON API + static files. Standard library only (Python 3.9+).

  python3 server.py --seed     first run: creates ricehub.db with demo data
  python3 server.py            later runs
"""
import argparse
import gzip
import hashlib
import json
import mimetypes
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import core
import orders_core
import seo
from buildid import build_id
import webpush
from core import ApiError, Ctx, Raw, ROUTES, now
import m_market, m_orders, m_trust, m_trade, m_growth, m_admin, m_otp, m_push, m_site  # noqa: F401  (importing registers the routes)

STATIC = (core.BASE / "static").resolve()
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")
UPLOAD_PATHS = ("/image", "/lab", "/api/kyc", "/dispute")
def versioned(page):
    b = build_id()
    page = re.sub(r'(src|href)="(/[A-Za-z0-9_\-]+\.(?:js|css))"', lambda m: f'{m.group(1)}="{m.group(2)}?v={b}"', page)
    return page.replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n  <meta name="build" content="{b}">', 1)


COMPRESSIBLE = re.compile(r"(text/|application/(json|javascript|manifest\+json|xml)|image/svg)")
TRUST_PROXY = os.environ.get("RICEHUB_TRUST_PROXY") == "1"   # set behind nginx/Caddy so rate limits see the real client IP


class Handler(BaseHTTPRequestHandler):
    server_version = "RiceHub/3.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    # ---- responses
    def _send(self, status, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":")).encode()
        extra = dict(extra or {})
        etag = None
        if status == 200 and "Cache-Control" in extra and self.command in ("GET", "HEAD"):     # files and photos: let browsers re-use them cheaply
            etag = '"' + hashlib.md5(data).hexdigest() + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", extra["Cache-Control"])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        if len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "") and COMPRESSIBLE.match(ctype):
            data = gzip.compress(data, 6, mtime=0)
            extra["Content-Encoding"] = "gzip"
        extra["Vary"] = "Accept-Encoding"
        if etag:
            extra["ETag"] = etag
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _client_ip(self):
        if TRUST_PROXY and self.headers.get("X-Forwarded-For"):
            return self.headers["X-Forwarded-For"].split(",")[0].strip()
        return self.client_address[0]

    # ---- API
    def _api(self, method, url):
        path = url.path.rstrip("/") or "/"
        body, raw = {}, b""
        if method in ("POST", "PUT"):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "Bad request"})
            limit = (2_400_000 if path.endswith("/dispute") else 800_000) if path.endswith(UPLOAD_PATHS) else 100_000
            if n < 0 or n > limit:
                self.close_connection = True
                return self._send(413, {"error": "That upload is too large"})
            try:
                raw = self.rfile.read(n)
                body = json.loads(raw or b"{}")
                assert isinstance(body, dict)
            except Exception:
                return self._send(400, {"error": "Invalid request body"})
        conn = core.db()
        try:
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else None
            user = None
            if token:
                user = conn.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>? AND u.suspended=0",
                                    (token, now())).fetchone()
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            path_exists = False
            for m, rx, fn in ROUTES:
                match = rx.fullmatch(path)
                if match:
                    path_exists = True
                    if m == method:
                        out = fn(Ctx(conn, user, body, q, match, token, self._client_ip(), raw, self.headers))
                        if isinstance(out, Raw):
                            return self._send(200, out.body, out.ctype, out.headers)
                        return self._send(200, out)
            return self._send(405 if path_exists else 404, {"error": "Method not allowed" if path_exists else "Not found"})
        except ApiError as e:
            self._send(e.status, {"error": e.message})
        except Exception as e:   # never leak internals to the client
            sys.stderr.write(f"ERROR {type(e).__name__}: {e}\n")
            self._send(500, {"error": "Something went wrong. Please try again."})
        finally:
            conn.close()

    # ---- static files
    def _static(self, path, query=""):
        base = seo.base_url(self.headers)
        if path in ("/robots.txt", "/sitemap.xml") and self.command == "GET":
            seo.track(self.headers, query)
        if path == "/.well-known/assetlinks.json":      # proves the Android app and this site belong together (hides the browser bar in the app)
            prints = [x.strip() for x in os.environ.get("RICEHUB_ANDROID_SHA256", "").split(",") if re.fullmatch(r"([0-9A-Fa-f]{2}:){31}[0-9A-Fa-f]{2}", x.strip())]
            if not prints:
                return self._send(404, {"error": "Not set up"})
            return self._send(200, [{"relation": ["delegate_permission/common.handle_all_urls"], "target": {"namespace": "android_app",
                              "package_name": os.environ.get("RICEHUB_ANDROID_PACKAGE", "in.ricehub.app"), "sha256_cert_fingerprints": prints}}], "application/json",
                              {"Cache-Control": "public, max-age=3600"})
        if path == "/robots.txt":
            return self._send(200, seo.robots(base).encode(), "text/plain; charset=utf-8", {"Cache-Control": "public, max-age=3600"})
        if path == "/sitemap.xml":
            c = core.db()
            try:
                return self._send(200, seo.sitemap(c, base).encode(), "application/xml; charset=utf-8", {"Cache-Control": "public, max-age=3600"})
            finally:
                c.close()
        page = seo.render(path, base, (STATIC / "index.html").read_text(encoding="utf-8")) if not Path(path).suffix else None
        if page:
            if self.command == "GET":
                seo.track(self.headers, query)
            return self._send(page[0], versioned(page[1]).encode(), "text/html; charset=utf-8", {"Cache-Control": "public, max-age=60, s-maxage=300, stale-while-revalidate=600" if page[0] == 200 else "no-cache"})
        if re.match(r"/(p|s|rice|rice-in|guides)/", path) and not Path(path).suffix:     # a product, shop or variety that does not exist: say so (search engines drop it)
            return self._send(404, versioned((STATIC / "index.html").read_text(encoding="utf-8")).replace("<title>", '<meta name="robots" content="noindex"><title>', 1).encode(), "text/html; charset=utf-8", {"Cache-Control": "no-cache"})
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        f = (STATIC / rel).resolve()
        if STATIC not in f.parents or not f.is_file():
            if "." in Path(rel).name:                     # a missing asset is a real 404
                return self._send(404, b"Not found", "text/plain")
            f = STATIC / "index.html"                     # single-page-app fallback
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        data = versioned(f.read_text(encoding="utf-8")).encode() if f.name == "index.html" else f.read_bytes()
        immutable = "v=" in query and f.suffix in (".js", ".css")        # versioned file: safe to keep for a year
        self._send(200, data, ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("javascript") else ""),
                   {"Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-cache"})

    def _dispatch(self, method):
        url = urlparse(self.path)
        if url.path.startswith("/api/"):
            return self._api(method, url)
        if method in ("GET", "HEAD"):
            return self._static(url.path, url.query)
        self.close_connection = True      # an unread request body would corrupt a kept-alive connection
        self._send(405, {"error": "Method not allowed"})

    def do_GET(self): self._dispatch("GET")
    def do_HEAD(self): self._dispatch("HEAD")
    def do_POST(self): self._dispatch("POST")
    def do_PUT(self): self._dispatch("PUT")
    def do_DELETE(self): self._dispatch("DELETE")


def background_jobs():
    """Every minute: cancel unpaid orders, auto-confirm old shipments, run recurring orders, expire offers, send queued messages."""
    while True:
        time.sleep(60)
        try:
            c = core.db()
            try:
                orders_core.tick(c)
            finally:
                c.close()
        except Exception as e:
            sys.stderr.write(f"background job error: {e}\n")


def push_loop():
    """Every 3 seconds: send waiting phone/browser alerts, so a new order reaches the seller almost at once."""
    while True:
        time.sleep(3)
        try:
            c = core.db()
            try:
                if c.execute("SELECT 1 FROM push_queue LIMIT 1").fetchone():
                    webpush.process_queue(c)
            finally:
                c.close()
        except Exception as e:
            sys.stderr.write(f"push job error: {e}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", action="store_true", help="load demo data (only if the database is empty)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    args = ap.parse_args()
    core.init_db()
    if args.seed:
        import seed
        seed.run()
    threading.Thread(target=background_jobs, daemon=True).start()
    threading.Thread(target=push_loop, daemon=True).start()
    import orders_core
    print(f"RiceHub running at http://{args.host}:{args.port}   (payments: {orders_core.GATEWAY.name.upper()}, messages: {os.environ.get('RICEHUB_MSG_PROVIDER', 'log')})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

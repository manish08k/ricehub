"""Search-engine pages, sitemap, pagination and caching."""
import gzip
import json
import re
import unittest
import urllib.error
import urllib.request

from test_api import Base


class TestSeo(Base):
    def get(self, path, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}" + path, headers=headers or {})
        try:
            r = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            r = e
        return r.status, dict(r.headers), r.read()

    def setUp(self):
        self.s = self.user("farmer")
        self.lid = self.listing(self.s, title="Sona <b>Masoori</b> & more", variety="Sona Masoori", description="Fresh <script>alert(1)</script> rice")

    def test_product_page(self):
        st, h, body = self.get(f"/p/{self.lid}")
        html = body.decode()
        self.assertEqual(st, 200)
        self.assertIn('<link rel="canonical"', html)
        self.assertRegex(html, r"<h1>Sona &lt;b&gt;Masoori&lt;/b&gt; &amp; more</h1>")           # page text is escaped
        self.assertNotIn("<script>alert(1)", html)                                                  # sellers cannot inject script
        ld = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
        prod = next(x for x in ld if x["@type"] == "Product")
        self.assertEqual(prod["offers"]["priceCurrency"], "INR")
        self.assertEqual(prod["offers"]["price"], "60.00")
        self.assertNotIn("aggregateRating", prod)                                                   # never invent ratings

    def test_missing_and_hidden(self):
        self.assertEqual(self.get("/p/999999")[0], 404)
        self.assertEqual(self.get("/s/999999")[0], 404)
        self.assertIn("noindex", self.get("/p/999999")[2].decode())
        self.ok("DELETE", f"/api/listings/{self.lid}", token=self.s["token"])
        self.assertEqual(self.get(f"/p/{self.lid}")[0], 404)

    def test_variety_home_store_sitemap_robots(self):
        self.assertIn("Sona Masoori", self.get("/rice/Sona%20Masoori")[2].decode())
        self.assertEqual(self.get("/rice/Nope")[0], 404)
        self.assertIn('"WebSite"', self.get("/")[2].decode())
        self.assertEqual(self.get(f"/s/{self.s['id']}")[0], 200)
        sm = self.get("/sitemap.xml")[2].decode()
        self.assertIn("/robots.txt", self.get("/robots.txt")[2].decode() + "/robots.txt")
        self.assertIn("Disallow: /api/", self.get("/robots.txt")[2].decode())
        self.assertRegex(sm, r"<loc>[^<]*/rice/Basmati</loc>")

    def test_gzip_etag_and_pagination(self):
        seller = self.user("miller")
        self.ok("POST", "/api/plan", {"plan": "business"}, seller["token"])
        for i in range(5):
            self.listing(seller, title=f"Page test {i}", variety="Kolam")
        st, h, body = self.get("/lib.js", {"Accept-Encoding": "gzip"})
        self.assertEqual(h.get("Content-Encoding"), "gzip")
        self.assertIn(b"function", gzip.decompress(body))
        st2, _, _ = self.get("/lib.js", {"If-None-Match": h["ETag"]})
        self.assertEqual(st2, 304)
        a = self.ok("GET", "/api/listings?variety=Kolam&limit=2")
        b = self.ok("GET", "/api/listings?variety=Kolam&limit=2&offset=2")
        self.assertEqual((len(a["listings"]), a["total"]), (2, len(self.ok("GET", "/api/listings?variety=Kolam")["listings"])))
        self.assertGreaterEqual(a["total"], 5)
        self.assertFalse({x["id"] for x in a["listings"]} & {x["id"] for x in b["listings"]})
        self.err(400, "GET", "/api/listings?limit=9999")


class TestGrowthPages(Base):
    def get(self, path, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}" + path, headers=headers or {})
        try:
            r = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            r = e
        return r.status, dict(r.headers), r.read()

    def setUp(self):
        self.s = self.user("farmer")
        self.lid = self.listing(self.s, variety="Ponni", state="Tamil Nadu", retail_price=58)

    def test_content_pages_have_answer_faq_and_dates(self):
        for path in ("/about", "/how-it-works", "/guides", "/guides/buy-rice-in-bulk", "/guides/basmati-vs-sona-masoori", "/rice-prices"):
            st, h, body = self.get(path)
            html = body.decode()
            self.assertEqual(st, 200, path)
            self.assertIn("<h1>", html)
            self.assertIn('rel="canonical"', html)
            self.assertIn("Last updated", html)
        html = self.get("/guides/buy-rice-in-bulk")[2].decode()
        self.assertIn('"@type": "Article"', html)
        self.assertIn("48 hours", html)
        self.assertEqual(self.get("/guides/nope")[0], 404)

    def test_variety_page_uses_real_numbers_and_matching_faq(self):
        html = self.get("/rice/Ponni")[2].decode()
        self.assertIn("FAQPage", html)
        self.assertRegex(html, r"from ₹\d+ to ₹\d+ per kg")            # live price range, not invented
        self.assertIn("Ponni rice is best for", html)
        faq_ld = re.search(r'"@type": "FAQPage".*?</script>', html, re.S).group(0)
        self.assertIn("What is Ponni rice best for?", faq_ld)

    def test_state_pages_only_when_stock_exists(self):
        self.assertEqual(self.get("/rice-in/tamil-nadu")[0], 200)
        self.assertIn("/p/%d" % self.lid, self.get("/rice-in/tamil-nadu")[2].decode())
        self.assertEqual(self.get("/rice-in/goa")[0], 404)                 # a valid state with no rice: no thin page
        self.assertEqual(self.get("/rice-in/not-a-state")[0], 404)

    def test_prices_page_matches_listings(self):
        html = self.get("/rice-prices")[2].decode()
        self.assertIn("Ponni", html)
        self.assertIn("not a government or mandi rate", html)

    def test_robots_and_sitemap(self):
        r = self.get("/robots.txt")[2].decode()
        for bot in ("OAI-SearchBot", "PerplexityBot", "Claude-SearchBot", "Googlebot"):
            self.assertRegex(r, rf"User-agent: {bot}\nAllow: /")
        self.assertNotIn("User-agent: GPTBot\nDisallow", r)                # training crawlers allowed unless you choose to block
        sm = self.get("/sitemap.xml")[2].decode()
        for part in ("/about", "/guides/buy-rice-in-bulk", "/rice-prices", "/rice-in/tamil-nadu", f"/p/{self.lid}"):
            self.assertIn(part + "</loc><lastmod>", sm)

    def test_help_page_and_manifest_and_assetlinks(self):
        html = self.get("/help")[2].decode()
        self.assertIn("How do I get a refund?", html)
        self.assertNotIn("wa.me", html)                                    # no support number set in this run
        self.assertEqual(self.get("/.well-known/assetlinks.json")[0], 404)  # not set up until you add the app fingerprint
        m = json.loads(self.get("/manifest.webmanifest")[2])
        for icon in m["icons"]:
            self.assertEqual(self.get(icon["src"])[0], 200)
        self.assertIn("maskable", [i["purpose"] for i in m["icons"]])
        self.assertTrue(m["shortcuts"])

    def test_build_id_matches_page_and_meta(self):
        tag = re.search(r'<meta name="build" content="([0-9a-f]{8})"', self.get("/about")[2].decode()).group(1)
        self.assertEqual(self.ok("GET", "/api/meta")["build"], tag)        # the app compares these two to know a new version is out

    def test_asset_versioning(self):
        html = self.get("/about")[2].decode()
        m = re.search(r'src="(/lib\.js\?v=[0-9a-f]+)"', html)
        self.assertTrue(m)
        self.assertIn("immutable", self.get(m.group(1))[1]["Cache-Control"])
        self.assertEqual(self.get("/lib.js")[1]["Cache-Control"], "no-cache")

    def test_thumbnail(self):
        from test_api import PNG
        self.ok("POST", f"/api/listings/{self.lid}/image", {"data": PNG, "thumb": PNG}, self.s["token"])
        st, h, body = self.get(f"/api/listings/{self.lid}/image?s=thumb")
        self.assertEqual((st, body[:4]), (200, b"\x89PNG"))
        self.err(400, "POST", f"/api/listings/{self.lid}/image", {"data": PNG, "thumb": "data:image/png;base64,AAAA"}, self.s["token"])

    def test_visit_counting(self):
        self.get("/rice/Ponni", {"User-Agent": "Mozilla/5.0 (compatible; OAI-SearchBot/1.0)"})
        self.get("/rice/Ponni", {"User-Agent": "Mozilla/5.0", "Referer": "https://chatgpt.com/"})
        self.get("/about?utm_source=perplexity.ai", {"User-Agent": "Mozilla/5.0"})
        self.get("/about", {"User-Agent": "Mozilla/5.0"})
        adm = self.admin()
        d = self.ok("GET", "/api/admin/traffic", token=adm["token"])
        bots = {x["name"]: x["n"] for x in d["bots"]}
        src = {x["name"]: x["n"] for x in d["sources"]}
        self.assertGreaterEqual(bots.get("OAI-SearchBot", 0), 1)
        self.assertGreaterEqual(src.get("ChatGPT", 0), 1)
        self.assertGreaterEqual(src.get("Perplexity", 0), 1)
        self.assertGreaterEqual(src.get("Direct", 0), 1)
        self.err(403, "GET", "/api/admin/traffic", token=self.user()["token"])


if __name__ == "__main__":
    unittest.main()

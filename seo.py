"""Search-engine pages. Google and WhatsApp/Facebook link previews do not run the app's JavaScript reliably, so the
server sends real HTML for the public pages: product, seller shop, rice variety, home. Each has a title, description,
canonical link, social-preview tags and structured data (JSON-LD). The app then takes over in the browser.

Set RICEHUB_BASE_URL=https://your-domain so canonical links and the sitemap use your real address."""
import html
import json
import os
import re
from urllib.parse import quote

import core
import content
import time

SITE = "RiceHub"
HOST_OK = re.compile(r"[A-Za-z0-9.\-]+(:\d{1,5})?")


def base_url(headers):
    env = os.environ.get("RICEHUB_BASE_URL", "").rstrip("/")
    if env:
        return env
    host = (headers.get("Host") or "localhost").strip()
    return ("https://" if headers.get("X-Forwarded-Proto") == "https" else "http://") + (host if HOST_OK.fullmatch(host) else "localhost")


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def ld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026") + "</script>"


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def today():
    return time.strftime("%Y-%m-%d", time.gmtime())


def nice_date(iso):
    return time.strftime("%d %B %Y", time.strptime(iso, "%Y-%m-%d"))


def inr(n):
    return "₹" + (f"{n:g}")


def head(base, path, title, desc, image=None, extra="", noindex=False):
    url = base + path
    tags = [f"<title>{esc(title)}</title>", f'<meta name="description" content="{esc(desc[:300])}">', f'<link rel="canonical" href="{esc(url)}">',
            f'<meta property="og:site_name" content="{SITE}">', '<meta property="og:type" content="website">',
            f'<meta property="og:title" content="{esc(title)}">', f'<meta property="og:description" content="{esc(desc[:300])}">',
            f'<meta property="og:url" content="{esc(url)}">', f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">']
    if image:
        tags.append(f'<meta property="og:image" content="{esc(image)}">')
    if noindex:
        tags.append('<meta name="robots" content="noindex">')
    return "\n  ".join(tags) + extra


SELECT = """SELECT l.*, u.name AS seller_name, u.city AS seller_city, u.state AS seller_state, u.role AS seller_role,
  EXISTS(SELECT 1 FROM listing_images i WHERE i.listing_id=l.id) AS has_image,
  (SELECT ROUND(AVG(rating),1) FROM reviews r WHERE r.listing_id=l.id) AS avg_rating, (SELECT COUNT(*) FROM reviews r WHERE r.listing_id=l.id) AS n_reviews
  FROM listings l JOIN users u ON u.id=l.seller_id WHERE l.active=1 AND l.hidden=0 AND u.suspended=0"""


def product_list(rows):
    if not rows:
        return ""
    return "<ul>" + "".join(f'<li><a href="/p/{r["id"]}">{esc(r["title"])}</a> · {esc(r["variety"])} · {inr(r["retail_price"])}/kg · {esc(r["city"] or r["seller_city"] or "")}</li>'
                            for r in rows) + "</ul>"



def faq(items):
    """Visible Q&A plus matching FAQPage markup. The markup only repeats what is on the page."""
    html_ = "<h2>Frequently asked questions</h2>" + "".join(f"<h3>{esc(q)}</h3><p>{esc(a)}</p>" for q, a in items)
    data = ld({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in items]})
    return html_, "\n  " + data


def article_ld(base, path, headline, desc, modified):
    return "\n  " + ld({"@context": "https://schema.org", "@type": "Article", "headline": headline, "description": desc, "mainEntityOfPage": base + path,
                        "datePublished": "2026-12-05", "dateModified": modified,
                        "author": {"@type": "Organization", "name": SITE, "url": base + "/about"},
                        "publisher": {"@type": "Organization", "name": SITE, "url": base + "/", "logo": {"@type": "ImageObject", "url": base + "/icon-512.png"}}})


def crumbs_ld(base, trail):
    return "\n  " + ld({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": base + p} for i, (n, p) in enumerate(trail)]})


def updated_line(iso):
    return f'<p class="small">Last updated: <time datetime="{iso}">{nice_date(iso)}</time></p>'


def price_stats(rows):
    ps = sorted(r["retail_price"] for r in rows)
    return (ps[0], ps[len(ps) // 2], ps[-1]) if ps else None


def page_about(c, base):
    n_sellers = c.execute("SELECT COUNT(DISTINCT l.seller_id) FROM listings l JOIN users u ON u.id=l.seller_id WHERE l.active=1 AND l.hidden=0 AND u.suspended=0").fetchone()[0]
    desc = "RiceHub is an online marketplace where farmers, FPOs and rice mills sell rice directly to buyers, in bulk or retail, with no middlemen."
    org = ld({"@context": "https://schema.org", "@type": "Organization", "name": SITE, "url": base + "/", "logo": base + "/icon-512.png", "description": desc,
              "areaServed": {"@type": "Country", "name": "India"}, **({"sameAs": [x for x in os.environ.get("RICEHUB_SAME_AS", "").split(",") if x.startswith("http")]} if os.environ.get("RICEHUB_SAME_AS") else {})})
    body = (f"<h1>About {SITE}</h1><p>{esc(desc)}</p>" + (f"<p>{n_sellers} sellers currently list rice on RiceHub.</p>" if n_sellers else "") +
            "<h2>What we do</h2><p>We connect people who grow and mill rice with people who buy it. Sellers set their own prices. Buyers pay through a method that holds the money until the rice arrives. "
            '<a href="/how-it-works">See how it works</a>.</p><h2>Our editorial standards</h2><p>Guides on this site are written by the RiceHub team from general rice knowledge and how this marketplace works. '
            "Price pages use live RiceHub listings and show the date they were produced. If you find a mistake, tell us and we will correct it.</p>" +
            '<h2>Explore</h2><ul><li><a href="/rice-prices">Rice prices by variety</a></li><li><a href="/guides">Buying and selling guides</a></li><li><a href="/">Browse rice</a></li></ul>' + updated_line(content.CONTENT_UPDATED))
    return 200, head(base, "/about", f"About {SITE}", desc, extra="\n  " + org + crumbs_ld(base, [("Home", "/"), ("About", "/about")])), body


def page_how(c, base):
    desc = "How RiceHub works: search, pay safely, get a delivery code, and get a full refund if the seller does not respond."
    f_html, f_ld = faq(content.HOW_IT_WORKS)
    body = f"<h1>How RiceHub works</h1><p>{esc(content.HOW_IT_WORKS[0][1])}</p>" + f_html + '<p><a href="/guides/buy-rice-in-bulk">Read the bulk-buying guide</a> · <a href="/guides/how-to-sell-rice-online">Read the selling guide</a></p>' + updated_line(content.CONTENT_UPDATED)
    return 200, head(base, "/how-it-works", f"How {SITE} works: buy and sell rice direct", desc, extra=f_ld + crumbs_ld(base, [("Home", "/"), ("How it works", "/how-it-works")])), body


def page_help(c, base):
    num = "".join(ch for ch in os.environ.get("RICEHUB_SUPPORT_WHATSAPP", "") if ch.isdigit())[:15]
    desc = "Get help with a RiceHub order: report a problem with photos, or chat with support on WhatsApp."
    items = [("Where is my order?", "Open My orders. You can see the status, the expected arrival date, the carrier and the tracking number."),
             ("How do I get a refund?", "Open the order, choose Report a problem and add photos. The payment is frozen while it is reviewed. If the seller does not answer within 48 hours you are refunded in full."),
             ("What is the delivery code?", "It is a 4-digit code shown to the buyer when the order ships. Give it to the delivery person only after you receive the rice."),
             ("How do sellers get paid?", "After the buyer confirms delivery or the seller enters the delivery code, the money moves to the seller's wallet and can be withdrawn to a bank account.")]
    f_html, f_ld = faq(items)
    body = ("<h1>Help</h1><p>" + esc(desc) + "</p>" + (f'<p><a class="btn" href="https://wa.me/{num}" rel="noopener">Chat with support on WhatsApp</a></p>' if num else "") + f_html + updated_line(content.CONTENT_UPDATED))
    return 200, head(base, "/help", f"Help · {SITE}", desc, extra=f_ld + crumbs_ld(base, [("Home", "/"), ("Help", "/help")])), body


def page_guides(c, base):
    desc = "Plain guides to buying rice in bulk, wholesale vs retail rice, basmati vs Sona Masoori, and selling rice online."
    body = "<h1>Rice buying and selling guides</h1><ul>" + "".join(f'<li><a href="/guides/{k}">{esc(v[0])}</a>: {esc(v[1])}</li>' for k, v in content.GUIDES.items()) + "</ul>" + updated_line(content.CONTENT_UPDATED)
    return 200, head(base, "/guides", f"Rice guides · {SITE}", desc, extra=crumbs_ld(base, [("Home", "/"), ("Guides", "/guides")])), body


def page_guide(c, base, key):
    g = content.GUIDES.get(key)
    if not g:
        return None
    title, desc, sections, related = g
    parts = [f"<h1>{esc(title)}</h1><p><b>{esc(desc)}</b></p>"]
    for q, a in sections:
        parts.append(f"<h2>{esc(q)}</h2>" + ("<ul>" + "".join(f"<li>{esc(x)}</li>" for x in a) + "</ul>" if isinstance(a, list) else f"<p>{esc(a)}</p>"))
    parts.append("<h2>Find rice on RiceHub</h2><ul>" + "".join(f'<li><a href="/rice/{quote(v)}">Buy {esc(v)} rice</a></li>' for v in related) + '<li><a href="/rice-prices">Rice prices by variety</a></li></ul>')
    parts.append(updated_line(content.CONTENT_UPDATED))
    path = f"/guides/{key}"
    return 200, head(base, path, f"{title} · {SITE}", desc, extra=article_ld(base, path, title, desc, content.CONTENT_UPDATED) +
                     crumbs_ld(base, [("Home", "/"), ("Guides", "/guides"), (title, path)])), "".join(parts)


def page_prices(c, base):
    rows = c.execute(SELECT + " AND l.stock_kg>0").fetchall()
    by = {}
    for r in rows:
        by.setdefault(r["variety"], []).append(r)
    iso = today()
    desc = "Current rice prices in India per kg by variety, taken from live RiceHub listings: lowest, typical and highest retail price."
    tr = "".join(f'<tr><td><a href="/rice/{quote(v)}">{esc(v)}</a></td><td>{len(rs)}</td><td>{inr(price_stats(rs)[0])}</td><td>{inr(price_stats(rs)[1])}</td><td>{inr(price_stats(rs)[2])}</td></tr>'
                 for v, rs in sorted(by.items()))
    body = (f"<h1>Rice prices today by variety</h1><p>These are retail prices per kg from listings on RiceHub with stock available. They show what sellers on this marketplace are asking, not a government or mandi rate.</p>" +
            (f'<table><thead><tr><th>Variety</th><th>Listings</th><th>Lowest ₹/kg</th><th>Typical ₹/kg</th><th>Highest ₹/kg</th></tr></thead><tbody>{tr}</tbody></table>' if tr else "<p>No listings with stock right now.</p>") +
            updated_line(iso))
    return 200, head(base, "/rice-prices", f"Rice prices today by variety · {SITE}", desc, extra=crumbs_ld(base, [("Home", "/"), ("Rice prices", "/rice-prices")]), noindex=not tr), body


def page_state(c, base, st_slug):
    import geo
    state = next((s_ for s_ in geo.STATES if slug(s_) == st_slug), None)
    if not state:
        return None
    rows = c.execute(SELECT + " AND l.stock_kg>0 AND (l.state=? OR (l.state='' AND u.state=?)) ORDER BY l.created_at DESC LIMIT 60", (state, state)).fetchall()
    if not rows:
        return None                                  # no thin pages: a state page exists only while it has rice to show
    path = f"/rice-in/{slug(state)}"
    varieties = sorted({r["variety"] for r in rows})
    desc = f"Buy rice online from sellers in {state}: {', '.join(varieties[:4])}{' and more' if len(varieties) > 4 else ''}. {len(rows)} listing{"s" if len(rows) != 1 else ""}, from {inr(price_stats(rows)[0])} per kg."
    body = (f"<h1>Buy rice in {esc(state)}</h1><p>{esc(desc)}</p><h2>Varieties available</h2><ul>" + "".join(f'<li><a href="/rice/{quote(v)}">{esc(v)}</a></li>' for v in varieties) + "</ul><h2>Listings</h2>" +
            product_list(rows) + updated_line(today()))
    return 200, head(base, path, f"Buy rice online in {state} · {SITE}", desc, extra=crumbs_ld(base, [("Home", "/"), (state, path)])), body


def page_home(c, base):
    rows = c.execute(SELECT + " AND l.stock_kg>0 ORDER BY l.created_at DESC LIMIT 12").fetchall()
    desc = "Buy rice direct from farmers, FPOs and rice mills. Wholesale and retail, no middlemen. Safe payment held until delivery."
    items = [{"@type": "ListItem", "position": i + 1, "url": f"{base}/p/{r['id']}", "name": r["title"]} for i, r in enumerate(rows)]
    extra = "\n  " + ld({"@context": "https://schema.org", "@type": "WebSite", "name": SITE, "url": base + "/",
                         "potentialAction": {"@type": "SearchAction", "target": base + "/#/search?q={q}", "query-input": "required name=q"}})
    extra += "\n  " + ld({"@context": "https://schema.org", "@type": "Organization", "name": SITE, "url": base + "/", "logo": base + "/icon-512.png"})
    if items:
        extra += "\n  " + ld({"@context": "https://schema.org", "@type": "ItemList", "itemListElement": items})
    from m_site import home_content
    hc = home_content(c)
    body = (f"<h1>{esc(hc['hero_title'] or 'Buy rice direct from farmers and mills')}</h1><p>{esc(hc['hero_sub'] or desc)}</p><h2>Rice varieties</h2><ul>" +
            "".join(f'<li><a href="/rice/{quote(v)}">{esc(v)}</a></li>' for v in core.VARIETIES) + "</ul><h2>New this week</h2>" + product_list(rows) +
            '<h2>Learn more</h2><ul><li><a href="/how-it-works">How RiceHub works</a></li><li><a href="/rice-prices">Rice prices by variety</a></li><li><a href="/guides">Buying and selling guides</a></li><li><a href="/about">About RiceHub</a></li></ul>')
    return 200, head(base, "/", f"{SITE} – Buy rice direct from farmers and mills", desc, base + "/icon-512.png", extra), body


def page_variety(c, base, variety):
    if variety not in core.VARIETIES:
        return None
    rows = c.execute(SELECT + " AND l.variety=? AND l.stock_kg>0 ORDER BY l.created_at DESC LIMIT 60", (variety,)).fetchall()
    path = "/rice/" + quote(variety)
    answer, best_for = content.VARIETY_INFO[variety]
    iso = today()
    st = price_stats(rows)
    qa = [(f"What is {variety} rice best for?", f"{variety} rice is best for {best_for}."),
          (f"What is {variety} rice?", answer)]
    if st:
        qa.insert(1, (f"How much does {variety} rice cost?", f"As of {nice_date(iso)}, {len(rows)} listing{"s" if len(rows) != 1 else ""} on RiceHub offer{"s" if len(rows) == 1 else ""} {variety} rice from {inr(st[0])} to {inr(st[2])} per kg, with a typical price of {inr(st[1])} per kg."))
        bulk = [r for r in rows if r["wholesale_price"]]
        if bulk:
            qa.append((f"Can I buy {variety} rice in bulk?", f"Yes. {len(bulk)} {"listing gives" if len(bulk) == 1 else "listings give"} a lower wholesale price per kg above a minimum quantity, starting from {min(r['wholesale_min_kg'] for r in bulk):g} kg."))
    f_html, f_ld = faq(qa)
    states = [r["state"] for r in c.execute("SELECT DISTINCT l.state FROM listings l JOIN users u ON u.id=l.seller_id WHERE l.variety=? AND l.active=1 AND l.hidden=0 AND l.stock_kg>0 AND u.suspended=0 AND l.state<>''", (variety,)).fetchall()]
    desc = f"Buy {variety} rice direct from farmers and mills. " + (f"{len(rows)} listing{"s" if len(rows) != 1 else ""} from {inr(st[0])} per kg. " if st else "") + answer.split(". ")[0] + "."
    body = (f"<h1>{esc(variety)} rice</h1><p><b>{esc(answer)}</b></p><h2>Buy {esc(variety)} rice online</h2>" + (product_list(rows) or "<p>No sellers have stock right now.</p>") + f_html +
            ("<h2>Sellers by state</h2><ul>" + "".join(f'<li><a href="/rice-in/{slug(x)}">{esc(x)}</a></li>' for x in sorted(states)) + "</ul>" if states else "") +
            '<p><a href="/guides/buy-rice-in-bulk">How to buy rice in bulk</a> · <a href="/rice-prices">Rice prices by variety</a></p>' + updated_line(iso))
    return 200, head(base, path, f"Buy {variety} rice online · {SITE}", desc, extra=f_ld + crumbs_ld(base, [("Home", "/"), (variety, path)]), noindex=not rows), body


def page_product(c, base, lid):
    r = c.execute(SELECT + " AND l.id=?", (lid,)).fetchone()
    if not r:
        return 404, head(base, f"/p/{lid}", f"Product not found · {SITE}", "This product is no longer available.", noindex=True), \
            '<h1>This product is no longer available</h1><p><a href="/">See all rice</a></p>'
    img = f"{base}/api/listings/{r['id']}/image" if r["has_image"] else base + "/icon-512.png"
    where = ", ".join(x for x in (r["city"], r["state"]) if x)
    desc = (r["description"] or f"{r['variety']} rice from {r['seller_name']}")[:160].strip()
    desc = f"{r['title']}: {inr(r['retail_price'])}/kg" + (f", {inr(r['wholesale_price'])}/kg from {r['wholesale_min_kg']:g} kg" if r["wholesale_price"] else "") + f". Sold by {r['seller_name']}" + (f", {where}" if where else "") + ". " + desc
    prod = {"@context": "https://schema.org", "@type": "Product", "name": r["title"], "image": [img], "sku": f"RH-{r['id']}",
            "description": r["description"] or f"{r['variety']} rice", "category": "Rice",
            "offers": {"@type": "Offer", "url": f"{base}/p/{r['id']}", "priceCurrency": "INR", "price": f"{r['retail_price']:.2f}",
                       "availability": "https://schema.org/InStock" if r["stock_kg"] > 0 else "https://schema.org/OutOfStock",
                       "seller": {"@type": "Organization", "name": r["seller_name"]}}}
    if r["n_reviews"]:
        prod["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": r["avg_rating"], "reviewCount": r["n_reviews"]}
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": base + "/"},
        {"@type": "ListItem", "position": 2, "name": r["variety"], "item": f"{base}/rice/{quote(r['variety'])}"},
        {"@type": "ListItem", "position": 3, "name": r["title"], "item": f"{base}/p/{r['id']}"}]}
    specs = [("Variety", r["variety"]), ("Grade", r["grade"]), ("Harvest year", r["harvest_year"]), ("Moisture", f"{r['moisture_pct']}%" if r["moisture_pct"] else ""),
             ("Broken grain", f"{r['broken_pct']}%" if r["broken_pct"] else ""), ("Minimum order", f"{r['min_order_kg']:g} kg"), ("In stock", f"{r['stock_kg']:g} kg")]
    body = (f"<h1>{esc(r['title'])}</h1><p><b>{inr(r['retail_price'])}</b> per kg" + (f" · {inr(r['wholesale_price'])}/kg from {r['wholesale_min_kg']:g} kg" if r["wholesale_price"] else "") + "</p>" +
            f"<p>{esc(r['description'])}</p><ul>" + "".join(f"<li>{k}: {esc(v)}</li>" for k, v in specs if v) + "</ul>" +
            f'<p>Sold by <a href="/s/{r["seller_id"]}">{esc(r["seller_name"])}</a>' + (f", {esc(where)}" if where else "") + "</p>" +
            f'<p><a href="/rice/{quote(r["variety"])}">More {esc(r["variety"])} rice</a> · <a href="/guides/buy-rice-in-bulk">How to buy rice in bulk</a></p>' +
            updated_line(time.strftime("%Y-%m-%d", time.gmtime(r["created_at"]))).replace("Last updated", "Listed"))
    return 200, head(base, f"/p/{r['id']}", f"{r['title']} · {r['variety']} rice · {SITE}", desc, img, "\n  " + ld(prod) + "\n  " + ld(crumbs)), body


def page_store(c, base, sid):
    u = c.execute("SELECT id, name, role, city, state FROM users WHERE id=? AND suspended=0", (sid,)).fetchone()
    rows = c.execute(SELECT + " AND l.seller_id=? ORDER BY l.created_at DESC LIMIT 60", (sid,)).fetchall() if u else []
    if not u or not rows:
        return 404, head(base, f"/s/{sid}", f"Shop not found · {SITE}", "This shop is not available.", noindex=True), '<h1>Shop not found</h1><p><a href="/">See all rice</a></p>'
    where = ", ".join(x for x in (u["city"], u["state"]) if x)
    desc = f"{u['name']}{' in ' + where if where else ''} sells {len(rows)} rice products direct, with no middlemen."
    org = ld({"@context": "https://schema.org", "@type": "Organization", "name": u["name"], "url": f"{base}/s/{u['id']}",
              **({"address": {"@type": "PostalAddress", "addressLocality": u["city"], "addressRegion": u["state"], "addressCountry": "IN"}} if where else {})})
    return 200, head(base, f"/s/{u['id']}", f"{u['name']} · rice seller · {SITE}", desc, extra="\n  " + org), f"<h1>{esc(u['name'])}</h1><p>{esc(desc)}</p>" + product_list(rows)


SEARCH_BOTS = ["Googlebot", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "PerplexityBot", "Perplexity-User", "Claude-SearchBot", "Claude-User"]
TRAINING_BOTS = ["GPTBot", "ClaudeBot", "Google-Extended", "CCBot", "Applebot-Extended"]


def robots(base):
    """Search and answer-engine crawlers are always welcome. Crawlers that only collect training data are allowed unless
    you set RICEHUB_AI_TRAINING=block."""
    block = os.environ.get("RICEHUB_AI_TRAINING", "allow").lower() == "block"
    out = "User-agent: *\nDisallow: /api/\nAllow: /\n\n"
    out += "".join(f"User-agent: {b}\nAllow: /\nDisallow: /api/\n\n" for b in SEARCH_BOTS)
    if block:
        out += "".join(f"User-agent: {b}\nDisallow: /\n\n" for b in TRAINING_BOTS)
    return out + f"Sitemap: {base}/sitemap.xml\n"


def sitemap(c, base):
    def date(ts):
        return time.strftime("%Y-%m-%d", time.gmtime(ts))
    ok = "l.active=1 AND l.hidden=0 AND u.suspended=0"
    urls = [(base + "/", today())] + [(base + p, content.CONTENT_UPDATED) for p in ("/about", "/how-it-works", "/rice-prices", "/guides", "/help")]
    urls += [(f"{base}/guides/{k}", content.CONTENT_UPDATED) for k in content.GUIDES]
    urls += [(f"{base}/rice/{quote(v)}", today()) for v in core.VARIETIES]
    urls += [(f"{base}/rice-in/{slug(r['state'])}", today()) for r in c.execute(f"SELECT DISTINCT l.state FROM listings l JOIN users u ON u.id=l.seller_id WHERE {ok} AND l.stock_kg>0 AND l.state<>''").fetchall()]
    urls += [(f"{base}/p/{r['id']}", date(r["created_at"])) for r in c.execute(f"SELECT l.id, l.created_at FROM listings l JOIN users u ON u.id=l.seller_id WHERE {ok} ORDER BY l.id DESC LIMIT 5000").fetchall()]
    urls += [(f"{base}/s/{r['seller_id']}", today()) for r in c.execute(f"SELECT DISTINCT l.seller_id FROM listings l JOIN users u ON u.id=l.seller_id WHERE {ok} LIMIT 2000").fetchall()]
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"<url><loc>{esc(u)}</loc><lastmod>{d}</lastmod></url>\n" for u, d in urls) + "</urlset>\n"


ROUTES = [(re.compile(r"/"), lambda c, b, m: page_home(c, b)), (re.compile(r"/help"), lambda c, b, m: page_help(c, b)), (re.compile(r"/about"), lambda c, b, m: page_about(c, b)),
          (re.compile(r"/how-it-works"), lambda c, b, m: page_how(c, b)), (re.compile(r"/rice-prices"), lambda c, b, m: page_prices(c, b)),
          (re.compile(r"/guides"), lambda c, b, m: page_guides(c, b)), (re.compile(r"/guides/([a-z0-9\-]{1,60})"), lambda c, b, m: page_guide(c, b, m.group(1))),
          (re.compile(r"/rice-in/([a-z0-9\-]{1,40})"), lambda c, b, m: page_state(c, b, m.group(1))), (re.compile(r"/rice/([^/]{1,60})"), lambda c, b, m: page_variety(c, b, m.group(1))),
          (re.compile(r"/p/(\d{1,12})"), lambda c, b, m: page_product(c, b, int(m.group(1)))), (re.compile(r"/s/(\d{1,12})"), lambda c, b, m: page_store(c, b, int(m.group(1))))]


def render(path, base, template):
    """Return (status, html) for a public page, or None if the path is not one."""
    from urllib.parse import unquote
    path = unquote(path)
    for rx, fn in ROUTES:
        m = rx.fullmatch(path)
        if m:
            c = core.db()
            try:
                res = fn(c, base, m)
            finally:
                c.close()
            if res is None:
                return None
            status, head_html, body = res
            if status == 200:
                body += '<p><a class="btn" href="/#/search">Browse and buy rice</a></p>'
            out = re.sub(r"<title>.*?</title>\s*<meta name=\"description\"[^>]*>", lambda _: head_html, template, count=1, flags=re.S)
            out = re.sub(r'(<main id="app">).*?(</main>)', lambda mm: mm.group(1) + '<div class="card seo" id="seo">' + body + "</div>" + mm.group(2), out, count=1, flags=re.S)
            return status, out
    return None


# ---------------------------------------------------------------- who is visiting (privacy-friendly: only daily counts, no people)
BOT_RX = re.compile(r"(OAI-SearchBot|GPTBot|ChatGPT-User|PerplexityBot|Perplexity-User|Claude-SearchBot|Claude-User|ClaudeBot|Googlebot|Google-Extended|bingbot|Applebot|CCBot|Bytespider|YandexBot|DuckDuckBot|facebookexternalhit|WhatsApp|Twitterbot|LinkedInBot)", re.I)
SOURCES = [("chatgpt.com", "ChatGPT"), ("openai.com", "ChatGPT"), ("perplexity.ai", "Perplexity"), ("claude.ai", "Claude"), ("gemini.google.com", "Gemini"),
           ("copilot.microsoft.com", "Copilot"), ("bing.com", "Bing"), ("duckduckgo.com", "DuckDuckGo"), ("google.", "Google Search"), ("whatsapp", "WhatsApp"),
           ("wa.me", "WhatsApp"), ("facebook.", "Facebook"), ("instagram.", "Instagram")]


def classify(headers, query):
    """('bot', name) for crawlers, ('visit', source) for people. Many AI apps hide the referrer, so 'Direct' includes some AI visits."""
    ua = headers.get("User-Agent") or ""
    m = BOT_RX.search(ua)
    if m:
        return "bot", m.group(1)
    utm = re.search(r"utm_source=([^&]+)", query or "")
    ref = ((utm.group(1) if utm else "") + " " + (headers.get("Referer") or "")).lower()
    for key, name in SOURCES:
        if key in ref:
            return "visit", name
    return "visit", "Direct" if not ref.strip() else "Other website"


def track(headers, query):
    kind, name = classify(headers, query)
    try:
        c = core.db()
        try:
            c.execute("INSERT INTO visits(day,kind,name,n) VALUES(?,?,?,1) ON CONFLICT(day,kind,name) DO UPDATE SET n=n+1", (today(), kind, name[:40]))
        finally:
            c.close()
    except Exception:
        pass        # counting must never break a page

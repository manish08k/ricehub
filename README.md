# RiceHub

A direct rice marketplace in the style of Amazon/Flipkart. Farmers, farmer groups (FPOs) and rice mills open their own shop and sell to retailers, restaurants and households, from a 5 kg bag to a truckload, with no traders in between. Buyers use it free; sellers pay for optional plans.

## Run it

```
python3 server.py --seed --port 8000     # creates demo data (first run)
python3 server.py --port 8000            # later runs
python3 -m unittest discover -s tests    # end-to-end tests (incl. fake-provider integration and phone-login tests)
```
Open http://localhost:8000. Needs Python 3.10+ only. No packages, no build step.

Quick demo login: name `manish`, password `1234` (buyer + admin, demo database only). Other demo logins (password `demo1234`): `retailer@demo.com`, `restaurant@demo.com`, `household@demo.com` (buyers), `mill@demo.com`, `basmati@demo.com`, `farmer@demo.com` (sellers), `admin@demo.com` (admin).

## Simple mode (default)

By default the app shows only the basics: search, product, cart, checkout, my orders, chat, reviews; and for sellers: orders, products, my money, verification. Subscriptions, quote requests, price trends, offers in chat, samples, promotions, plans, analytics and referral rewards are built but hidden. Run with `RICEHUB_SIMPLE=0` to show everything.

## Login

Mobile number + SMS code (OTP), no password. The same screen signs up new people (name, farmer/buyer, city) and signs in returning ones. Email + password still works at `#/login?mode=email`. Codes are stored hashed, expire in 10 minutes, allow 5 wrong tries, one resend per 30 seconds, 5 per phone and 30 per IP per hour. A phone is tied to an account only after its owner proves it with a code. In a demo database the code is shown on screen; in production it is only sent by SMS, so set `RICEHUB_MSG_PROVIDER` first (with the default `log` provider codes only go to the server log and nobody can sign in by phone). Indian SMS OTP needs a DLT-approved OTP template.

## What is in it

- **Shop**: search, filters (variety, grade, verified, samples, rating, price, distance from your city), sorts, product pages with quality details (moisture, broken %, grain length, lab report), reviews, price trend vs mandi reference, delivery estimate, cart, checkout.
- **Trust**: escrow payments (seller is paid after you confirm delivery, or after 7 days), seller verification (KYC), reviews with seller replies, problem reports that freeze payment until an admin decides, GST tax invoices / bills of supply.
- **Wholesale**: requests for quote (sellers send quotes, you accept), chat with price offers, sample orders, repeat/subscription orders.
- **Seller hub**: orders with shipping details, products, analytics, reviews, wallet and withdrawals, verification, plans, promoted listings.
- **Growth**: referral rewards, notifications, installable app (PWA), voice search, Hindi / Kannada / Tamil / Telugu.
- **Admin**: overview, KYC queue, disputes, withdrawals, users, listings, mandi rates, message outbox.

## Owner controls (no code needed)

Log in as admin and open **Admin**. Three tabs let you change the shop without touching files:

- **Fees & timings**: sale fee per plan, plan prices, product limits, promotion price, referral bonuses, smallest withdrawal, all the order deadlines (unpaid cancel, accept, ship, auto-confirm, dispute reply) and the delivery estimate rates. Each field shows the standard value and a Reset link. Every change is logged (who, what, was/now). Changes apply at once to new orders; an order keeps the fee it was placed with.
- **Offers**: create codes (percent or flat, minimum order, maximum discount, start/end date, total uses, uses per person, show on homepage). Offers are paid for by RiceHub, never by the seller: the seller still receives the full order value, the buyer pays less, and the difference is booked as a cost in platform revenue (returned if the order is refunded). Offers work with online payment only and never take more than half of an order. A code that has been used can only be switched off, not deleted.
- **Homepage**: headline and line under it, an announcement bar shown above every page, up to three banners (title, text, link, colour), up to ten featured products, and whether live offers show. Links must start with `#/` (a RiceHub page) or `https://`. All text is escaped; nothing here can inject markup.

Settings are held in the server process. If you ever run more than one server process against the same database, restart them after changing a setting.

## Trust features (delivery, supply, refunds)
- **Delivery code**: when an order ships the buyer sees a 4-digit code. The seller enters it after handing over the rice, which completes the order and releases the money. Five wrong tries lock it; the buyer can still confirm.
- **Dates and tracking**: shipped orders show "arrives by" and a "running late" tag; every update shows in the order history.
- **Supply stays fresh**: unaccepted paid orders cancel and refund after 48 h; accepted-but-unshipped after 5 days. Sellers who keep failing (5+ orders, over half cancelled or refunded) drop out of search, others are ranked by reliability. "Fast replies" and "Ships on time" badges show for sellers with 3+ orders. (Constants at the top of `core.py`.)
- **Easy refund**: problem reports need up to 3 photos for quality/short/wrong-item. If the seller does not answer in 48 h the buyer is refunded in full automatically; otherwise an admin decides. Money stays in escrow throughout.
- **Mobile**: phone tab bar, install banner, `API.md` (native app on the same backend), `ANDROID.md` (Play Store wrapper). A native build itself was not made here.

## Phone alerts, support and the Android app
- **Push alerts** (`webpush.py`, standard library only): new order, accepted, shipped, delivered, refund and message alerts reach the phone within seconds, even when the app is closed. Turn on in Account -> Alerts (or the banner on My orders). Works in Chrome/Edge/Firefox, in the Android app, and on iPhone (iOS 16.4+) after Add to Home Screen. Set `RICEHUB_PUSH_CONTACT=mailto:you@yourdomain.com`. The server only calls real browser push services (Google, Mozilla, Apple, Microsoft), never arbitrary addresses. Not tested here against the real services (no internet in my sandbox): the signing was checked against a standard crypto library and delivery against a local fake. **Do a real-phone test after you deploy over HTTPS.**
- **UPI first** at checkout (Razorpay shows UPI, then cards/netbanking/wallets). Needs your live Razorpay keys to try.
- **Help**: set `RICEHUB_SUPPORT_WHATSAPP=91XXXXXXXXXX`. Every order gets a "Need help? Chat on WhatsApp" button (prefilled with the order number) and `/help` has answers and the same link.
- **Android app**: `android/build.sh` builds the Play Store file on your computer. Steps and the iPhone story are in `ANDROID.md`. Server settings: `RICEHUB_ANDROID_SHA256`, `RICEHUB_ANDROID_PACKAGE`.

## Speed and search-engine visibility
- **Google-readable pages**: `/p/<id>` (product), `/s/<id>` (shop), `/rice/<variety>` and `/` are sent as real HTML with title, description, canonical link, WhatsApp/Facebook preview tags and structured data (Product, price, availability, ratings only when real reviews exist, breadcrumbs). Missing or hidden items return a true 404 with `noindex`. `/sitemap.xml` and `/robots.txt` are generated from the database (`seo.py`). **Set `RICEHUB_BASE_URL=https://your-domain`** so links use your real address, then submit the sitemap in Google Search Console.
- **Fast loading**: scripts load with `defer`; the seller, admin and request/chat screens download only when first opened; search shows 24 products and loads 24 more as you scroll; photos are lazy with fixed size (no layout jumps); off-screen cards are not painted; skeleton cards show while a screen loads.
- **Light on the network**: gzip for text and JSON, ETag so unchanged files and photos return "304 not modified", photo caching, offline shell via service worker.
- **Found by search and AI answers**: landing pages per variety and per state (only when rice is in stock), `/rice-prices` from live listings, four guides, About and How it works, FAQ and Article markup, last-updated dates, `lastmod` sitemap, and a robots file that welcomes search and AI-answer crawlers. Admin -> Visibility counts crawler and referral visits. The checklist, prompt list and what you must do yourself are in `GEO.md`. The text lives in `content.py`: review it.
- **Photos**: the phone makes a small thumbnail (used in lists) and a full photo; cards load the thumbnail. Photos are not resized on the server (that would need an extra library).
- **CDN-ready**: scripts and styles carry a version (`?v=...`) and are cached for a year; pages allow a 5-minute shared cache. Put Cloudflare or any CDN in front, and set `RICEHUB_TRUST_PROXY=1`.
- Not done: search-result pages are deliberately not indexed (Google advises against it), and there is no IndexNow ping.

## What is real and what is simulated

| Area | State |
|---|---|
| Payments and escrow | **Sandbox by default** (no money moves). Live Razorpay checkout is built in and switched on with environment variables (see below), but it has only been tested against a fake Razorpay server, never against the real one. Test it with Razorpay test keys first. The ledger holds buyer money as escrow and pays sellers by withdrawal. Holding third-party money this way needs a licensed aggregator arrangement (ask Razorpay about Route, and your CA or lawyer). |
| WhatsApp / SMS alerts | **Logged only by default.** MSG91 SMS, WhatsApp Cloud API and a generic webhook sender are built in (see below), tested against a fake server only. Both need pre-approved message templates, and Indian SMS needs DLT registration. |
| Delivery | RiceHub does not run trucks. The seller enters transporter and tracking details by hand. Distance and freight are **indicative estimates** from an offline city table (straight line x 1.3). |
| Mandi rates | Entered by an admin (Admin > Mandi rates). The seeded rates are **demo data**, labelled as such. |
| KYC | Documents are stored and reviewed by an admin. There is no automatic PAN/GST/bank check. Only the last 4 digits of a bank account are stored. GSTIN is checksum-validated only. |
| Translations | hi / kn / ta / te cover the main shopping, ordering and account screens; the rest falls back to English. **Not reviewed by native speakers.** |
| Demo data | Seed creates synthetic orders, reviews and fake phone numbers. |

## Going live with payments and alerts

```
# payments
export RICEHUB_PAYMENTS=razorpay RAZORPAY_KEY_ID=rzp_test_... RAZORPAY_KEY_SECRET=... RAZORPAY_WEBHOOK_SECRET=...
# in the Razorpay dashboard add a webhook to https://YOUR-DOMAIN/api/webhooks/razorpay for the payment.captured event
# SMS via MSG91 (DLT-approved template with one variable named VAR1)
export RICEHUB_MSG_PROVIDER=msg91 MSG91_AUTHKEY=... MSG91_TEMPLATE_ID=...
# or WhatsApp Cloud API (approved template with one body variable)
export RICEHUB_MSG_PROVIDER=whatsapp WHATSAPP_TOKEN=... WHATSAPP_PHONE_ID=... WHATSAPP_TEMPLATE=order_update
# or any other sender: RICEHUB_MSG_PROVIDER=webhook RICEHUB_MSG_URL=https://... (gets JSON {channel,to,body})
python3 server.py --port 8000
```
How live payments work: the server creates the Razorpay order for the exact order total (the browser never sets the amount). After the buyer pays, the server checks the signature, asks Razorpay for the payment, and only accepts it if it is captured, for the right amount, for this buyer's orders. A webhook covers a buyer who closes the tab right after paying. Refunds call Razorpay for the held amount. Limits: only one message provider at a time (WhatsApp and SMS alerts need separate providers, so with msg91 the WhatsApp rows are marked skipped); a refund call happens inside a database transaction, so a provider outage fails the cancel and the buyer can retry, but a refund that succeeds at Razorpay right before a database error could be repeated on retry. Check refunds in the Razorpay dashboard during testing.

## Before real launch

HTTPS and a reverse proxy; email/phone verification and password reset; PostgreSQL instead of SQLite; object storage for photos and documents; a Content-Security-Policy; rate limiting beyond login; real payment aggregator, SMS/WhatsApp provider and logistics integration; legal review (terms, refund policy, e-commerce and GST rules); native-speaker translation review; dark mode (the UI is light only).

## Layout

`integrations.py` Razorpay and message providers · `server.py` HTTP server and static files · `core.py` database, auth, helpers · `orders_core.py` order, escrow and ledger logic · `m_*.py` API routes by area · `geo.py` offline distances · `seed.py` demo data · `static/` single-page app (`lib.js`, `charts.js`, `v_*.js`, `i18n.js`) · `tests/` API tests.

## Updates and browser support

**Updating everyone.** Deploy the new files and restart the server. Every open site, home-screen app and Android app notices the new build (checked on return to the app, on reconnect and every 10 minutes) and shows "A new version is ready — Update". One tap reloads with the new version. No store release is needed because the apps load the live site.

**Browsers.** Built for iOS/Safari 14.5+, Chrome/Edge 90+, Firefox 90+ and Samsung Internet. Layout was checked in Chromium at iPhone SE, iPhone, Pixel, iPad, laptop and wide-desktop sizes (no sideways scrolling, tap targets 44px, inputs 16px so iOS does not zoom). Real Safari, Firefox and physical phones were NOT run here. Test on a real iPhone, an Android phone and Firefox before launch.

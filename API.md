# RiceHub API (for a native mobile app)

The website and a native app use **the same backend**. Everything the website does is an HTTP call to `/api/...`
with JSON bodies. There is no separate "mobile API".

## Basics
- Base URL: your server, e.g. `https://ricehub.example.com`
- Send `Content-Type: application/json`.
- **Sign in** with `POST /api/otp/request {phone}` then `POST /api/otp/verify {phone, code}`
  (or `POST /api/login {email, password}`). The reply contains `token`.
- Send the token on every later call: `Authorization: Bearer <token>`. `POST /api/logout` ends it.
- Errors: HTTP 4xx with `{"error": "message in plain words"}`. Show the message to the person.
- Money is rupees (numbers). Times are Unix seconds. Weight is kg.
- Photos are sent as data URLs (`data:image/jpeg;base64,...`), max 500 KB each. Shrink on the phone first.
- Language: `lang` on the user profile (`en hi kn ta te`). Screen text lives in the client; the server returns plain data.
- Start-up call: `GET /api/meta` (varieties, states, languages, whether payments are live).

## Main calls
| Job | Call |
|---|---|
| Browse / search | `GET /api/listings?q=&variety=&state=&sort=&near=City,State` |
| Product, reviews, photo | `GET /api/listings/:id`, `/reviews`, `/image` |
| Seller shop | `GET /api/sellers/:id`, `GET /api/listings?seller_id=:id` |
| Place order | `POST /api/orders {listing_id, qty_kg, address, payment_method}` |
| Pay (live Razorpay) | `POST /api/payments/start {ids}` -> open Razorpay checkout in the app -> `POST /api/payments/verify` |
| My orders | `GET /api/orders` (buyer) / `GET /api/orders?as=seller` |
| Order detail | `GET /api/orders/:id` (includes `delivery_code` for the buyer when shipped, `expected_by`, `late`) |
| Confirm delivery (buyer) | `POST /api/orders/:id/status {status:"delivered"}` |
| Deliver with code (seller) | `POST /api/orders/:id/deliver {code}` |
| Report a problem | `POST /api/orders/:id/dispute {reason, details, photos:[dataUrl x3]}` |
| Evidence photo | `GET /api/disputes/:id/photos/1..3` (needs the token; returns an image) |
| Seller: accept / ship | `POST /api/orders/:id/status {status:"accepted"}` / `{status:"shipped", carrier, tracking_no, eta_days}` |
| Seller: add product | `POST /api/listings`, then `POST /api/listings/:id/image {data}` |
| Notifications, unread | `GET /api/notifications`, `GET /api/unread` |
| Push alerts (web) | `GET /api/push/key`, `POST /api/push/subscribe {endpoint}`, `POST /api/push/unsubscribe {endpoint}` (browser Web Push). WhatsApp/SMS are sent by the server too. A fully native app would add FCM/APNs tokens. |

For the complete list read the `@route(...)` lines in `m_*.py`; each handler has a short docstring.

## Promises the server keeps (the app should show them)
- Seller must accept within 48 h and ship within 5 days, or the order is cancelled and refunded.
- Seller must answer a problem report within 48 h, or the buyer is refunded in full.
- The buyer's 4-digit delivery code is shown only to the buyer. Wrong codes are limited to 5 tries.


## Owner controls
All admin-only unless stated.
- `GET /api/site` (public): homepage text, banners, live public offers, featured products.
- `PUT /api/admin/site` `{home:{hero_title,hero_sub,announcement,announcement_link,banners:[{title,text,link,tone}],featured_ids:[..],show_offers}}`
- `GET /api/admin/settings` → groups with value, default, min, max, and the 15 latest changes. `PUT /api/admin/settings` `{values:{key:number}}`. `POST /api/admin/settings/reset` `{key}`.
- `GET /api/admin/coupons`, `POST /api/admin/coupons` `{code,label,kind:"percent"|"flat",value,min_order,max_discount,starts,ends,max_uses,per_user,public}`, `POST /api/admin/coupons/CODE/(on|off|delete)`.
- `POST /api/coupons/check` (any signed-in buyer) `{code,subtotal}` → `{discount}`. `POST /api/orders` accepts `coupon`; the order response and buyer's order view then include `discount`, `payable`, `offer_code`.

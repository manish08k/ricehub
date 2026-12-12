"""Demo data: users, products (with generated illustrations), order history, reviews, RFQs, chats, a dispute and more.

Everything here is FAKE and for demonstration only (including the prices history, reviews, phone numbers and 'mandi' rates).
Run `python3 server.py` WITHOUT --seed for a clean start.
"""
import math
import random
import struct
import zlib

import core
from core import R, db, now, hash_pw, make_gstin, ledger_add, notify, transaction, balance, PLANS
from orders_core import place_order, pay_order, complete_order, add_event, resolve_dispute_money

PHONE = "+91 0000000{:03d}"   # obviously fake numbers


# ---------------------------------------------------------------- tiny generators for demo pictures and a PDF
def grain_png(seed, grains, length, thick, n=520, size=320):
    rng = random.Random(seed)
    rows = []
    for y in range(size):
        t = y / size
        base = (int(118 - 30 * t), int(92 - 24 * t), int(62 - 16 * t))      # burlap-like background
        rows.append(bytearray(bytes(base) * size))
    for _ in range(n):
        cx, cy, ang = rng.uniform(0, size), rng.uniform(0, size), rng.uniform(0, math.pi)
        col, ca, sa = rng.choice(grains), math.cos(rng.uniform(0, math.pi)), 0
        ca, sa = math.cos(ang), math.sin(ang)
        a, b = length / 2, thick / 2
        r = int(a) + 2
        for dy in range(-r, r + 1):
            y = int(cy) + dy
            if not 0 <= y < size:
                continue
            row = rows[y]
            for dx in range(-r, r + 1):
                x = int(cx) + dx
                if not 0 <= x < size:
                    continue
                u, v = dx * ca + dy * sa, -dx * sa + dy * ca
                d = (u / a) ** 2 + (v / b) ** 2
                if d <= 1:
                    k = 1 - 0.28 * d
                    row[x * 3:x * 3 + 3] = bytes(int(c * k) for c in col)
    raw = b"".join(b"\x00" + bytes(r) for r in rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def tiny_pdf(lines):
    content = "BT /F1 12 Tf 50 780 Td 16 TL " + " ".join(f"({l.replace('(', '[').replace(')', ']')}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()


REVIEWS = [(5, "Excellent quality, very clean grain and packed well. Will order again."), (5, "Exactly as described. Delivery was on time."),
           (4, "Good rice at a fair price. A few broken grains but fine for our kitchen."), (5, "Direct from the farm and you can taste the difference."),
           (4, "Smooth process. The seller answered all my questions quickly."), (3, "Rice is fine but delivery took a day longer than promised."),
           (5, "Great bulk rate. Saved us a lot compared to our earlier supplier."), (4, "Consistent quality every order.")]
STAGE = {"Order placed": 0, "Payment received": 600, "Accepted by seller": 7200, "Shipped": 86400, "Delivered": 3 * 86400}


def run():
    c = db()
    if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        print("Database already has data; skipping the demo seed.")
        c.close()
        return
    rng = random.Random(7)
    t_now = now()
    pw = hash_pw("demo1234")
    with transaction(c):
        c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('demo','1')")
        U = {}

        def user(key, name, email, role, city, state, plan="free", admin=0, ref=None, lang="en"):
            cur = c.execute("INSERT INTO users(name,email,pw_hash,role,phone,city,state,address,plan,is_admin,lang,ref_code,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (name, email, pw, role, PHONE.format(len(U) + 1), city, state, f"{name}, {city}", plan, admin, lang,
                             ref or core.new_ref_code(c), t_now - rng.randint(60, 120) * 86400))
            U[key] = cur.lastrowid

        user("admin", "RiceHub Admin", "admin@demo.com", "retailer", "Bengaluru", "Karnataka", admin=1)
        user("fpo", "Mandya Farmers Group (FPO)", "farmer@demo.com", "fpo", "Mandya", "Karnataka", "free", ref="MANDYA01")
        user("mill", "Sri Lakshmi Rice Mill", "mill@demo.com", "miller", "Thanjavur", "Tamil Nadu", "business", lang="ta")
        user("basmati", "Gurpreet Singh Basmati Farms", "basmati@demo.com", "farmer", "Karnal", "Haryana", "pro", lang="hi")
        user("kirana", "Anand Kirana Store", "retailer@demo.com", "retailer", "Bengaluru", "Karnataka")
        user("rest", "Spice Route Restaurant", "restaurant@demo.com", "restaurant", "Chennai", "Tamil Nadu")
        user("home", "Meena Rao", "household@demo.com", "household", "Hyderabad", "Telangana")
        user("manish", "Manish", "manish", "retailer", "Bengaluru", "Karnataka", "business", admin=1)
        c.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_pw("1234"), U["manish"]))     # demo database only: sign in with the name manish and password 1234
        user("mart", "Fresh Mart Supermarket", "mart@demo.com", "retailer", "Mysuru", "Karnataka")
        user("udupi", "Udupi Grand Hotel", "hotel@demo.com", "restaurant", "Mangaluru", "Karnataka")
        buyers = [U[k] for k in ("kirana", "rest", "home", "mart", "udupi")]

        # ---- seller verification: two approved, one waiting for the admin
        png1 = grain_png(1, [(250, 250, 250)], 6, 6, n=1, size=8)
        for key, legal, ent, gstin, bank in (("mill", "Sri Lakshmi Rice Mills Pvt Ltd", "company", make_gstin("33", "AABCS1234F"), "Sri Lakshmi Rice Mills"),
                                             ("basmati", "Gurpreet Singh Basmati Farms", "proprietorship", make_gstin("06", "AAAPG5678K"), "Gurpreet Singh")):
            c.execute("INSERT INTO kyc(user_id,legal_name,entity_type,gstin,bank_holder,ifsc,account_last4,doc_mime,doc_data,status,admin_note,submitted_at,reviewed_at) "
                      "VALUES(?,?,?,?,?,?,?,?,?,'approved','Documents checked (demo)',?,?)",
                      (U[key], legal, ent, gstin, bank, "SBIN0001234", "4321", "image/png", png1, t_now - 70 * 86400, t_now - 69 * 86400))
            c.execute("UPDATE users SET verified=1 WHERE id=?", (U[key],))
        c.execute("INSERT INTO kyc(user_id,legal_name,entity_type,gstin,fssai,bank_holder,ifsc,account_last4,doc_mime,doc_data,status,submitted_at) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,'pending',?)", (U["fpo"], "Mandya Farmers Producer Company", "fpo", make_gstin("29", "AABAM4321C"), "11224999000123",
                                                              "Mandya Farmers Producer Co", "KARB0000123", "7788", "image/png", png1, t_now - 86400))

        # ---- products: (key, seller, title, variety, grade, retail, wholesale, wholesale_min, min_order, stock, city, state, moisture, broken, length, gst, sample, desc, picture)
        P = [
            ("sm", "fpo", "Fresh Sona Masoori, direct from our farms", "Sona Masoori", "Grade A", 52, 46, 500, 5, 5000, "Mandya", "Karnataka", 12.5, 3.0, 5.0, 0, 2,
             "This season's harvest, sun dried and stone cleaned. Sold by our farmer group, so no traders in between.", (11, [(246, 242, 228), (238, 232, 214)], 15, 6)),
            ("ponni", "mill", "Steam Parboiled Ponni, 25 kg bags", "Ponni", "Premium", 58, 50, 1000, 25, 40000, "Thanjavur", "Tamil Nadu", 12.0, 2.0, 5.8, 5, 2,
             "Aged 6 months, double polished. Packed in branded 25 kg bags. Contract supply available.", (12, [(240, 226, 196), (232, 214, 178)], 16, 6)),
            ("bas", "basmati", "1121 Extra Long Basmati", "Basmati", "Premium", 118, 104, 200, 5, 8000, "Karnal", "Haryana", 11.5, 1.5, 8.3, 5, 1,
             "Aged 12 months, 8.3 mm average grain length. Lab report attached.", (13, [(244, 236, 204), (236, 226, 188)], 32, 4)),
            ("ir64", "mill", "IR64 Raw Rice, bulk", "IR64", "Standard", 38, 33, 2000, 50, 90000, "Thanjavur", "Tamil Nadu", 13.0, 5.0, 5.5, 0, 0,
             "Everyday table rice. Good for restaurants, hostels and canteens.", (14, [(242, 240, 228), (232, 228, 212)], 18, 5)),
            ("matta", "fpo", "Organic Matta (Rosematta) Rice", "Matta (Rosematta)", "Grade A", 74, 66, 100, 5, 1200, "Mandya", "Karnataka", 12.0, 2.5, 6.0, 0, 1,
             "Chemical-free farming, traditional red parboiled rice.", (15, [(160, 70, 52), (138, 56, 44)], 17, 7)),
            ("brown", "basmati", "Brown Rice, unpolished", "Brown Rice", "Grade A", 85, None, None, 5, 600, "Karnal", "Haryana", 12.0, 2.0, 6.5, 0, 1,
             "Fibre-rich whole grain rice. Retail packs only.", (16, [(196, 156, 104), (180, 140, 92)], 17, 6)),
        ]
        L, base = {}, {}
        for key, seller, title, var, grade, rp, wp, wmin, mo, stock, city, state, moist, broken, glen, gst, sample, desc, pic in P:
            cur = c.execute("""INSERT INTO listings(seller_id,title,variety,grade,description,city,state,retail_price,wholesale_price,wholesale_min_kg,min_order_kg,stock_kg,
                               harvest_year,moisture_pct,broken_pct,grain_length_mm,gst_rate,sample_kg,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,2026,?,?,?,?,?,?)""",
                            (U[seller], title, var, grade, desc, city, state, rp, wp, wmin, mo, 10**9, moist, broken, glen, gst, sample, t_now - rng.randint(20, 80) * 86400))
            L[key] = cur.lastrowid
            base[key] = (rp, wp, stock, var)
            c.execute("INSERT INTO listing_images(listing_id,mime,data) VALUES(?,?,?)", (cur.lastrowid, "image/png", grain_png(pic[0], pic[1], pic[2], pic[3])))
        c.execute("INSERT INTO listing_files(listing_id,mime,name,data) VALUES(?,?,?,?)",
                  (L["bas"], "application/pdf", "lab-report-demo.pdf", tiny_pdf(["DEMO lab report (sample, not a real test)", "Product: 1121 Extra Long Basmati",
                                                                                  "Moisture 11.5%   Broken 1.5%   Avg length 8.3 mm"])))

        # ---- 88 days of completed orders (drives price trends, analytics, wallet and reviews)
        def addr(uid):
            u = c.execute("SELECT name, city FROM users WHERE id=?", (uid,)).fetchone()
            return f"{u['name']}, 12 Main Road, {u['city']}", u["city"]

        def stamp(oid, t0, delivered):
            t_del = min(t0 + 3 * 86400, t_now - 3600) if delivered else None
            c.execute("UPDATE orders SET created_at=?, paid_at=?, shipped_at=?, delivered_at=?, updated_at=? WHERE id=?",
                      (t0, t0 + 600, t0 + 86400, t_del, t_del or t0, oid))
            for title, off in STAGE.items():
                c.execute("UPDATE order_events SET created_at=? WHERE order_id=? AND title=?", (min(t0 + off, t_now - 60), oid, title))
            c.execute("UPDATE payments SET created_at=? WHERE order_id=?", (t0 + 600, oid))
            c.execute("UPDATE ledger SET created_at=? WHERE ref_type='order' AND ref_id=?", (t_del or t0 + 600, oid))
            return t_del

        for d in range(88, 0, -1):
            for _ in range(rng.choice([2, 3, 3, 4])):
                key = rng.choice(list(L))
                rp, wp, _, var = base[key]
                drift = 1 + 0.06 * math.sin(d / 11) + rng.uniform(-0.02, 0.02)
                c.execute("UPDATE listings SET retail_price=?, wholesale_price=? WHERE id=?", (round(rp * drift, 2), round(wp * drift, 2) if wp else None, L[key]))
                l = c.execute("SELECT * FROM listings WHERE id=?", (L[key],)).fetchone()
                qty = rng.choice([l["wholesale_min_kg"] or 20, l["wholesale_min_kg"] or 20, 10, 25, 50]) if l["wholesale_min_kg"] else rng.choice([5, 10, 25])
                qty = max(qty, l["min_order_kg"])
                buyer_id = rng.choice(buyers)
                buyer = c.execute("SELECT * FROM users WHERE id=?", (buyer_id,)).fetchone()
                a, city = addr(buyer_id)
                res = place_order(c, buyer, qty, a, "online", listing=l, ship_city=city, ship_state=buyer["state"])
                oid = res["id"]
                pay_order(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone())
                add_event(c, oid, "Accepted by seller")
                add_event(c, oid, "Shipped", "Demo Transport")
                c.execute("UPDATE orders SET status='shipped' WHERE id=?", (oid,))
                complete_order(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), None, "Buyer confirmed receipt")
                t0 = t_now - d * 86400 + rng.randint(0, 18) * 3600
                t_del = stamp(oid, t0, True)
                if rng.random() < 0.6:
                    rating, body = rng.choice(REVIEWS)
                    c.execute("INSERT INTO reviews(order_id,listing_id,buyer_id,seller_id,rating,body,created_at) VALUES(?,?,?,?,?,?,?)",
                              (oid, L[key], buyer_id, l["seller_id"], rating, body, t_del + 86400))
        for key in L:   # restore real prices and stock
            rp, wp, stock, _ = base[key]
            c.execute("UPDATE listings SET retail_price=?, wholesale_price=?, stock_kg=? WHERE id=?", (rp, wp, stock, L[key]))
        c.execute("UPDATE reviews SET seller_reply='Thank you for your order! We are glad you liked it.' WHERE id%4=0")

        # ---- orders that are in progress right now (to try every button)
        kirana, rest, home = (c.execute("SELECT * FROM users WHERE id=?", (U[k],)).fetchone() for k in ("kirana", "rest", "home"))
        get = lambda k: c.execute("SELECT * FROM listings WHERE id=?", (L[k],)).fetchone()
        o_unpaid = place_order(c, kirana, 600, "Anand Kirana Store, 12 MG Road, Bengaluru 560001", "online", listing=get("sm"), ship_city="Bengaluru", ship_state="Karnataka")["id"]
        o_new = place_order(c, home, 25, "Flat 4B, Jubilee Hills, Hyderabad 500033", "online", listing=get("bas"), ship_city="Hyderabad", ship_state="Telangana")["id"]
        pay_order(c, c.execute("SELECT * FROM orders WHERE id=?", (o_new,)).fetchone())
        o_cod = place_order(c, kirana, 20, "Anand Kirana Store, 12 MG Road, Bengaluru 560001", "cod", listing=get("matta"), ship_city="Bengaluru", ship_state="Karnataka")["id"]
        o_ship = place_order(c, rest, 1000, "Spice Route, Anna Salai, Chennai 600002", "online", listing=get("ponni"), ship_city="Chennai", ship_state="Tamil Nadu")["id"]
        o_dis = place_order(c, home, 50, "Flat 4B, Jubilee Hills, Hyderabad 500033", "online", listing=get("sm"), ship_city="Hyderabad", ship_state="Telangana")["id"]
        for oid, carrier, trk in ((o_ship, "VRL Logistics", "KA01AB1234"), (o_dis, "Gati", "GT7788991")):
            pay_order(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone())
            add_event(c, oid, "Accepted by seller")
            add_event(c, oid, "Shipped", f"{carrier} · {trk}")
            c.execute("UPDATE orders SET status='shipped', carrier=?, tracking_no=?, shipped_at=? WHERE id=?", (carrier, trk, t_now - 86400, oid))
        add_event(c, o_ship, "Tracking update", "Reached Salem hub")
        c.execute("INSERT INTO disputes(order_id,opened_by,reason,details,created_at) VALUES(?,?,?,?,?)",
                  (o_dis, U["home"], "short_quantity", "The delivery was about 10 kg short when we weighed the bags.", t_now - 7200))
        add_event(c, o_dis, "Problem reported", "short quantity")

        # ---- RFQs with quotes
        r1 = c.execute("INSERT INTO rfqs(buyer_id,variety,grade,qty_kg,target_price,city,state,address,deliver_by,recurring,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (U["rest"], "Ponni", "", 2000, 52, "Chennai", "Tamil Nadu", "Spice Route Restaurant, Anna Salai, Chennai 600002", "", "weekly",
                        "Need steady weekly supply for our kitchens. 25 kg bags preferred.", t_now - 2 * 86400)).lastrowid
        c.execute("INSERT INTO quotes(rfq_id,seller_id,price_per_kg,qty_kg,delivery_days,note,created_at) VALUES(?,?,?,?,?,?,?)",
                  (r1, U["mill"], 49.5, 2000, 2, "Can deliver in 25 kg bags with our own truck.", t_now - 86400))
        r2 = c.execute("INSERT INTO rfqs(buyer_id,variety,grade,qty_kg,target_price,city,state,address,deliver_by,recurring,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (U["kirana"], "Sona Masoori", "Grade A", 800, 47, "Bengaluru", "Karnataka", "Anand Kirana Store, 12 MG Road, Bengaluru 560001", "", "none",
                        "For festival season stock.", t_now - 86400)).lastrowid
        c.execute("INSERT INTO quotes(rfq_id,seller_id,price_per_kg,qty_kg,delivery_days,note,created_at) VALUES(?,?,?,?,?,?,?)",
                  (r2, U["fpo"], 46, 800, 3, "Fresh harvest from this month.", t_now - 40000))
        c.execute("INSERT INTO quotes(rfq_id,seller_id,price_per_kg,qty_kg,delivery_days,note,created_at) VALUES(?,?,?,?,?,?,?)",
                  (r2, U["mill"], 48, 800, 2, "", t_now - 30000))

        # ---- chat with a pending price offer
        cv = c.execute("INSERT INTO conversations(buyer_id,seller_id,listing_id,created_at,last_at) VALUES(?,?,?,?,?)", (U["kirana"], U["fpo"], L["sm"], t_now - 9000, t_now - 600)).lastrowid
        for sender, body, ago in ((U["kirana"], "Hello, is the Sona Masoori from this month's harvest? What is the best price for 700 kg?", 9000),
                                  (U["fpo"], "Yes, harvested two weeks ago. Listed bulk rate is ₹46 from 500 kg.", 7000)):
            c.execute("INSERT INTO messages(conv_id,sender_id,body,created_at) VALUES(?,?,?,?)", (cv, sender, body, t_now - ago))
        c.execute("""INSERT INTO messages(conv_id,sender_id,kind,body,offer_price,offer_qty,offer_address,offer_city,offer_state,offer_pay,offer_status,created_at)
                     VALUES(?,?,'offer','Can you do 44 if I take 700 kg?',44,700,'Anand Kirana Store, 12 MG Road, Bengaluru 560001','Bengaluru','Karnataka','online','pending',?)""",
                  (cv, U["kirana"], t_now - 600))

        # ---- a weekly subscription, wallet activity, a promoted product, mandi reference rates
        c.execute("""INSERT INTO recurring(buyer_id,seller_id,listing_id,title,variety,qty_kg,frequency,next_ts,address,ship_city,ship_state,payment_method,runs,created_at)
                     VALUES(?,?,?,?,?,?,'weekly',?,?,?,?, 'cod',3,?)""", (U["kirana"], U["fpo"], L["sm"], "Fresh Sona Masoori, direct from our farms", "Sona Masoori", 50,
                                                                          t_now + 3 * 86400, "Anand Kirana Store, 12 MG Road, Bengaluru 560001", "Bengaluru", "Karnataka", t_now - 20 * 86400))
        cost = round(5 * R["promo_per_day"] * 0.8, 2)
        ledger_add(c, U["basmati"], "earnings", -cost, "promotion", "listing", L["bas"], "Promoted for 5 days")
        ledger_add(c, None, "revenue", cost, "promotion", "listing", L["bas"])
        c.execute("UPDATE listings SET promoted_until=?, views=? WHERE id=?", (t_now + 5 * 86400, 640, L["bas"]))
        for key, views in (("sm", 410), ("ponni", 520), ("ir64", 260), ("matta", 190), ("brown", 120)):
            c.execute("UPDATE listings SET views=? WHERE id=?", (views, L[key]))
        wid = c.execute("INSERT INTO withdrawals(user_id,amount,created_at,updated_at) VALUES(?,?,?,?)", (U["mill"], 5000, t_now - 3600, t_now - 3600)).lastrowid
        ledger_add(c, U["mill"], "earnings", -5000, "withdrawal", "withdrawal", wid, "Withdrawal to your bank account")
        ledger_add(c, U["fpo"], "credit", 100, "referral_bonus", "user", U["rest"], "Demo referral credit")
        ledger_add(c, None, "revenue", -100, "referral_cost", "user", U["rest"])
        mandi_state = {"Basmati": "Haryana", "Sona Masoori": "Karnataka", "Ponni": "Tamil Nadu", "IR64": "Tamil Nadu", "Matta (Rosematta)": "Kerala", "Brown Rice": "Haryana"}
        for key, (rp, wp, stock, var) in base.items():
            for w in range(13, -1, -1):
                drift = 1 + 0.05 * math.sin((w * 7 + 3) / 11) + rng.uniform(-0.015, 0.015)
                day = core.time.strftime("%Y-%m-%d", core.time.gmtime(t_now - w * 7 * 86400))
                c.execute("INSERT INTO mandi_rates(variety,state,price_per_kg,rate_date,source,is_demo) VALUES(?,?,?,?,?,1)",
                          (var, mandi_state[var], round((wp or rp) * 0.9 * drift, 2), day, "Demo reference (not real mandi data)"))

        # ---- clear the noise created while building history, then add a few current notifications
        c.execute("DELETE FROM notifications")
        c.execute("DELETE FROM outbox")
        for uid, kind, title, body, link, mins in (
                (U["fpo"], "order_new", "New order #%d" % o_dis, "50 kg of Fresh Sona Masoori. Problem reported by the buyer.", "#/sell/orders", 120),
                (U["fpo"], "quote_new", "Buyer wants 800 kg of Sona Masoori", "Send your best price.", "#/rfq", 1500),
                (U["fpo"], "kyc_wait", "Your verification is under review", "We usually reply within a day.", "#/sell/verify", 1400),
                (U["mill"], "rfq_new", "Buyer wants 2000 kg of Ponni", "Send your best price.", "#/rfq", 2800),
                (U["kirana"], "order_shipped", "Order is on its way", "Confirm when it arrives so the seller gets paid.", "#/orders", 600),
                (U["admin"], "kyc_new", "New seller verification", "Mandya Farmers Group (FPO) submitted documents", "#/admin/kyc", 1400),
                (U["admin"], "dispute_new", "New dispute on order #%d" % o_dis, "short quantity", "#/admin/disputes", 120)):
            c.execute("INSERT INTO notifications(user_id,kind,title,body,link,created_at) VALUES(?,?,?,?,?,?)", (uid, kind, title, body, link, t_now - mins * 60))
    c.close()
    print("Demo data loaded. Log in with password demo1234:\n"
          "  sellers: farmer@demo.com (FPO), mill@demo.com (miller, Business), basmati@demo.com (farmer, Growth)\n"
          "  buyers : retailer@demo.com, restaurant@demo.com, household@demo.com\n"
          "  admin  : admin@demo.com\n"
          "  quick  : name manish, password 1234 (buyer + admin, demo database only)")

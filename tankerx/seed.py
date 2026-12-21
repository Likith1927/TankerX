"""Initial catalogue data and optional demo orders.

Everything here is editable later from the admin panel. Prices are sample values.
"""
import os
import random
import sqlite3
from datetime import timedelta

from werkzeug.security import generate_password_hash

from .db import init_schema
from .providers_seed import seed_providers
from .services import unit_price
from .utils import now_ist, ts

DEFAULT_ADMIN_EMAIL = "admin@tankerx.in"
DEFAULT_ADMIN_PASSWORD = "TankerX@2026!"

SIZES = [
    # label, litres, base price (borewell, ₹), blurb
    ("Mini", 3000, 550, "Small homes, villas, garden top-ups"),
    ("Standard", 6000, 900, "Most popular for independent houses"),
    ("Large", 10000, 1400, "Apartments, PGs, small offices"),
    ("Jumbo", 12000, 1650, "Large apartment blocks & commercial use"),
]

WATER_TYPES = [
    # code, name, description, multiplier, max_litres
    ("borewell", "Borewell water",
     "Everyday domestic use: cleaning, flushing, laundry and gardening.", 1.0, None),
    ("treated", "Treated water",
     "Filtered and disinfected for cooking and drinking. Available up to 10,000 L.", 1.6, 10000),
    ("construction", "Construction & industrial",
     "Bulk water for sites, curing, washing and industrial use.", 0.9, None),
]

SLOTS = [
    # code, label, start, end, capacity, surcharge, express
    ("morning", "6 AM – 9 AM", 6, 9, 10, 0, 0),
    ("forenoon", "9 AM – 12 PM", 9, 12, 12, 0, 0),
    ("afternoon", "12 PM – 3 PM", 12, 15, 12, 0, 0),
    ("evening", "3 PM – 6 PM", 15, 18, 12, 0, 0),
    ("night", "6 PM – 9 PM", 18, 21, 8, 0, 0),
    ("express", "Express · within 2–3 hours", 6, 19, 6, 199, 1),
]

# zone, surcharge per tanker (₹), areas
ZONES = [
    ("Central", 0, ["MG Road", "Shivajinagar", "Richmond Town", "Ulsoor", "Malleshwaram",
                    "Basavanagudi", "Chickpet", "Frazer Town", "Seshadripuram"]),
    ("South", 100, ["Jayanagar", "JP Nagar", "BTM Layout", "Koramangala", "HSR Layout",
                    "Banashankari", "Bannerghatta Road", "Bommanahalli", "Wilson Garden"]),
    ("East", 150, ["Indiranagar", "Domlur", "CV Raman Nagar", "Marathahalli", "Bellandur",
                   "Kadubeesanahalli", "Banaswadi", "Kalyan Nagar", "KR Puram"]),
    ("North", 150, ["Hebbal", "RT Nagar", "Sahakara Nagar", "Yelahanka", "Jalahalli",
                    "Yeshwanthpur", "Hennur", "Thanisandra"]),
    ("West", 150, ["Rajajinagar", "Vijayanagar", "Basaveshwaranagar", "Nagarbhavi",
                   "Rajarajeshwari Nagar", "Mysore Road"]),
    ("Outer ring", 300, ["Whitefield", "Electronic City", "Sarjapur Road", "Varthur",
                         "Kengeri", "Kanakapura Road", "Hoskote Road"]),
]

DRIVERS = [
    ("Ravi Kumar", "+91 90000 00001", "KA-01-AB-1101", 6000),
    ("Manjunath S", "+91 90000 00002", "KA-05-CD-2202", 12000),
    ("Imran Pasha", "+91 90000 00003", "KA-03-EF-3303", 10000),
    ("Suresh Gowda", "+91 90000 00004", "KA-51-GH-4404", 6000),
    ("Venkatesh R", "+91 90000 00005", "KA-02-JK-5505", 12000),
    ("Abdul Rahim", "+91 90000 00006", "KA-04-LM-6606", 3000),
]


def seed_catalogue(conn):
    if conn.execute("SELECT COUNT(*) FROM tanker_sizes").fetchone()[0]:
        return
    for i, (label, litres, price, blurb) in enumerate(SIZES):
        conn.execute(
            "INSERT INTO tanker_sizes(label,litres,base_price,blurb,sort) VALUES (?,?,?,?,?)",
            (label, litres, price, blurb, i))
    for i, (code, name, desc, mult, maxl) in enumerate(WATER_TYPES):
        conn.execute(
            "INSERT INTO water_types(code,name,description,multiplier,max_litres,sort) VALUES (?,?,?,?,?,?)",
            (code, name, desc, mult, maxl, i))
    for code, label, s, e, cap, sur, exp in SLOTS:
        conn.execute(
            "INSERT INTO slots(code,label,start_hour,end_hour,capacity,surcharge,is_express) VALUES (?,?,?,?,?,?,?)",
            (code, label, s, e, cap, sur, exp))
    for zone, surcharge, names in ZONES:
        for name in names:
            conn.execute("INSERT INTO areas(name,zone,surcharge) VALUES (?,?,?)", (name, zone, surcharge))
    for name, phone, vehicle, cap in DRIVERS:
        conn.execute(
            "INSERT INTO drivers(name,phone,vehicle_no,capacity_litres) VALUES (?,?,?,?)",
            (name, phone, vehicle, cap))


def ensure_admin(conn, email=None, password=None):
    email = email or os.environ.get("TANKERX_ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL)
    password = password or os.environ.get("TANKERX_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
    row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if row:
        conn.execute("UPDATE users SET role='admin', password_hash=? WHERE id=?",
                     (generate_password_hash(password), row[0]))
        return "updated"
    conn.execute(
        "INSERT INTO users(name,email,phone,password_hash,role,created_at) VALUES (?,?,?,?,?,?)",
        ("TankerX Admin", email, "9000000000", generate_password_hash(password), "admin", ts()))
    return "created"


def seed_all(db_path):
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    seed_catalogue(conn)
    seed_providers(conn)
    if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        ensure_admin(conn)
    conn.close()


# --------------------------------------------------------------------------- #
# Demo data (python manage.py seed-demo)
# --------------------------------------------------------------------------- #
FIRST = ["Aarav", "Diya", "Kiran", "Meera", "Rohan", "Sneha", "Arjun", "Priya", "Nikhil", "Ananya",
         "Vikram", "Lakshmi", "Harish", "Divya", "Mahesh", "Pooja", "Sandeep", "Kavya"]
LAST = ["Rao", "Shetty", "Gowda", "Nair", "Reddy", "Iyer", "Hegde", "Patil", "Kulkarni", "Naidu"]


def seed_demo(db_path, count=60, seed=7):
    rnd = random.Random(seed)
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    sizes = conn.execute("SELECT * FROM tanker_sizes").fetchall()
    waters = conn.execute("SELECT * FROM water_types").fetchall()
    areas = conn.execute("SELECT * FROM areas").fetchall()
    slots = conn.execute("SELECT * FROM slots WHERE is_express=0").fetchall()
    drivers = conn.execute("SELECT * FROM drivers").fetchall()
    today = now_ist().date()
    made = 0
    for i in range(count):
        day_offset = rnd.randint(-13, 3)
        d = today + timedelta(days=day_offset)
        water = rnd.choice(waters)
        ok_sizes = [s for s in sizes if not water["max_litres"] or s["litres"] <= water["max_litres"]]
        size = rnd.choice(ok_sizes)
        area = rnd.choice(areas)
        slot = rnd.choice(slots)
        qty = rnd.choice([1, 1, 1, 2, 3])
        unit = unit_price(size["base_price"], water["multiplier"])
        subtotal = unit * qty
        zs = area["surcharge"] * qty
        total = subtotal + zs
        if day_offset < -1:
            status = rnd.choices(["delivered", "cancelled"], [9, 1])[0]
        elif day_offset < 0:
            status = rnd.choice(["delivered", "dispatched"])
        elif day_offset == 0:
            status = rnd.choice(["placed", "confirmed", "dispatched"])
        else:
            status = rnd.choice(["placed", "confirmed"])
        method = rnd.choice(["cod", "upi_on_delivery", "online_demo"])
        pay_status = "paid" if (method == "online_demo" or status == "delivered") else "unpaid"
        if status == "cancelled" and method == "online_demo":
            pay_status = "refunded"
        elif status == "cancelled":
            pay_status = "unpaid"
        driver = rnd.choice(drivers) if status in ("dispatched", "delivered") else None
        name = f"{rnd.choice(FIRST)} {rnd.choice(LAST)}"
        phone = f"9{rnd.randint(100000000, 999999999)}"
        created = (now_ist() + timedelta(days=day_offset - 1, hours=-rnd.randint(0, 5))).strftime("%Y-%m-%d %H:%M:%S")
        code = f"TX{d.strftime('%y%m%d')}-D{i:03d}"
        cur = conn.execute(
            """INSERT INTO orders(code,user_id,customer_name,phone,email,address_line,landmark,area_id,area_name,zone,
               pincode,size_id,size_label,litres,water_type_id,water_name,quantity,delivery_date,slot_id,slot_label,
               is_express,unit_price,subtotal,zone_surcharge,slot_surcharge,total,payment_method,payment_status,
               payment_ref,status,driver_id,notes,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, None, name, phone, None, f"{rnd.randint(1, 120)}, {rnd.randint(1, 20)}th Cross",
             "Demo landmark", area["id"], area["name"], area["zone"], f"560{rnd.randint(1, 100):03d}",
             size["id"], size["label"], size["litres"], water["id"], water["name"], qty, d.isoformat(),
             slot["id"], slot["label"], 0, unit, subtotal, zs, 0, total, method, pay_status,
             "DEMO-PAY" if method == "online_demo" else None, status,
             driver["id"] if driver else None, None, created, created))
        oid = cur.lastrowid
        trail = ["placed"]
        if status in ("confirmed", "dispatched", "delivered"):
            trail.append("confirmed")
        if status in ("dispatched", "delivered"):
            trail.append("dispatched")
        if status == "delivered":
            trail.append("delivered")
        if status == "cancelled":
            trail.append("cancelled")
        for st in trail:
            conn.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                         (oid, st, "Demo data" if st == "placed" else None, created))
        made += 1
    conn.close()
    return made

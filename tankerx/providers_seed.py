"""Provider directory seed data.

Two kinds of rows live here and the UI keeps them clearly apart:

* REAL_LISTINGS: real Bengaluru businesses / public bodies, taken from their own public
  websites or news reports (source_url + verified_on recorded). They are *directory
  listings*, NOT TankerX partners: they have not agreed to receive orders through
  TankerX, so customers contact them directly.
* DEMO_PARTNERS: invented sample businesses used to demonstrate the order flow
  (customer -> TankerX -> partner). They are labelled "Demo" everywhere and have no
  real phone numbers.
"""
import os
import sqlite3

from werkzeug.security import generate_password_hash

from .utils import ts

VERIFIED_ON = "2026-12-20"
DEMO_PARTNER_PASSWORD = "Partner@2026!"

REAL_LISTINGS = [
    {
        "slug": "bwssb-sanchari-cauvery", "kind": "utility",
        "name": "BWSSB Sanchari Cauvery",
        "tagline": "Government Cauvery tanker service by the Bengaluru water board",
        "description": ("Online tanker booking run by the Bangalore Water Supply & Sewerage Board (BWSSB), launched "
                        "in May 2025. GPS-tracked tankers of 6,000 to 12,000 litres, OTP and RFID based delivery "
                        "checks, delivery between 6 AM and 10 PM on a no-profit-no-loss basis. Apartments can "
                        "bulk-book, first come first served."),
        "phone": "1916", "website": None, "email": None, "address": "BWSSB, Bengaluru",
        "hours": "Delivery 6 AM – 10 PM", "sizes_text": "6,000 L to 12,000 L",
        "services_text": "Cauvery water · Home delivery · Apartment bulk booking",
        "coverage_text": "Across Bengaluru (BWSSB service limits)",
        "source_url": "https://deccanchronicle.com/southern-states/karnataka/residents-in-apartment-complexes-can-book-for-bulk-water-supply-under-sanchari-cauvery-1881838",
    },
    {
        "slug": "watertanker-supply", "kind": "independent",
        "name": "WaterTanker (watertankersupply.in)",
        "tagline": "Independent tanker supplier serving 50+ Bengaluru localities",
        "description": ("Supplies water to homes, apartments (scheduled daily or weekly) and bulk or construction "
                        "customers. Tanker sizes listed on its website: 5,000 (tractor), 6,000, 7,000, 12,000 and "
                        "13,000 litres. Listed as available 24×7 and reachable by phone or WhatsApp."),
        "phone": "+91 98868 07747", "website": "https://watertankersupply.in/", "email": None, "address": None,
        "hours": "Listed as 24×7", "sizes_text": "5,000 · 6,000 · 7,000 · 12,000 · 13,000 L",
        "services_text": "Homes · Apartments · Construction · Bulk",
        "coverage_text": ("Koramangala, HSR, BTM, JP Nagar, Jayanagar, Banashankari, Electronic City, Whitefield, "
                          "Marathahalli, Bellandur, Sarjapur Road, Indiranagar, Hebbal, Yelahanka, Rajajinagar, "
                          "Malleshwaram, Kengeri and more"),
        "source_url": "https://watertankersupply.in/",
    },
    {
        "slug": "tankertap", "kind": "platform",
        "name": "TankerTap",
        "tagline": "Online booking platform with a network of tanker suppliers",
        "description": ("On-demand tanker booking platform that connects customers with a network of suppliers in "
                        "Bangalore, and also offers tank cleaning. Operated by Vana NextGen Technologies; its "
                        "registered office is not in Bengaluru, so check service availability before booking."),
        "phone": "+91 80886 04017", "website": "https://tankertap.com/", "email": "vananextgen@gmail.com",
        "address": None, "hours": None, "sizes_text": "See website",
        "services_text": "Tanker booking · Tank cleaning",
        "coverage_text": "Bangalore (as stated on its website)",
        "source_url": "https://tankertap.com/about-us/",
    },
    {
        "slug": "gotanker", "kind": "platform",
        "name": "GoTanker",
        "tagline": "Bangalore tanker app and platform (Zyfold Solutions Pvt Ltd)",
        "description": ("Tanker booking platform that states 2-hour delivery, 24/7 service and real-time tracking. "
                        "Operated by Zyfold Solutions Pvt Ltd. These are the company's own claims; TankerX has not "
                        "tested the service."),
        "phone": "+91 89041 01117 / +91 89041 71117", "website": "https://gotanker.com/",
        "email": "info@gotanker.com",
        "address": "LD Elite, Site No. 40, Vinayaka Nagar, 3rd Cross, Marathahalli, Bangalore 560037",
        "hours": "Listed as 24/7", "sizes_text": "See website",
        "services_text": "Tanker booking · Tracking",
        "coverage_text": "Bangalore",
        "source_url": "https://gotanker.com/",
    },
    {
        "slug": "namma-tanker", "kind": "platform",
        "name": "Namma Tanker",
        "tagline": "Bengaluru marketplace where tanker owners list prices",
        "description": ("Marketplace where customers compare prices from tanker owners and owners register their "
                        "tankers. Localities mentioned include Hebbal, Whitefield, Koramangala, Indiranagar, HSR and "
                        "Yelahanka. No phone, email or address is published on the site."),
        "phone": None, "website": "https://nammatanker.com/", "email": None, "address": None,
        "hours": None, "sizes_text": "e.g. 6,000 L (see website)",
        "services_text": "Price comparison · Owner registration",
        "coverage_text": "Hebbal, Whitefield, Koramangala, Indiranagar, HSR, Yelahanka and more",
        "source_url": "https://nammatanker.com/",
    },
]

# Invented sample partners (zones they cover) used to demo the marketplace flow.
DEMO_PARTNERS = [
    ("kaveri-aqua-movers", "Kaveri Aqua Movers (Demo)", "kaveri@demo.tankerx.in", "Demo Owner A",
     "Sample partner covering central, south and east Bengaluru", ["Central", "South", "East"],
     "6,000 · 10,000 · 12,000 L", "Borewell · Treated"),
    ("namma-neeru-logistics", "Namma Neeru Logistics (Demo)", "nammaneeru@demo.tankerx.in", "Demo Owner B",
     "Sample partner covering north, west and outer ring", ["North", "West", "Outer ring"],
     "3,000 · 6,000 · 12,000 L", "Borewell · Construction"),
    ("bluedrop-tankers", "BlueDrop Tankers (Demo)", "bluedrop@demo.tankerx.in", "Demo Owner C",
     "Sample partner covering central, north, south and east", ["Central", "North", "South", "East"],
     "3,000 · 6,000 · 10,000 L", "Borewell · Treated"),
    ("lakeview-water-carriers", "Lakeview Water Carriers (Demo)", "lakeview@demo.tankerx.in", "Demo Owner D",
     "Sample partner covering west, south, east and outer ring", ["West", "Outer ring", "South", "East"],
     "6,000 · 10,000 · 12,000 L", "Borewell · Construction"),
]

DEMO_DRIVERS = [("Demo Driver 1", "9000000001", "KA00 DEMO 0001"), ("Demo Driver 2", "9000000002", "KA00 DEMO 0002")]


def seed_providers(conn):
    now = ts()
    for p in REAL_LISTINGS:
        if conn.execute("SELECT 1 FROM providers WHERE slug=?", (p["slug"],)).fetchone():
            continue
        conn.execute(
            """INSERT INTO providers(slug,kind,name,tagline,description,phone,website,email,address,hours,sizes_text,
               services_text,coverage_text,source_url,verified_on,status,is_demo,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'approved',0,?)""",
            (p["slug"], p["kind"], p["name"], p["tagline"], p["description"], p["phone"], p["website"], p["email"],
             p["address"], p["hours"], p["sizes_text"], p["services_text"], p["coverage_text"], p["source_url"],
             VERIFIED_ON, now))
    if os.environ.get("TANKERX_DEMO_PARTNERS", "1") == "0":
        return
    pw = generate_password_hash(DEMO_PARTNER_PASSWORD)
    for slug, name, email, owner, tagline, zones, sizes, waters in DEMO_PARTNERS:
        if conn.execute("SELECT 1 FROM providers WHERE slug=?", (slug,)).fetchone():
            continue
        cur = conn.execute(
            """INSERT INTO providers(slug,kind,name,tagline,description,sizes_text,services_text,coverage_text,
               status,is_demo,owner_name,owner_email,password_hash,created_at)
               VALUES (?,?,?,?,?,?,?,?,'approved',1,?,?,?,?)""",
            (slug, "partner", name, tagline,
             "Sample business created to demonstrate how TankerX routes orders to partners. Not a real company.",
             sizes, waters, ", ".join(zones), owner, email, pw, now))
        pid = cur.lastrowid
        marks = ",".join("?" * len(zones))
        conn.execute("INSERT INTO provider_areas(provider_id,area_id) SELECT ?, id FROM areas WHERE zone IN (%s)" % marks,
                     (pid, *zones))
        for dn, dp, dv in DEMO_DRIVERS:
            conn.execute("INSERT INTO drivers(name,phone,vehicle_no,capacity_litres,provider_id) VALUES (?,?,?,?,?)",
                         (dn + " · " + name.split(" (")[0], dp, dv, 10000, pid))

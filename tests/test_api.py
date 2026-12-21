"""End-to-end API tests. Run with:  python -m unittest discover -s tests -v"""
import os
import tempfile
import unittest
from datetime import timedelta

from tankerx import create_app
from tankerx.seed import DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD
from tankerx.utils import now_ist


class Client:
    """Tiny wrapper that carries the CSRF token like the browser does."""

    def __init__(self, app):
        self.c = app.test_client()
        self.csrf = self.c.get("/api/auth/me").get_json()["csrf"]

    def req(self, method, url, body=None):
        headers = {"X-CSRF-Token": self.csrf}
        r = getattr(self.c, method)(url, json=body, headers=headers) if body is not None \
            else getattr(self.c, method)(url, headers=headers)
        return r

    def get(self, url):
        return self.c.get(url)

    def post(self, url, body=None):
        return self.req("post", url, body if body is not None else {})

    def patch(self, url, body):
        return self.req("patch", url, body)

    def login(self, email, password, admin=False):
        r = self.post("/api/auth/login", {"email": email, "password": password, "admin": admin})
        if r.status_code == 200:
            self.csrf = r.get_json()["csrf"]
        return r


class TankerXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = create_app({
            "TESTING": True,
            "DATABASE": os.path.join(cls.tmp.name, "test.db"),
            "SECRET_KEY": "test",
            "RATELIMIT_ENABLED": False,
        })

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # -- helpers ------------------------------------------------------------ #
    def cfg(self, cl):
        return cl.get("/api/config").get_json()

    def future_date(self, days=2):
        return (now_ist().date() + timedelta(days=days)).isoformat()

    def payload(self, cl, **over):
        cfg = self.cfg(cl)
        size = next(s for s in cfg["sizes"] if s["litres"] == 6000)
        water = next(w for w in cfg["water_types"] if w["code"] == "borewell")
        area = next(a for a in cfg["areas"] if a["name"] == "Koramangala")
        d = self.future_date()
        slot = next(s for s in cl.get("/api/slots?date=" + d).get_json()["slots"] if s["code"] == "morning")
        body = {
            "size_id": size["id"], "water_type_id": water["id"], "quantity": 1, "area_id": area["id"],
            "slot_id": slot["id"], "delivery_date": d, "customer_name": "Test Customer",
            "phone": "98450 12345", "email": "", "address_line": "12, 5th Cross, 1st Block",
            "landmark": "Near the park", "pincode": "560034", "payment_method": "cod",
            "accept_terms": True, "notes": "",
        }
        body.update(over)
        return body

    # -- public ------------------------------------------------------------- #
    def test_pages_render(self):
        cl = Client(self.app)
        for path in ("/", "/order", "/track", "/login", "/signup", "/contact", "/terms", "/privacy",
                     "/healthz", "/robots.txt"):
            r = cl.get(path)
            self.assertEqual(r.status_code, 200, path)
        self.assertEqual(cl.get("/nope").status_code, 404)
        self.assertEqual(cl.get("/account").status_code, 302)
        self.assertEqual(cl.get("/admin").status_code, 302)

    def test_csrf_required(self):
        c = self.app.test_client()
        r = c.post("/api/quote", json={})
        self.assertEqual(r.status_code, 403)

    def test_quote_math(self):
        cl = Client(self.app)
        cfg = self.cfg(cl)
        size = next(s for s in cfg["sizes"] if s["litres"] == 6000)
        treated = next(w for w in cfg["water_types"] if w["code"] == "treated")
        outer = next(a for a in cfg["areas"] if a["name"] == "Whitefield")
        r = cl.post("/api/quote", {"size_id": size["id"], "water_type_id": treated["id"], "quantity": 2,
                                   "area_id": outer["id"]})
        q = r.get_json()["quote"]
        self.assertEqual(q["unit_price"], 1440)          # 900 * 1.6
        self.assertEqual(q["subtotal"], 2880)
        self.assertEqual(q["zone_surcharge"], 600)       # 300 x 2 tankers
        self.assertEqual(q["total"], 3480)
        self.assertFalse(q["complete"])

    def test_treated_water_size_limit(self):
        cl = Client(self.app)
        cfg = self.cfg(cl)
        jumbo = next(s for s in cfg["sizes"] if s["litres"] == 12000)
        treated = next(w for w in cfg["water_types"] if w["code"] == "treated")
        r = cl.post("/api/quote", {"size_id": jumbo["id"], "water_type_id": treated["id"], "quantity": 1})
        self.assertEqual(r.status_code, 422)
        self.assertIn("size_id", r.get_json()["errors"])

    def test_create_order_and_track(self):
        cl = Client(self.app)
        r = cl.post("/api/orders", self.payload(cl))
        self.assertEqual(r.status_code, 201, r.get_json())
        order = r.get_json()["order"]
        self.assertTrue(order["code"].startswith("TX"))
        self.assertEqual(order["status"], "placed")
        self.assertEqual(order["phone"], "9845012345")
        self.assertEqual(order["total"], 900 + 100)     # base + South zone surcharge
        # lookup needs the right phone
        bad = cl.post("/api/orders/lookup", {"code": order["code"], "phone": "9999999999"})
        self.assertEqual(bad.status_code, 404)
        good = cl.post("/api/orders/lookup", {"code": order["code"].lower(), "phone": "+91 98450-12345"})
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.get_json()["order"]["code"], order["code"])

    def test_bangalore_only(self):
        cl = Client(self.app)
        for pin in ("110001", "400001", "560200", "abc123", "56003"):
            r = cl.post("/api/orders", self.payload(cl, pincode=pin))
            self.assertEqual(r.status_code, 422, pin)
            self.assertIn("pincode", r.get_json()["errors"], pin)

    def test_validation_errors(self):
        cl = Client(self.app)
        r = cl.post("/api/orders", self.payload(cl, phone="12345", customer_name="A", address_line="x",
                                                payment_method="bitcoin", accept_terms=False))
        self.assertEqual(r.status_code, 422)
        errs = r.get_json()["errors"]
        for field in ("phone", "customer_name", "address_line", "payment_method", "accept_terms"):
            self.assertIn(field, errs)

    def test_past_and_far_dates_rejected(self):
        cl = Client(self.app)
        yesterday = (now_ist().date() - timedelta(days=1)).isoformat()
        r = cl.post("/api/orders", self.payload(cl, delivery_date=yesterday))
        self.assertEqual(r.status_code, 422)
        r = cl.post("/api/orders", self.payload(cl, delivery_date=self.future_date(30)))
        self.assertEqual(r.status_code, 422)
        self.assertEqual(cl.get("/api/slots?date=2020-01-01").status_code, 422)

    def test_slot_capacity_enforced(self):
        cl = Client(self.app)
        cfg = self.cfg(cl)
        d = self.future_date(4)
        night = next(s for s in cl.get("/api/slots?date=" + d).get_json()["slots"] if s["code"] == "night")
        self.assertEqual(night["remaining"], 8)
        results = []
        for _ in range(4):  # 4 orders x 3 tankers = 12 > capacity of 8
            r = cl.post("/api/orders", self.payload(cl, slot_id=night["id"], delivery_date=d, quantity=3))
            results.append(r.status_code)
        self.assertEqual(results[:2], [201, 201])       # 6 booked
        self.assertEqual(results[2], 409)               # only 2 left, wants 3
        after = next(s for s in cl.get("/api/slots?date=" + d).get_json()["slots"] if s["code"] == "night")
        self.assertEqual(after["remaining"], 2)

    def test_express_only_same_day(self):
        cl = Client(self.app)
        d = self.future_date(1)
        express = next(s for s in cl.get("/api/slots?date=" + d).get_json()["slots"] if s["is_express"])
        self.assertFalse(express["available"])
        r = cl.post("/api/orders", self.payload(cl, slot_id=express["id"], delivery_date=d))
        self.assertEqual(r.status_code, 409)

    def test_online_demo_payment_and_cancel_refund(self):
        cl = Client(self.app)
        order = cl.post("/api/orders", self.payload(cl, payment_method="online_demo")).get_json()["order"]
        self.assertEqual(order["payment_status"], "paid")
        r = cl.post("/api/orders/%s/cancel" % order["code"], {"phone": "9845012345", "reason": "Changed plans"})
        self.assertEqual(r.status_code, 200)
        o = r.get_json()["order"]
        self.assertEqual(o["status"], "cancelled")
        self.assertEqual(o["payment_status"], "refund_pending")
        again = cl.post("/api/orders/%s/cancel" % order["code"], {"phone": "9845012345"})
        self.assertEqual(again.status_code, 409)
        wrong = cl.post("/api/orders/%s/cancel" % order["code"], {"phone": "9000000001"})
        self.assertEqual(wrong.status_code, 404)

    # -- auth --------------------------------------------------------------- #
    def test_signup_login_my_orders(self):
        cl = Client(self.app)
        r = cl.post("/api/auth/signup", {"name": "Asha Rao", "email": "Asha@Example.com", "phone": "9876543210",
                                         "password": "water1234"})
        self.assertEqual(r.status_code, 201, r.get_json())
        cl.csrf = r.get_json()["csrf"]
        self.assertEqual(cl.get("/api/auth/me").get_json()["user"]["email"], "asha@example.com")
        dup = Client(self.app).post("/api/auth/signup", {"name": "Asha", "email": "asha@example.com",
                                                         "phone": "9876543210", "password": "water1234"})
        self.assertEqual(dup.status_code, 409)
        order = cl.post("/api/orders", self.payload(cl)).get_json()["order"]
        mine = cl.get("/api/me/orders").get_json()["orders"]
        self.assertIn(order["code"], [o["code"] for o in mine])
        # logged in owner can cancel without phone
        r = cl.post("/api/orders/%s/cancel" % order["code"], {})
        self.assertEqual(r.status_code, 200)
        cl.post("/api/auth/logout")
        self.assertEqual(cl.get("/api/me/orders").status_code, 401)

    def test_weak_password_and_bad_login(self):
        cl = Client(self.app)
        r = cl.post("/api/auth/signup", {"name": "X Y", "email": "x@y.com", "phone": "9876543210",
                                         "password": "12345678"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(cl.login("nobody@example.com", "whatever123").status_code, 401)

    # -- admin -------------------------------------------------------------- #
    def admin_client(self):
        cl = Client(self.app)
        self.assertEqual(cl.login(DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD, admin=True).status_code, 200)
        return cl

    def test_admin_access_control(self):
        anon = Client(self.app)
        self.assertEqual(anon.get("/api/admin/stats").status_code, 401)
        cust = Client(self.app)
        r = cust.post("/api/auth/signup", {"name": "Plain User", "email": "plain@example.com",
                                           "phone": "9876543211", "password": "water1234"})
        cust.csrf = r.get_json()["csrf"]
        self.assertEqual(cust.get("/api/admin/stats").status_code, 403)
        self.assertEqual(cust.login("plain@example.com", "water1234", admin=True).status_code, 403)
        self.assertEqual(cust.get("/admin").status_code, 302)

    def test_admin_order_lifecycle(self):
        cust = Client(self.app)
        order = cust.post("/api/orders", self.payload(cust)).get_json()["order"]
        adm = self.admin_client()
        code = order["code"]
        # cannot skip steps
        r = adm.patch("/api/admin/orders/" + code, {"status": "delivered"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(adm.patch("/api/admin/orders/" + code, {"status": "confirmed"}).status_code, 200)
        # dispatch needs a driver
        r = adm.patch("/api/admin/orders/" + code, {"status": "dispatched"})
        self.assertEqual(r.status_code, 422)
        driver = adm.get("/api/admin/drivers").get_json()["drivers"][0]
        r = adm.patch("/api/admin/orders/" + code, {"status": "dispatched", "driver_id": driver["id"]})
        self.assertEqual(r.status_code, 200, r.get_json())
        # customer now sees driver details
        seen = cust.post("/api/orders/lookup", {"code": code, "phone": "9845012345"}).get_json()["order"]
        self.assertEqual(seen["driver"]["name"], driver["name"])
        self.assertFalse(seen["can_cancel"])
        # COD order is marked paid on delivery
        r = adm.patch("/api/admin/orders/" + code, {"status": "delivered"})
        self.assertEqual(r.get_json()["order"]["payment_status"], "paid")
        self.assertEqual(adm.patch("/api/admin/orders/" + code, {"status": "cancelled"}).status_code, 409)
        timeline = [e["status"] for e in r.get_json()["order"]["events"]]
        self.assertEqual(timeline, ["placed", "confirmed", "dispatched", "delivered"])

    def test_admin_catalogue_changes_flow_to_prices(self):
        adm = self.admin_client()
        cat = adm.get("/api/admin/catalogue").get_json()
        mini = next(s for s in cat["sizes"] if s["litres"] == 3000)
        self.assertEqual(adm.patch("/api/admin/sizes/%d" % mini["id"], {"base_price": 600}).status_code, 200)
        self.assertEqual(adm.patch("/api/admin/sizes/%d" % mini["id"], {"base_price": -5}).status_code, 422)
        cfg = self.cfg(adm)
        self.assertEqual(next(s for s in cfg["sizes"] if s["litres"] == 3000)["base_price"], 600)
        adm.patch("/api/admin/sizes/%d" % mini["id"], {"base_price": 550})
        # deactivate an area -> disappears and cannot be ordered
        areas = adm.get("/api/admin/areas").get_json()["areas"]
        wf = next(a for a in areas if a["name"] == "Hoskote Road")
        adm.patch("/api/admin/areas/%d" % wf["id"], {"active": False})
        self.assertNotIn("Hoskote Road", [a["name"] for a in self.cfg(adm)["areas"]])
        r = adm.post("/api/orders", self.payload(adm, area_id=wf["id"]))
        self.assertEqual(r.status_code, 422)
        adm.patch("/api/admin/areas/%d" % wf["id"], {"active": True})

    def test_admin_stats_drivers_messages_customers(self):
        cl = Client(self.app)
        r = cl.post("/api/contact", {"name": "Bulk Buyer", "email": "b@example.com", "topic": "bulk",
                                     "message": "We need weekly deliveries for our apartment."})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(cl.post("/api/contact", {"name": "x", "message": "short"}).status_code, 422)
        adm = self.admin_client()
        stats = adm.get("/api/admin/stats").get_json()
        self.assertEqual(len(stats["last_7_days"]), 7)
        self.assertGreaterEqual(stats["unread_messages"], 1)
        r = adm.post("/api/admin/drivers", {"name": "New Driver", "phone": "9000011111",
                                            "vehicle_no": "ka01zz9999", "capacity_litres": 8000})
        self.assertEqual(r.status_code, 201)
        bad = adm.post("/api/admin/drivers", {"name": "N", "phone": "1", "vehicle_no": "x", "capacity_litres": 1})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(adm.get("/api/admin/messages").status_code, 200)
        self.assertEqual(adm.get("/api/admin/customers").status_code, 200)
        listing = adm.get("/api/admin/orders?status=placed&q=Test").get_json()
        self.assertIn("orders", listing)

    def test_sql_injection_like_input_is_harmless(self):
        adm = self.admin_client()
        r = adm.get("/api/admin/orders?q=%27%3B%20DROP%20TABLE%20orders%3B--")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(adm.get("/api/admin/stats").status_code, 200)

    def test_security_headers(self):
        cl = Client(self.app)
        r = cl.get("/")
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()

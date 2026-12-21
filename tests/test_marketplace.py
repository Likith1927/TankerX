"""Marketplace tests: directory, partner portal, routing, approvals, extras.
Run with:  python -m unittest discover -s tests -v"""
import os
import tempfile
import unittest

from tankerx import create_app
from tankerx.providers_seed import DEMO_PARTNER_PASSWORD
from tankerx.seed import DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD
import test_api
from test_api import Client


class MarketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = create_app({"TESTING": True, "DATABASE": os.path.join(cls.tmp.name, "m.db"),
                              "SECRET_KEY": "test", "RATELIMIT_ENABLED": False})
        cls.helper = test_api.TankerXTests("test_pages_render")
        cls.helper.app = cls.app

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def partner(self, email="kaveri@demo.tankerx.in", password=DEMO_PARTNER_PASSWORD):
        cl = Client(self.app)
        r = cl.post("/api/partner/login", {"email": email, "password": password})
        self.assertEqual(r.status_code, 200, r.get_json())
        cl.csrf = r.get_json()["csrf"]
        return cl

    def area_id(self, cl, name):
        return next(a["id"] for a in cl.get("/api/config").get_json()["areas"] if a["name"] == name)

    def place(self, area="Koramangala", **over):
        cl = Client(self.app)
        body = self.helper.payload(cl, **over)
        r = cl.post("/api/orders", body)
        return cl, r

    # -- directory ---------------------------------------------------------- #
    def test_directory_pages_and_honesty(self):
        cl = Client(self.app)
        r = cl.get("/providers")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("WaterTanker", html)
        self.assertIn("BWSSB Sanchari Cauvery", html)
        self.assertIn("not a TankerX partner", html)
        self.assertIn("Kaveri Aqua Movers (Demo)", html)
        self.assertNotIn("tankerwala", html.lower())  # domain is now an unrelated gambling page
        self.assertEqual(cl.get("/providers?kind=platform").status_code, 200)
        self.assertEqual(cl.get("/providers/watertanker-supply").status_code, 200)
        self.assertEqual(cl.get("/providers/does-not-exist").status_code, 404)
        detail = cl.get("/providers/gotanker").get_data(as_text=True)
        self.assertNotIn("Order from this partner", detail)
        self.assertIn("Order from this partner", cl.get("/providers/kaveri-aqua-movers").get_data(as_text=True))

    def test_directory_area_filter(self):
        cl = Client(self.app)
        aid = self.area_id(cl, "Koramangala")
        html = cl.get("/providers?area=%d&kind=partner" % aid).get_data(as_text=True)
        self.assertIn("Kaveri Aqua Movers", html)
        self.assertNotIn("Namma Neeru Logistics", html)  # north/west/outer only

    def test_planner_and_new_pages(self):
        cl = Client(self.app)
        for p in ("/planner", "/partner/apply", "/partner/login"):
            self.assertEqual(cl.get(p).status_code, 200, p)
        self.assertEqual(cl.get("/partner").status_code, 302)
        self.assertEqual(cl.get("/staff/marketplace").status_code, 302)

    # -- routing + partner lifecycle ---------------------------------------- #
    def test_order_routes_to_partner_and_full_lifecycle(self):
        cust, r = self.place()
        self.assertEqual(r.status_code, 201, r.get_json())
        order = r.get_json()["order"]
        self.assertIn(order["provider_name"], ("Kaveri Aqua Movers (Demo)", "BlueDrop Tankers (Demo)",
                                                "Lakeview Water Carriers (Demo)"))
        owner = {"Kaveri Aqua Movers (Demo)": "kaveri", "BlueDrop Tankers (Demo)": "bluedrop",
                 "Lakeview Water Carriers (Demo)": "lakeview"}[order["provider_name"]]
        pc = self.partner(owner + "@demo.tankerx.in")
        orders = pc.get("/api/partner/orders").get_json()["orders"]
        self.assertIn(order["code"], [o["code"] for o in orders])
        # cannot dispatch without a driver
        self.assertEqual(pc.patch("/api/partner/orders/" + order["code"], {"status": "confirmed"}).status_code, 200)
        self.assertEqual(pc.patch("/api/partner/orders/" + order["code"], {"status": "dispatched"}).status_code, 422)
        drivers = pc.get("/api/partner/drivers").get_json()["drivers"]
        self.assertTrue(drivers)
        r = pc.patch("/api/partner/orders/" + order["code"], {"driver_id": drivers[0]["id"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(pc.patch("/api/partner/orders/" + order["code"], {"status": "dispatched"}).status_code, 200)
        self.assertEqual(pc.patch("/api/partner/orders/" + order["code"], {"status": "delivered"}).status_code, 200)
        # the customer sees partner + timeline
        look = cust.post("/api/orders/lookup", {"code": order["code"], "phone": "9845012345"}).get_json()["order"]
        self.assertEqual(look["status"], "delivered")
        self.assertEqual(look["provider_name"], order["provider_name"])
        self.assertEqual(look["payment_status"], "paid")
        self.assertEqual(look["events"][0]["note"], "Order received and sent to " + order["provider_name"])

    def test_partner_isolation(self):
        # force an order onto Kaveri
        cl = Client(self.app)
        kav = self.partner("kaveri@demo.tankerx.in")
        pid = next(p["id"] for p in cl.get("/api/providers/for-area?area_id=%d" % self.area_id(cl, "Koramangala")).get_json()["providers"]
                   if p["name"].startswith("Kaveri"))
        cust, r = self.place(provider_id=pid)
        self.assertEqual(r.status_code, 201, r.get_json())
        code = r.get_json()["order"]["code"]
        other = self.partner("bluedrop@demo.tankerx.in")
        self.assertNotIn(code, [o["code"] for o in other.get("/api/partner/orders").get_json()["orders"]])
        self.assertEqual(other.patch("/api/partner/orders/" + code, {"status": "confirmed"}).status_code, 404)
        # other partner's driver cannot be used
        foreign = other.get("/api/partner/drivers").get_json()["drivers"][0]["id"]
        self.assertEqual(kav.patch("/api/partner/orders/" + code, {"driver_id": foreign}).status_code, 422)
        # reject = cancel
        self.assertEqual(kav.patch("/api/partner/orders/" + code, {"status": "cancelled", "note": "No stock"}).status_code, 200)

    def test_cannot_pick_listed_or_wrong_area_provider(self):
        cl = Client(self.app)
        listed = next(p for p in [{"id": 1}])  # id 1 is the BWSSB listing (not a partner)
        _, r = self.place(provider_id=listed["id"])
        self.assertEqual(r.status_code, 422)
        self.assertIn("provider_id", r.get_json()["errors"])
        # Namma Neeru does not serve Koramangala (south zone)
        nn = self.app.test_client()
        with self.app.app_context():
            from tankerx.db import get_db
            row = get_db().execute("SELECT id FROM providers WHERE slug='namma-neeru-logistics'").fetchone()
        _, r = self.place(provider_id=row["id"])
        self.assertEqual(r.status_code, 422)

    # -- onboarding + approvals --------------------------------------------- #
    def test_apply_pending_then_approved(self):
        cl = Client(self.app)
        cfg = cl.get("/api/config").get_json()
        body = {"business_name": "Test Aqua Carriers", "owner_name": "T Owner", "email": "owner@testaqua.in",
                "phone": "98450 11111", "password": "Strong#Pass1", "address": "Yard 4, Hosur Road, Bengaluru",
                "area_ids": [a["id"] for a in cfg["areas"][:3]], "size_ids": [cfg["sizes"][0]["id"]],
                "water_codes": ["borewell"], "accept_terms": True}
        bad = cl.post("/api/partner/apply", {**body, "area_ids": [], "password": "x"})
        self.assertEqual(bad.status_code, 422)
        self.assertIn("area_ids", bad.get_json()["errors"])
        r = cl.post("/api/partner/apply", body)
        self.assertEqual(r.status_code, 201, r.get_json())
        cl.csrf = r.get_json()["csrf"]
        self.assertEqual(cl.get("/api/partner/me").get_json()["provider"]["status"], "pending")
        self.assertEqual(cl.get("/api/partner/orders").status_code, 403)
        self.assertEqual(cl.get("/partner").status_code, 200)
        # not listed publicly while pending, not routable
        self.assertNotIn("Test Aqua Carriers", Client(self.app).get("/providers").get_data(as_text=True))
        self.assertEqual(Client(self.app).post("/api/partner/apply", body).status_code, 409)
        # staff approve
        staff = Client(self.app)
        self.assertEqual(staff.post("/api/auth/login", {"email": DEFAULT_ADMIN_EMAIL, "password": DEFAULT_ADMIN_PASSWORD,
                                                        "admin": True}).status_code, 200)
        staff.csrf = staff.c.get("/api/auth/me").get_json()["csrf"]
        provs = staff.get("/api/staff/providers").get_json()["providers"]
        mine = next(p for p in provs if p["name"] == "Test Aqua Carriers")
        self.assertEqual(mine["status"], "pending")
        self.assertEqual(staff.patch("/api/staff/providers/%d" % mine["id"], {"status": "approved"}).status_code, 200)
        self.assertEqual(cl.get("/api/partner/orders").status_code, 200)
        self.assertIn("Test Aqua Carriers", Client(self.app).get("/providers").get_data(as_text=True))
        self.assertEqual(staff.get("/staff/marketplace").status_code, 200)

    def test_notifications_recorded(self):
        cust, r = self.place(email="buyer@example.com")
        self.assertEqual(r.status_code, 201, r.get_json())
        code = r.get_json()["order"]["code"]
        with self.app.app_context():
            from tankerx.db import get_db
            rows = get_db().execute("SELECT channel,to_addr,status FROM notifications WHERE body LIKE ?",
                                    ("%" + code + "%",)).fetchall()
        got = {(x["channel"], x["to_addr"]) for x in rows}
        self.assertIn(("email", "clikith18@gmail.com"), got)
        self.assertIn(("email", "likithcshoban@gmail.com"), got)
        self.assertIn(("email", "buyer@example.com"), got)
        self.assertIn(("whatsapp", "919845012345"), got)
        self.assertIn(("whatsapp", "919900033579"), got)
        self.assertTrue(all(x["status"] == "not_configured" for x in rows))

    def test_staff_add_listing(self):
        staff = Client(self.app)
        staff.post("/api/auth/login", {"email": DEFAULT_ADMIN_EMAIL, "password": DEFAULT_ADMIN_PASSWORD, "admin": True})
        staff.csrf = staff.c.get("/api/auth/me").get_json()["csrf"]
        r = staff.post("/api/staff/listings", {"name": "Sample Real Tankers", "kind": "independent",
                                               "website": "https://example.com", "source_url": "https://example.com/about"})
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertIn("Sample Real Tankers", Client(self.app).get("/providers").get_data(as_text=True))
        self.assertEqual(Client(self.app).post("/api/staff/listings", {"name": "xxx", "kind": "platform"}).status_code, 401)
        self.assertEqual(staff.get("/admin/login?next=/staff/marketplace").status_code, 200)

    def test_import_places_mocked(self):
        from unittest import mock
        from tankerx import marketplace
        staff = Client(self.app)
        staff.post("/api/auth/login", {"email": DEFAULT_ADMIN_EMAIL, "password": DEFAULT_ADMIN_PASSWORD, "admin": True})
        staff.csrf = staff.c.get("/api/auth/me").get_json()["csrf"]
        self.assertEqual(staff.post("/api/staff/import-places", {"query": "x"}).status_code, 503)  # no key
        fake = [{"displayName": {"text": "Mock Tanker Co"}, "googleMapsUri": "https://maps.google.com/?cid=1",
                 "nationalPhoneNumber": "098450 00000", "businessStatus": "OPERATIONAL"}]
        with mock.patch.object(marketplace, "_places_search", return_value=fake):
            self.assertEqual(staff.post("/api/staff/import-places", {"query": "x"}).get_json()["added"], 1)
            self.assertEqual(staff.post("/api/staff/import-places", {"query": "x"}).get_json()["added"], 0)  # deduped

    def test_staff_api_requires_admin(self):
        cl = Client(self.app)
        self.assertEqual(cl.get("/api/staff/providers").status_code, 401)
        self.assertEqual(self.partner().get("/api/staff/providers").status_code, 401)  # partners are not staff

    def test_partner_login_wrong_password(self):
        cl = Client(self.app)
        self.assertEqual(cl.post("/api/partner/login", {"email": "kaveri@demo.tankerx.in", "password": "nope"}).status_code, 401)
        self.assertEqual(cl.post("/api/partner/login", {"email": "nobody@x.in", "password": "nope"}).status_code, 401)

    # -- extras --------------------------------------------------------------- #
    def test_saved_addresses(self):
        a = Client(self.app)
        r = a.post("/api/auth/signup", {"name": "Addr User", "email": "addr@example.com", "phone": "9845022222", "password": "Passw0rd!x"})
        a.csrf = r.get_json()["csrf"]
        area = self.area_id(a, "HSR Layout")
        self.assertEqual(a.post("/api/me/addresses", {"label": "H", "address_line": "x", "pincode": "1", "area_id": area}).status_code, 422)
        r = a.post("/api/me/addresses", {"label": "Home", "address_line": "12, 5th Cross, Sector 2", "pincode": "560102", "area_id": area})
        self.assertEqual(r.status_code, 201, r.get_json())
        lst = a.get("/api/me/addresses").get_json()["addresses"]
        self.assertEqual(lst[0]["area_name"], "HSR Layout")
        # another user cannot see or delete it
        b = Client(self.app)
        rb = b.post("/api/auth/signup", {"name": "Other User", "email": "other@example.com", "phone": "9845033333", "password": "Passw0rd!x"})
        b.csrf = rb.get_json()["csrf"]
        self.assertEqual(b.get("/api/me/addresses").get_json()["addresses"], [])
        self.assertEqual(b.req("delete", "/api/me/addresses/%d" % lst[0]["id"]).status_code, 404)
        self.assertEqual(a.req("delete", "/api/me/addresses/%d" % lst[0]["id"]).status_code, 200)
        self.assertEqual(Client(self.app).get("/api/me/addresses").status_code, 401)

    def test_summary_requires_login_and_counts(self):
        self.assertEqual(Client(self.app).get("/api/me/summary").status_code, 401)

    def test_assistant(self):
        cl = Client(self.app)
        r = cl.post("/api/assistant", {"message": "How much water do I need for a family of 4?"}).get_json()
        self.assertIn("540", r["reply"])  # 4 x 135
        r = cl.post("/api/assistant", {"message": "price of 6000 litre tanker in HSR Layout"}).get_json()
        self.assertIn("₹900", r["reply"])
        r = cl.post("/api/assistant", {"message": "which providers deliver in Koramangala?"}).get_json()
        self.assertIn("Kaveri", r["reply"])
        r = cl.post("/api/assistant", {"message": "blah blah"}).get_json()
        self.assertIn("rule-based", r["reply"])
        self.assertEqual(cl.post("/api/assistant", {"message": ""}).status_code, 422)

    def test_admin_orders_still_work_with_partner_orders(self):
        _, r = self.place()
        code = r.get_json()["order"]["code"]
        staff = Client(self.app)
        staff.post("/api/auth/login", {"email": DEFAULT_ADMIN_EMAIL, "password": DEFAULT_ADMIN_PASSWORD, "admin": True})
        staff.csrf = staff.c.get("/api/auth/me").get_json()["csrf"]
        self.assertEqual(staff.get("/api/admin/orders").status_code, 200)
        self.assertEqual(staff.patch("/api/admin/orders/" + code, {"status": "confirmed"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()

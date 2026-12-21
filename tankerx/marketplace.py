"""Marketplace: provider directory, partner onboarding, partner portal and staff approvals.

TankerX sits between customers and tanker businesses:
  customer -> TankerX (price, slot, tracking) -> partner provider (confirms, assigns own driver, delivers)

Real businesses found online are shown as *listings* (contact them directly). Only providers with
kind='partner' and status='approved' can receive orders.
"""
import sqlite3

from flask import Blueprint, abort, g, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from . import notify, services as svc
from .db import get_db, transaction
from .utils import (ApiError, admin_required_api, admin_required_page, clean, clean_multiline,
                    csrf_token, json_body, normalize_phone, rate_limit, rotate_csrf, to_int, ts,
                    valid_email)

pages = Blueprint("market_pages", __name__)
api = Blueprint("market_api", __name__, url_prefix="/api")

KIND_LABELS = {
    "partner": "TankerX partner",
    "independent": "Independent supplier",
    "platform": "Online platform",
    "utility": "Government utility",
}
_DUMMY = generate_password_hash("not-a-real-password")
OPEN = ("placed", "confirmed", "dispatched")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def slugify(text):
    out = "".join(c.lower() if c.isalnum() else "-" for c in text)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")[:50] or "partner"


def public_provider(p, area_names=None):
    return {
        "id": p["id"], "slug": p["slug"], "kind": p["kind"], "kind_label": KIND_LABELS[p["kind"]],
        "name": p["name"], "tagline": p["tagline"], "description": p["description"],
        "phone": p["phone"], "website": p["website"], "email": p["email"], "address": p["address"],
        "hours": p["hours"], "sizes_text": p["sizes_text"], "services_text": p["services_text"],
        "coverage_text": p["coverage_text"], "source_url": p["source_url"],
        "verified_on": p["verified_on"], "is_demo": bool(p["is_demo"]),
        "accepts_orders": p["kind"] == "partner" and p["status"] == "approved",
        "areas": area_names or [],
    }


def partner_areas(db, provider_id):
    return [r["name"] for r in db.execute(
        "SELECT a.name FROM provider_areas pa JOIN areas a ON a.id=pa.area_id "
        "WHERE pa.provider_id=? ORDER BY a.zone, a.name", (provider_id,))]


def partners_for_area(db, area_id):
    return db.execute(
        "SELECT p.* FROM providers p JOIN provider_areas pa ON pa.provider_id=p.id "
        "WHERE pa.area_id=? AND p.kind='partner' AND p.status='approved' ORDER BY p.name", (area_id,)).fetchall()


def pick_partner(db, area_id):
    """Auto-assign: the approved partner serving the area with the fewest open orders."""
    row = db.execute(
        "SELECT p.id, p.name, (SELECT COUNT(*) FROM orders o WHERE o.provider_id=p.id "
        "AND o.status IN ('placed','confirmed','dispatched')) AS open_orders "
        "FROM providers p JOIN provider_areas pa ON pa.provider_id=p.id "
        "WHERE pa.area_id=? AND p.kind='partner' AND p.status='approved' "
        "ORDER BY open_orders, p.id LIMIT 1", (area_id,)).fetchone()
    return row


@api.before_app_request
def load_provider():
    g.provider = None
    pid = session.get("pid")
    if pid:
        g.provider = get_db().execute("SELECT * FROM providers WHERE id=?", (pid,)).fetchone()
        if g.provider is None or g.provider["kind"] != "partner":
            session.pop("pid", None)
            g.provider = None


def partner_required(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if g.provider is None:
            raise ApiError("Please log in to your partner account.", 401)
        return fn(*a, **kw)
    return wrapper


def approved_required(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if g.provider["status"] != "approved":
            raise ApiError("Your partner account is %s. You can manage orders once TankerX approves it."
                           % g.provider["status"], 403)
        return fn(*a, **kw)
    return wrapper


def me_json(p):
    return {"id": p["id"], "name": p["name"], "owner_name": p["owner_name"], "email": p["owner_email"],
            "status": p["status"], "is_demo": bool(p["is_demo"])}


# --------------------------------------------------------------------------- #
# Public directory (server-rendered)
# --------------------------------------------------------------------------- #
@pages.get("/providers")
def providers_page():
    db = get_db()
    q = clean(request.args.get("q"), 60)
    kind = request.args.get("kind", "all")
    area_id = to_int(request.args.get("area"))
    areas = [dict(r) for r in db.execute("SELECT id,name,zone FROM areas WHERE active=1 ORDER BY zone,name")]
    area = next((a for a in areas if a["id"] == area_id), None)

    rows = db.execute("SELECT * FROM providers WHERE status='approved' ORDER BY "
                      "CASE kind WHEN 'partner' THEN 0 WHEN 'utility' THEN 1 WHEN 'independent' THEN 2 ELSE 3 END, name"
                      ).fetchall()
    out = []
    for p in rows:
        if kind in KIND_LABELS and p["kind"] != kind:
            continue
        hay = " ".join(str(p[k] or "") for k in ("name", "tagline", "description", "coverage_text", "services_text")).lower()
        if q and q.lower() not in hay:
            continue
        names = partner_areas(db, p["id"]) if p["kind"] == "partner" else []
        if area:
            if p["kind"] == "partner":
                if area["name"] not in names:
                    continue
            elif p["kind"] == "independent":
                if area["name"].lower() not in (p["coverage_text"] or "").lower():
                    continue
        out.append(public_provider(p, names[:6]))
    counts = {
        "partners": db.execute("SELECT COUNT(*) FROM providers WHERE kind='partner' AND status='approved'").fetchone()[0],
        "listed": db.execute("SELECT COUNT(*) FROM providers WHERE kind<>'partner' AND status='approved'").fetchone()[0],
    }
    return render_template("providers.html", providers=out, areas=areas, q=q, kind=kind, area_id=area_id,
                           kinds=KIND_LABELS, counts=counts)


@pages.get("/providers/<slug>")
def provider_page(slug):
    db = get_db()
    p = db.execute("SELECT * FROM providers WHERE slug=? AND status='approved'", (clean(slug, 60),)).fetchone()
    if not p:
        abort(404)
    names = partner_areas(db, p["id"]) if p["kind"] == "partner" else []
    return render_template("provider.html", p=public_provider(p, names))


@pages.get("/partner/apply")
def partner_apply_page():
    db = get_db()
    return render_template(
        "partner_apply.html",
        areas=[dict(r) for r in db.execute("SELECT id,name,zone FROM areas WHERE active=1 ORDER BY zone,name")],
        sizes=[dict(r) for r in db.execute("SELECT id,label,litres FROM tanker_sizes WHERE active=1 ORDER BY sort")],
        waters=[dict(r) for r in db.execute("SELECT code,name FROM water_types WHERE active=1 ORDER BY sort")])


@pages.get("/partner/login")
def partner_login_page():
    return render_template("partner_login.html")


@pages.get("/partner")
def partner_portal_page():
    from flask import redirect
    if g.get("provider") is None:
        return redirect("/partner/login")
    return render_template("partner.html", provider=g.provider)


@pages.get("/staff/marketplace")
def staff_marketplace_page():
    from flask import redirect
    if g.get("user") is None or g.user["role"] != "admin":
        return redirect("/admin/login?next=/staff/marketplace")
    return render_template("staff_marketplace.html")


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
@api.get("/providers/for-area")
def providers_for_area():
    area_id = to_int(request.args.get("area_id"))
    if not area_id:
        return jsonify(ok=True, providers=[])
    db = get_db()
    return jsonify(ok=True, providers=[
        {"id": p["id"], "name": p["name"], "is_demo": bool(p["is_demo"])} for p in partners_for_area(db, area_id)])


# --------------------------------------------------------------------------- #
# Partner onboarding + auth
# --------------------------------------------------------------------------- #
@api.post("/partner/apply")
@rate_limit("partner_apply", 5, 600)
def partner_apply():
    d = json_body()
    db = get_db()
    errors = {}
    name = clean(d.get("business_name"), 80)
    owner = clean(d.get("owner_name"), 80)
    email = clean(d.get("email"), 120).lower()
    phone = normalize_phone(d.get("phone"))
    password = str(d.get("password") or "")
    address = clean(d.get("address"), 200)
    about = clean_multiline(d.get("about"), 400)
    area_ids = sorted({to_int(x) for x in (d.get("area_ids") or []) if to_int(x)})
    size_ids = sorted({to_int(x) for x in (d.get("size_ids") or []) if to_int(x)})
    water_codes = [c for c in (d.get("water_codes") or []) if isinstance(c, str)]

    if len(name) < 3:
        errors["business_name"] = "Enter your business name."
    if len(owner) < 2:
        errors["owner_name"] = "Enter the owner or manager's name."
    if not valid_email(email):
        errors["email"] = "Enter a valid email address."
    if not phone:
        errors["phone"] = "Enter a valid 10-digit mobile number."
    if len(password) < 8 or password.isdigit() or password.isalpha():
        errors["password"] = "Use at least 8 characters mixing letters and numbers."
    elif len(password) > 72:
        errors["password"] = "Password is too long (max 72 characters)."
    if len(address) < 8:
        errors["address"] = "Enter your yard or office address in Bengaluru."
    if not d.get("accept_terms"):
        errors["accept_terms"] = "Please accept the partner terms."
    valid_areas = [r["id"] for r in db.execute(
        "SELECT id FROM areas WHERE active=1 AND id IN (%s)" % ",".join("?" * len(area_ids)), area_ids)] if area_ids else []
    if not valid_areas:
        errors["area_ids"] = "Choose at least one area you can deliver to."
    sizes = [r["label"] + " " + format(r["litres"], ",") + " L" for r in db.execute(
        "SELECT label,litres FROM tanker_sizes WHERE id IN (%s) ORDER BY litres" % ",".join("?" * len(size_ids)),
        size_ids)] if size_ids else []
    if not sizes:
        errors["size_ids"] = "Choose at least one tanker size you operate."
    waters = [r["name"] for r in db.execute(
        "SELECT name FROM water_types WHERE code IN (%s) ORDER BY sort" % ",".join("?" * len(water_codes)),
        water_codes)] if water_codes else []
    if not waters:
        errors["water_codes"] = "Choose the water types you supply."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)

    slug = slugify(name)
    n = 1
    while db.execute("SELECT 1 FROM providers WHERE slug=?", (slug,)).fetchone():
        n += 1
        slug = slugify(name) + "-" + str(n)
    try:
        with transaction(db):
            cur = db.execute(
                """INSERT INTO providers(slug,kind,name,tagline,description,phone,address,sizes_text,services_text,
                   coverage_text,status,is_demo,owner_name,owner_email,password_hash,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,'pending',0,?,?,?,?)""",
                (slug, "partner", name, "New partner awaiting approval", about, phone, address,
                 ", ".join(sizes), ", ".join(waters), "%d areas" % len(valid_areas), owner, email,
                 generate_password_hash(password), ts()))
            db.executemany("INSERT INTO provider_areas(provider_id,area_id) VALUES (?,?)",
                           [(cur.lastrowid, a) for a in valid_areas])
    except sqlite3.IntegrityError:
        raise ApiError("A partner account with this email already exists. Try logging in.", 409,
                       {"email": "Email already registered."})
    session.clear()
    session["pid"] = cur.lastrowid
    session.permanent = True
    return jsonify(ok=True, csrf=rotate_csrf()), 201


@api.post("/partner/login")
@rate_limit("partner_login", 10, 60)
def partner_login():
    d = json_body()
    email = clean(d.get("email"), 120).lower()
    db = get_db()
    p = db.execute("SELECT * FROM providers WHERE owner_email=? AND kind='partner'", (email,)).fetchone()
    ok = check_password_hash(p["password_hash"] if p and p["password_hash"] else _DUMMY, str(d.get("password") or ""))
    if not p or not ok:
        raise ApiError("Incorrect email or password.", 401)
    session.clear()
    session["pid"] = p["id"]
    session.permanent = True
    return jsonify(ok=True, csrf=rotate_csrf(), provider=me_json(p))


@api.post("/partner/logout")
def partner_logout():
    session.clear()
    return jsonify(ok=True, csrf=rotate_csrf())


@api.get("/partner/me")
@partner_required
def partner_me():
    db = get_db()
    p = g.provider
    stats = {s: db.execute("SELECT COUNT(*) FROM orders WHERE provider_id=? AND status=?", (p["id"], s)).fetchone()[0]
             for s in ("placed", "confirmed", "dispatched", "delivered", "cancelled")}
    return jsonify(ok=True, provider=me_json(p), stats=stats, areas=partner_areas(db, p["id"]))


# --------------------------------------------------------------------------- #
# Partner portal: orders + drivers
# --------------------------------------------------------------------------- #
def partner_order(db, o):
    out = svc.serialize_order(db, o, admin=True)
    for k in ("user_id", "payment_ref", "id", "driver_id"):
        out.pop(k, None)
    out["driver_id"] = o["driver_id"]
    return out


@api.get("/partner/orders")
@partner_required
@approved_required
def partner_orders():
    db = get_db()
    scope = request.args.get("scope", "open")
    where = "status IN ('placed','confirmed','dispatched')" if scope == "open" else "status IN ('delivered','cancelled')"
    found = db.execute("SELECT * FROM orders WHERE provider_id=? AND %s ORDER BY delivery_date, id DESC LIMIT 200" % where,
                       (g.provider["id"],)).fetchall()
    return jsonify(ok=True, orders=[partner_order(db, o) for o in found])


@api.patch("/partner/orders/<code>")
@partner_required
@approved_required
def partner_update_order(code):
    data = json_body()
    db = get_db()
    note = clean(data.get("note"), 200)
    now = ts()
    pid = g.provider["id"]
    with transaction(db):
        o = db.execute("SELECT * FROM orders WHERE code=? AND provider_id=?", (clean(code, 20).upper(), pid)).fetchone()
        if not o:
            raise ApiError("Order not found.", 404)
        driver_id = o["driver_id"]
        if "driver_id" in data:
            new_driver = to_int(data.get("driver_id"))
            if new_driver is None:
                driver_id = None
            else:
                d = db.execute("SELECT id FROM drivers WHERE id=? AND active=1 AND provider_id=?", (new_driver, pid)).fetchone()
                if not d:
                    raise ApiError("Choose one of your own active drivers.", 422, {"driver_id": "Choose an active driver."})
                driver_id = new_driver
            if o["status"] in ("delivered", "cancelled") and driver_id != o["driver_id"]:
                raise ApiError("Closed orders cannot be reassigned.", 409)
        status = o["status"]
        new_status = clean(data.get("status"), 20)
        if new_status and new_status != status:
            if new_status not in svc.TRANSITIONS.get(status, set()):
                raise ApiError("An order that is %s cannot move to %s." % (status, new_status), 409)
            if new_status == "dispatched" and not driver_id:
                raise ApiError("Assign a driver before dispatching.", 422, {"driver_id": "Assign a driver first."})
            status = new_status
        pay = o["payment_status"]
        if status != o["status"]:
            if status == "delivered" and pay == "unpaid":
                pay = "paid"
            if status == "cancelled" and pay == "paid":
                pay = "refund_pending"
        db.execute("UPDATE orders SET status=?, driver_id=?, payment_status=?, updated_at=? WHERE id=?",
                   (status, driver_id, pay, now, o["id"]))
        who = g.provider["name"]
        if status != o["status"]:
            db.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                       (o["id"], status, note or ("By " + who), now))
        elif driver_id != o["driver_id"] and driver_id:
            drv = db.execute("SELECT name FROM drivers WHERE id=?", (driver_id,)).fetchone()
            db.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                       (o["id"], o["status"], "Driver assigned: " + drv["name"], now))
    o2 = db.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
    if o2["status"] != o["status"]:
        notify.status_changed(o2, svc.STATUS_LABELS[o2["status"]])
    return jsonify(ok=True, order=partner_order(db, o2))


@api.get("/partner/drivers")
@partner_required
def partner_drivers():
    db = get_db()
    return jsonify(ok=True, drivers=[dict(r) for r in db.execute(
        "SELECT id,name,phone,vehicle_no,capacity_litres,active FROM drivers WHERE provider_id=? ORDER BY active DESC,name",
        (g.provider["id"],))])


@api.post("/partner/drivers")
@partner_required
def partner_add_driver():
    d = json_body()
    name = clean(d.get("name"), 60)
    phone = normalize_phone(d.get("phone"))
    vehicle = clean(d.get("vehicle_no"), 20).upper()
    cap = to_int(d.get("capacity_litres"))
    errors = {}
    if len(name) < 2:
        errors["name"] = "Enter the driver's name."
    if not phone:
        errors["phone"] = "Enter a valid 10-digit mobile number."
    if len(vehicle) < 4:
        errors["vehicle_no"] = "Enter the vehicle number."
    if not cap or cap < 1000 or cap > 30000:
        errors["capacity_litres"] = "Enter capacity between 1,000 and 30,000 litres."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    db = get_db()
    cur = db.execute("INSERT INTO drivers(name,phone,vehicle_no,capacity_litres,provider_id) VALUES (?,?,?,?,?)",
                     (name, phone, vehicle, cap, g.provider["id"]))
    return jsonify(ok=True, id=cur.lastrowid), 201


@api.patch("/partner/drivers/<int:driver_id>")
@partner_required
def partner_toggle_driver(driver_id):
    d = json_body()
    db = get_db()
    row = db.execute("SELECT id FROM drivers WHERE id=? AND provider_id=?", (driver_id, g.provider["id"])).fetchone()
    if not row:
        raise ApiError("Driver not found.", 404)
    db.execute("UPDATE drivers SET active=? WHERE id=?", (1 if d.get("active") else 0, driver_id))
    return jsonify(ok=True)


# --------------------------------------------------------------------------- #
# Staff approvals (separate from the admin dashboard files)
# --------------------------------------------------------------------------- #
@api.get("/staff/providers")
@admin_required_api
def staff_providers():
    db = get_db()
    out = []
    for p in db.execute("SELECT * FROM providers ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, kind, name"):
        item = public_provider(p, partner_areas(db, p["id"]) if p["kind"] == "partner" else [])
        item.update(status=p["status"], owner_name=p["owner_name"], owner_email=p["owner_email"],
                    created_at=p["created_at"],
                    open_orders=db.execute("SELECT COUNT(*) FROM orders WHERE provider_id=? AND status IN ('placed','confirmed','dispatched')",
                                           (p["id"],)).fetchone()[0],
                    total_orders=db.execute("SELECT COUNT(*) FROM orders WHERE provider_id=?", (p["id"],)).fetchone()[0])
        out.append(item)
    return jsonify(ok=True, providers=out)


@api.post("/staff/listings")
@admin_required_api
def staff_add_listing():
    d = json_body()
    name = clean(d.get("name"), 80)
    kind = clean(d.get("kind"), 20)
    if len(name) < 3 or kind not in ("independent", "platform", "utility"):
        raise ApiError("Enter a name and choose a type.", 422)
    website = clean(d.get("website"), 200)
    source = clean(d.get("source_url"), 300)
    for u in (website, source):
        if u and not u.startswith(("http://", "https://")):
            raise ApiError("Links must start with http:// or https://", 422)
    db = get_db()
    slug = slugify(name)
    n = 1
    while db.execute("SELECT 1 FROM providers WHERE slug=?", (slug,)).fetchone():
        n += 1
        slug = slugify(name) + "-" + str(n)
    db.execute("""INSERT INTO providers(slug,kind,name,tagline,description,phone,website,address,coverage_text,source_url,
                  verified_on,status,is_demo,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'approved',0,?)""",
               (slug, kind, name, clean(d.get("tagline"), 120), clean_multiline(d.get("description"), 400),
                clean(d.get("phone"), 40) or None, website or None, clean(d.get("address"), 200) or None,
                clean(d.get("coverage"), 200), source or None, ts()[:10], ts()))
    return jsonify(ok=True, slug=slug), 201


def _places_search(query):
    import json, os, urllib.request
    key = os.environ.get("TANKERX_GOOGLE_PLACES_KEY")
    if not key:
        raise ApiError("Google Places key is not set on the server (TANKERX_GOOGLE_PLACES_KEY).", 503)
    req = urllib.request.Request(
        "https://places.googleapis.com/v1/places:searchText",
        data=json.dumps({"textQuery": query, "pageSize": 20}).encode(),
        headers={"Content-Type": "application/json", "X-Goog-Api-Key": key,
                 "X-Goog-FieldMask": "places.displayName,places.formattedAddress,places.nationalPhoneNumber,"
                                     "places.websiteUri,places.googleMapsUri,places.businessStatus"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=10)).get("places", [])
    except Exception as e:
        raise ApiError("Google Places request failed: %s" % str(e)[:120], 502)


@api.post("/staff/import-places")
@admin_required_api
def staff_import_places():
    q = clean(json_body().get("query"), 80) or "water tanker supplier"
    db = get_db()
    added = 0
    for p in _places_search(q + " Bengaluru"):
        if p.get("businessStatus", "OPERATIONAL") != "OPERATIONAL":
            continue
        name = clean((p.get("displayName") or {}).get("text"), 80)
        src = p.get("googleMapsUri")
        if len(name) < 3 or not src or db.execute("SELECT 1 FROM providers WHERE source_url=?", (src,)).fetchone():
            continue
        slug = slugify(name)
        n = 1
        while db.execute("SELECT 1 FROM providers WHERE slug=?", (slug,)).fetchone():
            n += 1
            slug = slugify(name) + "-" + str(n)
        db.execute("""INSERT INTO providers(slug,kind,name,tagline,description,phone,website,address,coverage_text,
                      source_url,verified_on,status,is_demo,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'approved',0,?)""",
                   (slug, "independent", name, "Found on Google Maps", "Public Google Maps listing. Not a TankerX partner.",
                    p.get("nationalPhoneNumber"), p.get("websiteUri"), clean(p.get("formattedAddress"), 200),
                    "Bengaluru", src, ts()[:10], ts()))
        added += 1
    return jsonify(ok=True, added=added)


@api.get("/staff/notifications")
@admin_required_api
def staff_notifications():
    import os
    rows = get_db().execute("SELECT id,channel,to_addr,subject,status,error,created_at FROM notifications "
                            "ORDER BY id DESC LIMIT 30").fetchall()
    cfg = {"email_configured": bool(os.environ.get("TANKERX_SMTP_USER") and os.environ.get("TANKERX_SMTP_PASSWORD")),
           "whatsapp_configured": bool(os.environ.get("TANKERX_WHATSAPP_TOKEN") and os.environ.get("TANKERX_WHATSAPP_PHONE_ID"))}
    return jsonify(ok=True, config=cfg, notifications=[dict(r) for r in rows])


@api.post("/staff/test-email")
@admin_required_api
def staff_test_email():
    db = get_db()
    to = notify._env("ADMIN_EMAIL_TO", notify.ADMIN_EMAIL)
    notify.send_email(db, to, "TankerX test email", "If you can read this, email sending works.")
    row = db.execute("SELECT status,error FROM notifications ORDER BY id DESC LIMIT 1").fetchone()
    return jsonify(ok=True, to=to, status=row["status"], error=row["error"])


@api.patch("/staff/providers/<int:pid>")
@admin_required_api
def staff_update_provider(pid):
    d = json_body()
    status = clean(d.get("status"), 20)
    if status not in ("approved", "rejected", "suspended", "pending"):
        raise ApiError("Invalid status.", 422)
    db = get_db()
    p = db.execute("SELECT * FROM providers WHERE id=?", (pid,)).fetchone()
    if not p:
        raise ApiError("Provider not found.", 404)
    if status == "approved" and p["kind"] == "partner" and not db.execute(
            "SELECT 1 FROM provider_areas WHERE provider_id=?", (pid,)).fetchone():
        raise ApiError("This partner has no service areas.", 422)
    db.execute("UPDATE providers SET status=? WHERE id=?", (status, pid))
    return jsonify(ok=True)

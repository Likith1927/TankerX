"""Admin API: dashboard, order management, drivers, pricing, areas, messages, customers."""
from datetime import timedelta

from flask import Blueprint, jsonify, request

from . import services as svc
from .db import get_db, transaction
from .utils import (ApiError, admin_required_api, clean, json_body, normalize_phone, now_ist,
                    parse_date, to_int, ts)

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


@bp.before_request
@admin_required_api
def _guard():
    return None


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def flag(value):
    return 1 if value in (True, 1, "1", "true", "True") else 0


# --------------------------------------------------------------------------- #
# Dashboard
# --------------------------------------------------------------------------- #
@bp.get("/stats")
def stats():
    db = get_db()
    today = now_ist().date()
    t = today.isoformat()
    month_start = today.replace(day=1).isoformat()
    one = lambda sql, args=(): db.execute(sql, args).fetchone()[0]

    days = []
    for i in range(6, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        r = db.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(total),0) s FROM orders WHERE delivery_date=? AND status!='cancelled'",
            (d,)).fetchone()
        days.append({"date": d, "orders": r["c"], "revenue": r["s"]})

    month_total = one("SELECT COUNT(*) FROM orders WHERE delivery_date>=? AND delivery_date<=?", (month_start, t))
    month_cancelled = one(
        "SELECT COUNT(*) FROM orders WHERE delivery_date>=? AND delivery_date<=? AND status='cancelled'",
        (month_start, t))
    return jsonify(
        ok=True,
        today_orders=one("SELECT COUNT(*) FROM orders WHERE delivery_date=? AND status!='cancelled'", (t,)),
        awaiting_confirmation=one("SELECT COUNT(*) FROM orders WHERE status='placed'"),
        out_for_delivery=one("SELECT COUNT(*) FROM orders WHERE status='dispatched'"),
        delivered_today=one("SELECT COUNT(*) FROM orders WHERE status='delivered' AND delivery_date=?", (t,)),
        revenue_month=one(
            "SELECT COALESCE(SUM(total),0) FROM orders WHERE status='delivered' AND delivery_date>=?", (month_start,)),
        litres_month=one(
            "SELECT COALESCE(SUM(litres*quantity),0) FROM orders WHERE status='delivered' AND delivery_date>=?",
            (month_start,)),
        cancel_rate=round(100.0 * month_cancelled / month_total, 1) if month_total else 0,
        unread_messages=one("SELECT COUNT(*) FROM contact_messages WHERE handled=0"),
        by_status=rows(db.execute("SELECT status, COUNT(*) AS count FROM orders GROUP BY status")),
        last_7_days=days,
        top_areas=rows(db.execute(
            "SELECT area_name AS name, COUNT(*) AS count FROM orders WHERE status!='cancelled' "
            "GROUP BY area_name ORDER BY count DESC, name LIMIT 5")),
    )


# --------------------------------------------------------------------------- #
# Orders
# --------------------------------------------------------------------------- #
@bp.get("/orders")
def list_orders():
    db = get_db()
    where, args = [], []
    status = clean(request.args.get("status"), 20)
    if status in svc.STATUS_LABELS:
        where.append("o.status=?")
        args.append(status)
    date_str = clean(request.args.get("date"), 10)
    if date_str and parse_date(date_str):
        where.append("o.delivery_date=?")
        args.append(date_str)
    q = clean(request.args.get("q"), 60)
    if q:
        like = "%" + q.replace("%", "").replace("_", "") + "%"
        where.append("(o.code LIKE ? OR o.customer_name LIKE ? OR o.phone LIKE ? OR o.area_name LIKE ?)")
        args += [like, like, like, like]
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    page = max(to_int(request.args.get("page"), 1), 1)
    per_page = 20
    total = db.execute("SELECT COUNT(*) FROM orders o " + clause, args).fetchone()[0]
    found = db.execute(
        "SELECT o.*, d.name AS driver_name FROM orders o LEFT JOIN drivers d ON d.id=o.driver_id "
        + clause + " ORDER BY o.delivery_date DESC, o.id DESC LIMIT ? OFFSET ?",
        args + [per_page, (page - 1) * per_page]).fetchall()
    out = []
    for o in found:
        out.append({
            "code": o["code"], "customer_name": o["customer_name"], "phone": o["phone"],
            "area_name": o["area_name"], "size_label": o["size_label"], "litres": o["litres"],
            "water_name": o["water_name"], "quantity": o["quantity"], "delivery_date": o["delivery_date"],
            "slot_label": o["slot_label"], "total": o["total"], "status": o["status"],
            "status_label": svc.STATUS_LABELS[o["status"]], "payment_status": o["payment_status"],
            "payment_method": o["payment_method"], "driver_name": o["driver_name"],
            "is_express": bool(o["is_express"]),
        })
    return jsonify(ok=True, orders=out, total=total, page=page, per_page=per_page)


@bp.get("/orders/<code>")
def get_order(code):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE code=?", (clean(code, 20).upper(),)).fetchone()
    if not o:
        raise ApiError("Order not found.", 404)
    return jsonify(ok=True, order=svc.serialize_order(db, o, admin=True))


@bp.patch("/orders/<code>")
def update_order(code):
    data = json_body()
    db = get_db()
    note = clean(data.get("note"), 200)
    now = ts()
    with transaction(db):
        o = db.execute("SELECT * FROM orders WHERE code=?", (clean(code, 20).upper(),)).fetchone()
        if not o:
            raise ApiError("Order not found.", 404)

        driver_id = o["driver_id"]
        if "driver_id" in data:
            new_driver = to_int(data.get("driver_id"))
            if new_driver is None:
                driver_id = None
            else:
                d = db.execute("SELECT id FROM drivers WHERE id=? AND active=1", (new_driver,)).fetchone()
                if not d:
                    raise ApiError("That driver is not available.", 422, {"driver_id": "Choose an active driver."})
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

        pay_status = o["payment_status"]
        if "payment_status" in data:
            ps = clean(data.get("payment_status"), 20)
            if ps not in ("unpaid", "paid", "refund_pending", "refunded"):
                raise ApiError("Invalid payment status.", 422)
            pay_status = ps
        if status != o["status"]:
            if status == "delivered" and pay_status == "unpaid":
                pay_status = "paid"  # cash / UPI collected by the driver on delivery
            if status == "cancelled" and pay_status == "paid":
                pay_status = "refund_pending"

        db.execute("UPDATE orders SET status=?, driver_id=?, payment_status=?, updated_at=? WHERE id=?",
                   (status, driver_id, pay_status, now, o["id"]))
        if status != o["status"]:
            db.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                       (o["id"], status, note or None, now))
        elif driver_id != o["driver_id"] and driver_id:
            drv = db.execute("SELECT name FROM drivers WHERE id=?", (driver_id,)).fetchone()
            db.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                       (o["id"], o["status"], "Driver assigned: " + drv["name"], now))
    o = db.execute("SELECT * FROM orders WHERE code=?", (clean(code, 20).upper(),)).fetchone()
    return jsonify(ok=True, order=svc.serialize_order(db, o, admin=True))


# --------------------------------------------------------------------------- #
# Drivers
# --------------------------------------------------------------------------- #
def _driver_fields(data):
    name = clean(data.get("name"), 80)
    phone = clean(data.get("phone"), 20)
    vehicle = clean(data.get("vehicle_no"), 20).upper()
    cap = to_int(data.get("capacity_litres"))
    errors = {}
    if len(name) < 2:
        errors["name"] = "Enter the driver's name."
    if not normalize_phone(phone):
        errors["phone"] = "Enter a valid 10-digit mobile number."
    if len(vehicle) < 6:
        errors["vehicle_no"] = "Enter the vehicle registration number."
    if not cap or cap < 500 or cap > 30000:
        errors["capacity_litres"] = "Enter the tank capacity in litres."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    return name, normalize_phone(phone), vehicle, cap


@bp.get("/drivers")
def list_drivers():
    db = get_db()
    return jsonify(ok=True, drivers=rows(db.execute(
        "SELECT d.*, (SELECT COUNT(*) FROM orders o WHERE o.driver_id=d.id AND o.status='dispatched') AS active_trips "
        "FROM drivers d ORDER BY d.active DESC, d.name")))


@bp.post("/drivers")
def add_driver():
    name, phone, vehicle, cap = _driver_fields(json_body())
    db = get_db()
    cur = db.execute("INSERT INTO drivers(name,phone,vehicle_no,capacity_litres) VALUES (?,?,?,?)",
                     (name, phone, vehicle, cap))
    return jsonify(ok=True, id=cur.lastrowid), 201


@bp.patch("/drivers/<int:driver_id>")
def update_driver(driver_id):
    data = json_body()
    db = get_db()
    d = db.execute("SELECT * FROM drivers WHERE id=?", (driver_id,)).fetchone()
    if not d:
        raise ApiError("Driver not found.", 404)
    if set(data) == {"active"}:
        db.execute("UPDATE drivers SET active=? WHERE id=?", (flag(data["active"]), driver_id))
    else:
        merged = {**dict(d), **data}
        name, phone, vehicle, cap = _driver_fields(merged)
        db.execute("UPDATE drivers SET name=?, phone=?, vehicle_no=?, capacity_litres=?, active=? WHERE id=?",
                   (name, phone, vehicle, cap, flag(merged.get("active", d["active"])), driver_id))
    return jsonify(ok=True)


# --------------------------------------------------------------------------- #
# Pricing catalogue: sizes, water types, slots
# --------------------------------------------------------------------------- #
@bp.get("/catalogue")
def catalogue():
    db = get_db()
    return jsonify(
        ok=True,
        sizes=rows(db.execute("SELECT * FROM tanker_sizes ORDER BY sort, litres")),
        water_types=rows(db.execute("SELECT * FROM water_types ORDER BY sort")),
        slots=rows(db.execute("SELECT * FROM slots ORDER BY is_express, start_hour")),
    )


@bp.post("/sizes")
def add_size():
    data = json_body()
    label = clean(data.get("label"), 30)
    litres = to_int(data.get("litres"))
    price = to_int(data.get("base_price"))
    errors = {}
    if len(label) < 2:
        errors["label"] = "Enter a name."
    if not litres or litres < 500 or litres > 30000:
        errors["litres"] = "Enter litres between 500 and 30,000."
    if price is None or price < 1 or price > 100000:
        errors["base_price"] = "Enter a price in rupees."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    db = get_db()
    if db.execute("SELECT 1 FROM tanker_sizes WHERE litres=?", (litres,)).fetchone():
        raise ApiError("A tanker with that capacity already exists.", 409, {"litres": "Already exists."})
    nxt = db.execute("SELECT COALESCE(MAX(sort),0)+1 FROM tanker_sizes").fetchone()[0]
    db.execute("INSERT INTO tanker_sizes(label,litres,base_price,blurb,sort) VALUES (?,?,?,?,?)",
               (label, litres, price, clean(data.get("blurb"), 120), nxt))
    return jsonify(ok=True), 201


@bp.patch("/sizes/<int:size_id>")
def update_size(size_id):
    data = json_body()
    db = get_db()
    s = db.execute("SELECT * FROM tanker_sizes WHERE id=?", (size_id,)).fetchone()
    if not s:
        raise ApiError("Tanker size not found.", 404)
    price = to_int(data["base_price"]) if "base_price" in data else s["base_price"]
    if price is None or not 1 <= price <= 100000:
        raise ApiError("Enter a price between ₹1 and ₹1,00,000.", 422, {"base_price": "Invalid price."})
    label = clean(data.get("label"), 30) if "label" in data else s["label"]
    blurb = clean(data.get("blurb"), 120) if "blurb" in data else s["blurb"]
    active = flag(data["active"]) if "active" in data else s["active"]
    if len(label) < 2:
        raise ApiError("Enter a name.", 422, {"label": "Enter a name."})
    db.execute("UPDATE tanker_sizes SET label=?, base_price=?, blurb=?, active=? WHERE id=?",
               (label, price, blurb, active, size_id))
    return jsonify(ok=True)


@bp.patch("/water-types/<int:wid>")
def update_water(wid):
    data = json_body()
    db = get_db()
    w = db.execute("SELECT * FROM water_types WHERE id=?", (wid,)).fetchone()
    if not w:
        raise ApiError("Water type not found.", 404)
    try:
        mult = float(data["multiplier"]) if "multiplier" in data else w["multiplier"]
    except (TypeError, ValueError):
        mult = 0
    if not 0.1 <= mult <= 10:
        raise ApiError("Multiplier must be between 0.1 and 10.", 422, {"multiplier": "Invalid multiplier."})
    active = flag(data["active"]) if "active" in data else w["active"]
    desc = clean(data.get("description"), 200) if "description" in data else w["description"]
    db.execute("UPDATE water_types SET multiplier=?, active=?, description=? WHERE id=?",
               (round(mult, 2), active, desc, wid))
    return jsonify(ok=True)


@bp.patch("/slots/<int:slot_id>")
def update_slot(slot_id):
    data = json_body()
    db = get_db()
    s = db.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone()
    if not s:
        raise ApiError("Slot not found.", 404)
    cap = to_int(data["capacity"]) if "capacity" in data else s["capacity"]
    sur = to_int(data["surcharge"]) if "surcharge" in data else s["surcharge"]
    if cap is None or not 0 <= cap <= 500:
        raise ApiError("Capacity must be between 0 and 500.", 422, {"capacity": "Invalid capacity."})
    if sur is None or not 0 <= sur <= 5000:
        raise ApiError("Surcharge must be between ₹0 and ₹5,000.", 422, {"surcharge": "Invalid surcharge."})
    active = flag(data["active"]) if "active" in data else s["active"]
    db.execute("UPDATE slots SET capacity=?, surcharge=?, active=? WHERE id=?", (cap, sur, active, slot_id))
    return jsonify(ok=True)


# --------------------------------------------------------------------------- #
# Service areas
# --------------------------------------------------------------------------- #
@bp.get("/areas")
def list_areas():
    db = get_db()
    return jsonify(ok=True, areas=rows(db.execute("SELECT * FROM areas ORDER BY zone, name")))


@bp.post("/areas")
def add_area():
    data = json_body()
    name = clean(data.get("name"), 60)
    zone = clean(data.get("zone"), 30)
    sur = to_int(data.get("surcharge"), 0)
    errors = {}
    if len(name) < 3:
        errors["name"] = "Enter the area name."
    if len(zone) < 2:
        errors["zone"] = "Enter a zone (e.g. South)."
    if sur is None or not 0 <= sur <= 5000:
        errors["surcharge"] = "Enter a surcharge between 0 and 5000."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    db = get_db()
    if db.execute("SELECT 1 FROM areas WHERE name=? COLLATE NOCASE", (name,)).fetchone():
        raise ApiError("That area already exists.", 409, {"name": "Already exists."})
    db.execute("INSERT INTO areas(name,zone,surcharge) VALUES (?,?,?)", (name, zone, sur))
    return jsonify(ok=True), 201


@bp.patch("/areas/<int:area_id>")
def update_area(area_id):
    data = json_body()
    db = get_db()
    a = db.execute("SELECT * FROM areas WHERE id=?", (area_id,)).fetchone()
    if not a:
        raise ApiError("Area not found.", 404)
    sur = to_int(data["surcharge"]) if "surcharge" in data else a["surcharge"]
    if sur is None or not 0 <= sur <= 5000:
        raise ApiError("Surcharge must be between ₹0 and ₹5,000.", 422, {"surcharge": "Invalid surcharge."})
    active = flag(data["active"]) if "active" in data else a["active"]
    db.execute("UPDATE areas SET surcharge=?, active=? WHERE id=?", (sur, active, area_id))
    return jsonify(ok=True)


# --------------------------------------------------------------------------- #
# Messages and customers
# --------------------------------------------------------------------------- #
@bp.get("/messages")
def list_messages():
    db = get_db()
    return jsonify(ok=True, messages=rows(db.execute(
        "SELECT * FROM contact_messages ORDER BY handled, id DESC LIMIT 200")))


@bp.patch("/messages/<int:mid>")
def update_message(mid):
    data = json_body()
    db = get_db()
    db.execute("UPDATE contact_messages SET handled=? WHERE id=?", (flag(data.get("handled")), mid))
    return jsonify(ok=True)


@bp.get("/customers")
def list_customers():
    db = get_db()
    return jsonify(ok=True, customers=rows(db.execute(
        "SELECT u.id, u.name, u.email, u.phone, u.created_at, COUNT(o.id) AS orders, "
        "COALESCE(SUM(CASE WHEN o.status='delivered' THEN o.total END),0) AS spent "
        "FROM users u LEFT JOIN orders o ON o.user_id=u.id WHERE u.role='customer' "
        "GROUP BY u.id ORDER BY u.id DESC LIMIT 300")))

"""Public API: catalogue, quotes, ordering, tracking, cancellation, contact form."""
import secrets

from flask import Blueprint, g, jsonify, request

from . import services as svc
from .db import get_db, transaction
from . import notify
from .marketplace import pick_partner
from .utils import (ApiError, clean, clean_multiline, json_body, login_required_api,
                    normalize_phone, now_ist, parse_date, rate_limit, to_int, ts,
                    valid_email, valid_pincode, PINCODE_MAX, PINCODE_MIN)

bp = Blueprint("orders", __name__, url_prefix="/api")

CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


@bp.get("/config")
def config():
    db = get_db()
    sizes = rows(db.execute(
        "SELECT id,label,litres,base_price,blurb FROM tanker_sizes WHERE active=1 ORDER BY sort,litres"))
    waters = rows(db.execute(
        "SELECT id,code,name,description,multiplier,max_litres FROM water_types WHERE active=1 ORDER BY sort"))
    matrix = {
        s["id"]: {
            w["id"]: (None if w["max_litres"] and s["litres"] > w["max_litres"]
                      else svc.unit_price(s["base_price"], w["multiplier"]))
            for w in waters
        } for s in sizes
    }
    return jsonify(
        ok=True,
        sizes=sizes,
        water_types=waters,
        price_matrix=matrix,
        areas=rows(db.execute(
            "SELECT id,name,zone,surcharge FROM areas WHERE active=1 ORDER BY zone, name")),
        payment_methods=svc.PAYMENT_METHODS,
        max_quantity=svc.MAX_QUANTITY,
        advance_days=svc.ADVANCE_DAYS,
        pincode_range=[PINCODE_MIN, PINCODE_MAX],
        today=now_ist().date().isoformat(),
    )


@bp.get("/slots")
def slots():
    db = get_db()
    date_str = request.args.get("date", "")
    return jsonify(ok=True, date=date_str, slots=svc.slots_for_date(db, date_str))


@bp.post("/quote")
@rate_limit("quote", 120, 60)
def quote():
    data = json_body()
    db = get_db()
    breakdown, size, water, area, slot = svc.price_order(
        db, to_int(data.get("size_id")), to_int(data.get("water_type_id")),
        to_int(data.get("quantity"), 1), to_int(data.get("area_id")), to_int(data.get("slot_id")))
    return jsonify(ok=True, quote=breakdown)


def new_order_code(db):
    prefix = "TX" + now_ist().strftime("%y%m%d") + "-"
    for _ in range(10):
        code = prefix + "".join(secrets.choice(CODE_ALPHABET) for _ in range(5))
        if not db.execute("SELECT 1 FROM orders WHERE code=?", (code,)).fetchone():
            return code
    raise ApiError("Could not generate an order number. Please try again.", 500)


@bp.post("/orders")
@rate_limit("create_order", 12, 60)
def create_order():
    data = json_body()
    db = get_db()
    errors = {}

    name = clean(data.get("customer_name"), 80)
    phone = normalize_phone(data.get("phone"))
    email = clean(data.get("email"), 120).lower()
    address = clean(data.get("address_line"), 200)
    landmark = clean(data.get("landmark"), 120)
    pincode = clean(data.get("pincode"), 6)
    notes = clean_multiline(data.get("notes"), 300)
    payment = clean(data.get("payment_method"), 30)
    date_str = clean(data.get("delivery_date"), 10)

    if len(name) < 2:
        errors["customer_name"] = "Enter your full name."
    if not phone:
        errors["phone"] = "Enter a valid 10-digit mobile number."
    if email and not valid_email(email):
        errors["email"] = "Enter a valid email address or leave it blank."
    if len(address) < 8:
        errors["address_line"] = "Enter your full delivery address (house/flat, street)."
    if not valid_pincode(pincode):
        errors["pincode"] = "We deliver within Bengaluru only (pincodes %d–%d)." % (PINCODE_MIN, PINCODE_MAX)
    if payment not in svc.PAYMENT_CODES:
        errors["payment_method"] = "Choose a payment method."
    if not data.get("accept_terms"):
        errors["accept_terms"] = "Please accept the terms to continue."
    d = parse_date(date_str)
    if not d:
        errors["delivery_date"] = "Choose a delivery date."

    try:
        breakdown, size, water, area, slot = svc.price_order(
            db, to_int(data.get("size_id")), to_int(data.get("water_type_id")),
            to_int(data.get("quantity")), to_int(data.get("area_id")), to_int(data.get("slot_id")))
    except ApiError as e:
        errors.update(e.errors)
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    if not area:
        errors["area_id"] = "Select your area."
    if not slot:
        errors["slot_id"] = "Select a delivery slot."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)

    today = now_ist().date()
    if d < today or (d - today).days > svc.ADVANCE_DAYS:
        raise ApiError("Please fix the highlighted fields.", 422,
                       {"delivery_date": "Choose a date within the next %d days." % svc.ADVANCE_DAYS})

    quantity = breakdown["quantity"]
    now = ts()
    with transaction(db):
        booked = svc.booked_count(db, d.isoformat(), slot["id"])
        state = svc.slot_state(slot, d, booked)
        if not state["available"]:
            raise ApiError("That slot is no longer available (%s). Please pick another." % state["reason"].lower(),
                           409, {"slot_id": state["reason"]})
        if state["remaining"] < quantity:
            raise ApiError("Only %d tanker(s) left in that slot. Reduce the quantity or pick another slot."
                           % state["remaining"], 409, {"slot_id": "Not enough capacity left."})

        pay_status, pay_ref = "unpaid", None
        if payment == "online_demo":
            pay_status, pay_ref = "paid", "DEMO-" + secrets.token_hex(4).upper()

        # marketplace routing: customer's chosen partner, else least-busy partner serving the area
        provider_id = provider_name = None
        wanted = to_int(data.get("provider_id"))
        if wanted:
            prov = db.execute(
                "SELECT p.id, p.name FROM providers p JOIN provider_areas pa ON pa.provider_id=p.id "
                "WHERE p.id=? AND pa.area_id=? AND p.kind='partner' AND p.status='approved'",
                (wanted, area["id"])).fetchone()
            if not prov:
                raise ApiError("Please fix the highlighted fields.", 422,
                               {"provider_id": "That provider does not deliver to your area. Choose another."})
        else:
            prov = pick_partner(db, area["id"])
        if prov:
            provider_id, provider_name = prov["id"], prov["name"]

        code = new_order_code(db)
        cur = db.execute(
            """INSERT INTO orders(code,user_id,customer_name,phone,email,address_line,landmark,area_id,area_name,zone,
               pincode,size_id,size_label,litres,water_type_id,water_name,quantity,delivery_date,slot_id,slot_label,
               is_express,unit_price,subtotal,zone_surcharge,slot_surcharge,total,payment_method,payment_status,
               payment_ref,status,driver_id,notes,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, g.user["id"] if g.user else None, name, phone, email or None, address, landmark or None,
             area["id"], area["name"], area["zone"], pincode, size["id"], size["label"], size["litres"],
             water["id"], water["name"], quantity, d.isoformat(), slot["id"], slot["label"],
             slot["is_express"], breakdown["unit_price"], breakdown["subtotal"], breakdown["zone_surcharge"],
             breakdown["slot_surcharge"], breakdown["total"], payment, pay_status, pay_ref, "placed", None,
             notes or None, now, now))
        db.execute("UPDATE orders SET provider_id=?, provider_name=? WHERE id=?",
                   (provider_id, provider_name, cur.lastrowid))
        db.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                   (cur.lastrowid, "placed",
                    "Order received" + (" and sent to " + provider_name if provider_name else ""), now))

    order = db.execute("SELECT * FROM orders WHERE id=?", (cur.lastrowid,)).fetchone()
    notify.order_placed(order)
    return jsonify(ok=True, order=svc.serialize_order(db, order)), 201


@bp.post("/orders/lookup")
@rate_limit("lookup", 20, 60)
def lookup_order():
    data = json_body()
    code = clean(data.get("code"), 20).upper()
    phone = normalize_phone(data.get("phone"))
    if not code or not phone:
        raise ApiError("Enter your order number and the mobile number used for the order.", 422,
                       {"code": "" if code else "Enter your order number.",
                        "phone": "" if phone else "Enter a valid 10-digit mobile number."})
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE code=? AND phone=?", (code, phone)).fetchone()
    if not order:
        raise ApiError("We could not find an order with those details. Check the number and try again.", 404)
    return jsonify(ok=True, order=svc.serialize_order(db, order))


@bp.get("/me/orders")
@login_required_api
def my_orders():
    db = get_db()
    found = db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 100", (g.user["id"],)).fetchall()
    return jsonify(ok=True, orders=[svc.serialize_order(db, o) for o in found])


@bp.post("/orders/<code>/cancel")
@rate_limit("cancel", 15, 60)
def cancel_order(code):
    data = json_body()
    db = get_db()
    code = clean(code, 20).upper()
    order = db.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    allowed = False
    if order:
        if g.user and order["user_id"] == g.user["id"]:
            allowed = True
        else:
            phone = normalize_phone(data.get("phone"))
            allowed = bool(phone) and phone == order["phone"]
    if not order or not allowed:
        raise ApiError("We could not find that order.", 404)
    reason = clean(data.get("reason"), 200) or "Cancelled by customer"
    now = ts()
    with transaction(db):
        current = db.execute("SELECT status, payment_status FROM orders WHERE id=?", (order["id"],)).fetchone()
        if current["status"] not in svc.CUSTOMER_CANCELLABLE:
            raise ApiError("This order is already %s and can no longer be cancelled online. "
                           "Please call us." % svc.STATUS_LABELS[current["status"]].lower(), 409)
        pay = "refund_pending" if current["payment_status"] == "paid" else current["payment_status"]
        db.execute("UPDATE orders SET status='cancelled', payment_status=?, updated_at=? WHERE id=?",
                   (pay, now, order["id"]))
        db.execute("INSERT INTO order_events(order_id,status,note,created_at) VALUES (?,?,?,?)",
                   (order["id"], "cancelled", reason, now))
    order = db.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
    return jsonify(ok=True, order=svc.serialize_order(db, order))


@bp.post("/contact")
@rate_limit("contact", 5, 60)
def contact():
    data = json_body()
    errors = {}
    name = clean(data.get("name"), 80)
    email = clean(data.get("email"), 120).lower()
    phone_raw = clean(data.get("phone"), 20)
    phone = normalize_phone(phone_raw) if phone_raw else None
    message = clean_multiline(data.get("message"), 1000)
    topic = clean(data.get("topic"), 20)
    if topic not in ("general", "bulk", "complaint", "partner"):
        topic = "general"
    if len(name) < 2:
        errors["name"] = "Enter your name."
    if not email and not phone:
        errors["email"] = "Provide an email or phone so we can reply."
    if email and not valid_email(email):
        errors["email"] = "Enter a valid email address."
    if phone_raw and not phone:
        errors["phone"] = "Enter a valid 10-digit mobile number."
    if len(message) < 10:
        errors["message"] = "Tell us a little more (at least 10 characters)."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    db = get_db()
    db.execute("INSERT INTO contact_messages(name,email,phone,topic,message,created_at) VALUES (?,?,?,?,?,?)",
               (name, email or None, phone, topic, message, ts()))
    return jsonify(ok=True, message="Thanks! Our team will get back to you shortly."), 201

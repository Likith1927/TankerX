"""Business logic shared by the public and admin APIs."""
from datetime import timedelta

from .utils import ApiError, now_ist, parse_date, to_int

MAX_QUANTITY = 3          # tankers per order
ADVANCE_DAYS = 7          # how far ahead customers can book
LEAD_MINUTES = 120        # minimum notice for same-day scheduled slots

PAYMENT_METHODS = [
    {"code": "cod", "label": "Cash on delivery",
     "hint": "Pay the driver in cash when the tanker arrives."},
    {"code": "upi_on_delivery", "label": "UPI on delivery",
     "hint": "Scan the driver's QR code and pay once water is delivered."},
    {"code": "online_demo", "label": "Pay online (demo gateway)",
     "hint": "Simulated checkout for testing. No real money moves."},
]
PAYMENT_CODES = {p["code"] for p in PAYMENT_METHODS}

STATUS_LABELS = {
    "placed": "Order placed",
    "confirmed": "Confirmed",
    "dispatched": "Out for delivery",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
}
# status -> statuses an admin may move it to
TRANSITIONS = {
    "placed": {"confirmed", "cancelled"},
    "confirmed": {"dispatched", "cancelled"},
    "dispatched": {"delivered", "cancelled"},
    "delivered": set(),
    "cancelled": set(),
}
CUSTOMER_CANCELLABLE = {"placed", "confirmed"}


def unit_price(base_price, multiplier):
    """Round half-up to the nearest ₹10 so prices look clean.

    Half-up (not Python's banker's rounding) keeps the result predictable and
    identical to any other language doing the same arithmetic.
    """
    return int(base_price * multiplier / 10.0 + 0.5) * 10


def booked_count(db, date_str, slot_id):
    row = db.execute(
        "SELECT COALESCE(SUM(quantity),0) FROM orders "
        "WHERE delivery_date=? AND slot_id=? AND status!='cancelled'",
        (date_str, slot_id)).fetchone()
    return row[0]


def slot_state(slot, date_obj, booked, now=None):
    """Decide whether a slot can be booked on a given date."""
    now = now or now_ist()
    remaining = max(slot["capacity"] - booked, 0)
    available, reason = True, ""
    if date_obj == now.date():
        now_min = now.hour * 60 + now.minute
        if slot["is_express"]:
            if now_min < slot["start_hour"] * 60:
                available, reason = False, "Opens at %d AM" % slot["start_hour"]
            elif now_min > (slot["end_hour"] - 2) * 60:
                available, reason = False, "Closed for today"
        elif now_min + LEAD_MINUTES > slot["start_hour"] * 60:
            available, reason = False, "Cut-off passed"
    elif slot["is_express"]:
        available, reason = False, "Same-day only"
    if available and remaining <= 0:
        available, reason = False, "Fully booked"
    return {
        "id": slot["id"], "code": slot["code"], "label": slot["label"],
        "surcharge": slot["surcharge"], "is_express": bool(slot["is_express"]),
        "remaining": remaining, "available": available, "reason": reason,
    }


def slots_for_date(db, date_str):
    d = parse_date(date_str)
    today = now_ist().date()
    if not d or d < today or d > today + timedelta(days=ADVANCE_DAYS):
        raise ApiError("Please choose a delivery date within the next %d days." % ADVANCE_DAYS, 422,
                       {"delivery_date": "Choose a date within the next %d days." % ADVANCE_DAYS})
    slots = db.execute("SELECT * FROM slots WHERE active=1 ORDER BY is_express DESC, start_hour").fetchall()
    return [slot_state(s, d, booked_count(db, date_str, s["id"])) for s in slots]


def price_order(db, size_id, water_id, quantity, area_id=None, slot_id=None):
    """Return (breakdown, size, water, area, slot). Raises ApiError(422) on bad input."""
    errors = {}
    size = db.execute("SELECT * FROM tanker_sizes WHERE id=? AND active=1", (size_id,)).fetchone() \
        if size_id else None
    water = db.execute("SELECT * FROM water_types WHERE id=? AND active=1", (water_id,)).fetchone() \
        if water_id else None
    area = db.execute("SELECT * FROM areas WHERE id=? AND active=1", (area_id,)).fetchone() \
        if area_id else None
    slot = db.execute("SELECT * FROM slots WHERE id=? AND active=1", (slot_id,)).fetchone() \
        if slot_id else None

    if not size:
        errors["size_id"] = "Select a tanker size."
    if not water:
        errors["water_type_id"] = "Select a water type."
    if quantity is None or not (1 <= quantity <= MAX_QUANTITY):
        errors["quantity"] = "You can order 1 to %d tankers at a time." % MAX_QUANTITY
    if area_id and not area:
        errors["area_id"] = "We do not deliver to that area yet."
    if slot_id and not slot:
        errors["slot_id"] = "Select a valid delivery slot."
    if size and water and water["max_litres"] and size["litres"] > water["max_litres"]:
        errors["size_id"] = "%s is available up to %s litres." % (water["name"], format(water["max_litres"], ","))
    if errors:
        raise ApiError("Please check your selection.", 422, errors)

    unit = unit_price(size["base_price"], water["multiplier"])
    subtotal = unit * quantity
    zone_surcharge = (area["surcharge"] * quantity) if area else 0
    slot_surcharge = slot["surcharge"] if slot else 0
    breakdown = {
        "unit_price": unit, "quantity": quantity, "subtotal": subtotal,
        "zone_surcharge": zone_surcharge, "slot_surcharge": slot_surcharge,
        "total": subtotal + zone_surcharge + slot_surcharge,
        "litres_total": size["litres"] * quantity,
        "complete": bool(area and slot),
    }
    return breakdown, size, water, area, slot


def serialize_order(db, o, admin=False):
    events = db.execute(
        "SELECT status, note, created_at FROM order_events WHERE order_id=? ORDER BY id", (o["id"],)
    ).fetchall()
    driver = None
    if o["driver_id"] and (admin or o["status"] in ("dispatched", "delivered")):
        d = db.execute("SELECT id, name, phone, vehicle_no FROM drivers WHERE id=?", (o["driver_id"],)).fetchone()
        if d:
            driver = dict(d)
    out = {
        "code": o["code"], "status": o["status"], "status_label": STATUS_LABELS[o["status"]],
        "customer_name": o["customer_name"], "phone": o["phone"], "email": o["email"],
        "address_line": o["address_line"], "landmark": o["landmark"], "area_name": o["area_name"],
        "zone": o["zone"], "pincode": o["pincode"],
        "size_id": o["size_id"], "size_label": o["size_label"], "litres": o["litres"],
        "water_type_id": o["water_type_id"], "water_name": o["water_name"],
        "area_id": o["area_id"], "quantity": o["quantity"],
        "delivery_date": o["delivery_date"], "slot_label": o["slot_label"],
        "is_express": bool(o["is_express"]),
        "unit_price": o["unit_price"], "subtotal": o["subtotal"],
        "zone_surcharge": o["zone_surcharge"], "slot_surcharge": o["slot_surcharge"], "total": o["total"],
        "payment_method": o["payment_method"], "payment_status": o["payment_status"],
        "notes": o["notes"], "created_at": o["created_at"], "updated_at": o["updated_at"],
        "can_cancel": o["status"] in CUSTOMER_CANCELLABLE,
        "driver": driver,
        "provider_name": o["provider_name"] if "provider_name" in o.keys() else None,
        "events": [{"status": e["status"], "label": STATUS_LABELS.get(e["status"], e["status"]),
                    "note": e["note"], "at": e["created_at"]} for e in events],
    }
    if admin:
        out["id"] = o["id"]
        out["driver_id"] = o["driver_id"]
        out["payment_ref"] = o["payment_ref"]
        out["user_id"] = o["user_id"]
    return out


def money_ok(value, minimum=0, maximum=1_000_000):
    v = to_int(value)
    return v is not None and minimum <= v <= maximum

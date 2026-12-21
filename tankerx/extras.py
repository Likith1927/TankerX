"""Customer extras: saved addresses, monthly spend summary and the rule-based water assistant."""
import re

from flask import Blueprint, g, jsonify, request

from . import services as svc
from .db import get_db
from .marketplace import partners_for_area
from .utils import (ApiError, clean, json_body, login_required_api, now_ist, rate_limit, to_int, ts,
                    valid_pincode, PINCODE_MAX, PINCODE_MIN)

bp = Blueprint("extras", __name__, url_prefix="/api")

LITRES_PER_PERSON_PER_DAY = 135  # CPHEEO-style urban planning figure, also used on the planner page
MAX_SAVED = 8


# --------------------------------------------------------------------------- #
# Saved addresses
# --------------------------------------------------------------------------- #
def _addr_json(r):
    return {"id": r["id"], "label": r["label"], "address_line": r["address_line"], "landmark": r["landmark"],
            "area_id": r["area_id"], "area_name": r["area_name"], "pincode": r["pincode"]}


@bp.get("/me/addresses")
@login_required_api
def list_addresses():
    rows = get_db().execute(
        "SELECT s.*, a.name AS area_name FROM saved_addresses s JOIN areas a ON a.id=s.area_id "
        "WHERE s.user_id=? ORDER BY s.id DESC", (g.user["id"],)).fetchall()
    return jsonify(ok=True, addresses=[_addr_json(r) for r in rows])


@bp.post("/me/addresses")
@login_required_api
@rate_limit("addr_add", 20, 60)
def add_address():
    d = json_body()
    db = get_db()
    label = clean(d.get("label"), 30)
    line = clean(d.get("address_line"), 200)
    landmark = clean(d.get("landmark"), 120)
    pincode = clean(d.get("pincode"), 6)
    area_id = to_int(d.get("area_id"))
    errors = {}
    if len(label) < 2:
        errors["label"] = "Give it a short name, e.g. Home."
    if len(line) < 8:
        errors["address_line"] = "Enter the full address (house/flat, street)."
    if not valid_pincode(pincode):
        errors["pincode"] = "Bengaluru pincodes only (%d–%d)." % (PINCODE_MIN, PINCODE_MAX)
    if not db.execute("SELECT 1 FROM areas WHERE id=? AND active=1", (area_id,)).fetchone():
        errors["area_id"] = "Select your area."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    n = db.execute("SELECT COUNT(*) FROM saved_addresses WHERE user_id=?", (g.user["id"],)).fetchone()[0]
    if n >= MAX_SAVED:
        raise ApiError("You can save up to %d addresses. Delete one first." % MAX_SAVED, 409)
    cur = db.execute(
        "INSERT INTO saved_addresses(user_id,label,address_line,landmark,area_id,pincode,created_at) VALUES (?,?,?,?,?,?,?)",
        (g.user["id"], label, line, landmark or None, area_id, pincode, ts()))
    return jsonify(ok=True, id=cur.lastrowid), 201


@bp.delete("/me/addresses/<int:addr_id>")
@login_required_api
def delete_address(addr_id):
    cur = get_db().execute("DELETE FROM saved_addresses WHERE id=? AND user_id=?", (addr_id, g.user["id"]))
    if not cur.rowcount:
        raise ApiError("Address not found.", 404)
    return jsonify(ok=True)


# --------------------------------------------------------------------------- #
# Spend summary for the planner/budget page
# --------------------------------------------------------------------------- #
@bp.get("/me/summary")
@login_required_api
def my_summary():
    db = get_db()
    month = now_ist().strftime("%Y-%m")
    row = db.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(total),0) AS spent, COALESCE(SUM(litres*quantity),0) AS litres "
        "FROM orders WHERE user_id=? AND status<>'cancelled' AND delivery_date LIKE ?",
        (g.user["id"], month + "%")).fetchone()
    return jsonify(ok=True, month=month, orders=row["n"], spent=row["spent"], litres=row["litres"])


# --------------------------------------------------------------------------- #
# Rule-based assistant (no AI model; deterministic answers from real prices)
# --------------------------------------------------------------------------- #
def _numbers(text):
    return [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)]


def _find_area(db, text):
    best = None
    for a in db.execute("SELECT id,name FROM areas WHERE active=1"):
        n = a["name"].lower()
        if n in text and (best is None or len(n) > len(best["name"])):
            best = a
    return best


def _find_size(db, text, nums):
    sizes = db.execute("SELECT * FROM tanker_sizes WHERE active=1 ORDER BY litres").fetchall()
    for s in sizes:
        if s["label"].lower() in text or s["litres"] in nums or (s["litres"] // 1000) in nums and "kl" in text:
            return s
    for s in sizes:
        if s["litres"] // 1000 in nums and re.search(r"\b%d\s*(k|kl|000)\b" % (s["litres"] // 1000), text):
            return s
    return None


def reply(text, links=None, suggestions=None):
    return jsonify(ok=True, reply=text, links=links or [], suggestions=suggestions or
                   ["How much water do I need?", "Price of a 6000 litre tanker", "Which providers deliver in HSR Layout?"])


@bp.post("/assistant")
@rate_limit("assistant", 40, 60)
def assistant():
    msg = clean(json_body().get("message"), 300)
    if not msg:
        raise ApiError("Type a question first.", 422)
    t = msg.lower()
    db = get_db()
    nums = _numbers(t)
    area = _find_area(db, t)
    size = _find_size(db, t, nums)

    if any(w in t for w in ("track", "where is my", "status of")):
        return reply("Open Track order and enter your order number with the mobile number you used. "
                     "You will see each step and, once dispatched, the driver details.",
                     [{"label": "Track an order", "href": "/track"}])

    if "cancel" in t:
        return reply("You can cancel from the tracking page while an order is Placed or Confirmed. "
                     "After it is out for delivery, please call the driver or our support.",
                     [{"label": "Track / cancel", "href": "/track"}])

    if any(w in t for w in ("provider", "partner", "supplier", "who delivers", "who deliver", "vendor", "company")):
        if area:
            ps = partners_for_area(db, area["id"])
            if ps:
                names = ", ".join(p["name"] for p in ps)
                return reply("TankerX partners that deliver to %s: %s. Some are sample demo partners used to show how "
                             "the marketplace works." % (area["name"], names),
                             [{"label": "Order for " + area["name"], "href": "/order"},
                              {"label": "All providers", "href": "/providers"}])
            return reply("No TankerX partner is listed for %s yet, so TankerX's own fleet would handle it. "
                         "You can also browse real Bengaluru suppliers and call them directly." % area["name"],
                         [{"label": "Browse providers", "href": "/providers"}])
        return reply("Our directory has TankerX partners (you can order from them here) and real Bengaluru suppliers "
                     "that you contact directly. Tell me your area and I will list partners that deliver there.",
                     [{"label": "Browse providers", "href": "/providers"}])

    if any(w in t for w in ("price", "cost", "rate", "how much", "charge", "₹", "rs")) and (size or area or "tanker" in t or "water" in t) \
            and not any(w in t for w in ("need", "family", "people", "persons", "flat", "residents")):
        s = size or db.execute("SELECT * FROM tanker_sizes WHERE litres=6000").fetchone()
        water = db.execute("SELECT * FROM water_types WHERE code='treated'" if "treated" in t or "drinking" in t
                           else "SELECT * FROM water_types WHERE code='construction'" if "construction" in t
                           else "SELECT * FROM water_types WHERE code='borewell'").fetchone()
        try:
            b, *_ = svc.price_order(db, s["id"], water["id"], 1, area["id"] if area else None, None)
        except ApiError as e:
            return reply(e.message if hasattr(e, "message") else "That combination is not available.")
        txt = "%s (%s L) of %s is %s per tanker" % (s["label"], format(s["litres"], ","), water["name"].lower(),
                                                    "₹" + format(b["unit_price"], ","))
        if area:
            txt += ", plus ₹%d zone charge for %s" % (b["zone_surcharge"], area["name"])
        else:
            txt += " before any area charge (₹0 to ₹300 depending on zone)"
        txt += ". Express slots add ₹199. The order page shows your exact total before you confirm."
        return reply(txt, [{"label": "Get exact price", "href": "/order"}])

    if any(w in t for w in ("need", "how many", "how much water", "family", "people", "persons", "flat", "residents", "last")):
        people = next((n for n in nums if 1 <= n <= 5000), None)
        if people is None:
            return reply("Tell me how many people use the water, e.g. \"family of 4\" or \"40 flats\" (I assume 4 people "
                         "per flat if you say flats). I plan with %d litres per person per day." % LITRES_PER_PERSON_PER_DAY)
        if "flat" in t or "apartment" in t:
            people *= 4
        daily = people * LITRES_PER_PERSON_PER_DAY
        weekly = daily * 7
        sizes = db.execute("SELECT * FROM tanker_sizes WHERE active=1 ORDER BY litres").fetchall()
        pick = next((s for s in sizes if s["litres"] >= weekly), sizes[-1])
        n = max(1, -(-weekly // pick["litres"]))
        return reply("About %s litres a day for %d people (%d L each), or %s litres a week. A %s (%s L) tanker "
                     "covers a week for that; you would need %d per week." % (
                         format(daily, ","), people, LITRES_PER_PERSON_PER_DAY, format(weekly, ","),
                         pick["label"], format(pick["litres"], ","), n),
                     [{"label": "Open water planner", "href": "/planner"}, {"label": "Order now", "href": "/order"}])

    if any(w in t for w in ("pay", "cod", "upi", "cash")):
        return reply("You can pay cash or UPI on delivery. An online payment option exists in demo mode only: "
                     "no real money moves.", [{"label": "Order", "href": "/order"}])

    if any(w in t for w in ("slot", "time", "when", "express", "urgent", "today")):
        return reply("Pick a date within the next %d days and one of the time slots. Express slots (today only) aim for "
                     "2–3 hours and add ₹199. Availability is checked live on the order page." % svc.ADVANCE_DAYS,
                     [{"label": "Check slots", "href": "/order"}])

    if any(w in t for w in ("area", "where", "deliver", "bengaluru", "bangalore", "pincode", "outside")):
        return reply("We deliver within Bengaluru only (pincodes 560001 to 560110) across %d areas." %
                     db.execute("SELECT COUNT(*) FROM areas WHERE active=1").fetchone()[0],
                     [{"label": "Service areas", "href": "/#areas"}])

    return reply("I can help with water needs, tanker prices, providers in your area, slots, payment and tracking. "
                 "I am a simple rule-based helper, not an AI model, so try one of these:")

"""Server-rendered HTML pages."""
from flask import Blueprint, Response, current_app, jsonify, render_template, request

from . import services as svc
from .db import get_db
from .utils import (admin_required_page, login_required_page, now_ist, safe_next)

bp = Blueprint("pages", __name__)


def catalogue(db):
    sizes = [dict(r) for r in db.execute(
        "SELECT * FROM tanker_sizes WHERE active=1 ORDER BY sort, litres")]
    waters = [dict(r) for r in db.execute(
        "SELECT * FROM water_types WHERE active=1 ORDER BY sort")]
    areas = [dict(r) for r in db.execute(
        "SELECT * FROM areas WHERE active=1 ORDER BY zone, name")]
    return sizes, waters, areas


@bp.get("/")
def index():
    db = get_db()
    sizes, waters, areas = catalogue(db)
    matrix = []
    for s in sizes:
        cells = []
        for w in waters:
            if w["max_litres"] and s["litres"] > w["max_litres"]:
                cells.append(None)
            else:
                cells.append(svc.unit_price(s["base_price"], w["multiplier"]))
        matrix.append({"size": s, "cells": cells})
    zones = {}
    for a in areas:
        zones.setdefault(a["zone"], {"surcharge": a["surcharge"], "areas": []})["areas"].append(a)
    order = ["Central", "South", "East", "North", "West", "Outer ring"]
    zone_list = sorted(zones.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)
    return render_template("index.html", sizes=sizes, waters=waters, areas=areas,
                           matrix=matrix, zones=zone_list, express=db.execute(
                               "SELECT * FROM slots WHERE is_express=1 AND active=1").fetchone())


@bp.get("/order")
def order():
    return render_template("order.html")


@bp.get("/track")
def track():
    return render_template("track.html")


@bp.get("/planner")
def planner():
    return render_template("planner.html")


@bp.get("/login")
def login():
    return render_template("login.html", admin=False, next=safe_next(request.args.get("next"), "/account"))


@bp.get("/signup")
def signup():
    return render_template("signup.html", next=safe_next(request.args.get("next"), "/account"))


@bp.get("/account")
@login_required_page
def account():
    return render_template("account.html")


@bp.get("/contact")
def contact():
    return render_template("contact.html", topic=request.args.get("topic", "general"))


@bp.get("/terms")
def terms():
    return render_template("legal.html", kind="terms")


@bp.get("/privacy")
def privacy():
    return render_template("legal.html", kind="privacy")


@bp.get("/admin/login")
def admin_login():
    return render_template("login.html", admin=True, next=safe_next(request.args.get("next"), "/admin"))


@bp.get("/admin")
@admin_required_page
def admin():
    return render_template("admin.html")


@bp.get("/healthz")
def healthz():
    get_db().execute("SELECT 1")
    return jsonify(ok=True, time=now_ist().isoformat(timespec="seconds"))


@bp.get("/robots.txt")
def robots():
    body = "User-agent: *\nDisallow: /admin\nDisallow: /api/\nDisallow: /account\nDisallow: /partner\nDisallow: /staff\n"
    return Response(body, mimetype="text/plain")

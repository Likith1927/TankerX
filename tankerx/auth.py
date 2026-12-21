"""Customer and admin authentication (session cookies, hashed passwords)."""
import sqlite3

from flask import Blueprint, g, jsonify, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .utils import (ApiError, clean, csrf_token, json_body, normalize_phone, rate_limit,
                    rotate_csrf, ts, valid_email)

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# Used to keep login timing similar when the email does not exist.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def public_user(u):
    if not u:
        return None
    return {"id": u["id"], "name": u["name"], "email": u["email"], "phone": u["phone"], "role": u["role"]}


def start_session(user_id):
    session.clear()
    session["uid"] = user_id
    session.permanent = True
    return rotate_csrf()


@bp.get("/me")
def me():
    return jsonify(ok=True, user=public_user(g.user), csrf=csrf_token())


@bp.post("/signup")
@rate_limit("signup", 8, 60)
def signup():
    data = json_body()
    name = clean(data.get("name"), 80)
    email = clean(data.get("email"), 120).lower()
    phone = normalize_phone(data.get("phone"))
    password = str(data.get("password") or "")
    errors = {}
    if len(name) < 2:
        errors["name"] = "Enter your full name."
    if not valid_email(email):
        errors["email"] = "Enter a valid email address."
    if not phone:
        errors["phone"] = "Enter a valid 10-digit mobile number."
    if len(password) < 8:
        errors["password"] = "Use at least 8 characters."
    elif len(password) > 72:
        errors["password"] = "Password is too long (max 72 characters)."
    elif password.isdigit() or password.isalpha():
        errors["password"] = "Mix letters with numbers or symbols."
    if errors:
        raise ApiError("Please fix the highlighted fields.", 422, errors)
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO users(name,email,phone,password_hash,role,created_at) VALUES (?,?,?,?,?,?)",
            (name, email, phone, generate_password_hash(password), "customer", ts()))
    except sqlite3.IntegrityError:
        raise ApiError("An account with this email already exists. Try logging in.", 409,
                       {"email": "Email already registered."})
    csrf = start_session(cur.lastrowid)
    user = db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(ok=True, user=public_user(user), csrf=csrf), 201


@bp.post("/login")
@rate_limit("login", 10, 60)
def login():
    data = json_body()
    email = clean(data.get("email"), 120).lower()
    password = str(data.get("password") or "")
    require_admin = bool(data.get("admin"))
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, password)
    if not user or not ok:
        raise ApiError("Incorrect email or password.", 401)
    if require_admin and user["role"] != "admin":
        raise ApiError("This account does not have admin access.", 403)
    csrf = start_session(user["id"])
    return jsonify(ok=True, user=public_user(user), csrf=csrf)


@bp.post("/logout")
def logout():
    session.clear()
    return jsonify(ok=True, csrf=rotate_csrf())

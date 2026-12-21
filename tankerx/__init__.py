"""TankerX: water tanker ordering for Bengaluru."""
import os
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash

from . import db as dbm
from .seed import DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD, seed_all
from .utils import ApiError, api_error_response, check_csrf, csrf_token, now_ist

BUSINESS = {
    "name": "TankerX",
    "tagline": "Water tankers, delivered across Bengaluru",
    "phone": "+91 99000 33579",
    "email": "support@tankerx.in",
    "address": "Bengaluru, Karnataka, India",
    "hours": "6 AM – 9 PM, all days",
}


def _load_secret(instance_path):
    env = os.environ.get("TANKERX_SECRET_KEY")
    if env:
        return env
    path = Path(instance_path) / "secret_key"
    if path.exists():
        return path.read_text().strip()
    key = secrets.token_hex(32)
    path.write_text(key)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


ROOT = Path(__file__).resolve().parent.parent
ON_VERCEL = bool(os.environ.get("VERCEL"))


def create_app(test_config=None):
    # Static files live in public/static so Vercel can serve them from its CDN; Flask serves the same
    # folder locally. On Vercel the project folder is read-only, so instance data goes to /tmp.
    app = Flask(__name__, instance_relative_config=True,
                static_folder=str(ROOT / "public" / "static"), static_url_path="/static",
                instance_path="/tmp/tankerx-instance" if ON_VERCEL else str(ROOT / "instance"))
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    app.config.update(
        DATABASE=os.path.join(app.instance_path, "tankerx.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("TANKERX_HTTPS") == "1" or ON_VERCEL,
        DEMO_DEPLOY=ON_VERCEL and os.environ.get("TANKERX_PRODUCTION") != "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=64 * 1024,
        JSON_SORT_KEYS=False,
        RATELIMIT_ENABLED=True,
        BUSINESS=BUSINESS,
    )
    if test_config:
        app.config.update(test_config)
    app.config["SECRET_KEY"] = app.config.get("SECRET_KEY") or _load_secret(app.instance_path)

    dbm.init_app(app)
    seed_all(app.config["DATABASE"])
    _warn_default_admin(app)

    from . import admin, auth, extras, marketplace, orders, pages
    app.register_blueprint(pages.bp)
    app.register_blueprint(orders.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(marketplace.pages)
    app.register_blueprint(marketplace.api)
    app.register_blueprint(extras.bp)

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            g.user = dbm.get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if g.user is None:
                session.pop("uid", None)

    @app.before_request
    def csrf_guard():
        if request.path.startswith("/api/"):
            check_csrf()

    @app.context_processor
    def inject():
        return {"csrf_token": csrf_token, "current_user": g.get("user"), "biz": app.config["BUSINESS"],
                "now_year": now_ist().year, "demo_deploy": app.config.get("DEMO_DEPLOY", False)}

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'")
        if request.path.startswith("/api/") or request.path in ("/account", "/admin", "/partner", "/staff/marketplace"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(ApiError)
    def handle_api_error(err):
        return api_error_response(err)

    @app.errorhandler(HTTPException)
    def handle_http(err):
        if request.path.startswith("/api/"):
            return jsonify(ok=False, message=err.description or err.name), err.code
        return render_template("error.html", code=err.code, title=err.name,
                               message=err.description), err.code

    @app.errorhandler(sqlite3.OperationalError)
    def handle_db_busy(err):
        app.logger.exception("database error")
        if request.path.startswith("/api/"):
            return jsonify(ok=False, message="We are very busy right now. Please try again in a moment."), 503
        return render_template("error.html", code=503, title="Service busy",
                               message="Please try again in a moment."), 503

    @app.errorhandler(Exception)
    def handle_unexpected(err):
        app.logger.exception("unhandled error")
        if request.path.startswith("/api/"):
            return jsonify(ok=False, message="Something went wrong on our side. Please try again."), 500
        return render_template("error.html", code=500, title="Something went wrong",
                               message="Please try again in a moment."), 500

    return app


def _warn_default_admin(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    row = conn.execute("SELECT password_hash FROM users WHERE email=?", (DEFAULT_ADMIN_EMAIL,)).fetchone()
    conn.close()
    if row and check_password_hash(row[0], DEFAULT_ADMIN_PASSWORD):
        app.logger.warning(
            "SECURITY: admin account %s still uses the default password. "
            "Run `python manage.py create-admin` or set TANKERX_ADMIN_PASSWORD before going live.",
            DEFAULT_ADMIN_EMAIL)

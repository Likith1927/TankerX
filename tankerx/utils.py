"""Shared helpers: time (IST), validation, CSRF, rate limiting, auth decorators."""
import functools
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from flask import current_app, g, jsonify, redirect, request, session, url_for

IST = timezone(timedelta(hours=5, minutes=30))

# Bengaluru Urban postal range. Verify against India Post before going live.
PINCODE_MIN = 560001
PINCODE_MAX = 560110

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def now_ist():
    return datetime.now(IST)


def ts():
    """Timestamp string in IST. All stored timestamps are IST."""
    return now_ist().strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- #
# Errors / responses
# --------------------------------------------------------------------------- #
class ApiError(Exception):
    def __init__(self, message, status=400, errors=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.errors = errors or {}


def api_error_response(err):
    payload = {"ok": False, "message": err.message}
    if err.errors:
        payload["errors"] = err.errors
    return jsonify(payload), err.status


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Invalid request body.", 400)
    return data


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def clean(value, maxlen=200):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()[:maxlen]


def clean_multiline(value, maxlen=500):
    if value is None:
        return ""
    return str(value).replace("\r", "").strip()[:maxlen]


def to_int(value, default=None):
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_phone(raw):
    """Return a 10-digit Indian mobile number or None."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def valid_email(value):
    return bool(value) and len(value) <= 120 and bool(EMAIL_RE.match(value))


def valid_pincode(value):
    if not re.fullmatch(r"\d{6}", value or ""):
        return False
    return PINCODE_MIN <= int(value) <= PINCODE_MAX


def parse_date(value):
    try:
        return datetime.strptime(value or "", "%Y-%m-%d").date()
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# CSRF
# --------------------------------------------------------------------------- #
def csrf_token():
    token = session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf"] = token
    return token


def rotate_csrf():
    session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf", "")
        if not sent or not expected or not secrets.compare_digest(sent, expected):
            raise ApiError(
                "Your session expired. Please refresh the page and try again.", 403
            )


# --------------------------------------------------------------------------- #
# Rate limiting (in-memory; use Redis or a reverse proxy for multi-worker prod)
# --------------------------------------------------------------------------- #
_hits = defaultdict(deque)


def rate_limit(name, limit, window_seconds):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if current_app.config.get("RATELIMIT_ENABLED", True):
                key = (name, request.remote_addr)
                now = time.monotonic()
                q = _hits[key]
                while q and now - q[0] > window_seconds:
                    q.popleft()
                if len(q) >= limit:
                    raise ApiError(
                        "Too many attempts. Please wait a minute and try again.", 429
                    )
                q.append(now)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


# --------------------------------------------------------------------------- #
# Auth decorators
# --------------------------------------------------------------------------- #
def login_required_api(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if g.user is None:
            raise ApiError("Please log in to continue.", 401)
        return fn(*args, **kwargs)

    return wrapper


def admin_required_api(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if g.user is None:
            raise ApiError("Please log in to continue.", 401)
        if g.user["role"] != "admin":
            raise ApiError("You do not have access to this resource.", 403)
        return fn(*args, **kwargs)

    return wrapper


def login_required_page(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("pages.login", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def admin_required_page(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if g.user is None or g.user["role"] != "admin":
            return redirect(url_for("pages.admin_login"))
        return fn(*args, **kwargs)

    return wrapper


def safe_next(target, default="/"):
    """Only allow same-site relative redirects."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default

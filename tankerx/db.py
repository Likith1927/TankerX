"""SQLite access layer: connection handling, schema, transactions."""
import sqlite3
from contextlib import contextmanager

from flask import current_app, g

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT NOT NULL,
  email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
  phone         TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL DEFAULT 'customer' CHECK (role IN ('customer','admin')),
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tanker_sizes (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  label      TEXT NOT NULL,
  litres     INTEGER NOT NULL UNIQUE CHECK (litres > 0),
  base_price INTEGER NOT NULL CHECK (base_price >= 0),
  blurb      TEXT NOT NULL DEFAULT '',
  active     INTEGER NOT NULL DEFAULT 1,
  sort       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS water_types (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  code        TEXT NOT NULL UNIQUE,
  name        TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  multiplier  REAL NOT NULL DEFAULT 1.0 CHECK (multiplier > 0),
  max_litres  INTEGER,
  active      INTEGER NOT NULL DEFAULT 1,
  sort        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS areas (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  name      TEXT NOT NULL UNIQUE,
  zone      TEXT NOT NULL,
  surcharge INTEGER NOT NULL DEFAULT 0 CHECK (surcharge >= 0),
  active    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS slots (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  code       TEXT NOT NULL UNIQUE,
  label      TEXT NOT NULL,
  start_hour INTEGER NOT NULL,
  end_hour   INTEGER NOT NULL,
  capacity   INTEGER NOT NULL DEFAULT 10 CHECK (capacity >= 0),
  surcharge  INTEGER NOT NULL DEFAULT 0 CHECK (surcharge >= 0),
  is_express INTEGER NOT NULL DEFAULT 0,
  active     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS drivers (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  name            TEXT NOT NULL,
  phone           TEXT NOT NULL,
  vehicle_no      TEXT NOT NULL,
  capacity_litres INTEGER NOT NULL,
  active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS orders (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code           TEXT NOT NULL UNIQUE,
  user_id        INTEGER REFERENCES users(id),
  customer_name  TEXT NOT NULL,
  phone          TEXT NOT NULL,
  email          TEXT,
  address_line   TEXT NOT NULL,
  landmark       TEXT,
  area_id        INTEGER NOT NULL REFERENCES areas(id),
  area_name      TEXT NOT NULL,
  zone           TEXT NOT NULL,
  pincode        TEXT NOT NULL,
  size_id        INTEGER NOT NULL REFERENCES tanker_sizes(id),
  size_label     TEXT NOT NULL,
  litres         INTEGER NOT NULL,
  water_type_id  INTEGER NOT NULL REFERENCES water_types(id),
  water_name     TEXT NOT NULL,
  quantity       INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 10),
  delivery_date  TEXT NOT NULL,
  slot_id        INTEGER NOT NULL REFERENCES slots(id),
  slot_label     TEXT NOT NULL,
  is_express     INTEGER NOT NULL DEFAULT 0,
  unit_price     INTEGER NOT NULL,
  subtotal       INTEGER NOT NULL,
  zone_surcharge INTEGER NOT NULL,
  slot_surcharge INTEGER NOT NULL,
  total          INTEGER NOT NULL,
  payment_method TEXT NOT NULL,
  payment_status TEXT NOT NULL DEFAULT 'unpaid'
                 CHECK (payment_status IN ('unpaid','paid','refund_pending','refunded')),
  payment_ref    TEXT,
  status         TEXT NOT NULL DEFAULT 'placed'
                 CHECK (status IN ('placed','confirmed','dispatched','delivered','cancelled')),
  driver_id      INTEGER REFERENCES drivers(id),
  notes          TEXT,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_date_slot ON orders(delivery_date, slot_id);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_phone ON orders(phone);

CREATE TABLE IF NOT EXISTS order_events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id   INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  status     TEXT NOT NULL,
  note       TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_order ON order_events(order_id);

CREATE TABLE IF NOT EXISTS contact_messages (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  name       TEXT NOT NULL,
  email      TEXT,
  phone      TEXT,
  topic      TEXT NOT NULL DEFAULT 'general',
  message    TEXT NOT NULL,
  handled    INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
"""


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@contextmanager
def transaction(conn):
    """BEGIN IMMEDIATE so capacity checks + inserts are atomic across workers."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


MARKETPLACE_SCHEMA = """
CREATE TABLE IF NOT EXISTS providers (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  slug          TEXT NOT NULL UNIQUE,
  kind          TEXT NOT NULL CHECK (kind IN ('partner','independent','platform','utility')),
  name          TEXT NOT NULL,
  tagline       TEXT NOT NULL DEFAULT '',
  description   TEXT NOT NULL DEFAULT '',
  phone         TEXT,
  website       TEXT,
  email         TEXT,
  address       TEXT,
  hours         TEXT,
  sizes_text    TEXT NOT NULL DEFAULT '',
  services_text TEXT NOT NULL DEFAULT '',
  coverage_text TEXT NOT NULL DEFAULT '',
  source_url    TEXT,
  verified_on   TEXT,
  status        TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','approved','rejected','suspended')),
  is_demo       INTEGER NOT NULL DEFAULT 0,
  owner_name    TEXT,
  owner_email   TEXT UNIQUE COLLATE NOCASE,
  password_hash TEXT,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_areas (
  provider_id INTEGER NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
  area_id     INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
  PRIMARY KEY (provider_id, area_id)
);

CREATE TABLE IF NOT EXISTS notifications (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  channel    TEXT NOT NULL,
  to_addr    TEXT NOT NULL,
  subject    TEXT,
  body       TEXT NOT NULL,
  status     TEXT NOT NULL,
  error      TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS saved_addresses (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  label        TEXT NOT NULL,
  address_line TEXT NOT NULL,
  landmark     TEXT,
  area_id      INTEGER NOT NULL REFERENCES areas(id),
  pincode      TEXT NOT NULL,
  created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_saved_addr_user ON saved_addresses(user_id);
"""


def _add_column(conn, table, column, ddl):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]
    if column not in cols:
        conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, ddl))


def init_schema(conn):
    conn.executescript(SCHEMA)
    conn.executescript(MARKETPLACE_SCHEMA)
    # additive, nullable columns so existing databases keep working
    _add_column(conn, "drivers", "provider_id", "INTEGER REFERENCES providers(id)")
    _add_column(conn, "orders", "provider_id", "INTEGER REFERENCES providers(id)")
    _add_column(conn, "orders", "provider_name", "TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_provider ON orders(provider_id, status)")


def init_app(app):
    app.teardown_appcontext(close_db)

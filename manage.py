#!/usr/bin/env python3
"""TankerX management commands.

  python manage.py run                  start the dev server on http://127.0.0.1:5000
  python manage.py seed-demo [N]        add N sample orders so the admin dashboard has data
  python manage.py create-admin EMAIL   create/reset an admin (prompts for a password)
  python manage.py reset-db             delete the database and re-seed the catalogue
"""
import getpass
import os
import sqlite3
import sys

from tankerx import create_app
from tankerx.seed import ensure_admin, seed_demo
from werkzeug.security import generate_password_hash  # noqa: F401


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "run"
    app = create_app()
    db_path = app.config["DATABASE"]

    if cmd == "run":
        host = os.environ.get("HOST", "127.0.0.1")
        port = int(os.environ.get("PORT", "5000"))
        print(f"\n  TankerX running at http://{host}:{port}")
        print("  Admin panel: /admin  (see README for the default login)\n")
        app.run(host=host, port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
    elif cmd == "seed-demo":
        n = int(argv[2]) if len(argv) > 2 else 60
        print(f"Added {seed_demo(db_path, n)} demo orders.")
    elif cmd == "create-admin":
        if len(argv) < 3:
            sys.exit("Usage: python manage.py create-admin EMAIL")
        pw = getpass.getpass("New admin password (min 10 chars): ")
        if len(pw) < 10:
            sys.exit("Password too short.")
        conn = sqlite3.connect(db_path, isolation_level=None)
        print("Admin", ensure_admin(conn, argv[2].lower(), pw))
        conn.close()
    elif cmd == "reset-db":
        if input("This deletes ALL data. Type 'yes' to continue: ") != "yes":
            sys.exit("Aborted.")
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(db_path + suffix)
            except FileNotFoundError:
                pass
        create_app()
        print("Database re-created.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)

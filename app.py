"""Vercel / WSGI entrypoint. Vercel looks for a top-level `app` in this file."""
from tankerx import create_app

app = create_app()

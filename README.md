# TankerX: water tanker marketplace for Bengaluru

Customers order water tankers in Bengaluru. TankerX sits in the middle: it prices the order, checks slot
capacity, routes it to a tanker business (a **partner**), and lets the customer track it. Partners confirm,
assign their own drivers and deliver. TankerX staff run the admin dashboard.

Stack: Flask 3 · SQLite · plain HTML/CSS/JS (no build step).

## What is in it

| Area | Pages |
|---|---|
| Customer | Home, 4-step order wizard (with partner choice, saved addresses), order tracking, accounts, water planner and monthly spend, helper chat |
| Marketplace | `/providers` directory, provider details, `/partner/apply` onboarding |
| Partner portal | `/partner/login`, `/partner`: accept or reject orders, assign own drivers, dispatch, mark delivered |
| Staff | `/admin` (orders, drivers, pricing, areas, messages), `/staff/marketplace` (approve partners, hide listings) |

### Real providers vs partners (important, be honest in your presentation)
* **Listed providers** are real Bengaluru businesses taken from their public websites or news reports
  (BWSSB Sanchari Cauvery, WaterTanker, TankerTap, GoTanker, Namma Tanker). Each shows its source link and the
  date it was checked (2026-12-20). They are **not TankerX partners**; TankerX never sends orders to them.
  Customers call or visit them directly.
* **Partners** are the only providers that receive orders. The four seeded partners are **invented demo
  businesses** (names end with "(Demo)"). Real businesses become partners only after they apply and staff approve them.
* The domain `tankerwala.in` was deliberately left out: it now shows an unrelated page.
* Directory details can change; re-verify before a real launch.

## Run locally
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py run            # http://127.0.0.1:5000
python manage.py seed-demo 60   # optional: sample orders
python -m unittest discover -s tests
```

### Demo logins (change before real use)
| Who | Login | Password |
|---|---|---|
| Admin (`/admin/login`) | admin@tankerx.in | TankerX@2026! |
| Demo partner (`/partner/login`) | kaveri@demo.tankerx.in (also nammaneeru@, bluedrop@, lakeview@ demo.tankerx.in) | Partner@2026! |

Set `TANKERX_ADMIN_EMAIL` / `TANKERX_ADMIN_PASSWORD` for a real admin, and `TANKERX_DEMO_PARTNERS=0` to skip
the demo partners and their logins.

## Publish to GitHub
```bash
cd tankerx
git init
git add .
git commit -m "TankerX: Bengaluru water tanker marketplace"
git branch -M main
git remote add origin https://github.com/<your-username>/tankerx.git   # create an empty repo on github.com first
git push -u origin main
```
`instance/`, `*.db` and caches are git-ignored, so no database or secret key is uploaded.

## Deploy on Vercel
1. Push to GitHub (above). In Vercel: **Add New → Project → Import** the repo. Framework preset: *Other* (Vercel detects Flask from `app.py` and `requirements.txt`).
2. Add environment variables: `TANKERX_SECRET_KEY` (any long random string; required so logins survive across instances), `TANKERX_ADMIN_EMAIL`, `TANKERX_ADMIN_PASSWORD`.
3. Deploy. Static files are served from `public/static/` through Vercel's CDN.

Files used for Vercel: `app.py` (exposes `app`), `vercel.json`, `.python-version` (3.13), `requirements.txt`.

### Known limit: data on Vercel is temporary
Vercel's filesystem is read-only except `/tmp`, which is per-instance and not permanent. On Vercel TankerX
therefore starts with seeded data in `/tmp`; **orders, applications and accounts can disappear** when an
instance restarts, and different instances can hold different data. A banner says so on the site. This is fine
to show the site; it is **not** fine for real customers. For production, swap SQLite for a hosted database
(for example Neon/Supabase Postgres): only `tankerx/db.py` and the SQL in the blueprints need porting. That port
is not done or tested here. For the presentation, run it locally as the main demo and use Vercel as the shareable link.
Set `TANKERX_PRODUCTION=1` only after moving to a real database (it hides the banner).

## How an order flows
1. Customer picks tanker, area, partner (or "best available"), slot. Price comes from the server.
2. Order is created `placed` and routed: chosen partner, else the least busy approved partner for that area, else TankerX's own fleet (admin handles it).
3. Partner accepts → assigns own driver → dispatches → marks delivered. Each step appears on the customer's tracking timeline.
4. Staff can still see and update every order in `/admin`.

## Email and WhatsApp notifications
When an order is placed, TankerX records and (if configured) sends: email to the admin (clikith18@gmail.com), email to the
provider address (likithcshoban@gmail.com, used for every partner), email to the customer if they gave one, and WhatsApp
to the customer's number and the admin (9900033579). Partners' status changes also message the customer.
Nothing sends until you set credentials (otherwise messages are only stored in the `notifications` table):
```
TANKERX_SMTP_USER=youraddress@gmail.com
TANKERX_SMTP_PASSWORD=<Google App Password>        # Google account > Security > 2-Step Verification > App passwords
TANKERX_WHATSAPP_TOKEN=<Meta WhatsApp Cloud API token>
TANKERX_WHATSAPP_PHONE_ID=<sender phone number id>
```
Locally set them in the terminal before `python manage.py run` (Windows: `set NAME=value`). On Vercel add them as environment variables.
WhatsApp Cloud API free-form text only reaches customers who messaged your number in the last 24 hours; otherwise you need an
approved message template (Meta Business setup). Adding real provider listings: log in as admin, open `/staff/marketplace`.

## Importing real providers from Google Maps
Set `TANKERX_GOOGLE_PLACES_KEY` (Google Cloud: enable "Places API (New)", create an API key, restrict it to that API) on the server,
then use "Import from Google Maps" in `/staff/marketplace`. Imported rows are listings only (not partners). Never put the key in code or the browser.

## Not included (be upfront)
Real payments (an online option exists in demo mode only), live GPS or map tracking, subscriptions and scheduled
orders, Google Places provider discovery. The helper chat is rule-based, not an AI model.
Prices are sample values editable in the admin.

## Layout
```
app.py  vercel.json  .python-version  requirements.txt  manage.py
tankerx/         Flask app: admin.py, orders.py, marketplace.py, extras.py, providers_seed.py, db.py ...
tankerx/templates/   Jinja pages
public/static/       CSS, JS, images (served by Flask locally, CDN on Vercel)
tests/               32 tests
```

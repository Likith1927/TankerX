"""Order notifications: email (SMTP) and WhatsApp (Meta WhatsApp Cloud API).

Every message is saved in the `notifications` table first. It is only actually sent when credentials are set
in environment variables; otherwise status stays 'not_configured' (nothing is silently faked). A failure here
never blocks an order.

  TANKERX_SMTP_USER / TANKERX_SMTP_PASSWORD   Gmail address + Google *App Password* (SMTP_HOST, SMTP_PORT optional)
  TANKERX_WHATSAPP_TOKEN / TANKERX_WHATSAPP_PHONE_ID   WhatsApp Cloud API token + sender phone-number id
  TANKERX_ADMIN_EMAIL_TO, TANKERX_PROVIDER_EMAIL_TO, TANKERX_ADMIN_PHONE   override the recipients below
"""
import json
import logging
import os
import smtplib
import urllib.request
from email.message import EmailMessage

from .db import get_db
from .utils import ts

log = logging.getLogger("tankerx.notify")
ADMIN_EMAIL = "clikith18@gmail.com"
PROVIDER_EMAIL = "likithcshoban@gmail.com"   # all partner/provider booking emails go here
ADMIN_PHONE = "9900033579"


def _env(k, d=""):
    return os.environ.get("TANKERX_" + k, d)


def _record(db, channel, to, subject, body):
    cur = db.execute("INSERT INTO notifications(channel,to_addr,subject,body,status,created_at) VALUES (?,?,?,?,?,?)",
                     (channel, to, subject, body, "pending", ts()))
    return cur.lastrowid


def _finish(db, nid, status, error=None):
    db.execute("UPDATE notifications SET status=?, error=? WHERE id=?", (status, error, nid))


def send_email(db, to, subject, body):
    nid = _record(db, "email", to, subject, body)
    user, pw = _env("SMTP_USER"), _env("SMTP_PASSWORD")
    if not (user and pw):
        _finish(db, nid, "not_configured")
        return
    try:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = _env("MAIL_FROM", user), to, subject
        msg.set_content(body)
        with smtplib.SMTP(_env("SMTP_HOST", "smtp.gmail.com"), int(_env("SMTP_PORT", "587")), timeout=8) as s:
            s.starttls()
            s.login(user, pw)
            s.send_message(msg)
        _finish(db, nid, "sent")
    except Exception as e:  # never block the order
        log.warning("email failed: %s", e)
        _finish(db, nid, "failed", str(e)[:200])


def send_whatsapp(db, phone10, body):
    to = "91" + phone10[-10:]
    nid = _record(db, "whatsapp", to, None, body)
    token, pid = _env("WHATSAPP_TOKEN"), _env("WHATSAPP_PHONE_ID")
    if not (token and pid):
        _finish(db, nid, "not_configured")
        return
    try:
        req = urllib.request.Request(
            "https://graph.facebook.com/v21.0/%s/messages" % pid,
            data=json.dumps({"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body}}).encode(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=8).read()
        _finish(db, nid, "sent")
    except Exception as e:
        log.warning("whatsapp failed: %s", e)
        _finish(db, nid, "failed", str(e)[:200])


def _summary(o):
    return ("Order %s\n%d x %s (%s L) %s\nDelivery: %s, %s\nArea: %s, %s\nAddress: %s\nCustomer: %s, %s\n"
            "Total: Rs %s (%s)\nFulfilled by: %s" % (
                o["code"], o["quantity"], o["size_label"], format(o["litres"], ","), o["water_name"],
                o["delivery_date"], o["slot_label"], o["area_name"], o["pincode"], o["address_line"],
                o["customer_name"], o["phone"], format(o["total"], ","), o["payment_method"],
                o["provider_name"] or "TankerX own fleet"))


def order_placed(o):
    try:
        db = get_db()
        s = _summary(o)
        send_email(db, _env("ADMIN_EMAIL_TO", ADMIN_EMAIL), "New TankerX order " + o["code"], "New order received.\n\n" + s)
        send_email(db, _env("PROVIDER_EMAIL_TO", PROVIDER_EMAIL), "New booking for provider: " + o["code"],
                   "A customer booked through TankerX.\n\n" + s)
        if o["email"]:
            send_email(db, o["email"], "Your TankerX order " + o["code"],
                       "Thanks for ordering with TankerX!\n\n" + s + "\n\nTrack it any time with your order number and mobile number.")
        send_whatsapp(db, o["phone"], "TankerX: your order %s is placed for %s, %s. Total Rs %s. Fulfilled by %s. "
                      "Track it on the TankerX website." % (o["code"], o["delivery_date"], o["slot_label"],
                                                           format(o["total"], ","), o["provider_name"] or "TankerX"))
        send_whatsapp(db, _env("ADMIN_PHONE", ADMIN_PHONE), "New TankerX order " + o["code"] + "\n" + s)
    except Exception:
        log.exception("notification error")


def status_changed(o, status):
    try:
        db = get_db()
        send_whatsapp(db, o["phone"], "TankerX: order %s is now %s." % (o["code"], status))
        if o["email"]:
            send_email(db, o["email"], "TankerX order %s: %s" % (o["code"], status), "Your order %s is now %s." % (o["code"], status))
    except Exception:
        log.exception("notification error")

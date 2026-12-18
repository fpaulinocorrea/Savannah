"""The guest website: your two homes, live prices from Hospitable, book and pay, or just ask.

Pages live in site/ (plain HTML, CSS and a little JavaScript, no build step).
Everything a visitor can reach is under /site. On its own public address (Settings → Website),
the whole address is the website and nothing else of Savannah can be reached from it.

What lands in Savannah:
- A question → a new conversation in Guests (channel Direct), with a suggested reply.
- A booking → the same, plus the payment (Stripe Checkout). Once it's paid (or you confirm a request
  to book), it becomes a manual reservation in Hospitable: the nights close so Airbnb and Vrbo can't
  sell them, and Hospitable's smart-lock rules make the door code like for any other stay.
  If Hospitable won't take the reservation, the nights are only blocked and you're told why.
The guest gets a private link to their conversation; your replies from Savannah show up there,
and they get an email with the reply and the link (server/mailer.py), so they know to look.
"""

import asyncio
import json
import logging
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from . import config, conversations, mailer
from .auth import require_login
from .db import engine, get_setting, set_setting, utcnow
from .hospitable import Hospitable, HospitableError

log = logging.getLogger("savannah.site")
router = APIRouter()

SITE_DIR = config.ROOT / "site"
PREFIX = "site-"  # conversation ids made by the website
HOLD_MINUTES = 35  # a booking waiting on payment keeps its nights this long (Stripe's checkout lasts 30)
MAX_NIGHTS = 60
DAYS_AHEAD = 365

# The two homes. Facts come from your Hospitable listings; nothing private (wifi, door codes) is here.
HOMES = {
    "craftsman": {
        "id": "584f46b1-ee58-4d02-b78c-f291b178a39c",
        "name": "The Craftsman House",
        "cleaning_cents": 20000,
    },
    "cottage": {
        "id": "aaf713a3-0a11-41d9-baa0-5e5d8eb59478",
        "name": "The Cottage",
        "cleaning_cents": 11000,
    },
}
BOOKED = ("paid", "confirmed")  # a website stay that's happening
DEFAULT_TAX = 11.65  # % on nights and cleaning: what Airbnb collected on your recent Englewood stays. Confirm it.


class SiteRequest(SQLModel, table=True):
    """One visitor thread from the website: a question or a booking."""

    id: str = Field(primary_key=True)  # also the conversation id in Guests
    token: str = Field(index=True, unique=True)  # the guest's private link
    kind: str = "message"  # message | booking
    home: str = ""
    arrival: str = ""
    departure: str = ""
    guests: int = 0
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    email: str = ""
    amount_cents: int = 0
    breakdown: str = ""  # JSON of the quote shown to the guest
    # message: open · booking: pending → paid | expired | requested (no card payments set up) → confirmed (by you)
    # · any booked stay → cancelled
    status: str = Field(default="open", index=True)
    stripe_session: str = ""
    blocked: str = ""  # "" | reserved (a Hospitable reservation) | ok (nights only blocked) | the error from Hospitable
    #                  after a cancellation: cancelled | cancel-failed: <why> (retried by the watcher)
    hospitable_id: str = ""  # the manual reservation's uuid in Hospitable
    hospitable_code: str = ""  # its confirmation code, as Hospitable shows it
    # the guest portal (Dec 2026): whose stay it is, its invoice, its money, and how it ended
    account_id: str = Field(default="", index=True)
    invoice_number: str = ""
    paid_cents: int = 0
    refunded_cents: int = 0
    cancelled_at: datetime | None = None
    cancelled_by: str = ""  # guest | host | hospitable
    emailed: str = ""  # emails already sent about it: booked, changed:<id>, cancelled
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ---------- settings ----------


# Vrbo has no way to read ratings, so Felipe types them in Settings; these are the figures on Dec 17, 2026
VRBO_DEFAULT = {"craftsman": {"rating": 10.0, "count": 9}, "cottage": {"rating": 9.2, "count": 12}}


def settings(db: Session) -> dict:
    try:
        s = json.loads(get_setting(db, "site_settings") or "{}")
    except ValueError:
        s = {}
    fees = s.get("cleaning_cents") or {}
    return {
        "host": s.get("host", ""),
        "brand": s.get("brand") or "South Pearl",
        "tax_percent": float(s["tax_percent"]) if "tax_percent" in s else DEFAULT_TAX,
        "tax_confirmed": bool(s.get("tax_confirmed")),
        "cleaning_cents": {k: int(fees.get(k, h["cleaning_cents"])) for k, h in HOMES.items()},
        "vrbo": {k: {**VRBO_DEFAULT[k], **((s.get("vrbo") or {}).get(k) or {})} for k in HOMES},
        "stripe": bool(get_setting(db, "stripe_key")),
        "email": bool(get_setting(db, "resend_key")),
        "mail_from": get_setting(db, "mail_from") or "",
        "stripe_test": (get_setting(db, "stripe_key") or "").startswith("sk_test"),
        "google": site_google(db),
        "google_client_id": get_setting(db, "google_client_id") or "",
        "invoice": {"business": s.get("invoice_business", ""), "address": s.get("invoice_address", "")},
    }


def site_google(db: Session) -> bool:
    """Google sign-in shows once Felipe has saved the OAuth client in Settings → Website."""
    return bool(get_setting(db, "google_client_id") and get_setting(db, "google_client_secret"))


_host_cache = {"at": 0.0, "host": ""}


def site_host() -> str:
    if time.time() - _host_cache["at"] > 30:
        with Session(engine) as db:
            _host_cache.update(at=time.time(), host=settings(db)["host"])
    return _host_cache["host"]


# ---------- the calendar, from Hospitable ----------

_cal: dict[str, tuple[float, list[dict]]] = {}
_cal_lock = asyncio.Lock()
CAL_FRESH = 300  # seconds


async def _calendar(home: str, fresh: bool = False) -> list[dict]:
    """Every day for a year: available, price, minimum stay, closed for check-in or check-out."""
    async with _cal_lock:
        hit = _cal.get(home)
        if hit and not fresh and time.time() - hit[0] < CAL_FRESH:
            return hit[1]
        with Session(engine) as db:
            token = get_setting(db, "hospitable_token")
        if not token:
            raise HTTPException(503, "Booking is closed for a moment. Message us instead.")
        start = date.today()
        days: list[dict] = []
        try:
            async with Hospitable(token) as api:
                for chunk in range(0, DAYS_AHEAD, 90):  # a few smaller asks instead of one big one
                    a, b = start + timedelta(days=chunk), start + timedelta(days=min(chunk + 89, DAYS_AHEAD))
                    data = await api._request("GET", f"/properties/{HOMES[home]['id']}/calendar",
                                              params={"start_date": a.isoformat(), "end_date": b.isoformat()})
                    for d in (data.get("data") or {}).get("days") or []:
                        st = d.get("status") or {}
                        days.append({
                            "date": d["date"],
                            "available": bool(st.get("available")),
                            "price": int(((d.get("price") or {}).get("amount")) or 0),
                            "min_stay": int(d.get("min_stay") or 1),
                            "no_checkin": bool(d.get("closed_for_checkin")),
                            "no_checkout": bool(d.get("closed_for_checkout")),
                        })
        except HospitableError as e:
            log.warning("calendar for %s: %s", home, e)
            if hit:
                return hit[1]
            raise HTTPException(503, "Couldn't load the calendar just now. Try again in a minute.")
        seen = set()
        days = [d for d in days if not (d["date"] in seen or seen.add(d["date"]))]
        _cal[home] = (time.time(), days)
        return days


def _held(db: Session, home: str, exclude: str = "") -> set[str]:
    """Nights held by website bookings: paid ones, and ones waiting on payment right now."""
    cutoff = utcnow() - timedelta(minutes=HOLD_MINUTES)
    rows = db.exec(select(SiteRequest).where(SiteRequest.home == home, SiteRequest.kind == "booking",
                                             SiteRequest.status.in_(["pending", *BOOKED]))).all()
    out = set()
    for r in rows:
        if r.id == exclude:
            continue
        made = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        if r.status == "pending" and made < cutoff:
            continue
        out |= set(_nights(r.arrival, r.departure))
    # a change waiting on its payment holds its new nights too
    from .stay_money import StayChange
    for c in db.exec(select(StayChange).where(StayChange.status.in_(["pending_payment", "applying"]))).all():
        if c.request_id == exclude or _aware(c.created_at) < cutoff:
            continue
        owner = db.get(SiteRequest, c.request_id)
        if owner and owner.home == home:
            out |= set(_nights(c.to_arrival, c.to_departure))
    return out


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _nights(arrival: str, departure: str) -> list[str]:
    a, b = date.fromisoformat(arrival), date.fromisoformat(departure)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days)]


def _home(key: str) -> str:
    if key not in HOMES:
        raise HTTPException(404, "We don't know that home.")
    return key


def _quote(days: list[dict], held: set[str], s: dict, home: str, arrival: str, departure: str, guests: int) -> dict:
    """The price for these dates, or the reason they can't be booked, in plain words."""
    try:
        a, b = date.fromisoformat(arrival), date.fromisoformat(departure)
    except ValueError:
        raise HTTPException(422, "Pick your dates.")
    if a < date.today():
        raise HTTPException(422, "That arrival date has passed.")
    n = (b - a).days
    if n < 1:
        raise HTTPException(422, "Check-out has to be after check-in.")
    if n > MAX_NIGHTS:
        raise HTTPException(422, f"For stays over {MAX_NIGHTS} nights, send us a message.")
    by_date = {d["date"]: d for d in days}
    first = by_date.get(arrival)
    if not first:
        raise HTTPException(422, "Those dates are too far ahead to book online. Send us a message.")
    if first["no_checkin"]:
        raise HTTPException(422, "Check-in isn't possible that day. Try another.")
    last_day = by_date.get(departure)
    if last_day and last_day["no_checkout"]:
        raise HTTPException(422, "Check-out isn't possible that day. Try another.")
    if n < first["min_stay"]:
        raise HTTPException(422, f"Stays starting that day are {first['min_stay']} nights or more.")
    nights = []
    for iso in _nights(arrival, departure):
        d = by_date.get(iso)
        if not d or not d["available"] or iso in held or d["price"] <= 0:
            raise HTTPException(409, "Some of those nights are taken. Pick other dates.")
        nights.append(d["price"])
    cap = CAPACITY.get(home)
    if guests < 1 or (cap and guests > cap):
        raise HTTPException(422, f"This home sleeps up to {cap}." if cap else "How many guests?")
    stay = sum(nights)
    cleaning = s["cleaning_cents"][home]
    taxes = round((stay + cleaning) * s["tax_percent"] / 100)
    return {
        "home": home, "name": HOMES[home]["name"], "arrival": arrival, "departure": departure, "guests": guests,
        "nights": n, "nightly": nights, "stay_cents": stay, "cleaning_cents": cleaning,
        "tax_percent": s["tax_percent"], "taxes_cents": taxes, "total_cents": stay + cleaning + taxes,
    }


CAPACITY = {"craftsman": 8, "cottage": 2}  # the guest limits on the Airbnb listings (Hospitable still says 6 for the Craftsman)


# ---------- small guards ----------

_hits: dict[str, list[float]] = {}


def _limit(request: Request, what: str, per_10min: int) -> None:
    ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")
    key, now = f"{what}:{ip}", time.time()
    recent = [t for t in _hits.get(key, []) if now - t < 600]
    if len(recent) >= per_10min:
        raise HTTPException(429, "That's a lot of tries. Wait a few minutes, or text us.")
    _hits[key] = recent + [now]


def _phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "1" + digits
    if not 11 <= len(digits) <= 15:
        raise HTTPException(422, "That phone number looks short. Include the area code, like 303 555 0142.")
    return "+" + digits


def _name(raw: str, which: str) -> str:
    v = re.sub(r"\s+", " ", (raw or "").strip())[:60]
    if not v:
        raise HTTPException(422, f"Add your {which}.")
    return v


def _base_url(request: Request) -> str:
    """Where the guest's browser reaches the website, for links back from Stripe and the private link."""
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    if host and host.split(":")[0] == site_host():
        return f"https://{host}/"
    return f"{proto}://{host}/site/"


def email_root(request: Request) -> str:
    """Where links in emails point. Only the address saved in Settings, never what a request claims to be,
    so nobody can get a reset link that leads to their own site. Before an address is saved, links work
    only for someone on this machine."""
    host = site_host()
    if host:
        return f"https://{host}/"
    raw = request.headers.get("host") or ""
    if raw.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]"):
        return f"http://{raw}/site/"
    raise HTTPException(503, "The website's address isn't saved yet.")


# ---------- landing in Savannah ----------


def _summary(r: SiteRequest) -> dict:
    kind = "stay" if r.kind == "booking" and r.status in BOOKED else "inquiry"
    if r.status == "cancelled":
        kind = "stay"
    status = {"paid": "confirmed", "confirmed": "confirmed", "pending": "waiting for payment", "requested": "request to book",
              "expired": "payment not finished", "cancelled": "cancelled"}.get(r.status, "inquiry")
    return {
        "id": r.id, "guest_name": f"{r.first_name} {r.last_name}".strip(), "photo": "",
        "property_name": HOMES[r.home]["name"] if r.home in HOMES else "",
        "platform": "website", "arrival": r.arrival, "departure": r.departure,
        "status": status, "kind": kind, "phone": r.phone, "guests": r.guests,
    }


def _note(r: SiteRequest) -> str:
    """The line Savannah adds to the conversation about the booking itself."""
    if r.kind != "booking":
        return ""
    total = f"${r.amount_cents / 100:,.2f}"
    when = f"{r.arrival} to {r.departure}, {r.guests} guest{'s' if r.guests != 1 else ''}"
    if r.status in BOOKED:
        if r.blocked == "reserved":
            block = (f"Added to Hospitable as manual reservation {r.hospitable_code or ''}, so the nights are closed "
                     "and Hospitable's smart lock makes the door code.").replace("  ", " ")
        elif r.blocked == "ok":
            block = ("Nights closed in Hospitable, but it wouldn't take the reservation, so there's no door code for "
                     "this stay. Add it in Hospitable as a manual booking.")
        else:
            block = f"Couldn't close these nights in Hospitable ({r.blocked or 'not tried yet'}). Block them now so no one else books them."
        how = "Booked and paid on your website" if r.status == "paid" else "Request to book you confirmed"
        return f"{how}: {when}, {total}. {block}"
    if r.status == "requested":
        return f"Request to book on your website: {when}, {total} quoted. Card payments aren't set up, so nothing was charged. Reply to confirm."
    if r.status == "expired":
        return f"Started booking {when} ({total}) but didn't finish paying. The nights are free again."
    if r.status == "cancelled":
        return ""  # the cancellation writes its own note
    return f"Booking {when} for {total}: waiting for payment."


def _land(r: SiteRequest, text: str = "", note: str = "", note_by_host: bool = False) -> None:
    """Write or update the conversation in Guests, and suggest a reply when the guest wrote.
    `note` adds one more line from Savannah (a change, a cancellation)."""
    from . import guestbook
    guestbook.mark_stale()  # the guest list picks up the visitor within minutes
    convo = conversations.load(r.id)
    msgs = convo["messages"] if convo else []
    for line, role in ((_note(r), "guest"), (note, "host" if note_by_host else "guest")):
        if line and not any(m.get("system") and m["body"] == line for m in msgs):
            msgs.append({"id": f"{r.id}-n{len(msgs)}", "role": role, "system": True, "body": line, "at": utcnow().isoformat()})
    if text:
        msgs.append({"id": f"{r.id}-g{len(msgs)}-{secrets.token_hex(3)}", "role": "guest", "body": text, "at": utcnow().isoformat()})
    summary = _summary(r)
    from . import sync

    async def go():
        try:
            draft_id = await sync._handle_conversation(summary, msgs)
            if draft_id:
                await sync.draft_for(draft_id)
        except Exception:
            log.exception("landing a website message")

    try:
        asyncio.get_running_loop().create_task(go())
    except RuntimeError:
        conversations.save(summary, msgs)


def is_site(reservation_id: str) -> bool:
    return reservation_id.startswith(PREFIX)


def deliver(reservation_id: str, text: str) -> dict:
    """Your reply to a website guest: saved to the conversation, shown on their private page,
    and emailed to them within a minute with the link back to it."""
    if not conversations.load(reservation_id):
        raise HTTPException(404, "Conversation not found.")
    mailer.reply_sent(reservation_id, text, lambda replies: _reply_email(reservation_id, replies))
    return {"id": f"{reservation_id}-h{secrets.token_hex(4)}", "created_at": utcnow().isoformat()}


def _page_link(r: SiteRequest) -> str:
    host = site_host()
    return f"https://{host}/conversation?t={r.token}" if host else ""


def _reply_email(request_id: str, replies: list[str]):
    """(to, subject, text, html) for Felipe's replies, or None when there's no email or public address."""
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        brand = settings(db)["brand"]
        if not r or not r.email or not mailer.configured(db):
            return None
    link = _page_link(r)
    if not link:
        return None
    text, body = mailer.page(brand=brand, greeting=f"Hi {r.first_name},", lead="Felipe replied to your message:",
                             quote=replies, link=link, button="Read and reply")
    return r.email, f"Felipe replied about your stay at {brand}", text, body


async def _receipt(request_id: str) -> None:
    """Right after a guest writes from the website: their message is in, and here's the link to keep."""
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        brand = settings(db)["brand"]
        if not r or not r.email or not mailer.configured(db):
            return
    link = _page_link(r)
    if not link:
        return
    text, body = mailer.page(brand=brand, greeting=f"Hi {r.first_name},",
                             lead="Felipe has your message. His reply will be on your private page, and we'll email you when it's there.",
                             quote=[], link=link, button="Open your page")
    try:
        await mailer.send(r.email, f"Your message to {brand}", text, body)
    except Exception as e:
        log.warning("receipt email for %s: %s", request_id, e)


# ---------- Stripe ----------

STRIPE = os.environ.get("STRIPE_API_BASE", "https://api.stripe.com/v1")  # tests point this at a stand-in


async def _stripe(method: str, path: str, key: str, data: dict | None = None, idem: str = "") -> dict:
    """One Stripe call. `idem` (an idempotency key) makes a retried payment or refund happen only once."""
    headers = {"Idempotency-Key": idem} if idem else {}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.request(method, STRIPE + path, data=data, auth=(key, ""), headers=headers)
    body = r.json() if r.content else {}
    if r.status_code >= 400:
        raise HTTPException(502, "Payment couldn't start: " + ((body.get("error") or {}).get("message") or f"Stripe said {r.status_code}."))
    return body


async def _checkout(r: SiteRequest, key: str, base: str, customer: str = "") -> str:
    q = json.loads(r.breakdown)
    data = {
        "mode": "payment",
        # a signed-in guest lands on the stay in their account; anyone else on the stay's private page
        "success_url": f"{base}account/stays/{r.id}" if r.account_id else f"{base}booked?t={r.token}",
        "cancel_url": f"{base}booked?t={r.token}&back=1",
        "client_reference_id": r.id,
        "metadata[request]": r.id,
        "expires_at": str(int(time.time()) + 31 * 60),
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][unit_amount]": str(r.amount_cents),
        "line_items[0][price_data][product_data][name]": f"{q['name']}, {q['nights']} night{'s' if q['nights'] != 1 else ''}",
        "line_items[0][price_data][product_data][description]": f"{r.arrival} to {r.departure}. Nights, cleaning and {q['tax_percent']:g}% lodging and sales tax.",
        "payment_intent_data[description]": f"{q['name']} {r.arrival} to {r.departure}, {r.first_name} {r.last_name}",
        "payment_intent_data[metadata][request]": r.id,
    }
    if customer:  # a signed-in guest: the payment joins their Stripe customer, and they can save the card
        data["customer"] = customer
        data["saved_payment_method_options[payment_method_save]"] = "enabled"
    s = await _stripe("POST", "/checkout/sessions", key, data)
    r.stripe_session = s["id"]
    return s["url"]


def _reservation_body(r: SiteRequest, arrival: str = "", departure: str = "", guests: int = 0, quote: dict | None = None) -> dict:
    """The whole reservation as Hospitable takes it, to create it or (with new dates or guests) to replace it."""
    q = quote if quote is not None else (json.loads(r.breakdown) if r.breakdown else {})
    body = {
        "property_id": HOMES[r.home]["id"],
        "check_in": arrival or r.arrival,
        "check_out": departure or r.departure,
        "guests": {"adults": max(1, guests or r.guests)},
        "guest": {"first_name": r.first_name, "last_name": r.last_name, "email": r.email, "phone": r.phone or None},
        "channel": "website",
        "notes": f"Booked on the website ({'paid by card' if r.status == 'paid' else 'request you confirmed'}). Savannah {r.id}.",
        # Hospitable takes amounts in cents, like the quote.
        "financials": {
            "accommodation": int(q.get("stay_cents", q.get("total_cents", r.amount_cents))),
            "cleaning_fee": int(q.get("cleaning_cents", 0)),
            "pass_through_taxes": int(q.get("taxes_cents", 0)),
            "currency": "USD",
        },
        "language": "en",
    }
    return body


async def _reserve(r: SiteRequest) -> tuple[str, str, str]:
    """Make the stay a manual reservation in Hospitable. Returns (blocked, uuid, code); falls back to blocking nights."""
    with Session(engine) as db:
        token = get_setting(db, "hospitable_token")
    if not token:
        return "Hospitable isn't connected", "", ""
    if r.email:
        try:
            async with Hospitable(token) as api:
                res = await api.create_reservation(_reservation_body(r))
            _cal.pop(r.home, None)
            return "reserved", str(res.get("id") or ""), str(res.get("platform_id") or res.get("code") or "")
        except HospitableError as e:
            log.warning("Hospitable wouldn't take website booking %s: %s", r.id, e)
    return await _block(r), "", ""


async def _confirm(request_id: str) -> SiteRequest:
    """A booking is happening (paid, or you confirmed it): put it in Hospitable and tell the conversation."""
    from . import stay_money
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        stay_money.ensure_invoice(db, r)
        db.refresh(r)
        if r.blocked == "reserved":
            return r
    blocked, hid, code = await _reserve(r)
    with Session(engine) as db:
        row = db.get(SiteRequest, request_id)
        row.blocked, row.hospitable_id, row.hospitable_code, row.updated_at = blocked, hid, code, utcnow()
        db.add(row)
        db.commit()
        db.refresh(row)
    await stay_money.notify(request_id, "booked")
    return row


async def _block(r: SiteRequest) -> str:
    """Close the booked nights in Hospitable so Airbnb and Vrbo stop selling them."""
    with Session(engine) as db:
        token = get_setting(db, "hospitable_token")
    if not token:
        return "Hospitable isn't connected"
    body = {"dates": [{"date": d, "available": False} for d in _nights(r.arrival, r.departure)]}
    try:
        async with Hospitable(token) as api:
            await api._request("PUT", f"/properties/{HOMES[r.home]['id']}/calendar", json=body)
    except HospitableError as e:
        return str(e)[:200]
    _cal.pop(r.home, None)
    return "ok"


_settle_lock = asyncio.Lock()


async def settle(request_id: str) -> None:
    """Look at one waiting payment: paid → confirm, close the nights, tell Savannah; expired → free the nights."""
    async with _settle_lock:
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            key = get_setting(db, "stripe_key")
            if not r or r.status != "pending" or not r.stripe_session or not key:
                return
            session_id = r.stripe_session
        try:
            s = await _stripe("GET", f"/checkout/sessions/{session_id}", key)
        except HTTPException:
            return
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            if s.get("payment_status") == "paid":
                r.status = "paid"
            elif s.get("status") == "expired":
                r.status = "expired"
            else:
                return
            r.updated_at = utcnow()
            db.add(r)
            db.commit()
            db.refresh(r)
            if not r.email:  # Stripe always asks for one; Hospitable needs it for the reservation
                r.email = ((s.get("customer_details") or {}).get("email") or "").strip()
                db.add(r)
                db.commit()
                db.refresh(r)
        if r.status == "paid":
            from . import guest_accounts, stay_money
            try:
                await stay_money.record_charge(request_id, str(s.get("payment_intent") or ""), "booking")
            except HTTPException as e:
                log.warning("ledger for %s: %s", request_id, e.detail)
            with Session(engine) as db:
                row = db.get(SiteRequest, request_id)
                if not row.account_id and row.email:
                    acct = guest_accounts.by_email(db, row.email.lower())
                    if acct and row.email.lower() in guest_accounts.emails_of(db, acct):
                        row.account_id = acct.id
                        db.add(row)
                        db.commit()
            r = await _confirm(request_id)
        _land(r)


async def watcher() -> None:
    """Every two minutes: settle payments a guest finished (or gave up on) after closing the tab."""
    while True:
        await asyncio.sleep(120)
        try:
            with Session(engine) as db:
                ids = [x.id for x in db.exec(select(SiteRequest).where(SiteRequest.status == "pending")).all()]
            for i in ids:
                await settle(i)
        except Exception:
            log.exception("website payments")


# ---------- what the website asks for ----------


_reviews: dict = {"at": 0.0, "data": None}
REVIEWS_FRESH = 12 * 3600


def _pick_quotes(items: list[dict], n: int = 3) -> list[dict]:
    """Recent five-star reviews short enough to read at a glance, first names only."""
    out = []
    for i in sorted(items, key=lambda x: x.get("reviewed_at") or "", reverse=True):
        p = i.get("public") or {}
        text = re.sub(r"\s+", " ", (p.get("review") or "")).strip()
        first = ((i.get("guest") or {}).get("first_name") or "").split(",")[0].strip()
        if p.get("rating") != 5 or not first or not 50 <= len(text) <= 130:
            continue
        out.append({"name": first, "when": (i.get("reviewed_at") or "")[:7], "text": text})
        if len(out) == n:
            break
    return out


@router.get("/site/api/reviews")
async def reviews():
    """Each home's Airbnb rating and a few recent guest words, from the reviews Hospitable keeps,
    plus the Vrbo ratings typed in Settings (Vrbo offers no way to read them)."""
    with Session(engine) as db:
        vrbo = settings(db)["vrbo"]
    return {**await _airbnb_reviews(), "vrbo": vrbo}


async def _airbnb_reviews() -> dict:
    if _reviews["data"] and time.time() - _reviews["at"] < REVIEWS_FRESH:
        return _reviews["data"]
    with Session(engine) as db:
        token = get_setting(db, "hospitable_token")
    if not token:
        return {}
    data = {}
    try:
        async with Hospitable(token) as api:
            for key, h in HOMES.items():
                items = await api._all_pages(f"/properties/{h['id']}/reviews", [("include", "guest")])
                rated = [r["public"]["rating"] for r in items if (r.get("public") or {}).get("rating")]
                if rated:
                    data[key] = {"count": len(rated), "average": round(sum(rated) / len(rated), 2), "quotes": _pick_quotes(items)}
    except HospitableError as e:
        log.warning("reviews: %s", e)
        return _reviews["data"] or {}
    _reviews.update(at=time.time(), data=data)
    return data


@router.get("/site/api/homes")
def homes():
    with Session(engine) as db:
        s = settings(db)
    return {"brand": s["brand"], "booking": "pay" if s["stripe"] else "request", "google": s["google"],
            "homes": {k: {"name": h["name"], "sleeps": CAPACITY[k], "cleaning_cents": s["cleaning_cents"][k]} for k, h in HOMES.items()},
            "tax_percent": s["tax_percent"]}


@router.get("/site/api/calendar/{home}")
async def calendar(home: str):
    home = _home(home)
    days = await _calendar(home)
    with Session(engine) as db:
        held = _held(db, home)
    return {"home": home, "days": [{**d, "available": d["available"] and d["date"] not in held} for d in days]}


class QuoteBody(BaseModel):
    home: str
    arrival: str
    departure: str
    guests: int = 1


@router.post("/site/api/quote")
async def quote(body: QuoteBody):
    home = _home(body.home)
    days = await _calendar(home)
    with Session(engine) as db:
        return _quote(days, _held(db, home), settings(db), home, body.arrival, body.departure, body.guests)


class MessageBody(BaseModel):
    first_name: str
    last_name: str
    phone: str
    email: str = ""
    text: str
    home: str = ""
    arrival: str = ""
    departure: str = ""
    company: str = ""  # left empty by people; filled by robots


@router.post("/site/api/message")
async def message(body: MessageBody, request: Request):
    _limit(request, "message", 5)
    text = (body.text or "").strip()[:4000]
    if body.company:
        return {"ok": True, "link": ""}  # a robot: say nothing
    if len(text) < 2:
        raise HTTPException(422, "Write your message.")
    r = SiteRequest(id=PREFIX + secrets.token_hex(8), token=secrets.token_urlsafe(18), kind="message",
                    home=body.home if body.home in HOMES else "", first_name=_name(body.first_name, "first name"),
                    last_name=_name(body.last_name, "last name"), phone=_phone(body.phone), email=_email(body.email))
    if body.arrival and body.departure:
        r.arrival, r.departure = body.arrival[:10], body.departure[:10]
    with Session(engine) as db:
        db.add(r)
        db.commit()
        db.refresh(r)
    _land(r, text)
    asyncio.get_running_loop().create_task(_receipt(r.id))
    return {"ok": True, "link": f"{_base_url(request)}conversation?t={r.token}"}


class BookBody(QuoteBody):
    first_name: str
    last_name: str
    phone: str
    email: str = ""
    note: str = ""
    company: str = ""


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _email(raw: str) -> str:
    e = (raw or "").strip()
    if not EMAIL.match(e) or len(e) > 200:
        raise HTTPException(422, "Check your email address.")
    return e


@router.post("/site/api/book")
async def book(body: BookBody, request: Request):
    _limit(request, "book", 8)
    if body.company:
        raise HTTPException(422, "Something went wrong. Try again.")
    home = _home(body.home)
    first, last, phone = _name(body.first_name, "first name"), _name(body.last_name, "last name"), _phone(body.phone)
    email = _email(body.email)
    from . import guest_accounts
    with Session(engine) as db:  # a signed-in guest with a confirmed email: the stay is theirs from the start
        acct = guest_accounts.current(db, request)
        account_id = acct.id if acct and acct.email_verified_at else ""
        if account_id:
            email = acct.email
            if not acct.phone:
                acct.phone = phone
                db.add(acct)
                db.commit()
    days = await _calendar(home, fresh=True)  # check Hospitable again right before taking money
    with Session(engine) as db:
        s = settings(db)
        q = _quote(days, _held(db, home), s, home, body.arrival, body.departure, body.guests)
        key = get_setting(db, "stripe_key")
        r = SiteRequest(id=PREFIX + secrets.token_hex(8), token=secrets.token_urlsafe(18), kind="booking", home=home,
                        arrival=q["arrival"], departure=q["departure"], guests=q["guests"], first_name=first,
                        last_name=last, phone=phone, email=email, amount_cents=q["total_cents"], breakdown=json.dumps(q),
                        status="pending" if key else "requested", account_id=account_id)
        base = _base_url(request)
        url = ""
        if key:
            customer = await guest_accounts.stripe_customer(account_id) if account_id else ""
            url = await _checkout(r, key, base, customer)
        db.add(r)
        db.commit()
        db.refresh(r)
    _land(r, (body.note or "").strip()[:2000])
    link = f"{base}account/stays/{r.id}" if account_id else f"{base}conversation?t={r.token}"
    return {"pay_url": url, "link": link, "status": r.status}


def _by_token(db: Session, token: str) -> SiteRequest:
    r = db.exec(select(SiteRequest).where(SiteRequest.token == token)).first() if token else None
    if not r:
        raise HTTPException(404, "We couldn't find that conversation.")
    return r


@router.get("/site/api/thread")
async def thread(t: str):
    with Session(engine) as db:
        r = _by_token(db, t)
        rid, pending = r.id, r.status == "pending"
    if pending:
        await settle(rid)
    with Session(engine) as db:
        r = _by_token(db, t)
        convo = conversations.load(r.id) or {"messages": []}
        q = json.loads(r.breakdown) if r.breakdown else None
        return {
            "first_name": r.first_name, "kind": r.kind, "status": r.status, "home": HOMES.get(r.home, {}).get("name", ""),
            "in_account": bool(r.account_id),
            "arrival": r.arrival, "departure": r.departure, "guests": r.guests, "quote": q,
            "messages": [{"from": "host" if m["role"] == "host" else "you", "body": m["body"], "at": m["at"]}
                         for m in convo["messages"] if not m.get("system")],
        }


class ReplyBody(BaseModel):
    text: str


@router.post("/site/api/thread")
async def guest_reply(t: str, body: ReplyBody, request: Request):
    _limit(request, "reply", 10)
    text = (body.text or "").strip()[:4000]
    if not text:
        raise HTTPException(422, "Write your message.")
    with Session(engine) as db:
        r = _by_token(db, t)
    _land(r, text)
    await asyncio.sleep(0.2)
    return {"ok": True}


# ---------- the pages ----------

PAGES = {"": "index.html", "booked": "conversation.html", "conversation": "conversation.html",
         "signin": "signin.html", "privacy": "privacy.html", "account": "account.html"}
BASED = {"signin.html", "privacy.html", "account.html"}  # pages whose links are relative to the site's root


@router.get("/site")
def site_root():
    return JSONResponse(status_code=308, content={}, headers={"Location": "/site/"})


@router.get("/site/{path:path}")
def site_files(path: str, request: Request):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found.")
    key = path.strip("/")
    page = PAGES.get(key) or ("account.html" if key.startswith("account/") else None)
    if page in BASED:
        # The portal's addresses run deep (account/stays/…), so the page names the site's root for its links:
        # "/" on the website's own address, "/site/" anywhere else.
        from fastapi.responses import HTMLResponse
        root = "/" + _base_url(request).split("://", 1)[-1].split("/", 1)[-1]
        html = (SITE_DIR / page).read_text().replace('<base href="/">', f'<base href="{root}">', 1)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
    if page:
        return FileResponse(SITE_DIR / page, headers={"Cache-Control": "no-cache"})
    target = (SITE_DIR / path).resolve()
    if target.is_file() and SITE_DIR.resolve() in target.parents and not any(part.startswith(".") for part in target.relative_to(SITE_DIR.resolve()).parts):
        cache = "public, max-age=604800" if "/photos/" in f"/{path}" else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    return FileResponse(SITE_DIR / "index.html", status_code=404, headers={"Cache-Control": "no-cache"})


async def only_the_website(request: Request, call_next):
    """On the website's own address, every path is the website's; the rest of Savannah stays private."""
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].lower()
    wanted = site_host()
    if wanted and host == f"www.{wanted}":  # www is a common way in: send it to the one true address
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"https://{wanted}{request.url.path}{query}", status_code=301)
    if wanted and host == wanted and not request.url.path.startswith("/site/"):
        request.scope["path"] = "/site" + (request.url.path if request.url.path != "/" else "/")
        request.scope["raw_path"] = request.scope["path"].encode()
    return await call_next(request)


# ---------- Settings → Website (signed in) ----------


@router.get("/api/site")
def site_settings(db: Session = Depends(require_login)):
    s = settings(db)
    recent = db.exec(select(SiteRequest).order_by(SiteRequest.created_at.desc()).limit(8)).all()
    from . import guest_accounts
    return {**s, "homes": {k: h["name"] for k, h in HOMES.items()}, "accounts": guest_accounts.accounts_summary(db),
            "recent": [{"id": r.id, "kind": r.kind, "status": r.status, "name": f"{r.first_name} {r.last_name}",
                        "home": HOMES.get(r.home, {}).get("name", ""), "arrival": r.arrival, "departure": r.departure,
                        "amount_cents": r.amount_cents, "blocked": r.blocked, "hospitable_code": r.hospitable_code,
                        "at": r.created_at.isoformat()} for r in recent]}


@router.get("/api/site/booking/{request_id}")
def site_booking(request_id: str, db: Session = Depends(require_login)):
    """The website booking behind a conversation in Guests, for its Confirm button."""
    r = db.get(SiteRequest, request_id)
    if not r or r.kind != "booking":
        raise HTTPException(404, "Not a website booking.")
    return {"status": r.status, "blocked": r.blocked, "hospitable_code": r.hospitable_code, "email": r.email}


@router.post("/api/site/booking/{request_id}/confirm")
async def confirm_booking(request_id: str, db: Session = Depends(require_login)):
    """You said yes to a request to book (no card payment): it becomes a Hospitable reservation."""
    r = db.get(SiteRequest, request_id)
    if not r or r.kind != "booking":
        raise HTTPException(404, "Not a website booking.")
    if r.status not in ("requested", "confirmed"):
        raise HTTPException(409, "Only a request to book can be confirmed here.")
    if r.status == "requested":
        r.status, r.updated_at = "confirmed", utcnow()
        db.add(r)
        db.commit()
    r = await _confirm(request_id)
    _land(r)
    return {"status": r.status, "blocked": r.blocked, "hospitable_code": r.hospitable_code, "email": r.email}


class SiteSettingsBody(BaseModel):
    host: str | None = None
    brand: str | None = None
    tax_percent: float | None = None
    cleaning_cents: dict[str, int] | None = None
    stripe_key: str | None = None
    vrbo: dict[str, dict[str, float]] | None = None
    resend_key: str | None = None
    mail_from: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    invoice_business: str | None = None
    invoice_address: str | None = None


FROM = re.compile(r"^(?:[^<>@]+<)?[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+>?$")


@router.post("/api/site")
def save_site_settings(body: SiteSettingsBody, db: Session = Depends(require_login)):
    try:
        s = json.loads(get_setting(db, "site_settings") or "{}")
    except ValueError:
        s = {}
    if body.host is not None:
        host = body.host.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        if host and (" " in host or "." not in host):
            raise HTTPException(422, "Type just the address, like stay.example.com")
        if host and host == (get_setting(db, "hook_host") or ""):
            raise HTTPException(422, "Use a different address from the one Hospitable alerts use.")
        s["host"] = host
    if body.brand is not None:
        s["brand"] = body.brand.strip()[:40]
    if body.tax_percent is not None:
        if not 0 <= body.tax_percent <= 30:
            raise HTTPException(422, "Tax should be between 0 and 30%.")
        s["tax_percent"], s["tax_confirmed"] = round(body.tax_percent, 3), True
    if body.cleaning_cents is not None:
        s["cleaning_cents"] = {k: max(0, int(v)) for k, v in body.cleaning_cents.items() if k in HOMES}
    if body.vrbo is not None:
        vrbo = {}
        for k, v in body.vrbo.items():
            if k not in HOMES:
                continue
            rating, count = float(v.get("rating", 0)), int(v.get("count", 0))
            if not 1 <= rating <= 10:
                raise HTTPException(422, "A Vrbo rating is out of 10, like 9.2.")
            if not 0 <= count <= 10000:
                raise HTTPException(422, "The Vrbo review count should be a whole number.")
            vrbo[k] = {"rating": round(rating, 1), "count": count}
        s["vrbo"] = vrbo
    if body.stripe_key is not None:
        key = body.stripe_key.strip()
        if key and not re.fullmatch(r"(sk|rk)_(live|test)_[A-Za-z0-9]+", key):
            raise HTTPException(422, "That doesn't look like a Stripe secret key (it starts with sk_live_ or sk_test_).")
        if key:
            set_setting(db, "stripe_key", key)
        else:
            from .db import delete_setting
            delete_setting(db, "stripe_key")
    if body.mail_from is not None:
        sender = re.sub(r"\s+", " ", body.mail_from.strip())
        if sender and not FROM.match(sender):
            raise HTTPException(422, "Write the from address like: Felipe <felipe@southpearlstays.com>")
        set_setting(db, "mail_from", sender)
    if body.resend_key is not None:
        key = body.resend_key.strip()
        from .db import delete_setting
        if key and not re.fullmatch(r"re_[A-Za-z0-9_]+", key):
            raise HTTPException(422, "That doesn't look like a Resend API key (it starts with re_).")
        if key:
            set_setting(db, "resend_key", key)
        else:
            delete_setting(db, "resend_key")
    if body.google_client_id is not None:
        cid = body.google_client_id.strip()
        if cid and not re.fullmatch(r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", cid):
            raise HTTPException(422, "That doesn't look like a Google Client ID (it ends in .apps.googleusercontent.com).")
        from .db import delete_setting
        set_setting(db, "google_client_id", cid) if cid else delete_setting(db, "google_client_id")
    if body.google_client_secret is not None:
        sec = body.google_client_secret.strip()
        if sec and not re.fullmatch(r"[A-Za-z0-9_\-]{16,100}", sec):
            raise HTTPException(422, "That doesn't look like a Google client secret (it usually starts with GOCSPX-).")
        from .db import delete_setting
        set_setting(db, "google_client_secret", sec) if sec else delete_setting(db, "google_client_secret")
    if body.invoice_business is not None:
        s["invoice_business"] = re.sub(r"\s+", " ", body.invoice_business.strip())[:100]
    if body.invoice_address is not None:
        s["invoice_address"] = body.invoice_address.strip()[:300]
    set_setting(db, "site_settings", json.dumps(s))
    _host_cache["at"] = 0
    return site_settings(db)


class TestMailBody(BaseModel):
    to: str


@router.post("/api/site/test-email")
async def test_email(body: TestMailBody, db: Session = Depends(require_login)):
    """Send a sample of what guests get, so you can see it arrive (and not in spam)."""
    to = _email(body.to)
    brand = settings(db)["brand"]
    host = settings(db)["host"]
    link = f"https://{host}/" if host else "https://example.com/"
    text, html_body = mailer.page(brand=brand, greeting="Hi,", lead="Felipe replied to your message:",
                                  quote=["This is a test from Savannah. When you reply to a website guest, they get an email like this, "
                                         "and the button opens their own conversation. A test has no conversation, so here it opens the website."],
                                  link=link, button="Open the website")
    try:
        await mailer.send(to, f"Test: Felipe replied about your stay at {brand}", text, html_body)
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return {"ok": True}

"""Money and changes for website stays: the refund policy, pricing a change, Stripe charges and refunds,
and doing a change or a cancellation in the right order.

The order always leaves the safe side standing when a step fails:
- Owing more: the guest pays first; then Hospitable moves the stay. If Hospitable refuses, the payment
  is refunded automatically and the stay keeps its dates.
- Owing less (or the same): Hospitable moves the stay first; only then is the difference refunded.
- Cancelling: the refund goes first (the guest's money), then Hospitable cancels. If Hospitable won't,
  the nights stay closed and Felipe gets a note; the watcher keeps trying.

Rules (agreed Dec 17, 2026, handoff/guest-portal/PLAN.md D3–D7):
- Cancel 5 days or more before check-in (3 pm Denver): everything back. Less than 5 days, before
  check-in: half of every night but the first, the whole cleaning fee, and the tax on those.
  After check-in: no self-serve cancel.
- Change dates freely until 5 days before check-in. Inside that, adding nights at the end still works,
  even during the stay; anything else goes to Felipe. Nights kept cost what was paid; new nights cost
  today's price; cleaning stays; tax is worked out again.
- Felipe cancelling from Savannah refunds everything.
"""

import asyncio
import json
import logging
import secrets
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlmodel import Field, Session, SQLModel, select

from .db import engine, get_setting, set_setting, utcnow

log = logging.getLogger("savannah.stays")

TZ = ZoneInfo("America/Denver")
FREE_DAYS = 5
CHECKIN, CHECKOUT = time(15), time(11)


class StayPayment(SQLModel, table=True):
    """One line of a stay's money: a charge or a refund, as Stripe has it."""

    id: str = Field(primary_key=True)
    request_id: str = Field(index=True)
    kind: str  # charge | refund
    amount_cents: int
    payment_intent: str = Field(default="", index=True)  # the charge it belongs to (a refund's too)
    stripe_id: str = ""  # the payment intent or the refund
    receipt_url: str = ""
    card: str = ""  # "Visa ending 4242"
    status: str = "succeeded"
    reason: str = ""  # booking | change | cancel | change-failed | host-cancel
    created_at: datetime = Field(default_factory=utcnow)


class StayChange(SQLModel, table=True):
    """A change of dates or guests: its history, and the one waiting on a payment."""

    id: str = Field(primary_key=True)
    request_id: str = Field(index=True)
    from_arrival: str
    from_departure: str
    from_guests: int
    to_arrival: str
    to_departure: str
    to_guests: int
    old_total: int
    new_total: int
    delta_cents: int
    breakdown: str = ""
    stripe_session: str = ""
    pay_url: str = ""  # Stripe's page for the difference, while it's open
    status: str = Field(default="pending_payment", index=True)  # pending_payment | applied | failed | expired
    error: str = ""
    created_at: datetime = Field(default_factory=utcnow)


# ---------- time ----------


def now() -> datetime:
    return datetime.now(TZ)


def checkin_at(arrival: str) -> datetime:
    return datetime.combine(date.fromisoformat(arrival), CHECKIN, TZ)


def checkout_at(departure: str) -> datetime:
    return datetime.combine(date.fromisoformat(departure), CHECKOUT, TZ)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _nights(arrival: str, departure: str) -> list[str]:
    a, b = date.fromisoformat(arrival), date.fromisoformat(departure)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days)]


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


# ---------- the ledger ----------


def ledger(db: Session, request_id: str) -> list[StayPayment]:
    return list(db.exec(select(StayPayment).where(StayPayment.request_id == request_id).order_by(StayPayment.created_at)).all())


def totals(db: Session, request_id: str) -> tuple[int, int]:
    rows = ledger(db, request_id)
    return (sum(p.amount_cents for p in rows if p.kind == "charge"), sum(p.amount_cents for p in rows if p.kind == "refund"))


def sync_totals(db: Session, r) -> None:
    r.paid_cents, r.refunded_cents = totals(db, r.id)
    db.add(r)
    db.commit()


def next_invoice(db: Session) -> str:
    year = date.today().year
    key = f"invoice_seq_{year}"
    n = int(get_setting(db, key) or "0") + 1
    set_setting(db, key, str(n))
    return f"SP-{year}-{n:04d}"


def ensure_invoice(db: Session, r) -> None:
    if not r.invoice_number and r.kind == "booking" and (r.status in ("paid", "confirmed") or r.paid_cents):
        r.invoice_number = next_invoice(db)
        db.add(r)
        db.commit()


async def _stripe(method: str, path: str, data: dict | None = None, idem: str = "") -> dict:
    from . import site_api
    with Session(engine) as db:
        key = get_setting(db, "stripe_key")
    if not key:
        raise HTTPException(503, "Card payments aren't set up right now. Message Felipe instead.")
    return await site_api._stripe(method, path, key, data, idem=idem)


def _card(charge: dict) -> str:
    c = ((charge or {}).get("payment_method_details") or {}).get("card") or {}
    if not c.get("last4"):
        return ""
    return f"{str(c.get('brand') or 'card').title()} ending {c['last4']}"


async def record_charge(request_id: str, payment_intent: str, reason: str) -> None:
    """Write a paid Stripe payment into the stay's ledger, once, with its receipt and card."""
    if not payment_intent:
        return None
    with Session(engine) as db:
        old = db.exec(select(StayPayment).where(StayPayment.stripe_id == payment_intent, StayPayment.kind == "charge")).first()
        if old:
            return None
    pi = await _stripe("GET", f"/payment_intents/{payment_intent}?expand[]=latest_charge")
    charge = pi.get("latest_charge") if isinstance(pi.get("latest_charge"), dict) else {}
    with Session(engine) as db:
        if db.exec(select(StayPayment).where(StayPayment.stripe_id == payment_intent, StayPayment.kind == "charge")).first():
            return None
        row = StayPayment(id="sp-" + secrets.token_hex(6), request_id=request_id, kind="charge",
                          amount_cents=int(pi.get("amount_received") or pi.get("amount") or 0), payment_intent=payment_intent,
                          stripe_id=payment_intent, receipt_url=str(charge.get("receipt_url") or ""), card=_card(charge),
                          reason=reason)
        db.add(row)
        db.commit()
        from .site_api import SiteRequest
        r = db.get(SiteRequest, request_id)
        if r:
            sync_totals(db, r)
            ensure_invoice(db, r)
        return None


async def backfill(request_id: str) -> None:
    """Stays paid before the ledger existed: read their payment from Stripe once."""
    from .site_api import SiteRequest
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        if not r or r.status != "paid" or not r.stripe_session or ledger(db, r.id):
            if r:
                ensure_invoice(db, r)
            return
        session_id = r.stripe_session
    try:
        s = await _stripe("GET", f"/checkout/sessions/{session_id}")
        await record_charge(request_id, str(s.get("payment_intent") or ""), "booking")
    except HTTPException as e:
        log.warning("ledger backfill for %s: %s", request_id, e.detail)


async def refund(request_id: str, cents: int, reason: str, key: str) -> int:
    """Give back `cents` across the stay's charges, newest first. Returns what Stripe accepted.
    Each refund carries an idempotency key, so a retry never pays out twice."""
    if cents <= 0:
        return 0
    with Session(engine) as db:
        rows = ledger(db, request_id)
    left, done = cents, 0
    try:
        for ch in sorted([p for p in rows if p.kind == "charge"], key=lambda p: p.created_at, reverse=True):
            if left <= 0:
                break
            back = sum(p.amount_cents for p in rows if p.kind == "refund" and p.payment_intent == ch.payment_intent)
            room = ch.amount_cents - back
            if room <= 0:
                continue
            amount = min(room, left)
            res = await _stripe("POST", "/refunds", {"payment_intent": ch.payment_intent, "amount": str(amount),
                                                      "metadata[request]": request_id, "metadata[reason]": reason},
                                idem=f"{key}-{ch.payment_intent}-{amount}")
            with Session(engine) as db:
                if not db.exec(select(StayPayment).where(StayPayment.stripe_id == res["id"])).first():
                    db.add(StayPayment(id="sp-" + secrets.token_hex(6), request_id=request_id, kind="refund", amount_cents=amount,
                                       payment_intent=ch.payment_intent, stripe_id=res["id"], receipt_url=ch.receipt_url,
                                       card=ch.card, status=str(res.get("status") or "succeeded"), reason=reason))
                    db.commit()
            left -= amount
            done += amount
    finally:  # even when a refund fails partway, the totals show what did go back
        with Session(engine) as db:
            from .site_api import SiteRequest
            r = db.get(SiteRequest, request_id)
            if r:
                sync_totals(db, r)
    return done


def refunded_for(request_id: str, reasons: tuple[str, ...]) -> int:
    with Session(engine) as db:
        return sum(p.amount_cents for p in ledger(db, request_id) if p.kind == "refund" and p.reason in reasons)


# ---------- the cancellation policy ----------


def cancel_quote(r, at: datetime | None = None, by: str = "guest") -> dict:
    """What comes back if this stay is cancelled now, in lines a guest can read."""
    at = at or now()
    net = max(0, (r.paid_cents or 0) - (r.refunded_cents or 0))
    base = {"net_paid": net, "free_until": (checkin_at(r.arrival) - timedelta(days=FREE_DAYS)).isoformat(),
            "checkin": checkin_at(r.arrival).isoformat()}
    if r.status not in ("paid", "confirmed", "requested"):
        return {**base, "allowed": False, "why": "This stay isn't booked, so there's nothing to cancel.", "refund_cents": 0, "lines": []}
    if by == "host":
        return {**base, "allowed": True, "full": True, "refund_cents": net, "lines": [{"label": "Everything paid", "cents": net}]}
    if at >= checkin_at(r.arrival):
        return {**base, "allowed": False, "why": "Your stay has started, so it can't be cancelled here. Message Felipe.", "refund_cents": 0, "lines": []}
    if r.status == "requested" or net == 0:
        return {**base, "allowed": True, "full": True, "refund_cents": 0, "lines": [], "nothing_paid": True}
    if checkin_at(r.arrival) - at >= timedelta(days=FREE_DAYS):
        return {**base, "allowed": True, "full": True, "refund_cents": net, "lines": [{"label": "Everything you paid", "cents": net}]}
    q = json.loads(r.breakdown or "{}")
    nightly = [int(x) for x in q.get("nightly") or []]
    later = nightly[1:]
    half = round(sum(later) / 2)
    cleaning = int(q.get("cleaning_cents") or 0)
    tax = round((half + cleaning) * float(q.get("tax_percent") or 0) / 100)
    lines = []
    if later:
        lines.append({"label": f"Night{'s' if len(later) > 1 else ''} {'2' if len(later) == 1 else f'2 to {len(nightly)}'}, half back", "cents": half})
    lines += [{"label": "Cleaning", "cents": cleaning}, {"label": "Tax on those", "cents": tax}]
    return {**base, "allowed": True, "full": False, "refund_cents": min(net, half + cleaning + tax), "lines": lines}


# ---------- what can change ----------


def change_rules(r, at: datetime | None = None) -> dict:
    """{dates: any | extend | none, guests: bool, why}"""
    at = at or now()
    if r.kind != "booking" or r.status not in ("paid", "confirmed", "requested"):
        return {"dates": "none", "guests": False, "why": "Only a booked stay can be changed."}
    if at >= checkout_at(r.departure):
        return {"dates": "none", "guests": False, "why": "This stay is over."}
    if json.loads(r.breakdown or "{}").get("moved_by_host"):
        return {"dates": "none", "guests": False, "why": "Felipe changed this stay's dates himself, so ask him for any other change."}
    if checkin_at(r.arrival) - at >= timedelta(days=FREE_DAYS):
        return {"dates": "any", "guests": True, "why": ""}
    return {"dates": "extend", "guests": True,
            "why": "Check-in is less than 5 days away, so you can add nights at the end here. For anything else, ask Felipe."}


def price_change(r, days: list[dict], held: set[str], arrival: str, departure: str, guests: int, tax_percent: float | None = None) -> dict:
    """The stay with new dates or guests: kept nights at what was paid, new nights at today's price."""
    from .site_api import CAPACITY, HOMES, MAX_NIGHTS
    rules = change_rules(r)
    try:
        a, b = date.fromisoformat(arrival), date.fromisoformat(departure)
    except ValueError:
        raise HTTPException(422, "Pick your dates.")
    n = (b - a).days
    if n < 1:
        raise HTTPException(422, "Check-out has to be after check-in.")
    if n > 60:
        raise HTTPException(422, f"For stays over {MAX_NIGHTS} nights, message Felipe.")
    cap = CAPACITY.get(r.home, 0)
    if guests < 1 or (cap and guests > cap):
        raise HTTPException(422, f"This home sleeps up to {cap}.")
    moved = arrival != r.arrival or departure != r.departure
    if moved:
        if rules["dates"] == "none":
            raise HTTPException(409, rules["why"])
        if rules["dates"] == "extend" and (arrival != r.arrival or departure < r.departure):
            raise HTTPException(409, rules["why"])
        if arrival != r.arrival and a < date.today():
            raise HTTPException(422, "That arrival date has passed.")
    elif not rules["guests"]:
        raise HTTPException(409, rules["why"])
    q = json.loads(r.breakdown or "{}")
    old = dict(zip(_nights(r.arrival, r.departure), [int(x) for x in q.get("nightly") or []]))
    by_date = {d["date"]: d for d in days}
    if arrival != r.arrival:
        first = by_date.get(arrival)
        if not first:
            raise HTTPException(422, "Those dates are too far ahead to book online. Message Felipe.")
        if first["no_checkin"]:
            raise HTTPException(422, "Check-in isn't possible that day. Try another.")
        if n < first["min_stay"] and arrival not in old:
            raise HTTPException(422, f"Stays starting that day are {first['min_stay']} nights or more.")
    if departure != r.departure:
        last = by_date.get(departure)
        if last and last["no_checkout"]:
            raise HTTPException(422, "Check-out isn't possible that day. Try another.")
    nightly = []
    for iso in _nights(arrival, departure):
        if iso in old:
            nightly.append(old[iso])
            continue
        d = by_date.get(iso)
        if not d or not d["available"] or iso in held or d["price"] <= 0:
            raise HTTPException(409, "Some of those nights are taken. Pick other dates.")
        nightly.append(d["price"])
    stay = sum(nightly)
    cleaning = int(q.get("cleaning_cents") or 0)
    pct = float(q.get("tax_percent") if q.get("tax_percent") is not None else (tax_percent or 0))
    taxes = round((stay + cleaning) * pct / 100)
    total = stay + cleaning + taxes
    return {
        "home": r.home, "name": HOMES[r.home]["name"], "arrival": arrival, "departure": departure, "guests": guests,
        "nights": n, "nightly": nightly, "stay_cents": stay, "cleaning_cents": cleaning, "tax_percent": pct,
        "taxes_cents": taxes, "total_cents": total, "old_total": r.amount_cents, "delta_cents": total - r.amount_cents,
        "kept": sum(1 for x in _nights(arrival, departure) if x in old), "added": sum(1 for x in _nights(arrival, departure) if x not in old),
        "moved": moved,
    }


# ---------- doing it ----------

_locks: dict[str, asyncio.Lock] = {}


def lock(request_id: str) -> asyncio.Lock:
    return _locks.setdefault(request_id, asyncio.Lock())


def pending_change(db: Session, request_id: str) -> StayChange | None:
    from .site_api import HOLD_MINUTES
    row = db.exec(select(StayChange).where(StayChange.request_id == request_id, StayChange.status == "pending_payment")).first()
    if row and utcnow() - _aware(row.created_at) > timedelta(minutes=HOLD_MINUTES + 30):
        row.status = "expired"  # long gone: Stripe's page lasts 30 minutes
        db.add(row)
        db.commit()
        return None
    return row


async def drop_pending(request_id: str) -> None:
    """Close a change that's waiting on payment, so its Stripe page can't take money any more.
    If it turns out it was paid just now, it's settled the usual way instead."""
    with Session(engine) as db:
        rows = [(c.id, c.stripe_session) for c in db.exec(select(StayChange).where(
            StayChange.request_id == request_id, StayChange.status == "pending_payment")).all()]
    for change_id, session in rows:
        if session:
            try:
                s = await _stripe("GET", f"/checkout/sessions/{session}")
                if s.get("payment_status") == "paid":
                    await _settle_locked(change_id)
                    continue
                if s.get("status") == "open":
                    await _stripe("POST", f"/checkout/sessions/{session}/expire")
            except HTTPException as e:
                # can't tell, so leave it waiting: the watcher settles or expires it
                raise HTTPException(409, "Your last change is still being paid. Try again in a minute.") from e
        with Session(engine) as db:
            row = db.get(StayChange, change_id)
            if row.status == "pending_payment":
                row.status = "expired"
                db.add(row)
                db.commit()


async def _move_in_hospitable(r, ch: StayChange, q: dict) -> str:
    """Put the new dates and guests into Hospitable. Returns "" or the reason it couldn't."""
    from . import site_api
    from .hospitable import Hospitable, HospitableError
    with Session(engine) as db:
        token = get_setting(db, "hospitable_token")
    if not token:
        return "Hospitable isn't connected"
    dates_moved = (ch.to_arrival, ch.to_departure) != (ch.from_arrival, ch.from_departure)
    try:
        async with Hospitable(token) as api:
            if r.hospitable_id:
                await api.update_reservation(r.hospitable_id, site_api._reservation_body(
                    r, arrival=ch.to_arrival, departure=ch.to_departure, guests=ch.to_guests, quote=q))
            elif r.blocked == "ok" and dates_moved:  # only the nights were ever closed: move the closed nights
                old, new = set(_nights(ch.from_arrival, ch.from_departure)), set(_nights(ch.to_arrival, ch.to_departure))
                if new - old:
                    await api._request("PUT", f"/properties/{site_api.HOMES[r.home]['id']}/calendar",
                                       json={"dates": [{"date": d, "available": False} for d in sorted(new - old)]})
                if old - new:
                    await api._request("PUT", f"/properties/{site_api.HOMES[r.home]['id']}/calendar",
                                       json={"dates": [{"date": d, "available": True} for d in sorted(old - new)]})
    except HospitableError as e:
        return str(e)[:200]
    site_api._cal.pop(r.home, None)
    return ""


def _save_moved(request_id: str, ch: StayChange, q: dict) -> None:
    from .site_api import SiteRequest
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        r.arrival, r.departure, r.guests = ch.to_arrival, ch.to_departure, ch.to_guests
        r.breakdown, r.amount_cents, r.updated_at = json.dumps(q), q["total_cents"], utcnow()
        db.add(r)
        row = db.get(StayChange, ch.id)
        row.status, row.error = "applied", ""
        db.add(row)
        db.commit()


def _span(a: str, b: str) -> str:
    da, db_ = date.fromisoformat(a), date.fromisoformat(b)
    return f"{da:%b} {da.day} to {db_:%b} {db_.day}" if da.month != db_.month else f"{da:%b} {da.day} to {db_.day}"


def _change_words(ch: StayChange) -> str:
    parts = []
    if (ch.to_arrival, ch.to_departure) != (ch.from_arrival, ch.from_departure):
        parts.append(f"dates to {_span(ch.to_arrival, ch.to_departure)} (were {_span(ch.from_arrival, ch.from_departure)})")
    if ch.to_guests != ch.from_guests:
        parts.append(f"guests to {ch.to_guests} (were {ch.from_guests})")
    return " and ".join(parts) or "nothing"


async def start_change(request_id: str, arrival: str, departure: str, guests: int, base: str, customer: str = "") -> dict:
    """Price the change again on the server and do it: straight away, or after Stripe takes the difference."""
    from . import site_api
    from .site_api import SiteRequest
    async with lock(request_id):
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            home = r.home
            waiting = pending_change(db, request_id)
        if waiting:  # a change they walked away from on Stripe's page: this one replaces it
            await drop_pending(request_id)
            with Session(engine) as db:
                if db.get(StayChange, waiting.id).status != "expired":
                    raise HTTPException(409, "Your last change was just paid, so it's going through. Look at your stay again in a moment.")
        days = await site_api._calendar(home, fresh=True)
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            q = price_change(r, days, site_api._held(db, r.home, exclude=r.id), arrival, departure, guests)
            if (q["arrival"], q["departure"], q["guests"]) == (r.arrival, r.departure, r.guests):
                raise HTTPException(422, "That's the stay you have. Pick different dates or guests.")
            by_card = r.status == "paid" or r.paid_cents > 0
            pay_first = q["delta_cents"] > 0 and by_card
            if pay_first and not get_setting(db, "stripe_key"):
                raise HTTPException(503, "Card payments aren't set up right now. Ask Felipe instead.")
            ch = StayChange(id="sc-" + secrets.token_hex(6), request_id=r.id, from_arrival=r.arrival, from_departure=r.departure,
                            from_guests=r.guests, to_arrival=q["arrival"], to_departure=q["departure"], to_guests=q["guests"],
                            old_total=r.amount_cents, new_total=q["total_cents"], delta_cents=q["delta_cents"],
                            breakdown=json.dumps(q), status="pending_payment" if pay_first else "applying")
            db.add(ch)
            db.commit()
            change_id = ch.id
        if pay_first:
            url = await _checkout_difference(request_id, change_id, q, base, customer)
            return {"status": "pay", "pay_url": url, "change": change_id}
        return await _apply(request_id, change_id, q)


async def _checkout_difference(request_id: str, change_id: str, q: dict, base: str, customer: str) -> str:
    from .site_api import SiteRequest
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        ch = db.get(StayChange, change_id)
    data = {
        "mode": "payment",
        "success_url": f"{base}account/stays/{r.id}?changed={ch.id}",
        "cancel_url": f"{base}account/stays/{r.id}/change?back={ch.id}",
        "client_reference_id": r.id,
        "metadata[request]": r.id, "metadata[change]": ch.id,
        "expires_at": str(int(datetime.now(timezone.utc).timestamp()) + 31 * 60),
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][unit_amount]": str(ch.delta_cents),
        "line_items[0][price_data][product_data][name]": f"{q['name']}: change to {_span(ch.to_arrival, ch.to_departure)}",
        "line_items[0][price_data][product_data][description]": "The difference for your new dates, cleaning and tax included.",
        "payment_intent_data[description]": f"{q['name']} change {ch.to_arrival} to {ch.to_departure}, {r.first_name} {r.last_name}",
        "payment_intent_data[metadata][request]": r.id, "payment_intent_data[metadata][change]": ch.id,
    }
    if customer:
        data["customer"] = customer
        data["saved_payment_method_options[payment_method_save]"] = "enabled"
    else:
        data["customer_email"] = r.email
    try:
        s = await _stripe("POST", "/checkout/sessions", data, idem=f"change-{ch.id}")
    except HTTPException:
        with Session(engine) as db:
            row = db.get(StayChange, ch.id)
            row.status, row.error = "failed", "Stripe wouldn't start the payment"
            db.add(row)
            db.commit()
        raise
    with Session(engine) as db:
        row = db.get(StayChange, ch.id)
        row.stripe_session, row.pay_url = s["id"], s.get("url") or ""
        db.add(row)
        db.commit()
    return s["url"]


async def _apply(request_id: str, change_id: str, q: dict) -> dict:
    """Move the stay in Hospitable, save it, refund anything owed back, and tell everyone."""
    from . import site_api
    from .site_api import SiteRequest
    with Session(engine) as db:
        ch = db.get(StayChange, change_id)
        r = db.get(SiteRequest, request_id)
    err = await _move_in_hospitable(r, ch, q)
    if err:
        with Session(engine) as db:
            row = db.get(StayChange, change_id)
            row.status, row.error = "failed", err
            db.add(row)
            db.commit()
        back = 0
        if ch.delta_cents > 0:  # they paid for a change that couldn't happen: give it back now
            try:
                back = await refund(request_id, ch.delta_cents, "change-failed", f"changefail-{ch.id}")
            except HTTPException as e:
                log.error("refunding failed change %s: %s", ch.id, e.detail)
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
        site_api._land(r, note=(f"The guest tried to change {_change_words(ch)}, but Hospitable refused: {err}. "
                                f"The stay keeps its old dates{f' and the {money(back)} they paid was refunded' if back else ''}."))
        raise HTTPException(409, "Hospitable wouldn't move your stay, so nothing changed"
                                 f"{' and your payment was refunded' if back else ''}. Message Felipe and he'll sort it out.")
    _save_moved(request_id, ch, q)
    back = 0
    if ch.delta_cents < 0:
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            paid = r.paid_cents > 0
        if paid:
            try:
                back = await refund(request_id, -ch.delta_cents, "change", f"change-{ch.id}")
            except HTTPException as e:
                log.error("refund after change %s: %s", ch.id, e.detail)
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        ensure_invoice(db, r)
        db.refresh(r)
    money_words = (f" They paid {money(ch.delta_cents)} more." if ch.delta_cents > 0 and ch.stripe_session else
                   f" {money(back)} refunded to their card." if back else
                   f" The total went from {money(ch.old_total)} to {money(ch.new_total)}." if ch.delta_cents else "")
    hosp = " Hospitable updated." if r.hospitable_id else ""
    site_api._land(r, note=f"{r.first_name} changed {_change_words(ch)} on the website.{money_words}{hosp}")
    await notify(request_id, "changed", change=ch, refunded=back)
    return {"status": "applied", "change": ch.id, "refunded_cents": back}


async def settle_change(change_id: str) -> None:
    """A change waiting on Stripe: paid → record it and move the stay; expired → let the nights go."""
    with Session(engine) as db:
        ch = db.get(StayChange, change_id)
        if not ch or ch.status != "pending_payment" or not ch.stripe_session:
            return
        request_id = ch.request_id
    async with lock(request_id):
        await _settle_locked(change_id)


async def _settle_locked(change_id: str) -> None:
    """settle_change's work, for a caller already holding the stay's lock."""
    with Session(engine) as db:
        ch = db.get(StayChange, change_id)
        if ch.status != "pending_payment":
            return
        request_id = ch.request_id
    try:
        s = await _stripe("GET", f"/checkout/sessions/{ch.stripe_session}")
    except HTTPException:
        return
    if s.get("payment_status") == "paid":
        await record_charge(request_id, str(s.get("payment_intent") or ""), "change")
        with Session(engine) as db:
            row = db.get(StayChange, change_id)
            row.status = "applying"
            db.add(row)
            db.commit()
        try:
            await _apply(request_id, change_id, json.loads(ch.breakdown))
        except HTTPException:
            pass  # already noted and refunded
    elif s.get("status") == "expired":
        with Session(engine) as db:
            row = db.get(StayChange, change_id)
            row.status = "expired"
            db.add(row)
            db.commit()


async def cancel(request_id: str, by: str = "guest") -> dict:
    """Cancel a stay: refund what the policy gives back, then cancel it in Hospitable."""
    from . import site_api
    from .site_api import SiteRequest
    async with lock(request_id):
        await backfill(request_id)
        with Session(engine) as db:
            first = cancel_quote(db.get(SiteRequest, request_id), by=by)
        if not first["allowed"]:
            raise HTTPException(409, first["why"])
        await drop_pending(request_id)  # so no change can still be paid for on a cancelled stay
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            q = cancel_quote(r, by=by)
            if not q["allowed"]:
                raise HTTPException(409, q["why"])
        reason = "host-cancel" if by == "host" else "cancel"
        # A full refund is worked out from what's still paid, so it's right on a retry. A late cancel's amount comes
        # from the policy, so what an earlier, half-finished try already gave back comes off it.
        want = q["refund_cents"] if q.get("full") else max(0, q["refund_cents"] - refunded_for(request_id, ("cancel", "host-cancel")))
        back = 0
        if want:
            try:
                back = await refund(request_id, want, reason, f"cancel-{request_id}")
            except HTTPException as e:
                raise HTTPException(502, f"The refund didn't go through, so your stay is still booked. Try again in a minute. ({e.detail})")
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
            r.status, r.cancelled_at, r.cancelled_by, r.updated_at = "cancelled", utcnow(), by, utcnow()
            db.add(r)
            db.commit()
            db.refresh(r)
        await release(request_id)
        with Session(engine) as db:
            r = db.get(SiteRequest, request_id)
        who = "Felipe cancelled" if by == "host" else f"{r.first_name} cancelled"
        free = " (no charge had been made)" if not q["refund_cents"] and q.get("nothing_paid") else ""
        hosp = (" Cancelled in Hospitable too." if r.blocked == "cancelled" else
                f" Hospitable didn't take the cancellation ({r.blocked.removeprefix('cancel-failed: ')}), so the nights are still closed there: cancel it in Hospitable." if r.blocked.startswith("cancel-failed") else "")
        site_api._land(r, note=f"{who} the stay {_span(r.arrival, r.departure)} on the website. {money(back)} refunded{free}.{hosp}",
                       note_by_host=by == "host")
        await notify(request_id, "cancelled", refunded=back)
        return {"status": "cancelled", "refunded_cents": back}


async def release(request_id: str) -> None:
    """After a cancellation: cancel the Hospitable reservation, or open the nights that were only closed."""
    from . import site_api
    from .hospitable import Hospitable, HospitableError
    from .site_api import SiteRequest
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        token = get_setting(db, "hospitable_token")
    if r.blocked == "cancelled":
        return
    result = "cancelled"
    if token and (r.hospitable_id or r.blocked == "ok" or r.blocked.startswith("cancel-failed")):
        try:
            async with Hospitable(token) as api:
                if r.hospitable_id:
                    await api.cancel_reservation(r.hospitable_id)
                else:
                    await api._request("PUT", f"/properties/{site_api.HOMES[r.home]['id']}/calendar",
                                       json={"dates": [{"date": d, "available": True} for d in _nights(r.arrival, r.departure)]})
        except HospitableError as e:
            result = f"cancel-failed: {str(e)[:160]}"
    elif not token and (r.hospitable_id or r.blocked == "ok"):
        result = "cancel-failed: Hospitable isn't connected"
    with Session(engine) as db:
        row = db.get(SiteRequest, request_id)
        row.blocked = result
        db.add(row)
        db.commit()
    site_api._cal.pop(r.home, None)


async def watcher() -> None:
    """Every two minutes: settle changes paid in a closed tab; every ten, retry Hospitable cancellations."""
    from .site_api import SiteRequest
    tick = 0
    while True:
        await asyncio.sleep(120)
        tick += 1
        try:
            with Session(engine) as db:
                ids = [c.id for c in db.exec(select(StayChange).where(StayChange.status == "pending_payment")).all()]
                stale = utcnow() - timedelta(minutes=10)
                stuck = [(c.id, c.request_id, c.breakdown) for c in db.exec(select(StayChange).where(StayChange.status == "applying")).all()
                         if _aware(c.created_at) < stale]
            for change_id, request_id, breakdown in stuck:
                async with lock(request_id):
                    with Session(engine) as db:
                        if db.get(StayChange, change_id).status != "applying":
                            continue
                    try:  # Hospitable takes the same full update twice without harm, so finishing it again is safe
                        await _apply(request_id, change_id, json.loads(breakdown))
                    except HTTPException:
                        pass  # noted and refunded inside
                retry = [r.id for r in db.exec(select(SiteRequest).where(SiteRequest.status == "cancelled",
                                                                          SiteRequest.blocked.startswith("cancel-failed"))).all()] if tick % 5 == 0 else []
            for i in ids:
                await settle_change(i)
            for i in retry:
                await release(i)
        except Exception:
            log.exception("stay changes")


# ---------- emails ----------


async def notify(request_id: str, what: str, change: StayChange | None = None, refunded: int = 0) -> None:
    from . import mailer
    from .site_api import SiteRequest, settings, site_host
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        brand = settings(db)["brand"]
        if not r or not r.email or not mailer.configured(db):
            return
        sent = set(filter(None, (r.emailed or "").split(",")))
        tag = what if what in ("booked", "cancelled") else f"{what}:{change.id if change else ''}"
        if tag in sent:
            return
        r.emailed = ",".join(sorted(sent | {tag}))
        db.add(r)
        db.commit()
        db.refresh(r)
    host = site_host()
    if not host:
        return
    link = f"https://{host}/account/stays/{r.id}" if r.account_id else f"https://{host}/conversation?t={r.token}"
    from .site_api import HOMES
    home = HOMES.get(r.home, {}).get("name", "your stay")
    when = _span(r.arrival, r.departure)
    if what == "booked":
        subject, lead = f"You're booked: {home}, {when}", (
            f"Your stay at {home}, {when}, is confirmed. Check-in is from 3 pm and check-out by 11 am. "
            "Felipe will text you the check-in details before you arrive.")
        quote = [f"Total {money(r.amount_cents)}." + (f" Invoice {r.invoice_number}." if r.invoice_number else "")]
        button = "See your stay"
    elif what == "changed" and change:
        subject = f"Your stay is changed: {home}, {when}"
        lead = f"Your stay at {home} is now {when}, {change.to_guests} guest{'s' if change.to_guests != 1 else ''}."
        quote = [f"You paid {money(change.delta_cents)} more." if change.delta_cents > 0 and change.stripe_session else
                 f"{money(refunded)} is on its way back to your card. Refunds take 5 to 10 days to show." if refunded else
                 f"New total {money(change.new_total)}."]
        button = "See your stay"
    elif what == "cancelled":
        subject = f"Your stay is cancelled: {home}, {when}"
        lead = f"Your stay at {home}, {when}, is cancelled."
        quote = [f"{money(refunded)} is on its way back to your card. Refunds take 5 to 10 days to show." if refunded else
                 "Nothing is due and nothing was refunded."]
        button = "See the details"
    else:
        return
    text, body = mailer.page(brand=brand, greeting=f"Hi {r.first_name},", lead=lead, quote=quote, link=link, button=button, note="")
    try:
        await mailer.send(r.email, subject, text, body)
    except Exception as e:
        log.warning("email %s for %s: %s", what, request_id, e)

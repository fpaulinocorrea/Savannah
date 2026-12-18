"""The guest portal's data: your stays, one stay with its conversation, changing and cancelling it,
billing (payments, refunds, invoices, saved cards), and Felipe's full-refund cancel from Savannah.

Every route checks the stay belongs to the signed-in account; another guest's stay answers 404, the
same as a stay that doesn't exist. Prices and refunds are only ever worked out here, never in the browser.
"""

import json
import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlmodel import Session, select

from . import conversations, guest_accounts as ga, stay_money as sm
from .auth import require_login
from .db import engine
from .site_api import (BOOKED, CAPACITY, HOMES, SiteRequest, _base_url, _calendar, _held, _land, _limit, settle,
                       settings, site_host)

router = APIRouter()
COVER = {"craftsman": "photos/gallery/craftsman-05-600.jpg", "cottage": "photos/gallery/cottage-02-600.jpg"}


def _mine(db: Session, acct: ga.GuestAccount, request_id: str) -> SiteRequest:
    r = db.get(SiteRequest, request_id)
    if not r or r.kind != "booking" or r.account_id != acct.id:
        raise HTTPException(404, "We couldn't find that stay.")
    return r


def _local(at) -> str:
    """A stored time as the date in Denver, where the homes are."""
    return sm._aware(at).astimezone(sm.TZ).date().isoformat()


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _state(r: SiteRequest, pending: sm.StayChange | None) -> str:
    if r.status == "cancelled":
        return "cancelled"
    if r.status == "pending":
        return "paying"
    if r.status == "expired":
        return "unpaid"
    if r.status == "requested":
        return "requested"
    if date.fromisoformat(r.departure) <= date.today():
        return "past"
    if pending:
        return "change-waiting"
    if date.fromisoformat(r.arrival) <= date.today():
        return "staying"
    return "booked"


def _row(db: Session, r: SiteRequest) -> dict:
    pending = sm.pending_change(db, r.id)
    q = json.loads(r.breakdown or "{}")
    return {
        "id": r.id, "home": r.home, "name": HOMES.get(r.home, {}).get("name", ""), "photo": COVER.get(r.home, ""),
        "arrival": r.arrival, "departure": r.departure, "nights": q.get("nights") or len(sm._nights(r.arrival, r.departure)),
        "guests": r.guests, "state": _state(r, pending), "total_cents": r.amount_cents, "paid_cents": r.paid_cents,
        "refunded_cents": r.refunded_cents, "invoice": r.invoice_number, "code": r.hospitable_code,
        "pending": {"id": pending.id, "arrival": pending.to_arrival, "departure": pending.to_departure,
                    "delta_cents": pending.delta_cents, "created_at": sm._aware(pending.created_at).isoformat(),
                    "pay_url": pending.pay_url} if pending else None,
    }


@router.get("/site/api/stays")
async def stays(request: Request, response: Response, acct: ga.GuestAccount = Depends(ga.require_verified)):
    _no_store(response)
    with Session(engine) as db:
        ga.link_stays(db, acct)
        rows = db.exec(select(SiteRequest).where(SiteRequest.account_id == acct.id, SiteRequest.kind == "booking")
                       .order_by(SiteRequest.arrival)).all()
        waiting = [r.id for r in rows if r.status == "pending"]
        changes = [c.id for c in db.exec(select(sm.StayChange).where(sm.StayChange.request_id.in_([r.id for r in rows]),
                                                                      sm.StayChange.status == "pending_payment")).all()]
    for i in waiting:
        await settle(i)
    for c in changes:
        await sm.settle_change(c)
    with Session(engine) as db:
        rows = db.exec(select(SiteRequest).where(SiteRequest.account_id == acct.id, SiteRequest.kind == "booking")
                       .order_by(SiteRequest.arrival)).all()
        out = [_row(db, r) for r in rows if r.status != "expired"]
    upcoming = [x for x in out if x["state"] not in ("past", "cancelled")]
    done = sorted([x for x in out if x["state"] in ("past", "cancelled")], key=lambda x: x["arrival"], reverse=True)
    return {"upcoming": upcoming, "past": done}


@router.get("/site/api/stays/{request_id}")
async def stay(request_id: str, response: Response, changed: str = "", acct: ga.GuestAccount = Depends(ga.require_verified)):
    _no_store(response)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        pending_pay = r.status == "pending"
        pending = sm.pending_change(db, r.id)
    if pending_pay:
        await settle(request_id)
    if pending:
        await sm.settle_change(pending.id)
    await sm.backfill(request_id)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        convo = conversations.load(r.id) or {"messages": []}
        out = _row(db, r)
        rules = sm.change_rules(r)
        cq = sm.cancel_quote(r)
        last = None
        if changed:
            ch = db.get(sm.StayChange, changed)
            if ch and ch.request_id == r.id:
                last = {"status": ch.status, "error": "Hospitable wouldn't move your stay" if ch.status == "failed" else ""}
        q = json.loads(r.breakdown or "{}")
        return {
            **out, "first_name": r.first_name, "sleeps": CAPACITY.get(r.home, 0), "quote": q,
            "rules": rules, "can_cancel": cq["allowed"], "cancel_why": cq.get("why", ""), "free_until": cq["free_until"],
            "change_result": last,
            "messages": [{"from": "host" if m["role"] == "host" else "you", "body": m["body"], "at": m["at"]}
                         for m in convo["messages"] if not m.get("system")],
        }


class TextBody(BaseModel):
    text: str


@router.post("/site/api/stays/{request_id}/messages")
async def write(request_id: str, body: TextBody, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    ga.same_site(request)
    _limit(request, "reply", 10)
    text = (body.text or "").strip()[:4000]
    if not text:
        raise HTTPException(422, "Write your message.")
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
    _land(r, text)
    return {"ok": True}


@router.get("/site/api/stays/{request_id}/calendar")
async def stay_calendar(request_id: str, response: Response, acct: ga.GuestAccount = Depends(ga.require_verified)):
    """The home's nights, with this stay's own nights open (Hospitable shows them as taken) and marked as yours."""
    _no_store(response)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        home = r.home
    days = await _calendar(home)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        held = _held(db, home, exclude=r.id)
        q = json.loads(r.breakdown or "{}")
        mine = dict(zip(sm._nights(r.arrival, r.departure), [int(x) for x in q.get("nightly") or []]))
    out = []
    for d in days:
        if d["date"] in mine:
            out.append({**d, "available": True, "price": mine[d["date"]], "mine": True})
        else:
            out.append({**d, "available": d["available"] and d["date"] not in held, "mine": False})
    return {"home": home, "days": out, "arrival": r.arrival, "departure": r.departure, "rules": sm.change_rules(r)}


class ChangeBody(BaseModel):
    arrival: str
    departure: str
    guests: int


@router.post("/site/api/stays/{request_id}/change/quote")
async def change_quote(request_id: str, body: ChangeBody, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    ga.same_site(request)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        home = r.home
    days = await _calendar(home)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        q = sm.price_change(r, days, _held(db, home, exclude=r.id), body.arrival[:10], body.departure[:10], body.guests)
        q["by_card"] = r.status == "paid" or r.paid_cents > 0
        q["refund_now"] = q["by_card"] and q["delta_cents"] < 0
        return q


@router.post("/site/api/stays/{request_id}/change")
async def change(request_id: str, body: ChangeBody, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    ga.same_site(request)
    _limit(request, "change", 10)
    with Session(engine) as db:
        _mine(db, acct, request_id)
    customer = await ga.stripe_customer(acct.id)
    return await sm.start_change(request_id, body.arrival[:10], body.departure[:10], body.guests, _base_url(request), customer)


class AskBody(BaseModel):
    text: str


@router.post("/site/api/stays/{request_id}/ask")
async def ask(request_id: str, body: AskBody, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    """A change the portal can't do on its own (inside 5 days, another home): a request to Felipe."""
    return await write(request_id, TextBody(text=body.text), request, acct)


@router.get("/site/api/stays/{request_id}/cancel/quote")
async def cancel_quote(request_id: str, response: Response, acct: ga.GuestAccount = Depends(ga.require_verified)):
    _no_store(response)
    if _owned(acct, request_id):
        await sm.backfill(request_id)
    with Session(engine) as db:
        r = _mine(db, acct, request_id)
        q = sm.cancel_quote(r)
        cards = sorted({p.card for p in sm.ledger(db, r.id) if p.kind == "charge" and p.card})
        return {**q, "cards": cards, "name": HOMES[r.home]["name"], "arrival": r.arrival, "departure": r.departure}


def _owned(acct: ga.GuestAccount, request_id: str) -> bool:
    with Session(engine) as db:
        r = db.get(SiteRequest, request_id)
        return bool(r and r.account_id == acct.id)


@router.post("/site/api/stays/{request_id}/cancel")
async def cancel(request_id: str, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    ga.same_site(request)
    _limit(request, "cancel", 5)
    with Session(engine) as db:
        _mine(db, acct, request_id)
    return await sm.cancel(request_id, by="guest")


class ClaimBody(BaseModel):
    token: str


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return (name[:1] + "•" * max(1, len(name) - 1)) + "@" + domain


@router.post("/site/api/stays/claim")
def claim(body: ClaimBody, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    """'Keep this stay in your account', from the private link. The stay joins only if it was booked with
    one of the account's verified emails; otherwise the guest is asked to prove that email first."""
    ga.same_site(request)
    with Session(engine) as db:
        r = db.exec(select(SiteRequest).where(SiteRequest.token == body.token)).first() if body.token else None
        if not r or r.kind != "booking":
            raise HTTPException(404, "We couldn't find that stay.")
        if r.account_id == acct.id:
            return {"ok": True, "id": r.id}
        if r.account_id:
            raise HTTPException(409, "That stay is in another account.")
        if (r.email or "").lower() in ga.emails_of(db, acct):
            r.account_id = acct.id
            db.add(r)
            db.commit()
            return {"ok": True, "id": r.id}
        return {"ok": False, "needs_email": _mask(r.email or "")}


# ---------- billing ----------


@router.get("/site/api/billing")
async def billing(response: Response, acct: ga.GuestAccount = Depends(ga.require_verified)):
    _no_store(response)
    with Session(engine) as db:
        ids = [r.id for r in db.exec(select(SiteRequest).where(SiteRequest.account_id == acct.id, SiteRequest.kind == "booking")).all()]
    for i in ids:
        await sm.backfill(i)
    with Session(engine) as db:
        rows = db.exec(select(SiteRequest).where(SiteRequest.account_id == acct.id, SiteRequest.kind == "booking")).all()
        names = {r.id: f"{HOMES.get(r.home, {}).get('name', '')}, {sm._span(r.arrival, r.departure)}" for r in rows}
        pays = db.exec(select(sm.StayPayment).where(sm.StayPayment.request_id.in_(ids)).order_by(sm.StayPayment.created_at.desc())).all() if ids else []
        invoices = [{"number": r.invoice_number, "stay": names[r.id], "id": r.id, "total_cents": r.amount_cents,
                     "paid_cents": r.paid_cents - r.refunded_cents, "cancelled": r.status == "cancelled"}
                    for r in sorted(rows, key=lambda r: r.invoice_number, reverse=True) if r.invoice_number]
        customer = db.get(ga.GuestAccount, acct.id).stripe_customer
    cards = []
    if customer:
        try:
            res = await sm._stripe("GET", f"/customers/{customer}/payment_methods?type=card")
            cards = [{"id": m["id"], "brand": str((m.get("card") or {}).get("brand") or "card").title(),
                      "last4": (m.get("card") or {}).get("last4", ""), "exp": f"{(m.get('card') or {}).get('exp_month', ''):0>2}/{str((m.get('card') or {}).get('exp_year', ''))[-2:]}"}
                     for m in _one_per_card(res.get("data") or [])]
        except HTTPException:
            cards = None
    return {
        "payments": [{"id": p.id, "kind": p.kind, "amount_cents": p.amount_cents, "stay": names.get(p.request_id, ""),
                      "stay_id": p.request_id, "receipt": p.receipt_url, "card": p.card, "reason": p.reason,
                      "status": p.status, "at": sm._aware(p.created_at).isoformat()} for p in pays],
        "invoices": invoices, "cards": cards,
        "bill": {"name": acct.bill_name, "company": acct.bill_company, "address": acct.bill_address},
    }


def _one_per_card(methods: list[dict]) -> list[dict]:
    seen, out = set(), []
    for m in methods:
        c = m.get("card") or {}
        key = c.get("fingerprint") or (c.get("brand"), c.get("last4"), c.get("exp_month"), c.get("exp_year"))
        if key not in seen:
            seen.add(key)
            out.append(m)
    return out


@router.delete("/site/api/billing/cards/{pm}")
async def remove_card(pm: str, request: Request, acct: ga.GuestAccount = Depends(ga.require_verified)):
    ga.same_site(request)
    if not re.fullmatch(r"pm_[A-Za-z0-9]+", pm):
        raise HTTPException(404, "We couldn't find that card.")
    with Session(engine) as db:
        customer = db.get(ga.GuestAccount, acct.id).stripe_customer
    if not customer:
        raise HTTPException(404, "We couldn't find that card.")
    res = await sm._stripe("GET", f"/customers/{customer}/payment_methods?type=card")
    if pm not in {m["id"] for m in res.get("data") or []}:
        raise HTTPException(404, "We couldn't find that card.")
    await sm._stripe("POST", f"/payment_methods/{pm}/detach")
    return {"ok": True}


@router.get("/site/api/invoices/{number}")
async def invoice(number: str, response: Response, acct: ga.GuestAccount = Depends(ga.require_verified)):
    _no_store(response)
    with Session(engine) as db:
        r = db.exec(select(SiteRequest).where(SiteRequest.invoice_number == number, SiteRequest.account_id == acct.id)).first()
        if not r:
            raise HTTPException(404, "We couldn't find that invoice.")
    await sm.backfill(r.id)
    with Session(engine) as db:
        r = db.get(SiteRequest, r.id)
        s = settings(db)
        q = json.loads(r.breakdown or "{}")
        nights = sm._nights(r.arrival, r.departure)
        pays = sm.ledger(db, r.id)
        a = db.get(ga.GuestAccount, acct.id)
        bill_to = [x for x in (a.bill_name or f"{r.first_name} {r.last_name}".strip(), a.bill_company, *(a.bill_address or "").splitlines(), a.email) if x]
        lines = [{"label": f"{date.fromisoformat(d):%a %b} {date.fromisoformat(d).day}", "cents": int(p)}
                 for d, p in zip(nights, q.get("nightly") or [])]
        refunded = sum(p.amount_cents for p in pays if p.kind == "refund")
        paid = sum(p.amount_cents for p in pays if p.kind == "charge")
        return {
            "number": r.invoice_number, "issued": _local(r.created_at), "status": r.status,
            "seller": {"name": s["brand"], "business": s["invoice"]["business"], "address": s["invoice"]["address"] or "Englewood, Colorado",
                       "host": "Felipe", "registration": "STR-R2026-001", "web": site_host()},
            "bill_to": bill_to,
            "stay": {"name": HOMES[r.home]["name"], "arrival": r.arrival, "departure": r.departure, "guests": r.guests,
                     "nights": len(nights), "code": r.hospitable_code},
            "nights": lines, "cleaning_cents": int(q.get("cleaning_cents") or 0), "tax_percent": q.get("tax_percent", 0),
            "taxes_cents": int(q.get("taxes_cents") or 0), "total_cents": r.amount_cents,
            "cancelled_at": _local(r.cancelled_at) if r.cancelled_at else "",
            "payments": [{"kind": p.kind, "amount_cents": p.amount_cents, "at": _local(p.created_at), "card": p.card,
                          "reason": p.reason} for p in pays],
            "paid_cents": paid, "refunded_cents": refunded,
            "balance_cents": (0 if r.status == "cancelled" or r.status == "requested" else r.amount_cents - (paid - refunded)),
        }


# ---------- Felipe, in Savannah ----------


@router.post("/api/site/booking/{request_id}/cancel")
async def host_cancel(request_id: str, db: Session = Depends(require_login)):
    """You cancel a website stay: the guest gets everything back, and it's cancelled in Hospitable."""
    r = db.get(SiteRequest, request_id)
    if not r or r.kind != "booking":
        raise HTTPException(404, "Not a website booking.")
    if r.status not in (*BOOKED, "requested"):
        raise HTTPException(409, "This booking isn't active.")
    return await sm.cancel(request_id, by="host")


async def hospitable_changed(ids: list[str]) -> None:
    """A Hospitable alert about a reservation: if it's a website stay, take its dates and status from Hospitable,
    so the portal never shows something Hospitable doesn't. Money isn't moved; Felipe gets a note."""
    from .db import get_setting
    from .hospitable import Hospitable, HospitableError, is_cancelled, reservation_summary
    with Session(engine) as db:
        rows = db.exec(select(SiteRequest).where(SiteRequest.hospitable_id.in_(ids))).all() if ids else []
        token = get_setting(db, "hospitable_token")
    if not rows or not token:
        return
    for r in rows:
        try:
            async with Hospitable(token) as api:
                data = await api._request("GET", f"/reservations/{r.hospitable_id}")
        except HospitableError:
            continue
        summ = reservation_summary(data.get("data") or {}, {})
        with Session(engine) as db:
            row = db.get(SiteRequest, r.id)
            note = ""
            if is_cancelled(summ) and row.status in (*BOOKED, "requested"):
                row.status, row.cancelled_at, row.cancelled_by, row.blocked = "cancelled", sm.utcnow(), "hospitable", "cancelled"
                note = ("This stay was cancelled in Hospitable. Nothing was refunded: if the guest should get money back, "
                        "use Cancel and refund here next time, or refund them in Stripe.")
            elif summ["arrival"] and summ["departure"] and (summ["arrival"], summ["departure"]) != (row.arrival, row.departure) \
                    and row.status in (*BOOKED, "requested"):
                note = (f"The dates were changed in Hospitable to {sm._span(summ['arrival'], summ['departure'])} "
                        f"(were {sm._span(row.arrival, row.departure)}). The price wasn't adjusted; charge or refund in Stripe if needed. "
                        "The guest can't change this stay on the website any more; they'll ask you.")
                row.arrival, row.departure = summ["arrival"], summ["departure"]
                # The nightly prices paid no longer line up with the new dates, so the portal stops pricing changes
                # from them (change_rules reads this).
                q = json.loads(row.breakdown or "{}")
                q["moved_by_host"] = True
                row.breakdown = json.dumps(q)
            if note:
                db.add(row)
                db.commit()
                db.refresh(row)
                _land(row, note=note)

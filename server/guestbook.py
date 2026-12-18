"""The guest book: everyone who has booked (or asked to book) since the first reservation.

Built from Hospitable's reservations (all of them, back to the first) and the website's
requests. One row per person: reservations are matched by phone number, a real email
address or Hospitable's guest id, so a guest who came back (or booked on Airbnb, then Vrbo)
stays one person. Route: /api/guestbook

What Hospitable gives (checked Dec 17, 2026 on 335 reservations since Sep 2023):
- Phones on most Airbnb and Vrbo stays. Some are only the last 4 digits; those are dropped.
- Real emails from Vrbo and direct bookings. Airbnb mostly hides them, or gives a
  @guest.airbnb.com relay that stops working after the stay; those are dropped too.

What you decide per guest (OK to contact, a note) is kept across refreshes.
Refreshes: a minute after Savannah starts, every 6 hours, after a booking alert, or on request.
"""

import asyncio
import csv
import io
import logging
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from .auth import require_login
from .calendar_api import _guest_count
from .db import engine, get_setting, utcnow
from .hospitable import Hospitable, HospitableError, reservation_summary

log = logging.getLogger("savannah.guestbook")
router = APIRouter()

HISTORY_FROM = date(2015, 1, 1)  # before the first reservation; Hospitable returns what exists
AHEAD_DAYS = 730
REFRESH_HOURS = 6
STAYED = ("accepted", "confirmed", "booked", "checkpoint")


class Guest(SQLModel, table=True):
    """One person who booked or asked to."""

    id: int | None = Field(default=None, primary_key=True)
    first_name: str = ""
    last_name: str = ""
    email: str = Field(default="", index=True)
    phone: str = Field(default="", index=True)  # +13035550142
    location: str = ""
    language: str = ""
    photo: str = ""
    hospitable_ids: str = ""  # Hospitable guest ids, comma separated (one per platform account)
    platforms: str = ""  # airbnb,homeaway,website
    first_stay: str = ""  # arrival of the first booked stay
    last_stay: str = ""
    stays: int = 0  # booked stays (past and upcoming)
    nights: int = 0
    cancelled: int = 0  # cancelled, declined or expired
    contact_ok: str = ""  # "" not asked · yes · no  (yours to set)
    note: str = ""  # yours
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class GuestStay(SQLModel, table=True):
    """One reservation (or website request), tied to its guest."""

    reservation_id: str = Field(primary_key=True)
    guest_id: int = Field(index=True)
    property_name: str = ""
    platform: str = ""
    arrival: str = ""
    departure: str = ""
    nights: int = 0
    party: int = 0
    status: str = ""  # accepted · cancelled · not accepted · paid · requested · message …
    booked: bool = False  # counts as a stay
    booking_date: str = ""


state = {"running": False, "last_at": None, "last_error": "", "stale": True}


def mark_stale() -> None:
    """A booking changed in Hospitable: refresh soon."""
    state["stale"] = True


# ---------- cleaning up what the platforms send ----------


def clean_phone(raw) -> str:
    s = str(raw or "").strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) < 7:  # masked ("…0142") or junk
        return ""
    if s.startswith("+"):
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    return "+" + digits  # Airbnb sends the country code without the +


def clean_email(raw) -> str:
    e = str(raw or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", e):
        return ""
    domain = e.split("@")[1]
    if domain.endswith("airbnb.com") or domain in ("example.com", "example.org") or domain.endswith(".test"):
        return ""  # relay addresses stop working after the stay; test entries aren't people
    return e


def _guest_of(res: dict) -> dict:
    g = res.get("guest") or {}
    if isinstance(g, dict) and isinstance(g.get("data"), dict):
        g = g["data"]
    return g if isinstance(g, dict) else {}


def _photo(g: dict) -> str:
    v = g.get("profile_picture") or g.get("picture_url") or ""
    if isinstance(v, dict):
        v = v.get("url") or v.get("large") or v.get("medium") or ""
    return v if isinstance(v, str) and v.startswith("https://") else ""


def _nights(arrival: str, departure: str) -> int:
    try:
        return max(0, (date.fromisoformat(departure) - date.fromisoformat(arrival)).days)
    except ValueError:
        return 0


# ---------- matching ----------


class _Matcher:
    """Finds the guest row for a person, by phone, email or Hospitable id."""

    def __init__(self, db: Session):
        self.db = db
        self.by_phone: dict[str, Guest] = {}
        self.by_email: dict[str, Guest] = {}
        self.by_hid: dict[str, Guest] = {}
        for g in db.exec(select(Guest)).all():
            self._index(g)

    def _index(self, g: Guest) -> None:
        if g.phone:
            self.by_phone.setdefault(g.phone, g)
        if g.email:
            self.by_email.setdefault(g.email, g)
        for h in filter(None, g.hospitable_ids.split(",")):
            self.by_hid.setdefault(h, g)

    def person(self, *, phone: str, email: str, hid: str, first: str, last: str,
               location: str = "", language: str = "", photo: str = "", platform: str = "", newer: bool = True) -> Guest:
        g = (self.by_hid.get(hid) if hid else None) or (self.by_phone.get(phone) if phone else None) \
            or (self.by_email.get(email) if email else None)
        if g is None:
            g = Guest()
            self.db.add(g)
        # Newer reservations win for details that change; never wipe a value with a blank.
        def put(attr: str, value: str):
            if value and (newer or not getattr(g, attr)):
                setattr(g, attr, value)
        put("first_name", first.strip())
        put("last_name", last.strip())
        put("phone", phone)
        put("email", email)
        put("location", location)
        put("language", language)
        put("photo", photo)
        if hid and hid not in g.hospitable_ids.split(","):
            g.hospitable_ids = ",".join(filter(None, [g.hospitable_ids, hid]))
        if platform and platform not in g.platforms.split(","):
            g.platforms = ",".join(filter(None, [g.platforms, platform]))
        self.db.flush()  # gives a new guest its id
        self._index(g)
        return g


def _stay(db: Session, rid: str, guest_id: int, **fields) -> None:
    s = db.get(GuestStay, rid) or GuestStay(reservation_id=rid, guest_id=guest_id)
    s.guest_id = guest_id
    for k, v in fields.items():
        setattr(s, k, v)
    db.add(s)


def _totals(db: Session) -> None:
    stays = db.exec(select(GuestStay)).all()
    by_guest: dict[int, list[GuestStay]] = {}
    for s in stays:
        by_guest.setdefault(s.guest_id, []).append(s)
    for g in db.exec(select(Guest)).all():
        mine = by_guest.get(g.id or 0, [])
        if not mine:
            db.delete(g)  # every reservation moved to someone else
            continue
        booked = sorted((s for s in mine if s.booked), key=lambda s: s.arrival)
        g.stays = len(booked)
        g.nights = sum(s.nights for s in booked)
        g.cancelled = sum(1 for s in mine if not s.booked and s.status not in ("message", "open", "pending", "requested"))
        g.first_stay = booked[0].arrival if booked else ""
        g.last_stay = booked[-1].arrival if booked else ""
        g.updated_at = utcnow()
        db.add(g)


# ---------- refresh ----------


async def refresh() -> dict:
    """Read every reservation from Hospitable and every website request; update the guest book."""
    if state["running"]:
        return {"ok": True, "running": True}
    state["running"] = True
    try:
        with Session(engine) as db:
            token = get_setting(db, "hospitable_token")
        raw: list[dict] = []
        names: dict[str, str] = {}
        if token:
            async with Hospitable(token) as api:
                props = await api.properties()
                names = {p.get("id", ""): p.get("public_name") or p.get("name") or "" for p in props}
                raw = await api.reservations([p["id"] for p in props if p.get("id")], HISTORY_FROM,
                                             date.today() + timedelta(days=AHEAD_DAYS))
        raw = [r for r in raw if r.get("id") and not r.get("owner_stay")]
        raw.sort(key=lambda r: str(r.get("booking_date") or r.get("arrival_date") or ""))  # oldest first: newest details win

        from .site_api import SiteRequest  # here, not at the top: site_api imports a lot

        with Session(engine) as db:
            m = _Matcher(db)
            for r in raw:
                g = _guest_of(r)
                s = reservation_summary(r, names)
                platform = (s["platform"] or "").lower()
                phones = [clean_phone(p) for p in (g.get("phone_numbers") or [])]
                person = m.person(
                    phone=next((p for p in phones if p), ""), email=clean_email(g.get("email")),
                    hid=f"{platform}:{g['id']}" if g.get("id") else "",
                    first=str(g.get("first_name") or ""), last=str(g.get("last_name") or ""),
                    location=str(g.get("location") or ""), language=str(g.get("language") or ""),
                    photo=_photo(g), platform=platform,
                )
                status = (s["status"] or "").lower()
                _stay(db, r["id"], person.id, property_name=s["property_name"], platform=platform,
                      arrival=s["arrival"], departure=s["departure"],
                      nights=r.get("nights") if isinstance(r.get("nights"), int) else _nights(s["arrival"], s["departure"]),
                      party=_guest_count(r) or 0, status=status, booked=status in STAYED,
                      booking_date=s["booking_date"][:10])

            for q in sorted(db.exec(select(SiteRequest)).all(), key=lambda q: q.created_at):
                phone = clean_phone(q.phone)
                if not phone and not q.first_name:
                    continue
                person = m.person(phone=phone, email=(q.email or "").lower(), hid="", first=q.first_name, last=q.last_name,
                                  platform="website")
                if q.hospitable_id:
                    continue  # the stay itself is the Hospitable reservation, counted above
                status = q.status if q.kind == "booking" else "message"
                _stay(db, q.id, person.id, property_name=q.home, platform="website", arrival=q.arrival,
                      departure=q.departure, nights=_nights(q.arrival, q.departure), party=q.guests,
                      status=status, booked=q.kind == "booking" and q.status in ("paid", "confirmed"),
                      booking_date=q.created_at.date().isoformat())

            _totals(db)
            db.commit()
        state["last_error"] = "" if token else "Connect Hospitable in Settings to bring in past guests."
        state["last_at"] = datetime.now(timezone.utc).isoformat()
        state["stale"] = False
        return {"ok": True}
    except HospitableError as e:
        state["last_error"] = str(e)
        return {"ok": False, "error": str(e)}
    except Exception as e:  # never take Savannah down over the guest book
        log.exception("guest book refresh")
        state["last_error"] = f"Couldn't update the guest list ({type(e).__name__})."
        return {"ok": False, "error": state["last_error"]}
    finally:
        state["running"] = False


async def watcher() -> None:
    await asyncio.sleep(60)
    while True:
        last = state["last_at"]
        due = state["stale"] or not last or \
            datetime.now(timezone.utc) - datetime.fromisoformat(last) > timedelta(hours=REFRESH_HOURS)
        if due:
            await refresh()
        await asyncio.sleep(300)


# ---------- routes ----------


def _row(g: Guest) -> dict:
    return {
        "id": g.id, "first_name": g.first_name, "last_name": g.last_name, "email": g.email, "phone": g.phone,
        "location": g.location, "language": g.language, "photo": g.photo,
        "platforms": [p for p in g.platforms.split(",") if p], "first_stay": g.first_stay, "last_stay": g.last_stay,
        "stays": g.stays, "nights": g.nights, "cancelled": g.cancelled, "contact_ok": g.contact_ok, "note": g.note,
    }


@router.get("/api/guestbook")
def list_guests(db: Session = Depends(require_login)):
    guests = db.exec(select(Guest)).all()
    rows = sorted((_row(g) for g in guests), key=lambda r: (r["last_stay"] or "0000"), reverse=True)
    today = date.today().isoformat()
    stayed = [r for r in rows if r["stays"] and r["first_stay"] <= today]
    return {
        "guests": rows,
        "counts": {
            "all": len(rows),
            "stayed": len(stayed),
            "repeat": sum(1 for r in rows if r["stays"] > 1),
            "email": sum(1 for r in rows if r["email"]),
            "phone": sum(1 for r in rows if r["phone"]),
            "contact_ok": sum(1 for r in rows if r["contact_ok"] == "yes"),
        },
        "running": state["running"], "last_at": state["last_at"], "error": state["last_error"],
    }


@router.get("/api/guestbook/past")
def past_guests(db: Session = Depends(require_login)):
    """Everyone who has stayed (or is staying now), each with the stays that have begun."""
    today = date.today().isoformat()
    visits: dict[int, list[dict]] = {}
    upcoming: dict[int, int] = {}
    for s in db.exec(select(GuestStay).where(GuestStay.booked == True)).all():  # noqa: E712
        if s.arrival and s.arrival <= today:
            visits.setdefault(s.guest_id, []).append({
                "arrival": s.arrival, "departure": s.departure, "nights": s.nights, "party": s.party,
                "property_name": s.property_name, "platform": s.platform, "reservation_id": s.reservation_id,
            })
        elif s.arrival:
            upcoming[s.guest_id] = upcoming.get(s.guest_id, 0) + 1
    rows = []
    for g in db.exec(select(Guest)).all():
        v = sorted(visits.get(g.id or 0, []), key=lambda x: x["arrival"], reverse=True)
        if not v:
            continue
        rows.append({**_row(g), "visits": v, "times": len(v), "past_nights": sum(x["nights"] for x in v),
                     "upcoming": upcoming.get(g.id or 0, 0)})
    rows.sort(key=lambda r: r["visits"][0]["arrival"], reverse=True)
    return {"guests": rows, "last_at": state["last_at"], "running": state["running"], "error": state["last_error"]}


@router.get("/api/guestbook/export.csv")
def export(only_ok: bool = False, db: Session = Depends(require_login)):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["first_name", "last_name", "email", "phone", "location", "language", "platforms",
                "first_stay", "last_stay", "stays", "nights", "ok_to_contact", "note"])
    for g in sorted(db.exec(select(Guest)).all(), key=lambda g: g.last_stay or "0000", reverse=True):
        if only_ok and g.contact_ok != "yes":
            continue
        w.writerow([g.first_name, g.last_name, g.email, g.phone, g.location, g.language, g.platforms,
                    g.first_stay, g.last_stay, g.stays, g.nights, g.contact_ok, g.note])
    name = f"guests-{date.today().isoformat()}.csv"
    return Response(out.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/guestbook/{guest_id}")
def one(guest_id: int, db: Session = Depends(require_login)):
    g = db.get(Guest, guest_id)
    if not g:
        raise HTTPException(404, "That guest isn't in the list anymore.")
    stays = db.exec(select(GuestStay).where(GuestStay.guest_id == guest_id)).all()
    return {**_row(g), "history": [s.model_dump() for s in sorted(stays, key=lambda s: s.arrival or s.booking_date, reverse=True)]}


class GuestEdit(BaseModel):
    contact_ok: str | None = None
    note: str | None = None


@router.patch("/api/guestbook/{guest_id}")
def edit(guest_id: int, body: GuestEdit, db: Session = Depends(require_login)):
    g = db.get(Guest, guest_id)
    if not g:
        raise HTTPException(404, "That guest isn't in the list anymore.")
    if body.contact_ok is not None:
        if body.contact_ok not in ("", "yes", "no"):
            raise HTTPException(422, "Choose yes, no, or not asked.")
        g.contact_ok = body.contact_ok
    if body.note is not None:
        g.note = body.note.strip()[:2000]
    g.updated_at = utcnow()
    db.add(g)
    db.commit()
    return _row(g)


@router.post("/api/guestbook/refresh")
async def refresh_now(_: Session = Depends(require_login)):
    return await refresh()

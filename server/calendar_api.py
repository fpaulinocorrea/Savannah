"""Calendar: who is staying where, from Hospitable.  Route: /api/calendar

Shows stays from the start of last month up to a year ahead, guests staying now included.
A copy is kept in data/calendar.json for 15 minutes so the screen opens fast.
A Hospitable alert about a booking marks the copy as old (see hooks.py).
"""

import json
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from . import config, reports
from .auth import require_login
from .db import get_setting
from .hospitable import Hospitable, HospitableError, is_cancelled, reservation_summary

router = APIRouter()

CACHE_FILE = "calendar.json"
FRESH_MINUTES = 15
DAYS_AHEAD = 395
BOOKED = ("accepted", "confirmed", "booked", "checkpoint")  # requests and inquiries aren't stays yet

_stale = {"flag": False}


def mark_stale() -> None:
    """Called when Hospitable tells us a booking changed."""
    _stale["flag"] = True


def _guest_count(r: dict) -> int | None:
    g = r.get("guests")
    if isinstance(g, dict):
        for key in ("total", "count", "guest_count"):
            if isinstance(g.get(key), int):
                return g[key]
        parts = [g.get(k) for k in ("adult_count", "child_count", "adults", "children")]
        nums = [p for p in parts if isinstance(p, int)]
        if nums:
            return sum(nums)
    if isinstance(g, int):
        return g
    return None


async def _fetch(token: str) -> dict:
    today = date.today()
    start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)  # first day of last month
    async with Hospitable(token) as api:
        props = await api.properties()
        names = {p.get("id", ""): p.get("public_name") or p.get("name") or "" for p in props}
        raw = await api.reservations(
            [p["id"] for p in props if p.get("id")], start, today + timedelta(days=DAYS_AHEAD), "guest,properties,financials",
        )
    stays = []
    for r in raw:
        s = reservation_summary(r, names)
        if not s["id"] or is_cancelled(s) or not s["arrival"] or not s["departure"]:
            continue
        status = s["status"].lower()
        if status and status not in BOOKED:
            continue
        if s["departure"] < start.isoformat():
            continue
        stays.append({
            **s,
            "nights": r.get("nights"),
            "guests": _guest_count(r),
            "payout_cents": reports.payout_cents(r.get("financials")),
        })
    stays.sort(key=lambda x: (x["arrival"], x["property_name"]))
    homes = sorted({n for n in names.values() if n} | {s["property_name"] for s in stays if s["property_name"]})
    data = {
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "from": start.isoformat(),
        "homes": homes,
        "stays": stays,
    }
    (config.DATA_DIR / CACHE_FILE).write_text(json.dumps(data, indent=1, default=str))
    _stale["flag"] = False
    return data


def _load() -> dict | None:
    p = config.DATA_DIR / CACHE_FILE
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except ValueError:
        return None


async def stays_for_scheduler(token: str) -> dict | None:
    """Calendar data for scheduled messages: the saved copy if fresh, otherwise fetched again."""
    cached = _load()
    if cached and not _stale["flag"]:
        saved = datetime.fromisoformat(cached["saved_at"])
        if datetime.now(timezone.utc) - saved < timedelta(minutes=FRESH_MINUTES):
            return cached
    try:
        return await _fetch(token)
    except HospitableError:
        return cached


@router.get("/api/calendar")
async def calendar(refresh: bool = False, db: Session = Depends(require_login)):
    token = get_setting(db, "hospitable_token")
    cached = _load()
    fresh = False
    if cached and not _stale["flag"]:
        saved = datetime.fromisoformat(cached["saved_at"])
        fresh = datetime.now(timezone.utc) - saved < timedelta(minutes=FRESH_MINUTES)
    error = ""
    if token and (refresh or not fresh):
        try:
            cached = await _fetch(token)
        except HospitableError as e:
            error = str(e)
    if not cached:
        if not token:
            raise HTTPException(409, "Connect Hospitable in Settings to see your calendar.")
        raise HTTPException(502, error or "Couldn't get your bookings from Hospitable. Try again in a minute.")
    return {**cached, "error": error, "today": date.today().isoformat()}

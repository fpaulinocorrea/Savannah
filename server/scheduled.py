"""Automatic messages: templates (or AI-written messages) that go out at a set time around each stay.

Each message has one or more triggers. It goes out ONCE per stay (weekly ones once per week), at the earliest trigger that matches:
  WHEN    x minutes / hours / days (at a clock time) before/after check-in or check-out,
          after booking, after the reservation changes (dates or guests), after a new inquiry or request to book,
          every week on a day + time (to guests staying that night)
  ONLY IF every stay · night before/after open · 1-night gap · guest stayed before · first stay
And for the whole message:
  WHERE   all homes, or some of them
  HOW     auto-send through Hospitable, or suggest (waits for your OK)
  KIND    template (fixed text with merge fields) or AI-written (Claude writes it from your instructions)
  EARLY CHECK-IN OFFER  hard rule: never when another guest checks out that same day (checked again right before sending)

Safety, checked right before anything leaves:
  - one send per message × stay (ScheduledSend.key), never to a cancelled stay
  - a merge field Savannah can't fill (a door code Hospitable doesn't have yet…) → held for your OK, never sent raw
  - imported from Hospitable → Savannah checks Hospitable's own schedule for that stay and holds if Hospitable
    also sends it, so a guest never gets the same message twice

Routes: /api/scheduled/...
"""

import asyncio
import json
import logging
import re
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from .auth import require_login
from .db import engine, get_setting, set_setting, utcnow

log = logging.getLogger("savannah.scheduled")
router = APIRouter()

TIMINGS = {
    "inquiry": "after a new inquiry",
    "request": "after a request to book",
    "after_booking": "after booking",
    "changed": "after the reservation changes",
    "before_checkin": "before check-in",
    "after_checkin": "after check-in",
    "weekly": "every week",
    "before_checkout": "before check-out",
    "after_checkout": "after check-out",
    "hospitable_only": "on a Hospitable-only event",
}
# Screen groups, in the order a stay happens.
GROUPS = [
    ("inquiry", "Inquiry"),
    ("booking", "After confirmation"),
    ("before_checkin", "Before check-in"),
    ("after_checkin", "After check-in"),
    ("stay", "During the stay"),
    ("before_checkout", "Before check-out"),
    ("after_checkout", "After check-out"),
    ("other", "Other"),
]
GROUP_OF = {
    "inquiry": "inquiry", "request": "inquiry", "after_booking": "booking", "changed": "booking",
    "before_checkin": "before_checkin", "after_checkin": "after_checkin", "weekly": "stay",
    "before_checkout": "before_checkout", "after_checkout": "after_checkout", "hospitable_only": "other",
}
CONDITIONS = {
    "always": "any stay (no condition)",
    "gap_before": "the night before check-in is open",
    "gap1_before": "there's a 1-night gap before check-in",
    "gap_after": "the night after check-out is open",
    "gap1_after": "there's a 1-night gap after check-out",
    "returning": "the guest stayed with you before",
    "first_time": "it's the guest's first stay with you",
}
UNITS = ("minutes", "hours", "days")
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
LATE_LIMIT_HOURS = 48  # if Savannah was off when a message was due, still send it up to 2 days late
BOOKED = ("accepted", "confirmed", "booked", "checkpoint")
PLATFORMS = {"airbnb": "Airbnb", "homeaway": "Vrbo", "vrbo": "Vrbo", "booking": "Booking.com", "direct": "Direct", "manual": "Manual"}

# Merge fields: key → label (the editor's click-to-insert list). Aliases fill the same value.
FIELDS = {
    "guest_first_name": "Guest first name",
    "guest_name": "Guest full name",
    "listing_name": "Home name",
    "check_in": "Check-in date",
    "check_in_hour": "Check-in time",
    "check_out": "Check-out date",
    "check_out_hour": "Check-out time",
    "nights": "Nights",
    "guests": "Number of guests",
    "listing_city": "City",
    "platform": "Booking site",
    "smartlock_code": "Door code (from Hospitable)",
    "host_first_name": "Your first name",
}
ALIASES = {
    "home": "listing_name", "property_name": "listing_name",
    "checkin_date": "check_in", "checkout_date": "check_out",
    "checkin_time": "check_in_hour", "checkout_time": "check_out_hour",
    "host_name": "host_first_name",
}
TAG = re.compile(r"[{%]\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*[}%]")


class ScheduledRule(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    body: str
    triggers_json: str = "[]"  # [{timing, amount, unit, at: "HH:MM", condition, weekday}]
    early_checkin: bool = False  # hard rule: never on a same-day turnover
    homes_json: str = ""  # [] or "" = all homes
    mode: str = "suggest"  # suggest | auto
    active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    # Added Dec 2026 (Settings → Properties → Messages). Columns are added in place on older databases.
    kind: str = "template"  # template | ai
    ai_json: str = ""  # {instructions, tone, max_words, must: [], never: [], fallback: hold|template}
    images_json: str = ""  # ["https://…"] attached when sending
    hosp_json: str = ""  # imported from Hospitable: {"title": …, "match": [titles or phrases]}
    switch_json: str = ""  # switch-over checklist: {"previewed": bool, "hosp_off": bool}
    note: str = ""  # shown at the top of the editor (import notes)
    soon_json: str = ""  # short-notice version: {"hours": 72, "body": "…"} used when check-in is closer than that at send time


class ScheduledSend(SQLModel, table=True):
    """One rule × one stay (× one week, for weekly messages). Created when it's due; never twice."""

    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)  # f"{rule_id}:{reservation_id}" (+ ":<extra>" for weekly / changes)
    rule_id: int = Field(index=True)
    reservation_id: str = Field(index=True)
    guest_name: str = ""
    property_name: str = ""
    arrival: str = ""
    departure: str = ""
    due_at: str = ""  # local PC time, ISO
    text: str = ""
    trigger_index: int = 0
    status: str = Field(default="waiting", index=True)  # waiting (for your OK) · sent · skipped · error
    error: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    sent_at: datetime | None = None
    target: str = "reservation"  # reservation | inquiry
    notes: str = ""  # AI-written: the checks it passed or failed


NEW_COLUMNS = {
    "scheduledrule": [
        ("kind", "VARCHAR DEFAULT 'template'"), ("ai_json", "VARCHAR DEFAULT ''"), ("images_json", "VARCHAR DEFAULT ''"),
        ("hosp_json", "VARCHAR DEFAULT ''"), ("switch_json", "VARCHAR DEFAULT ''"), ("note", "VARCHAR DEFAULT ''"),
        ("soon_json", "VARCHAR DEFAULT ''"),
    ],
    "scheduledsend": [("target", "VARCHAR DEFAULT 'reservation'"), ("notes", "VARCHAR DEFAULT ''")],
}


# ---------- settings ----------


def _time_setting(db: Session, key: str, default: str) -> time:
    try:
        return time.fromisoformat(get_setting(db, key) or default)
    except ValueError:
        return time.fromisoformat(default)


def checkin_time(db: Session) -> time:
    return _time_setting(db, "checkin_time", "15:00")


def checkout_time(db: Session) -> time:
    return _time_setting(db, "checkout_time", "11:00")


def _jl(raw: str, default):
    try:
        v = json.loads(raw) if raw else default
    except ValueError:
        return default
    return v if isinstance(v, type(default)) else default


def home_fields(db: Session, home: str) -> list[dict]:
    """Per-home custom merge fields (address, parking, Wi-Fi…): [{key, label, value}]."""
    return [f for f in _jl(get_setting(db, f"home_fields:{home}") or "", []) if isinstance(f, dict) and f.get("key")]


def field_key(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40]


# ---------- reading a rule ----------


def _homes(rule: ScheduledRule) -> list[str]:
    return [h for h in _jl(rule.homes_json, []) if isinstance(h, str)]


def _triggers(rule: ScheduledRule) -> list[dict]:
    return [t for t in _jl(rule.triggers_json or "[]", []) if isinstance(t, dict)]


def _ai(rule: ScheduledRule) -> dict:
    return _jl(rule.ai_json, {})


def _hosp(rule: ScheduledRule) -> dict:
    return _jl(rule.hosp_json, {})


def _switch(rule: ScheduledRule) -> dict:
    return _jl(rule.switch_json, {})


def _images(rule: ScheduledRule) -> list[str]:
    return [u for u in _jl(rule.images_json, []) if isinstance(u, str) and u.startswith("https://")]


def group_of(rule: ScheduledRule) -> str:
    ts = _triggers(rule)
    return GROUP_OF.get(ts[0].get("timing", ""), "other") if ts else "other"


# ---------- the rules engine ----------


def _local(iso: str) -> datetime | None:
    """A Hospitable timestamp as this computer's local time (naive), or None."""
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def _clock(iso: str, default: time) -> time:
    """The clock time in a stay's own check-in / check-out timestamp (property time), else the default."""
    try:
        return time.fromisoformat(iso[11:16]) if len(iso) >= 16 and iso[10] == "T" else default
    except ValueError:
        return default


def stay_cin(stay: dict, cin: time) -> time:
    return _clock(stay.get("check_in_at", ""), cin)


def _soon(rule: ScheduledRule) -> dict:
    x = _jl(rule.soon_json or "", {})
    return {"hours": int(x.get("hours") or 72), "body": x.get("body") or ""}


def is_soon(hours: int, stay: dict, cin: time, at: datetime | None = None) -> bool:
    """Check-in is less than `hours` away at `at` (default now)."""
    try:
        arrive = datetime.combine(date.fromisoformat(stay["arrival"][:10]), stay_cin(stay, cin))
    except (KeyError, ValueError):
        return False
    return arrive - (at or datetime.now()) < timedelta(hours=hours)


def body_for(rule: ScheduledRule, stay: dict, cin: time, at: datetime | None = None) -> str:
    """The rule's text for this stay: the short-notice version when check-in is close, else the usual one."""
    soon = _soon(rule)
    if soon["body"].strip() and is_soon(soon["hours"], stay, cin, at):
        return soon["body"]
    return rule.body


def stay_cout(stay: dict, cout: time) -> time:
    return _clock(stay.get("check_out_at", ""), cout)


def _delta(t: dict) -> timedelta:
    amount = int(t.get("amount", 0) or 0)
    unit = t.get("unit")
    return timedelta(minutes=amount) if unit == "minutes" else timedelta(days=amount) if unit == "days" else timedelta(hours=amount)


def due_times(t: dict, stay: dict, cin: time, cout: time, ctx: dict) -> list[tuple[datetime, str]]:
    """When trigger t fires for this stay: [(when, key suffix)]. Weekly can fire more than once."""
    timing = t.get("timing")
    kind = stay.get("kind", "stay")
    if timing not in TIMINGS or timing == "hospitable_only":
        return []
    if timing in ("inquiry", "request"):
        if kind != timing:
            return []
        at = _local(stay.get("booking_date", ""))
        return [(at + _delta(t), "")] if at else []
    if kind != "stay":
        return []
    try:
        arrive_day = date.fromisoformat(stay["arrival"][:10])
        leave_day = date.fromisoformat(stay["departure"][:10])
        amount = int(t.get("amount", 0) or 0)
    except (KeyError, ValueError, TypeError):
        return []
    try:
        at_clock = time.fromisoformat(t.get("at") or "12:00")
    except ValueError:
        at_clock = time(12)
    if timing == "after_booking":
        booked = _local(stay.get("booking_date", ""))
        return [(booked + _delta(t), "")] if booked else []
    if timing == "changed":
        ch = ctx.get("changes", {}).get(stay["id"])
        at = _local(ch["at"]) if ch else None
        return [(at + _delta(t), f"chg:{ch['sig']}")] if at else []
    if timing == "weekly":
        try:
            wd = int(t.get("weekday", 0))
        except (TypeError, ValueError):
            return []
        out = []
        d = arrive_day
        while d < leave_day:  # every night the guest sleeps there
            if d.weekday() == wd:
                out.append((datetime.combine(d, at_clock), f"wk:{d.isoformat()}"))
            d += timedelta(days=1)
        return out
    before = timing.startswith("before")
    if t.get("unit") == "days":
        day = arrive_day if "checkin" in timing else leave_day
        day = day - timedelta(days=amount) if before else day + timedelta(days=amount)
        return [(datetime.combine(day, at_clock), "")]
    anchor = datetime.combine(arrive_day, stay_cin(stay, cin)) if "checkin" in timing else datetime.combine(leave_day, stay_cout(stay, cout))
    d = _delta(t)
    return [(anchor - d if before else anchor + d, "")]


def due_time(t: dict, stay: dict, cin: time, cout: time) -> datetime | None:
    """Kept for older callers: the first time trigger t fires."""
    x = due_times(t, stay, cin, cout, {})
    return x[0][0] if x else None


def _others(stay: dict, stays: list[dict]) -> list[dict]:
    return [s for s in stays if s["property_name"] == stay["property_name"] and s["id"] != stay["id"]]


def _taken(night: str, others: list[dict]) -> bool:
    return any(s["arrival"][:10] <= night < s["departure"][:10] for s in others)


def _norm_name(name: str) -> str:
    return " ".join((name or "").lower().split())


def returning_guest(stay: dict, ctx: dict) -> bool:
    """The same guest (full name) had an earlier stay that ended on or before this arrival."""
    name = _norm_name(stay.get("guest_name", ""))
    if not name or name == "guest" or " " not in name:
        return False
    return any(i != stay.get("id") and dep <= stay.get("arrival", "")[:10] for i, dep in ctx.get("history", {}).get(name, []))


def condition_met(cond: str, stay: dict, stays: list[dict], ctx: dict | None = None) -> bool:
    if cond == "always":
        return True
    if cond in ("returning", "first_time"):
        r = returning_guest(stay, ctx or {})
        return r if cond == "returning" else not r
    if stay.get("kind", "stay") != "stay":
        return False
    others = _others(stay, stays)
    arrive = date.fromisoformat(stay["arrival"][:10])
    leave = date.fromisoformat(stay["departure"][:10])
    if cond == "gap_before":
        return not _taken((arrive - timedelta(days=1)).isoformat(), others)
    if cond == "gap1_before":  # empty night before, and another guest left the day before that
        return not _taken((arrive - timedelta(days=1)).isoformat(), others) and any(
            s["departure"][:10] == (arrive - timedelta(days=1)).isoformat() for s in others)
    if cond == "gap_after":
        return not _taken(leave.isoformat(), others)
    if cond == "gap1_after":
        return not _taken(leave.isoformat(), others) and any(
            s["arrival"][:10] == (leave + timedelta(days=1)).isoformat() for s in others)
    return False


def same_day_turnover(stay: dict, stays: list[dict]) -> bool:
    """Another guest checks out of this home on this guest's arrival day."""
    return any(s["departure"][:10] == stay["arrival"][:10] for s in _others(stay, stays))


def blocked(rule: ScheduledRule, stay: dict, stays: list[dict]) -> bool:
    return rule.early_checkin and stay.get("kind", "stay") == "stay" and same_day_turnover(stay, stays)


def matches(rule: ScheduledRule, stay: dict, stays: list[dict], cin: time, cout: time, ctx: dict) -> list[tuple[int, datetime, str]]:
    """Every send this rule wants for this stay: [(trigger index, when, key suffix)].
    Plain triggers: only the earliest one that matches. Weekly / change triggers: one per occurrence."""
    best = None
    extra: dict[str, tuple[int, datetime, str]] = {}
    for i, t in enumerate(_triggers(rule)):
        if not condition_met(t.get("condition", "always"), stay, stays, ctx):
            continue
        for when, suffix in due_times(t, stay, cin, cout, ctx):
            if suffix:
                if suffix not in extra or when < extra[suffix][1]:
                    extra[suffix] = (i, when, suffix)
            elif best is None or when < best[1]:
                best = (i, when, "")
    return ([best] if best else []) + list(extra.values())


def first_match(rule: ScheduledRule, stay: dict, stays: list[dict], cin: time, cout: time) -> tuple[int, datetime] | None:
    m = matches(rule, stay, stays, cin, cout, {})
    return (m[0][0], m[0][1]) if m else None


def applies(rule: ScheduledRule, stay: dict) -> bool:
    homes = _homes(rule)
    return not homes or stay["property_name"] in homes


def _fmt_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso[:10])
    except ValueError:
        return iso
    return f"{d:%A, %B} {d.day}"


def _fmt_time(t: time) -> str:
    h = t.hour % 12 or 12
    return f"{h}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}" if t.minute else f"{h} {'AM' if t.hour < 12 else 'PM'}"


def short_home(name: str) -> str:
    return (name or "").split("|")[0].strip()


def values_for(stay: dict, host: str, cin: time, cout: time, db: Session | None = None) -> dict[str, str]:
    from . import calendar_api

    first = (stay.get("guest_name") or "").split()[0] if (stay.get("guest_name") or "").strip() else ""
    home = stay.get("property_name") or ""
    prop = next((p for p in calendar_api.load_properties() if p.get("home") == home), {})
    nights = ""
    try:
        nights = str((date.fromisoformat(stay["departure"][:10]) - date.fromisoformat(stay["arrival"][:10])).days)
    except (KeyError, ValueError):
        pass
    v = {
        "guest_first_name": first,
        "guest_name": stay.get("guest_name") or "",
        "listing_name": short_home(home),
        "check_in": _fmt_date(stay.get("arrival", "")) if stay.get("arrival") else "",
        "check_out": _fmt_date(stay.get("departure", "")) if stay.get("departure") else "",
        "check_in_hour": _fmt_time(stay_cin(stay, cin)),
        "check_out_hour": _fmt_time(stay_cout(stay, cout)),
        "nights": nights,
        "guests": str(stay["guests"]) if isinstance(stay.get("guests"), int) else "",
        "listing_city": prop.get("city", ""),
        "platform": PLATFORMS.get((stay.get("platform") or "").lower(), (stay.get("platform") or "").title()),
        "host_first_name": (host or "").split()[0] if host else "",
    }
    if db is not None:
        for f in home_fields(db, home):
            v[f["key"]] = str(f.get("value") or "")
    return v


def render_full(body: str, values: dict[str, str]) -> tuple[str, list[str]]:
    """Fill in %guest_first_name% / {guest_first_name} tags. Returns (text, tags it couldn't fill).
    A tag that can't be filled stays as it is in the text, so the send step can hold it."""
    missing: list[str] = []

    def sub(m: re.Match) -> str:
        key = m.group(1).lower()
        key = ALIASES.get(key, key)
        val = values.get(key, "")
        if not val:
            if key not in missing:
                missing.append(key)
            return m.group(0)
        return val

    return TAG.sub(sub, body), missing


def render(body: str, stay: dict, host: str, cin: time, cout: time) -> str:
    """Older signature, kept for callers: the filled text only."""
    return render_full(body, values_for(stay, host, cin, cout))[0]


def leftover_tags(text: str) -> list[str]:
    return [ALIASES.get(m.group(1).lower(), m.group(1).lower()) for m in TAG.finditer(text)]


def plan(db: Session, stays: list[dict], now: datetime | None = None, ctx: dict | None = None) -> list[dict]:
    """Every (rule, stay) pair with its send time, for stays that aren't over."""
    ctx = ctx if ctx is not None else context(db, stays)
    cin, cout = checkin_time(db), checkout_time(db)
    rules = db.exec(select(ScheduledRule).where(ScheduledRule.active == True)).all()  # noqa: E712
    everyone = stays + ctx.get("leads", [])
    out = []
    for r in rules:
        for s in everyone:
            if not applies(r, s) or blocked(r, s, stays):
                continue
            for i, when, suffix in matches(r, s, stays, cin, cout, ctx):
                out.append({"rule": r, "stay": s, "due": when, "trigger": i, "suffix": suffix})
    return out


def send_key(rule_id: int, stay_id: str, suffix: str) -> str:
    return f"{rule_id}:{stay_id}" + (f":{suffix}" if suffix else "")


def _stays(cal: dict) -> list[dict]:
    return [{**s, "kind": "stay"} for s in cal.get("stays", []) if (s.get("status") or "").lower() in BOOKED or not s.get("status")]


def _history(db: Session, stays: list[dict]) -> dict[str, list]:
    """Who stayed before: full guest name → [(reservation id, departure)]. Built from saved conversations and the calendar."""
    from . import conversations

    hist: dict[str, list] = {}
    seen = set()
    for c in conversations.load_all():
        r = c.get("reservation") or {}
        if r.get("kind") == "inquiry" or not r.get("id") or (r.get("status") or "").lower() not in BOOKED + ("",):
            continue
        seen.add(r["id"])
        hist.setdefault(_norm_name(r.get("guest_name", "")), []).append((r["id"], (r.get("departure") or "")[:10]))
    for s in stays:
        if s["id"] not in seen:
            hist.setdefault(_norm_name(s.get("guest_name", "")), []).append((s["id"], s["departure"][:10]))
    return hist


def _track_changes(db: Session, stays: list[dict]) -> dict[str, dict]:
    """Remember each stay's dates and guest count; when one changes, note when (for "after the reservation changes")."""
    old = _jl(get_setting(db, "sched_snapshot") or "", {})
    changes = _jl(get_setting(db, "sched_changes") or "", {})
    now = datetime.now().isoformat(timespec="seconds")
    snap = {}
    for s in stays:
        sig = f"{s['arrival'][:10]}|{s['departure'][:10]}|{s.get('guests') or ''}"
        snap[s["id"]] = sig
        if old and s["id"] in old and old[s["id"]] != sig and changes.get(s["id"], {}).get("sig") != sig:
            changes[s["id"]] = {"at": now, "sig": sig.replace("|", "_")}
    cutoff = (datetime.now() - timedelta(days=14)).isoformat()
    changes = {k: v for k, v in changes.items() if v.get("at", "") >= cutoff}
    set_setting(db, "sched_snapshot", json.dumps(snap))
    set_setting(db, "sched_changes", json.dumps(changes))
    return changes


def context(db: Session, stays: list[dict], leads: list[dict] | None = None, track: bool = False) -> dict:
    changes = _track_changes(db, stays) if track else _jl(get_setting(db, "sched_changes") or "", {})
    return {"changes": changes, "history": _history(db, stays), "leads": leads or []}


def _wants(db: Session, timings: tuple[str, ...]) -> bool:
    return any(t.get("timing") in timings for r in db.exec(select(ScheduledRule).where(ScheduledRule.active == True)).all()  # noqa: E712
               for t in _triggers(r))


async def _leads(db: Session, cal: dict, token: str) -> list[dict]:
    """Inquiries and requests to book, only when an active message uses them."""
    out = []
    if _wants(db, ("request",)):
        out += [{**r, "kind": "request"} for r in cal.get("requests", [])]
    if _wants(db, ("inquiry",)):
        from . import calendar_api
        from .hospitable import Hospitable, inquiry_summary

        ids = [p["id"] for p in calendar_api.load_properties() if p.get("id")]
        names = {p["id"]: p["home"] for p in calendar_api.load_properties()}
        try:
            async with Hospitable(token) as api:
                raw = await api.inquiries(ids) if ids else []
        except Exception as e:  # inquiries must never stop the other messages
            log.warning("inquiries for scheduled messages: %s", e)
            raw = []
        for r in raw:
            s = inquiry_summary(r, names)
            if s.get("id"):
                out.append({**s, "kind": "inquiry"})
    return out


# ---------- sending (shared by auto-send and your Send button) ----------


async def hospitable_conflict(api, rule: ScheduledRule, reservation_id: str) -> str:
    """For a message imported from Hospitable: does Hospitable ALSO send it for this stay? "" if not."""
    from .hospitable import HospitableError

    h = _hosp(rule)
    match = [m.lower().strip() for m in h.get("match", []) if isinstance(m, str) and m.strip()]
    if not match:
        return ""
    try:
        items = await api.scheduled_messages(reservation_id)
    except HospitableError:
        if _switch(rule).get("hosp_off"):
            return ""
        return "Couldn't check Hospitable's own schedule, so Savannah held this to avoid a double send."
    for m in items:
        if not isinstance(m, dict) or m.get("cancelled_at"):
            continue
        title = str(m.get("title") or ((m.get("rule") or {}).get("name") if isinstance(m.get("rule"), dict) else "") or "")
        text = str(m.get("message") or "").lower()
        if any(x == title.lower().strip() or (len(x) > 20 and x in text) for x in match):
            when = "already sent it" if m.get("sent_at") else "has it lined up"
            return f"Hospitable {when} for this stay (“{title or 'same text'}”). Turn it off in Hospitable, or skip this one."
    return ""


async def deliver(api, row: "ScheduledSend", rule: ScheduledRule | None, stays_by_id: dict | None, force: bool = False) -> tuple[str, str]:
    """Last checks, then send. Returns (status, message): sent · waiting (held, with why) · skipped · error."""
    from .hospitable import HospitableError

    if row.target == "reservation" and stays_by_id is not None and row.reservation_id not in stays_by_id:
        return "skipped", "This stay was cancelled or is no longer booked."
    text = row.text
    if rule and row.target == "reservation" and not force:
        why = await hospitable_conflict(api, rule, row.reservation_id)
        if why:
            return "waiting", why
    if "smartlock_code" in leftover_tags(text):
        try:
            code = await api.smartlock_code(row.reservation_id)
        except HospitableError:
            code = ""
        if not code:
            return "waiting", "Hospitable has no door code for this stay yet, so Savannah held this message."
        text = TAG.sub(lambda m: code if ALIASES.get(m.group(1).lower(), m.group(1).lower()) == "smartlock_code" else m.group(0), text)
    left = leftover_tags(text)
    if left:
        return "waiting", "Missing: " + ", ".join(FIELDS.get(k, k) for k in left) + ". Fill it in before sending."
    try:
        await api.send(row.reservation_id, text, inquiry=row.target == "inquiry", images=_images(rule) if rule else None)
    except HospitableError as e:
        return "error", str(e)[:300]
    row.text = text
    return "sent", ""


async def _compose(db: Session, rule: ScheduledRule, stay: dict, host: str, cin: time, cout: time) -> tuple[str, str]:
    """The message text for one stay, and notes (AI checks or what's missing)."""
    vals = values_for(stay, host, cin, cout, db)
    if rule.kind == "ai":
        from . import ai_messages

        text, notes, ok = await ai_messages.write_for_stay(db, rule, stay, vals)
        if ok:
            return text, notes
        fb = _ai(rule)
        if fb.get("fallback") == "template" and rule.body.strip():
            t, _missing = render_full(rule.body, vals)
            return t, notes + " Used the backup template instead."
        return text, "HOLD: " + notes
    text, missing = render_full(body_for(rule, stay, cin), vals)
    return text, ""


async def run_due() -> int:
    """Send (or line up) everything that's due now. Called by the watcher every few minutes."""
    from . import calendar_api
    from .hospitable import Hospitable

    with Session(engine) as db:
        token = get_setting(db, "hospitable_token")
        host = get_setting(db, "owner_name") or ""
        if not token:
            return 0
    cal = await calendar_api.stays_for_scheduler(token)
    if not cal:
        return 0
    stays = _stays(cal)
    now = datetime.now()
    made = 0
    with Session(engine) as db:
        ctx = context(db, stays, track=True)  # always keep the change log current, even with nothing active
        if not db.exec(select(ScheduledRule).where(ScheduledRule.active == True)).first():  # noqa: E712
            return 0
        ctx["leads"] = await _leads(db, cal, token)
        cin, cout = checkin_time(db), checkout_time(db)
        to_send: list[int] = []
        for p in plan(db, stays, now, ctx):
            r, s, when = p["rule"], p["stay"], p["due"]
            if when > now or now - when > timedelta(hours=LATE_LIMIT_HOURS):
                continue
            if _triggers(r)[p["trigger"]].get("timing") == "before_checkin" and now >= datetime.combine(
                    date.fromisoformat(s["arrival"][:10]), stay_cin(s, cin)):
                continue  # too late to be useful
            key = send_key(r.id, s["id"], p["suffix"])
            if db.exec(select(ScheduledSend).where(ScheduledSend.key == key)).first():
                continue
            text, notes = await _compose(db, r, s, host, cin, cout)
            hold = notes.startswith("HOLD: ")
            row = ScheduledSend(
                key=key, rule_id=r.id, reservation_id=s["id"], guest_name=s.get("guest_name", ""),
                property_name=s.get("property_name", ""), arrival=s.get("arrival", ""), departure=s.get("departure", ""),
                due_at=when.isoformat(timespec="minutes"), trigger_index=p["trigger"], text=text, status="waiting",
                target="inquiry" if s.get("kind") == "inquiry" else "reservation",
                notes=notes[6:] if hold else notes, error=notes[6:] if hold else "",
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            made += 1
            if r.mode == "auto" and not hold:
                to_send.append(row.id)
        # Hard rule, checked again: a booking may have landed since a message was lined up.
        by_id = {s["id"]: s for s in stays}
        rules = {r.id: r for r in db.exec(select(ScheduledRule)).all()}
        for x in db.exec(select(ScheduledSend).where(ScheduledSend.status.in_(["waiting", "error"]))).all():
            r, s = rules.get(x.rule_id), by_id.get(x.reservation_id)
            if r and s and blocked(r, s, stays):
                x.status, x.error = "skipped", "Another guest checks out that day, so no early check-in."
                db.add(x)
                if x.id in to_send:
                    to_send.remove(x.id)
        db.commit()
    if to_send:
        lead_ids = {s["id"] for s in ctx["leads"]}
        async with Hospitable(token) as api:
            for row_id in to_send:
                with Session(engine) as db:
                    row = db.get(ScheduledSend, row_id)
                    rule = db.get(ScheduledRule, row.rule_id)
                    if not rule or not rule.active:
                        continue  # turned off since it was lined up: leave it waiting for your OK
                    known = by_id if row.reservation_id not in lead_ids else None
                    status, msg = await deliver(api, row, rule, known)
                    row.status, row.error = status, msg
                    if status == "sent":
                        row.sent_at = utcnow()
                    db.add(row)
                    db.commit()
    return made


# ---------- API ----------


def _rule_out(r: ScheduledRule) -> dict:
    return {
        "id": r.id, "name": r.name, "body": r.body, "triggers": _triggers(r), "early_checkin": r.early_checkin,
        "homes": _homes(r), "mode": r.mode, "active": r.active,
        "kind": r.kind or "template", "ai": _ai(r), "images": _images(r) or _jl(r.images_json, []),
        "hospitable": _hosp(r), "switch": _switch(r), "note": r.note or "", "group": group_of(r), "soon": _soon(r),
        "needs_text": (r.kind or "template") == "template" and not r.body.strip(),
    }


def _send_out(x: ScheduledSend, names: dict[int, str]) -> dict:
    return {
        "id": x.id, "rule_id": x.rule_id, "rule_name": names.get(x.rule_id, "Removed message"),
        "reservation_id": x.reservation_id, "guest_name": x.guest_name, "property_name": x.property_name,
        "arrival": x.arrival, "departure": x.departure, "due_at": x.due_at or None,
        "text": x.text, "status": x.status, "error": x.error, "sent_at": x.sent_at.isoformat() if x.sent_at else None,
        "notes": x.notes or "", "target": x.target or "reservation",
    }


@router.get("/api/scheduled")
async def overview(db: Session = Depends(require_login)):
    from . import calendar_api

    rules = db.exec(select(ScheduledRule).order_by(ScheduledRule.id)).all()
    names = {r.id: r.name for r in rules}
    waiting = db.exec(select(ScheduledSend).where(ScheduledSend.status.in_(["waiting", "error"])).order_by(ScheduledSend.due_at)).all()
    recent = db.exec(
        select(ScheduledSend).where(ScheduledSend.status.in_(["sent", "skipped"])).order_by(ScheduledSend.id.desc()).limit(30)
    ).all()
    upcoming: list[dict] = []
    homes: list[str] = []
    soon: list[dict] = []
    token = get_setting(db, "hospitable_token")
    cal = await calendar_api.stays_for_scheduler(token) if token else None
    if cal:
        stays = _stays(cal)
        homes = cal.get("homes", [])
        now = datetime.now()
        today = date.today().isoformat()
        soon = [{"id": s["id"], "guest_name": s.get("guest_name", ""), "property_name": s["property_name"],
                 "arrival": s["arrival"], "departure": s["departure"]}
                for s in stays if s["departure"][:10] >= today][:60]
        done = {x.key for x in db.exec(select(ScheduledSend)).all()}
        for p in sorted(plan(db, stays, now), key=lambda p: p["due"]):
            if p["due"] <= now or send_key(p["rule"].id, p["stay"]["id"], p["suffix"]) in done:
                continue
            upcoming.append({
                "rule_id": p["rule"].id, "rule_name": p["rule"].name, "trigger": p["trigger"], "mode": p["rule"].mode,
                "due_at": p["due"].isoformat(timespec="minutes"), "kind": p["rule"].kind or "template",
                "guest_name": p["stay"].get("guest_name", ""), "property_name": p["stay"].get("property_name", ""),
                "arrival": p["stay"].get("arrival", ""), "departure": p["stay"].get("departure", ""),
            })
            if len(upcoming) >= 80:
                break
    return {
        "rules": [_rule_out(r) for r in rules],
        "waiting": [_send_out(x, names) for x in waiting],
        "recent": [_send_out(x, names) for x in recent],
        "upcoming": upcoming,
        "homes": homes,
        "stays": soon,
        "checkin_time": checkin_time(db).strftime("%H:%M"),
        "checkout_time": checkout_time(db).strftime("%H:%M"),
        "timings": TIMINGS,
        "conditions": CONDITIONS,
        "groups": [{"key": k, "label": v} for k, v in GROUPS],
        "fields": FIELDS,
        "weekdays": WEEKDAYS,
    }


class Trigger(BaseModel):
    timing: str = "before_checkin"
    amount: int = 24
    unit: str = "hours"  # minutes | hours | days
    at: str = "12:00"  # clock time, used with days and weekly
    condition: str = "always"
    weekday: int = 0  # weekly: 0 = Monday


class AiSettings(BaseModel):
    instructions: str = ""
    tone: str = "warm"  # warm | practical
    max_words: int = 80
    must: list[str] = []
    never: list[str] = []
    fallback: str = "hold"  # hold | template
    weather: bool = False  # add the Open-Meteo forecast for the stay to Claude's facts


class SoonBody(BaseModel):
    hours: int = 72
    body: str = ""


class RuleBody(BaseModel):
    name: str
    body: str = ""
    triggers: list[Trigger] = []
    early_checkin: bool = False
    homes: list[str] = []
    mode: str = "suggest"
    active: bool = True
    kind: str = "template"
    ai: AiSettings | None = None
    images: list[str] = []
    soon: SoonBody | None = None


def _check(body: RuleBody) -> None:
    if not body.name.strip():
        raise HTTPException(422, "Give the message a name.")
    if body.kind not in ("template", "ai"):
        raise HTTPException(422, "Pick Template or AI-written.")
    if body.kind == "ai" and not (body.ai and body.ai.instructions.strip()):
        raise HTTPException(422, "Write instructions for Claude.")
    if body.kind == "template" and body.active and not body.body.strip():
        raise HTTPException(422, "This message has no text yet. Add the text before turning it on.")
    if not body.triggers:
        raise HTTPException(422, "Add at least one \"Send when\".")
    if body.mode not in ("auto", "suggest"):
        raise HTTPException(422, "Pick Auto-send or Suggest.")
    for t in body.triggers:
        if t.timing not in TIMINGS or t.condition not in CONDITIONS or t.unit not in UNITS:
            raise HTTPException(422, "Pick when and for which stays.")
        limit = {"minutes": 10080, "hours": 720, "days": 30}[t.unit]
        if not 0 <= t.amount <= limit:
            raise HTTPException(422, "Use up to 30 days (720 hours).")
        if not 0 <= t.weekday <= 6:
            raise HTTPException(422, "Pick a day of the week.")
        try:
            time.fromisoformat(t.at)
        except ValueError:
            raise HTTPException(422, "Use a time like 12:00.")
    for u in body.images:
        if not u.startswith("https://"):
            raise HTTPException(422, "Photos need a public link starting with https://")
    if body.soon and body.soon.body.strip() and not 1 <= body.soon.hours <= 720:
        raise HTTPException(422, "Use between 1 and 720 hours for the short-notice version.")
    if body.ai and not 20 <= body.ai.max_words <= 400:
        raise HTTPException(422, "Keep the length between 20 and 400 words.")


def _guard_on(r: ScheduledRule) -> None:
    """Rules that must hold before a message is switched on."""
    if (r.kind or "template") == "template" and not r.body.strip():
        raise HTTPException(409, "This message has no text yet. Add the text first.")
    if r.kind == "ai" and not _ai(r).get("instructions", "").strip():
        raise HTTPException(409, "Write instructions for Claude first.")
    if _hosp(r).get("match") and not _switch(r).get("hosp_off"):
        raise HTTPException(409, "Turn this message off in Hospitable first, then tick step 2. Otherwise guests get it twice.")
    if not any(t.get("timing") != "hospitable_only" for t in _triggers(r)):
        raise HTTPException(409, "Savannah can't send on this event (Hospitable's API doesn't report it). Keep it in Hospitable.")


def _fields(body: RuleBody) -> dict:
    return {
        "name": body.name.strip(), "body": body.body, "early_checkin": body.early_checkin, "mode": body.mode,
        "active": body.active, "homes_json": json.dumps(body.homes),
        "triggers_json": json.dumps([t.model_dump() for t in body.triggers]),
        "kind": body.kind, "ai_json": json.dumps(body.ai.model_dump()) if body.ai else "",
        "images_json": json.dumps([u.strip() for u in body.images if u.strip()]),
        "soon_json": json.dumps(body.soon.model_dump()) if body.soon and body.soon.body.strip() else "",
    }


@router.post("/api/scheduled/rules")
def create_rule(body: RuleBody, db: Session = Depends(require_login)):
    _check(body)
    if body.kind == "ai":
        body.mode = "suggest"  # new AI-written messages always start with your OK on each one
    r = ScheduledRule(**_fields(body))
    if r.active:
        _guard_on(r)
    db.add(r)
    db.commit()
    db.refresh(r)
    return _rule_out(r)


@router.put("/api/scheduled/rules/{rule_id}")
def update_rule(rule_id: int, body: RuleBody, db: Session = Depends(require_login)):
    _check(body)
    r = db.get(ScheduledRule, rule_id)
    if not r:
        raise HTTPException(404, "That message is gone. Refresh the page.")
    for k, v in _fields(body).items():
        setattr(r, k, v)
    if r.active:
        _guard_on(r)
    db.add(r)
    db.commit()
    return _rule_out(r)


class ActiveBody(BaseModel):
    active: bool


@router.post("/api/scheduled/rules/{rule_id}/active")
def set_active(rule_id: int, body: ActiveBody, db: Session = Depends(require_login)):
    r = db.get(ScheduledRule, rule_id)
    if not r:
        raise HTTPException(404, "That message is gone. Refresh the page.")
    if body.active:
        _guard_on(r)
    r.active = body.active
    db.add(r)
    db.commit()
    return _rule_out(r)


class SwitchBody(BaseModel):
    previewed: bool = False
    hosp_off: bool = False


@router.post("/api/scheduled/rules/{rule_id}/switch")
def set_switch(rule_id: int, body: SwitchBody, db: Session = Depends(require_login)):
    r = db.get(ScheduledRule, rule_id)
    if not r:
        raise HTTPException(404, "That message is gone. Refresh the page.")
    if r.active and not body.hosp_off and _hosp(r).get("match"):
        raise HTTPException(409, "Turn the message off here first.")
    r.switch_json = json.dumps(body.model_dump())
    db.add(r)
    db.commit()
    return _rule_out(r)


@router.delete("/api/scheduled/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(require_login)):
    r = db.get(ScheduledRule, rule_id)
    if r:
        for x in db.exec(select(ScheduledSend).where(ScheduledSend.rule_id == rule_id, ScheduledSend.status == "waiting")).all():
            x.status = "skipped"
            db.add(x)
        db.delete(r)
        db.commit()
    return {"ok": True}


class TimesBody(BaseModel):
    checkin_time: str
    checkout_time: str


@router.post("/api/scheduled/times")
def set_times(body: TimesBody, db: Session = Depends(require_login)):
    try:
        time.fromisoformat(body.checkin_time)
        time.fromisoformat(body.checkout_time)
    except ValueError:
        raise HTTPException(422, "Use times like 15:00.")
    set_setting(db, "checkin_time", body.checkin_time)
    set_setting(db, "checkout_time", body.checkout_time)
    return {"ok": True}


def _find_stay(cal: dict | None, reservation_id: str) -> dict | None:
    if not cal or not reservation_id:
        return None
    return next((s for s in _stays(cal) if s["id"] == reservation_id), None)


class PreviewBody(BaseModel):
    body: str
    reservation_id: str = ""
    home: str = ""
    soon_hours: int = 0  # previewing the short-notice version: say whether this stay would get it


@router.post("/api/scheduled/preview")
async def preview(body: PreviewBody, db: Session = Depends(require_login)):
    from . import calendar_api

    stay = None
    token = get_setting(db, "hospitable_token")
    if body.reservation_id and token:
        stay = _find_stay(await calendar_api.stays_for_scheduler(token), body.reservation_id)
    if not stay:
        stay = {"id": "", "guest_name": "Maria Lopez", "property_name": body.home or "The Craftsman House", "platform": "airbnb", "guests": 2,
                "arrival": (date.today() + timedelta(days=3)).isoformat(), "departure": (date.today() + timedelta(days=6)).isoformat()}
    vals = values_for(stay, get_setting(db, "owner_name") or "", checkin_time(db), checkout_time(db), db)
    text, missing = render_full(body.body, vals)
    later = [m for m in missing if m == "smartlock_code"]
    gets_soon = is_soon(body.soon_hours, stay, checkin_time(db)) if body.soon_hours else None
    return {"text": text, "gets_soon": gets_soon, "missing": [m for m in missing if m not in later], "later": later,
            "sample": not stay.get("id"), "stay": {k: stay.get(k) for k in ("id", "guest_name", "property_name", "arrival", "departure")}}


class SampleBody(BaseModel):
    ai: AiSettings
    reservation_id: str = ""
    home: str = ""


@router.post("/api/scheduled/ai-sample")
async def ai_sample(body: SampleBody, db: Session = Depends(require_login)):
    """Write one AI message for a real stay so you can see it (nothing is sent)."""
    from . import ai_messages, calendar_api

    token = get_setting(db, "hospitable_token")
    stay = _find_stay(await calendar_api.stays_for_scheduler(token), body.reservation_id) if token else None
    if not stay:
        raise HTTPException(422, "Pick an upcoming stay to try it with.")
    if not body.ai.instructions.strip():
        raise HTTPException(422, "Write instructions for Claude first.")
    vals = values_for(stay, get_setting(db, "owner_name") or "", checkin_time(db), checkout_time(db), db)
    rule = ScheduledRule(name="sample", body="", kind="ai", ai_json=json.dumps(body.ai.model_dump()))
    text, notes, ok = await ai_messages.write_for_stay(db, rule, stay, vals)
    return {"text": text, "ok": ok, "checks": notes}


class SendBody(BaseModel):
    text: str = ""
    force: bool = False  # send even though Hospitable also has it lined up


@router.post("/api/scheduled/sends/{send_id}/send")
async def send_now(send_id: int, body: SendBody, db: Session = Depends(require_login)):
    from . import calendar_api
    from .hospitable import Hospitable

    x = db.get(ScheduledSend, send_id)
    if not x or x.status not in ("waiting", "error"):
        raise HTTPException(404, "That message was already handled. Refresh the page.")
    token = get_setting(db, "hospitable_token")
    if not token:
        raise HTTPException(409, "Connect Hospitable in Settings first.")
    rule = db.get(ScheduledRule, x.rule_id)
    cal = await calendar_api.stays_for_scheduler(token)
    stays = _stays(cal) if cal else []
    by_id = {s["id"]: s for s in stays} if cal and (x.target or "reservation") == "reservation" else None
    if rule and rule.early_checkin:
        me = next((s for s in stays if s["id"] == x.reservation_id), None)
        if me and blocked(rule, me, stays):
            x.status, x.error = "skipped", "Another guest checks out that day, so no early check-in."
            db.add(x)
            db.commit()
            raise HTTPException(409, "Another guest now checks out that day, so Savannah skipped this early check-in offer.")
    text = (body.text or x.text).strip()
    if not text:
        raise HTTPException(422, "The message is empty.")
    x.text = text
    async with Hospitable(token) as api:
        status, msg = await deliver(api, x, rule, by_id, force=body.force)
    if status == "sent":
        x.status, x.error, x.sent_at = "sent", "", utcnow()
    elif status == "skipped":
        x.status, x.error = "skipped", msg
    else:
        x.status = "error" if status == "error" else "waiting"
        x.error = msg
    db.add(x)
    db.commit()
    if status != "sent":
        raise HTTPException(409 if status != "error" else 502, msg)
    return {"ok": True}


@router.post("/api/scheduled/sends/{send_id}/skip")
def skip(send_id: int, db: Session = Depends(require_login)):
    x = db.get(ScheduledSend, send_id)
    if x and x.status in ("waiting", "error"):
        x.status = "skipped"
        db.add(x)
        db.commit()
    return {"ok": True}


class ComposeBody(BaseModel):
    key: str
    rule_id: int
    reservation_id: str


@router.post("/api/scheduled/compose")
async def compose(body: ComposeBody, db: Session = Depends(require_login)):
    """Fill a message for one stay so it can go into the open conversation's reply box (nothing is sent)."""
    from . import calendar_api

    if not body.key.startswith(f"{body.rule_id}:{body.reservation_id}"):
        raise HTTPException(422, "That message doesn't belong to this stay.")
    row = db.exec(select(ScheduledSend).where(ScheduledSend.key == body.key)).first()
    if row and row.status in ("sent", "skipped"):
        raise HTTPException(409, "That message was already handled.")
    rule = db.get(ScheduledRule, body.rule_id)
    if not rule:
        raise HTTPException(404, "That message no longer exists.")
    token = get_setting(db, "hospitable_token")
    cal = (await calendar_api.stays_for_scheduler(token)) if token else calendar_api._load()
    stays = _stays(cal) if cal else []
    stay = next((s for s in stays if s["id"] == body.reservation_id), None)
    if rule.early_checkin and stay and blocked(rule, stay, stays):
        raise HTTPException(409, "Another guest now checks out that day, so early check-in isn't possible.")
    if row and row.text.strip():
        return {"text": row.text, "notes": row.error or row.notes}
    if not stay:
        raise HTTPException(404, "Savannah can't find this stay in the calendar. Try again in a minute.")
    host = get_setting(db, "owner_name") or ""
    text, notes = await _compose(db, rule, stay, host, checkin_time(db), checkout_time(db))
    _, missing = render_full(body_for(rule, stay, checkin_time(db)), values_for(stay, host, checkin_time(db), checkout_time(db), db)) if rule.kind != "ai" else ("", [])
    if missing:
        notes = "Savannah couldn't fill: " + ", ".join(FIELDS.get(m, m) for m in missing) + ". Fill it in before sending."
    return {"text": text, "notes": notes[6:] if notes.startswith("HOLD: ") else notes}


class HandledBody(ComposeBody):
    text: str = ""
    status: str = "sent"  # sent (you sent it from the conversation) | skipped (you chose not to)


@router.post("/api/scheduled/handled")
def handled(body: HandledBody, db: Session = Depends(require_login)):
    """Remember a lined-up message was dealt with in the conversation, so it never sends or asks again."""
    from . import calendar_api

    if body.status not in ("sent", "skipped") or not body.key.startswith(f"{body.rule_id}:{body.reservation_id}"):
        raise HTTPException(422, "That message doesn't belong to this stay.")
    row = db.exec(select(ScheduledSend).where(ScheduledSend.key == body.key)).first()
    if row is None:
        stay = _find_stay(calendar_api._load(), body.reservation_id) or {}
        row = ScheduledSend(
            key=body.key, rule_id=body.rule_id, reservation_id=body.reservation_id, guest_name=stay.get("guest_name", ""),
            property_name=stay.get("property_name", ""), arrival=stay.get("arrival", ""), departure=stay.get("departure", ""),
            due_at=datetime.now().isoformat(timespec="minutes"),
        )
    elif row.status in ("sent", "skipped"):
        return {"ok": True}
    row.status, row.error = body.status, ""
    if body.status == "sent":
        row.text, row.sent_at, row.notes = body.text, utcnow(), "Sent by you from the conversation."
    db.add(row)
    db.commit()
    return {"ok": True}


_hosp_cache: dict[str, tuple[datetime, dict]] = {}


@router.get("/api/scheduled/hospitable")
async def hospitable_schedule(home: str, db: Session = Depends(require_login)):
    """What Hospitable itself will send for this home's next stays, matched to Savannah's imported messages.
    Shows which messages Hospitable still sends (so you know what to switch off there)."""
    from . import calendar_api
    from .hospitable import Hospitable, HospitableError

    hit = _hosp_cache.get(home)
    if hit and datetime.now() - hit[0] < timedelta(minutes=10):
        return hit[1]
    token = get_setting(db, "hospitable_token")
    cal = await calendar_api.stays_for_scheduler(token) if token else None
    if not cal:
        return {"ok": False, "counts": {}, "rows": [], "error": "Couldn't read your bookings."}
    today = date.today().isoformat()
    stays = [s for s in _stays(cal) if s["property_name"] == home and s["departure"][:10] >= today][:8]
    rules = [r for r in db.exec(select(ScheduledRule)).all() if _hosp(r).get("match")]
    counts: dict[int, int] = {}
    rows: list[dict] = []
    err = ""
    now = datetime.now()
    try:
        async with Hospitable(token) as api:
            for s in stays:
                for m in await api.scheduled_messages(s["id"]):
                    if not isinstance(m, dict) or m.get("cancelled_at") or m.get("sent_at"):
                        continue
                    title = str(m.get("title") or "")
                    text = str(m.get("message") or "").lower()
                    when = str(m.get("scheduled_for") or "")
                    for r in rules:
                        ms = [x.lower().strip() for x in _hosp(r)["match"] if isinstance(x, str)]
                        if any(x == title.lower().strip() or (len(x) > 20 and x in text) for x in ms):
                            counts[r.id] = counts.get(r.id, 0) + 1
                    try:
                        local = datetime.fromisoformat(when[:19])
                    except ValueError:
                        local = None
                    if local and now <= local <= now + timedelta(days=7):
                        rows.append({"title": title or "Hospitable message", "due_at": when[:16], "guest_name": s.get("guest_name", ""),
                                     "reservation_id": s["id"]})
    except HospitableError as e:
        err = str(e)
    out = {"ok": not err, "counts": counts, "rows": sorted(rows, key=lambda r: r["due_at"]), "error": err}
    _hosp_cache[home] = (datetime.now(), out)
    return out


# ---------- everything lined up, for the inbox's Scheduled tab ----------

_upcoming_cache: dict[str, tuple[datetime, list[dict]]] = {}
UPCOMING_DAYS = 30


def _local_iso(when: str) -> str:
    """Hospitable's '2026-12-09T18:00:00-07:00' as the home's own clock time '2026-12-09T18:00'."""
    return (when or "")[:16]


@router.get("/api/scheduled/upcoming")
async def upcoming(refresh: bool = False, db: Session = Depends(require_login)):
    """Every message lined up to go out in the next 30 days: Hospitable's own and Savannah's automatic ones.
    Cancelled ones stay in the list (marked) so they can be restored."""
    from . import calendar_api
    from .hospitable import Hospitable, HospitableError

    token = get_setting(db, "hospitable_token")
    if not token:
        return {"ok": False, "items": [], "error": "Connect Hospitable in Settings first."}
    cal = await calendar_api.stays_for_scheduler(token)
    if not cal:
        return {"ok": False, "items": [], "error": "Couldn't read your bookings."}
    now = datetime.now()
    today = date.today().isoformat()
    until = (now + timedelta(days=UPCOMING_DAYS)).isoformat(timespec="minutes")
    stays = [s for s in _stays(cal) if s["departure"][:10] >= today and s.get("kind", "stay") == "stay"]
    items: list[dict] = []
    err = ""

    # Hospitable's own (cached 10 minutes per stay; Refresh asks again)
    try:
        async with Hospitable(token) as api:
            gate = asyncio.Semaphore(5)

            async def one(s: dict) -> list[dict]:
                hit = _upcoming_cache.get(s["id"])
                if hit and not refresh and now - hit[0] < timedelta(minutes=10):
                    return hit[1]
                async with gate:
                    msgs = [m for m in await api.scheduled_messages(s["id"]) if isinstance(m, dict)]
                _upcoming_cache[s["id"]] = (now, msgs)
                return msgs

            for s, msgs in zip(stays, await asyncio.gather(*(one(s) for s in stays))):
                for m in msgs:
                    when = _local_iso(str(m.get("scheduled_for") or ""))
                    if m.get("sent_at") or not when or when < now.isoformat(timespec="minutes") or when > until:
                        continue
                    items.append({
                        "source": "hospitable", "id": str(m.get("id") or ""), "title": str(m.get("title") or "Hospitable message"),
                        "text": str(m.get("message") or ""), "due_at": when, "cancelled": bool(m.get("cancelled_at")),
                        "reservation_id": s["id"], "guest_name": s.get("guest_name", ""), "property_name": s.get("property_name", ""),
                        "arrival": s.get("arrival", ""), "departure": s.get("departure", ""), "mode": "auto",
                    })
    except HospitableError as e:
        err = str(e)

    # Savannah's automatic ones (Suggest-mode offers aren't sends: they show as "Offer it" in the conversation)
    rows = {x.key: x for x in db.exec(select(ScheduledSend)).all()}
    ctx = {"changes": _jl(get_setting(db, "sched_changes") or "", {}), "history": {}, "leads": []}
    host = get_setting(db, "owner_name") or ""
    cin, cout = checkin_time(db), checkout_time(db)
    for p in plan(db, stays, now, ctx):
        r, s, due = p["rule"], p["stay"], p["due"]
        if r.mode != "auto" or due <= now or due.isoformat(timespec="minutes") > until:
            continue
        key = send_key(r.id, s["id"], p["suffix"])
        row = rows.get(key)
        if row and row.status != "skipped":
            continue
        text = ""
        if r.kind != "ai":
            text, _missing = render_full(body_for(r, s, cin, due), values_for(s, host, cin, cout, db))
        items.append({
            "source": "savannah", "id": key, "rule_id": r.id, "title": r.name,
            "text": text or "Claude writes this one when it's due.", "due_at": due.isoformat(timespec="minutes"),
            "cancelled": bool(row and row.status == "skipped"),
            "reservation_id": s["id"], "guest_name": s.get("guest_name", ""), "property_name": s.get("property_name", ""),
            "arrival": s.get("arrival", ""), "departure": s.get("departure", ""), "mode": r.mode,
        })
    items.sort(key=lambda i: i["due_at"])
    return {"ok": not err, "items": items, "error": err}


class UpcomingAct(BaseModel):
    source: str  # hospitable | savannah
    id: str  # Hospitable's message id, or Savannah's send key
    reservation_id: str
    rule_id: int = 0


async def _upcoming_act(body: UpcomingAct, db: Session, cancel: bool) -> dict:
    from .hospitable import Hospitable, HospitableAuthError, HospitableError

    if body.source == "hospitable":
        token = get_setting(db, "hospitable_token")
        if not token:
            raise HTTPException(409, "Connect Hospitable in Settings first.")
        try:
            async with Hospitable(token) as api:
                await (api.cancel_scheduled(body.id) if cancel else api.restore_scheduled(body.id))
        except HospitableAuthError:
            raise HTTPException(403, "Hospitable didn't allow it. Your access key may be read-only for messages: "
                                     "make one with write access in Hospitable and paste it in Settings → Connections.")
        except HospitableError as e:
            raise HTTPException(502, str(e))
        _upcoming_cache.pop(body.reservation_id, None)
        _hosp_cache.clear()
        return {"ok": True}
    if body.source != "savannah" or not body.id.startswith(f"{body.rule_id}:{body.reservation_id}"):
        raise HTTPException(422, "That message doesn't belong to this stay.")
    row = db.exec(select(ScheduledSend).where(ScheduledSend.key == body.id)).first()
    if cancel:
        if row is None:
            handled(HandledBody(key=body.id, rule_id=body.rule_id, reservation_id=body.reservation_id, status="skipped"), db)
            row = db.exec(select(ScheduledSend).where(ScheduledSend.key == body.id)).first()
            row.notes = "Cancelled by you from the inbox."
        elif row.status in ("waiting", "error"):
            row.status = "skipped"
        db.add(row)
        db.commit()
    elif row is not None and row.status == "skipped":
        db.delete(row)  # lined up again; the planner sends it when it's due
        db.commit()
    return {"ok": True}


@router.post("/api/scheduled/upcoming/cancel")
async def upcoming_cancel(body: UpcomingAct, db: Session = Depends(require_login)):
    return await _upcoming_act(body, db, True)


@router.post("/api/scheduled/upcoming/restore")
async def upcoming_restore(body: UpcomingAct, db: Session = Depends(require_login)):
    return await _upcoming_act(body, db, False)


# ---------- per-home fields ----------


class HomeField(BaseModel):
    label: str
    value: str = ""
    key: str = ""


class HomeFieldsBody(BaseModel):
    home: str
    fields: list[HomeField]


@router.get("/api/scheduled/home-fields")
def get_home_fields(home: str, db: Session = Depends(require_login)):
    return {"home": home, "fields": home_fields(db, home)}


@router.put("/api/scheduled/home-fields")
def put_home_fields(body: HomeFieldsBody, db: Session = Depends(require_login)):
    out, seen = [], set()
    for f in body.fields:
        label = f.label.strip()
        if not label:
            continue
        key = field_key(f.key or label)
        if not key or key in FIELDS or key in ALIASES or key in seen:
            raise HTTPException(422, f"“{label}” clashes with another field. Use a different name.")
        seen.add(key)
        out.append({"key": key, "label": label, "value": f.value})
    set_setting(db, f"home_fields:{body.home}", json.dumps(out))
    return {"home": body.home, "fields": out}


def status_by_reservation(db: Session) -> dict[str, dict]:
    """For the inbox: the one scheduled message that matters most for each stay.

    Order: didn't send (error) > waiting for your OK > lined up (planned) > sent.
    Uses the saved calendar copy only, so it never calls Hospitable.
    """
    from . import calendar_api

    rules = {r.id: r for r in db.exec(select(ScheduledRule)).all()}
    rank = {"error": 0, "waiting": 1, "planned": 2, "sent": 3}
    out: dict[str, dict] = {}
    today = date.today().isoformat()

    every: dict[str, list[dict]] = {}

    def keep(rid: str, item: dict) -> None:
        every.setdefault(rid, []).append(item)
        cur = out.get(rid)
        if cur is None or rank[item["state"]] < rank[cur["state"]] or (
                item["state"] == cur["state"] == "planned" and item["at"] < cur["at"]):
            out[rid] = item

    for x in db.exec(select(ScheduledSend).where(ScheduledSend.status != "skipped")).all():
        if (x.arrival or "")[:10] < today:
            continue  # the stay has started: an offer (sent or not) is no longer worth showing
        r = rules.get(x.rule_id)
        keep(x.reservation_id, {
            "state": x.status if x.status in rank else "waiting", "name": r.name if r else "Scheduled message",
            "early_checkin": bool(r and r.early_checkin), "mode": r.mode if r else "suggest",
            "at": (x.sent_at.isoformat() if x.sent_at else x.due_at) or "", "send_id": x.id,
            "text": x.text if x.status in ("waiting", "error") else "", "error": x.error,
            "rule_id": x.rule_id, "key": x.key,
        })
    cal = calendar_api._load()
    if cal:
        now = datetime.now()
        done = {x.key for x in db.exec(select(ScheduledSend)).all()}
        stays = _stays(cal)
        ctx = {"changes": _jl(get_setting(db, "sched_changes") or "", {}), "history": {}, "leads": []}
        for p in plan(db, stays, now, ctx):
            r, stay = p["rule"], p["stay"]
            if p["due"] <= now or send_key(r.id, stay["id"], p["suffix"]) in done:
                continue
            keep(stay["id"], {
                "state": "planned", "name": r.name, "early_checkin": r.early_checkin, "mode": r.mode,
                "at": p["due"].isoformat(timespec="minutes"), "send_id": None, "text": "", "error": "",
                "rule_id": r.id, "key": send_key(r.id, stay["id"], p["suffix"]),
            })
    # What you can put in your reply right now: anything waiting for you, and an early check-in offer the stay qualifies for.
    for rid, item in out.items():
        seen: set[str] = set()
        ready = []
        for i in sorted(every.get(rid, []), key=lambda i: rank[i["state"]]):
            if i["key"] in seen or not (i["state"] in ("waiting", "error") or (i["state"] == "planned" and i["early_checkin"])):
                continue
            seen.add(i["key"])
            ready.append({k: i[k] for k in ("key", "rule_id", "name", "early_checkin", "state", "send_id")})
        item["ready"] = ready
    return out


def early_eligible(db: Session, convos: list[dict]) -> set[str]:
    """Stays (past and upcoming) where early check-in was possible: the early check-in offer's own conditions
    (by default, the night before was empty) and nobody checking out that day.

    Uses the saved calendar plus every booked conversation, so older stays are judged by the bookings Savannah
    knows about. A home's first known stay is never counted, since nothing is known about the night before it."""
    from . import calendar_api

    cal = calendar_api._load()
    since = (cal or {}).get("from", "") if cal else ""  # from here on the calendar is the truth (cancelled stays are gone)
    by_id: dict[str, dict] = {}
    for c in convos:
        r = c.get("reservation") or {}
        if since and (r.get("departure") or "")[:10] > since:
            continue
        if r.get("status") == "accepted" and r.get("arrival") and r.get("departure") and r.get("kind", "stay") == "stay":
            by_id[r["id"]] = {"id": r["id"], "property_name": r.get("property_name", ""), "arrival": r["arrival"],
                              "departure": r["departure"], "kind": "stay"}
    if cal:
        for st in _stays(cal):
            if st.get("kind", "stay") == "stay":
                by_id[st["id"]] = st
    stays = list(by_id.values())
    rule = next((r for r in db.exec(select(ScheduledRule).where(ScheduledRule.early_checkin == True)).all()), None)  # noqa: E712
    conds = sorted({t.get("condition", "always") for t in _triggers(rule)} - {"always", "returning", "first_time"}) if rule else []
    conds = conds or ["gap_before"]
    first: dict[str, str] = {}
    for st in stays:
        h = st["property_name"]
        first[h] = min(first.get(h, st["arrival"][:10]), st["arrival"][:10])
    out = set()
    for st in stays:
        if st["arrival"][:10] == first[st["property_name"]]:
            continue
        try:
            if any(condition_met(c, st, stays) for c in conds) and not same_day_turnover(st, stays):
                out.add(st["id"])
        except (KeyError, ValueError):
            continue
    return out


def waiting_count(db: Session) -> int:
    return len(db.exec(select(ScheduledSend).where(ScheduledSend.status.in_(["waiting", "error"]))).all())


EARLY_CHECKIN = (
    "Good news, {guest_first_name}! 🎉 The night before your stay is open, so {home} will be ready early.\n\n"
    "Would you like to check in before {checkin_time}? Early check-in is $15 per hour "
    "(for example, 10 AM is 5 hours = $75).\n\n"
    "Just reply with the time you'd like and I'll confirm.\n\n{host_first_name}"
)


def seed_defaults(db: Session) -> None:
    """First run: one example (early check-in offer, suggest mode) so the page isn't empty."""
    if get_setting(db, "scheduled_seeded"):
        return
    if not db.exec(select(ScheduledRule)).first():
        db.add(ScheduledRule(
            name="Early check-in offer", body=EARLY_CHECKIN, early_checkin=True, mode="suggest", active=True,
            triggers_json=json.dumps([
                {"timing": "before_checkin", "amount": 72, "unit": "hours", "at": "12:00", "condition": "gap1_before"},
                {"timing": "before_checkin", "amount": 2, "unit": "days", "at": "12:00", "condition": "gap_before"},
            ]),
        ))
        db.commit()
    set_setting(db, "scheduled_seeded", "1")

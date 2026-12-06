"""Scheduled messages: templates that go out at a set time around each stay.

Each message has one or more triggers. It goes out ONCE per stay, at the earliest trigger that matches:
  WHEN    x hours, or x days at a set clock time, before/after check-in or check-out
  ONLY IF every stay · night before check-in empty · exactly 1 empty night before · (same for after check-out)
And for the whole message:
  WHERE   all homes, or some of them
  HOW     auto-send through Hospitable, or suggest (waits in "Scheduled" for your OK)
  EARLY CHECK-IN OFFER  hard rule: never when another guest checks out that same day (checked again right before sending)

Routes: /api/scheduled/...
"""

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
    "before_checkin": "before check-in",
    "after_checkin": "after check-in",
    "before_checkout": "before check-out",
    "after_checkout": "after check-out",
}
CONDITIONS = {
    "always": "any stay (no condition)",
    "gap_before": "the night before check-in is open",
    "gap1_before": "there's a 1-night gap before check-in",
    "gap_after": "the night after check-out is open",
    "gap1_after": "there's a 1-night gap after check-out",
}
LATE_LIMIT_HOURS = 48  # if Savannah was off when a message was due, still send it up to 2 days late
BOOKED = ("accepted", "confirmed", "booked", "checkpoint")


class ScheduledRule(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    body: str
    triggers_json: str = "[]"  # [{timing, amount, unit: hours|days, at: "HH:MM" (days only), condition}]
    early_checkin: bool = False  # hard rule: never on a same-day turnover
    homes_json: str = ""  # [] or "" = all homes
    mode: str = "suggest"  # suggest | auto
    active: bool = True
    created_at: datetime = Field(default_factory=utcnow)


class ScheduledSend(SQLModel, table=True):
    """One rule × one stay. Created when it's due; never twice."""

    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)  # f"{rule_id}:{reservation_id}"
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


# ---------- the rules engine ----------


def _homes(rule: ScheduledRule) -> list[str]:
    try:
        v = json.loads(rule.homes_json) if rule.homes_json else []
    except ValueError:
        v = []
    return [h for h in v if isinstance(h, str)]


def _triggers(rule: ScheduledRule) -> list[dict]:
    try:
        v = json.loads(rule.triggers_json or "[]")
    except ValueError:
        v = []
    return [t for t in v if isinstance(t, dict)]


def due_time(t: dict, stay: dict, cin: time, cout: time) -> datetime | None:
    try:
        arrive_day = date.fromisoformat(stay["arrival"][:10])
        leave_day = date.fromisoformat(stay["departure"][:10])
        amount = int(t.get("amount", 0))
    except (KeyError, ValueError, TypeError):
        return None
    timing = t.get("timing")
    if timing not in TIMINGS:
        return None
    before = timing.startswith("before")
    if t.get("unit") == "days":
        try:
            at = time.fromisoformat(t.get("at") or "12:00")
        except ValueError:
            at = time(12)
        day = arrive_day if "checkin" in timing else leave_day
        day = day - timedelta(days=amount) if before else day + timedelta(days=amount)
        return datetime.combine(day, at)
    anchor = datetime.combine(arrive_day, cin) if "checkin" in timing else datetime.combine(leave_day, cout)
    h = timedelta(hours=amount)
    return anchor - h if before else anchor + h


def _others(stay: dict, stays: list[dict]) -> list[dict]:
    return [s for s in stays if s["property_name"] == stay["property_name"] and s["id"] != stay["id"]]


def _taken(night: str, others: list[dict]) -> bool:
    return any(s["arrival"][:10] <= night < s["departure"][:10] for s in others)


def condition_met(cond: str, stay: dict, stays: list[dict]) -> bool:
    if cond == "always":
        return True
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
    return rule.early_checkin and same_day_turnover(stay, stays)


def first_match(rule: ScheduledRule, stay: dict, stays: list[dict], cin: time, cout: time) -> tuple[int, datetime] | None:
    """The earliest trigger whose condition holds, as (index, when)."""
    best = None
    for i, t in enumerate(_triggers(rule)):
        if not condition_met(t.get("condition", "always"), stay, stays):
            continue
        when = due_time(t, stay, cin, cout)
        if when and (best is None or when < best[1]):
            best = (i, when)
    return best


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


def render(body: str, stay: dict, host: str, cin: time, cout: time) -> str:
    """Fill in {guest_first_name} or %guest_first_name% style tags."""
    first = (stay.get("guest_name") or "there").split()[0]
    home = (stay.get("property_name") or "").split("|")[0].strip()
    values = {
        "guest_first_name": first,
        "guest_name": stay.get("guest_name") or "",
        "home": home,
        "property_name": home,
        "checkin_date": _fmt_date(stay.get("arrival", "")),
        "checkout_date": _fmt_date(stay.get("departure", "")),
        "checkin_time": _fmt_time(cin),
        "check_in_hour": _fmt_time(cin),
        "checkout_time": _fmt_time(cout),
        "check_out_hour": _fmt_time(cout),
        "host_first_name": (host or "").split()[0] if host else "",
        "host_name": host or "",
    }

    def sub(m: re.Match) -> str:
        return values.get(m.group(1).lower(), m.group(0))

    return re.sub(r"[{%]\s*([a-zA-Z_]+)\s*[}%]", sub, body)


def plan(db: Session, stays: list[dict], now: datetime | None = None) -> list[dict]:
    """Every (rule, stay) pair with its send time, for stays that aren't over."""
    now = now or datetime.now()
    cin, cout = checkin_time(db), checkout_time(db)
    rules = db.exec(select(ScheduledRule).where(ScheduledRule.active == True)).all()  # noqa: E712
    out = []
    for r in rules:
        for s in stays:
            if not applies(r, s) or blocked(r, s, stays):
                continue
            m = first_match(r, s, stays, cin, cout)
            if m:
                out.append({"rule": r, "stay": s, "due": m[1], "trigger": m[0]})
    return out


def _stays(cal: dict) -> list[dict]:
    return [s for s in cal.get("stays", []) if (s.get("status") or "").lower() in BOOKED or not s.get("status")]


async def run_due() -> int:
    """Send (or line up) everything that's due now. Called by the watcher every few minutes."""
    from . import calendar_api
    from .hospitable import Hospitable, HospitableError

    with Session(engine) as db:
        token = get_setting(db, "hospitable_token")
        host = get_setting(db, "owner_name") or ""
        if not token or not db.exec(select(ScheduledRule).where(ScheduledRule.active == True)).first():  # noqa: E712
            return 0
    cal = await calendar_api.stays_for_scheduler(token)
    if not cal:
        return 0
    stays = _stays(cal)
    now = datetime.now()
    made = 0
    with Session(engine) as db:
        cin, cout = checkin_time(db), checkout_time(db)
        to_send: list[int] = []
        for p in plan(db, stays, now):
            r, s, when = p["rule"], p["stay"], p["due"]
            if when > now or now - when > timedelta(hours=LATE_LIMIT_HOURS):
                continue
            if _triggers(r)[p["trigger"]].get("timing") == "before_checkin" and now >= datetime.combine(
                    date.fromisoformat(s["arrival"][:10]), cin):
                continue  # too late to be useful
            key = f"{r.id}:{s['id']}"
            if db.exec(select(ScheduledSend).where(ScheduledSend.key == key)).first():
                continue
            row = ScheduledSend(
                key=key, rule_id=r.id, reservation_id=s["id"], guest_name=s.get("guest_name", ""),
                property_name=s.get("property_name", ""), arrival=s.get("arrival", ""), departure=s.get("departure", ""),
                due_at=when.isoformat(timespec="minutes"), trigger_index=p["trigger"], text=render(r.body, s, host, cin, cout), status="waiting",
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            made += 1
            if r.mode == "auto":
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
        async with Hospitable(token) as api:
            for row_id in to_send:
                with Session(engine) as db:
                    row = db.get(ScheduledSend, row_id)
                    try:
                        await api.send(row.reservation_id, row.text)
                        row.status, row.sent_at = "sent", utcnow()
                    except HospitableError as e:
                        row.status, row.error = "error", str(e)[:300]
                    db.add(row)
                    db.commit()
    return made


# ---------- API ----------


def _rule_out(r: ScheduledRule) -> dict:
    return {
        "id": r.id, "name": r.name, "body": r.body, "triggers": _triggers(r), "early_checkin": r.early_checkin,
        "homes": _homes(r), "mode": r.mode, "active": r.active,
    }


def _send_out(x: ScheduledSend, names: dict[int, str]) -> dict:
    return {
        "id": x.id, "rule_id": x.rule_id, "rule_name": names.get(x.rule_id, "Removed message"),
        "reservation_id": x.reservation_id, "guest_name": x.guest_name, "property_name": x.property_name,
        "arrival": x.arrival, "departure": x.departure, "due_at": x.due_at or None,
        "text": x.text, "status": x.status, "error": x.error, "sent_at": x.sent_at.isoformat() if x.sent_at else None,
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
    # What's coming: the next few sends per rule.
    upcoming: list[dict] = []
    homes: list[str] = []
    token = get_setting(db, "hospitable_token")
    cal = await calendar_api.stays_for_scheduler(token) if token else None
    if cal:
        stays = _stays(cal)
        homes = cal.get("homes", [])
        now = datetime.now()
        done = {x.key for x in db.exec(select(ScheduledSend)).all()}
        for p in sorted(plan(db, stays, now), key=lambda p: p["due"]):
            if p["due"] <= now or f"{p['rule'].id}:{p['stay']['id']}" in done:
                continue
            upcoming.append({
                "rule_id": p["rule"].id, "rule_name": p["rule"].name, "trigger": p["trigger"], "mode": p["rule"].mode, "due_at": p["due"].isoformat(timespec="minutes"),
                "guest_name": p["stay"].get("guest_name", ""), "property_name": p["stay"].get("property_name", ""),
                "arrival": p["stay"].get("arrival", ""), "departure": p["stay"].get("departure", ""),
            })
            if len(upcoming) >= 40:
                break
    return {
        "rules": [_rule_out(r) for r in rules],
        "waiting": [_send_out(x, names) for x in waiting],
        "recent": [_send_out(x, names) for x in recent],
        "upcoming": upcoming,
        "homes": homes,
        "checkin_time": checkin_time(db).strftime("%H:%M"),
        "checkout_time": checkout_time(db).strftime("%H:%M"),
        "timings": TIMINGS,
        "conditions": CONDITIONS,
    }


class Trigger(BaseModel):
    timing: str = "before_checkin"
    amount: int = 24
    unit: str = "hours"  # hours | days
    at: str = "12:00"  # clock time, used with days
    condition: str = "always"


class RuleBody(BaseModel):
    name: str
    body: str
    triggers: list[Trigger] = []
    early_checkin: bool = False
    homes: list[str] = []
    mode: str = "suggest"
    active: bool = True


def _check(body: RuleBody) -> None:
    if not body.name.strip() or not body.body.strip():
        raise HTTPException(422, "Give the message a name and some text.")
    if not body.triggers:
        raise HTTPException(422, "Add at least one \"Send when\".")
    if body.mode not in ("auto", "suggest"):
        raise HTTPException(422, "Pick Auto-send or Suggest.")
    for t in body.triggers:
        if t.timing not in TIMINGS or t.condition not in CONDITIONS or t.unit not in ("hours", "days"):
            raise HTTPException(422, "Pick when and for which stays.")
        if not 0 <= t.amount <= (720 if t.unit == "hours" else 30):
            raise HTTPException(422, "Use up to 720 hours or 30 days.")
        try:
            time.fromisoformat(t.at)
        except ValueError:
            raise HTTPException(422, "Use a time like 12:00.")


def _fields(body: RuleBody) -> dict:
    return {
        "name": body.name.strip(), "body": body.body, "early_checkin": body.early_checkin, "mode": body.mode,
        "active": body.active, "homes_json": json.dumps(body.homes),
        "triggers_json": json.dumps([t.model_dump() for t in body.triggers]),
    }


@router.post("/api/scheduled/rules")
def create_rule(body: RuleBody, db: Session = Depends(require_login)):
    _check(body)
    r = ScheduledRule(**_fields(body))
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


class PreviewBody(BaseModel):
    body: str


@router.post("/api/scheduled/preview")
async def preview(body: PreviewBody, db: Session = Depends(require_login)):
    sample = {"guest_name": "Maria Lopez", "property_name": "The Craftsman House",
              "arrival": (date.today() + timedelta(days=3)).isoformat(), "departure": (date.today() + timedelta(days=6)).isoformat()}
    return {"text": render(body.body, sample, get_setting(db, "owner_name") or "", checkin_time(db), checkout_time(db))}


class SendBody(BaseModel):
    text: str = ""


@router.post("/api/scheduled/sends/{send_id}/send")
async def send_now(send_id: int, body: SendBody, db: Session = Depends(require_login)):
    from .hospitable import Hospitable, HospitableError

    x = db.get(ScheduledSend, send_id)
    if not x or x.status not in ("waiting", "error"):
        raise HTTPException(404, "That message was already handled. Refresh the page.")
    token = get_setting(db, "hospitable_token")
    if not token:
        raise HTTPException(409, "Connect Hospitable in Settings first.")
    rule = db.get(ScheduledRule, x.rule_id)
    if rule and rule.early_checkin:
        from . import calendar_api

        cal = await calendar_api.stays_for_scheduler(token)
        stays = _stays(cal) if cal else []
        me = next((s for s in stays if s["id"] == x.reservation_id), None)
        if me and blocked(rule, me, stays):
            x.status, x.error = "skipped", "Another guest checks out that day, so no early check-in."
            db.add(x)
            db.commit()
            raise HTTPException(409, "Another guest now checks out that day, so Savannah skipped this early check-in offer.")
    text = (body.text or x.text).strip()
    if not text:
        raise HTTPException(422, "The message is empty.")
    try:
        async with Hospitable(token) as api:
            await api.send(x.reservation_id, text)
    except HospitableError as e:
        x.status, x.error = "error", str(e)[:300]
        db.add(x)
        db.commit()
        raise HTTPException(502, str(e))
    x.text, x.status, x.error, x.sent_at = text, "sent", "", utcnow()
    db.add(x)
    db.commit()
    return {"ok": True}


@router.post("/api/scheduled/sends/{send_id}/skip")
def skip(send_id: int, db: Session = Depends(require_login)):
    x = db.get(ScheduledSend, send_id)
    if x and x.status in ("waiting", "error"):
        x.status = "skipped"
        db.add(x)
        db.commit()
    return {"ok": True}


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

    def keep(rid: str, item: dict) -> None:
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
        })
    cal = calendar_api._load()
    if cal:
        now = datetime.now()
        done = {x.key for x in db.exec(select(ScheduledSend)).all()}
        for p in plan(db, _stays(cal), now):
            r, stay = p["rule"], p["stay"]
            if p["due"] <= now or f"{r.id}:{stay['id']}" in done:
                continue
            keep(stay["id"], {
                "state": "planned", "name": r.name, "early_checkin": r.early_checkin, "mode": r.mode,
                "at": p["due"].isoformat(timespec="minutes"), "send_id": None, "text": "", "error": "",
            })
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

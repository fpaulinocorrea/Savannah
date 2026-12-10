"""Conviction: your investing principles and the decision behind every buy and sale.

Principles are one plain-text document. Every save is kept as a new version, so a
decision always shows the rules it was judged against.

A decision is the why: what you did (or chose not to do) with a ticker, and your
reasoning. If it broke one of your principles it is an override and must say why.
Buys and sales that reach Conviction from your brokerage with no decision behind them
are listed as "needs a decision" once they are a few days old.
"""

import json
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from .auth import require_login
from .conviction import InvAccount, InvSecurity, InvTxn
from .db import get_setting, set_setting, utcnow

router = APIRouter(prefix="/api/conviction")

ACTIONS = ("buy", "add", "trim", "sell", "hold", "pass")
SIDE = {"buy": "buy", "add": "buy", "trim": "sell", "sell": "sell"}  # hold and pass cover no trades
GRACE_DAYS = 3  # a trade gets the "needs a decision" badge once it is this old
COVER_DAYS = 14  # a decision covers same-side trades in this ticker up to two weeks after it
SINCE_KEY = "conviction_decisions_since"


# ---------- tables ----------


class InvPrinciples(SQLModel, table=True):
    """One saved version of your principles. The newest row is the current one."""

    id: int | None = Field(default=None, primary_key=True)
    text: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class InvDecision(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    security_id: str = Field(default="", index=True)  # empty for a ticker you don't hold yet
    ticker: str = Field(default="", index=True)
    action: str = "buy"  # buy, add, trim, sell, hold, pass
    decided_on: date = Field(default_factory=date.today)
    rationale: str = ""
    verdict: str = ""  # Buffet's verdict, when the decision came from a consultation
    checks: str = "[]"  # JSON: [{"rule": 1, "ok": true, "note": ""}]
    principles_version: int | None = None
    override: bool = False
    broken_rules: str = "[]"  # JSON list of rule numbers
    override_reason: str = ""
    source: str = "manual"  # manual, consultation, after_the_fact
    consultation_id: int | None = None
    standing: bool = False  # a standing plan ("buy NVDA every week") covers every same-side trade until ended
    ended_on: date | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class InvDecisionTrade(SQLModel, table=True):
    """A trade tied to a decision by hand (the decision may be after the fact)."""

    txn_id: str = Field(primary_key=True)
    decision_id: int = Field(index=True)


# ---------- principles ----------

_MARKER = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+")
_HEADING = re.compile(r"^\s*#")
_SECTION = re.compile(r"^\s*#+\s*(background|goals?)\b.*$", re.I | re.M)


def _sections(text: str) -> tuple[str, str, str]:
    """(the rules part, the text under '# Goals', the text under '# Background'), in any order.
    Each special section runs until the next special heading; the rules are everything before the first."""
    ms = list(_SECTION.finditer(text))
    if not ms:
        return text, "", ""
    out = {"goals": [], "background": []}
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        key = "background" if m.group(1).lower() == "background" else "goals"
        body = text[m.end():end].strip()
        if body:
            out[key].append(body)
    return text[:ms[0].start()], "\n\n".join(out["goals"]), "\n\n".join(out["background"])


def background(text: str) -> str:
    """Context for Buffet that is never numbered or checked: everything under '# Background'."""
    return _sections(text)[2]


def goals(text: str) -> str:
    """Felipe's long-term goals, everything under '# Goals': weighed as goal fit, never checked by number."""
    return _sections(text)[1]


def rules(text: str) -> list[str]:
    """Each paragraph is a rule; with no blank lines at all, each line is one. List markers are dropped.
    Lines starting with # are headings, never rules, and everything under '# Goals' or '# Background' is context, not rules."""
    text = _sections(text)[0]
    text = "\n".join(line for line in text.splitlines() if not _HEADING.match(line)).strip()
    if not text:
        return []
    parts = re.split(r"\n\s*\n", text) if re.search(r"\n\s*\n", text) else text.splitlines()
    return [_MARKER.sub("", p).strip() for p in parts if p.strip()]


def current_principles(db: Session) -> InvPrinciples | None:
    return db.exec(select(InvPrinciples).order_by(InvPrinciples.id.desc())).first()


def _principles_out(p: InvPrinciples | None, version_no: int) -> dict:
    return {
        "version": version_no if p else None, "id": p.id if p else None, "text": p.text if p else "",
        "saved_at": p.created_at.isoformat() if p else None, "rules": rules(p.text) if p else [],
        "background": background(p.text) if p else "",
        "goals": goals(p.text) if p else "",
    }


def _version_numbers(db: Session) -> dict[int, int]:
    ids = db.exec(select(InvPrinciples.id).order_by(InvPrinciples.id)).all()
    return {pid: n for n, pid in enumerate(ids, 1)}


# ---------- decisions ----------


def _since(db: Session) -> date:
    """The day this feature first ran. Trades on or before it are history and never flagged."""
    v = get_setting(db, SINCE_KEY)
    if not v:
        v = date.today().isoformat()
        set_setting(db, SINCE_KEY, v)
        db.commit()
    return date.fromisoformat(v)


def _is_automatic(t: InvTxn, acct: InvAccount | None) -> bool:
    """401k contributions, dividend reinvestment and similar: nobody decided these one by one."""
    sub = (t.subtype or "").lower()
    name = (t.name or "").lower()
    if any(w in sub or w in name for w in ("reinvest", "contribution", "reward", "staking")):
        return True
    return bool(acct and any(k in (acct.subtype or "").lower() for k in ("401", "403", "457", "pension")))


def _covers(d: InvDecision, t: InvTxn, side: str) -> bool:
    if SIDE.get(d.action) != side:
        return False
    if d.standing:
        return d.decided_on <= t.date and (d.ended_on is None or t.date <= d.ended_on)
    return d.decided_on <= t.date <= d.decided_on + timedelta(days=COVER_DAYS)


def trade_links(db: Session) -> dict[str, int]:
    """Every trade since the feature started that has a decision behind it: txn id -> decision id."""
    out = {r.txn_id: r.decision_id for r in db.exec(select(InvDecisionTrade)).all()}
    by_sec: dict[str, list[InvDecision]] = {}
    for d in db.exec(select(InvDecision)).all():
        if d.security_id:
            by_sec.setdefault(d.security_id, []).append(d)
    for t in _trades(db, date.min):
        if t.id in out:
            continue
        for d in sorted(by_sec.get(t.security_id, []), key=lambda d: d.decided_on, reverse=True):
            if _covers(d, t, t.type):
                out[t.id] = d.id
                break
    return out


def _trades(db: Session, after: date) -> list[InvTxn]:
    q = select(InvTxn).where(InvTxn.type.in_(["buy", "sell"]), InvTxn.date > after)
    return [t for t in db.exec(q).all() if not t.id.startswith("sb:") and t.security_id]


def needs_decision(db: Session) -> list[dict]:
    """Buys and sales since the feature started with no decision, grouped by ticker and side."""
    since = _since(db)
    linked = trade_links(db)
    accts = {a.id: a for a in db.exec(select(InvAccount)).all()}
    secs = {s.id: s for s in db.exec(select(InvSecurity)).all()}
    groups: dict[tuple[str, str], dict] = {}
    for t in sorted(_trades(db, since), key=lambda t: t.date):
        if t.id in linked or _is_automatic(t, accts.get(t.account_id)):
            continue
        s = secs.get(t.security_id)
        g = groups.setdefault((t.security_id, t.type), {
            "security_id": t.security_id, "ticker": s.ticker if s else "", "name": s.name if s else t.name,
            "side": t.type, "trades": [], "first": t.date.isoformat(), "last": t.date.isoformat(), "overdue": False,
        })
        g["trades"].append({"id": t.id, "date": t.date.isoformat(), "quantity": abs(t.quantity), "price": t.price,
                            "cents": abs(t.amount_cents), "account": accts[t.account_id].name if t.account_id in accts else ""})
        g["last"] = t.date.isoformat()
        if (date.today() - t.date).days >= GRACE_DAYS:
            g["overdue"] = True
    return sorted(groups.values(), key=lambda g: g["last"], reverse=True)


def _decision_out(d: InvDecision, versions: dict[int, int], principle_rules: dict[int, list[str]], trades: list[str]) -> dict:
    v = d.principles_version
    return {
        "id": d.id, "security_id": d.security_id, "ticker": d.ticker, "action": d.action, "decided_on": d.decided_on.isoformat(),
        "rationale": d.rationale, "verdict": d.verdict, "checks": json.loads(d.checks or "[]"),
        "principles_version": versions.get(v) if v else None, "principles_id": v,
        "rules": principle_rules.get(v, []) if v else [],
        "override": d.override, "broken_rules": json.loads(d.broken_rules or "[]"), "override_reason": d.override_reason,
        "source": d.source, "consultation_id": d.consultation_id, "standing": d.standing,
        "ended_on": d.ended_on.isoformat() if d.ended_on else None, "trades": trades,
        "created_at": d.created_at.isoformat(), "updated_at": d.updated_at.isoformat(),
    }


def decisions_for(db: Session, security_id: str = "") -> list[dict]:
    q = select(InvDecision)
    if security_id:
        q = q.where(InvDecision.security_id == security_id)
    rows = db.exec(q.order_by(InvDecision.decided_on.desc(), InvDecision.id.desc())).all()
    versions = _version_numbers(db)
    texts = {p.id: rules(p.text) for p in db.exec(select(InvPrinciples)).all()}
    by_decision: dict[int, list[str]] = {}
    for txn, did in trade_links(db).items():
        by_decision.setdefault(did, []).append(txn)
    return [_decision_out(d, versions, texts, by_decision.get(d.id, [])) for d in rows]


# ---------- routes ----------


class PrinciplesBody(BaseModel):
    text: str


@router.get("/principles")
def get_principles(db: Session = Depends(require_login)):
    versions = _version_numbers(db)
    cur = current_principles(db)
    history = db.exec(select(InvPrinciples).order_by(InvPrinciples.id.desc())).all()
    return {
        "current": _principles_out(cur, versions.get(cur.id, 0) if cur else 0),
        "history": [{"version": versions[p.id], "id": p.id, "saved_at": p.created_at.isoformat(), "rules": len(rules(p.text))} for p in history],
    }


@router.get("/principles/{principles_id}")
def get_principles_version(principles_id: int, db: Session = Depends(require_login)):
    p = db.get(InvPrinciples, principles_id)
    if not p:
        raise HTTPException(404, "That version of your principles doesn't exist.")
    return _principles_out(p, _version_numbers(db)[p.id])


@router.put("/principles")
def save_principles(body: PrinciplesBody, db: Session = Depends(require_login)):
    text = body.text.strip()
    cur = current_principles(db)
    if cur and cur.text.strip() == text:
        return get_principles(db)  # nothing changed: no new version
    db.add(InvPrinciples(text=text))
    db.commit()
    return get_principles(db)


class DecisionBody(BaseModel):
    security_id: str = ""
    ticker: str = ""
    action: str = "buy"
    decided_on: date | None = None
    rationale: str = ""
    broken_rules: list[int] = []
    override_reason: str = ""
    source: str = "manual"
    standing: bool = False
    ended_on: date | None = None
    trades: list[str] = []
    verdict: str | None = None  # from a Buffet consultation
    checks: list[dict] | None = None
    consultation_id: int | None = None


def _apply(db: Session, d: InvDecision, body: DecisionBody) -> None:
    if body.action not in ACTIONS:
        raise HTTPException(400, f"Action must be one of: {', '.join(ACTIONS)}.")
    sec = db.get(InvSecurity, body.security_id) if body.security_id else None
    ticker = (sec.ticker if sec else body.ticker).strip().upper()
    if not ticker and not sec:
        raise HTTPException(400, "Pick a holding or type a ticker.")
    if not body.rationale.strip():
        raise HTTPException(400, "Write down why. One or two sentences is enough.")
    broken = sorted({int(n) for n in body.broken_rules if int(n) > 0})
    if broken and not body.override_reason.strip():
        raise HTTPException(400, "You're going against your principles: say in one line why you're doing it anyway.")
    if not body.security_id and ticker:
        sec = db.exec(select(InvSecurity).where(InvSecurity.ticker == ticker)).first()
    d.security_id = sec.id if sec else ""
    d.ticker = ticker
    d.action = body.action
    d.decided_on = body.decided_on or date.today()
    d.rationale = body.rationale.strip()
    d.broken_rules = json.dumps(broken)
    d.override = bool(broken)
    d.override_reason = body.override_reason.strip() if broken else ""
    d.source = body.source if body.source in ("manual", "after_the_fact", "consultation") else "manual"
    d.standing = body.standing and body.action in ("buy", "add", "trim", "sell")
    d.ended_on = body.ended_on if d.standing else None
    if body.verdict is not None:
        d.verdict = body.verdict.strip()
    if body.checks is not None:
        d.checks = json.dumps([{"rule": int(c.get("rule", 0)), "ok": bool(c.get("ok")), "note": str(c.get("note", ""))[:300]} for c in body.checks])
    if body.consultation_id:
        d.consultation_id, d.source = body.consultation_id, "consultation"
    if d.principles_version is None:
        cur = current_principles(db)
        d.principles_version = cur.id if cur else None
    d.updated_at = utcnow()


def _link_trades(db: Session, decision_id: int, txn_ids: list[str]) -> None:
    for tid in txn_ids:
        if not db.get(InvTxn, tid):
            continue
        row = db.get(InvDecisionTrade, tid) or InvDecisionTrade(txn_id=tid, decision_id=decision_id)
        row.decision_id = decision_id
        db.add(row)


@router.get("/decisions")
def list_decisions(security_id: str = "", db: Session = Depends(require_login)):
    needs = needs_decision(db)
    if security_id:
        needs = [g for g in needs if g["security_id"] == security_id]
    return {"decisions": decisions_for(db, security_id), "needs": needs,
            "overdue": sum(1 for g in needs if g["overdue"]), "actions": list(ACTIONS)}


@router.post("/decisions")
def add_decision(body: DecisionBody, db: Session = Depends(require_login)):
    d = InvDecision()
    _apply(db, d, body)
    db.add(d)
    db.commit()
    db.refresh(d)
    _link_trades(db, d.id, body.trades)
    db.commit()
    return {"id": d.id}


@router.put("/decisions/{decision_id}")
def change_decision(decision_id: int, body: DecisionBody, db: Session = Depends(require_login)):
    d = db.get(InvDecision, decision_id)
    if not d:
        raise HTTPException(404, "That decision doesn't exist any more.")
    _apply(db, d, body)
    db.add(d)
    _link_trades(db, d.id, body.trades)
    db.commit()
    return {"id": d.id}


@router.delete("/decisions/{decision_id}")
def delete_decision(decision_id: int, db: Session = Depends(require_login)):
    d = db.get(InvDecision, decision_id)
    if not d:
        raise HTTPException(404, "That decision doesn't exist any more.")
    for row in db.exec(select(InvDecisionTrade).where(InvDecisionTrade.decision_id == decision_id)).all():
        db.delete(row)
    db.delete(d)
    db.commit()
    return {"ok": True}

"""Chart of accounts screen: /api/books/chart/*.

Balance accounts (what you own, what you owe, owner's share) and categories (income, expenses):
add, rename, move inside another account, hide, delete, merge, and set a balance from a statement.
"""

import json
import uuid
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from .auth import require_login
from .db import get_setting, set_setting
from .ledger import BankAccount, BankLink, LedgerAccount, Rule, Txn, TxnSplit, kind, splits_for, txn_lines

router = APIRouter()

# key: (QuickBooks type saved in the database, friendly name, side)
# side: own | owe | yours (balance accounts) · income | expense (categories)
TYPES: dict[str, tuple[str, str, str]] = {
    "bank": ("Bank", "Bank account", "own"),
    "ar": ("Accounts receivable (A/R)", "Money owed to you", "own"),
    "current_asset": ("Other Current Assets", "Other current asset", "own"),
    "fixed": ("Fixed Assets", "Property & equipment", "own"),
    "other_asset": ("Other Assets", "Other asset", "own"),
    "card": ("Credit Card", "Credit card", "owe"),
    "ap": ("Accounts payable (A/P)", "Bills to pay", "owe"),
    "current_liab": ("Other Current Liabilities", "Short-term debt", "owe"),
    "long_liab": ("Long Term Liabilities", "Loan or mortgage", "owe"),
    "equity": ("Equity", "Owner's equity", "yours"),
    "income": ("Income", "Income", "income"),
    "other_income": ("Other Income", "Other income", "income"),
    "expense": ("Expenses", "Expense", "expense"),
    "other_expense": ("Other Expense", "Other expense", "expense"),
    "cogs": ("Cost of Goods Sold", "Cost of goods sold", "expense"),
}
BALANCE_SIDES = ("own", "owe", "yours")
_SIDE_WORDS = {"own": "You own", "owe": "You owe", "yours": "Yours", "income": "Money in", "expense": "Money out"}

# Savannah's own code looks these up by name: keep the name, never delete.
PROTECTED = {"opening balance equity": "Savannah uses this one for starting balances."}

FAR = date(2100, 1, 1)


def type_key(account_type: str) -> str:
    t = " ".join((account_type or "").lower().replace("(", " ").replace(")", " ").replace("_", " ").split())
    k = kind(account_type)
    if k == "income":
        return "other_income" if "other" in t else "income"
    if k == "expense":
        if "cost of goods" in t:
            return "cogs"
        return "other_expense" if "other" in t else "expense"
    if k == "owner":
        return "equity"
    if t.startswith("bank"):
        return "bank"
    if "receivable" in t:
        return "ar"
    if "current asset" in t:
        return "current_asset"
    if "fixed asset" in t:
        return "fixed"
    if t.startswith("credit card"):
        return "card"
    if "payable" in t:
        return "ap"
    if "current liabilit" in t:
        return "current_liab"
    if "liabilit" in t or "loan" in t:
        return "long_liab"
    return "other_asset"


def side_of(a: LedgerAccount) -> str:
    return TYPES[type_key(a.type)][2]


def _family(side: str) -> str:
    return "balance" if side in BALANCE_SIDES else "category"


def _sign(side: str) -> int:
    """Debit-positive ledger numbers → the way people read them (owed, income and equity as positive)."""
    return 1 if side in ("own", "expense") else -1


def _linked(db: Session) -> dict[int, BankAccount]:
    return {b.ledger_account_id: b for b in db.exec(select(BankAccount)).all() if b.ledger_account_id}


def _short_bank(db: Session, b: BankAccount) -> str:
    """'Chase ••2435' for the little pill."""
    link = db.get(BankLink, b.item_id)
    inst = (link.institution if link else "").split(" - ")[0].strip()
    words = inst.split()
    if len(inst) > 14:
        inst = " ".join(words[:2])
    return f"{inst} ••{b.mask}".strip()


def _uses(db: Session, acct_id: int) -> int:
    """Everything that points at this account (hidden history and rules included)."""
    n = len(db.exec(select(Txn.id).where((Txn.account_id == acct_id) | (Txn.category_id == acct_id))).all())
    n += len(db.exec(select(TxnSplit.id).where(TxnSplit.category_id == acct_id)).all())
    n += len(db.exec(select(Rule.id).where(Rule.category_id == acct_id)).all())
    for r in db.exec(select(Rule).where(Rule.split_json != "")).all():
        if any(p.get("category_id") == acct_id for p in _parts(r)):
            n += 1
    return n


def _parts(r: Rule) -> list[dict]:
    try:
        return json.loads(r.split_json or "[]") or []
    except ValueError:
        return []


def _children(db: Session, a: LedgerAccount) -> list[LedgerAccount]:
    pre = a.name + ":"
    return [x for x in db.exec(select(LedgerAccount)).all() if x.name.startswith(pre)]


def _ledger(db: Session):
    from . import reports

    return reports.ledger_lines(db, None, FAR)


# ---------- the list ----------


@router.get("/api/books/chart")
def chart(db: Session = Depends(require_login)):
    accounts = db.exec(select(LedgerAccount)).all()
    linked = _linked(db)
    year_start = date.today().replace(month=1, day=1)
    bal: dict[int, int] = defaultdict(int)
    ytd: dict[int, int] = defaultdict(int)
    count: dict[int, int] = defaultdict(int)
    for t, acct_id, d, _m in _ledger(db):
        bal[acct_id] += d
        count[acct_id] += 1
        if t.date >= year_start and t.date <= date.today():
            ytd[acct_id] += d

    names = {a.name for a in accounts}
    out = []
    totals = {"own": 0, "owe": 0, "yours": 0, "income": 0, "expense": 0}
    for a in sorted(accounts, key=lambda x: x.name.lower()):
        key = type_key(a.type)
        side = TYPES[key][2]
        balance_side = side in BALANCE_SIDES
        shown = _sign(side) * (bal[a.id] if balance_side else ytd[a.id])
        totals[side] += shown
        parent = a.name.rsplit(":", 1)[0] if ":" in a.name else ""
        b = linked.get(a.id)
        out.append({
            "id": a.id, "name": a.name, "short": a.name.rsplit(":", 1)[-1] if parent in names else a.name,
            "parent": parent if parent in names else "",
            "type_key": key, "type_label": TYPES[key][1], "side": side,
            "cents": shown, "entries": count[a.id], "active": a.active,
            "description": a.description, "source": a.source,
            "linked": f"{b.name} ••{b.mask}" if b else "",
            "linked_short": _short_bank(db, b) if b else "",
            "protected": PROTECTED.get(a.name.lower(), ""),
        })
    # Profit (or loss) that hasn't been closed into an equity account yet: all income − all expenses, ever.
    profit = 0
    for a in accounts:
        if side_of(a) in ("income", "expense"):
            profit -= bal[a.id]
    totals["yours"] += profit
    return {
        "accounts": out,
        "totals": totals,
        "profit_so_far": profit,
        "year": year_start.year,
        "types": [{"key": k, "label": v[1], "side": v[2]} for k, v in TYPES.items() if k != "other_asset"],
    }


# ---------- one account ----------


def _month_ends(n: int) -> list[date]:
    today = date.today()
    out = []
    y, m = today.year, today.month
    for _ in range(n):
        out.append(date(y, m, 1))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return list(reversed(out))  # first day of each month; the last one stands for "today"


def _entries(db: Session, a: LedgerAccount, offset: int, limit: int) -> tuple[list[dict], int]:
    side = side_of(a)
    accounts = {x.id: x for x in db.exec(select(LedgerAccount)).all()}
    stmt = select(Txn).where(Txn.hidden == False)  # noqa: E712
    txns = db.exec(stmt).all()
    parts = splits_for(db, [t.id for t in txns])
    rows = []
    for t in txns:
        if t.account_id == a.id:
            # Money side: the other side is the category (or "Split").
            lines = txn_lines(t, parts)
            other = "Split" if len(lines) > 1 else (accounts[lines[0][0]].name if lines and lines[0][0] in accounts else "")
            rows.append((t, t.amount_cents, other, ""))
        for sp in parts.get(t.id, []):
            if sp.category_id == a.id:
                rows.append((t, -sp.amount_cents, accounts[t.account_id].name if t.account_id in accounts else "", sp.memo))
        if t.id not in parts and t.category_id == a.id:
            rows.append((t, -t.amount_cents, accounts[t.account_id].name if t.account_id in accounts else "", ""))
    rows.sort(key=lambda r: (r[0].date, r[0].id), reverse=True)
    page = rows[offset : offset + limit]
    return [
        {
            "txn_id": t.id, "date": t.date.isoformat(),
            "description": (t.merchant or t.description or "").strip()[:140] + (f" · {memo}" if memo else ""),
            "other": other, "cents": _sign(side) * d,
            "can_undo": t.source == "you" and t.external_id.startswith(("acct-open:", "acct-set:")),
        }
        for t, d, other, memo in page
    ], len(rows)


@router.get("/api/books/chart/{acct_id}")
def one(acct_id: int, offset: int = 0, db: Session = Depends(require_login)):
    a = db.get(LedgerAccount, acct_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    side = side_of(a)
    starts = _month_ends(8)
    month_vals = [0] * len(starts)
    balance = 0
    year_start = date.today().replace(month=1, day=1)
    for t, acct, d, _m in _ledger(db):
        if acct != a.id:
            continue
        if side in BALANCE_SIDES or year_start <= t.date <= date.today():
            balance += d  # categories: this year so far
        for i, s in enumerate(starts):
            if side in BALANCE_SIDES:
                # balance at the end of that month (or today, for this month)
                nxt = starts[i + 1] if i + 1 < len(starts) else FAR
                if t.date < nxt:
                    month_vals[i] += d
            elif t.date >= s and (i + 1 == len(starts) or t.date < starts[i + 1]):
                month_vals[i] += d
    items, total = _entries(db, a, offset, 10)
    b = _linked(db).get(a.id)
    return {
        "id": a.id, "name": a.name, "side": side, "type_key": type_key(a.type),
        "cents": _sign(side) * balance,
        "months": [{"label": s.strftime("%b"), "cents": _sign(side) * v} for s, v in zip(starts, month_vals)],
        "entries": items, "total_entries": total,
        "can_delete": _uses(db, a.id) == 0 and not _children(db, a) and not b and a.name.lower() not in PROTECTED,
        "children": len(_children(db, a)),
        "linked": f"{b.name} ••{b.mask}" if b else "",
    }


# ---------- add / change ----------


class NewAccount(BaseModel):
    name: str
    type_key: str
    parent_id: int | None = None
    description: str = ""
    opening_cents: int | None = None  # read the usual way: owed is positive for a loan
    opening_date: str = ""


def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise HTTPException(422, "Give it a name.")
    if ":" in name:
        raise HTTPException(422, "Leave out the “:” — use “Inside another account” instead.")
    if len(name) > 120:
        raise HTTPException(422, "That name is too long.")
    return name


def _name_taken(db: Session, full: str, except_id: int | None = None) -> bool:
    low = full.lower()
    return any(x.name.lower() == low and x.id != except_id for x in db.exec(select(LedgerAccount)).all())


def _opening_equity(db: Session) -> LedgerAccount:
    eq = db.exec(select(LedgerAccount).where(LedgerAccount.name == "Opening balance equity")).first()
    if not eq:
        eq = LedgerAccount(name="Opening balance equity", type="Equity", source="you")
        db.add(eq)
        db.commit()
        db.refresh(eq)
    return eq


def _parse_day(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        raise HTTPException(422, "Pick a date.")


@router.post("/api/books/chart")
def create(body: NewAccount, db: Session = Depends(require_login)):
    if body.type_key not in TYPES:
        raise HTTPException(422, "Pick what kind of account it is.")
    name = _clean_name(body.name)
    parent = db.get(LedgerAccount, body.parent_id) if body.parent_id else None
    if body.parent_id and not parent:
        raise HTTPException(404, "That parent account is gone.")
    full = f"{parent.name}:{name}" if parent else name
    if _name_taken(db, full):
        raise HTTPException(409, f"There is already an account called “{full}”.")
    qb_type, _label, side = TYPES[body.type_key]
    a = LedgerAccount(name=full, type=qb_type, description=body.description.strip()[:300], source="you")
    db.add(a)
    db.commit()
    db.refresh(a)
    if body.opening_cents and side in BALANCE_SIDES:
        when = _parse_day(body.opening_date) if body.opening_date else date.today()
        eq = _opening_equity(db)
        db.add(Txn(external_id=f"acct-open:{a.id}:{uuid.uuid4().hex[:8]}", source="you", date=when,
                   description=f"Starting balance for {a.name}", amount_cents=_sign(side) * body.opening_cents,
                   account_id=a.id, category_id=eq.id, category_source="you", needs_review=False))
        db.commit()
    return {"id": a.id, "name": a.name}


class ChangeAccount(BaseModel):
    name: str | None = None  # the last part only
    parent_id: int | None = None
    move: bool = False  # True: parent_id is meant (None = on its own)
    type_key: str | None = None
    description: str | None = None
    active: bool | None = None


@router.patch("/api/books/chart/{acct_id}")
def change(acct_id: int, body: ChangeAccount, db: Session = Depends(require_login)):
    a = db.get(LedgerAccount, acct_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    linked = _linked(db).get(a.id)
    protected = PROTECTED.get(a.name.lower())
    old_full = a.name

    if body.name is not None or body.move:
        short = _clean_name(body.name) if body.name is not None else a.name.rsplit(":", 1)[-1]
        if body.move:
            parent = db.get(LedgerAccount, body.parent_id) if body.parent_id else None
            if body.parent_id and not parent:
                raise HTTPException(404, "That parent account is gone.")
            if parent and (parent.id == a.id or parent.name.startswith(a.name + ":")):
                raise HTTPException(422, "An account can't go inside itself.")
            prefix = parent.name if parent else ""
        else:
            prefix = a.name.rsplit(":", 1)[0] if ":" in a.name else ""
        new_full = f"{prefix}:{short}" if prefix else short
        if new_full != old_full:
            if protected:
                raise HTTPException(409, f"“{a.name}” can't be renamed. {protected}")
            if _name_taken(db, new_full, a.id):
                raise HTTPException(409, f"There is already an account called “{new_full}”.")
            kids = _children(db, a)
            for k in kids:
                k_new = new_full + k.name[len(old_full):]
                if _name_taken(db, k_new, k.id) and k_new.lower() not in {x.name.lower() for x in kids}:
                    raise HTTPException(409, f"Moving would clash with “{k_new}”.")
            a.name = new_full
            for k in kids:
                k.name = new_full + k.name[len(old_full):]
                db.add(k)

    if body.type_key is not None and body.type_key != type_key(a.type):
        if body.type_key not in TYPES:
            raise HTTPException(422, "Pick what kind of account it is.")
        if linked:
            raise HTTPException(409, f"This account is linked to {linked.name} ••{linked.mask}, so its kind stays the same.")
        if protected:
            raise HTTPException(409, f"“{a.name}” stays an equity account. {protected}")
        if _family(TYPES[body.type_key][2]) != _family(side_of(a)):
            raise HTTPException(422, "A balance account can't become a category (or the other way round).")
        a.type = TYPES[body.type_key][0]
        if a.source == "starter":
            a.source = "you"

    if body.description is not None:
        a.description = body.description.strip()[:300]

    if body.active is not None and body.active != a.active:
        if not body.active and linked:
            raise HTTPException(409, f"This account is linked to {linked.name} ••{linked.mask}. "
                                     "Leave the bank account out in Books instead.")
        if not body.active and protected:
            raise HTTPException(409, f"“{a.name}” can't be hidden. {protected}")
        a.active = body.active

    db.add(a)
    db.commit()
    return {"ok": True, "id": a.id, "name": a.name}


@router.delete("/api/books/chart/{acct_id}")
def delete(acct_id: int, db: Session = Depends(require_login)):
    a = db.get(LedgerAccount, acct_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    if a.name.lower() in PROTECTED:
        raise HTTPException(409, f"“{a.name}” can't be deleted. {PROTECTED[a.name.lower()]}")
    if _linked(db).get(a.id):
        raise HTTPException(409, "This account is linked to the bank, so it can't be deleted.")
    if _children(db, a):
        raise HTTPException(409, "It has accounts inside it. Move or remove those first.")
    n = _uses(db, a.id)
    if n:
        raise HTTPException(409, f"It's used {n} times. Hide it or merge it instead.")
    db.delete(a)
    db.commit()
    return {"ok": True}


class MergeBody(BaseModel):
    into_id: int


@router.post("/api/books/chart/{acct_id}/merge")
def merge(acct_id: int, body: MergeBody, db: Session = Depends(require_login)):
    a = db.get(LedgerAccount, acct_id)
    into = db.get(LedgerAccount, body.into_id)
    if not a or not into:
        raise HTTPException(404, "Account not found.")
    if a.id == into.id:
        raise HTTPException(422, "Pick a different account.")
    if a.name.lower() in PROTECTED:
        raise HTTPException(409, f"“{a.name}” can't be merged away. {PROTECTED[a.name.lower()]}")
    if _linked(db).get(a.id):
        raise HTTPException(409, "This account is linked to the bank, so it can't be merged away.")
    if _children(db, a):
        raise HTTPException(409, "It has accounts inside it. Move or merge those first.")
    if side_of(a) != side_of(into):
        raise HTTPException(422, f"Pick another “{_SIDE_WORDS[side_of(a)]}” account to merge into.")

    moved = 0
    for t in db.exec(select(Txn).where((Txn.account_id == a.id) | (Txn.category_id == a.id))).all():
        if t.account_id == a.id:
            t.account_id = into.id
        if t.category_id == a.id:
            t.category_id = into.id
        db.add(t)
        moved += 1
    for sp in db.exec(select(TxnSplit).where(TxnSplit.category_id == a.id)).all():
        sp.category_id = into.id
        db.add(sp)
        moved += 1
    for r in db.exec(select(Rule)).all():
        changed = False
        if r.category_id == a.id:
            r.category_id, changed = into.id, True
        parts = _parts(r)
        if any(p.get("category_id") == a.id for p in parts):
            for p in parts:
                if p.get("category_id") == a.id:
                    p["category_id"] = into.id
            r.split_json, changed = json.dumps(parts), True
        if changed:
            db.add(r)
    # Cash forecast choices are kept per category id.
    raw = get_setting(db, "forecast_choices")
    if raw:
        try:
            ch = json.loads(raw)
            cats = ch.get("categories") or {}
            if str(a.id) in cats:
                cats.setdefault(str(into.id), cats[str(a.id)])
                del cats[str(a.id)]
                ch["categories"] = cats
                set_setting(db, "forecast_choices", json.dumps(ch))
        except (ValueError, AttributeError):
            pass
    db.delete(a)
    db.commit()
    return {"ok": True, "moved": moved, "into": into.name}


class SetBalance(BaseModel):
    cents: int  # read the usual way: owed is positive for a loan
    date: str
    other_id: int | None = None  # where the difference goes (default: Opening balance equity)


def _balance_on(db: Session, acct_id: int, when: date) -> int:
    from . import reports

    return sum(d for _t, acct, d, _m in reports.ledger_lines(db, None, when) if acct == acct_id)


@router.get("/api/books/chart/{acct_id}/balance-on")
def balance_on(acct_id: int, date: str, db: Session = Depends(require_login)):
    a = db.get(LedgerAccount, acct_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    return {"cents": _sign(side_of(a)) * _balance_on(db, a.id, _parse_day(date))}


@router.post("/api/books/chart/{acct_id}/set-balance")
def set_balance(acct_id: int, body: SetBalance, db: Session = Depends(require_login)):
    a = db.get(LedgerAccount, acct_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    side = side_of(a)
    if side not in BALANCE_SIDES:
        raise HTTPException(422, "Only balance accounts have a balance to set.")
    b = _linked(db).get(a.id)
    if b:
        raise HTTPException(409, f"{b.name} ••{b.mask} gets its balance from the bank. Use the Chase check on Books instead.")
    when = _parse_day(body.date)
    other = db.get(LedgerAccount, body.other_id) if body.other_id else _opening_equity(db)
    if not other or other.id == a.id:
        raise HTTPException(422, "Pick a different account for the difference.")
    now_debit = _balance_on(db, a.id, when)
    want_debit = _sign(side) * body.cents
    diff = want_debit - now_debit
    if diff == 0:
        return {"ok": True, "difference_cents": 0}
    db.add(Txn(external_id=f"acct-set:{a.id}:{uuid.uuid4().hex[:8]}", source="you", date=when,
               description=f"Balance set to ${body.cents / 100:,.2f} (statement)", amount_cents=diff,
               account_id=a.id, category_id=other.id, category_source="you", needs_review=False))
    db.commit()
    return {"ok": True, "difference_cents": _sign(side) * diff}


@router.delete("/api/books/chart/entries/{txn_id}")
def undo_entry(txn_id: int, db: Session = Depends(require_login)):
    t = db.get(Txn, txn_id)
    if not t or t.source != "you" or not t.external_id.startswith(("acct-open:", "acct-set:")):
        raise HTTPException(404, "Only starting balances and balance fixes made here can be undone.")
    db.delete(t)
    db.commit()
    return {"ok": True}

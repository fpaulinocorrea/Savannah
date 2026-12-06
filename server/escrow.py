"""Escrow (and loan balance) from mortgage statements.

A mortgage statement shows more than how a payment was split: the lender also pays bills out of
escrow (property taxes, home insurance, mortgage insurance/PMI). Each of those is money leaving the
escrow account, so Savannah records it: escrow account → the expense category.

Then it checks two numbers against each statement:
  * Escrow balance  (statement)  vs  the escrow account in Savannah on the statement date
  * Outstanding principal         vs  the mortgage (loan) account in Savannah on the statement date
"""

import datetime as dt
import json
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlmodel import Field, Session, SQLModel, select

from .auth import require_login
from .db import get_setting, utcnow
from .ledger import LedgerAccount, Txn, TxnSplit, kind

router = APIRouter()

MATCH_DAYS = 10  # a disbursement already in the books: same amount, within this many days
ESTIMATE_DAYS = 20  # an entry with a guessed date (no statement) can be up to this far off
PAYMENT_LAG_DAYS = 5  # the bank may show the payment a few days after the lender's date

KINDS = {
    "tax": "Property taxes",
    "hazard_insurance": "Home insurance",
    "flood_insurance": "Flood insurance",
    "mortgage_insurance": "Mortgage insurance (PMI)",
    "refund": "Escrow refund to you",
    "other": "Other escrow payment",
}


class MortgageStatement(SQLModel, table=True):
    """What Savannah read from one mortgage statement."""

    id: int | None = Field(default=None, primary_key=True)
    lender: str = ""
    loan4: str = Field(default="", index=True)
    statement_date: dt.date = Field(index=True)
    escrow_balance_cents: int | None = None
    principal_cents: int | None = None
    file_name: str = ""
    info_json: str = "{}"
    read_at: datetime = Field(default_factory=utcnow)


# ---------- reading ----------

PROMPT_EXTRA = """
Also include these keys in the same JSON:
 "escrow_balance": 0.00,          // "Escrow Balance" in the account information (after this statement's activity)
 "principal_balance": 0.00,       // "Outstanding Principal" / unpaid principal balance
 "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD",   // the Transaction Activity dates
 "disbursements": [
   {"date": "YYYY-MM-DD", "description": "as printed, e.g. Tax Disbursement", "type": "tax|hazard_insurance|flood_insurance|mortgage_insurance|refund|other", "amount": 0.00}
 ]
- "disbursements" are amounts the lender PAID OUT OF ESCROW during the period (property taxes, hazard/homeowners insurance, flood insurance, mortgage insurance/PMI/MIP, escrow refunds to the borrower). Not the borrower's payments. Use the transaction amount, always positive. Empty list if none.
"""


def _cents(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        return round(float(str(v).replace("$", "").replace(",", "")) * 100)
    except (TypeError, ValueError):
        return None


def _date(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _kind_of(row: dict) -> str:
    k = str(row.get("type") or "").lower().strip()
    if k in KINDS:
        return k
    d = str(row.get("description") or "").lower()
    if "tax" in d:
        return "tax"
    if "mortgage ins" in d or "pmi" in d or "mip" in d:
        return "mortgage_insurance"
    if "flood" in d:
        return "flood_insurance"
    if "hazard" in d or "homeowner" in d or "insurance" in d:
        return "hazard_insurance"
    if "refund" in d:
        return "refund"
    return "other"


# ---------- which accounts ----------


def escrow_account(db: Session) -> LedgerAccount:
    accts = db.exec(select(LedgerAccount)).all()
    cands = [a for a in accts if "escrow" in a.name.lower() and kind(a.type) == "transfer"]
    cands.sort(key=lambda a: (not a.active, "tax" not in a.name.lower(), a.id))
    if cands:
        return cands[0]
    a = LedgerAccount(name="Escrow Tax and Insurance", type="Other Current Assets", detail_type="Prepaid Expenses", source="you")
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def loan_account(db: Session) -> LedgerAccount | None:
    """The mortgage itself: a loan (liability) account, 'mortgage' in the name first, then the busiest."""
    from sqlalchemy import func

    def uses(a: LedgerAccount) -> int:
        return db.exec(select(func.count()).select_from(Txn).where(Txn.category_id == a.id)).one() + \
            db.exec(select(func.count()).select_from(TxnSplit).where(TxnSplit.category_id == a.id)).one()

    loans = [a for a in db.exec(select(LedgerAccount).where(LedgerAccount.active == True)).all()  # noqa: E712
             if "liabilit" in (a.type or "").lower() and "escrow" not in a.name.lower()]
    scored = [(3 if "mortgage" in a.name.lower() else 1 if "loan" in a.name.lower() else 0, uses(a), a) for a in loans]
    scored = [x for x in scored if x[0] > 0]
    return max(scored, key=lambda x: (x[0], x[1]))[2] if scored else None


def category_for(db: Session, k: str) -> LedgerAccount | None:
    accts = [a for a in db.exec(select(LedgerAccount).where(LedgerAccount.active == True)).all() if kind(a.type) == "expense"]  # noqa: E712

    def score(a: LedgerAccount) -> int:
        n = a.name.lower()
        if k == "tax":
            return 3 if "property tax" in n else 2 if "real estate tax" in n else 1 if "tax" in n and "income" not in n else 0
        if k == "mortgage_insurance":
            return 3 if "pmi" in n.split(":")[-1] else 2 if "mortgage insurance" in n else 0
        if k in ("hazard_insurance", "flood_insurance"):
            if "pmi" in n or "mortgage insurance" in n or "health" in n:
                return 0
            return 3 if "property insurance" in n else 2 if ("hazard" in n or "homeowner" in n) else 1 if "insurance" in n else 0
        return 0

    best = max(accts, key=score, default=None)
    return best if best and score(best) > 0 else None


# ---------- balances ----------


def _lines(db: Session, acct_id: int) -> list[tuple[Txn, int]]:
    from . import reports

    return [(t, d) for t, a, d, _m in reports.ledger_lines(db, None, date(2100, 1, 1)) if a == acct_id]


def _balance(lines: list[tuple[Txn, int]], when: date) -> int:
    return sum(d for t, d in lines if t.date <= when)


# ---------- recording disbursements ----------


def record(db: Session, info: dict) -> dict:
    """Add the statement's escrow disbursements that aren't in the books yet."""
    esc = escrow_account(db)
    lender = (info.get("lender") or "Mortgage").strip()
    loan4 = str(info.get("loan_number_last4") or "")[-4:]
    outs = [(t, -d) for t, d in _lines(db, esc.id) if d < 0]  # money that left escrow: (txn, cents)
    claimed: set[int] = set()  # positions in outs already matched to a disbursement
    added, found, notes = [], [], []

    rows = sorted(info.get("disbursements") or [], key=lambda r: str(r.get("date")))
    for i, row in enumerate(rows):
        cents = abs(_cents(row.get("amount")) or 0)
        when = _date(row.get("date"))
        if not cents or not when:
            continue
        k = _kind_of(row)
        label = KINDS[k]
        item = {"date": when.isoformat(), "label": label, "cents": cents}
        ext = f"escrow:{loan4}:{when.isoformat()}:{cents}:{k}"
        if db.exec(select(Txn).where(Txn.external_id == ext)).first():
            found.append(item)
            continue
        # Already in the books (e.g. a QuickBooks journal entry)? Same amount, close date.
        hit, hit_i = None, -1
        for i, (t, c) in enumerate(outs):  # one transaction can hold several escrow lines (a journal entry)
            if i in claimed or c != cents:
                continue
            gap = abs((t.date - when).days)
            limit = ESTIMATE_DAYS if t.external_id.startswith("escrow-est:") else MATCH_DAYS
            if gap <= limit and (hit is None or gap < abs((hit.date - when).days)):
                hit, hit_i = t, i
        if hit:
            claimed.add(hit_i)
            if hit.external_id.startswith("escrow-est:"):  # now we know the real date
                hit.date, hit.external_id = when, ext
                hit.description = f"{label} paid from escrow · {lender}"
                db.add(hit)
                item["fixed_date"] = True
            found.append(item)
            continue
        if k == "refund":  # money back to you: the bank deposit (filed under escrow) records it
            notes.append(f"Escrow refund of ${cents / 100:,.2f} on {when:%b %-d}: when it reaches your bank, "
                         f"file the deposit under “{esc.name}”.")
            continue
        cat = category_for(db, k)
        t = Txn(external_id=ext, source="you", date=when, description=f"{label} paid from escrow · {lender}",
                merchant=lender, amount_cents=-cents, account_id=esc.id,
                category_id=cat.id if cat else None, category_source="you" if cat else "",
                needs_review=cat is None)
        db.add(t)
        db.flush()
        outs.append((t, cents))
        claimed.add(len(outs) - 1)
        item["category"] = cat.name if cat else ""
        added.append(item)
    db.commit()
    return {"added": added, "found": found, "notes": notes, "escrow_account": esc.name}


def save_statement(db: Session, info: dict, file_name: str = "") -> MortgageStatement | None:
    when = _date(info.get("statement_date"))
    if not when:
        return None
    loan4 = str(info.get("loan_number_last4") or "")[-4:]
    row = db.exec(select(MortgageStatement).where(MortgageStatement.loan4 == loan4, MortgageStatement.statement_date == when)).first()
    if not row:
        row = MortgageStatement(loan4=loan4, statement_date=when)
    row.lender = (info.get("lender") or "").strip()
    row.escrow_balance_cents = _cents(info.get("escrow_balance"))
    row.principal_cents = _cents(info.get("principal_balance"))
    row.file_name = file_name or row.file_name
    row.info_json = json.dumps(info)
    row.read_at = utcnow()
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def process(db: Session, info: dict, file_name: str = "") -> dict:
    """Everything Savannah does with a statement besides the payment split."""
    rec = record(db, info)
    st = save_statement(db, info, file_name)
    rec["check"] = check_one(db, st) if st else None
    return rec


# ---------- checking ----------


def _compare(statement_cents: int | None, lines: list[tuple[Txn, int]], when: date, sign: int, payment_part=None) -> dict | None:
    if statement_cents is None:
        return None
    mine = sign * _balance(lines, when)
    note = ""
    if mine != statement_cents and payment_part is not None:
        # The lender counts a payment on its own date; the bank may show it a few days later.
        late = sum(sign * d for t, d in lines if when < t.date <= when + timedelta(days=PAYMENT_LAG_DAYS) and payment_part(t))
        if late and mine + late == statement_cents:
            mine, note = mine + late, "counting the payment your bank shows a few days later"
    return {"statement_cents": statement_cents, "savannah_cents": mine, "difference_cents": mine - statement_cents,
            "matches": mine == statement_cents, "note": note}


def _hint(cmp: dict | None, lines: list[tuple[Txn, int]], sign: int, when: date, what: str) -> str:
    """A likely reason for a difference, in plain words."""
    if not cmp or cmp["matches"]:
        return ""
    diff = cmp["difference_cents"]
    before = [(t, sign * d) for t, d in lines if t.date <= when]
    # The same entry twice (same day, same amount, two transactions)?
    seen: dict[tuple, Txn] = {}
    for t, v in before:
        key = (t.date, v)
        if key in seen and seen[key].id != t.id and abs(v) == abs(diff):
            return f"The {t.date:%b %-d, %Y} payment looks like it's in the books twice (two {what} entries of ${abs(v) / 100:,.2f})."
        seen[key] = t
    # A recurring escrow payment missing?
    outs = [-v for t, v in before if v < 0]
    if diff > 0 and outs.count(diff) >= 3:
        return f"One payment of ${diff / 100:,.2f} out of escrow seems to be missing (that amount goes out most months)."
    return ""


def check_one(db: Session, st: MortgageStatement, esc_lines=None, loan_lines=None) -> dict:
    esc = escrow_account(db)
    loan = loan_account(db)
    if esc_lines is None:
        esc_lines = _lines(db, esc.id)
    if loan_lines is None:
        loan_lines = _lines(db, loan.id) if loan else []
    is_payment = lambda t: t.account_id != esc.id and (loan is None or t.account_id != loan.id)  # noqa: E731  (money came from the bank)
    info = json.loads(st.info_json or "{}")
    e = _compare(st.escrow_balance_cents, esc_lines, st.statement_date, 1, is_payment)
    ln = _compare(st.principal_cents, loan_lines, st.statement_date, -1, is_payment) if loan else None
    if e:
        e["hint"] = _hint(e, esc_lines, 1, st.statement_date, "escrow")
    if ln:
        ln["hint"] = _hint(ln, loan_lines, -1, st.statement_date, "principal")
    return {
        "id": st.id,
        "statement_date": st.statement_date.isoformat(),
        "lender": st.lender,
        "file_name": st.file_name,
        "escrow": e,
        "loan": ln,
        "disbursements": [
            {"date": str(r.get("date"))[:10], "label": KINDS[_kind_of(r)], "cents": abs(_cents(r.get("amount")) or 0)}
            for r in info.get("disbursements") or []
        ],
    }


@router.get("/api/books/escrow")
def overview(db: Session = Depends(require_login)):
    esc = escrow_account(db)
    loan = loan_account(db)
    esc_lines = _lines(db, esc.id)
    loan_lines = _lines(db, loan.id) if loan else []
    rows = db.exec(select(MortgageStatement).order_by(MortgageStatement.statement_date.desc())).all()
    checks = [check_one(db, st, esc_lines, loan_lines) for st in rows]
    today = date.today()
    return {
        "escrow_account": esc.name,
        "loan_account": loan.name if loan else "",
        "escrow_now_cents": _balance(esc_lines, today),
        "loan_now_cents": -_balance(loan_lines, today) if loan else None,
        "statements": checks,
        "claude_connected": bool(get_setting(db, "claude_key")),
    }


@router.post("/api/books/escrow/statement")
async def upload(file: UploadFile, db: Session = Depends(require_login)):
    """Read a mortgage statement on its own (no payment to split): record escrow payments and check balances."""
    from . import statements

    key = get_setting(db, "claude_key")
    if not key:
        raise HTTPException(422, "Add your Claude key in Settings first. Savannah uses it to read statements.")
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(422, "That file is too big. Statements are usually under 1 MB.")
    name = file.filename or "statement.pdf"
    try:
        info = await statements.read_statement(key, name, data)
    except statements.StatementError as e:
        raise HTTPException(422, str(e))
    if not _date(info.get("statement_date")):
        raise HTTPException(422, "Couldn't find the statement date. Is it a mortgage statement?")
    saved = ""
    try:
        saved = statements.keep_copy(info, name, data) or ""
    except OSError:
        pass
    return process(db, info, saved)


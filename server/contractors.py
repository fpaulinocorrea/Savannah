"""Contractors and 1099s.

Who you paid for work, how much in a year, and whether you have what a 1099-NEC needs (their W-9: legal name,
tax ID, address). Contractors come from QuickBooks' Vendor Contact List; their payments are found by name in
the bank and QuickBooks descriptions ("Zelle payment to Maria Andujo …"). One person can go by several names
(aliases), so payments to each spelling add up to one total.

What counts toward a 1099-NEC here: money out that isn't on a credit card (the card company reports those),
isn't a transfer between your own accounts or an owner draw, and that you haven't marked as not counting.
"""

import csv
import io
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from . import config, quickbooks
from .auth import require_login
from .db import utcnow
from .ledger import LedgerAccount, Txn, is_card, kind

router = APIRouter()


class Contractor(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = ""
    company: str = ""
    email: str = ""
    phone: str = ""
    street: str = ""
    city: str = ""
    state: str = ""
    zip: str = ""
    tax_id: str = ""
    status: str = Field(default="contractor", index=True)  # contractor | vendor (QuickBooks, not a contractor) | ignored
    qb_name: str = Field(default="", index=True)  # the vendor's name in QuickBooks, to update on a new import
    qb_track_1099: bool = False
    notes: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class ContractorAlias(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    contractor_id: int = Field(index=True)
    text: str = ""  # normalized: lower-case words


class ContractorSkip(SQLModel, table=True):
    """A payment you said doesn't count toward anyone's 1099 (a refund, a reimbursement…)."""

    txn_id: int = Field(primary_key=True)


# ---------- names ----------

_SUFFIX = {"llc", "inc", "co", "corp", "ltd", "pllc"}
_STOP = {"zelle", "payment", "transfer", "to", "from", "on", "ref", "conf", "memo", "for"}


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def alias_of(name: str) -> str:
    """A usable alias from a name, or '' if it's too generic to find payments by ("Luis")."""
    words = [w for w in norm(name).split() if w not in _SUFFIX]
    a = " ".join(words)
    return a if len(words) >= 2 or len(a) >= 7 else ""


_ZELLE_TO = re.compile(r"zelle (?:payment|transfer) to (.+)", re.I)


def zelle_name(desc: str) -> str:
    """'Zelle payment to Maria Andujo 31199676588' → 'Maria Andujo'."""
    m = _ZELLE_TO.search(desc or "")
    if not m:
        return ""
    out = []
    for w in m.group(1).split():
        lw = w.lower()
        if any(ch.isdigit() for ch in w) or lw in _STOP or lw.startswith("xxx") or lw.startswith("jpm"):
            break
        out.append(w)
        if len(out) == 4:
            break
    return " ".join(x.capitalize() if x.isupper() or x.islower() else x for x in out)


def _has(hay: str, needle: str) -> int:
    """Where `needle` appears in `hay` as whole words, or -1."""
    i = f" {hay} ".find(f" {needle} ")
    return i


def tin_type(tax_id: str) -> str:
    d = re.sub(r"\D", "", tax_id or "")
    if len(d) != 9:
        return ""
    return "EIN" if re.fullmatch(r"\d{2}-\d{7}", (tax_id or "").strip()) else "SSN"


def threshold_cents(year: int) -> int:
    """1099-NEC filing threshold: $600 through 2025, $2,000 for payments made from 2026 on."""
    return 200_000 if year >= 2026 else 60_000


# ---------- payments ----------


def _method(t: Txn, acct: LedgerAccount | None) -> str:
    d = (t.description or "").lower()
    if acct and is_card(acct.type):
        return "card"
    if "zelle" in d:
        return "zelle"
    if re.search(r"\bcheck\b|\bchk\b|check #", d):
        return "check"
    return "bank"


def year_payments(db: Session, year: int) -> list[dict]:
    """Money out in `year` that could be a payment for work, each with who it went to (if known)."""
    accts = {a.id: a for a in db.exec(select(LedgerAccount)).all()}
    people = {c.id: c for c in db.exec(select(Contractor)).all()}
    aliases = [(a.text, a.contractor_id) for a in db.exec(select(ContractorAlias)).all() if a.text and a.contractor_id in people]
    rank = {"contractor": 0, "ignored": 1, "vendor": 2}
    skipped = {s.txn_id for s in db.exec(select(ContractorSkip)).all()}
    rows = db.exec(
        select(Txn).where(Txn.hidden == False, Txn.amount_cents < 0, Txn.source != "journal",  # noqa: E712
                          Txn.date >= date(year, 1, 1), Txn.date <= date(year, 12, 31))
    ).all()
    out = []
    for t in rows:
        cat = accts.get(t.category_id) if t.category_id else None
        if cat and kind(cat.type) in ("transfer", "owner"):
            continue  # a card payment, a move between your accounts, or money to yourself
        hay = norm(t.description)
        best = None
        for text, cid in aliases:
            pos = _has(hay, text)
            if pos >= 0:
                key = (rank.get(people[cid].status, 3), pos, -len(text))
                if best is None or key < best[0]:
                    best = (key, cid)
        method = _method(t, accts.get(t.account_id))
        out.append({
            "t": t, "contractor_id": best[1] if best else None, "method": method,
            "counts": method != "card" and t.id not in skipped, "skipped": t.id in skipped,
            "category": cat.name if cat else "",
        })
    return out


def _w9_missing(c: Contractor) -> list[str]:
    miss = []
    if not tin_type(c.tax_id):
        miss.append("tax ID")
    if not (c.street and c.zip):
        miss.append("address")
    return miss


def _contractor_json(c: Contractor, aliases: list[ContractorAlias], pays: list[dict], limit: int) -> dict:
    total = sum(-p["t"].amount_cents for p in pays if p["counts"])
    card = sum(-p["t"].amount_cents for p in pays if p["method"] == "card")
    miss = _w9_missing(c)
    return {
        "id": c.id, "name": c.name, "company": c.company, "email": c.email, "phone": c.phone,
        "street": c.street, "city": c.city, "state": c.state, "zip": c.zip,
        "tax_last4": re.sub(r"\D", "", c.tax_id)[-4:] if c.tax_id else "", "tin_type": tin_type(c.tax_id),
        "qb_name": c.qb_name, "qb_track_1099": c.qb_track_1099, "notes": c.notes,
        "w9_missing": miss, "total_cents": total, "card_cents": card,
        "count": sum(1 for p in pays if p["counts"]), "needs_1099": total >= limit,
        "near": not total >= limit and total >= limit * 0.6,
        "aliases": [{"id": a.id, "text": a.text} for a in aliases],
    }


# ---------- API ----------


@router.get("/api/contractors")
def overview(year: int = 0, db: Session = Depends(require_login)):
    year = year or date.today().year
    limit = threshold_cents(year)
    people = db.exec(select(Contractor)).all()
    by_id = {c.id: c for c in people}
    al = defaultdict(list)
    for a in db.exec(select(ContractorAlias)).all():
        al[a.contractor_id].append(a)
    pays = year_payments(db, year)
    per = defaultdict(list)
    for p in pays:
        if p["contractor_id"]:
            per[p["contractor_id"]].append(p)

    contractors = [_contractor_json(c, al[c.id], per[c.id], limit) for c in people if c.status == "contractor"]
    contractors.sort(key=lambda x: (-x["total_cents"], x["name"].lower()))

    # People you paid by Zelle or check who aren't sorted yet: maybe contractors.
    possible: dict[str, dict] = {}
    for p in pays:
        if p["method"] not in ("zelle", "check") or p["skipped"]:
            continue
        cid = p["contractor_id"]
        c = by_id.get(cid) if cid else None
        if c and c.status != "vendor":
            continue
        if c:  # a QuickBooks vendor not marked as a contractor
            key, label, sub = f"v{c.id}", c.name, c.company if c.company and c.company != c.name else ""
        else:
            label = zelle_name(p["t"].description)
            if not alias_of(label):
                continue
            key, sub = "n:" + norm(label), ""
        row = possible.setdefault(key, {"key": key, "label": label, "company": sub, "total_cents": 0, "count": 0,
                                        "last": "", "sample": p["t"].description[:90]})
        row["total_cents"] += -p["t"].amount_cents
        row["count"] += 1
        row["last"] = max(row["last"], p["t"].date.isoformat())
    first = db.exec(select(Txn.date).where(Txn.hidden == False).order_by(Txn.date)).first()  # noqa: E712
    years = list(range(date.today().year, (first.year if first else date.today().year) - 1, -1))
    return {
        "year": year, "years": years, "threshold_cents": limit,
        "contractors": contractors,
        "possible": sorted(possible.values(), key=lambda r: -r["total_cents"]),
        "ignored": [{"id": c.id, "name": c.name} for c in people if c.status == "ignored"],
        "has_import": any(c.qb_name for c in people),
    }


@router.get("/api/contractors/{cid}/payments")
def payments(cid: int, year: int = 0, db: Session = Depends(require_login)):
    year = year or date.today().year
    accts = {a.id: a.name for a in db.exec(select(LedgerAccount)).all()}
    return [
        {"id": p["t"].id, "date": p["t"].date.isoformat(), "description": p["t"].description,
         "amount_cents": p["t"].amount_cents, "method": p["method"], "counts": p["counts"], "skipped": p["skipped"],
         "account": accts.get(p["t"].account_id, ""), "category": p["category"]}
        for p in sorted(year_payments(db, year), key=lambda p: p["t"].date, reverse=True)
        if p["contractor_id"] == cid
    ]


def _get(db: Session, cid: int) -> Contractor:
    c = db.get(Contractor, cid)
    if not c:
        raise HTTPException(404, "That contractor is gone. Refresh the page.")
    return c


def _add_alias(db: Session, cid: int, text: str) -> bool:
    t = norm(text)
    if not t:
        return False
    if db.exec(select(ContractorAlias).where(ContractorAlias.contractor_id == cid, ContractorAlias.text == t)).first():
        return False
    db.add(ContractorAlias(contractor_id=cid, text=t))
    return True


class ContractorEdit(BaseModel):
    name: str | None = None
    company: str | None = None
    email: str | None = None
    phone: str | None = None
    street: str | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = None
    tax_id: str | None = None
    notes: str | None = None


@router.post("/api/contractors")
def create(body: ContractorEdit, db: Session = Depends(require_login)):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(422, "Type the contractor's name.")
    c = Contractor(name=name, status="contractor")
    db.add(c)
    db.commit()
    db.refresh(c)
    _add_alias(db, c.id, alias_of(name) or name)
    db.commit()
    return update(c.id, body, db)


@router.patch("/api/contractors/{cid}")
def update(cid: int, body: ContractorEdit, db: Session = Depends(require_login)):
    c = _get(db, cid)
    data = body.model_dump(exclude_none=True)
    if "tax_id" in data:
        tid = data["tax_id"].strip()
        if tid and not tin_type(tid):
            digits = re.sub(r"\D", "", tid)
            if len(digits) != 9:
                raise HTTPException(422, "A tax ID has 9 digits: 123-45-6789 (SSN) or 12-3456789 (EIN).")
            tid = f"{digits[:2]}-{digits[2:]}"  # 9 digits without dashes: treat as an EIN unless typed as an SSN
        data["tax_id"] = tid
    if "name" in data and not data["name"].strip():
        raise HTTPException(422, "The name can't be empty.")
    for k, v in data.items():
        setattr(c, k, v.strip() if isinstance(v, str) else v)
    db.add(c)
    db.commit()
    return {"ok": True, "id": c.id}


@router.delete("/api/contractors/{cid}")
def remove(cid: int, db: Session = Depends(require_login)):
    """Not a contractor after all. QuickBooks vendors go back to the vendor list; others are ignored."""
    c = _get(db, cid)
    c.status = "vendor" if c.qb_name else "ignored"
    db.add(c)
    db.commit()
    return {"ok": True}


@router.post("/api/contractors/{cid}/restore")
def restore(cid: int, db: Session = Depends(require_login)):
    c = _get(db, cid)
    c.status = "contractor"
    db.add(c)
    db.commit()
    return {"ok": True}


class AliasBody(BaseModel):
    text: str


@router.post("/api/contractors/{cid}/aliases")
def add_alias(cid: int, body: AliasBody, db: Session = Depends(require_login)):
    _get(db, cid)
    if len(norm(body.text)) < 3:
        raise HTTPException(422, "Type at least a few letters of the name as the bank shows it.")
    _add_alias(db, cid, body.text)
    db.commit()
    return {"ok": True}


@router.delete("/api/contractors/{cid}/aliases/{aid}")
def remove_alias(cid: int, aid: int, db: Session = Depends(require_login)):
    a = db.get(ContractorAlias, aid)
    if a and a.contractor_id == cid:
        db.delete(a)
        db.commit()
    return {"ok": True}


class PossibleBody(BaseModel):
    key: str
    action: str  # add | merge | ignore
    into: int | None = None


@router.post("/api/contractors/possible")
def sort_possible(body: PossibleBody, db: Session = Depends(require_login)):
    """Someone you paid: make them a contractor, say they're one you already have, or not a contractor."""
    vendor = db.get(Contractor, int(body.key[1:])) if body.key.startswith("v") and body.key[1:].isdigit() else None
    name = vendor.name if vendor else body.key.removeprefix("n:")
    if body.action == "merge":
        target = _get(db, body.into or 0)
        if vendor:
            for a in db.exec(select(ContractorAlias).where(ContractorAlias.contractor_id == vendor.id)).all():
                a.contractor_id = target.id
                db.add(a)
            for f in ("company", "email", "phone", "street", "city", "state", "zip", "tax_id"):
                if not getattr(target, f) and getattr(vendor, f):
                    setattr(target, f, getattr(vendor, f))
            db.add(target)
            db.delete(vendor)
        else:
            _add_alias(db, target.id, name)
        db.commit()
        return {"ok": True}
    if body.action not in ("add", "ignore"):
        raise HTTPException(422, "Unknown action.")
    status = "contractor" if body.action == "add" else "ignored"
    if vendor:
        vendor.status = status
        db.add(vendor)
        db.commit()
        return {"ok": True, "id": vendor.id}
    label = " ".join(w.capitalize() for w in name.split())
    c = Contractor(name=label, status=status)
    db.add(c)
    db.commit()
    db.refresh(c)
    _add_alias(db, c.id, name)
    db.commit()
    return {"ok": True, "id": c.id}


class SkipBody(BaseModel):
    skip: bool


@router.post("/api/contractors/payments/{txn_id}/skip")
def skip_payment(txn_id: int, body: SkipBody, db: Session = Depends(require_login)):
    row = db.get(ContractorSkip, txn_id)
    if body.skip and not row:
        db.add(ContractorSkip(txn_id=txn_id))
    elif not body.skip and row:
        db.delete(row)
    db.commit()
    return {"ok": True}


# ---------- QuickBooks Vendor Contact List ----------

def import_vendors(db: Session, path: Path) -> dict:
    rows = quickbooks.read_rows(path)
    for i, row in enumerate(rows[:40]):
        names = [quickbooks._norm(c) for c in row]
        if "vendor" in names and ("tax id" in names or "track 1099" in names):
            head = i
            break
    else:
        raise quickbooks.ImportProblem("This doesn't look like QuickBooks' Vendor Contact List.")

    def col(*n):
        return quickbooks._col(names, *n)

    ix = {k: col(*v) for k, v in {
        "vendor": ("vendor",), "company": ("company",), "full": ("full name",), "email": ("email",),
        "phone": ("phone", "phone numbers"), "street": ("bill street",), "city": ("bill city",),
        "state": ("bill state",), "zip": ("bill zip",), "tax": ("tax id",), "track": ("track 1099",),
        "deleted": ("deleted",), "address": ("billing address",),
    }.items()}

    def get(row, k):
        i = ix[k]
        return quickbooks._clean(row[i]) if i is not None and i < len(row) else ""

    added = updated = tracked = 0
    for row in rows[head + 1:]:
        vname = get(row, "vendor")
        if not vname or get(row, "deleted").lower() == "yes" or not any(quickbooks._clean(c) for c in row[1:]):
            continue
        track = get(row, "track").lower() == "yes"
        tracked += track
        c = db.exec(select(Contractor).where(Contractor.qb_name == vname)).first()
        if not c:
            c = Contractor(qb_name=vname, name=vname, status="contractor" if track else "vendor")
            added += 1
        else:
            updated += 1
            if track and c.status == "vendor":
                c.status = "contractor"
        phone = get(row, "phone").replace("Phone:", "").strip()
        fields = {"company": get(row, "company"), "email": get(row, "email"), "phone": phone,
                  "street": get(row, "street"), "city": get(row, "city"), "state": get(row, "state"),
                  "zip": get(row, "zip"), "tax_id": get(row, "tax")}
        for k, v in fields.items():
            if v:
                setattr(c, k, v)
        if c.company == c.name:
            c.company = ""
        c.qb_track_1099 = track
        db.add(c)
        db.commit()
        db.refresh(c)
        for n in {vname, get(row, "company"), " ".join(get(row, "full").split())}:
            a = alias_of(n)
            if a:
                _add_alias(db, c.id, a)
        db.commit()
    return {"added": added, "updated": updated, "tracked": tracked}


class FileBody(BaseModel):
    file: str


@router.post("/api/contractors/import")
def import_file(body: FileBody, db: Session = Depends(require_login)):
    p = (config.IMPORTS_DIR / body.file).resolve()
    if p.parent != config.IMPORTS_DIR.resolve() or not p.exists():
        raise HTTPException(404, "That file isn't in the imports folder anymore.")
    try:
        return import_vendors(db, p)
    except quickbooks.ImportProblem as e:
        raise HTTPException(422, str(e))


# ---------- export for filing ----------

@router.get("/api/contractors/export.csv")
def export(year: int = 0, all: bool = False, db: Session = Depends(require_login)):
    year = year or date.today().year
    data = overview(year, db)
    people = {c.id: c for c in db.exec(select(Contractor)).all()}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Recipient name", "Business name", "TIN type", "TIN", "Street", "City", "State", "ZIP", "Email",
                f"Box 1 nonemployee compensation ({year})", "Payments", "Missing from W-9"])
    for row in data["contractors"]:
        if not (all or row["needs_1099"]):
            continue
        c = people[row["id"]]
        w.writerow([c.name, c.company, tin_type(c.tax_id), c.tax_id, c.street, c.city, c.state, c.zip, c.email,
                    f"{row['total_cents'] / 100:.2f}", row["count"], ", ".join(row["w9_missing"])])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="1099-NEC {year}.csv"'})

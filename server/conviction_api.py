"""Conviction routes: /api/conviction/*."""

import asyncio
import json
import time
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from . import conviction as cv
from . import conviction_decisions, conviction_prices, plaid
from .auth import require_login
from .db import engine, get_setting, set_setting

router = APIRouter(prefix="/api/conviction")
_tasks: set[asyncio.Task] = set()


def _background(coro) -> None:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


def _accounts(db: Session) -> list[dict]:
    links = {lk.item_id: lk for lk in db.exec(select(cv.InvLink)).all()}
    out = []
    for a in db.exec(select(cv.InvAccount)).all():
        lk = links.get(a.item_id)
        out.append({"id": a.id, "item_id": a.item_id, "name": a.name, "mask": a.mask, "subtype": a.subtype, "institution": lk.institution if lk else a.institution,
                    "balance_cents": a.balance_cents, "hidden": a.hidden})
    return out


@router.get("/status")
def status(db: Session = Depends(require_login)):
    client_id, secret = plaid.keys(db)
    links = db.exec(select(cv.InvLink)).all()
    return {
        "plaid_keys": bool(client_id and secret),
        "plaid_items_used": plaid.items_used(db), "plaid_item_limit": plaid.item_limit(db),
        "links": [{"item_id": lk.item_id, "institution": lk.institution, "error": lk.error,
                   "last_sync_at": lk.last_sync_at.isoformat() if lk.last_sync_at else None} for lk in links],
        "accounts": _accounts(db),
        "has_assets": bool(db.exec(select(cv.InvAsset)).first()),
        "syncing": cv.state["syncing"], "last_sync_at": cv.state["last_sync_at"], "last_error": cv.state["last_error"],
        "settings": cv.settings(db),
        "decisions_overdue": sum(1 for g in conviction_decisions.needs_decision(db) if g["overdue"]),
        "categories": [{"id": c.id, "name": c.name} for c in db.exec(select(cv.InvCategory).order_by(cv.InvCategory.sort, cv.InvCategory.id)).all()],
    }


def _category_rows(b: cv.Book, pos: list[dict]) -> list[dict]:
    """One row per category, as on Snowball's Categories page: items, value, invested, gain, now and target.
    Every category shows, even an empty one; what's in none is "No category" (cash: "Cash", unless you have a Cash category)."""
    total = sum(p["value_cents"] for p in pos)
    has_cash_cat = any(c.name.strip().lower() == "cash" for c in b.cats.values())
    groups: dict = {c.id: {"id": c.id, "name": c.name, "target_pct": c.target_pct, "sort": c.sort, "items": 0, "value_cents": 0, "cost_cents": 0, "ids": []}
                    for c in b.cats.values()}
    for p in pos:
        cid = p["category_id"]
        key = cid if cid else ("cash" if p["is_cash"] and not has_cash_cat else "none")
        g = groups.get(key) or groups.setdefault(key, {"id": None, "name": "Cash" if key == "cash" else "No category", "target_pct": None,
                                                       "sort": 10**6, "items": 0, "value_cents": 0, "cost_cents": 0, "ids": []})
        g["items"] += 1
        g["ids"].append(p["id"])
        g["value_cents"] += p["value_cents"]
        g["cost_cents"] += p["cost_cents"]
    for g in groups.values():
        g["gain_cents"] = g["value_cents"] - g["cost_cents"]
        g["gain_pct"] = round(g["gain_cents"] / g["cost_cents"] * 100, 2) if g["cost_cents"] else None
        g["now_pct"] = round(g["value_cents"] / total * 100, 2) if total else 0
    return sorted(groups.values(), key=lambda g: (g["id"] is None, -g["value_cents"]))


@router.get("/overview")
def overview(account: str = "", category: str = "", db: Session = Depends(require_login)):
    b = cv.Book(db, account, category)
    pos = b.positions()
    movers = [p for p in pos if p["day_change_pct"] is not None]
    movers.sort(key=lambda p: p["day_change_pct"])
    return {
        "groups": _category_rows(b, pos) if b.cats and not category else [],
        "positions": pos, "upcoming": _upcoming(b, 6),
        "totals": b.totals(), "composition": b.composition(),
        "gainers": [p for p in reversed(movers) if p["day_change_pct"] > 0][:5],
        "losers": [p for p in movers if p["day_change_pct"] < 0][:5],
        "income_months": b.income_months(24), "income_months_all": b.income_months_all(), "income_years": b.income_years(),
        "future_months": b.future_months(), "goal": b.goal(), "history": b.history(),
    }


def _upcoming(b: cv.Book, n: int) -> list[dict]:
    """The next estimated payments, with the amount a share and how often it pays."""
    fwd = b.forward_income()
    held: dict[str, float] = {}
    for h in b.holdings:
        held[h.security_id] = held.get(h.security_id, 0) + h.quantity
    out = []
    for c in b.calendar()[:n]:
        f = fwd.get(c["security_id"], {})
        q = held.get(c["security_id"], 0)
        tax = 1 - b.settings["tax_pct"] / 100
        out.append({**c, "frequency": f.get("frequency", ""),
                    "per_share": round(c["cents"] / tax / 100 / q, 4) if q and tax else None})
    return out


@router.get("/holdings")
def holdings(account: str = "", db: Session = Depends(require_login)):
    b = cv.Book(db, account)
    return {"holdings": b.positions(), "totals": b.totals()}


@router.get("/holding/{security_id}")
async def holding(security_id: str, account: str = "", db: Session = Depends(require_login)):
    await conviction_prices.backfill(db, security_id)
    b = cv.Book(db, account)
    sec = b.secs.get(security_id)
    if not sec:
        raise HTTPException(404, "No such holding")
    pos = next((p for p in b.positions() if p["id"] == security_id), None)
    t = b.targets.get(security_id)
    return {"security": {"id": sec.id, "ticker": sec.ticker, "name": sec.name, "kind": cv.KIND_LABEL.get(sec.type, "Other"), "price": sec.price},
            "position": pos, **b.trades(security_id),
            "category": {"id": b.category_of(security_id), "target_in_category_pct": t.target_pct if t else 0, "target_pct": b.target_of(security_id),
                         "choices": [{"id": c.id, "name": c.name} for c in b.cats.values()]}}


class NoteBody(BaseModel):
    text: str


@router.post("/holding/{security_id}/notes")
def add_note(security_id: str, body: NoteBody, db: Session = Depends(require_login)):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Write something first")
    if not db.get(cv.InvSecurity, security_id):
        raise HTTPException(404, "No such holding")
    db.add(cv.InvNote(security_id=security_id, text=text[:4000]))
    db.commit()
    return {"ok": True}


@router.delete("/holding/{security_id}/notes/{note_id}")
def delete_note(security_id: str, note_id: int, db: Session = Depends(require_login)):
    n = db.get(cv.InvNote, note_id)
    if n and n.security_id == security_id:
        db.delete(n)
        db.commit()
    return {"ok": True}


@router.get("/dividends")
def dividends(account: str = "", category: str = "", db: Session = Depends(require_login)):
    b = cv.Book(db, account, category)
    pos = [p for p in b.positions() if p["annual_income_cents"]]
    secs = b.secs
    received = [{"id": t.id, "date": t.date.isoformat(), "ticker": (secs[t.security_id].ticker if t.security_id in secs else ""),
                 "name": (secs[t.security_id].name if t.security_id in secs else t.name), "kind": t.subtype, "cents": -t.amount_cents}
                for t in reversed(b.incomes())]
    years = b.income_years()
    growth = None
    full = [y for y in years if y["year"] < date.today().year]
    if len(full) >= 2 and full[0]["cents"]:
        n = len(full) - 1
        growth = round(((full[-1]["cents"] / full[0]["cents"]) ** (1 / n) - 1) * 100, 1)
    return {
        "totals": b.totals(), "payers": pos, "received": received[:300],
        "income_months": b.income_months(24), "income_years": years, "future_months": b.future_months(),
        "calendar": b.calendar(), "avg_growth_pct": growth,
    }


@router.get("/growth")
def growth(account: str = "", category: str = "", db: Session = Depends(require_login)):
    b = cv.Book(db, account, category)
    return {"history": b.history(), "holdings": b.positions(), "totals": b.totals()}


@router.get("/transactions")
def transactions(account: str = "", db: Session = Depends(require_login)):
    b = cv.Book(db, account)
    names = {a.id: a.name for a in b.accounts}
    return {"transactions": [{
        "id": t.id, "date": t.date.isoformat(), "account": names.get(t.account_id, ""), "name": t.name, "type": t.type, "subtype": t.subtype,
        "ticker": b.secs[t.security_id].ticker if t.security_id in b.secs else "", "quantity": t.quantity, "price": t.price,
        "cents": -t.amount_cents, "fees_cents": t.fees_cents,
    } for t in reversed(b.txns)]}


# ---------- connecting ----------


class LinkBody(BaseModel):
    item_id: str = ""


@router.post("/link-token")
async def link_token(body: LinkBody, db: Session = Depends(require_login)):
    client_id, secret = plaid.keys(db)
    if not (client_id and secret):
        raise HTTPException(409, "Add your Plaid keys in Savannah's Settings first (Connections).")
    access = None
    if body.item_id:
        link = db.get(cv.InvLink, body.item_id)
        access = link.access_token if link else None
    elif plaid.items_used(db) >= plaid.item_limit(db):
        raise HTTPException(409, f"You've used all {plaid.item_limit(db)} free Plaid connections. Adding another needs a paid Plaid plan.")
    try:
        return {"link_token": await cv.link_token(db, access)}
    except plaid.PlaidError as e:
        raise HTTPException(502, str(e))


class ExchangeBody(BaseModel):
    public_token: str = ""
    institution: str = ""
    reconnected_item: str = ""


@router.post("/exchange")
async def exchange(body: ExchangeBody, db: Session = Depends(require_login)):
    if body.reconnected_item:
        link = db.get(cv.InvLink, body.reconnected_item)
        if link:
            link.error = ""
            db.add(link)
            db.commit()
    else:
        try:
            await cv.connect(body.public_token, body.institution)
        except plaid.PlaidError as e:
            raise HTTPException(502, str(e))
    cv.state["syncing"] = True
    _background(cv.sync_all())
    return {"ok": True}


@router.post("/sync")
async def sync_now(db: Session = Depends(require_login)):
    cv.state["syncing"] = True
    _background(cv.sync_all())
    return {"ok": True}


@router.delete("/links/{item_id}")
async def remove_link(item_id: str, db: Session = Depends(require_login)):
    link = db.get(cv.InvLink, item_id)
    if not link:
        raise HTTPException(404, "That connection is already gone.")
    client_id, secret = plaid.keys(db)
    try:
        await plaid.call(client_id, secret, "/item/remove", {"access_token": link.access_token})
    except plaid.PlaidError:
        pass  # forget it here even if Plaid already did
    accts = {a.id for a in db.exec(select(cv.InvAccount).where(cv.InvAccount.item_id == item_id)).all()}
    for model in (cv.InvHolding, cv.InvTxn, cv.InvSnapshot):
        for row in db.exec(select(model).where(model.account_id.in_(accts))).all():
            db.delete(row)
    for a in db.exec(select(cv.InvAccount).where(cv.InvAccount.item_id == item_id)).all():
        db.delete(a)
    db.delete(link)
    db.commit()
    return {"ok": True}


class AccountChange(BaseModel):
    hidden: bool


@router.patch("/accounts/{account_id}")
def change_account(account_id: str, body: AccountChange, db: Session = Depends(require_login)):
    a = db.get(cv.InvAccount, account_id)
    if not a:
        raise HTTPException(404, "No such account.")
    a.hidden = body.hidden
    db.add(a)
    db.commit()
    return {"ok": True}


# ---------- settings, goal ----------


class SettingsBody(BaseModel):
    tax_pct: float | None = None
    goal_kind: str | None = None
    goal_value_cents: int | None = None
    goal_income_cents: int | None = None
    monthly_topup_cents: int | None = None
    div_growth_pct: float | None = None
    price_growth_pct: float | None = None
    reinvest: bool | None = None


@router.post("/settings")
def save_settings(body: SettingsBody, db: Session = Depends(require_login)):
    return cv.save_settings(db, body.model_dump())


# ---------- your own assets ----------


class AssetBody(BaseModel):
    name: str
    kind: str = "other"
    value_cents: int = 0
    invested_cents: int = 0
    annual_income_cents: int = 0


@router.get("/assets")
def assets(db: Session = Depends(require_login)):
    return {"assets": [a.model_dump(mode="json") for a in db.exec(select(cv.InvAsset)).all()]}


@router.post("/assets")
def add_asset(body: AssetBody, db: Session = Depends(require_login)):
    if not body.name.strip():
        raise HTTPException(400, "Give it a name.")
    a = cv.InvAsset(**body.model_dump())
    db.add(a)
    db.commit()
    cv.take_snapshot(db)
    return {"ok": True}


@router.put("/assets/{asset_id}")
def change_asset(asset_id: int, body: AssetBody, db: Session = Depends(require_login)):
    a = db.get(cv.InvAsset, asset_id)
    if not a:
        raise HTTPException(404, "No such asset.")
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    a.updated_at = cv.utcnow()
    db.add(a)
    db.commit()
    cv.take_snapshot(db)
    return {"ok": True}


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: int, db: Session = Depends(require_login)):
    a = db.get(cv.InvAsset, asset_id)
    if a:
        db.delete(a)
        db.commit()
        cv.take_snapshot(db)
    return {"ok": True}


# ---------- categories, targets, rebalancing ----------


@router.get("/targets")
def targets(account: str = "", amount_cents: int = 0, db: Session = Depends(require_login)):
    b = cv.Book(db, account)
    pos = b.positions()  # cash and your own assets too: Snowball puts them in categories like everything else
    total = sum(p["value_cents"] for p in pos)
    rows = [{**{k: p[k] for k in ("id", "ticker", "name", "kind", "is_cash", "value_cents", "cost_cents", "price", "category_id", "target_pct")},
             "now_pct": round(p["value_cents"] / total * 100, 2) if total else 0,
             "target_in_category_pct": b.targets[p["id"]].target_pct if p["id"] in b.targets else 0,
             "category_share_pct": p["category_share_pct"]} for p in pos]
    cats = [g for g in _category_rows(b, pos) if g["id"] is not None]
    return {"categories": cats, "holdings": rows, "total_cents": total, "plan": b.rebalance(amount_cents) if amount_cents > 0 else []}


class CategoryBody(BaseModel):
    name: str
    target_pct: float = 0


@router.post("/categories")
def add_category(body: CategoryBody, db: Session = Depends(require_login)):
    if not body.name.strip():
        raise HTTPException(400, "Give the category a name.")
    last = max((c.sort for c in db.exec(select(cv.InvCategory)).all()), default=-1)
    db.add(cv.InvCategory(name=body.name.strip(), target_pct=body.target_pct, sort=last + 1))
    db.commit()
    return {"ok": True}


@router.put("/categories/{cat_id}")
def change_category(cat_id: int, body: CategoryBody, db: Session = Depends(require_login)):
    c = db.get(cv.InvCategory, cat_id)
    if not c:
        raise HTTPException(404, "No such category.")
    c.name, c.target_pct = body.name.strip() or c.name, body.target_pct
    db.add(c)
    db.commit()
    return {"ok": True}


@router.delete("/categories/{cat_id}")
def delete_category(cat_id: int, db: Session = Depends(require_login)):
    c = db.get(cv.InvCategory, cat_id)
    if c:
        for t in db.exec(select(cv.InvTarget).where(cv.InvTarget.category_id == cat_id)).all():
            t.category_id = None
            db.add(t)
        db.delete(c)
        db.commit()
    return {"ok": True}


@router.post("/categories/by-kind")
def categories_by_kind(db: Session = Depends(require_login)):
    """Start from what you own: one category per asset kind, targets = today's split."""
    b = cv.Book(db)
    pos = [p for p in b.positions() if not p["is_cash"] and not p["id"].startswith("asset:")]
    total = sum(p["value_cents"] for p in pos)
    if not total:
        raise HTTPException(409, "Connect an account first: there's nothing to sort yet.")
    for t in db.exec(select(cv.InvTarget)).all():
        db.delete(t)
    for c in db.exec(select(cv.InvCategory)).all():
        db.delete(c)
    db.commit()
    kinds: dict[str, list[dict]] = {}
    for p in pos:
        kinds.setdefault(p["kind"], []).append(p)
    for i, (kind, ps) in enumerate(sorted(kinds.items(), key=lambda kv: -sum(p["value_cents"] for p in kv[1]))):
        val = sum(p["value_cents"] for p in ps)
        c = cv.InvCategory(name=kind, target_pct=round(val / total * 100, 1), sort=i)
        db.add(c)
        db.commit()
        db.refresh(c)
        for p in ps:
            db.add(cv.InvTarget(security_id=p["id"], category_id=c.id, target_pct=round(p["value_cents"] / val * 100, 1) if val else 0))
    db.commit()
    return {"ok": True}


class TargetBody(BaseModel):
    category_id: int | None = None
    target_pct: float = 0


@router.put("/targets/{security_id}")
def set_target(security_id: str, body: TargetBody, db: Session = Depends(require_login)):
    t = db.get(cv.InvTarget, security_id) or cv.InvTarget(security_id=security_id)
    t.category_id, t.target_pct = body.category_id, body.target_pct
    db.add(t)
    db.commit()
    return {"ok": True}


# ---------- find the dip ----------

DIP_WINDOWS = (10, 50, 100, 200)
_dip_fill_at = -1e9


@router.get("/dip")
async def find_the_dip(account: str = "", db: Session = Depends(require_login)):
    """Each holding's price now against its simple moving average over the last 10/50/100/200 trading days,
    from the daily closes Conviction already keeps. Cash, bonds and your own assets are left out."""
    b = cv.Book(db, account)
    pos = [p for p in b.positions() if not p["is_cash"] and not p["id"].startswith("asset:") and p["kind"] != "Bonds"]
    today = date.today()
    left_out = _dip_excluded(db)
    rows, missing = [], False
    for p in pos:
        hist = db.exec(select(cv.InvPrice).where(cv.InvPrice.security_id == p["id"], cv.InvPrice.day <= today)
                       .order_by(cv.InvPrice.day.desc()).limit(max(DIP_WINDOWS))).all()
        closes = [r.price for r in hist if r.price > 0]
        now = p["price"] or (closes[0] if closes else 0)
        if hist and hist[0].day < today and now:
            closes = [now] + closes[: max(DIP_WINDOWS) - 1]  # today counts, at the current price
        vs = {}
        for n in DIP_WINDOWS:
            if len(closes) >= n and now:
                sma = sum(closes[:n]) / n
                vs[str(n)] = round((now / sma - 1) * 100, 2)
            else:
                vs[str(n)] = None
        if len(closes) < max(DIP_WINDOWS):
            missing = True
        rows.append({"id": p["id"], "ticker": p["ticker"], "name": p["name"], "kind": p["kind"], "price": now,
                     "category": p["category"], "weight_pct": p["weight_pct"], "target_pct": p["target_pct"] or 0, "vs_sma": vs,
                     "excluded": p["id"] in left_out})
    global _dip_fill_at
    if missing and time.monotonic() - _dip_fill_at > 6 * 3600:  # fetch missing history at most every few hours
        _dip_fill_at = time.monotonic()
        _background(_fill_prices())
    return {"holdings": rows, "windows": list(DIP_WINDOWS)}


DIP_EXCLUDED = "conviction_dip_excluded"


def _dip_excluded(db: Session) -> set[str]:
    try:
        return set(json.loads(get_setting(db, DIP_EXCLUDED) or "[]"))
    except ValueError:
        return set()


class DipExcluded(BaseModel):
    ids: list[str]
    excluded: bool


@router.put("/dip/excluded")
def set_dip_excluded(body: DipExcluded, db: Session = Depends(require_login)):
    """Leave securities out of Find the dip, or bring them back. Kept for every account view."""
    left_out = _dip_excluded(db)
    left_out = left_out | set(body.ids) if body.excluded else left_out - set(body.ids)
    set_setting(db, DIP_EXCLUDED, json.dumps(sorted(left_out)))
    return {"ids": sorted(left_out)}


async def _fill_prices() -> None:
    with Session(engine) as db:
        await conviction_prices.backfill_all(db)

"""Conviction: your investments (Schwab, Coinbase) through Plaid "Investments".

Its own Plaid connections, kept apart from the books: nothing here touches the ledger.
Plaid gives holdings (what you own today, with cost basis) and up to 24 months of
investment transactions (buys, sells, dividends). Everything else (dividend forecast,
returns, rebalancing) is worked out here from those two, with no paid market data.
"""

import asyncio
import json
import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlmodel import Field, Session, SQLModel, select

from . import plaid
from .db import engine, get_setting, set_setting, utcnow

log = logging.getLogger("savannah.conviction")

SYNC_EVERY_HOURS = 6
HISTORY_DAYS = 730
state = {"syncing": False, "last_sync_at": None, "last_error": ""}
_lock = asyncio.Lock()

FRIENDLY = {
    "INVALID_PRODUCT": "Investments isn't turned on for your Plaid account. Turn it on at dashboard.plaid.com (Products), then try again.",
    "PRODUCTS_NOT_SUPPORTED": "This institution doesn't share investments through Plaid.",
    "NO_INVESTMENT_ACCOUNTS": "No investment accounts were found at this institution.",
    "PRODUCT_NOT_READY": "The institution is still preparing your investments. Conviction will try again shortly.",
}


# ---------- tables ----------


class InvLink(SQLModel, table=True):
    """One Plaid sign-in (Schwab, Coinbase…)."""

    item_id: str = Field(primary_key=True)
    access_token: str
    institution: str = ""
    error: str = ""
    added_at: datetime = Field(default_factory=utcnow)
    last_sync_at: datetime | None = None


class InvAccount(SQLModel, table=True):
    id: str = Field(primary_key=True)  # Plaid account_id
    item_id: str = Field(index=True)
    name: str = ""
    mask: str = ""
    type: str = ""
    subtype: str = ""
    balance_cents: int | None = None
    cash_cents: int | None = None
    hidden: bool = False
    institution: str = ""  # for accounts with no Plaid sign-in behind them (imported from Snowball)


class InvSecurity(SQLModel, table=True):
    id: str = Field(primary_key=True)  # Plaid security_id
    ticker: str = ""
    name: str = ""
    type: str = ""  # equity, etf, mutual fund, cryptocurrency, cash, fixed income, derivative, other
    is_cash: bool = False
    price: float | None = None
    price_as_of: str = ""
    currency: str = "USD"


class InvHolding(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account_id: str = Field(index=True)
    security_id: str = Field(index=True)
    quantity: float = 0
    price: float = 0
    value_cents: int = 0
    cost_basis_cents: int | None = None


class InvTxn(SQLModel, table=True):
    id: str = Field(primary_key=True)  # Plaid investment_transaction_id
    account_id: str = Field(index=True)
    security_id: str = Field(default="", index=True)
    date: date
    name: str = ""
    type: str = ""  # buy, sell, cash, fee, transfer, cancel
    subtype: str = ""  # dividend, qualified dividend, interest, deposit, withdrawal…
    quantity: float = 0
    price: float = 0
    amount_cents: int = 0  # Plaid sign: positive = cash out of the account
    fees_cents: int = 0


class InvPrice(SQLModel, table=True):
    """Price of each security on each day Conviction synced: day change and price history going forward."""

    id: int | None = Field(default=None, primary_key=True)
    security_id: str = Field(index=True)
    day: date = Field(index=True)
    price: float = 0


class InvSnapshot(SQLModel, table=True):
    """Value of each account at the end of each day Conviction synced."""

    id: int | None = Field(default=None, primary_key=True)
    account_id: str = Field(index=True)  # "manual" for your own assets
    day: date = Field(index=True)
    value_cents: int = 0
    invested_cents: int = 0


class InvCategory(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    target_pct: float = 0  # share of the whole portfolio
    sort: int = 0


class InvTarget(SQLModel, table=True):
    """Which category a security is in, and its share inside that category."""

    security_id: str = Field(primary_key=True)
    category_id: int | None = None
    target_pct: float = 0


class InvNote(SQLModel, table=True):
    """Your own notes on a holding: why you bought it, what would make you sell."""

    id: int | None = Field(default=None, primary_key=True)
    security_id: str = Field(index=True)
    text: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class InvAsset(SQLModel, table=True):
    """Something Plaid can't see: a rental, a CD, a private stake."""

    id: int | None = Field(default=None, primary_key=True)
    name: str
    kind: str = "other"
    value_cents: int = 0
    invested_cents: int = 0
    annual_income_cents: int = 0
    updated_at: datetime = Field(default_factory=utcnow)


# ---------- Plaid ----------


async def link_token(db: Session, access_token: str | None = None) -> str:
    client_id, secret = plaid.keys(db)
    body = {"user": {"client_user_id": "savannah-owner"}, "client_name": "Conviction", "country_codes": ["US"], "language": "en"}
    if access_token:
        body["access_token"] = access_token
    else:
        body["products"] = ["investments"]
    try:
        data = await plaid.call(client_id, secret, "/link/token/create", body)
    except plaid.PlaidError as e:
        raise plaid.PlaidError(FRIENDLY.get(e.code, str(e)), e.code)
    return data["link_token"]


async def connect(public_token: str, institution: str) -> None:
    with Session(engine) as db:
        client_id, secret = plaid.keys(db)
        data = await plaid.call(client_id, secret, "/item/public_token/exchange", {"public_token": public_token})
        item_id, access = data["item_id"], data["access_token"]
        if not db.get(InvLink, item_id):
            set_setting(db, "plaid_items_used", str(plaid.items_used(db) + 1))
        link = db.get(InvLink, item_id) or InvLink(item_id=item_id, access_token=access)
        link.access_token, link.institution, link.error = access, institution, ""
        db.add(link)
        db.commit()


def _cents(v) -> int | None:
    return round(float(v) * 100) if isinstance(v, (int, float)) else None


def _usd_cash(db: Session) -> "InvSecurity":
    """The US dollar as a holding: the one Plaid already sends for brokerage cash, or Conviction's own."""
    for s in db.exec(select(InvSecurity).where(InvSecurity.is_cash == True)).all():  # noqa: E712
        if s.ticker == "CUR:USD":
            return s
    s = db.get(InvSecurity, "cash:USD") or InvSecurity(id="cash:USD", ticker="CUR:USD", name="U S Dollar", type="cash", is_cash=True, price=1.0)
    db.add(s)
    db.flush()
    return s


async def _sync_link(db: Session, link: InvLink, client_id: str, secret: str) -> None:
    data = await plaid.call(client_id, secret, "/investments/holdings/get", {"access_token": link.access_token})
    today = date.today()
    for a in data.get("accounts", []):
        row = db.get(InvAccount, a["account_id"]) or InvAccount(id=a["account_id"], item_id=link.item_id)
        row.name = a.get("name") or a.get("official_name") or ""
        row.mask, row.type, row.subtype = a.get("mask") or "", a.get("type") or "", a.get("subtype") or ""
        bal = a.get("balances") or {}
        row.balance_cents = _cents(bal.get("current"))
        row.cash_cents = _cents(bal.get("available"))
        db.add(row)
    for s in data.get("securities", []):
        row = db.get(InvSecurity, s["security_id"]) or InvSecurity(id=s["security_id"])
        row.ticker = s.get("ticker_symbol") or ""
        row.name = s.get("name") or row.ticker
        row.type = s.get("type") or "other"
        row.is_cash = bool(s.get("is_cash_equivalent")) or row.type == "cash"
        if s.get("close_price") is not None:
            row.price = float(s["close_price"])
            row.price_as_of = s.get("close_price_as_of") or ""
        row.currency = s.get("iso_currency_code") or "USD"
        db.add(row)
    accounts = {a["account_id"] for a in data.get("accounts", [])}
    for old in db.exec(select(InvHolding).where(InvHolding.account_id.in_(accounts))).all():
        db.delete(old)
    prices: dict[str, float] = {}
    for h in data.get("holdings", []):
        price = float(h.get("institution_price") or 0)
        db.add(InvHolding(
            account_id=h["account_id"], security_id=h["security_id"], quantity=float(h.get("quantity") or 0), price=price,
            value_cents=round(float(h.get("institution_value") or 0) * 100), cost_basis_cents=_cents(h.get("cost_basis")),
        ))
        prices[h["security_id"]] = price
    # Cash-only accounts at an investment institution (Wealthfront's cash account, a brokerage sweep account)
    # report a balance but no holdings: count the balance as cash, so it's part of what you have.
    with_holdings = {h["account_id"] for h in data.get("holdings", [])}
    for a in data.get("accounts", []):
        bal = (a.get("balances") or {}).get("current")
        if a.get("type") == "depository" and a["account_id"] not in with_holdings and isinstance(bal, (int, float)) and bal:
            cents = round(bal * 100)
            db.add(InvHolding(account_id=a["account_id"], security_id=_usd_cash(db).id, quantity=bal, price=1.0,
                              value_cents=cents, cost_basis_cents=cents))
    for sid, price in prices.items():
        row = db.exec(select(InvPrice).where(InvPrice.security_id == sid, InvPrice.day == today)).first() or InvPrice(security_id=sid, day=today)
        row.price = price
        db.add(row)
    db.commit()

    # Transactions: the last two years, in pages of 500.
    start = (today - timedelta(days=HISTORY_DAYS)).isoformat()
    offset, total = 0, 1
    while offset < total:
        page = await plaid.call(client_id, secret, "/investments/transactions/get", {
            "access_token": link.access_token, "start_date": start, "end_date": today.isoformat(), "options": {"count": 500, "offset": offset},
        })
        total = page.get("total_investment_transactions", 0)
        txns = page.get("investment_transactions", [])
        for s in page.get("securities", []):
            if not db.get(InvSecurity, s["security_id"]):
                db.add(InvSecurity(id=s["security_id"], ticker=s.get("ticker_symbol") or "", name=s.get("name") or "", type=s.get("type") or "other",
                                   is_cash=bool(s.get("is_cash_equivalent"))))
        for t in txns:
            row = db.get(InvTxn, t["investment_transaction_id"]) or InvTxn(id=t["investment_transaction_id"], account_id=t["account_id"], date=date.fromisoformat(t["date"]))
            row.account_id, row.security_id = t["account_id"], t.get("security_id") or ""
            row.date = date.fromisoformat(t["date"])
            row.name = t.get("name") or ""
            row.type, row.subtype = t.get("type") or "", t.get("subtype") or ""
            row.quantity, row.price = float(t.get("quantity") or 0), float(t.get("price") or 0)
            row.amount_cents, row.fees_cents = round(float(t.get("amount") or 0) * 100), round(float(t.get("fees") or 0) * 100)
            db.add(row)
        db.commit()
        if not txns:
            break
        offset += len(txns)

    link.last_sync_at, link.error = utcnow(), ""
    db.add(link)
    db.commit()


def take_snapshot(db: Session) -> None:
    """Record today's value per account (and your own assets) for the value-over-time chart."""
    today = date.today()
    by_acct: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for h in db.exec(select(InvHolding)).all():
        by_acct[h.account_id][0] += h.value_cents
        by_acct[h.account_id][1] += h.cost_basis_cents or h.value_cents
    for a in db.exec(select(InvAsset)).all():
        by_acct["manual"][0] += a.value_cents
        by_acct["manual"][1] += a.invested_cents
    for acct, (value, invested) in by_acct.items():
        row = db.exec(select(InvSnapshot).where(InvSnapshot.account_id == acct, InvSnapshot.day == today)).first() or InvSnapshot(account_id=acct, day=today)
        row.value_cents, row.invested_cents = value, invested
        db.add(row)
    db.commit()


async def sync_all() -> None:
    if _lock.locked():
        return
    async with _lock:
        state["syncing"] = True
        try:
            with Session(engine) as db:
                client_id, secret = plaid.keys(db)
                errors = []
                if client_id and secret:
                    for link in db.exec(select(InvLink)).all():
                        try:
                            await _sync_link(db, link, client_id, secret)
                        except plaid.PlaidError as e:
                            link.error = FRIENDLY.get(e.code, str(e))
                            db.add(link)
                            db.commit()
                            errors.append(link.error)
                try:  # coins imported from Snowball: today's price (until Coinbase connects through Plaid)
                    from . import conviction_snowball

                    await conviction_snowball.crypto_prices(db)
                except Exception:
                    log.exception("crypto prices")
                try:  # stocks at Yahoo's live quote, not Plaid's snapshot from earlier in the day
                    from . import conviction_prices

                    await conviction_prices.live_quotes(db)
                except Exception:
                    log.exception("live quotes")
                take_snapshot(db)
                try:  # 10 years of daily closes for every symbol (only the missing days are fetched)
                    from . import conviction_prices

                    await conviction_prices.backfill_all(db)
                except Exception:
                    log.exception("price history")
                state["last_error"] = errors[0] if errors else ""
        except Exception as e:
            log.exception("investments sync failed")
            state["last_error"] = f"Investment sync failed ({type(e).__name__}). Conviction will try again."
        finally:
            state["syncing"] = False
            state["last_sync_at"] = datetime.now(timezone.utc).isoformat()


async def watcher() -> None:
    await asyncio.sleep(40)
    while True:
        try:
            await sync_all()
        except Exception:
            log.exception("investments watcher")
        await asyncio.sleep(SYNC_EVERY_HOURS * 3600)


def _market_hours(now: datetime | None = None) -> bool:
    """Weekdays from a little before the New York open to a little after the close (holidays aren't known)."""
    from zoneinfo import ZoneInfo

    ny = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    return ny.weekday() < 5 and (9, 25) <= (ny.hour, ny.minute) <= (16, 15)


async def refresh_quotes() -> None:
    """Live prices for stocks and coins, between the Plaid syncs. Skipped while a sync is rewriting holdings."""
    if _lock.locked():
        return
    async with _lock:
        with Session(engine) as db:
            from . import conviction_prices, conviction_snowball

            try:
                await conviction_snowball.crypto_prices(db)
            except Exception:
                log.exception("crypto prices")
            await conviction_prices.live_quotes(db)
            take_snapshot(db)


async def quotes_watcher() -> None:
    """Every 5 minutes while the market is open, every hour otherwise (coins trade all the time)."""
    await asyncio.sleep(90)
    while True:
        try:
            await refresh_quotes()
        except Exception:
            log.exception("quotes watcher")
        await asyncio.sleep(300 if _market_hours() else 3600)


# ---------- the numbers ----------

DIVIDEND_SUBTYPES = {"dividend", "qualified dividend", "non-qualified dividend", "long-term capital gain", "short-term capital gain", "return of capital"}
INTEREST_SUBTYPES = {"interest", "interest receivable"}
KIND_LABEL = {"equity": "Stocks", "etf": "ETFs", "mutual fund": "Funds", "cryptocurrency": "Crypto", "cash": "Cash",
              "fixed income": "Bonds", "derivative": "Options", "other": "Other", "loan": "Other"}


def settings(db: Session) -> dict:
    raw = get_setting(db, "conviction_settings")
    base = {"tax_pct": 0.0, "goal_kind": "value", "goal_value_cents": 0, "goal_income_cents": 0, "monthly_topup_cents": 0, "div_growth_pct": 5.0, "price_growth_pct": 5.0, "reinvest": True,
            "cash_reserve_cents": 0, "debts": []}  # reserve: spending money that must stay in cash; debts: what Plaid doesn't show
    try:
        base.update(json.loads(raw) if raw else {})
    except ValueError:
        pass
    return base


def save_settings(db: Session, values: dict) -> dict:
    s = settings(db)
    s.update({k: v for k, v in values.items() if k in s and v is not None})
    set_setting(db, "conviction_settings", json.dumps(s))
    return s


def is_income(t: InvTxn) -> bool:
    return t.subtype in DIVIDEND_SUBTYPES or t.subtype in INTEREST_SUBTYPES or (t.type == "cash" and "dividend" in t.subtype)


def _xirr(flows: list[tuple[date, float]]) -> float | None:
    """Money-weighted yearly return. Negative = money in, positive = money out (incl. today's value)."""
    if len(flows) < 2 or not any(v < 0 for _, v in flows) or not any(v > 0 for _, v in flows):
        return None
    d0 = min(d for d, _ in flows)
    yrs = [((d - d0).days / 365.0, v) for d, v in flows]
    if max(t for t, _ in yrs) < 0.08:  # under a month: a yearly number would mislead
        return None

    def npv(r: float) -> float:
        return sum(v / (1 + r) ** t for t, v in yrs)

    lo, hi = -0.99, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return round((lo + hi) / 2 * 100, 2)


def cost_walk(txns: list["InvTxn"], mine: set[str]):
    """One security's buys, sells and transfers in date order, average cost method. Yields each row with the
    shares and cost held per account after it, what a sale in one of `mine` realized, and the cost that sale took out.

    A buy adds its cost, a sale or transfer out takes away its share of the cost. A transfer between your own
    accounts (Merrill to Schwab, Coinbase to the cold wallet) carries the cost across, so moving shares doesn't
    change what you paid for them."""
    rows = sorted((t for t in txns if t.type in ("buy", "sell", "transfer") and t.quantity),
                  key=lambda t: (t.date, t.type == "transfer" and t.quantity > 0))  # same day: transfers out before transfers in
    # transfers out park their cost here until a transfer in within a few days picks it up
    pool: list[list] = []  # [date, shares, cost_cents]
    held: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])  # account -> [shares, cost_cents]
    for t in rows:
        realized, sold_cost = None, 0.0
        q, c = held[t.account_id]
        # Below zero (a sale or move recorded before the buys behind it): incoming shares first fill
        # that hole and bring no cost; only the rest adds to what you paid.
        kept = min(t.quantity, max(0.0, q + t.quantity)) / t.quantity if t.quantity > 0 else 0
        if t.type == "buy" or (t.type == "sell" and t.quantity > 0):
            cost = max(0, t.amount_cents) + (t.fees_cents or 0) if t.type == "buy" else 0
            held[t.account_id] = [q + t.quantity, c + cost * kept]
        elif t.quantity < 0:  # sale or transfer out: average cost method
            out = min(-t.quantity, q) if q > 0 else 0
            share = c * out / q if q > 0 else 0
            held[t.account_id] = [q + t.quantity, c - share]
            if t.type == "sell" and t.account_id in mine:
                realized = round(-t.amount_cents - (t.fees_cents or 0) - share)
                sold_cost = share
            if t.type == "transfer" and out > 0:
                pool.append([t.date, out, share])
        else:  # transfer in: take the cost that left another of your accounts
            need, cost = t.quantity, 0.0
            for p in pool:
                if need <= 1e-9:
                    break
                if p[1] <= 1e-9 or abs((t.date - p[0]).days) > 7:
                    continue
                take = min(need, p[1])
                cost += p[2] * take / p[1]
                p[2] -= p[2] * take / p[1]
                p[1] -= take
                need -= take
            if need > 1e-9:  # nothing to match: the price on the row (what it cost where it came from), else the running average
                tq = sum(v[0] for v in held.values() if v[0] > 0)
                tc = sum(v[1] for v in held.values() if v[0] > 0)
                cost += t.price * 100 * need if t.price else (tc / tq * need if tq else 0)
            held[t.account_id] = [q + t.quantity, c + cost * kept]
        yield t, held, realized, sold_cost


class Book:
    """Everything the screens need, worked out once per request for the chosen account(s)."""

    def __init__(self, db: Session, account: str = "", category: str = ""):
        self.db = db
        # categories: Snowball's own grouping, with a target for each category and for each holding inside it
        self.cats = {c.id: c for c in db.exec(select(InvCategory).order_by(InvCategory.sort, InvCategory.id)).all()}
        self.targets = {t.security_id: t for t in db.exec(select(InvTarget)).all()}
        self.settings = settings(db)
        accts = [a for a in db.exec(select(InvAccount)).all() if not a.hidden]
        if account and account != "manual":
            accts = [a for a in accts if a.id == account]
        self.accounts = accts
        ids = {a.id for a in accts}
        self.include_manual = account in ("", "manual")
        self.secs = {s.id: s for s in db.exec(select(InvSecurity)).all()}
        self.holdings = [] if account == "manual" else [h for h in db.exec(select(InvHolding)).all() if h.account_id in ids]
        self.txns = [] if account == "manual" else sorted((t for t in db.exec(select(InvTxn)).all() if t.account_id in ids), key=lambda t: t.date)
        self.assets = db.exec(select(InvAsset)).all() if self.include_manual else []
        self.today = date.today()
        self.category = category
        if category:  # only what's in one category ("none": what's in no category)
            keep = lambda sid: str(self.category_of(sid) or "none") == category  # noqa: E731
            self.holdings = [h for h in self.holdings if keep(h.security_id)]
            self.txns = [t for t in self.txns if t.security_id and keep(t.security_id)]
            self.assets = [a for a in self.assets if keep(f"asset:{a.id}")]

    def category_of(self, security_id: str) -> int | None:
        t = self.targets.get(security_id)
        return t.category_id if t and t.category_id in self.cats else None

    def target_of(self, security_id: str) -> float | None:
        """Target share of the whole portfolio: the category's target times the holding's share inside it."""
        t = self.targets.get(security_id)
        if not t:
            return None
        c = self.cats.get(t.category_id) if t.category_id else None
        return round(c.target_pct * t.target_pct / 100, 2) if c else (t.target_pct or None)

    def _categorize(self, out: list[dict]) -> None:
        in_cat: dict[int, int] = defaultdict(int)
        for p in out:
            p["category_id"] = self.category_of(p["id"])
            if p["category_id"]:
                in_cat[p["category_id"]] += p["value_cents"]
        for p in out:
            cid = p["category_id"]
            t = self.targets.get(p["id"])
            p["category"] = self.cats[cid].name if cid else ""
            p["target_pct"] = self.target_of(p["id"])
            p["target_in_category_pct"] = t.target_pct if cid and t else None
            p["category_share_pct"] = round(p["value_cents"] / in_cat[cid] * 100, 2) if cid and in_cat[cid] else None

    # --- positions: one row per security across the chosen accounts
    def positions(self) -> list[dict]:
        pos: dict[str, dict] = {}
        for h in self.holdings:
            s = self.secs.get(h.security_id)
            p = pos.setdefault(h.security_id, {"id": h.security_id, "ticker": (s.ticker if s else "") or "", "name": s.name if s else "",
                                                "kind": KIND_LABEL.get(s.type if s else "other", "Other"), "is_cash": bool(s and s.is_cash),
                                                "quantity": 0.0, "value_cents": 0, "cost_cents": 0, "has_cost": True, "accounts": set()})
            p["quantity"] += h.quantity
            p["value_cents"] += h.value_cents
            if h.cost_basis_cents is None:
                p["has_cost"] = False
            p["cost_cents"] += h.cost_basis_cents if h.cost_basis_cents is not None else h.value_cents
            p["accounts"].add(h.account_id)
        names = {a.id: a.name for a in self.accounts}
        total = sum(p["value_cents"] for p in pos.values()) + sum(a.value_cents for a in self.assets)
        income = self.income_by_security()
        fwd = self.forward_income()
        day = self.day_change()
        sales = self.sales()
        out = []
        for p in pos.values():
            q = p["quantity"]
            gain = p["value_cents"] - p["cost_cents"]
            sold = sales.get(p["id"], {})
            realized = sold.get("realized_cents", 0)
            # everything you paid for this holding, the shares you still have and the ones you sold
            put_in = p["cost_cents"] + sold.get("sold_cost_cents", 0)
            profit = (gain if p["has_cost"] else 0) + realized + income.get(p["id"], 0)
            annual = fwd.get(p["id"], {}).get("annual_cents", 0)
            d = day.get(p["id"])
            out.append({
                **p, "accounts": sorted(names.get(a, a) for a in p["accounts"]),
                "price": round(p["value_cents"] / 100 / q, 4) if q else 0,
                "avg_cost": round(p["cost_cents"] / 100 / q, 4) if q and p["has_cost"] else None,
                "weight_pct": round(p["value_cents"] / total * 100, 2) if total else 0,
                "gain_cents": gain if p["has_cost"] else None,
                "gain_pct": round(gain / p["cost_cents"] * 100, 2) if p["has_cost"] and p["cost_cents"] else None,
                "dividends_cents": income.get(p["id"], 0),
                "realized_cents": realized, "put_in_cents": put_in,
                "profit_cents": profit, "profit_pct": round(profit / put_in * 100, 2) if p["has_cost"] and put_in else None,
                "annual_income_cents": annual,
                "yield_pct": round(annual / p["value_cents"] * 100, 2) if p["value_cents"] and annual else 0,
                "yield_on_cost_pct": round(annual / p["cost_cents"] * 100, 2) if p["cost_cents"] and annual else 0,
                "frequency": fwd.get(p["id"], {}).get("frequency", ""),
                "day_change_pct": d["pct"] if d else None, "day_change_cents": round(p["value_cents"] * d["pct"] / (100 + d["pct"])) if d else None,
            })
        for a in self.assets:
            out.append({"id": f"asset:{a.id}", "ticker": "", "name": a.name, "kind": "Own assets", "is_cash": False, "quantity": 1,
                        "value_cents": a.value_cents, "cost_cents": a.invested_cents, "has_cost": True, "accounts": ["Your own"],
                        "price": a.value_cents / 100, "avg_cost": a.invested_cents / 100,
                        "weight_pct": round(a.value_cents / total * 100, 2) if total else 0,
                        "gain_cents": a.value_cents - a.invested_cents,
                        "gain_pct": round((a.value_cents - a.invested_cents) / a.invested_cents * 100, 2) if a.invested_cents else None,
                        "dividends_cents": 0, "realized_cents": 0, "put_in_cents": a.invested_cents,
                        "profit_cents": a.value_cents - a.invested_cents,
                        "profit_pct": round((a.value_cents - a.invested_cents) / a.invested_cents * 100, 2) if a.invested_cents else None,
                        "annual_income_cents": a.annual_income_cents,
                        "yield_pct": round(a.annual_income_cents / a.value_cents * 100, 2) if a.value_cents else 0,
                        "yield_on_cost_pct": round(a.annual_income_cents / a.invested_cents * 100, 2) if a.invested_cents else 0,
                        "frequency": "", "day_change_pct": None, "day_change_cents": None})
        self._categorize(out)
        return sorted(out, key=lambda p: -p["value_cents"])

    # --- sales: what selling made, and what the sold shares had cost
    def sales(self) -> dict[str, dict]:
        """Per security, over the chosen accounts: gains realized by selling, and the cost of the shares sold.
        Securities sold out entirely are here too."""
        if hasattr(self, "_sales"):
            return self._sales
        mine = {a.id for a in self.accounts}
        by_sec: dict[str, list[InvTxn]] = defaultdict(list)
        if self.holdings or self.txns:
            for t in self.db.exec(select(InvTxn).where(InvTxn.type.in_(("buy", "sell", "transfer")))).all():
                by_sec[t.security_id].append(t)
        out: dict[str, dict] = {}
        for sid, rows in by_sec.items():
            realized, sold = 0, 0.0
            for _t, _held, r, c in cost_walk(rows, mine):
                if r is not None:
                    realized += r
                    sold += c
            if realized or sold:
                out[sid] = {"realized_cents": realized, "sold_cost_cents": round(sold)}
        self._sales = out
        return out

    # --- income received
    def incomes(self) -> list[InvTxn]:
        return [t for t in self.txns if is_income(t) and t.amount_cents < 0]

    def income_by_security(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for t in self.incomes():
            out[t.security_id] += -t.amount_cents
        return out

    def eligible_shares(self, security_id: str, t: InvTxn) -> float:
        """Shares that earned a payment: the count the broker printed on it ("... HOLDING 15.0227"), else
        what you held three weeks before it was paid (shares bought after the ex-dividend date don't earn it)."""
        m = re.search(r"HOLDING\s+([\d.]+)", t.name or "")
        if m:
            try:
                return float(m[1])
            except ValueError:
                pass
        q = self.qty_on(security_id, t.date - timedelta(days=21))
        return q if q > 0 else self.qty_on(security_id, t.date)

    def qty_on(self, security_id: str, d: date) -> float:
        """Shares held at the end of day d: today's count, minus later buys, plus later sells."""
        now = sum(h.quantity for h in self.holdings if h.security_id == security_id)
        later = sum(t.quantity for t in self.txns if t.security_id == security_id and t.date > d and t.type in ("buy", "sell", "transfer"))
        return now - later

    def forward_income(self) -> dict[str, dict]:
        """Next 12 months per security: last year's payments per share × shares held now."""
        year_ago = self.today - timedelta(days=365)
        by_sec: dict[str, list[InvTxn]] = defaultdict(list)
        for t in self.incomes():
            if t.date > year_ago and t.security_id:
                by_sec[t.security_id].append(t)
        out = {}
        for sid, pays in by_sec.items():
            now = sum(h.quantity for h in self.holdings if h.security_id == sid)
            if now <= 0:
                continue
            per_share = []
            for t in pays:
                q = self.eligible_shares(sid, t)
                if q > 0:
                    per_share.append((t, -t.amount_cents / q))
            if not per_share:
                continue
            n = len(per_share)
            # how often it pays, from the gaps between payments (a holding bought this year has only a few)
            days = sorted(t.date for t, _ in per_share)
            gaps = sorted((b - a).days for a, b in zip(days, days[1:]) if (b - a).days > 7)
            gap = gaps[0] if gaps else None  # the shortest: a missing payment only makes gaps longer
            if gap is None:
                freq = "Yearly"
            else:
                freq = "Monthly" if gap <= 45 else "Quarterly" if gap <= 135 else "Twice a year" if gap <= 250 else "Yearly"
            # a year of payments at the average rate: a payment missing from the history (one that fell
            # during a transfer between brokers) doesn't shrink the estimate
            per_year = {"Monthly": 12, "Quarterly": 4, "Twice a year": 2, "Yearly": 1}[freq]
            out[sid] = {"annual_cents": round(sum(ps for _, ps in per_share) / n * per_year * now), "frequency": freq,
                        "payments": [(t.date, round(ps * now)) for t, ps in per_share]}
        return out

    def calendar(self) -> list[dict]:
        """Estimated payments for the next 12 months: each payment of the last year, a year on."""
        tax = 1 - self.settings["tax_pct"] / 100
        out = []
        months = {"Monthly": 1, "Quarterly": 3, "Twice a year": 6, "Yearly": 12}
        horizon = self.today + timedelta(days=365)
        for sid, f in self.forward_income().items():
            s = self.secs.get(sid)
            step = months[f["frequency"]]
            each = f["annual_cents"] * step / 12
            last = max(d for d, _ in f["payments"])
            k = 1
            while True:  # every `step` months after the last payment, for the next year
                m = last.month - 1 + step * k
                nd = date(last.year + m // 12, m % 12 + 1, min(last.day, 28))
                k += 1
                if nd <= self.today:
                    continue
                if nd > horizon:
                    break
                out.append({"date": nd.isoformat(), "security_id": sid, "ticker": s.ticker if s else "", "name": s.name if s else "",
                            "cents": round(each * tax), "status": "Estimated"})
        for a in self.assets:
            if a.annual_income_cents:
                for m in range(1, 13):
                    nd = (self.today.replace(day=1) + timedelta(days=32 * m)).replace(day=1)
                    out.append({"date": nd.isoformat(), "security_id": f"asset:{a.id}", "ticker": "", "name": a.name,
                                "cents": round(a.annual_income_cents / 12 * tax), "status": "Estimated"})
        return sorted(out, key=lambda x: x["date"])

    def trades(self, security_id: str) -> dict:
        """Every buy, sell and transfer of one security, with the average cost after each one (see cost_walk)."""
        mine = {a.id for a in self.accounts}
        names = {a.id: a.name for a in self.db.exec(select(InvAccount)).all()}
        rows = [t for t in self.db.exec(select(InvTxn).where(InvTxn.security_id == security_id)).all()]
        events, avg = [], []
        realized: dict[str, int] = {}
        realized_by_acct: dict[str, int] = defaultdict(int)
        sold_by_acct: dict[str, float] = defaultdict(float)
        for t, held, r, sold in cost_walk(rows, mine):
            if r is not None:
                realized[t.id] = r
                realized_by_acct[t.account_id] += r
                sold_by_acct[t.account_id] += sold
            if t.account_id not in mine:
                continue
            qs = sum(held[a][0] for a in mine if a in held)
            qs = 0.0 if abs(qs) < 1e-7 else qs
            # average over the accounts that hold shares: one below zero has no cost to spread
            pq = sum(held[a][0] for a in mine if a in held and held[a][0] > 1e-9)
            cs = sum(held[a][1] for a in mine if a in held and held[a][0] > 1e-9)
            point = {"date": t.date.isoformat(), "shares": round(qs, 8), "cost_cents": round(cs) if pq else 0,
                     "avg_cost": round(cs / 100 / pq, 4) if pq and qs > 0 else None}
            if avg and avg[-1]["date"] == point["date"]:
                avg[-1] = point
            else:
                avg.append(point)
            kind = t.type if t.type != "sell" or t.quantity < 0 else "buy"
            events.append({"id": t.id, "date": t.date.isoformat(), "kind": kind, "account": names.get(t.account_id, ""),
                           "quantity": t.quantity, "price": t.price, "cents": t.amount_cents, "fees_cents": t.fees_cents,
                           "shares_after": point["shares"], "avg_cost_after": point["avg_cost"], "realized_cents": realized.get(t.id), "note": t.name})
        daily = {r.day.isoformat(): r.price for r in self.db.exec(select(InvPrice).where(InvPrice.security_id == security_id)).all() if r.price}
        # a daily price history once there is one; until then, the prices of your own trades
        prices = daily if len(daily) >= 20 else {**{e["date"]: e["price"] for e in events if e["kind"] in ("buy", "sell") and e["price"]}, **daily}
        s = self.secs.get(security_id)
        if s and s.price:
            prices.setdefault(self.today.isoformat(), s.price)
        tax_pct = self.settings["tax_pct"]
        mine_income = [t for t in self.incomes() if t.security_id == security_id]
        income = [{"id": t.id, "date": t.date.isoformat(), "cents": -t.amount_cents, "account": names.get(t.account_id, ""),
                   "kind": t.subtype, "note": t.name} for t in mine_income]
        fwd = self.forward_income().get(security_id, {})
        held_now = sum(h.quantity for h in self.holdings if h.security_id == security_id)
        acct_value: dict[str, int] = defaultdict(int)
        for h in self.holdings:
            acct_value[h.account_id] += h.value_cents
        accounts = []
        for h in self.holdings:
            if h.security_id == security_id and h.quantity:
                got = sum(-t.amount_cents for t in mine_income if t.account_id == h.account_id)
                nxt = round(fwd.get("annual_cents", 0) * h.quantity / held_now) if held_now else 0
                cost = h.cost_basis_cents
                gain = h.value_cents - cost if cost is not None else None
                profit = (gain or 0) + got + realized_by_acct.get(h.account_id, 0)
                put_in = (cost or 0) + sold_by_acct.get(h.account_id, 0)
                accounts.append({"account": names.get(h.account_id, ""), "quantity": h.quantity, "value_cents": h.value_cents,
                                 "cost_cents": cost, "avg_cost": round(cost / 100 / h.quantity, 4) if cost is not None else None,
                                 "share_pct": round(h.value_cents / acct_value[h.account_id] * 100, 2) if acct_value[h.account_id] else None,
                                 "next_12m_cents": nxt, "yield_on_cost_pct": round(nxt / cost * 100, 2) if cost and nxt else None,
                                 "received_cents": got, "tax_pct": tax_pct,
                                 "gain_cents": gain, "gain_pct": round(gain / cost * 100, 2) if cost and gain is not None else None,
                                 "profit_cents": profit, "profit_pct": round(profit / put_in * 100, 2) if cost is not None and put_in else None})
        upcoming = [c for c in self.calendar() if c["security_id"] == security_id]
        dividends = {"annual_cents": fwd.get("annual_cents", 0), "frequency": fwd.get("frequency", ""),
                     "per_share": round(fwd["annual_cents"] / 100 / held_now, 4) if fwd and held_now else None,
                     "next": upcoming[0] if upcoming else None}
        notes = [{"id": n.id, "text": n.text, "created_at": n.created_at.replace(tzinfo=None).isoformat() + "Z"}
                 for n in self.db.exec(select(InvNote).where(InvNote.security_id == security_id).order_by(InvNote.created_at.desc())).all()]
        return {"events": events, "avg": avg, "prices": [{"date": d, "price": p} for d, p in sorted(prices.items())], "income": income,
                "realized_cents": sum(realized.values()), "accounts": sorted(accounts, key=lambda a: -a["value_cents"]), "daily": len(daily) >= 20,
                "dividends": dividends, "notes": notes}

    def day_change(self) -> dict[str, dict]:
        """Change since the previous day Conviction saw a price."""
        ids = {h.security_id for h in self.holdings}
        rows = self.db.exec(select(InvPrice).where(InvPrice.security_id.in_(ids)).order_by(InvPrice.day.desc())).all() if ids else []
        seen: dict[str, list[InvPrice]] = defaultdict(list)
        for r in rows:
            if len(seen[r.security_id]) < 2:
                seen[r.security_id].append(r)
        out = {}
        for sid, (last, *rest) in ((k, v) for k, v in seen.items()):
            if rest and rest[0].price:
                out[sid] = {"pct": round((last.price - rest[0].price) / rest[0].price * 100, 2), "since": rest[0].day.isoformat()}
        return out

    # --- totals for the dashboard
    def totals(self) -> dict:
        pos = self.positions()
        value = sum(p["value_cents"] for p in pos)
        invested = sum(p["cost_cents"] for p in pos)
        cash = sum(p["value_cents"] for p in pos if p["is_cash"])
        income = self.incomes()
        dividends = sum(-t.amount_cents for t in income)
        fees = sum(t.fees_cents for t in self.txns) + sum(t.amount_cents for t in self.txns if t.type == "fee" and t.amount_cents > 0)
        # trade fees are already inside what the shares cost and what sales realized; only standalone fees come off the profit
        other_fees = sum(t.amount_cents for t in self.txns if t.type == "fee" and t.amount_cents > 0)
        sales = self.sales().values()
        realized = sum(x["realized_cents"] for x in sales)
        put_in = invested + sum(x["sold_cost_cents"] for x in sales)
        unrealized = value - invested
        profit = unrealized + realized + dividends - other_fees
        annual = sum(p["annual_income_cents"] for p in pos)
        tax = 1 - self.settings["tax_pct"] / 100
        since = self.txns[0].date.isoformat() if self.txns else None
        return {
            "value_cents": value, "invested_cents": invested, "cash_cents": cash,
            "unrealized_cents": unrealized, "unrealized_pct": round(unrealized / invested * 100, 2) if invested else None,
            "dividends_cents": dividends, "fees_cents": fees,
            "realized_cents": realized, "put_in_cents": put_in,
            "profit_cents": profit,
            # against what is invested today: summing every holding's purchases would count money twice when a sale's
            # proceeds buy something else (each holding's own profit_pct does use everything paid for it)
            "profit_pct": round(profit / invested * 100, 2) if invested else None,
            "irr_pct": self.irr(value), "since": since,
            "annual_income_cents": round(annual * tax),
            "monthly_income_cents": round(annual * tax / 12),
            "yield_pct": round(annual * tax / (value - cash) * 100, 2) if value - cash > 0 and annual else 0,
            "day_change_cents": sum(p["day_change_cents"] or 0 for p in pos),
        }

    def irr(self, value_cents: int) -> float | None:
        """Buys are money in, sells and income are money out, today's value is money out.
        Holdings bought before Plaid's history count as bought on the first day of that history."""
        if not self.txns or not value_cents:
            return None
        start = self.txns[0].date
        flows: list[tuple[date, float]] = []
        explained: dict[str, int] = defaultdict(int)
        for t in self.txns:
            if t.type == "buy":
                flows.append((t.date, -t.amount_cents / 100))
                explained[t.security_id] += t.amount_cents
            elif t.type == "sell":
                flows.append((t.date, -t.amount_cents / 100))
                explained[t.security_id] += t.amount_cents
            elif is_income(t):
                flows.append((t.date, -t.amount_cents / 100))
        opening = 0
        cost: dict[str, int] = defaultdict(int)
        for h in self.holdings:
            cost[h.security_id] += h.cost_basis_cents if h.cost_basis_cents is not None else 0
        for sid, c in cost.items():
            s = self.secs.get(sid)
            if s and s.is_cash:
                continue
            opening += max(0, c - max(0, explained.get(sid, 0)))
        if opening:
            flows.append((start, -opening / 100))
        cash_value = sum(h.value_cents for h in self.holdings if (s := self.secs.get(h.security_id)) and s.is_cash)
        flows.append((self.today, (value_cents - cash_value - sum(a.value_cents for a in self.assets)) / 100))
        return _xirr(flows)

    def income_months(self, months: int = 24) -> list[dict]:
        first = (self.today.replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1)
        out: dict[str, int] = {}
        d = first
        while d <= self.today:
            out[d.strftime("%Y-%m")] = 0
            d = (d + timedelta(days=32)).replace(day=1)
        for t in self.incomes():
            k = t.date.strftime("%Y-%m")
            if k in out:
                out[k] += -t.amount_cents
        return [{"month": k, "cents": v} for k, v in out.items()]

    def income_months_all(self) -> list[dict]:
        inc = self.incomes()
        if not inc:
            return []
        first = min(t.date for t in inc)
        return self.income_months((self.today.year - first.year) * 12 + self.today.month - first.month + 1)

    def income_years(self) -> list[dict]:
        out: dict[int, int] = defaultdict(int)
        for t in self.incomes():
            out[t.date.year] += -t.amount_cents
        return [{"year": y, "cents": out[y]} for y in sorted(out)]

    def future_months(self) -> list[dict]:
        """This month through the month of the last estimated payment (12 or 13 columns), so the bars add up to the year."""
        cal = self.calendar()
        out: dict[str, int] = {}
        d = self.today.replace(day=1)
        last = max([c["date"][:7] for c in cal] + [(self.today.replace(day=1) + timedelta(days=31 * 11)).strftime("%Y-%m")])
        while d.strftime("%Y-%m") <= last:
            out[d.strftime("%Y-%m")] = 0
            d = (d + timedelta(days=32)).replace(day=1)
        for c in cal:
            out[c["date"][:7]] = out.get(c["date"][:7], 0) + c["cents"]
        return [{"month": k, "cents": v} for k, v in out.items()]

    def history(self) -> list[dict]:
        if self.category:
            return []  # snapshots are kept per account, not per category
        ids = {a.id for a in self.accounts} | ({"manual"} if self.include_manual else set())
        by_day: dict[date, list[int]] = defaultdict(lambda: [0, 0])
        for s in self.db.exec(select(InvSnapshot)).all():
            if s.account_id in ids:
                by_day[s.day][0] += s.value_cents
                by_day[s.day][1] += s.invested_cents
        return [{"day": d.isoformat(), "value_cents": v, "invested_cents": i} for d, (v, i) in sorted(by_day.items())]

    def composition(self) -> dict:
        pos = self.positions()
        by_kind: dict[str, int] = defaultdict(int)
        by_acct: dict[str, int] = defaultdict(int)
        for p in pos:
            by_kind[p["kind"]] += p["value_cents"]
            for a in p["accounts"]:
                by_acct[a] += round(p["value_cents"] / len(p["accounts"]))
        by_cat: dict[str, int] = defaultdict(int)
        for p in pos:
            by_cat[p["category"] or "No category"] += p["value_cents"]
        rows = lambda d: sorted(({"label": k, "cents": v} for k, v in d.items() if v), key=lambda r: -r["cents"])  # noqa: E731
        return {"holdings": [{"label": p["ticker"] or p["name"], "cents": p["value_cents"]} for p in pos if p["value_cents"]],
                "kinds": rows(by_kind), "accounts": rows(by_acct), "categories": rows(by_cat)}

    def goal(self) -> dict:
        """When the portfolio (or its yearly income) reaches your goal, if you keep topping up.
        Same growth every year: a plan, not a prediction."""
        s = self.settings
        t = self.totals()
        kind = s.get("goal_kind") or "value"
        goal = int((s["goal_income_cents"] if kind == "income" else s["goal_value_cents"]) or 0)
        years = self.projection(t, 1.0)
        safe = self.projection(t, 0.5)  # the same plan with half the growth
        reach = next((y["year"] for y in years if goal and (y["income_cents"] if kind == "income" else y["value_cents"]) >= goal), None)
        current = t["annual_income_cents"] if kind == "income" else t["value_cents"]
        n = max(6, (reach - self.today.year + 2) if reach else 11)
        for y, sy in zip(years, safe):
            y["safe_income_cents"], y["safe_value_cents"] = sy["income_cents"], sy["value_cents"]
        return {"kind": kind, "goal_cents": goal, "current_cents": current, "reach_year": reach, "years": years[:n],
                "ten_years_cents": years[10]["value_cents"], "progress_pct": round(current / goal * 100, 1) if goal else None}

    def projection(self, t: dict, growth: float) -> list[dict]:
        """Value and yearly income for the next 30 years with your settings; growth scales the growth rates."""
        s = self.settings
        value, income = float(t["value_cents"]), float(t["annual_income_cents"])
        yld = income / value if value > 0 else 0.0
        pg, dg = s["price_growth_pct"] * growth / 100, s["div_growth_pct"] * growth / 100
        out = []
        for y in range(0, 31):
            out.append({"year": self.today.year + y, "income_cents": round(income), "value_cents": round(value)})
            value = value * (1 + pg) + s["monthly_topup_cents"] * 12 + (income if s["reinvest"] else 0)
            yld *= (1 + dg) / (1 + pg)
            income = value * yld
        return out

    def rebalance(self, amount_cents: int) -> list[dict]:
        """Split new money across what's furthest below its target. Targets are shares of the whole portfolio,
        cash included (as in Snowball), and the new money counts as cash until it's spent."""
        allpos = self.positions()
        pos = [p for p in allpos if not p["is_cash"] and not p["id"].startswith("asset:")]
        before = sum(p["value_cents"] for p in allpos)
        total = before + amount_cents
        rows = []
        for p in pos:
            share = (p["target_pct"] or 0) / 100
            if p["id"] not in self.targets:
                continue
            rows.append({"id": p["id"], "ticker": p["ticker"], "name": p["name"], "value_cents": p["value_cents"], "price": p["price"],
                         "category": p["category"], "target_pct": round(share * 100, 2),
                         "now_pct": round(p["value_cents"] / before * 100, 2) if before else 0,
                         "target_cents": round(share * total)})
        gaps = {r["id"]: max(0, r["target_cents"] - r["value_cents"]) for r in rows}
        need = sum(gaps.values())
        for r in rows:
            buy = round(gaps[r["id"]] / need * amount_cents) if need else 0
            r["buy_cents"] = min(buy, gaps[r["id"]]) if need > amount_cents else buy
            r["shares"] = round(r["buy_cents"] / 100 / r["price"], 4) if r["price"] else None
            r["after_pct"] = round((r["value_cents"] + r["buy_cents"]) / total * 100, 2) if total else 0
        return sorted(rows, key=lambda r: -r["buy_cents"])

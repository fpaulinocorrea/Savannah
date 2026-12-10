"""Conviction: yearly fundamentals, kept so the history grows past what Yahoo serves.

Yahoo's free data only returns the last 4 fiscal years. Every fetch is saved here, one row per
ticker and fiscal year, so after a few years Conviction has 5, 10 and more years of revenue,
net income, free cash flow, dividends paid and share count, plus the share price on the day the
year ended. Newer fetches overwrite a year's numbers (companies restate), but never with blanks.

Held and watchlist tickers are refreshed once a week; Buffet's rule check refreshes a ticker
first if its numbers are more than a week old.
"""

import asyncio
import math
import logging
from datetime import date, datetime, timedelta, timezone

from sqlmodel import Field, Session, SQLModel, func, select

from .db import engine, utcnow

log = logging.getLogger("savannah.conviction.fundamentals")

STALE_AFTER = timedelta(days=7)
FIELDS = {  # column -> (statement, Yahoo row names, first one found wins)
    "revenue": ("income", ["Total Revenue", "Operating Revenue"]),
    "net_income": ("income", ["Net Income Common Stockholders", "Net Income"]),
    "operating_cf": ("cashflow", ["Operating Cash Flow"]),
    "capex": ("cashflow", ["Capital Expenditure"]),
    "fcf": ("cashflow", ["Free Cash Flow"]),
    "dividends_paid": ("cashflow", ["Cash Dividends Paid", "Common Stock Dividend Paid"]),
}


class InvFundamentalYear(SQLModel, table=True):
    """One fiscal year of one company, as Yahoo last reported it."""

    ticker: str = Field(primary_key=True)
    fiscal_end: date = Field(primary_key=True)
    revenue: float | None = None
    net_income: float | None = None
    operating_cf: float | None = None
    capex: float | None = None
    fcf: float | None = None
    dividends_paid: float | None = None  # negative, as in the cash flow statement
    shares: float | None = None  # shares outstanding on fiscal_end
    price: float | None = None  # closing price on (or just before) fiscal_end
    first_seen: datetime = Field(default_factory=utcnow)
    fetched_at: datetime = Field(default_factory=utcnow)


def _yf_years(ticker: str) -> list[dict]:
    """Every fiscal year Yahoo has for a ticker right now (usually 4)."""
    import pandas as pd
    import yfinance as yf

    t = yf.Ticker(ticker.replace(".", "-"))
    sheets = {"income": t.income_stmt, "cashflow": t.cashflow}
    years: dict[date, dict] = {}
    for col, (sheet, names) in FIELDS.items():
        df = sheets[sheet]
        if df is None or df.empty:
            continue
        name = next((n for n in names if n in df.index), None)
        if not name:
            continue
        for c, v in df.loc[name].items():
            if v == v:  # skip NaN
                years.setdefault(c.date(), {})[col] = float(v)
    if not years:
        return []
    first = min(years) - timedelta(days=10)
    hist = t.history(start=first.isoformat(), auto_adjust=False)
    close = hist["Close"].dropna() if hist is not None and not hist.empty else pd.Series(dtype=float)
    if not close.empty:
        close.index = close.index.tz_localize(None)
    try:
        shares = t.get_shares_full(start=(first - timedelta(days=400)).isoformat())
        shares.index = shares.index.tz_localize(None)
    except Exception:
        shares = None
    # Yahoo's closes are split-adjusted but its share counts are not: undo later splits so price x shares is that day's market cap
    splits = t.splits
    splits = splits[splits > 0] if splits is not None else pd.Series(dtype=float)
    if getattr(splits.index, "tz", None) is not None:
        splits.index = splits.index.tz_localize(None)
    for day, row in years.items():
        ts = pd.Timestamp(day)
        before = close[close.index <= ts] if not close.empty else close
        later = float(splits[splits.index > ts].prod()) if not splits.empty else 1.0
        row["price"] = float(before.iloc[-1]) * later if not before.empty else None
        if shares is not None and not shares.empty:
            s = shares[shares.index <= ts]
            if not s.empty:
                # Yahoo's share history mixes bases: some dates already count later splits. Before a split the true
                # count is near today's / later, so take whichever reading is closer to that (buybacks move it by %, splits by x).
                raw, expect = float(s.iloc[-1]), float(shares.iloc[-1]) / later
                row["shares"] = min((raw, raw / later), key=lambda v: abs(math.log(v / expect))) if raw > 0 and expect > 0 else raw
            else:  # no reading that early: today's count on that day's basis (ignores buybacks since)
                row["shares"] = float(shares.iloc[-1]) / later
    return [{"fiscal_end": d, **r} for d, r in sorted(years.items())]


def store(db: Session, ticker: str, years: list[dict]) -> int:
    now = utcnow()
    for y in years:
        row = db.get(InvFundamentalYear, (ticker, y["fiscal_end"])) or InvFundamentalYear(ticker=ticker, fiscal_end=y["fiscal_end"])
        for k, v in y.items():
            if k != "fiscal_end" and v is not None:
                setattr(row, k, v)
        row.fetched_at = now
        db.add(row)
    db.commit()
    return len(years)


def last_fetched(db: Session, ticker: str) -> datetime | None:
    return db.exec(select(func.max(InvFundamentalYear.fetched_at)).where(InvFundamentalYear.ticker == ticker)).one()


def is_stale(db: Session, ticker: str) -> bool:
    last = last_fetched(db, ticker)
    if last and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return not last or datetime.now(timezone.utc) - last > STALE_AFTER


async def refresh(db: Session, ticker: str, force: bool = False) -> str:
    """Fetch and save a ticker's years if they're more than a week old. Returns an error, or ''."""
    ticker = ticker.upper()
    if not force and not is_stale(db, ticker):
        return ""
    try:
        years = await asyncio.wait_for(asyncio.to_thread(_yf_years, ticker), 60)
    except Exception as e:  # yfinance raises many kinds of errors
        log.warning("fundamentals for %s: %s", ticker, e)
        return str(e)
    store(db, ticker, years)
    return ""


def history(db: Session, ticker: str) -> list[InvFundamentalYear]:
    return list(db.exec(select(InvFundamentalYear).where(InvFundamentalYear.ticker == ticker.upper())
                        .order_by(InvFundamentalYear.fiscal_end)).all())


async def refresh_all() -> None:
    from . import conviction_news as news

    with Session(engine) as db:
        tickers = [r.ticker for r in news.active(db) if not news._is_coin(db, r.ticker)]
        for t in tickers:
            if is_stale(db, t):
                await refresh(db, t, force=True)
                await asyncio.sleep(2)  # be gentle with Yahoo


async def watcher() -> None:
    await asyncio.sleep(150)
    while True:
        try:
            await refresh_all()
        except Exception:
            log.exception("fundamentals refresh")
        await asyncio.sleep(6 * 3600)

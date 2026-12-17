"""Conviction: search any stock, ETF, fund or coin and open its profile, held or not.

Free public data only (Yahoo Finance through yfinance: no account, no key). Search results, profiles and
price histories are kept in memory for a while so browsing doesn't hammer Yahoo. Watching a ticker uses the
same watchlist as News, so a watched stock also gets news and weekly fundamentals.
"""

import asyncio
import logging
import math
import re
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from . import conviction_fundamentals as fundamentals
from . import conviction_news as news
from .auth import require_login
from .conviction import InvHolding, InvSecurity

log = logging.getLogger("savannah.conviction.stock")
router = APIRouter(prefix="/api/conviction")

KINDS = {"EQUITY": "Stock", "ETF": "ETF", "MUTUALFUND": "Fund", "CRYPTOCURRENCY": "Crypto", "INDEX": "Index"}
_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: float):
    hit = _cache.get(key)
    return hit[1] if hit and time.time() - hit[0] < ttl else None


def _keep(key: str, value):
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (time.time(), value)
    return value


def _clean(ticker: str) -> str:
    t = re.sub(r"[^A-Z0-9.\-=^]", "", ticker.upper())[:15]
    if not t:
        raise HTTPException(400, "Type a ticker, like KO.")
    return t


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _held(db: Session) -> dict[str, str]:
    """Ticker -> security id for everything you hold now."""
    q = select(InvSecurity).join(InvHolding, InvHolding.security_id == InvSecurity.id).where(InvHolding.quantity > 0)
    out = {}
    for s in db.exec(q).all():
        t = (s.ticker or "").strip().upper()
        if t and not s.is_cash and not t.startswith("CUR:"):
            out[t] = s.id
    return out


def _watched(db: Session) -> set[str]:
    return {r.ticker for r in db.exec(select(news.InvNewsTicker).where(news.InvNewsTicker.watch == True)).all()}  # noqa: E712


# ---------- search ----------


def _yf_search(q: str) -> list[dict]:
    import yfinance as yf

    out = []
    for r in yf.Search(q, max_results=10, news_count=0, lists_count=0).quotes:
        kind = KINDS.get(r.get("quoteType", ""))
        if not kind or kind == "Index" or not r.get("symbol"):
            continue
        out.append({"ticker": r["symbol"], "name": r.get("longname") or r.get("shortname") or r["symbol"],
                    "kind": kind, "exchange": r.get("exchDisp") or ""})
    return out


@router.get("/search")
async def search(q: str = "", db: Session = Depends(require_login)):
    q = q.strip()[:60]
    if not q:
        return {"results": []}
    key = "s:" + q.lower()
    results = _cached(key, 3600)
    if results is None:
        try:
            results = await asyncio.wait_for(asyncio.to_thread(_yf_search, q), 15)
            if results:  # Yahoo sometimes answers empty for a moment; don't remember that
                _keep(key, results)
        except Exception as e:
            log.warning("search %r: %s", q, e)
            raise HTTPException(502, "Yahoo Finance didn't answer the search. Try again in a moment.")
    held, watched = _held(db), _watched(db)
    return {"results": [{**r, "held_id": held.get(r["ticker"].upper()), "watch": r["ticker"].upper() in watched} for r in results]}


# ---------- profile ----------

INFO_FIELDS = {
    "name": ("longName", "shortName"), "kind": ("quoteType",), "exchange": ("fullExchangeName", "exchange"), "currency": ("currency",),
    "price": ("regularMarketPrice", "currentPrice", "navPrice"), "previous_close": ("regularMarketPreviousClose", "previousClose"),
    "change_pct": ("regularMarketChangePercent",), "market_cap": ("marketCap", "totalAssets"),
    "pe": ("trailingPE",), "forward_pe": ("forwardPE",), "eps": ("trailingEps",), "peg": ("trailingPegRatio", "pegRatio"),
    "price_to_book": ("priceToBook",), "beta": ("beta", "beta3Year"),
    "dividend_yield": ("dividendYield", "yield"), "dividend_rate": ("dividendRate", "trailingAnnualDividendRate"),
    "payout_ratio": ("payoutRatio",), "five_year_avg_yield": ("fiveYearAvgDividendYield",),
    "ex_dividend": ("exDividendDate",), "dividend_date": ("dividendDate",),
    "high_52w": ("fiftyTwoWeekHigh",), "low_52w": ("fiftyTwoWeekLow",), "avg_50d": ("fiftyDayAverage",), "avg_200d": ("twoHundredDayAverage",),
    "profit_margin": ("profitMargins",), "operating_margin": ("operatingMargins",), "roe": ("returnOnEquity",),
    "revenue_growth": ("revenueGrowth",), "earnings_growth": ("earningsGrowth",), "debt_to_equity": ("debtToEquity",),
    "free_cash_flow": ("freeCashflow",), "revenue": ("totalRevenue",), "total_cash": ("totalCash",), "total_debt": ("totalDebt",),
    "expense_ratio": ("netExpenseRatio", "annualReportExpenseRatio"),
    "target_mean": ("targetMeanPrice",), "analyst_rating": ("averageAnalystRating",), "next_earnings": ("earningsTimestampStart", "earningsTimestamp"),
    "sector": ("sectorDisp", "sector"), "industry": ("industryDisp", "industry"), "category": ("category",), "fund_family": ("fundFamily",),
    "country": ("country",), "employees": ("fullTimeEmployees",), "website": ("website",), "summary": ("longBusinessSummary", "description"),
}
DATES = {"ex_dividend", "dividend_date", "next_earnings"}
TEXT = {"name", "kind", "exchange", "currency", "analyst_rating", "sector", "industry", "category", "fund_family", "country", "website", "summary"}


def _yf_profile(ticker: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    info = t.info or {}
    if not info or not (info.get("quoteType") or info.get("longName") or info.get("shortName")):
        return {}
    out: dict = {}
    for k, names in INFO_FIELDS.items():
        v = next((info[n] for n in names if info.get(n) not in (None, "", "Infinity")), None)
        if k in TEXT:
            out[k] = str(v) if v is not None else ""
        elif k in DATES:
            n = _num(v)
            out[k] = datetime.fromtimestamp(n, timezone.utc).date().isoformat() if n else None
        else:
            out[k] = _num(v)
    out["kind"] = KINDS.get(out["kind"], out["kind"].title() if out["kind"] else "Other")
    # Yahoo gives dividendYield already in percent; the fund "yield" field is a fraction
    if out["dividend_yield"] is not None and info.get("dividendYield") is None:
        out["dividend_yield"] *= 100
    if out["price"] and out["previous_close"] and out["change_pct"] is None:
        out["change_pct"] = (out["price"] / out["previous_close"] - 1) * 100
    # 10 years of daily closes, and the dividends paid each calendar year
    hist = t.history(period="10y", interval="1d", auto_adjust=False, actions=True)
    prices, divs = [], {}
    if hist is not None and not hist.empty:
        for idx, row in hist.iterrows():
            c = _num(row.get("Close"))
            if c is not None:
                prices.append({"date": idx.date().isoformat(), "price": round(c, 4)})
            d = _num(row.get("Dividends"))
            if d:
                divs[idx.year] = divs.get(idx.year, 0) + d
    out["prices"] = prices
    out["dividends_by_year"] = [{"year": y, "per_share": round(v, 4)} for y, v in sorted(divs.items())]
    if not out["price"] and prices:
        out["price"] = prices[-1]["price"]
    return out


@router.get("/stock/{ticker}")
async def stock(ticker: str, db: Session = Depends(require_login)):
    t = _clean(ticker)
    key = "p:" + t
    p = _cached(key, 900)
    if p is None:
        try:
            p = await asyncio.wait_for(asyncio.to_thread(_yf_profile, t), 40)
        except Exception as e:
            log.warning("profile %s: %s", t, e)
            raise HTTPException(502, f"Yahoo Finance didn't answer for {t}. Try again in a moment.")
        if not p:
            raise HTTPException(404, f"Yahoo Finance doesn't know the ticker {t}.")
        _keep(key, p)
    years = []
    if p["kind"] == "Stock":
        await fundamentals.refresh(db, t)  # once a week at most; failures just leave what's saved
        years = [{"fiscal_end": y.fiscal_end.isoformat(), "revenue": y.revenue, "net_income": y.net_income, "fcf": y.fcf,
                  "dividends_paid": y.dividends_paid, "shares": y.shares} for y in fundamentals.history(db, t)]
    row = db.get(news.InvNewsTicker, t)
    return {"ticker": t, **p, "fundamentals": years, "held_id": _held(db).get(t),
            "watch": bool(row and row.watch), "watch_source": row.watch_source if row else ""}

"""Daily price history for one holding, from free public sources (no account, no key, no subscription).

Crypto: Coinbase Exchange's public daily candles. Stocks, ETFs and funds: Yahoo Finance's public chart data
(not an official API: if it stops answering, the chart falls back to the prices Conviction already has).
Saved into InvPrice, so each day is fetched once."""

import logging
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlmodel import Session, select

from .conviction import InvPrice, InvSecurity, InvTxn

log = logging.getLogger("conviction.prices")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Conviction/1.0"}


def _first_day(db: Session, security_id: str) -> date | None:
    days = [t.date for t in db.exec(select(InvTxn).where(InvTxn.security_id == security_id)).all()]
    return min(days) if days else None


async def _coinbase(client: httpx.AsyncClient, coin: str, start: date, end: date) -> dict[date, float]:
    out: dict[date, float] = {}
    a = start
    while a <= end:
        b = min(end, a + timedelta(days=299))  # 300 candles a request
        r = await client.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles",
                             params={"granularity": 86400, "start": a.isoformat(), "end": (b + timedelta(days=1)).isoformat()})
        r.raise_for_status()
        for ts, _lo, _hi, _open, close, _vol in r.json():
            out[datetime.fromtimestamp(ts, timezone.utc).date()] = float(close)
        a = b + timedelta(days=1)
    return out


async def _yahoo(client: httpx.AsyncClient, ticker: str, start: date, end: date) -> dict[date, float]:
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    p2 = int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()) + 86400
    r = await client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker.replace('.', '-')}",
                         params={"period1": p1, "period2": p2, "interval": "1d"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    offset = res["meta"].get("gmtoffset", 0)
    closes = res["indicators"]["quote"][0].get("close") or []
    return {datetime.fromtimestamp(ts + offset, timezone.utc).date(): float(c) for ts, c in zip(res.get("timestamp") or [], closes) if c}


async def backfill(db: Session, security_id: str) -> None:
    """Fill in daily prices from the first trade (or 5 years back) to yesterday. Quietly does nothing if the source fails."""
    s = db.get(InvSecurity, security_id)
    if not s or s.is_cash or not s.ticker or s.ticker.startswith("CUR:"):
        return
    have = {r.day for r in db.exec(select(InvPrice).where(InvPrice.security_id == security_id)).all()}
    first = _first_day(db, security_id)
    end = date.today() - timedelta(days=1)
    start = min(first, end - timedelta(days=365)) if first else end - timedelta(days=5 * 365)
    start -= timedelta(days=14)
    hist = [d for d in have if d < date.today()]
    if hist and min(hist) <= start + timedelta(days=7) and max(hist) >= end - timedelta(days=4):
        return  # already have it (weekends and holidays leave small gaps)
    try:
        async with httpx.AsyncClient(timeout=20, headers=UA) as client:
            if s.type == "cryptocurrency":
                got = await _coinbase(client, s.ticker, start, end)
            else:
                got = await _yahoo(client, s.ticker, start, end)
    except Exception as e:
        log.warning("price history for %s: %s", s.ticker, e)
        return
    for d, p in got.items():
        if d not in have and d < date.today():
            db.add(InvPrice(security_id=security_id, day=d, price=p))
    db.commit()

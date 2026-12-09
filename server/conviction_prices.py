"""Daily price history for every holding, from free public sources (no account, no key, no subscription).

Stocks, ETFs, funds and crypto: Yahoo Finance through the yfinance library, 10 years back. Crypto falls back to
Coinbase Exchange's public daily candles if Yahoo has nothing. Saved into InvPrice, so each day is fetched once;
if a source stops answering, the chart keeps the prices Conviction already has."""

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlmodel import Session, select

from .conviction import InvPrice, InvSecurity

log = logging.getLogger("conviction.prices")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Conviction/1.0"}
YEARS = 10
_lock = asyncio.Lock()


def _window() -> tuple[date, date]:
    end = date.today() - timedelta(days=1)
    return end - timedelta(days=YEARS * 365 + 3), end


def _symbol(s: InvSecurity) -> str:
    t = s.ticker.strip().upper()
    return f"{t}-USD" if s.type == "cryptocurrency" else t.replace(".", "-")


def _wanted(db: Session, only: str = "") -> list[InvSecurity]:
    q = select(InvSecurity)
    if only:
        q = q.where(InvSecurity.id == only)
    return [s for s in db.exec(q).all() if not s.is_cash and s.ticker and not s.ticker.startswith("CUR:")]


def _have(db: Session, security_id: str) -> set[date]:
    return {r.day for r in db.exec(select(InvPrice).where(InvPrice.security_id == security_id)).all()}


def _complete(have: set[date], start: date, end: date, listed: date | None) -> bool:
    hist = [d for d in have if d < date.today()]
    if not hist:
        return False
    # weekends and holidays leave small gaps; a younger listing starts where it starts
    return min(hist) <= max(start, listed or start) + timedelta(days=7) and max(hist) >= end - timedelta(days=4)


def _yf(symbols: list[str], start: date, end: date) -> dict[str, dict[date, float]]:
    """Daily closes (as traded, not dividend-adjusted, so they line up with your trade prices)."""
    import yfinance as yf

    df = yf.download(symbols, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(), interval="1d",
                     auto_adjust=False, actions=False, progress=False, group_by="ticker", threads=True)
    out: dict[str, dict[date, float]] = {}
    if df is None or df.empty:
        return out
    for sym in symbols:
        try:
            col = df[sym]["Close"]
        except KeyError:
            if len(symbols) > 1 or "Close" not in df.columns:
                continue
            col = df["Close"]
        got = {ts.date(): float(v) for ts, v in col.dropna().items() if v > 0}
        if got:
            out[sym] = got
    return out


async def _coinbase(coin: str, start: date, end: date) -> dict[date, float]:
    out: dict[date, float] = {}
    async with httpx.AsyncClient(timeout=20, headers=UA) as client:
        a = start
        while a <= end:
            b = min(end, a + timedelta(days=299))  # 300 candles a request
            r = await client.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles",
                                 params={"granularity": 86400, "start": a.isoformat(), "end": (b + timedelta(days=1)).isoformat()})
            if r.status_code == 404:
                break
            r.raise_for_status()
            for ts, _lo, _hi, _open, close, _vol in r.json():
                out[datetime.fromtimestamp(ts, timezone.utc).date()] = float(close)
            a = b + timedelta(days=1)
    return out


_listed: dict[str, date] = {}  # first day a source has, for symbols younger than 10 years (this run only)


async def backfill_all(db: Session, only: str = "") -> dict[str, int]:
    """Fill in 10 years of daily closes for every security (or just `only`). Returns days added per ticker."""
    async with _lock:
        start, end = _window()
        todo = [s for s in _wanted(db, only) if not _complete(_have(db, s.id), start, end, _listed.get(s.id))]
        if not todo:
            return {}
        by_sym = {_symbol(s): s for s in todo}
        try:
            got = await asyncio.to_thread(_yf, list(by_sym), start, end)
        except Exception as e:
            log.warning("yfinance history: %s", e)
            got = {}
        for sym, s in by_sym.items():
            if sym not in got and s.type == "cryptocurrency":
                try:
                    if c := await _coinbase(s.ticker.upper(), start, end):
                        got[sym] = c
                except Exception as e:
                    log.warning("coinbase history for %s: %s", s.ticker, e)
        added: dict[str, int] = {}
        for sym, s in by_sym.items():
            series = got.get(sym)
            if not series:
                log.info("no price history for %s", s.ticker)
                continue
            _listed[s.id] = min(series)
            have = _have(db, s.id)
            n = 0
            for d, p in series.items():
                if d not in have and d < date.today():
                    db.add(InvPrice(security_id=s.id, day=d, price=p))
                    n += 1
            added[s.ticker] = n
        db.commit()
        if added:
            log.info("price history added: %s", added)
        return added


async def backfill(db: Session, security_id: str) -> None:
    """One holding, when its page opens. Quietly does nothing if the source fails."""
    try:
        await backfill_all(db, security_id)
    except Exception as e:
        log.warning("price history for %s: %s", security_id, e)


# ---------- live quotes: what a stock is worth right now, not Plaid's snapshot from earlier in the day

RECENT_DAYS = 10  # the last few days are re-read from Yahoo each time, so closes replace earlier snapshots


def _yf_recent(symbols: list[str]) -> dict[str, dict[date, float]]:
    """The last ~2 weeks of daily bars. While the market is open, today's bar is the live price."""
    import yfinance as yf

    df = yf.download(symbols, period=f"{RECENT_DAYS}d", interval="1d", auto_adjust=False, actions=False,
                     progress=False, group_by="ticker", threads=True)
    out: dict[str, dict[date, float]] = {}
    if df is None or df.empty:
        return out
    for sym in symbols:
        try:
            col = df[sym]["Close"]
        except KeyError:
            continue
        got = {ts.date(): float(v) for ts, v in col.dropna().items() if v > 0}
        if got:
            out[sym] = got
    return out


async def live_quotes(db: Session) -> dict[str, float]:
    """Price every stock, ETF and fund with a ticker at Yahoo's latest quote, and value the holdings with it.
    Plaid still decides how many shares you own and what they cost. If Yahoo doesn't answer, nothing changes."""
    from .conviction import InvHolding

    holdings = db.exec(select(InvHolding)).all()
    held = {h.security_id for h in holdings}
    secs = [s for s in _wanted(db) if s.id in held and s.type != "cryptocurrency"]
    if not secs:
        return {}
    by_sym = {_symbol(s): s for s in secs}
    try:
        got = await asyncio.to_thread(_yf_recent, list(by_sym))
    except Exception as e:
        log.warning("live quotes: %s", e)
        return {}
    last: dict[str, float] = {}
    for sym, s in by_sym.items():
        series = got.get(sym)
        if not series:
            continue
        first = min(series)
        days = set(series)
        # Days Yahoo has: its close (or, for today, the live price). Days it doesn't (weekends, holidays):
        # an earlier Plaid snapshot, which would make the day change compare a price with itself.
        for r in db.exec(select(InvPrice).where(InvPrice.security_id == s.id, InvPrice.day >= first)).all():
            if r.day not in days:
                db.delete(r)
        have = {r.day: r for r in db.exec(select(InvPrice).where(InvPrice.security_id == s.id, InvPrice.day >= first)).all()}
        for d, p in series.items():
            row = have.get(d) or InvPrice(security_id=s.id, day=d)
            row.price = p
            db.add(row)
        day = max(series)
        s.price, s.price_as_of = series[day], day.isoformat()
        db.add(s)
        last[s.id] = series[day]
    for h in holdings:
        if h.security_id in last:
            h.price = last[h.security_id]
            h.value_cents = round(h.quantity * h.price * 100)
            db.add(h)
    db.commit()
    return {by_sym_s.ticker: last[by_sym_s.id] for by_sym_s in secs if by_sym_s.id in last}

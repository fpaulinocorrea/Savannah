"""Conviction: news for every holding and watchlist ticker, labeled for a long-term owner.

Where it comes from (all free):
- Finnhub (free key): company news, the last year and every day from now on.
- Massive, formerly Polygon (free key): company news before that, back about 3 years.
- SEC EDGAR: every 8-K (6-K for foreign companies) in the last 3 years, the company's own
  "something material happened" filings. No key.
- Finnhub's crypto feed for coins you hold (recent only; there is no free crypto history).

Each item gets two labels: sentiment (positive, neutral, negative) and importance (not
important, normal, important, imminent threat). The app itself never calls Claude: Buffet
labels news locally with Claude Code (the news-labels skill, scripts/buffet.py), judging
each item against Felipe's principles and portfolio, and writes the labels back here.
Labels you set yourself are never touched again.

The news run happens on weekdays at 9:30 New York time; the local labeling routine runs
right after it. The history is filled in a bit at a time in the background.
"""

import asyncio
import json
import logging
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, col, func, select

from .auth import require_login
from .conviction import InvHolding, InvSecurity
from .db import engine, get_setting, set_setting, utcnow

log = logging.getLogger("savannah.conviction.news")
router = APIRouter(prefix="/api/conviction")

NY = ZoneInfo("America/New_York")
FINNHUB_YEARS = 1
TOTAL_YEARS = 3
SENTIMENTS = ("positive", "neutral", "negative")
IMPORTANCE = ("not_important", "normal", "important", "imminent_threat")
SEC_UA = "Conviction/1.0 (personal portfolio app)"
COINS = {"BTC": r"\bbitcoin|\bbtc\b", "ETH": r"\bether(eum)?\b|\beth\b", "ADA": r"\bcardano\b|\bada\b", "SOL": r"\bsolana\b|\bsol\b"}
ITEM_8K = {
    "1.01": "Material agreement", "1.02": "Material agreement ended", "1.03": "Bankruptcy or receivership", "1.05": "Cybersecurity incident",
    "2.01": "Acquisition or sale of assets completed", "2.02": "Results of operations", "2.03": "New debt", "2.04": "Debt accelerated",
    "2.05": "Exit or restructuring costs", "2.06": "Material impairment", "3.01": "Delisting notice", "3.02": "Unregistered share sale",
    "3.03": "Shareholder rights changed", "4.01": "Auditor changed", "4.02": "Past financial statements no longer reliable",
    "5.01": "Change in control", "5.02": "Director or officer change", "5.03": "Bylaws changed", "5.07": "Shareholder vote results",
    "7.01": "Regulation FD disclosure", "8.01": "Other events", "9.01": "Financial statements and exhibits",
}

state = {"running": False, "last_error": "", "step": ""}
_lock = asyncio.Lock()


# ---------- tables ----------


class InvNews(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)  # provider:its own id
    ticker: str = Field(index=True)
    security_id: str = ""
    norm: str = Field(default="", index=True)  # headline squeezed, to drop the same story from two sources
    published_at: datetime = Field(index=True)
    provider: str = ""  # finnhub, massive, edgar, crypto
    source: str = ""  # the publisher, e.g. Reuters, or "SEC 8-K"
    headline: str = ""
    summary: str = ""
    url: str = ""
    sentiment: str = ""  # empty until labeled
    importance: str = Field(default="", index=True)
    sentiment_by: str = ""  # ai, buffet, you
    importance_by: str = ""
    reason: str = ""  # one line from whoever labeled it
    batch_id: str = Field(default="", index=True)  # waiting in a Batch API job
    batch_ref: str = ""
    added_at: datetime = Field(default_factory=utcnow)


class InvNewsTicker(SQLModel, table=True):
    """A ticker Conviction collects news for, and how far back it has got."""

    ticker: str = Field(primary_key=True)
    watch: bool = False  # on the watchlist (you added it, or Buffet did when you asked about it)
    watch_source: str = ""  # you, buffet
    added_at: datetime = Field(default_factory=utcnow)
    cik: str = ""
    finnhub_oldest: date | None = None  # Finnhub fetched from here to today
    massive_oldest: date | None = None
    massive_done: bool = False
    edgar_done: bool = False
    newest: date | None = None


# ---------- settings ----------


def keys(db: Session) -> dict:
    try:
        return json.loads(get_setting(db, "conviction_news") or "{}")
    except ValueError:
        return {}


def _save_keys(db: Session, v: dict) -> None:
    set_setting(db, "conviction_news", json.dumps(v))
    db.commit()



# ---------- which tickers ----------


def held_tickers(db: Session) -> dict[str, str]:
    """Ticker -> security id for everything you hold that has news (stocks, ETFs, coins)."""
    q = select(InvSecurity).join(InvHolding, InvHolding.security_id == InvSecurity.id).where(InvHolding.quantity > 0)
    out = {}
    for s in db.exec(q).all():
        t = (s.ticker or "").strip().upper()
        if s.is_cash or not t or t.startswith("CUR:") or s.type in ("cash", "mutual fund", "fixed income", "derivative"):
            continue
        out[t] = s.id
    return out


def _is_coin(db: Session, ticker: str) -> bool:
    s = db.exec(select(InvSecurity).where(InvSecurity.ticker == ticker)).first()
    return bool(s and s.type == "cryptocurrency") or (ticker in COINS and not s)


def active(db: Session) -> list[InvNewsTicker]:
    """Every ticker to collect news for right now: what you hold plus the watchlist."""
    held = held_tickers(db)
    rows = {r.ticker: r for r in db.exec(select(InvNewsTicker)).all()}
    for t in held:
        if t not in rows:
            rows[t] = InvNewsTicker(ticker=t)
            db.add(rows[t])
    db.commit()
    return [r for t, r in rows.items() if t in held or r.watch]


def _sec_ids(db: Session) -> dict[str, str]:
    return {(s.ticker or "").upper(): s.id for s in db.exec(select(InvSecurity)).all() if s.ticker}


# ---------- storing ----------

_norm_re = re.compile(r"[^a-z0-9]+")


def _norm(h: str) -> str:
    return _norm_re.sub("", h.lower())[:120]


def _store(db: Session, ticker: str, items: list[dict]) -> int:
    """Add new items, skipping ones already stored (same id, or the same headline for this ticker)."""
    if not items:
        return 0
    have_keys = set(db.exec(select(InvNews.key).where(col(InvNews.key).in_([i["key"] for i in items]))).all())
    # SEC filings have look-alike titles ("8-K: Other events"), so only articles are matched by headline
    for i in items:
        i["norm"] = "" if i["provider"] == "edgar" else _norm(i["headline"])
    norms = [i["norm"] for i in items if i["norm"]]
    have_norms = set(db.exec(select(InvNews.norm).where(InvNews.ticker == ticker, col(InvNews.norm).in_(norms))).all()) if norms else set()
    sid = _sec_ids(db).get(ticker, "")
    n = 0
    for i in items:
        nm = i.pop("norm")
        if not i["headline"] or i["key"] in have_keys or (nm and nm in have_norms):
            continue
        have_keys.add(i["key"])
        have_norms.add(nm)
        db.add(InvNews(ticker=ticker, security_id=sid, norm=nm, **i))
        n += 1
    db.commit()
    return n


# ---------- sources ----------


def _ts(v) -> datetime:
    return datetime.fromtimestamp(int(v), tz=timezone.utc)


async def _finnhub(client: httpx.AsyncClient, key: str, ticker: str, start: date, end: date) -> list[dict]:
    """Company news between two days. Finnhub returns at most ~250 a call, so busy windows are split."""
    await asyncio.sleep(1.1)  # free tier: 60 calls a minute
    r = await client.get("https://finnhub.io/api/v1/company-news", params={"symbol": ticker, "from": start.isoformat(), "to": end.isoformat(), "token": key})
    if r.status_code == 429:
        await asyncio.sleep(30)
        return await _finnhub(client, key, ticker, start, end)
    r.raise_for_status()
    data = r.json() if isinstance(r.json(), list) else []
    if len(data) >= 240 and start < end:
        mid = start + (end - start) // 2
        return await _finnhub(client, key, ticker, start, mid) + await _finnhub(client, key, ticker, mid + timedelta(days=1), end)
    return [{
        "key": f"finnhub:{x['id']}", "published_at": _ts(x["datetime"]), "provider": "finnhub", "source": x.get("source") or "",
        "headline": (x.get("headline") or "").strip(), "summary": (x.get("summary") or "").strip()[:600], "url": x.get("url") or "",
    } for x in data if x.get("datetime")]


async def _finnhub_crypto(client: httpx.AsyncClient, key: str) -> list[dict]:
    r = await client.get("https://finnhub.io/api/v1/news", params={"category": "crypto", "token": key})
    r.raise_for_status()
    return r.json() if isinstance(r.json(), list) else []


async def _massive_page(client: httpx.AsyncClient, key: str, url: str, params: dict | None) -> dict:
    await asyncio.sleep(12.5)  # free tier: 5 calls a minute
    r = await client.get(url, params={**(params or {}), "apiKey": key})
    if r.status_code == 429:
        await asyncio.sleep(60)
        return await _massive_page(client, key, url, params)
    r.raise_for_status()
    return r.json()


def _massive_items(data: dict, ticker: str) -> list[dict]:
    out = []
    for x in data.get("results", []):
        sent = next((i.get("sentiment") for i in x.get("insights") or [] if i.get("ticker") == ticker), "")
        out.append({
            "key": f"massive:{x['id']}", "published_at": datetime.fromisoformat(x["published_utc"].replace("Z", "+00:00")),
            "provider": "massive", "source": (x.get("publisher") or {}).get("name", ""), "headline": (x.get("title") or "").strip(),
            "summary": (x.get("description") or "").strip()[:600], "url": x.get("article_url") or "",
            "reason": f"Massive says {sent}" if sent else "",
        })
    return out


async def _cik(client: httpx.AsyncClient, key: str, ticker: str) -> str:
    data = await _massive_page(client, key, f"https://api.massive.com/v3/reference/tickers/{ticker}", None)
    return (data.get("results") or {}).get("cik") or ""


async def _edgar(client: httpx.AsyncClient, cik: str, since: date) -> list[dict]:
    """8-K and 6-K filings since a day: what the company itself says is material."""
    base = "https://data.sec.gov/submissions/"
    r = await client.get(f"{base}CIK{int(cik):010d}.json", headers={"User-Agent": SEC_UA})
    r.raise_for_status()
    sub = r.json()
    tables = [sub.get("filings", {}).get("recent", {})]
    for f in sub.get("filings", {}).get("files", []):
        if f.get("filingTo", "") >= since.isoformat():
            await asyncio.sleep(0.3)
            rr = await client.get(base + f["name"], headers={"User-Agent": SEC_UA})
            if rr.status_code == 200:
                tables.append(rr.json())
    out = []
    for t in tables:
        for i, form in enumerate(t.get("form", [])):
            if form not in ("8-K", "6-K", "8-K/A") or t["filingDate"][i] < since.isoformat():
                continue
            acc = t["accessionNumber"][i]
            items = [s.strip() for s in (t.get("items", [""] * (i + 1))[i] or "").split(",") if s.strip()]
            what = "; ".join(f"{ITEM_8K.get(it, 'Item ' + it)} ({it})" for it in items if it != "9.01") or ("Report of a foreign issuer" if form == "6-K" else "Current report")
            when = t.get("acceptanceDateTime", [""] * (i + 1))[i] or (t["filingDate"][i] + "T16:00:00Z")
            out.append({
                "key": f"edgar:{acc}", "published_at": datetime.fromisoformat(when.replace("Z", "+00:00")) if "T" in when else datetime.fromisoformat(t["filingDate"][i] + "T16:00:00+00:00"),
                "provider": "edgar", "source": f"SEC {form}", "headline": f"{form}: {what}",
                "summary": f"Filed with the SEC on {t['filingDate'][i]}. Items: {', '.join(items) or 'none listed'}.",
                "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{t['primaryDocument'][i]}",
            })
    return out


# ---------- fetching ----------


async def fetch_recent(db: Session, rows: list[InvNewsTicker], client: httpx.AsyncClient) -> int:
    """Today's run: news since the last run (at least the last 3 days) for every ticker."""
    k = keys(db)
    today = datetime.now(NY).date()
    added = 0
    stock_rows = [r for r in rows if not _is_coin(db, r.ticker)]
    for r in stock_rows:
        state["step"] = f"News for {r.ticker}"
        start = min(r.newest or today, today - timedelta(days=3))
        if k.get("finnhub_key"):
            added += _store(db, r.ticker, await _finnhub(client, k["finnhub_key"], r.ticker, start, today))
        if r.finnhub_oldest is None:
            r.finnhub_oldest = start
        r.newest = today
        if r.cik and r.edgar_done:
            added += _store(db, r.ticker, await _edgar(client, r.cik, start))
        db.add(r)
        db.commit()
    coins = [r for r in rows if _is_coin(db, r.ticker)]
    if coins and k.get("finnhub_key"):
        news = await _finnhub_crypto(client, k["finnhub_key"])
        for r in coins:
            pat = re.compile(COINS.get(r.ticker, re.escape(r.ticker)), re.I)
            items = [{"key": f"crypto:{r.ticker}:{x['id']}", "published_at": _ts(x["datetime"]), "provider": "crypto", "source": x.get("source") or "",
                      "headline": (x.get("headline") or "").strip(), "summary": (x.get("summary") or "").strip()[:600], "url": x.get("url") or ""}
                     for x in news if pat.search((x.get("headline") or "") + " " + (x.get("summary") or ""))]
            added += _store(db, r.ticker, items)
    return added


async def backfill_step(db: Session, rows: list[InvNewsTicker], client: httpx.AsyncClient, budget_s: int = 420) -> bool:
    """Go further back in history for a few minutes. Returns True while there is more to do."""
    k = keys(db)
    today = datetime.now(NY).date()
    finnhub_floor = today - timedelta(days=365 * FINNHUB_YEARS)
    floor = today - timedelta(days=365 * TOTAL_YEARS)
    started = asyncio.get_running_loop().time()
    more = False
    for r in [r for r in rows if not _is_coin(db, r.ticker)]:
        def out_of_time() -> bool:
            return asyncio.get_running_loop().time() - started > budget_s
        # SEC filings, once per ticker (no key needed, but the CIK comes from Massive)
        if not r.edgar_done and k.get("massive_key"):
            if out_of_time():
                return True
            state["step"] = f"SEC filings for {r.ticker}"
            try:
                r.cik = r.cik or await _cik(client, k["massive_key"], r.ticker)
                if r.cik:
                    _store(db, r.ticker, await _edgar(client, r.cik, floor))
            except httpx.HTTPError as e:
                log.info("no SEC filings for %s: %s", r.ticker, e)
            r.edgar_done = True
            db.add(r)
            db.commit()
        # Finnhub: the last year, a month at a time
        while k.get("finnhub_key") and (r.finnhub_oldest is None or r.finnhub_oldest > finnhub_floor):
            if out_of_time():
                return True
            end = (r.finnhub_oldest or today + timedelta(days=1)) - timedelta(days=1)
            start = max(finnhub_floor, end - timedelta(days=30))
            state["step"] = f"News history for {r.ticker} ({start:%b %Y})"
            _store(db, r.ticker, await _finnhub(client, k["finnhub_key"], r.ticker, start, end))
            r.finnhub_oldest = start
            r.newest = r.newest or today
            db.add(r)
            db.commit()
        # Massive: before that, back to 3 years, newest first
        if k.get("massive_key") and not r.massive_done:
            more = True
            if out_of_time():
                return True
            upper = (r.massive_oldest or finnhub_floor)
            state["step"] = f"Older news for {r.ticker} (before {upper:%b %Y})"
            data = await _massive_page(client, k["massive_key"], "https://api.massive.com/v2/reference/news",
                                       {"ticker": r.ticker, "published_utc.lt": upper.isoformat(), "published_utc.gte": floor.isoformat(), "order": "desc", "limit": 1000, "sort": "published_utc"})
            items = _massive_items(data, r.ticker)
            _store(db, r.ticker, items)
            oldest = min((i["published_at"].date() for i in items), default=floor)
            if len(items) < 1000 or oldest <= floor:
                r.massive_done = True
            r.massive_oldest = oldest
            db.add(r)
            db.commit()
            if not r.massive_done:
                return True
    return more and any(not r.massive_done for r in rows if not _is_coin(db, r.ticker))


# ---------- labeling (done locally by Buffet in Claude Code) ----------


def pending(db: Session, limit: int = 200, recent_days: int | None = None) -> list[InvNews]:
    """Unlabeled news, newest first, for the local labeling routine."""
    q = select(InvNews).where(InvNews.importance == "")
    if recent_days:
        q = q.where(InvNews.published_at >= utcnow() - timedelta(days=recent_days))
    return list(db.exec(q.order_by(InvNews.published_at.desc(), InvNews.id.desc()).limit(limit)).all())


def apply_labels(db: Session, labels: list[dict], who: str = "buffet") -> int:
    """Save labels [{id, sentiment, importance, reason}]. Labels you set yourself are kept."""
    done = 0
    for e in labels:
        i = db.get(InvNews, int(e["id"]))
        if not i or e.get("sentiment") not in SENTIMENTS or e.get("importance") not in IMPORTANCE:
            continue
        if i.sentiment_by != "you":
            i.sentiment, i.sentiment_by = e["sentiment"], who
        if i.importance_by != "you":
            i.importance, i.importance_by = e["importance"], who
        if str(e.get("reason", "")).strip():  # no reason given (routine labels): keep the old one
            i.reason = str(e["reason"]).strip()[:200]
        db.add(i)
        done += 1
    db.commit()
    if done:
        v = keys(db)
        v["last_labeled_at"] = utcnow().isoformat()
        _save_keys(db, v)
    return done


# ---------- the schedule ----------


def _due_today(db: Session) -> bool:
    now = datetime.now(NY)
    if now.weekday() >= 5 or now.time() < dtime(9, 30):
        return False
    return keys(db).get("last_daily") != now.date().isoformat()


async def run(daily: bool) -> None:
    if _lock.locked():
        return
    async with _lock:
        state["running"], state["last_error"] = True, ""
        try:
            with Session(engine) as db:
                if not (keys(db).get("finnhub_key") or keys(db).get("massive_key")):
                    return
                rows = active(db)
                async with httpx.AsyncClient(timeout=40) as client:
                    if daily:
                        await fetch_recent(db, rows, client)
                        v = keys(db)
                        v["last_daily"] = datetime.now(NY).date().isoformat()
                        v["last_run_at"] = utcnow().isoformat()
                        _save_keys(db, v)
                    more = await backfill_step(db, rows, client)
                    v = keys(db)
                    v["backfilling"] = more
                    _save_keys(db, v)
        except Exception as e:
            state["last_error"] = str(e)
            log.exception("news run")
        finally:
            state["running"], state["step"] = False, ""


async def watcher() -> None:
    await asyncio.sleep(90)
    while True:
        with Session(engine) as db:
            due = _due_today(db)
        await run(daily=due)
        await asyncio.sleep(600)


# ---------- routes ----------


def _item(i: InvNews) -> dict:
    return {"id": i.id, "ticker": i.ticker, "security_id": i.security_id, "published_at": i.published_at.isoformat(), "provider": i.provider,
            "source": i.source, "headline": i.headline, "summary": i.summary, "url": i.url, "sentiment": i.sentiment, "importance": i.importance,
            "sentiment_by": i.sentiment_by, "importance_by": i.importance_by, "reason": i.reason}


@router.get("/news")
def list_news(ticker: str = "", importance: str = "", sentiment: str = "", q: str = "", before: str = "", limit: int = 60,
              db: Session = Depends(require_login)):
    query = select(InvNews)
    if ticker:
        query = query.where(InvNews.ticker == ticker.upper())
    if importance == "important_up":
        query = query.where(col(InvNews.importance).in_(["important", "imminent_threat"]))
    elif importance:
        query = query.where(InvNews.importance == importance)
    if sentiment:
        query = query.where(InvNews.sentiment == sentiment)
    if q:
        query = query.where(col(InvNews.headline).ilike(f"%{q}%"))
    if before:
        b = datetime.fromisoformat(before)
        query = query.where(InvNews.published_at < (b if b.tzinfo else b.replace(tzinfo=timezone.utc)))
    rows = db.exec(query.order_by(InvNews.published_at.desc(), InvNews.id.desc()).limit(min(limit, 200) + 1)).all()
    cq = select(InvNews.importance, func.count()).group_by(InvNews.importance)
    if ticker:
        cq = cq.where(InvNews.ticker == ticker.upper())
    counts = dict(db.exec(cq).all())
    return {"items": [_item(i) for i in rows[:limit]], "more": len(rows) > limit, "counts": counts, "status": news_status(db)}


def _since(r: InvNewsTicker) -> str | None:
    days = [d for d in (r.finnhub_oldest, r.massive_oldest) if d]
    return min(days).isoformat() if days else None


def news_status(db: Session) -> dict:
    k = keys(db)
    rows = active(db)
    held = held_tickers(db)
    return {
        "finnhub": bool(k.get("finnhub_key")), "massive": bool(k.get("massive_key")),
        "running": state["running"], "step": state["step"], "last_error": state["last_error"],
        "last_run_at": k.get("last_run_at"), "last_labeled_at": k.get("last_labeled_at"), "backfilling": k.get("backfilling", True),
        "unlabeled": db.exec(select(func.count()).select_from(InvNews).where(InvNews.importance == "")).one(),
        "tickers": [{"ticker": r.ticker, "held": r.ticker in held, "watch": r.watch, "watch_source": r.watch_source,
                     "since": _since(r), "coin": _is_coin(db, r.ticker)} for r in sorted(rows, key=lambda r: r.ticker)],
        "sold": [r.ticker for r in db.exec(select(InvNewsTicker).where(InvNewsTicker.watch == False)).all() if r.ticker not in held],  # noqa: E712
    }


@router.get("/news/markers")
def markers(ticker: str, db: Session = Depends(require_login)):
    """Every important and imminent-threat item for one ticker, for the holding chart (dates in New York time)."""
    rows = db.exec(select(InvNews).where(InvNews.ticker == ticker.upper(), col(InvNews.importance).in_(["important", "imminent_threat"]))
                   .order_by(InvNews.published_at)).all()
    utc = lambda d: d if d.tzinfo else d.replace(tzinfo=timezone.utc)  # noqa: E731
    return {"markers": [{"id": i.id, "date": utc(i.published_at).astimezone(NY).date().isoformat(), "importance": i.importance,
                         "sentiment": i.sentiment, "headline": i.headline, "source": i.source, "url": i.url} for i in rows]}


class LabelBody(BaseModel):
    sentiment: str | None = None
    importance: str | None = None


@router.patch("/news/{news_id}")
def relabel(news_id: int, body: LabelBody, db: Session = Depends(require_login)):
    i = db.get(InvNews, news_id)
    if not i:
        raise HTTPException(404, "That news item doesn't exist.")
    if body.sentiment is not None:
        if body.sentiment not in SENTIMENTS:
            raise HTTPException(400, "Sentiment must be positive, neutral or negative.")
        i.sentiment, i.sentiment_by = body.sentiment, "you"
    if body.importance is not None:
        if body.importance not in IMPORTANCE:
            raise HTTPException(400, "Unknown importance.")
        i.importance, i.importance_by = body.importance, "you"
    db.add(i)
    db.commit()
    return _item(i)


class WatchBody(BaseModel):
    ticker: str
    source: str = "you"


def watch(db: Session, ticker: str, source: str = "you") -> InvNewsTicker:
    t = re.sub(r"[^A-Z0-9.\-]", "", ticker.upper())[:12]
    if not t:
        raise HTTPException(400, "Type a ticker, like KO.")
    row = db.get(InvNewsTicker, t) or InvNewsTicker(ticker=t)
    row.watch, row.watch_source = True, row.watch_source or source
    db.add(row)
    db.commit()
    return row


_tasks: set[asyncio.Task] = set()


def _kick() -> None:
    t = asyncio.create_task(run(daily=False))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


@router.post("/news/watchlist")
async def add_watch(body: WatchBody, db: Session = Depends(require_login)):
    watch(db, body.ticker, body.source if body.source in ("you", "buffet") else "you")
    _kick()  # start its history now
    return news_status(db)


@router.delete("/news/watchlist/{ticker}")
def remove_watch(ticker: str, db: Session = Depends(require_login)):
    row = db.get(InvNewsTicker, ticker.upper())
    if row:
        row.watch = False
        db.add(row)
        db.commit()
    return news_status(db)


class KeysBody(BaseModel):
    finnhub_key: str | None = None
    massive_key: str | None = None


@router.get("/news/settings")
def news_settings(db: Session = Depends(require_login)):
    k = keys(db)
    mask = lambda s: f"••••{s[-4:]}" if s else ""  # noqa: E731
    return {"finnhub_key": mask(k.get("finnhub_key", "")), "massive_key": mask(k.get("massive_key", ""))}


@router.put("/news/settings")
async def save_news_settings(body: KeysBody, db: Session = Depends(require_login)):
    k = keys(db)
    for name in ("finnhub_key", "massive_key"):
        v = getattr(body, name)
        if v is not None and not v.startswith("••••"):
            k[name] = v.strip()
    _save_keys(db, k)
    _kick()
    return news_settings(db)


@router.post("/news/run")
async def run_now(db: Session = Depends(require_login)):
    _kick()
    return news_status(db)

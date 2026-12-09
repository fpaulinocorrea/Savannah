"""Conviction: news for every holding and watchlist ticker, labeled for a long-term owner.

Where it comes from (all free):
- Finnhub (free key): company news, the last year and every day from now on.
- Massive, formerly Polygon (free key): company news before that, back about 3 years.
- SEC EDGAR: every 8-K (6-K for foreign companies) in the last 3 years, the company's own
  "something material happened" filings. No key.
- Finnhub's crypto feed for coins you hold (recent only; there is no free crypto history).

Each item gets two labels: sentiment (positive, neutral, negative) and importance (not
important, normal, important, imminent threat). Claude Haiku labels everything first;
items it marks important or worse are re-checked by Buffet's model (Sonnet). Labels you
set yourself are never touched again.

The news run happens on weekdays at 9:30 New York time. The history is filled in a bit
at a time in the background, and labeled through the Batch API at half price.
"""

import asyncio
import json
import logging
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import anthropic
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, col, func, select

from .auth import require_login
from .conviction import InvHolding, InvSecurity
from .db import engine, get_setting, set_setting, utcnow
from .reply_skills import SKILLS_DIR, _section

log = logging.getLogger("savannah.conviction.news")
router = APIRouter(prefix="/api/conviction")

NY = ZoneInfo("America/New_York")
TRIAGE_MODEL = "claude-haiku-5-5"
RECHECK_MODEL = "claude-sonnet-5-5"  # Buffet's model
PRICE = {TRIAGE_MODEL: (0.10, 0.50), RECHECK_MODEL: (2.00, 10.00)}  # $ per million tokens, in / out
FINNHUB_YEARS = 1
TOTAL_YEARS = 3
CHUNK = 25  # news items per Claude request
BATCH_OVER = 150  # more pending than this goes through the Batch API
CAP_USD = 20.0  # labeling stops here until you raise it in Settings
EST_PER_ITEM = {TRIAGE_MODEL: 0.00005, RECHECK_MODEL: 0.0009}  # $ per item at full price, measured Dec 8
RECHECK_SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)  # older news keeps Haiku's labels: no Buffet re-check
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


def _add_usage(db: Session, model: str, usage, batch: bool) -> None:
    if not usage:
        return
    pin, pout = PRICE.get(model, (0, 0))
    cache = getattr(usage, "cache_read_input_tokens", 0) or 0
    dollars = ((usage.input_tokens or 0) * pin + cache * pin * 0.1 + (usage.output_tokens or 0) * pout) / 1e6
    if batch:
        dollars /= 2
    v = keys(db)
    v["spent_usd"] = round(v.get("spent_usd", 0) + dollars, 6)
    _save_keys(db, v)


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


# ---------- labeling ----------


def analyst_guide() -> str:
    """Only the parts of the two skills that help judge one news item."""
    try:
        e = (SKILLS_DIR / "earnings-analysis" / "SKILL.md").read_text(encoding="utf-8")
        c = (SKILLS_DIR / "catalyst-calendar" / "SKILL.md").read_text(encoding="utf-8")
        return (_section(e, "## Critical Requirements").split("### 3.")[0] + "\n\n"
                + _section(c, "### Step 2: Gather Catalysts").split("### Step 3")[0].strip() + "\n\n" + _section(c, "## Important Notes"))
    except (OSError, ValueError):
        return ""


def _system(final: bool) -> str:
    who = ("You are Buffet, a strict long-term investor, double-checking your analyst's labels on news that looked important."
           if final else "You are the news analyst for Buffet, a strict long-term investor who owns businesses for many years.")
    return f"""{who}
For each news item, label it for an owner who holds this company for 5+ years and ignores daily price noise.

Importance:
- not_important: price-move recaps, "stocks to buy" lists, analyst price-target tweaks, options activity, market wrap-ups, articles where this company is only mentioned in passing, opinion pieces with no new facts, routine filings (exhibits only, vote results with no surprise).
- normal: real news about the company with little effect on long-term value: product updates, small deals, conference talks, ordinary insider sales, routine 8-Ks.
- important: can change long-term value or the reason to own it: quarterly results and guidance, a big acquisition or sale, CEO or CFO change, large contracts or losing one, major regulation or litigation, dividend or buyback changes, a new strategy.
- imminent_threat: serious danger to the investment soon: fraud, restatement (8-K item 4.02), auditor resigning, bankruptcy or debt acceleration (1.03, 2.04), delisting (3.01), a ban or export rule hitting core revenue, losing the biggest customer, a sudden exit of the CEO amid scandal, a dividend cut.
Most items are not_important or normal. Reserve important for news that matters a year from now, and imminent_threat for real danger.

Sentiment is for a long-term owner of this company (not for the stock price today): positive, neutral or negative. Not about this company: neutral.
reason: at most 15 words, plain and concrete.

Background on what moves a business (from the research team's playbook; use it only to judge, not as an output format):
<playbook>
{analyst_guide()}
</playbook>"""


SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"n": {"type": "integer"}, "sentiment": {"type": "string", "enum": list(SENTIMENTS)},
                       "importance": {"type": "string", "enum": list(IMPORTANCE)}, "reason": {"type": "string"}},
        "required": ["n", "sentiment", "importance", "reason"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}


def _prompt(items: list[InvNews]) -> str:
    lines = []
    for n, i in enumerate(items, 1):
        lines.append(f"[{n}] {i.ticker} · {i.published_at:%Y-%m-%d} · {i.source}\n{i.headline}\n{i.summary[:400]}")
    return "Label each item. Reply with one entry per item number.\n\n" + "\n\n".join(lines)


def _params(model: str, items: list[InvNews], final: bool) -> dict:
    return {
        "model": model, "max_tokens": 4000,
        "system": [{"type": "text", "text": _system(final), "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": _prompt(items)}],
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    }


def _apply_labels(db: Session, items: list[InvNews], text: str, final: bool) -> None:
    try:
        got = {e["n"]: e for e in json.loads(text).get("items", [])}
    except ValueError:
        got = {}
    who = "buffet" if final else "ai"
    for n, i in enumerate(items, 1):
        e = got.get(n)
        i.batch_id = i.batch_ref = ""
        if e:
            if i.sentiment_by != "you":
                i.sentiment, i.sentiment_by = e["sentiment"], who
            if i.importance_by != "you":
                i.importance, i.importance_by = e["importance"], who
            i.reason = e["reason"][:200]
        db.add(i)
    db.commit()


def _pending(db: Session, final: bool, limit: int, recent: bool = False) -> list[InvNews]:
    q = select(InvNews).where(InvNews.batch_id == "")
    if recent:
        q = q.where(InvNews.published_at >= utcnow() - timedelta(days=7))
    if final:
        # Buffet re-checks only news from this week on; Haiku's labels stand for the older history (Felipe, Dec 8).
        q = q.where(InvNews.importance_by == "ai", col(InvNews.importance).in_(["important", "imminent_threat"]),
                    InvNews.published_at >= RECHECK_SINCE)
    else:
        q = q.where(InvNews.importance == "")
    return list(db.exec(q.order_by(InvNews.id).limit(limit)).all())


async def label(db: Session, recent: bool = False) -> None:
    """Label what's waiting: right away when it's a few (or from this week), through the Batch API when it's many.

    recent=True labels only this week's news, right away, so the daily run is ready in minutes.
    """
    key = get_setting(db, "claude_key")
    if not key:
        return
    client = anthropic.AsyncAnthropic(api_key=key)
    try:
        for final, model in ((False, TRIAGE_MODEL), (True, RECHECK_MODEL)):
            waiting = _pending(db, final, 100_000, recent)
            if not waiting:
                continue
            k = keys(db)
            cap = k.get("cap_usd", CAP_USD)
            batch = len(waiting) > BATCH_OVER and not recent
            fits = int((cap - k.get("spent_usd", 0)) / (EST_PER_ITEM[model] / (2 if batch else 1)))
            if fits < len(waiting):
                state["last_error"] = f"Labeling paused: it would pass your ${cap:.0f} limit. Raise it in Settings."
                waiting = waiting[: max(0, fits)]
                if not waiting:
                    continue
            if batch:
                await _send_batch(db, client, waiting, final, model)
                continue
            for s in range(0, len(waiting), CHUNK):
                chunk = waiting[s : s + CHUNK]
                state["step"] = f"Labeling news ({s + len(chunk)} of {len(waiting)})"
                res = await client.messages.create(**_params(model, chunk, final))
                _add_usage(db, model, res.usage, batch=False)
                text = next((b.text for b in res.content if b.type == "text"), "{}")
                _apply_labels(db, chunk, text, final)
    except anthropic.APIError as e:
        state["last_error"] = f"Labeling stopped: {e}"
        log.warning("news labeling: %s", e)
    finally:
        await client.close()


async def _send_batch(db: Session, client: anthropic.AsyncAnthropic, items: list[InvNews], final: bool, model: str) -> None:
    for start in range(0, len(items), 10_000 * CHUNK):
        part = items[start : start + 10_000 * CHUNK]
        chunks = [part[s : s + CHUNK] for s in range(0, len(part), CHUNK)]
        reqs = [{"custom_id": f"{'r' if final else 't'}{n}", "params": _params(model, c, final)} for n, c in enumerate(chunks)]
        state["step"] = f"Sending {len(part)} news items to be labeled at half price"
        b = await client.messages.batches.create(requests=reqs)
        for n, c in enumerate(chunks):
            for i in c:
                i.batch_id, i.batch_ref = b.id, f"{'r' if final else 't'}{n}"
                db.add(i)
        db.commit()
        log.info("news batch %s: %d items", b.id, len(part))


async def collect_batches(db: Session) -> None:
    key = get_setting(db, "claude_key")
    ids = set(db.exec(select(InvNews.batch_id).where(InvNews.batch_id != "").distinct()).all())
    if not key or not ids:
        return
    client = anthropic.AsyncAnthropic(api_key=key)
    try:
        for bid in ids:
            b = await client.messages.batches.retrieve(bid)
            if b.processing_status != "ended":
                continue
            state["step"] = "Saving labels from the batch"
            async for r in await client.messages.batches.results(bid):
                items = list(db.exec(select(InvNews).where(InvNews.batch_id == bid, InvNews.batch_ref == r.custom_id).order_by(InvNews.id)).all())
                final = r.custom_id.startswith("r")
                if r.result.type == "succeeded":
                    msg = r.result.message
                    _add_usage(db, RECHECK_MODEL if final else TRIAGE_MODEL, msg.usage, batch=True)
                    _apply_labels(db, items, next((x.text for x in msg.content if x.type == "text"), "{}"), final)
                else:  # errored or expired: back in the queue
                    for i in items:
                        i.batch_id = i.batch_ref = ""
                        db.add(i)
                    db.commit()
    except anthropic.APIError as e:
        log.warning("news batch results: %s", e)
    finally:
        await client.close()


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
                    await collect_batches(db)
                    if daily:
                        await fetch_recent(db, rows, client)
                        await label(db, recent=True)
                        v = keys(db)
                        v["last_daily"] = datetime.now(NY).date().isoformat()
                        v["last_run_at"] = utcnow().isoformat()
                        _save_keys(db, v)
                    more = await backfill_step(db, rows, client)
                    v = keys(db)
                    v["backfilling"] = more
                    _save_keys(db, v)
                await label(db)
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
            "sentiment_by": i.sentiment_by, "importance_by": i.importance_by, "reason": i.reason, "labeling": bool(i.batch_id)}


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
        "finnhub": bool(k.get("finnhub_key")), "massive": bool(k.get("massive_key")), "claude": bool(get_setting(db, "claude_key")),
        "running": state["running"], "step": state["step"], "last_error": state["last_error"],
        "last_run_at": k.get("last_run_at"), "backfilling": k.get("backfilling", True), "spent_usd": round(k.get("spent_usd", 0), 2), "cap_usd": k.get("cap_usd", CAP_USD),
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
    cap_usd: float | None = None


@router.get("/news/settings")
def news_settings(db: Session = Depends(require_login)):
    k = keys(db)
    mask = lambda s: f"••••{s[-4:]}" if s else ""  # noqa: E731
    return {"finnhub_key": mask(k.get("finnhub_key", "")), "massive_key": mask(k.get("massive_key", "")),
            "spent_usd": round(k.get("spent_usd", 0), 2), "cap_usd": k.get("cap_usd", CAP_USD)}


@router.put("/news/settings")
async def save_news_settings(body: KeysBody, db: Session = Depends(require_login)):
    k = keys(db)
    for name in ("finnhub_key", "massive_key"):
        v = getattr(body, name)
        if v is not None and not v.startswith("••••"):
            k[name] = v.strip()
    if body.cap_usd is not None:
        k["cap_usd"] = max(0.0, float(body.cap_usd))
    _save_keys(db, k)
    _kick()
    return news_settings(db)


@router.post("/news/run")
async def run_now(db: Session = Depends(require_login)):
    _kick()
    return news_status(db)

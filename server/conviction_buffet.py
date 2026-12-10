"""Horoscope: consultations with Buffet, Felipe's strict long-term investing partner.

A consultation is one chat about one move (or a general one). Buffet sees a snapshot taken
when it starts: the principles, the portfolio, past decisions and overrides, and the news for
the ticker. He can look things up with tools: free fundamentals (yfinance), Conviction's news
and trades, the web (Anthropic's web search), and three analysts, each a separate Claude call
with its own playbook from Anthropic's financial-services skills:

- business analyst: competitive-analysis, unit-economics (the moat, the quality of the business)
- valuation analyst: dcf-model, comps-analysis (method only: is the price sensible?)
- portfolio analyst: returns-analysis, portfolio-monitoring (size, concentration, returns)

When Felipe closes a consultation, Buffet drafts the Decision (ic-memo style); Felipe edits
and saves it. Buffet runs on Claude Sonnet.
"""

import asyncio
import json
import logging
from datetime import date, datetime, timedelta, timezone

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, col, select

from . import conviction_fundamentals as fundamentals
from . import conviction_news as news
from .auth import require_login
from .conviction import Book, InvPrice, InvSecurity, InvTxn
from .conviction_decisions import InvDecision, background, current_principles, decisions_for, rules
from .db import engine, get_setting, utcnow
from .reply_skills import SKILLS_DIR

log = logging.getLogger("savannah.conviction.buffet")
router = APIRouter(prefix="/api/conviction")

MODEL = "claude-sonnet-5-5"
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 2.00, 10.00, 0.10, 2.50  # $ per million tokens
SEARCH_PRICE = 0.01  # $ per web search
BETAS = ["server-side-fallback-2026-07-01"]
INTENTIONS = ("buy", "add", "trim", "sell", "hold", "pass", "general")
MAX_ROUNDS = 14

state: dict[int, str] = {}  # consultation id -> what Buffet is doing right now
_tasks: set[asyncio.Task] = set()


# ---------- tables ----------


class InvConsultation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    ticker: str = Field(default="", index=True)
    security_id: str = ""
    intention: str = "general"
    title: str = ""
    status: str = "open"  # open, closed
    decision_id: int | None = None
    context: str = ""  # the snapshot Buffet works from, frozen when the consultation starts
    spent_usd: float = 0
    error: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    closed_at: datetime | None = None


class InvChatMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    consultation_id: int = Field(index=True)
    role: str = "user"  # user, assistant (as sent to Claude)
    api: str = "[]"  # the content blocks exactly as Claude needs them back
    shown: bool = True  # tool results are part of the conversation but not shown
    visuals: str = "[]"
    steps: str = "[]"  # what Buffet looked up while answering
    created_at: datetime = Field(default_factory=utcnow)


# ---------- skills ----------


def _skill(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _between(text: str, start: str, end: str | None = None) -> str:
    a = text.index(start)
    b = text.find(end, a + len(start)) if end else -1
    return text[a : b if b != -1 else len(text)].strip()


def _body(text: str) -> str:
    """A skill without its frontmatter."""
    return text.split("---", 2)[2].strip() if text.startswith("---") else text


def buffet_system() -> str:
    t = _skill("thesis-tracker")
    return (_body(_skill("buffet")) + "\n\n## Thesis playbook (thesis-tracker)\n\n" + _between(t, "### Step 1", "### Step 2")
            + "\n\n" + _between(t, "### Step 3", "### Step 4") + "\n\n" + _between(t, "## Important Notes") + """

## How this chat works

- Felipe's principles, portfolio, decisions and the news for this ticker are in the first message, as of the day the consultation started. Use tools for anything else.
- Before judging any buy or add, look up the Fear & Greed reading for that specific asset with web search (e.g. "NVDA fear and greed index"; for BTC the crypto Fear & Greed index), not CNN's market-wide index. Say the number, its band (Extreme Fear, Fear, Neutral, Greed, Extreme Greed), its source and its date. If you can't find a reading for that asset from the last 3 days, say so; never guess it or substitute CNN's.
- For rule numbers (dividend yield, Chowder number, FCF payout, FCF growth, distance from the 52-week high, the S&P 500's distance from its high, P/E and price-to-FCF against their own history), use get_rule_metrics, not your own arithmetic. When it says the data is too short for a rule, say so and judge with what there is.
- Money is in US dollars. Dates are YYYY-MM-DD.
- Write plain text with **bold** for the verdict. Short paragraphs or a few "- " bullets. No headings, no tables (use a visual).
- Ask an analyst only when the answer needs real digging; say nothing about the analysts unless useful. Look things up quietly and answer.""")


ANALYSTS = {
    "business": ("the business analyst", lambda: (
        _between(_skill("competitive-analysis"), "### Step 0", "### Step 5") + "\n\n" + _between(_skill("competitive-analysis"), "### Step 7", "## Quality checklist")
        + "\n\n" + _between(_skill("unit-economics"), "### Step 1", "### Step 5") + "\n\n" + _between(_skill("unit-economics"), "## Important Notes"))),
    "valuation": ("the valuation analyst", lambda: (
        _between(_skill("dcf-model"), "### Step 2", "### Step 10") + "\n\n" + _between(_skill("comps-analysis"), "## Core Philosophy", "## ⚠️ CRITICAL: Formulas")
        + "\n\n" + _between(_skill("comps-analysis"), "## Section 5", "## Section 6") + "\n\n" + _between(_skill("comps-analysis"), "### Sanity Checks"))),
    "portfolio": ("the portfolio analyst", lambda: (
        _between(_skill("returns-analysis"), "## Key Formulas") + "\n\n" + _between(_skill("portfolio-monitoring"), "### Step 2", "## Important Notes"))),
}


def analyst_system(kind: str) -> str:
    who, guide = ANALYSTS[kind]
    return f"""You are {who} on Buffet's research team. Buffet is a strict long-term investor advising one private investor.
Answer Buffet's question with facts, briefly: at most 200 words, numbers with their year or date, and where each came from (tool or web page).
Never invent a number. If you can't find it, say so. No spreadsheets, decks or files: this is a quick written answer.
Use your playbook below only for how to think; ignore its instructions about Excel, formatting or deliverables.

<playbook>
{guide()}
</playbook>"""


# ---------- context snapshot ----------


def _ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _money(cents: int | float | None) -> str:
    return "?" if cents is None else f"${cents / 100:,.0f}"


def snapshot(db: Session, ticker: str, intention: str) -> str:
    today = date.today()
    p = current_principles(db)
    rl = rules(p.text) if p else []
    book = Book(db, "")
    pos = [x for x in book.positions() if x["value_cents"] >= 100 and not x["is_cash"]]  # skip cash and dust
    total = sum(x["value_cents"] for x in pos)
    lines = [f"Today is {today.isoformat()}.", f"Felipe wants to talk about: {intention}{' ' + ticker if ticker else ''}.", ""]
    lines.append("## Felipe's principles" + (" (none written yet: tell him to write them on the Principles page)" if not rl else ""))
    lines += [f"{i}. {r}" for i, r in enumerate(rl, 1)]
    bg = background(p.text) if p else ""
    if bg:
        lines += ["", "## Felipe's background beliefs (context for how he thinks; not rules, never check them by number)", bg]
    lines += ["", f"## Portfolio (total {_money(total)})"]
    for x in sorted(pos, key=lambda x: -x["value_cents"]):
        avg = f"${x['avg_cost']:,.2f}" if x["avg_cost"] else "?"
        gain = f"{x['gain_pct']}%" if x["gain_pct"] is not None else "?"
        lines.append(f"- {x['ticker'] or x['name']}: {_money(x['value_cents'])}, {x['weight_pct']:.1f}% of portfolio, avg cost {avg}, gain {gain}")
    decs = decisions_for(db)
    lines += ["", "## Past decisions (newest first)"]
    lines += [f"- {d['decided_on']} {d['action'].upper()} {d['ticker']}: {d['rationale'][:160]}"
              + (f" [OVERRIDE of rules {d['broken_rules']}: {d['override_reason']}]" if d["override"] else "") for d in decs[:25]] or ["(none yet)"]
    overrides = [d for d in decs if d["override"]]
    if len(overrides) > 0:
        lines += ["", f"## All overrides ({len(overrides)})"]
        lines += [f"- {d['decided_on']} {d['ticker']} broke rules {d['broken_rules']}: {d['override_reason']}" for d in overrides]
    if ticker:
        lines += ["", f"## {ticker}"]
        mine = next((x for x in pos if (x["ticker"] or "").upper() == ticker), None)
        lines.append(f"Held: {_money(mine['value_cents'])}, {mine['quantity']} shares, {mine['weight_pct']:.1f}% of portfolio, avg cost ${mine['avg_cost'] or 0:,.2f}, price ${mine['price']:,.2f}"
                     if mine else "Not held now.")
        rows = db.exec(select(news.InvNews).where(news.InvNews.ticker == ticker, col(news.InvNews.importance).in_(["important", "imminent_threat"]),
                                                  news.InvNews.published_at >= _ago(120))
                       .order_by(news.InvNews.published_at.desc()).limit(25)).all()
        lines.append("Important news, last 120 days:" if rows else "No important news in the last 120 days (or not collected yet).")
        lines += [f"- {n.published_at:%Y-%m-%d} [{n.importance}, {n.sentiment}] {n.headline}" for n in rows]
    threats = db.exec(select(news.InvNews).where(news.InvNews.importance == "imminent_threat",
                                                 news.InvNews.published_at >= _ago(30))
                      .order_by(news.InvNews.published_at.desc()).limit(15)).all()
    if threats:
        lines += ["", "## Imminent threats across the portfolio, last 30 days"]
        lines += [f"- {n.published_at:%Y-%m-%d} {n.ticker}: {n.headline}" for n in threats]
    return "\n".join(lines)


# ---------- tools ----------


def _yf_fundamentals(ticker: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    info = t.info or {}
    keep = ["longName", "sector", "industry", "longBusinessSummary", "marketCap", "currentPrice", "trailingPE", "forwardPE", "priceToBook",
            "enterpriseToEbitda", "dividendYield", "payoutRatio", "grossMargins", "operatingMargins", "profitMargins", "returnOnEquity",
            "returnOnAssets", "debtToEquity", "totalCash", "totalDebt", "freeCashflow", "revenueGrowth", "earningsGrowth",
            "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "sharesOutstanding"]
    out: dict = {k: info.get(k) for k in keep if info.get(k) is not None}
    if "longBusinessSummary" in out:
        out["longBusinessSummary"] = out["longBusinessSummary"][:600]

    def table(df, wanted):
        res = {}
        if df is None or df.empty:
            return res
        for name in wanted:
            if name in df.index:
                res[name] = {str(c.date()): (None if v != v else round(float(v))) for c, v in df.loc[name].items()}
        return res

    out["annual_income"] = table(t.income_stmt, ["Total Revenue", "Operating Revenue", "Gross Profit", "Operating Income", "Net Income", "Diluted EPS"])
    out["annual_cashflow"] = table(t.cashflow, ["Operating Cash Flow", "Capital Expenditure", "Free Cash Flow", "Repurchase Of Capital Stock",
                                                "Cash Dividends Paid", "Stock Based Compensation"])
    out["balance_sheet"] = table(t.balance_sheet, ["Total Debt", "Cash And Cash Equivalents", "Stockholders Equity", "Invested Capital"])
    out["source"] = "Yahoo Finance via yfinance (free), most recent fiscal years"
    return out


async def tool_fundamentals(ticker: str) -> dict:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_yf_fundamentals, ticker.upper()), 60)
    except Exception as e:  # yfinance raises many kinds of errors
        return {"error": f"No fundamentals for {ticker}: {e}"}


def _cagr(first: float, last: float, years: float) -> float | None:
    if not first or not last or first <= 0 or last <= 0 or years <= 0:
        return None
    return round(((last / first) ** (1 / years) - 1) * 100, 1)


def _pct_below(high: float, price: float) -> float | None:
    return round((1 - price / high) * 100, 1) if high and price else None


def _yf_rule_metrics(ticker: str) -> dict:
    """The numbers Felipe's principles test, computed the same way every time. Says where data is too short."""
    import pandas as pd
    import yfinance as yf

    t = yf.Ticker(ticker)
    out: dict = {"ticker": ticker, "as_of": date.today().isoformat(), "notes": []}
    hist = t.history(period="10y", auto_adjust=False)
    if hist is None or hist.empty:
        return {"error": f"No price history for {ticker}."}
    close = hist["Close"].dropna()
    close.index = close.index.tz_localize(None)
    price = float(close.iloc[-1])
    out["price"] = round(price, 2)
    year_ago = close.index[-1] - pd.Timedelta(days=365)
    high52 = float(close[close.index >= year_ago].max())
    out["high_52w"] = round(high52, 2)
    out["pct_below_52w_high"] = _pct_below(high52, price)

    spx = yf.Ticker("^GSPC").history(period="max")["Close"].dropna()
    if not spx.empty:
        out["sp500"] = {"level": round(float(spx.iloc[-1]), 2), "all_time_high": round(float(spx.max()), 2),
                        "all_time_high_on": spx.idxmax().date().isoformat(), "pct_below_high": _pct_below(float(spx.max()), float(spx.iloc[-1]))}

    # dividends
    divs = t.dividends  # full history, not just 10 years
    divs = divs[divs > 0] if divs is not None else pd.Series(dtype=float)
    if not divs.empty:
        divs.index = divs.index.tz_localize(None)
    end = close.index[-1]

    def ttm(years_back: int) -> float:
        hi = end - pd.Timedelta(days=365 * years_back)
        return float(divs[(divs.index > hi - pd.Timedelta(days=365)) & (divs.index <= hi)].sum())

    div_now = ttm(0)
    if div_now:
        yld = div_now / price * 100
        out["dividend"] = {"trailing_12m_per_share": round(div_now, 4), "yield_pct": round(yld, 2)}
        div5 = ttm(5)
        g5 = _cagr(div5, div_now, 5) if div5 else None
        out["dividend"]["growth_5y_pct_per_year"] = g5
        out["dividend"]["chowder"] = round(yld + g5, 1) if g5 is not None else None
        if g5 is None:
            out["notes"].append("Less than 5 years of dividends in the data: no 5-year growth or Chowder number.")
        yearly = divs.groupby(divs.index.year).sum()
        yearly = yearly[(yearly.index < end.year) & (yearly.index > yearly.index.min())]  # whole years only
        streak = 0
        for a, b in zip(yearly.values[::-1][1:], yearly.values[::-1]):
            if b > a * 1.001:
                streak += 1
            else:
                break
        out["dividend"]["years_raised_in_a_row"] = streak
        out["dividend"]["by_year_last_10"] = {int(y): round(float(v), 4) for y, v in yearly.tail(10).items()}
    else:
        out["dividend"] = None
        out["notes"].append("No dividend in the last 12 months: growth bucket.")

    info = t.info or {}
    out["pe_now"] = info.get("trailingPE")
    out["shares_now"] = info.get("sharesOutstanding")
    out["sector"] = info.get("sector")
    out["quote_type"] = info.get("quoteType")
    return out


def _with_years(out: dict, years: list) -> dict:
    """Add FCF growth, FCF payout, and P/E and price-to-FCF against their own history, from stored fiscal years."""
    price, pe_now, sh_now = out["price"], out.pop("pe_now"), out.pop("shares_now")
    fcf_years = [y for y in years if y.fcf is not None]
    if years:
        out["fiscal_years_stored"] = f"{len(years)} ({years[0].fiscal_end} to {years[-1].fiscal_end})"
    if fcf_years:
        first, last = fcf_years[0], fcf_years[-1]
        out["fcf_by_year"] = {str(y.fiscal_end): round(y.fcf) for y in fcf_years}
        five = next((y for y in fcf_years if (last.fiscal_end - y.fiscal_end).days <= 5 * 365.25 + 15), first)
        n = (last.fiscal_end - five.fiscal_end).days / 365.25
        out["fcf_growth_pct_per_year"] = _cagr(five.fcf, last.fcf, n)
        out["fcf_growth_years_covered"] = round(n, 1)
        if n < 4.5:
            out["notes"].append(f"Conviction has {len(fcf_years)} fiscal years of cash flow so far: FCF growth is over {n:.0f} years, not 5. "
                                "The history grows every year (Yahoo only serves the last 4).")
        if last.dividends_paid is not None and last.fcf > 0:
            out["fcf_payout_pct"] = round(abs(last.dividends_paid) / last.fcf * 100, 1)
        elif last.fcf <= 0:
            out["notes"].append("Latest free cash flow is negative or zero: FCF payout can't be computed.")

    pe_hist, pfcf_hist = {}, {}
    for y in years:
        if not y.price or not (y.shares or sh_now):
            continue
        cap = y.price * (y.shares or sh_now)
        if (y.net_income or 0) > 0:
            pe_hist[str(y.fiscal_end)] = round(cap / y.net_income, 1)
        if (y.fcf or 0) > 0:
            pfcf_hist[str(y.fiscal_end)] = round(cap / y.fcf, 1)
    pfcf_now = round(price * sh_now / fcf_years[-1].fcf, 1) if fcf_years and sh_now and fcf_years[-1].fcf > 0 else None

    def vs(now, past: dict) -> dict:
        avg = round(sum(past.values()) / len(past), 1) if past else None
        recent = dict(list(past.items())[-10:])  # the rules compare with 5- and 10-year averages
        avg10 = round(sum(recent.values()) / len(recent), 1) if recent else None
        last5 = list(past.values())[-5:]
        avg5 = round(sum(last5) / len(last5), 1) if last5 else None
        return {"now": round(now, 1) if now else None, "by_fiscal_year_end": past, "average_5y": avg5, "average_10y": avg10, "average_all": avg,
                "now_vs_5y_average": round(now / avg5, 2) if now and avg5 else None,
                "now_vs_10y_average": round(now / avg10, 2) if now and avg10 else None, "years_covered": len(past)}

    out["pe"] = vs(pe_now, pe_hist)
    out["price_to_fcf"] = vs(pfcf_now, pfcf_hist)
    if pe_hist and len(pe_hist) < 10:
        out["notes"].append(f"P/E and price-to-FCF history covers {len(pe_hist)} fiscal years so far, not "
                            + ("5 or 10" if len(pe_hist) < 5 else "10") + ": compare with care, or look up longer history on the web.")
    out["source"] = ("Yahoo Finance via yfinance (free); fiscal years are saved by Conviction as they come, so the history grows. "
                     "Prices not adjusted for dividends; dividends per share as paid.")
    return out


async def tool_rule_metrics(db: Session, ticker: str) -> dict:
    ticker = ticker.upper()
    try:
        out = await asyncio.wait_for(asyncio.to_thread(_yf_rule_metrics, ticker), 90)
    except Exception as e:  # yfinance raises many kinds of errors
        return {"error": f"No rule metrics for {ticker}: {e}"}
    if "error" in out:
        return out
    err = await fundamentals.refresh(db, ticker)
    if err:
        out["notes"].append(f"Couldn't refresh fundamentals from Yahoo just now ({err}); using what Conviction already saved.")
    return _with_years(out, fundamentals.history(db, ticker))


def tool_news(db: Session, ticker: str, importance: str = "important_up", days: int = 180) -> dict:
    q = select(news.InvNews).where(news.InvNews.ticker == ticker.upper(),
                                   news.InvNews.published_at >= _ago(max(1, min(days, 1100))))
    if importance == "important_up":
        q = q.where(col(news.InvNews.importance).in_(["important", "imminent_threat"]))
    rows = db.exec(q.order_by(news.InvNews.published_at.desc()).limit(40)).all()
    return {"ticker": ticker.upper(), "items": [{"date": f"{n.published_at:%Y-%m-%d}", "importance": n.importance, "sentiment": n.sentiment,
                                                  "source": n.source, "headline": n.headline, "summary": n.summary[:240]} for n in rows]}


def tool_holding(db: Session, ticker: str) -> dict:
    sec = db.exec(select(InvSecurity).where(InvSecurity.ticker == ticker.upper())).first()
    if not sec:
        return {"ticker": ticker.upper(), "held": False, "trades": []}
    pos = next((x for x in Book(db, "").positions() if x["id"] == sec.id), None)
    txns = db.exec(select(InvTxn).where(InvTxn.security_id == sec.id, col(InvTxn.type).in_(["buy", "sell"])).order_by(InvTxn.date.desc())).all()
    return {"ticker": sec.ticker, "name": sec.name, "held": bool(pos and pos["quantity"]),
            "position": {k: pos[k] for k in ("quantity", "value_cents", "weight_pct", "avg_cost", "price", "gain_pct", "cost_cents")} if pos else None,
            "trades": [{"date": t.date.isoformat(), "type": t.type, "quantity": abs(t.quantity), "price": t.price} for t in txns[:40]],
            "trade_count": len(txns)}


def tool_decisions(db: Session, ticker: str = "") -> dict:
    decs = decisions_for(db)
    if ticker:
        decs = [d for d in decs if d["ticker"] == ticker.upper()]
    return {"decisions": [{k: d[k] for k in ("decided_on", "ticker", "action", "rationale", "verdict", "override", "broken_rules", "override_reason", "standing")}
                          for d in decs[:30]]}


def visual_price_vs_cost(db: Session, ticker: str) -> dict:
    sec = db.exec(select(InvSecurity).where(InvSecurity.ticker == ticker.upper())).first()
    if not sec:
        return {"error": f"{ticker} isn't in Conviction."}
    since = date.today() - timedelta(days=365)
    prices = db.exec(select(InvPrice).where(InvPrice.security_id == sec.id, InvPrice.day >= since).order_by(InvPrice.day)).all()
    pos = next((x for x in Book(db, "").positions() if x["id"] == sec.id), None)
    step = max(1, len(prices) // 120)
    return {"ticker": sec.ticker, "points": [{"d": p.day.isoformat(), "p": round(p.price, 2)} for p in prices[::step]],
            "avg_cost": pos["avg_cost"] if pos else None, "price": pos["price"] if pos else (prices[-1].price if prices else None)}


CLIENT_TOOLS = [
    {"name": "get_fundamentals", "description": "Free fundamentals for a ticker from Yahoo Finance: margins, returns, debt, valuation multiples, and 4 years of revenue, profit, cash flow. Use before judging business quality or price.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"], "additionalProperties": False}},
    {"name": "get_rule_metrics", "description": "The numbers Felipe's principles test, computed by Conviction from Yahoo Finance the same way every time: price vs 52-week high, S&P 500 vs its all-time high, dividend yield, 5-year dividend growth, Chowder number, years of raises, FCF by year, FCF growth, FCF payout, P/E and price-to-FCF now vs their own history. notes says where the data is too short. Use it for every rule check.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"], "additionalProperties": False}},
    {"name": "get_news", "description": "News Conviction has stored for a ticker, newest first, already labeled. importance: important_up (important and imminent threats only) or all.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}, "importance": {"type": "string", "enum": ["important_up", "all"]},
                                                       "days": {"type": "integer", "description": "How far back, up to 1100"}}, "required": ["ticker"], "additionalProperties": False}},
    {"name": "get_holding", "description": "Felipe's position in a ticker and his buys and sales of it.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"], "additionalProperties": False}},
    {"name": "get_decisions", "description": "Felipe's past decisions (with overrides), for one ticker or all.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "additionalProperties": False}},
]
BUFFET_TOOLS = CLIENT_TOOLS + [
    {"name": "ask_analyst", "description": "Send one focused question to an analyst on your team. business: moat, competition, unit economics. valuation: is the price sensible (multiples, simple DCF, peers). portfolio: position size, concentration, returns. Takes 20-60 seconds; use when the answer needs digging.",
     "input_schema": {"type": "object", "properties": {"analyst": {"type": "string", "enum": ["business", "valuation", "portfolio"]},
                                                       "ticker": {"type": "string"}, "question": {"type": "string"}},
                      "required": ["analyst", "question"], "additionalProperties": False}},
    {"name": "show_visual", "description": "Show Felipe a small visual under your reply. kinds: principles_check (rows: rule number, ok, note), position_weight (ticker, now_pct, after_pct, limit_pct), price_vs_cost (ticker; drawn from his data), bars (title, unit, items: label + value).",
     "input_schema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["principles_check", "position_weight", "price_vs_cost", "bars"]},
         "title": {"type": "string"}, "ticker": {"type": "string"},
         "rows": {"type": "array", "items": {"type": "object", "properties": {"rule": {"type": "integer"}, "ok": {"type": "boolean"}, "note": {"type": "string"}}, "required": ["rule", "ok", "note"]}},
         "now_pct": {"type": "number"}, "after_pct": {"type": "number"}, "limit_pct": {"type": "number"},
         "unit": {"type": "string", "description": "%, $, x, or empty"},
         "items": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "value": {"type": "number"}}, "required": ["label", "value"]}}},
         "required": ["kind"], "additionalProperties": False}},
]
WEB_SEARCH = {"type": "web_search_20260209", "name": "web_search", "max_uses": 5}


# ---------- the loop ----------


class Spend:
    def __init__(self) -> None:
        self.usd = 0.0

    def add(self, usage) -> None:
        if not usage:
            return
        self.usd += ((usage.input_tokens or 0) * PRICE_IN + (usage.output_tokens or 0) * PRICE_OUT
                     + (getattr(usage, "cache_read_input_tokens", 0) or 0) * PRICE_CACHE_READ
                     + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * PRICE_CACHE_WRITE) / 1e6
        stu = getattr(usage, "server_tool_use", None)
        self.usd += (getattr(stu, "web_search_requests", 0) or 0) * SEARCH_PRICE


async def _run_client_tool(db: Session, name: str, args: dict, visuals: list, steps: list, client, spend: Spend, cid: int | None) -> str:
    t = (args.get("ticker") or "").upper()
    if name == "get_fundamentals":
        steps.append(f"Fundamentals for {t}")
        if cid:
            state[cid] = f"Reading {t}'s financials"
        return json.dumps(await tool_fundamentals(t), default=str)
    if name == "get_rule_metrics":
        steps.append(f"Rule numbers for {t}")
        if cid:
            state[cid] = f"Checking {t} against your rules"
        return json.dumps(await tool_rule_metrics(db, t), default=str)
    if name == "get_news":
        steps.append(f"News for {t}")
        return json.dumps(tool_news(db, t, args.get("importance", "important_up"), int(args.get("days") or 180)))
    if name == "get_holding":
        return json.dumps(tool_holding(db, t), default=str)
    if name == "get_decisions":
        return json.dumps(tool_decisions(db, t))
    if name == "ask_analyst":
        kind = args.get("analyst", "business")
        steps.append(f"Asked the {kind} analyst" + (f" about {t}" if t else ""))
        if cid:
            state[cid] = f"Asking the {kind} analyst" + (f" about {t}" if t else "")
        return await _analyst(db, client, kind, t, args.get("question", ""), spend)
    if name == "show_visual":
        v = {k: args[k] for k in args}
        if v.get("kind") == "price_vs_cost":
            v.update(visual_price_vs_cost(db, t))
        if v.get("kind") == "principles_check":
            p = current_principles(db)
            rl = rules(p.text) if p else []
            for r in v.get("rows", []):
                r["text"] = rl[r["rule"] - 1] if 0 < r.get("rule", 0) <= len(rl) else ""
        visuals.append(v)
        return "Shown."
    return f"Unknown tool {name}"


async def _loop(db: Session, client, system: str, messages: list, tools: list, spend: Spend, visuals: list, steps: list, cid: int | None,
                effort: str, on_message=None) -> list:
    """Call Claude until it stops using tools. Returns the new messages (assistant turns and tool results), in order."""
    new: list = []
    for _ in range(MAX_ROUNDS):
        res = await client.beta.messages.create(
            model=MODEL, max_tokens=16000, betas=BETAS, fallbacks="default",
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=messages + new, tools=tools, cache_control={"type": "ephemeral"},
            output_config={"effort": effort},
        )
        spend.add(res.usage)
        msg = {"role": "assistant", "content": [b.to_dict() for b in res.content]}
        new.append(msg)
        if on_message:
            on_message(msg, False)
        if res.stop_reason == "pause_turn":
            continue
        if res.stop_reason != "tool_use":
            if res.stop_reason == "refusal":
                new.append({"role": "user", "content": "(The reply was declined.)"})
            break
        results = []
        for b in res.content:
            if b.type == "tool_use":
                try:
                    out = await _run_client_tool(db, b.name, dict(b.input or {}), visuals, steps, client, spend, cid)
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": out[:30000]})
                except Exception as e:
                    log.exception("tool %s", b.name)
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": f"Tool failed: {e}", "is_error": True})
        msg = {"role": "user", "content": results}
        new.append(msg)
        if on_message:
            on_message(msg, True)
    return new


async def _analyst(db: Session, client, kind: str, ticker: str, question: str, spend: Spend) -> str:
    if kind not in ANALYSTS:
        return "No such analyst."
    q = f"{'Ticker: ' + ticker + chr(10) if ticker else ''}Question from Buffet: {question}"
    new = await _loop(db, client, analyst_system(kind), [{"role": "user", "content": q}], CLIENT_TOOLS + [WEB_SEARCH], spend, [], [], None, "medium")
    texts = [b.get("text", "") for m in new if m["role"] == "assistant" for b in m["content"] if b.get("type") == "text"]
    return "\n".join(t for t in texts if t).strip() or "The analyst found nothing useful."


def _history(db: Session, cid: int) -> list:
    rows = db.exec(select(InvChatMessage).where(InvChatMessage.consultation_id == cid).order_by(InvChatMessage.id)).all()
    return [{"role": r.role, "content": json.loads(r.api)} for r in rows]


async def reply(cid: int) -> None:
    """Buffet answers the newest message. Runs in the background; the page polls."""
    state[cid] = "Thinking"
    try:
        with Session(engine) as db:
            c = db.get(InvConsultation, cid)
            key = get_setting(db, "claude_key")
            if not c or not key:
                raise RuntimeError("Connect Claude in Savannah Settings first.")
            hist = _history(db, cid)
            # The snapshot rides in the first message, so it is cached with the conversation.
            hist[0] = {"role": "user", "content": [{"type": "text", "text": "<context>\n" + c.context + "\n</context>"}] + _as_blocks(hist[0]["content"])}
            spend, visuals, steps = Spend(), [], []
            first = {"id": None}

            def save(msg: dict, hidden: bool) -> None:
                row = InvChatMessage(consultation_id=cid, role=msg["role"], api=json.dumps(msg["content"]), shown=not hidden)
                db.add(row)
                db.commit()
                db.refresh(row)
                if not hidden and msg["role"] == "assistant" and first["id"] is None:
                    first["id"] = row.id

            client = anthropic.AsyncAnthropic(api_key=key)
            try:
                await _loop(db, client, buffet_system(), hist, BUFFET_TOOLS + [WEB_SEARCH], spend, visuals, steps, cid, "medium", save)
            finally:
                await client.close()
            if first["id"]:
                row = db.get(InvChatMessage, first["id"])
                row.visuals, row.steps = json.dumps(visuals), json.dumps(steps)
                db.add(row)
            c.spent_usd = round(c.spent_usd + spend.usd, 4)
            c.updated_at, c.error = utcnow(), ""
            db.add(c)
            db.commit()
    except Exception as e:
        log.exception("buffet reply")
        with Session(engine) as db:
            c = db.get(InvConsultation, cid)
            if c:
                c.error = str(e)[:400]
                db.add(c)
                db.commit()
    finally:
        state.pop(cid, None)


def _as_blocks(content) -> list:
    return [{"type": "text", "text": content}] if isinstance(content, str) else list(content)


def _kick(cid: int) -> None:
    t = asyncio.create_task(reply(cid))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


# ---------- closing: the decision draft ----------

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["buy", "add", "trim", "sell", "hold", "pass"]},
        "rationale": {"type": "string"}, "verdict": {"type": "string"},
        "checks": {"type": "array", "items": {"type": "object", "properties": {"rule": {"type": "integer"}, "ok": {"type": "boolean"}, "note": {"type": "string"}},
                                              "required": ["rule", "ok", "note"], "additionalProperties": False}},
        "broken_rules": {"type": "array", "items": {"type": "integer"}},
        "override_reason": {"type": "string"}, "standing": {"type": "boolean"},
    },
    "required": ["action", "rationale", "verdict", "checks", "broken_rules", "override_reason", "standing"], "additionalProperties": False,
}


def _transcript(db: Session, cid: int) -> str:
    out = []
    for m in _history(db, cid):
        for b in _as_blocks(m["content"]):
            if b.get("type") == "text" and b.get("text"):
                out.append(f"{'Felipe' if m['role'] == 'user' else 'Buffet'}: {b['text']}")
    return "\n\n".join(out)


async def draft_decision(db: Session, c: InvConsultation) -> dict:
    key = get_setting(db, "claude_key")
    if not key:
        raise HTTPException(400, "Connect Claude in Savannah Settings first.")
    ic = _skill("ic-memo")
    p = current_principles(db)
    rl = rules(p.text) if p else []
    system = (_body(_skill("buffet")) + "\n\n## Memo playbook (ic-memo, for structure only)\n\n" + _between(ic, "### Step 2", "### Step 3") + """

Now write the Decision for this consultation. Fields:
- action: what Felipe decided to do (pass if he decided not to buy, hold if he keeps it as is).
- rationale: HIS reasoning in his voice ("I ..."), under 80 words. Not yours.
- verdict: your verdict in one or two sentences, starting with Yes, No, Not yet or Hold.
- checks: every principle, by number: ok or not for this move, and a short note.
- broken_rules: the numbers of the principles this move breaks (empty if none).
- override_reason: if any rule is broken, his reason for going ahead, in his words from the chat; empty if he gave none.
- standing: true only if this is a repeating plan (e.g. buying every week).""")
    bg = background(p.text) if p else ""
    prompt = (f"Principles:\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rl, 1))
              + (f"\n\nBackground beliefs (context only, not rules):\n{bg}" if bg else "") + f"\n\nTicker: {c.ticker or '(general)'}; started as: {c.intention}\n\n"
              f"Conversation:\n{_transcript(db, c.id)}")
    client = anthropic.AsyncAnthropic(api_key=key)
    try:
        res = await client.messages.create(model=MODEL, max_tokens=4000, system=system, messages=[{"role": "user", "content": prompt}],
                                           output_config={"effort": "low", "format": {"type": "json_schema", "schema": DRAFT_SCHEMA}})
    finally:
        await client.close()
    spend = Spend()
    spend.add(res.usage)
    c.spent_usd = round(c.spent_usd + spend.usd, 4)
    db.add(c)
    db.commit()
    d = json.loads(next(b.text for b in res.content if b.type == "text"))
    d["broken_rules"] = sorted({n for n in d["broken_rules"] if 0 < n <= len(rl)})
    return d


# ---------- routes ----------


def _consultation_out(db: Session, c: InvConsultation, full: bool) -> dict:
    out = {"id": c.id, "ticker": c.ticker, "security_id": c.security_id, "intention": c.intention, "title": c.title, "status": c.status,
           "decision_id": c.decision_id, "spent_usd": round(c.spent_usd, 2), "created_at": c.created_at.isoformat(),
           "updated_at": c.updated_at.isoformat(), "busy": c.id in state, "step": state.get(c.id, ""), "error": c.error}
    if full:
        msgs = []
        for r in db.exec(select(InvChatMessage).where(InvChatMessage.consultation_id == c.id, InvChatMessage.shown == True)  # noqa: E712
                         .order_by(InvChatMessage.id)).all():
            text = "\n\n".join(b.get("text", "") for b in _as_blocks(json.loads(r.api)) if b.get("type") == "text").strip()
            visuals = json.loads(r.visuals)
            if msgs and msgs[-1]["role"] == r.role == "assistant":  # one turn may span several API messages
                msgs[-1]["text"] = (msgs[-1]["text"] + "\n\n" + text).strip()
                msgs[-1]["visuals"] += visuals
                msgs[-1]["steps"] += json.loads(r.steps)
            elif text or visuals:
                msgs.append({"id": r.id, "role": r.role, "text": text, "visuals": visuals, "steps": json.loads(r.steps), "at": r.created_at.isoformat()})
        out["messages"] = msgs
    return out


class StartBody(BaseModel):
    ticker: str = ""
    intention: str = "general"
    text: str


@router.get("/consultations")
def list_consultations(ticker: str = "", db: Session = Depends(require_login)):
    q = select(InvConsultation)
    if ticker:
        q = q.where(InvConsultation.ticker == ticker.upper())
    return {"consultations": [_consultation_out(db, c, False) for c in db.exec(q.order_by(InvConsultation.updated_at.desc())).all()]}


@router.post("/consultations")
async def start(body: StartBody, db: Session = Depends(require_login)):
    if not body.text.strip():
        raise HTTPException(400, "Tell Buffet what you're thinking.")
    if not get_setting(db, "claude_key"):
        raise HTTPException(400, "Buffet needs Claude. Connect it in Savannah Settings first.")
    ticker = "".join(ch for ch in body.ticker.upper() if ch.isalnum() or ch in ".-")[:12]
    intention = body.intention if body.intention in INTENTIONS else "general"
    sec = db.exec(select(InvSecurity).where(InvSecurity.ticker == ticker)).first() if ticker else None
    if ticker and ticker not in news.held_tickers(db):
        news.watch(db, ticker, "buffet")  # news for ideas you don't own yet
        news._kick()
    title = f"{intention.capitalize()} {ticker}".strip() if intention != "general" else (f"About {ticker}" if ticker else body.text.strip()[:60])
    c = InvConsultation(ticker=ticker, security_id=sec.id if sec else "", intention=intention, title=title, context=snapshot(db, ticker, intention))
    db.add(c)
    db.commit()
    db.refresh(c)
    db.add(InvChatMessage(consultation_id=c.id, role="user", api=json.dumps([{"type": "text", "text": body.text.strip()}])))
    db.commit()
    _kick(c.id)
    return _consultation_out(db, c, True)


@router.get("/consultations/{cid}")
def get_consultation(cid: int, db: Session = Depends(require_login)):
    c = db.get(InvConsultation, cid)
    if not c:
        raise HTTPException(404, "That consultation doesn't exist.")
    return _consultation_out(db, c, True)


class SayBody(BaseModel):
    text: str


@router.post("/consultations/{cid}/messages")
async def say(cid: int, body: SayBody, db: Session = Depends(require_login)):
    c = db.get(InvConsultation, cid)
    if not c:
        raise HTTPException(404, "That consultation doesn't exist.")
    if c.status != "open":
        raise HTTPException(400, "This consultation is closed. Start a new one.")
    if cid in state:
        raise HTTPException(409, "Buffet is still answering.")
    if not body.text.strip():
        raise HTTPException(400, "Write something first.")
    db.add(InvChatMessage(consultation_id=cid, role="user", api=json.dumps([{"type": "text", "text": body.text.strip()}])))
    c.updated_at = utcnow()
    db.add(c)
    db.commit()
    _kick(cid)
    return _consultation_out(db, c, True)


@router.post("/consultations/{cid}/draft")
async def draft(cid: int, db: Session = Depends(require_login)):
    c = db.get(InvConsultation, cid)
    if not c:
        raise HTTPException(404, "That consultation doesn't exist.")
    if cid in state:
        raise HTTPException(409, "Wait for Buffet to finish answering.")
    try:
        return await draft_decision(db, c)
    except anthropic.APIError as e:
        raise HTTPException(502, f"Buffet couldn't write the draft: {e}")


class CloseBody(BaseModel):
    decision_id: int | None = None


@router.post("/consultations/{cid}/close")
def close(cid: int, body: CloseBody, db: Session = Depends(require_login)):
    c = db.get(InvConsultation, cid)
    if not c:
        raise HTTPException(404, "That consultation doesn't exist.")
    if body.decision_id and not db.get(InvDecision, body.decision_id):
        raise HTTPException(400, "That decision doesn't exist.")
    c.status, c.decision_id, c.closed_at, c.updated_at = "closed", body.decision_id, utcnow(), utcnow()
    db.add(c)
    db.commit()
    return _consultation_out(db, c, True)


@router.delete("/consultations/{cid}")
def delete(cid: int, db: Session = Depends(require_login)):
    c = db.get(InvConsultation, cid)
    if not c:
        raise HTTPException(404, "That consultation doesn't exist.")
    if cid in state:
        raise HTTPException(409, "Wait for Buffet to finish answering.")
    for m in db.exec(select(InvChatMessage).where(InvChatMessage.consultation_id == cid)).all():
        db.delete(m)
    db.delete(c)
    db.commit()
    return {"ok": True}


"""Buffet's view of Conviction's data, for the local /buffet skill in Claude Code.

The in-app Horoscope chat (Claude API) is retired. Buffet now runs locally in Claude Code
(.claude/skills/buffet) and reads and writes the app's data through scripts/buffet.py,
which uses these helpers: the snapshot a consultation starts from (principles, portfolio,
decisions, news), free fundamentals and rule metrics from yfinance, and the holding's trades.
"""

import asyncio
from datetime import date, datetime, timedelta, timezone

from sqlmodel import Session, col, select

from . import conviction_fundamentals as fundamentals
from . import conviction_news as news
from .conviction import Book, InvSecurity, InvTxn, settings
from .conviction_decisions import background, current_principles, decisions_for, goals, rules

INTENTIONS = ("buy", "add", "trim", "sell", "hold", "pass", "general")


# ---------- context snapshot ----------


def _ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _money(cents: int | float | None) -> str:
    return "?" if cents is None else f"${cents / 100:,.0f}"


def debt_lines(debts: list[dict], pos: list[dict]) -> list[str]:
    """What Felipe owes, and for a loan backed by a holding, how far its price is from the warning and liquidation prices."""
    if not debts:
        return []
    out = ["", f"## Debts (total {_money(sum(int(d.get('balance_cents') or 0) for d in debts))}; not in the portfolio total)"]
    for d in debts:
        bits = [f"{_money(d.get('balance_cents'))} owed"]
        if d.get("lender"):
            bits.append(f"lender {d['lender']}")
        bits.append(f"rate {d['rate_pct']}%" if d.get("rate_pct") is not None else "rate unknown")
        t = (d.get("collateral_ticker") or "").upper()
        if t:
            qty = d.get("collateral_qty")
            bits.append(f"collateral {qty} {t}" if qty else f"collateral {t} (amount unknown)")
            held = next((x for x in pos if (x["ticker"] or "").upper() == t), None)
            for label in ("warning", "liquidation"):
                at = d.get(f"{label}_price")
                if at:
                    gap = f", {t} is ${held['price']:,.0f}, {(1 - at / held['price']) * 100:.1f}% above it" if held and held["price"] else ""
                    bits.append(f"{label} at ${at:,.0f}{gap}")
                else:
                    bits.append(f"{label} price unknown")
        if d.get("plan"):
            bits.append(f"payoff plan: {d['plan']}")
        out.append(f"- {d.get('name', 'Loan')}: " + "; ".join(bits) + (f" (as of {d['updated_on']})" if d.get("updated_on") else ""))
    return out


def snapshot(db: Session, ticker: str, intention: str) -> str:
    today = date.today()
    p = current_principles(db)
    rl = rules(p.text) if p else []
    book = Book(db, "")
    allpos = book.positions()
    pos = [x for x in allpos if x["value_cents"] >= 100 and not x["is_cash"]]  # holdings: no cash, no dust
    cash = sum(x["value_cents"] for x in allpos if x["is_cash"])  # rule 1 spends it, so Buffet must see it
    total = sum(x["value_cents"] for x in pos) + cash
    lines = [f"Today is {today.isoformat()}.", f"Felipe wants to talk about: {intention}{' ' + ticker if ticker else ''}.", ""]
    lines.append("## Felipe's principles" + (" (none written yet: tell him to write them on the Principles page)" if not rl else ""))
    lines += [f"{i}. {r}" for i, r in enumerate(rl, 1)]
    gl = goals(p.text) if p else ""
    if gl:
        lines += ["", "## Felipe's long-term goals (weigh every move for goal fit; not rules, never check them by number or fail a move on them)", gl]
    bg = background(p.text) if p else ""
    if bg:
        lines += ["", "## Felipe's background beliefs (context for how he thinks; not rules, never check them by number)", bg]
    lines += ["", f"## Portfolio (total {_money(total)}, cash included)"]
    cfg = settings(db)
    reserve = int(cfg.get("cash_reserve_cents") or 0)
    lines.append(f"- Cash: {_money(cash)}, {cash / total * 100 if total else 0:.1f}% of portfolio"
                 + (f"; {_money(reserve)} of it is the spending reserve, so {_money(cash - reserve)} is spare for opportunities" if reserve
                    else ", all of it spare (no spending reserve set)"))
    for x in sorted(pos, key=lambda x: -x["value_cents"]):
        avg = f"${x['avg_cost']:,.2f}" if x["avg_cost"] else "?"
        gain = f"{x['gain_pct']}%" if x["gain_pct"] is not None else "?"
        lines.append(f"- {x['ticker'] or x['name']}: {_money(x['value_cents'])}, {x['weight_pct']:.1f}% of portfolio, avg cost {avg}, gain {gain}")
    lines += debt_lines(cfg.get("debts") or [], pos)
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
    if getattr(divs.index, "tz", None) is not None:  # empty too: yfinance keeps the timezone on no-dividend series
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

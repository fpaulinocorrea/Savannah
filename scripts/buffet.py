"""Buffet's bridge to Conviction's data, for the local Claude Code skills (/buffet and /news-labels).

    uv run python scripts/buffet.py context [TICKER] [INTENTION] [--metrics]
    uv run python scripts/buffet.py fundamentals TICKER
    uv run python scripts/buffet.py news TICKER [--all] [--days N]
    uv run python scripts/buffet.py decide FILE.json        # save a Decision
    uv run python scripts/buffet.py watch TICKER            # add to the news watchlist
    uv run python scripts/buffet.py reserve DOLLARS         # spending money that must stay in cash
    uv run python scripts/buffet.py debts FILE.json         # replace the list of debts
    uv run python scripts/buffet.py news-pending [--limit N] [--recent-days N]
    uv run python scripts/buffet.py news-apply FILE.json    # save news labels

context prints what a consultation starts from: principles, portfolio, decisions, news.
INTENTION is buy, add, trim, sell, hold, pass or general. --metrics adds the rule numbers
(yield, Chowder, FCF growth, distance from highs, P/E history); skip it for crypto and funds.

decide reads {"ticker", "action", "rationale", "verdict", "checks": [{"rule", "ok", "note"}],
"broken_rules": [n], "override_reason", "standing", "decided_on"} and saves it as a Decision
marked "With Buffet".

debts reads [{"name", "balance_cents", "lender", "rate_pct", "collateral_ticker", "collateral_qty",
"warning_price", "liquidation_price", "plan", "updated_on"}]; only name and balance_cents are required.

news-apply reads [{"id", "sentiment", "importance", "reason"}] and never overwrites labels
Felipe set himself.
"""

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException  # noqa: E402
from sqlmodel import Session, func, select  # noqa: E402

from server import conviction as cv  # noqa: E402
from server import conviction_buffet as b  # noqa: E402
from server import conviction_news as news  # noqa: E402
from server.conviction_decisions import DecisionBody, InvDecision, _apply  # noqa: E402
from server.db import engine  # noqa: E402


def out(v) -> None:
    print(json.dumps(v, indent=1, default=str))


def opt(name: str, default: int | None) -> int | None:
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd, args = sys.argv[1], [a for a in sys.argv[2:] if not a.startswith("--") and not a.isdigit()]
    with Session(engine) as db:
        if cmd == "context":
            ticker = args[0].upper() if args else ""
            intention = args[1].lower() if len(args) > 1 else ("buy" if ticker else "general")
            if intention not in b.INTENTIONS:
                sys.exit(f"intention must be one of {', '.join(b.INTENTIONS)}")
            print(b.snapshot(db, ticker, intention))
            if ticker:
                print(f"\n## {ticker} trades and decisions")
                out({"holding": b.tool_holding(db, ticker), "decisions": b.tool_decisions(db, ticker)["decisions"]})
                if "--metrics" in sys.argv:
                    print(f"\n## {ticker} rule metrics")
                    out(asyncio.run(b.tool_rule_metrics(db, ticker)))
        elif cmd == "fundamentals":
            out(asyncio.run(b.tool_fundamentals(args[0])))
        elif cmd == "news":
            out(b.tool_news(db, args[0], "all" if "--all" in sys.argv else "important_up", opt("--days", 180)))
        elif cmd == "decide":
            data = json.loads(Path(args[0]).read_text())
            body = DecisionBody(ticker=data.get("ticker", ""), action=data.get("action", "buy"), rationale=data.get("rationale", ""),
                                verdict=data.get("verdict", ""), checks=data.get("checks", []), broken_rules=data.get("broken_rules", []),
                                override_reason=data.get("override_reason", ""), standing=bool(data.get("standing")),
                                decided_on=date.fromisoformat(data["decided_on"]) if data.get("decided_on") else None, source="consultation")
            d = InvDecision()
            try:
                _apply(db, d, body)
            except HTTPException as e:
                sys.exit(f"Not saved: {e.detail}")
            db.add(d)
            db.commit()
            print(f"Saved decision {d.id}: {d.action} {d.ticker}" + (f" (override of rules {d.broken_rules})" if d.override else ""))
        elif cmd == "watch":
            t = args[0].upper()
            if t in news.held_tickers(db):
                print(f"{t} is held: its news is already collected.")
            else:
                news.watch(db, t, "buffet")
                print(f"{t} is on the watchlist; the app backfills its news on its next run.")
        elif cmd == "reserve":
            dollars = float(sys.argv[2].replace("$", "").replace(",", ""))
            cv.save_settings(db, {"cash_reserve_cents": round(dollars * 100)})
            print(f"Spending reserve set to ${dollars:,.0f}.")
        elif cmd == "debts":
            debts = json.loads(Path(args[0]).read_text())
            if not isinstance(debts, list) or any(not d.get("name") or not isinstance(d.get("balance_cents"), int) for d in debts):
                sys.exit("debts must be a list, each with a name and a whole-number balance_cents")
            cv.save_settings(db, {"debts": debts})
            print(f"Saved {len(debts)} debt(s), {sum(d['balance_cents'] for d in debts) / 100:,.0f} dollars owed.")
        elif cmd == "news-pending":
            items = news.pending(db, opt("--limit", 200), opt("--recent-days", None))
            total = db.exec(select(func.count()).select_from(news.InvNews).where(news.InvNews.importance == "")).one()
            k = news.keys(db)
            out({"waiting_total": total, "todays_pull_done": k.get("last_daily") == news.datetime.now(news.NY).date().isoformat(),
                 "items": [{"id": i.id, "ticker": i.ticker, "date": f"{i.published_at:%Y-%m-%d}", "source": i.source,
                            "headline": i.headline, "summary": i.summary[:400]} for i in items]})
        elif cmd == "news-apply":
            labels = json.loads(Path(args[0]).read_text())
            print(f"Labeled {news.apply_labels(db, labels)} of {len(labels)} items.")
        else:
            sys.exit(__doc__)


main()

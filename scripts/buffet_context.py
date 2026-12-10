"""Print what Buffet sees at the start of a Horoscope consultation, for the Claude Code /buffet skill.

    uv run python scripts/buffet_context.py [TICKER] [INTENTION] [--metrics]

TICKER is optional (general consultation without it). INTENTION is one of buy, add, trim,
sell, hold, pass, general (default: general, or buy when a ticker is given).
--metrics also prints the rule numbers (yield, Chowder, FCF growth, distance from highs,
P/E history) the app's get_rule_metrics tool would return; skip it for crypto and ETFs.
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session  # noqa: E402

from server import conviction_buffet as b  # noqa: E402
from server.db import engine  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
ticker = args[0].upper() if args else ""
intention = args[1].lower() if len(args) > 1 else ("buy" if ticker else "general")
if intention not in b.INTENTIONS:
    sys.exit(f"intention must be one of {', '.join(b.INTENTIONS)}")

with Session(engine) as db:
    print(b.snapshot(db, ticker, intention))
    if ticker:
        print(f"\n## {ticker} trades and decisions (as the app's tools return them)")
        print(json.dumps({"holding": b.tool_holding(db, ticker), "decisions": b.tool_decisions(db, ticker)["decisions"]}, indent=1, default=str))
        if "--metrics" in sys.argv:
            print(f"\n## {ticker} rule metrics")
            print(json.dumps(asyncio.run(b.tool_rule_metrics(db, ticker)), indent=1, default=str))

"""Label news by hand in a spreadsheet: export a CSV with the label columns empty, import it back.

    uv run python -m server.conviction_news_csv export data/exports/news-to-label.csv
    uv run python -m server.conviction_news_csv import data/exports/news-to-label.csv

Export leaves sentiment and importance empty on every row. Import reads them back for the rows
you filled in and marks them as set by you, so nothing (Haiku or Buffet) changes them later.
Rows left empty are skipped. The id column ties each row to its news item: don't change it.
"""

import csv
import sys
from pathlib import Path

from sqlmodel import Session, select

from .conviction_news import IMPORTANCE, SENTIMENTS, InvNews
from .db import engine

COLUMNS = ["id", "date", "ticker", "source", "headline", "summary", "url", "sentiment", "importance"]
HELP = {
    "sentiment": "positive | neutral | negative",
    "importance": "not important | normal | important | imminent threat",
}


def _canon(value: str, allowed: tuple[str, ...]) -> str | None:
    v = value.strip().lower().replace("-", " ").replace("_", " ")
    for a in allowed:
        if v == a.replace("_", " "):
            return a
    return None


def export(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with Session(engine) as db, path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        rows = db.exec(select(InvNews).order_by(InvNews.ticker, InvNews.published_at.desc())).all()
        for i in rows:
            w.writerow([i.id, i.published_at.strftime("%Y-%m-%d"), i.ticker, i.source, i.headline, i.summary, i.url, "", ""])
    return len(rows)


def import_(path: Path) -> dict:
    done = skipped = bad = 0
    problems: list[str] = []
    with Session(engine) as db, path.open(newline="", encoding="utf-8-sig") as f:
        for n, row in enumerate(csv.DictReader(f), 2):
            s_raw, i_raw = (row.get("sentiment") or "").strip(), (row.get("importance") or "").strip()
            if not s_raw and not i_raw:
                skipped += 1
                continue
            item = db.get(InvNews, int(row["id"])) if (row.get("id") or "").isdigit() else None
            s = _canon(s_raw, SENTIMENTS) if s_raw else None
            imp = _canon(i_raw, IMPORTANCE) if i_raw else None
            if not item or (s_raw and not s) or (i_raw and not imp):
                bad += 1
                if len(problems) < 10:
                    problems.append(f"line {n}: id {row.get('id')!r} sentiment {s_raw!r} importance {i_raw!r}")
                continue
            if s:
                item.sentiment, item.sentiment_by = s, "you"
            if imp:
                item.importance, item.importance_by = imp, "you"
            item.reason = item.reason if item.importance_by != "you" else "Labeled by you"
            db.add(item)
            done += 1
        db.commit()
    return {"labeled": done, "left_empty": skipped, "not_understood": bad, "examples": problems}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("export", "import"):
        raise SystemExit(__doc__)
    p = Path(sys.argv[2])
    if sys.argv[1] == "export":
        print(f"Wrote {export(p)} news items to {p}. Fill in: sentiment ({HELP['sentiment']}), importance ({HELP['importance']}).")
    else:
        print(import_(p))

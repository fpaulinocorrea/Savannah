"""Relabel Conviction's old news as Buffet, spending as few tokens as possible.

The ~137k items labeled by Haiku in isolation are re-judged against Felipe's principles in
three tiers, each batch in its own fresh `claude -p` run (no tools, no history), so nothing
piles up in one long conversation:

  tier 0  no tokens   normal / not important items whose headline hits no principle trigger
                      keep their label: Buffet's lens can't change price recaps and lists.
  tier 1  screen      normal / not important items whose headline hits a trigger (dividend,
                      fraud, guidance, CEO, ...): Haiku at low effort labels them with Buffet's
                      lens. What it calls not important is saved as is; anything higher goes on.
  tier 2  review      everything labeled important or worse, plus what tier 1 flagged: Sonnet
                      at medium effort, headline and summary, same-story items judged once.

    uv run python scripts/news_relabel.py plan
    uv run python scripts/news_relabel.py test [--n 200] [--n0 100]
    uv run python scripts/news_relabel.py screen [--limit N]
    uv run python scripts/news_relabel.py review [--limit N]

Newest first; progress is saved after every batch in data/relabel/state.json, so any run can be
stopped and resumed. Labels Felipe set himself, and ones Buffet already set, are never touched.
"""

import json
import random
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlmodel import Session, col, select  # noqa: E402

from server import conviction_news as news  # noqa: E402
from server.conviction import Book  # noqa: E402
from server.conviction_decisions import current_principles, rules  # noqa: E402
from server.db import engine  # noqa: E402

STATE = ROOT / "data" / "relabel" / "state.json"
SCREEN = {"model": "haiku", "effort": "low", "batch": 150}
REVIEW = {"model": "sonnet", "effort": "medium", "batch": 120}
WORKERS = 4
TRIGGER = re.compile(
    r"dividend|payout|distribution|\bcut|suspend|restat|fraud|auditor|account(ing)? (issue|irregular)|resign|step(s|ping)? down|"
    r"ousted|fired|probe|investigat|lawsuit|class action|\bsec\b|doj|subpoena|guidance|outlook|forecast|earnings|results|quarter|"
    r"\bq[1-4]\b|revenue|acqui|merger|takeover|spin.?off|buyback|repurchase|\bban\b|export|tariff|antitrust|regulat|ceo|cfo|chairman|"
    r"bankrupt|default|debt|downgrade|delist|material weakness|10-q|10-k|8-k|recall|breach|hack|strike|layoff|restructur|impair|write.?down|"
    r"scandal|misconduct|conduct|ethic|allegation|whistleblow|board|governance|\bbeat|\bmiss|deal|contract|financing|billion",
    re.I)
IMP = {"N": "not_important", "M": "normal", "I": "important", "T": "imminent_threat"}
SENT = {"+": "positive", "0": "neutral", "-": "negative"}


# ---------- what to send ----------


def lens() -> str:
    """The system prompt: Felipe's rules, his portfolio, and the labeling guide. Identical across batches, so it caches."""
    with Session(engine) as db:
        p = current_principles(db)
        rl = rules(p.text) if p else []
        pos = [x for x in Book(db, "").positions() if x["value_cents"] >= 100 and not x["is_cash"]]
    total = sum(x["value_cents"] for x in pos) or 1
    port = ", ".join(f"{x['ticker'] or x['name']} {x['value_cents'] / total * 100:.0f}%" for x in sorted(pos, key=lambda x: -x["value_cents"]))
    guide = (ROOT / ".claude" / "skills" / "news-labels" / "SKILL.md").read_text()
    lensing = guide[guide.index("Things that matter more"):guide.index("## 2. Labels")].strip()
    labels = guide[guide.index("Importance:"):guide.index("`reason`")].strip()
    head = ("You are Buffet, a strict long-term investor, labeling old news for Felipe's portfolio. Judge each item through his own rules "
            "and holdings, not in isolation.\n\n## Felipe's rules\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rl, 1))
            + f"\n\n## Portfolio by weight\n{port}\n\n## {lensing}\n\n## Labels\n{labels}")
    return head + """

## Your task: label
Items come one per line: `id|TICKER|date|source|headline|summary`. Reply with one line per item and nothing else:
`id IMP SENT reason`
IMP: N not_important, M normal, I important, T imminent_threat. SENT: + positive, 0 neutral, - negative.
reason only for I and T (at most 15 words; name the rule number when one is at stake); for N and M stop after SENT.
Several items about the same event for the same ticker may share one line: `id1,id2,id3 IMP SENT reason`."""


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("|", "/")).strip()


def row(i) -> str:
    return f"{i.id}|{i.ticker}|{i.published_at:%Y-%m-%d}|{_clean(i.source)}|{_clean(i.headline)}|{_clean(i.summary)[:300]}"


def ask(system_file: Path, cfg: dict, text: str) -> tuple[str, dict]:
    """One fresh, tool-less Claude Code run. Returns (reply, usage)."""
    cmd = ["claude", "-p", "--model", cfg["model"], "--effort", cfg["effort"], "--system-prompt-file", str(system_file),
           "--tools", "", "--strict-mcp-config", "--no-session-persistence", "--output-format", "json"]
    for attempt in range(3):
        r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=600, cwd="/tmp")
        try:
            d = json.loads(r.stdout)
            if not d.get("is_error"):
                u = d.get("usage") or {}
                return d.get("result") or "", {"in": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                                               "cached": u.get("cache_read_input_tokens", 0), "out": u.get("output_tokens", 0),
                                               "usd": d.get("total_cost_usd") or 0}
        except ValueError:
            pass
        time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"claude -p failed: {r.stderr[-300:] or r.stdout[-300:]}")


def parse_review(text: str, ids: set[int]) -> dict[int, dict]:
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([\d,\s]+?)\s+([NMIT])\s+([+0-])\s*(.*)$", line.strip())
        if not m:
            continue
        for t in re.findall(r"\d+", m.group(1)):
            if int(t) in ids:
                out[int(t)] = {"id": int(t), "importance": IMP[m.group(2)], "sentiment": SENT[m.group(3)], "reason": m.group(4).strip()[:200]}
    return out


# ---------- tiers ----------


def load_state() -> dict:
    s = json.loads(STATE.read_text()) if STATE.exists() else {}
    for k in ("screened", "flagged", "reviewed"):
        s.setdefault(k, [])
    s.setdefault("usage", {})
    return s


def save_state(s: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s))


def add_usage(s: dict, tier: str, u: dict) -> None:
    t = s["usage"].setdefault(tier, {"in": 0, "cached": 0, "out": 0, "usd": 0, "runs": 0})
    for k in ("in", "cached", "out", "usd"):
        t[k] += u[k]
    t["runs"] += 1


def tiers(db: Session) -> tuple[list, list, list]:
    """(tier 0 ids, tier 1 items, tier 2 items), newest first. Only Haiku's old labels are candidates."""
    rows = db.exec(select(news.InvNews).where(news.InvNews.importance_by == "ai")
                   .order_by(col(news.InvNews.published_at).desc(), col(news.InvNews.id).desc())).all()
    t0, t1, t2 = [], [], []
    for i in rows:
        if i.importance in ("important", "imminent_threat"):
            t2.append(i)
        elif TRIGGER.search(i.headline or ""):
            t1.append(i)
        else:
            t0.append(i.id)
    return t0, t1, t2


def batches(items: list, n: int) -> list[list]:
    return [items[k:k + n] for k in range(0, len(items), n)]


def run_screen(items: list, s: dict, persist: bool = True, tier: str = "screen") -> set[int]:
    """Haiku labels each item with Buffet's lens. Not important is saved; normal and up is returned for Buffet's review."""
    sysf = STATE.parent / "lens.txt"
    sysf.parent.mkdir(parents=True, exist_ok=True)
    sysf.write_text(lens())
    flagged: set[int] = set()

    def one(chunk):
        reply, u = ask(sysf, SCREEN, "\n".join(row(i) for i in chunk))
        return chunk, parse_review(reply, {i.id for i in chunk}), u

    with ThreadPoolExecutor(WORKERS) as ex:
        for n, (chunk, got, u) in enumerate(ex.map(one, batches(items, SCREEN["batch"])), 1):
            up = {k for k, v in got.items() if v["importance"] != "not_important"} | ({i.id for i in chunk} - set(got))  # unparsed: let Buffet see it
            flagged |= up
            add_usage(s, tier, u)
            if persist:
                with Session(engine) as db:
                    news.apply_labels(db, [v for k, v in got.items() if k not in up], who="ai")
                s["screened"] += [i.id for i in chunk]
                s["flagged"] += sorted(up)
                save_state(s)
            print(f"  screen batch {n}: {len(chunk)} items, {len(up)} to Buffet, {u['in'] + u['cached']} in / {u['out']} out", flush=True)
    return flagged


def run_review(items: list, s: dict, persist: bool = True, tier: str = "review") -> dict[int, dict]:
    sysf = STATE.parent / "lens.txt"
    sysf.parent.mkdir(parents=True, exist_ok=True)
    sysf.write_text(lens())
    items = sorted(items, key=lambda i: (i.ticker, i.published_at.date(), i.id))  # same-story items sit together
    labels: dict[int, dict] = {}

    def one(chunk):
        reply, u = ask(sysf, REVIEW, "\n".join(row(i) for i in chunk))
        return chunk, parse_review(reply, {i.id for i in chunk}), u

    with ThreadPoolExecutor(WORKERS) as ex:
        for n, (chunk, got, u) in enumerate(ex.map(one, batches(items, REVIEW["batch"])), 1):
            labels.update(got)
            add_usage(s, tier, u)
            if persist:
                with Session(engine) as db:
                    news.apply_labels(db, list(got.values()))
                s["reviewed"] += sorted(got)
                save_state(s)
            print(f"  review batch {n}: {len(chunk)} items, {len(got)} labeled, {u['in'] + u['cached']} in / {u['out']} out", flush=True)
    return labels


# ---------- commands ----------


def opt(name: str, default: int | None) -> int | None:
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    s = load_state()
    with Session(engine) as db:
        t0, t1, t2 = tiers(db)
        if cmd == "plan":
            done1, done2 = set(s["screened"]), set(s["reviewed"])
            flagged_left = [i for i in set(s["flagged"]) - done2]
            print(json.dumps({"tier0_keep": len(t0), "tier1_screen_left": sum(i.id not in done1 for i in t1),
                              "tier2_review_left": sum(i.id not in done2 for i in t2) + len(flagged_left),
                              "flagged_so_far": len(set(s["flagged"])), "reviewed_so_far": len(done2), "usage": s["usage"]}, indent=1))
        elif cmd == "screen":
            done = set(s["screened"])
            todo = [i for i in t1 if i.id not in done][: opt("--limit", None)]
            print(f"Screening {len(todo)} headlines")
            run_screen(todo, s)
        elif cmd == "review":
            done = set(s["reviewed"])
            flagged = set(s["flagged"]) - done
            extra = list(db.exec(select(news.InvNews).where(col(news.InvNews.id).in_(flagged), news.InvNews.importance_by == "ai")).all()) if flagged else []
            todo = (extra + [i for i in t2 if i.id not in done])[: opt("--limit", None)]
            print(f"Reviewing {len(todo)} items")
            run_review(todo, s)
        elif cmd == "test":
            random.seed(42)
            n, n0 = opt("--n", 200), opt("--n0", 100)
            sample1 = random.sample(t1, min(n, len(t1)))
            sample0 = [db.get(news.InvNews, k) for k in random.sample(t0, min(n0, len(t0)))]
            dry: dict = {"usage": {}}
            t_start = time.time()
            print(f"Test: {len(sample1)} tier-1 items (screen vs Buffet) and {len(sample0)} tier-0 items (Buffet only). Nothing is saved.")
            flagged = run_screen(sample1, dry, persist=False, tier="screen")
            cache = STATE.parent / "test-buffet.json"
            if "--reuse" in sys.argv and cache.exists():  # judge a new screen against the same Buffet labels
                c = json.loads(cache.read_text())
                buff1, buff0 = ({int(k): v for k, v in c[x].items()} for x in ("t1", "t0"))
            else:
                buff1 = run_review(sample1, dry, persist=False, tier="review_tier1")
                buff0 = run_review(sample0, dry, persist=False, tier="review_tier0")
                cache.write_text(json.dumps({"t1": buff1, "t0": buff0}))
            hot1 = {k for k, v in buff1.items() if v["importance"] in ("important", "imminent_threat")}
            hot0 = {k for k, v in buff0.items() if v["importance"] in ("important", "imminent_threat")}
            caught = hot1 & flagged
            old = {i.id: i.importance for i in sample1 + sample0}
            changed = sum(1 for k, v in {**buff1, **buff0}.items() if v["importance"] != old.get(k))
            res = {"tier1_sample": len(sample1), "screen_flagged": len(flagged), "buffet_important_up": len(hot1), "screen_caught": len(caught),
                   "recall": round(len(caught) / len(hot1), 3) if hot1 else None, "buffet_labeled_tier1": len(buff1),
                   "tier0_sample": len(sample0), "tier0_buffet_important_up": len(hot0), "buffet_labeled_tier0": len(buff0),
                   "labels_changed_vs_haiku": changed,
                   "minutes": round((time.time() - t_start) / 60, 1), "usage": dry["usage"],
                   "missed": [{"id": k, "importance": buff1[k]["importance"], "reason": buff1[k]["reason"],
                               "headline": next(i.headline for i in sample1 if i.id == k)} for k in sorted(hot1 - flagged)],
                   "tier0_hot": [{"id": k, "reason": buff0[k]["reason"], "headline": next(i.headline for i in sample0 if i.id == k)} for k in sorted(hot0)]}
            (STATE.parent / "test-result.json").write_text(json.dumps(res, indent=1))
            print(json.dumps(res, indent=1))
        else:
            sys.exit(__doc__)


main()

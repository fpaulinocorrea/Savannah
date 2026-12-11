"""Bring the history kept in Snowball Analytics into Conviction, once, without duplicates.

Snowball's per-portfolio CSV exports (imports/snowball/*.csv) go back further than Plaid:
Merrill Edge from April 2025, the Vanguard 401(k) from May 2025, Coinbase and the BTC cold
wallet from 2022. Plaid stays the source of truth for whatever it already has; this only
fills in what Plaid can't see.

What Snowball gets wrong, and how it lands here instead:
- The Merrill Edge -> Schwab move (ACAT, 2026-03-11) was a transfer, not a sale. Snowball
  re-"buys" every position at that day's price with a matching "<TICKER> transfer adjustment"
  cash deposit, which resets cost basis and holding period. Here Merrill's shares leave as
  transfers (no money changes hands) and arrive at Schwab through Plaid's own transfer rows.
- Rows Snowball invents to make its balances add up ("Automatically generated transaction to
  adjust balance", "Reimbursement from deferred transactions", "Zero Out Negative Cash",
  "... transfer adjustment") are not real money and are left out. For crypto, where there is
  no Plaid, the balance fixes are kept as transfers (shares only) so holdings match.
- The BTC cold wallet portfolio repeats many Coinbase buys: each buy counts once (at
  Coinbase); its copy in the wallet becomes a transfer from Coinbase to the wallet.

Imported rows have ids starting "sb:". Running the import again replaces them, so it never
doubles anything.
"""

from __future__ import annotations

import csv
import hashlib
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import httpx
from sqlmodel import Session, select

from .conviction import InvAccount, InvHolding, InvLink, InvPrice, InvSecurity, InvTxn

log = logging.getLogger("savannah.conviction.snowball")

FOLDER = Path(__file__).resolve().parent.parent / "imports" / "snowball"
ITEM = "snowball"  # item_id of the accounts that came from Snowball (no Plaid sign-in behind them)
MERRILL, COINBASE, WALLET = "sb:merrill", "sb:coinbase", "sb:btc-wallet"
ACCOUNTS = {
    MERRILL: dict(name="Merrill Edge", institution="", type="investment", subtype="brokerage, moved to Schwab"),
    COINBASE: dict(name="Coinbase", institution="", type="investment", subtype="crypto exchange"),
    WALLET: dict(name="BTC cold wallet", institution="", type="investment", subtype="crypto wallet"),
}
ACAT_DAY = date(2026, 3, 11)
SCHWAB_FIRST_DAY = date(2026, 2, 19)  # first trade placed at Schwab
MERRILL_MARKS = ("MERRILL", "PAY DATE", "CLIENT ENTERED", "DIVIDEND_REINVESTMENT", "ACTUAL PRICES", "SALE PRICE")
INTERNAL = "internal transfer"  # between your own Coinbase and cold wallet: coins move with their cost
NOISE = ("Automatically generated transaction to adjust", "Reimbursement from deferred transactions", "Zero Out Negative Cash")

# Securities Plaid doesn't know (sold before Plaid's history, or crypto). Snowball symbol -> (ticker, name, kind)
KNOWN = {
    "VOO": ("VOO", "Vanguard S&P 500 ETF", "etf"),
    "UNH": ("UNH", "UnitedHealth Group Inc", "equity"),
    "NVO": ("NVO", "Novo Nordisk A/S ADR", "equity"),
    "CRM": ("CRM", "Salesforce Inc", "equity"),
    "TSLA": ("TSLA", "Tesla Inc", "equity"),
    "VPMAX": ("VPMAX", "Vanguard PRIMECAP Fund Admiral", "mutual fund"),
    "VMRXX": ("VMRXX", "Vanguard Cash Reserves Federal Money Market", "mutual fund"),
    "BTC-USD": ("BTC", "Bitcoin", "cryptocurrency"),
    "ETH-USD": ("ETH", "Ethereum", "cryptocurrency"),
    "ADA-USD": ("ADA", "Cardano", "cryptocurrency"),
    "SOL-USD": ("SOL", "Solana", "cryptocurrency"),
    "USDC-USD": ("USDC", "USD Coin", "cryptocurrency"),
}
# The 401(k)'s two funds have no ticker: Snowball calls them by fund number, Plaid by name.
FUND_NUMBER = {"7745": "Target Retire 2060 Tr", "7518": "Instl 500 Index Trust"}


@dataclass
class Row:
    portfolio: str
    event: str
    day: date
    symbol: str
    price: float
    qty: float
    fee: float
    note: str
    raw: tuple
    n: int = 0  # how many identical rows came before it in the same file

    @property
    def key(self) -> str:
        h = hashlib.sha1("|".join((self.portfolio, *self.raw, str(self.n))).encode()).hexdigest()[:20]
        return f"sb:{h}"


@dataclass
class Report:
    imported: dict = field(default_factory=lambda: defaultdict(int))
    skipped: dict = field(default_factory=lambda: defaultdict(int))
    already_in_plaid: dict = field(default_factory=lambda: defaultdict(int))
    added_to_plaid_accounts: list = field(default_factory=list)
    merrill_opening: dict = field(default_factory=dict)
    acat: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)
    holdings: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {k: (dict(v) if isinstance(v, defaultdict) else v) for k, v in self.__dict__.items()}


def _read(path: Path) -> list[Row]:
    rows, seen = [], defaultdict(int)
    for r in csv.DictReader(path.open(newline="", encoding="utf-8")):
        raw = tuple(r[k] or "" for k in ("Event", "Date", "Symbol", "Price", "Quantity", "FeeTax", "Note"))
        seen[raw] += 1
        rows.append(Row(path.stem, r["Event"], date.fromisoformat(r["Date"][:10]), r["Symbol"], float(r["Price"] or 0), float(r["Quantity"] or 0),
                        float(r["FeeTax"] or 0), r["Note"] or "", raw, seen[raw] - 1))
    return rows


def _clean(note: str) -> str:
    """Merrill's descriptions carry order-routing boilerplate: keep the security's name."""
    for cut in (" CLIENT ENTERED", " ACTUAL PRICES", " SALE PRICE", " PAY DATE"):
        if cut in note:
            note = note.split(cut)[0]
    return note.strip()


def _noise(r: Row) -> bool:
    return r.note.startswith(NOISE) or r.note.endswith("transfer adjustment") or r.note.startswith("Fund to Fund")


class Importer:
    def __init__(self, db: Session, folder: Path = FOLDER):
        self.db, self.folder, self.rep = db, folder, Report()
        self.out: list[InvTxn] = []
        links = {lk.item_id: lk.institution for lk in db.exec(select(InvLink)).all()}
        plaid_accts = [a for a in db.exec(select(InvAccount)).all() if a.item_id in links]
        self.schwab = next((a for a in plaid_accts if "schwab" in links[a.item_id].lower() and a.subtype == "brokerage"), None)
        self.k401 = next((a for a in plaid_accts if a.subtype == "401k"), None)
        self.secs = {s.id: s for s in db.exec(select(InvSecurity)).all()}
        self.by_ticker = {s.ticker: s.id for s in self.secs.values() if s.ticker and not s.id.startswith("sb:")}
        self.by_name = {s.name: s.id for s in self.secs.values() if s.name and not s.ticker}
        self.plaid = [t for t in db.exec(select(InvTxn)).all() if not t.id.startswith("sb:")]

    # ---------- helpers

    def sec(self, symbol: str) -> str:
        if symbol in FUND_NUMBER and FUND_NUMBER[symbol] in self.by_name:
            return self.by_name[FUND_NUMBER[symbol]]
        ticker, name, kind = KNOWN.get(symbol, (symbol, symbol, "equity"))
        if ticker in self.by_ticker:
            return self.by_ticker[ticker]
        sid = f"sb:{ticker}"
        if sid not in self.secs:
            s = InvSecurity(id=sid, ticker=ticker, name=name, type=kind, is_cash=ticker == "USDC")
            self.db.add(s)
            self.secs[sid] = s
        return sid

    def add(self, r: Row, account: str, type_: str, subtype: str, *, security: str = "", qty: float = 0, price: float = 0,
            cents: int = 0, fee_cents: int = 0, name: str = "", suffix: str = "") -> None:
        self.out.append(InvTxn(id=r.key + suffix, account_id=account, security_id=security, date=r.day, name=(name or _clean(r.note))[:200],
                               type=type_, subtype=subtype, quantity=qty, price=price, amount_cents=cents, fees_cents=fee_cents))
        self.rep.imported[f"{account} {type_}/{subtype}"] += 1

    def trade(self, r: Row, account: str, name: str = "") -> None:
        sid, fee = self.sec(r.symbol), round(r.fee * 100)
        if r.event == "BUY":
            self.add(r, account, "buy", "buy", security=sid, qty=r.qty, price=r.price, cents=round(r.qty * r.price * 100) + fee, fee_cents=fee, name=name)
        else:
            self.add(r, account, "sell", "sell", security=sid, qty=-r.qty, price=r.price, cents=-(round(r.qty * r.price * 100) - fee), fee_cents=fee, name=name)

    def dividend(self, r: Row, account: str) -> None:
        sid = self.sec(r.symbol)
        self.add(r, account, "cash", "dividend", security=sid, price=1, cents=-round(r.qty * 100))
        if r.fee:
            self.add(r, account, "cash", "withdrawal", security=sid, price=1, cents=round(r.fee * 100), name=f"{r.symbol} dividend: tax withheld", suffix=":tax")

    def in_plaid(self, account: InvAccount | None, r: Row) -> bool:
        """Is this Snowball row one Plaid already brought in (same thing, within a few days)?"""
        if not account:
            return False
        cash_like = r.symbol == "USD" or r.symbol.startswith("SCHFDX")  # Schwab's sweep: Snowball books its interest as a "dividend"
        sid = "" if cash_like else self.sec(r.symbol)
        for t in self.plaid:
            if t.account_id != account.id or abs((t.date - r.day).days) > 4:
                continue
            if r.event in ("BUY", "SELL"):
                if t.security_id == sid and t.type in ("buy", "sell", "transfer") and abs(abs(t.quantity) - abs(r.qty)) < 0.002:
                    return True
            elif r.event == "DIVIDEND" and cash_like:
                if t.type == "cash" and abs(abs(t.amount_cents) - round(r.qty * 100)) <= 1:
                    return True
            elif r.event == "DIVIDEND":
                if t.security_id == sid and abs(-t.amount_cents - round(r.qty * 100)) <= 2:
                    return True
            elif r.event in ("CASH_IN", "CASH_OUT", "CASH_EXPENSE", "FEE"):
                cents = round((abs(r.qty * (r.price or 1)) + r.fee) * 100) if r.event == "FEE" else round(abs(r.qty) * 100)
                if (r.event != "FEE" or t.type == "fee") and abs(abs(t.amount_cents) - cents) <= 1:
                    return True
        return False

    # ---------- the brokerage: Merrill until the move, Schwab after

    def brokerage(self) -> None:
        rows = []
        for f in ("merrill-edge.csv", "charles-schwab.csv"):
            if (self.folder / f).exists():
                rows += _read(self.folder / f)
        merrill, schwab = [], []
        for r in rows:
            at_merrill = r.portfolio == "merrill-edge" or r.day < SCHWAB_FIRST_DAY or any(m in r.note.upper() for m in MERRILL_MARKS)
            (merrill if at_merrill else schwab).append(r)

        # What Plaid says moved from Merrill to Schwab on the ACAT day.
        acat: dict[str, float] = defaultdict(float)
        if self.schwab:
            for t in self.plaid:
                if t.account_id == self.schwab.id and t.date == ACAT_DAY and t.type == "transfer" and t.quantity > 0 and t.security_id:
                    acat[t.security_id] += t.quantity

        # Merrill: real trades and dividends only.
        held: dict[str, float] = defaultdict(float)
        first = min((r.day for r in merrill), default=ACAT_DAY)
        for r in sorted(merrill, key=lambda r: r.day):
            if _noise(r):
                self.rep.skipped["merrill: Snowball balancing entry"] += 1
            elif r.event in ("BUY", "SELL"):
                self.trade(r, MERRILL)
                held[self.sec(r.symbol)] += r.qty if r.event == "BUY" else -r.qty
            elif r.event == "DIVIDEND":
                self.dividend(r, MERRILL)
            elif r.event == "CASH_EXPENSE":
                self.add(r, MERRILL, "fee", "account fee", price=1, cents=round(r.qty * 100))
            else:
                self.rep.skipped[f"merrill: {r.event} {r.note[:40]}"] += 1

        # Shares Merrill already held when Snowball's history starts, so that what's left on the
        # ACAT day is exactly what arrived at Schwab. Then the ACAT itself: shares out, no money.
        for sid in sorted(set(held) | set(acat)):
            opening = acat.get(sid, 0) - held.get(sid, 0)
            tick = self.secs[sid].ticker or self.secs[sid].name
            if opening < -0.001:
                # Merrill held more than reached Schwab (fractional DRIP shares, or shares Snowball never saw leave).
                # No price or proceeds are known, so this is a move out, not a made-up sale.
                left = round(-opening, 6)
                frac = left < 1
                r = Row("merrill-edge", "LEFT", ACAT_DAY, tick, 0, left, 0, "", ("left", sid), 0)
                self.add(r, MERRILL, "transfer", "transfer", security=sid, qty=-left,
                         name="Fractional share not moved by the ACAT (Merrill usually pays it out in cash)" if frac else
                         "Left Merrill without a record in Snowball (not part of the ACAT to Schwab)")
                self.rep.problems.append(f"Merrill {tick}: {left:g} shares held at Merrill did not move to Schwab and Snowball has no sale for them")
            elif opening > 0.001:
                r = Row("merrill-edge", "OPEN", first, tick, 0, opening, 0, "", ("open", sid), 0)
                self.add(r, MERRILL, "transfer", "transfer", security=sid, qty=round(opening, 6),
                         name=f"Held at Merrill before {first:%b %-d, %Y} (where Snowball's history starts)")
                self.rep.merrill_opening[tick] = round(opening, 6)
            if acat.get(sid):
                r = Row("merrill-edge", "ACAT", ACAT_DAY, tick, 0, acat[sid], 0, "", ("acat", sid), 0)
                self.add(r, MERRILL, "transfer", "transfer", security=sid, qty=-acat[sid],
                         name="Moved to Schwab (ACAT): a transfer, not a sale. Cost basis and holding period carry over.")
                self.rep.acat[tick] = acat[sid]

        # Schwab: Plaid has it all since the account opened. Snowball's version of the ACAT
        # (a purchase at market price plus cash to pay for it) is the wrong part; leave it out.
        acat_tickers = {self.secs[s].ticker: q for s, q in acat.items()}
        for r in schwab:
            if r.event == "BUY" and r.day == ACAT_DAY and abs(acat_tickers.get(r.symbol, -1) - r.qty) < 0.001:
                self.rep.skipped["schwab: ACAT shown by Snowball as a purchase"] += 1
            elif _noise(r) or r.event.startswith("CUSTOM_HOLDING") or r.event == "SPLIT":
                self.rep.skipped["schwab: Snowball balancing entry"] += 1
            elif self.in_plaid(self.schwab, r):
                self.rep.already_in_plaid["schwab"] += 1
            else:
                self._missing(r, self.schwab)

    def _missing(self, r: Row, account: InvAccount | None) -> None:
        """A real row Plaid doesn't have: bring it in, and say so."""
        if not account:
            self.rep.problems.append(f"No Plaid account for {r.portfolio} row {r.day} {r.event} {r.symbol}")
            return
        if r.event in ("BUY", "SELL"):
            self.trade(r, account.id)
        elif r.event == "DIVIDEND":
            self.dividend(r, account.id)
        elif r.event in ("CASH_EXPENSE", "FEE"):
            self.add(r, account.id, "fee", "miscellaneous fee", security=self.sec(r.symbol) if r.symbol != "USD" else "", price=r.price,
                     cents=round(abs(r.qty * (r.price or 1)) * 100 + r.fee * 100))
        elif r.event in ("CASH_IN", "CASH_OUT"):
            self.add(r, account.id, "cash", "deposit" if r.event == "CASH_IN" else "withdrawal", price=1,
                     cents=-round(r.qty * 100) if r.event == "CASH_IN" else round(r.qty * 100))
        else:
            self.rep.skipped[f"{r.portfolio}: {r.event}"] += 1
            return
        self.rep.added_to_plaid_accounts.append(f"{account.name}: {r.day} {r.event} {r.symbol} {r.qty:g} @ {r.price:g} ({r.note[:50]})")

    # ---------- the 401(k): Snowball has it from May 2025, Plaid only since Sep 2026

    def k401_rows(self) -> None:
        path = self.folder / "401k-vanguard.csv"
        if not path.exists():
            return
        start = min((t.date for t in self.plaid if self.k401 and t.account_id == self.k401.id), default=date.max)
        for r in _read(path):
            if r.event.startswith("CUSTOM_HOLDING") or _noise(r) or r.event in ("CASH_IN", "CASH_OUT"):
                self.rep.skipped["401k: Snowball balancing entry or fund price"] += 1
            elif r.day >= start - timedelta(days=4) and self.in_plaid(self.k401, r):
                self.rep.already_in_plaid["401k"] += 1
            elif not self.k401:
                self.rep.problems.append("No Plaid 401(k) account to put the 401(k) history in")
                return
            elif r.event == "FEE":
                self.add(r, self.k401.id, "fee", "miscellaneous fee", security=self.sec(r.symbol), qty=-r.qty if r.qty else 0, price=r.price,
                         cents=round(abs(r.qty * r.price) * 100 + r.fee * 100) if r.price else round(r.fee * 100))
            elif r.event == "BUY" and r.symbol == "VMRXX" and r.note.startswith("Daily Accrual Dividends"):
                self.add(r, self.k401.id, "cash", "dividend", security=self.sec(r.symbol), price=1, cents=-round(r.qty * r.price * 100))
            elif r.event == "BUY" and r.note == "Fee":
                self.add(r, self.k401.id, "fee", "miscellaneous fee", security=self.sec(r.symbol), qty=-r.qty, price=r.price, cents=round(r.qty * r.price * 100))
            elif r.event == "BUY":
                # Payroll and loan-repayment money going into a fund: the same "transfer" Plaid uses.
                self.add(r, self.k401.id, "transfer", "transfer", security=self.sec(r.symbol), qty=r.qty, price=r.price, cents=-round(r.qty * r.price * 100))
            else:
                self.rep.skipped[f"401k: {r.event}"] += 1

    # ---------- crypto: Coinbase and the cold wallet, until Coinbase connects through Plaid

    def crypto(self) -> None:
        """Every coin bought counts once, at what was paid. Coins moved between Coinbase and the cold
        wallet are internal transfers: they carry the cost they were bought at, never that day's price."""
        cb = _read(self.folder / "coinbase.csv") if (self.folder / "coinbase.csv").exists() else []
        wallet = _read(self.folder / "btc.csv") if (self.folder / "btc.csv").exists() else []
        # Snowball's wallet portfolio repeats the Coinbase buys (same day and amount, sometimes another
        # price): those are coins bought at Coinbase and kept in the wallet.
        bought: dict[tuple, list[Row]] = defaultdict(list)
        for r in cb:
            if r.event == "BUY" and not r.note.startswith("Automatically generated"):
                bought[(r.day, r.symbol, round(r.qty, 8))].append(r)
        wallet_sends = [(r.day, r.symbol, r.qty) for r in wallet if r.event == "SELL"]
        reported: dict[str, float] = {}  # what Coinbase said each coin's balance was when Snowball last synced
        for r in cb:
            sid = self.sec(r.symbol) if r.symbol != "USD" else ""
            if r.event in ("BUY", "SELL") and r.note.startswith("Automatically generated transaction to adjust"):
                m = re.search(r"reported by broker \(([-\d.eE]+) shares\)", r.note)
                if m:
                    reported[r.symbol] = float(m[1])
                if r.qty > 0:  # coins already there when Snowball connected, at Snowball's price that day
                    self.add(r, COINBASE, "transfer", "transfer", security=sid, qty=r.qty, price=r.price,
                             name=f"Balance when Snowball connected ({r.qty:g} {self.secs[sid].ticker})")
                else:  # Snowball's guess at coins in the wallet: the wallet's own rows say it properly
                    self.rep.skipped["coinbase: Snowball balance fix (wallet moves replace it)"] += 1
            elif r.event == "BUY" and r.note.startswith(("Receive", "Received")):
                from_wallet = any(d == r.day and sym == r.symbol and abs(q - r.qty) < 0.0001 for d, sym, q in wallet_sends)
                if from_wallet:
                    self.add(r, COINBASE, "transfer", INTERNAL, security=sid, qty=r.qty, name="From the cold wallet (cost carried over)")
                else:  # from outside: no purchase on record, so that day's price stands in for the cost
                    self.add(r, COINBASE, "transfer", "transfer", security=sid, qty=r.qty, price=r.price,
                             name=f"{r.note} (cost taken as that day's price)")
            elif r.event == "SELL" and r.note.startswith(("Send", "Withdraw")):
                self.add(r, COINBASE, "transfer", "transfer", security=sid, qty=-r.qty, price=r.price, fee_cents=round(r.fee * 100))
            elif r.event in ("BUY", "SELL"):
                self.trade(r, COINBASE)
            elif r.event == "CASH_GAIN":
                self.add(r, COINBASE, "cash", "interest", security=self.sec("USDC-USD"), price=1, cents=-round(r.qty * 100), name="USDC rewards")
            elif _noise(r):
                self.rep.skipped["coinbase: Snowball balancing entry"] += 1
            elif r.event == "CASH_IN":
                self.add(r, COINBASE, "cash", "deposit", price=1, cents=-round(r.qty * 100))
            elif r.event == "CASH_OUT":
                self.add(r, COINBASE, "cash", "withdrawal", price=1, cents=round(r.qty * 100))
            else:
                self.rep.skipped[f"coinbase: {r.event}"] += 1
        for r in wallet:
            sid = self.sec(r.symbol)
            twin = bought.get((r.day, r.symbol, round(r.qty, 8)))
            if r.event == "BUY" and twin:
                twin.pop()
                self.add(r, COINBASE, "transfer", INTERNAL, security=sid, qty=-r.qty, name="To the cold wallet", suffix=":out")
                self.add(r, WALLET, "transfer", INTERNAL, security=sid, qty=r.qty, name=f"From Coinbase (bought there {r.day:%b %-d, %Y}; counted once)")
                self.rep.skipped["wallet: Coinbase buy listed twice -> move to wallet"] += 1
            elif r.event == "SELL":
                self.add(r, WALLET, "transfer", INTERNAL, security=sid, qty=-r.qty, name="To Coinbase (cost carried over)")
            elif r.event == "BUY":
                self.add(r, WALLET, "transfer", "transfer", security=sid, qty=r.qty,
                         name=f"Not in Coinbase's history, no known cost ({r.note[:60]})")
                self.rep.problems.append(f"Cold wallet {r.day}: {r.qty:g} {self.secs[sid].ticker} with no purchase on record (counted at no cost)")
            else:
                self.rep.skipped[f"wallet: {r.event}"] += 1
        # Whatever still differs from the balance Coinbase reports isn't explained by the history.
        last = max((r.day for r in cb), default=date.today())
        for sym, want in reported.items():
            sid = self.sec(sym)
            have = sum(t.quantity for t in self.out if t.account_id == COINBASE and t.security_id == sid and t.type in ("buy", "sell", "transfer"))
            gap = round(want - have, 8)
            if abs(gap) > 1e-8:
                r = Row("coinbase", "GAP", last, sym, 0, gap, 0, "", ("gap", sym), 0)
                self.add(r, COINBASE, "transfer", "transfer", security=sid, qty=gap,
                         name="Difference to the balance Coinbase reports, not explained by the history (no known cost)")
                self.rep.problems.append(f"Coinbase {self.secs[sid].ticker}: {gap:+g} to match Coinbase's balance, no purchase on record (counted at no cost)")

    # ---------- run

    def run(self, write: bool) -> Report:
        for aid, a in ACCOUNTS.items():
            row = self.db.get(InvAccount, aid) or InvAccount(id=aid, item_id=ITEM)
            row.name, row.institution, row.type, row.subtype = a["name"], a["institution"], a["type"], a["subtype"]
            self.db.add(row)
        self.brokerage()
        self.k401_rows()
        self.crypto()
        ids = [t.id for t in self.out]
        if len(ids) != len(set(ids)):
            self.rep.problems.append("Two imported rows got the same id")
        if write:
            for old in self.db.exec(select(InvTxn).where(InvTxn.id.startswith("sb:"))).all():
                self.db.delete(old)
            self.db.flush()
            for t in self.out:
                self.db.add(t)
            self.db.commit()
            rebuild_crypto_holdings(self.db)
            self.rep.holdings = {f"{h.account_id} {self.secs[h.security_id].ticker}": round(h.quantity, 8)
                                 for h in self.db.exec(select(InvHolding).where(InvHolding.account_id.in_([COINBASE, WALLET]))).all()}
        else:
            self.db.rollback()
            q: dict = defaultdict(float)
            for t in self.out:
                if t.account_id in (COINBASE, WALLET, MERRILL) and t.type in ("buy", "sell", "transfer"):
                    q[f"{t.account_id} {self.secs[t.security_id].ticker if t.security_id in self.secs else t.security_id}"] += t.quantity
            self.rep.holdings = {k: round(v, 8) for k, v in q.items() if abs(v) > 1e-9}
        return self.rep


def run(db: Session, folder: Path = FOLDER, write: bool = False) -> dict:
    return Importer(db, folder).run(write).as_dict()


# ---------- crypto holdings (Plaid can't see them until Coinbase is connected)


def _positions(db: Session) -> dict[tuple[str, str], list[float]]:
    """Coins and cost per (account, security), average cost. An internal transfer takes its cost out of
    one account and hands exactly that cost to the other, so moving coins never changes what they cost."""
    pos: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    moving: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])  # coins (and their cost) between accounts
    txns = [t for t in db.exec(select(InvTxn).where(InvTxn.account_id.in_([COINBASE, WALLET]))).all()
            if t.type in ("buy", "sell", "transfer") and t.security_id and t.quantity]
    rank = lambda t: 1 if t.quantity < 0 else (2 if t.subtype == INTERNAL else 0)  # noqa: E731  buys, then outs, then arrivals
    for t in sorted(txns, key=lambda t: (t.date, rank(t))):
        p, m = pos[(t.account_id, t.security_id)], moving[t.security_id]
        if t.quantity > 0:
            if t.subtype == INTERNAL:
                share = 1.0 if m[0] <= 0 or t.quantity >= m[0] - 0.0001 else t.quantity / m[0]
                cost = m[1] * share
                m[0], m[1] = (0.0, 0.0) if share == 1.0 else (m[0] - t.quantity, m[1] - cost)
            else:
                cost = t.amount_cents if t.type == "buy" else t.quantity * t.price * 100
            # Coins that only make up for a shortfall (the balance went below zero because Snowball's history
            # misses where some coins came from) don't add cost to what's still held.
            kept = min(t.quantity, max(0.0, p[0] + t.quantity))
            p[0] += t.quantity
            p[1] += cost * kept / t.quantity
        else:
            take = -t.quantity
            avg = p[1] / p[0] if p[0] > 1e-12 else 0.0
            gone = avg * min(take, max(p[0], 0.0))
            p[0] -= take
            p[1] = p[1] - gone if p[0] > 1e-9 else 0.0
            if t.subtype == INTERNAL:
                m[0] += take
                m[1] += gone
    return pos


async def crypto_prices(db: Session) -> None:
    """Today's price for each coin held, from Coinbase's free public price page (no account, no key)."""
    held = {h.security_id for h in db.exec(select(InvHolding).where(InvHolding.account_id.in_([COINBASE, WALLET]))).all()}
    secs = [s for s in db.exec(select(InvSecurity)).all() if s.id in held and s.type == "cryptocurrency"]
    if not secs:
        return
    async with httpx.AsyncClient(timeout=15) as client:
        for s in secs:
            try:
                r = await client.get(f"https://api.coinbase.com/v2/prices/{s.ticker}-USD/spot")
                r.raise_for_status()
                s.price, s.price_as_of = float(r.json()["data"]["amount"]), date.today().isoformat()
                db.add(s)
            except Exception as e:  # keep the last known price
                log.warning("crypto price for %s: %s", s.ticker, e)
    db.commit()
    rebuild_crypto_holdings(db)


def rebuild_crypto_holdings(db: Session) -> None:
    secs = {s.id: s for s in db.exec(select(InvSecurity)).all()}
    last_trade: dict[str, float] = {}
    for t in sorted(db.exec(select(InvTxn).where(InvTxn.account_id.in_([COINBASE, WALLET]))).all(), key=lambda t: t.date):
        if t.price and t.security_id:
            last_trade[t.security_id] = t.price
    for old in db.exec(select(InvHolding).where(InvHolding.account_id.in_([COINBASE, WALLET]))).all():
        db.delete(old)
    today = date.today()
    totals: dict[str, int] = defaultdict(int)
    for (acct, sid), (qty, cost) in _positions(db).items():
        if qty <= 1e-8:
            continue
        s = secs.get(sid)
        price = (s.price if s and s.price else None) or last_trade.get(sid, 0)
        if s and not s.price:
            s.price = price
            db.add(s)
        value = round(qty * price * 100)
        totals[acct] += value
        db.add(InvHolding(account_id=acct, security_id=sid, quantity=qty, price=price, value_cents=value, cost_basis_cents=round(cost)))
        row = db.exec(select(InvPrice).where(InvPrice.security_id == sid, InvPrice.day == today)).first() or InvPrice(security_id=sid, day=today)
        row.price = price
        db.add(row)
    for acct in (COINBASE, WALLET):
        a = db.get(InvAccount, acct)
        if a:
            a.balance_cents = totals.get(acct, 0)
            db.add(a)
    # Once Coinbase is connected through Plaid, the imported copy steps aside so nothing counts twice.
    a = db.get(InvAccount, COINBASE)
    if a and any("coinbase" in (lk.institution or "").lower() for lk in db.exec(select(InvLink)).all()):
        a.hidden = True
        db.add(a)
    db.commit()


if __name__ == "__main__":  # uv run python -m server.conviction_snowball [--write]
    import json
    import sys

    from .db import engine, init_db

    init_db()
    with Session(engine) as session:
        print(json.dumps(run(session, write="--write" in sys.argv), indent=1, default=str))


# ---------- categories ----------

CATEGORIES_FILE = Path(__file__).resolve().parent.parent / "imports" / "snowball" / "categories.json"


def _snowball_ticker(t: str) -> str:
    """Snowball's tickers as Conviction keeps them: BTC-USD -> BTC, USD -> CUR:USD."""
    t = t.upper()
    if t == "USD":
        return "CUR:USD"
    return t[:-4] if t.endswith("-USD") else t


def import_categories(db: Session, path: Path = CATEGORIES_FILE) -> dict:
    """Replace Conviction's categories with the ones copied from Snowball's Categories page.
    Every security with a matching ticker (or name, for funds Snowball shows by number) gets the
    category and its target inside it, sold ones too, so they land right if bought again."""
    import json

    from .conviction import InvCategory, InvTarget

    data = json.loads(path.read_text())
    secs = db.exec(select(InvSecurity)).all()
    for t in db.exec(select(InvTarget)).all():
        db.delete(t)
    for c in db.exec(select(InvCategory)).all():
        db.delete(c)
    db.commit()
    matched, missing = [], []
    for i, cat in enumerate(data["categories"]):
        c = InvCategory(name=cat["name"], target_pct=cat["target_pct"], sort=i)
        db.add(c)
        db.commit()
        db.refresh(c)
        for h in cat["holdings"]:
            want = _snowball_ticker(h["ticker"])
            hits = [s for s in secs if (s.ticker or "").upper() == want or (h.get("name") and s.name == h["name"])]
            if not hits:
                missing.append(f'{cat["name"]}: {h["ticker"]}')
            for s in hits:
                db.add(InvTarget(security_id=s.id, category_id=c.id, target_pct=h["target_pct"]))
                matched.append(f'{cat["name"]}: {h["ticker"]} -> {s.ticker or s.name}')
    db.commit()
    return {"categories": len(data["categories"]), "matched": matched, "not_in_conviction": missing}

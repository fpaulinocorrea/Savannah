"""Buffet's view of cash: the spending reserve and the debts Plaid can't see."""

from sqlmodel import Session

from server import conviction as cv
from server.conviction_buffet import debt_lines
from server.db import engine

BTC = {"ticker": "BTC", "price": 40000.0}


def test_reserve_and_debts_survive_an_app_settings_save():
    with Session(engine) as db:
        cv.save_settings(db, {"cash_reserve_cents": 120000, "debts": [{"name": "Loan", "balance_cents": 2500000}]})
        cv.save_settings(db, {"tax_pct": 15.0})  # what the Settings page sends: only its own fields
        s = cv.settings(db)
        assert s["cash_reserve_cents"] == 120000
        assert s["debts"][0]["balance_cents"] == 2500000
        cv.save_settings(db, {"cash_reserve_cents": 0, "debts": []})


def test_a_loan_backed_by_a_holding_shows_how_far_the_price_is_from_its_warning():
    out = "\n".join(debt_lines([{"name": "BTC loan", "balance_cents": 2500000, "collateral_ticker": "btc", "warning_price": 30000}], [BTC]))
    assert "$25,000 owed" in out
    assert "warning at $30,000, BTC is $40,000, 25.0% above it" in out
    assert "liquidation price unknown" in out and "rate unknown" in out


def test_no_debts_adds_nothing():
    assert debt_lines([], [BTC]) == []

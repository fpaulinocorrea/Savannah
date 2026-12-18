"""Your stays, changing and cancelling them, billing and invoices: the money always adds up and
the safe side holds when Stripe or Hospitable says no."""

import json
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session

from server import stay_money as sm
from server.db import engine
from tests.fakes import server as fakes
from tests.helpers import CLEANING, PRICE, TAX, book, day, mails, signup, stay, total


def _calls(op):
    return [c for c in fakes.S["calls"] if c["op"] == op]


def _ledger(rid):
    with Session(engine) as db:
        return [(p.kind, p.amount_cents, p.reason) for p in sm.ledger(db, rid)]


def _pay_change(client, rid, res):
    sid = fakes.S["sessions"][res["pay_url"].rsplit("/", 1)[-1]]["id"]
    fakes.pay(sid)
    return client.get(f"/site/api/stays/{rid}?changed={res['change']}").json()


# ---------- seeing your stays ----------


def test_a_paid_booking_shows_with_its_invoice_ledger_and_email(client):
    signup(client)
    rid = book(client)
    s = client.get("/site/api/stays").json()["upcoming"][0]
    assert s["id"] == rid and s["state"] == "booked" and s["total_cents"] == total("craftsman", 4)
    assert s["invoice"].startswith("SP-") and s["paid_cents"] == s["total_cents"]
    assert _ledger(rid) == [("charge", total("craftsman", 4), "booking")]
    assert _calls("create-reservation")
    assert any("You're booked" in m["subject"] for m in mails("ana@example.com"))


def test_another_guest_sees_nothing(client):
    signup(client)
    rid = book(client)
    inv = client.get("/site/api/stays").json()["upcoming"][0]["invoice"]
    signup(client, email="eve@example.com")
    for method, path, body in (("GET", f"/site/api/stays/{rid}", None), ("GET", f"/site/api/stays/{rid}/calendar", None),
                               ("GET", f"/site/api/stays/{rid}/cancel/quote", None), ("POST", f"/site/api/stays/{rid}/cancel", None),
                               ("POST", f"/site/api/stays/{rid}/change", {"arrival": day(30), "departure": day(36), "guests": 2}),
                               ("POST", f"/site/api/stays/{rid}/messages", {"text": "hi"}), ("GET", f"/site/api/invoices/{inv}", None)):
        r = client.request(method, path, json=body)
        assert r.status_code == 404, (path, r.status_code)
    assert client.get("/site/api/stays").json() == {"upcoming": [], "past": []}
    assert stay(rid).status == "paid"


def test_stays_need_a_verified_email(client):
    signup(client, verify=False)
    assert client.get("/site/api/stays").status_code == 403


def test_claim_by_private_link_only_with_a_matching_email(client):
    client.cookies.clear()
    rid = book(client, email="someone.else@example.com")
    signup(client)
    r = client.post("/site/api/stays/claim", json={"token": stay(rid).token}).json()
    assert r["ok"] is False and r["needs_email"] == "s•••••••••••@example.com"
    assert client.get(f"/site/api/stays/{rid}").status_code == 404


def test_add_another_email_brings_its_stays(client):
    client.cookies.clear()
    rid = book(client, email="ana.work@example.com")
    signup(client)
    assert client.post("/site/api/me/emails", json={"email": "ana.work@example.com"}).json()["sent"]
    from tests.helpers import last_code
    r = client.post("/site/api/me/emails/verify", json={"code": last_code("ana.work@example.com")}).json()
    assert r["linked"] == 1
    assert client.get(f"/site/api/stays/{rid}").status_code == 200


def test_messages_from_the_stay_page_reach_the_inbox(client):
    signup(client)
    rid = book(client)
    assert client.post(f"/site/api/stays/{rid}/messages", json={"text": "Can we check in early?"}).status_code == 200
    from server import conversations
    assert any(m["body"] == "Can we check in early?" for m in conversations.load(rid)["messages"])


# ---------- changing dates and guests ----------


def test_longer_stay_pays_the_difference_then_moves_in_hospitable(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    q = client.post(f"/site/api/stays/{rid}/change/quote", json={"arrival": day(30), "departure": day(35), "guests": 2}).json()
    assert q["delta_cents"] == total("craftsman", 5) - total("craftsman", 4) and q["kept"] == 4 and q["added"] == 1
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(35), "guests": 2}).json()
    assert res["status"] == "pay" and not _calls("put-reservation")  # nothing moves before the money
    out = _pay_change(client, rid, res)
    assert out["departure"] == day(35) and out["change_result"]["status"] == "applied"
    put = _calls("put-reservation")[-1]
    assert (put["check_in"], put["check_out"]) == (day(30), day(35)) and put["accommodation"] == PRICE["craftsman"] * 5
    assert [k for k, *_ in _ledger(rid)] == ["charge", "charge"]
    assert stay(rid).paid_cents == total("craftsman", 5)


def test_kept_nights_keep_their_price(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    fakes.S["price"][f"584f46b1-ee58-4d02-b78c-f291b178a39c:{day(34)}"] = 40000  # the new night got pricier
    fakes.S["price"][f"584f46b1-ee58-4d02-b78c-f291b178a39c:{day(31)}"] = 99900  # a kept night did too: ignored
    from server import site_api
    site_api._cal.clear()
    q = client.post(f"/site/api/stays/{rid}/change/quote", json={"arrival": day(30), "departure": day(35), "guests": 2}).json()
    assert q["nightly"] == [PRICE["craftsman"]] * 4 + [40000]


def test_shorter_stay_moves_first_then_refunds(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(32), "guests": 2}).json()
    back = total("craftsman", 4) - total("craftsman", 2)
    assert res["status"] == "applied" and res["refunded_cents"] == back
    assert _calls("put-reservation")[-1]["check_out"] == day(32)
    assert _ledger(rid)[-1] == ("refund", back, "change")
    assert stay(rid).amount_cents == total("craftsman", 2)


def test_change_onto_taken_nights_is_refused(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    fakes.S["blocks"]["584f46b1-ee58-4d02-b78c-f291b178a39c"].add(day(35))
    from server import site_api
    site_api._cal.clear()
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(32), "departure": day(37), "guests": 2})
    assert r.status_code == 409 and "taken" in r.json()["detail"]
    assert stay(rid).arrival == day(30)


def test_guests_only(client):
    signup(client)
    rid = book(client, guests=2)
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(34), "guests": 6}).json()
    assert res["status"] == "applied" and _calls("put-reservation")[-1]["adults"] == 6 and stay(rid).guests == 6
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(34), "guests": 9})
    assert r.status_code == 422


def test_hospitable_refusing_after_payment_refunds_it(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(36), "guests": 2}).json()
    fakes.S["fail"]["put-reservation"] = 1
    out = _pay_change(client, rid, res)
    delta = total("craftsman", 6) - total("craftsman", 4)
    assert out["departure"] == day(34) and out["change_result"]["status"] == "failed"
    assert _ledger(rid)[-1] == ("refund", delta, "change-failed")
    assert stay(rid).paid_cents - stay(rid).refunded_cents == total("craftsman", 4)


def test_hospitable_refusing_a_shorter_stay_refunds_nothing(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    fakes.S["fail"]["put-reservation"] = 1
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(31), "guests": 2})
    assert r.status_code == 409 and stay(rid).departure == day(34)
    assert [k for k, *_ in _ledger(rid)] == ["charge"]


def test_a_request_to_book_changes_without_saying_it_was_paid(client):
    from server.db import delete_setting, set_setting
    with Session(engine) as db:
        delete_setting(db, "stripe_key")
    try:
        signup(client)
        rid = book(client, arrival=day(30), departure=day(32), pay=False)
        assert stay(rid).status == "requested"
        res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(33), "guests": 2}).json()
        assert res["status"] == "applied"
        assert not any("You paid" in m["text"] for m in mails("ana@example.com"))
    finally:
        with Session(engine) as db:
            set_setting(db, "stripe_key", "sk_test_fakefakefake")


def test_dates_felipe_moved_in_hospitable_change_only_through_him(client):
    import asyncio

    from server import guest_portal
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    hid = stay(rid).hospitable_id
    fakes.S["reservations"][hid].update(check_in=day(31), check_out=day(35))
    asyncio.run(guest_portal.hospitable_changed([hid]))
    s = client.get(f"/site/api/stays/{rid}").json()
    assert s["arrival"] == day(31) and s["rules"]["dates"] == "none"
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(31), "departure": day(36), "guests": 2})
    assert r.status_code == 409


def test_inside_five_days_only_adding_nights_works(client):
    signup(client)
    rid = book(client, arrival=day(3), departure=day(5))
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(4), "departure": day(6), "guests": 2})
    assert r.status_code == 409 and "add nights" in r.json()["detail"]
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(3), "departure": day(4), "guests": 2})
    assert r.status_code == 409
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(3), "departure": day(7), "guests": 2}).json()
    assert res["status"] == "pay"


def test_a_pending_change_holds_its_new_nights(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(37), "guests": 2})
    client.cookies.clear()
    r = client.post("/site/api/book", json={"home": "craftsman", "arrival": day(35), "departure": day(38), "guests": 2,
                                            "first_name": "Bo", "last_name": "B", "phone": "3035550100", "email": "bo@example.com"})
    assert r.status_code == 409


def test_a_new_change_replaces_one_left_unpaid(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    first = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(37), "guests": 2}).json()
    second = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(36), "guests": 2}).json()
    assert second["status"] == "pay" and second["change"] != first["change"]
    sid = first["pay_url"].rsplit("/", 1)[-1]
    assert fakes.S["sessions"][sid]["status"] == "expired"  # the first Stripe page can't take money any more
    with Session(engine) as db:
        assert db.get(sm.StayChange, first["change"]).status == "expired"


def test_a_change_paid_meanwhile_isnt_replaced(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    first = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(37), "guests": 2}).json()
    fakes.pay(first["pay_url"].rsplit("/", 1)[-1])
    r = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(36), "guests": 2})
    assert r.status_code == 409 and stay(rid).departure == day(37)


def test_an_abandoned_change_lets_go(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(37), "guests": 2}).json()
    fakes.expire(res["pay_url"].rsplit("/", 1)[-1])
    client.get(f"/site/api/stays/{rid}")
    with Session(engine) as db:
        assert db.get(sm.StayChange, res["change"]).status == "expired"
    assert stay(rid).departure == day(34)


# ---------- cancelling ----------


def test_cancel_early_refunds_everything_and_cancels_in_hospitable(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    q = client.get(f"/site/api/stays/{rid}/cancel/quote").json()
    assert q["full"] and q["refund_cents"] == total("craftsman", 4) and q["cards"] == ["Visa ending 4242"]
    res = client.post(f"/site/api/stays/{rid}/cancel").json()
    assert res == {"status": "cancelled", "refunded_cents": total("craftsman", 4)}
    s = stay(rid)
    assert s.status == "cancelled" and s.blocked == "cancelled" and _calls("cancel-reservation")
    assert any("cancelled" in m["subject"] for m in mails("ana@example.com"))
    assert client.post(f"/site/api/stays/{rid}/cancel").status_code == 409
    assert client.get("/site/api/stays").json()["past"][0]["state"] == "cancelled"


def test_cancel_inside_five_days_follows_the_policy(client):
    signup(client)
    rid = book(client, arrival=day(3), departure=day(7))  # 4 nights
    q = client.get(f"/site/api/stays/{rid}/cancel/quote").json()
    half = round(PRICE["craftsman"] * 3 / 2)
    tax = round((half + CLEANING["craftsman"]) * TAX / 100)
    assert not q["full"] and q["refund_cents"] == half + CLEANING["craftsman"] + tax
    assert client.post(f"/site/api/stays/{rid}/cancel").json()["refunded_cents"] == half + CLEANING["craftsman"] + tax


def test_no_cancel_after_check_in(client):
    signup(client)
    rid = book(client, arrival=day(3), departure=day(7))
    with Session(engine) as db:
        from server.site_api import SiteRequest
        r = db.get(SiteRequest, rid)
        r.arrival = day(-1)
        db.add(r)
        db.commit()
    r = client.post(f"/site/api/stays/{rid}/cancel")
    assert r.status_code == 409 and "started" in r.json()["detail"]


def test_a_refund_stripe_refuses_leaves_the_stay_booked(client):
    signup(client)
    rid = book(client)
    fakes.S["fail"]["refund"] = 1
    r = client.post(f"/site/api/stays/{rid}/cancel")
    assert r.status_code == 502 and stay(rid).status == "paid" and not _calls("cancel-reservation")
    assert client.post(f"/site/api/stays/{rid}/cancel").json()["refunded_cents"] == total("craftsman", 4)


def test_cancelling_closes_a_change_still_waiting_for_payment(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(37), "guests": 2}).json()
    client.post(f"/site/api/stays/{rid}/cancel")
    sid = res["pay_url"].rsplit("/", 1)[-1]
    assert fakes.S["sessions"][sid]["status"] == "expired"
    with pytest.raises(Exception):
        fakes.pay(sid)


def test_a_late_cancel_tried_twice_never_gives_back_more_than_the_policy(client):
    signup(client)
    rid = book(client, arrival=day(3), departure=day(5))  # inside 5 days: the late policy
    res = client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(3), "departure": day(7), "guests": 2}).json()
    _pay_change(client, rid, res)  # two charges now: the booking and the added nights
    want = client.get(f"/site/api/stays/{rid}/cancel/quote").json()["refund_cents"]
    fakes.S["fail"].update({"refund": 1, "refund:skip": 1})  # the first refund goes through, the second fails
    assert client.post(f"/site/api/stays/{rid}/cancel").status_code == 502
    client.post(f"/site/api/stays/{rid}/cancel")
    assert sum(c for k, c, _ in _ledger(rid) if k == "refund") == want


def test_hospitable_refusing_a_cancel_keeps_nights_closed_and_tells_felipe(client):
    signup(client)
    rid = book(client)
    fakes.S["fail"]["cancel-reservation"] = 1
    res = client.post(f"/site/api/stays/{rid}/cancel").json()
    assert res["refunded_cents"] == total("craftsman", 4)
    s = stay(rid)
    assert s.status == "cancelled" and s.blocked.startswith("cancel-failed")
    from server import conversations
    assert any("cancel it in Hospitable" in m["body"] for m in conversations.load(rid)["messages"])
    client.portal.call(sm.release, rid) if hasattr(client, "portal") else None
    assert stay(rid).blocked == "cancelled"


def test_felipe_cancels_with_a_full_refund_even_late(client):
    from server.auth import save_password
    from server.db import set_setting
    signup(client)
    rid = book(client, arrival=day(2), departure=day(4))
    with Session(engine) as db:
        save_password(db, "owner password")
        set_setting(db, "owner_name", "Felipe")
    guest_cookie = client.cookies.get("sp_guest")
    client.cookies.clear()
    assert client.post("/api/site/booking/" + rid + "/cancel").status_code == 401
    assert client.post("/api/login", json={"password": "owner password"}).status_code == 200
    res = client.post(f"/api/site/booking/{rid}/cancel").json()
    assert res["refunded_cents"] == total("craftsman", 2) and stay(rid).cancelled_by == "host"
    client.cookies.clear()
    client.cookies.set("sp_guest", guest_cookie)


# ---------- the policy itself, to the minute ----------


class R:
    def __init__(self, arrival, status="paid", paid=None, nightly=(15000, 15000, 15000, 15000)):
        self.arrival, self.status, self.kind = arrival, status, "booking"
        self.departure = (datetime.fromisoformat(arrival) + timedelta(days=len(nightly))).date().isoformat()
        q = {"nightly": list(nightly), "cleaning_cents": 20000, "tax_percent": 10.0}
        self.breakdown = json.dumps(q)
        stay_c = sum(nightly)
        self.amount_cents = stay_c + 20000 + round((stay_c + 20000) * 0.1)
        self.paid_cents, self.refunded_cents = (self.amount_cents if paid is None else paid), 0


@pytest.mark.parametrize("before,full", [(timedelta(days=5), True), (timedelta(days=5, seconds=-1), False),
                                         (timedelta(days=20), True), (timedelta(minutes=1), False)])
def test_policy_edges(before, full):
    r = R("2027-03-14")
    q = sm.cancel_quote(r, at=sm.checkin_at(r.arrival) - before)
    assert q["allowed"] and q["full"] is full
    if not full:
        assert q["refund_cents"] == 22500 + 20000 + 4250  # the worked example in the plan, at 10% tax


def test_policy_after_checkin_and_one_night():
    r = R("2027-03-14")
    assert not sm.cancel_quote(r, at=sm.checkin_at(r.arrival))["allowed"]
    one = R("2027-03-14", nightly=(15000,))
    q = sm.cancel_quote(one, at=sm.checkin_at(one.arrival) - timedelta(days=1))
    assert q["refund_cents"] == 20000 + 2000  # no later nights: cleaning and its tax


def test_policy_host_always_full_and_unpaid_requests_cost_nothing():
    r = R("2027-03-14")
    assert sm.cancel_quote(r, at=sm.checkin_at(r.arrival) - timedelta(hours=2), by="host")["refund_cents"] == r.amount_cents
    req = R("2027-03-14", status="requested", paid=0)
    q = sm.cancel_quote(req, at=sm.checkin_at(req.arrival) - timedelta(days=1))
    assert q["allowed"] and q["refund_cents"] == 0


def test_refund_never_more_than_paid():
    r = R("2027-03-14")
    r.refunded_cents = r.amount_cents - 1000
    q = sm.cancel_quote(r, at=sm.checkin_at(r.arrival) - timedelta(days=1))
    assert q["refund_cents"] == 1000


# ---------- billing and invoices ----------


def test_billing_lists_charges_refunds_invoices_and_saved_cards(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(32), "guests": 2})
    b = client.get("/site/api/billing").json()
    assert [p["kind"] for p in b["payments"]] == ["refund", "charge"]
    assert b["invoices"][0]["id"] == rid
    assert b["cards"] and b["cards"][0]["last4"] == "4242"
    pm = b["cards"][0]["id"]
    signup(client, email="eve@example.com")
    assert client.request("DELETE", f"/site/api/billing/cards/{pm}").status_code == 404  # not Eve's card
    client.cookies.clear()
    client.post("/site/api/auth/signin", json={"email": "ana@example.com", "password": "correct horse battery"})
    assert client.request("DELETE", f"/site/api/billing/cards/{pm}").status_code == 200
    assert client.get("/site/api/billing").json()["cards"] == []


def test_invoice_adds_up(client):
    signup(client)
    rid = book(client, arrival=day(30), departure=day(34))
    client.post(f"/site/api/stays/{rid}/change", json={"arrival": day(30), "departure": day(33), "guests": 2})
    client.patch("/site/api/me", json={"bill_company": "Ruiz Design LLC", "bill_address": "1 Main St\nDenver, CO"})
    num = client.get("/site/api/stays").json()["upcoming"][0]["invoice"]
    inv = client.get(f"/site/api/invoices/{num}").json()
    assert sum(n["cents"] for n in inv["nights"]) + inv["cleaning_cents"] + inv["taxes_cents"] == inv["total_cents"]
    assert inv["paid_cents"] - inv["refunded_cents"] == inv["total_cents"] and inv["balance_cents"] == 0
    assert "Ruiz Design LLC" in inv["bill_to"] and "1 Main St" in inv["bill_to"]


def test_invoice_numbers_are_unique_and_increase(client):
    signup(client)
    a = book(client, arrival=day(30), departure=day(32))
    b = book(client, arrival=day(40), departure=day(42))
    na, nb = stay(a).invoice_number, stay(b).invoice_number
    assert na != nb and nb > na


# ---------- the website as before ----------


def test_booking_without_an_account_still_works(client):
    client.cookies.clear()
    rid = book(client, email="walkin@example.com")
    s = stay(rid)
    assert s.status == "paid" and s.account_id == "" and s.blocked == "reserved"
    t = client.get(f"/site/api/thread?t={s.token}").json()
    assert t["status"] == "paid"

"""Shared steps for the guest portal tests: a clean slate, an account, a paid booking."""

import json
import re
import shutil
from datetime import date, timedelta

from sqlmodel import Session, delete

PRICE = {"craftsman": 15000, "cottage": 9000}  # the stand-in's nightly prices, in cents
CLEANING = {"craftsman": 20000, "cottage": 11000}
TAX = 10.0


def day(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def seed() -> None:
    from server.db import engine, set_setting
    with Session(engine) as db:
        set_setting(db, "hospitable_token", "fake-hospitable-token")
        set_setting(db, "stripe_key", "sk_test_fakefakefake")
        set_setting(db, "resend_key", "re_fake_key")
        set_setting(db, "mail_from", "Felipe <felipe@stay.test>")
        set_setting(db, "google_client_id", "123-fake.apps.googleusercontent.com")
        set_setting(db, "google_client_secret", "GOCSPX-fakefakefakefake")
        set_setting(db, "site_settings", json.dumps({"host": "stay.test", "tax_percent": TAX, "tax_confirmed": True}))
    from server import site_api
    site_api._host_cache["at"] = 0


def wipe() -> None:
    from server import config, guest_accounts as ga, oidc, site_api, stay_money as sm
    from server.db import Draft, engine
    with Session(engine) as db:
        for model in (site_api.SiteRequest, ga.GuestAccount, ga.GuestEmail, ga.GuestSession, ga.GuestCode,
                      sm.StayPayment, sm.StayChange, Draft):
            db.exec(delete(model))
        db.commit()
    site_api._hits.clear()
    site_api._cal.clear()
    oidc._pending.clear()
    sm._locks.clear()
    shutil.rmtree(config.CONVERSATIONS_DIR, ignore_errors=True)
    config.CONVERSATIONS_DIR.mkdir(parents=True, exist_ok=True)


def mails(to: str) -> list[dict]:
    from tests.fakes.server import S
    return [m for m in S["mail"] if to in m["to"]]


def last_code(to: str) -> str:
    m = mails(to)[-1]
    return re.search(r"Your code is (\d{6})", m["text"]).group(1)


def last_link(to: str, param: str) -> str:
    m = mails(to)[-1]
    return re.search(param + r"=([A-Za-z0-9_\-]+)", m["text"]).group(1)


def signup(client, email="ana@example.com", password="correct horse battery", verify=True, **extra) -> dict:
    client.cookies.clear()
    body = {"email": email, "password": password, "first_name": "Ana", "last_name": "Ruiz", "phone": "303 555 0142", **extra}
    r = client.post("/site/api/auth/signup", json=body)
    assert r.status_code == 200, r.text
    if verify:
        r = client.post("/site/api/auth/verify", json={"code": last_code(email)})
        assert r.status_code == 200, r.text
        return r.json()
    return {}


def book(client, home="craftsman", arrival=None, departure=None, guests=2, email="ana@example.com", pay=True) -> str:
    """A booking through the website's own endpoint; with pay=True the stand-in Stripe takes the money
    and Savannah settles it. Returns the booking's id."""
    from server import site_api
    from tests.fakes import server as fakes
    arrival, departure = arrival or day(30), departure or day(34)
    r = client.post("/site/api/book", json={"home": home, "arrival": arrival, "departure": departure, "guests": guests,
                                            "first_name": "Ana", "last_name": "Ruiz", "phone": "303 555 0142", "email": email})
    assert r.status_code == 200, r.text
    from server.db import engine
    from sqlmodel import select
    with Session(engine) as db:
        row = db.exec(select(site_api.SiteRequest).order_by(site_api.SiteRequest.created_at.desc())).first()
    if pay:
        fakes.pay(row.stripe_session)
        # Savannah settles a payment when the guest's page asks about it (in the app's own event loop)
        assert client.get(f"/site/api/thread?t={row.token}").status_code == 200
    return row.id


def stay(rid: str):
    from server import site_api
    from server.db import engine
    with Session(engine) as db:
        return db.get(site_api.SiteRequest, rid)


def total(home: str, nights: int) -> int:
    stay = PRICE[home] * nights
    return stay + CLEANING[home] + round((stay + CLEANING[home]) * TAX / 100)

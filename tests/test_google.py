"""Sign in with Google, against the stand-in: good tokens sign in; anything off about them doesn't."""

from urllib.parse import parse_qs, urlparse

from server import oidc
from tests.fakes import server as fakes
from tests.helpers import book, signup

CLIENT = "123-fake.apps.googleusercontent.com"


def _start(client, path="/site/auth/google/start"):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 303, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    return q["state"][0], q["nonce"][0], q["code_challenge"][0]


def _finish(client, email="ana.google@example.com", **overrides):
    state, nonce, challenge = _start(client)
    code = fakes.make_google_code(CLIENT, overrides.pop("nonce", nonce), email, "Ana", "Ruiz", challenge, **overrides)
    return client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)


def test_google_makes_an_account_and_signs_in(client):
    client.cookies.clear()
    r = _finish(client)
    assert r.status_code == 303 and r.headers["location"].endswith("/site/account")
    me = client.get("/site/api/me").json()
    assert me["signed_in"] and me["google"] and me["verified"] and me["first_name"] == "Ana"


def test_google_links_stays_booked_with_that_email(client):
    client.cookies.clear()
    rid = book(client, email="ana.google@example.com")
    _finish(client)
    stays = client.get("/site/api/stays").json()
    assert [s["id"] for s in stays["upcoming"]] == [rid]


def test_wrong_audience_expired_bad_signature_and_nonce_are_refused(client):
    for bad in ({"aud": "someone-else"}, {"exp": 1000}, {"bad_signature": True}, {"nonce": "not-the-nonce"},
                {"email_verified": False}, {"iss": "https://evil.example"}):
        client.cookies.clear()
        r = _finish(client, **bad)
        assert "error=google" in r.headers["location"], bad
        assert client.get("/site/api/me").json()["signed_in"] is False, bad


def test_state_must_match_this_browser(client):
    client.cookies.clear()
    state, nonce, challenge = _start(client)
    client.cookies.clear()  # another browser finishing someone else's sign-in
    code = fakes.make_google_code(CLIENT, nonce, "ana.google@example.com", challenge=challenge)
    r = client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)
    assert "error=google-expired" in r.headers["location"]


def test_replayed_state_is_refused(client):
    client.cookies.clear()
    state, nonce, challenge = _start(client)
    code = fakes.make_google_code(CLIENT, nonce, "ana.google@example.com", challenge=challenge)
    client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)
    r = client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)
    assert "error=google-expired" in r.headers["location"]


def test_google_on_an_unverified_account_drops_the_strangers_password(client):
    # someone signs up with Ana's address first and never verifies it
    signup(client, email="ana.google@example.com", password="attacker password", verify=False)
    client.cookies.clear()
    _finish(client)
    me = client.get("/site/api/me").json()
    assert me["verified"] and me["password"] is False
    client.cookies.clear()
    r = client.post("/site/api/auth/signin", json={"email": "ana.google@example.com", "password": "attacker password"})
    assert r.status_code == 401


def test_connect_and_disconnect(client):
    signup(client)
    state, nonce, challenge = _start(client, "/site/auth/google/start?connect=1")
    code = fakes.make_google_code(CLIENT, nonce, "other@gmail.example", challenge=challenge)
    r = client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)
    assert "connected=google" in r.headers["location"]
    assert client.get("/site/api/me").json()["google"]
    assert client.request("DELETE", "/site/api/me/providers/google").json()["google"] is False


def test_cant_disconnect_the_only_way_in(client):
    client.cookies.clear()
    _finish(client)
    r = client.request("DELETE", "/site/api/me/providers/google")
    assert r.status_code == 422


def test_next_never_leaves_the_portal():
    assert oidc._safe_next("https://evil.example") == "account"
    assert oidc._safe_next("//evil.example") == "account"
    assert oidc._safe_next("account/billing") == "account/billing"


def test_hidden_until_set_up(client):
    from sqlmodel import Session

    from server.db import delete_setting, engine, set_setting
    with Session(engine) as db:
        delete_setting(db, "google_client_secret")
    try:
        assert client.get("/site/api/homes").json()["google"] is False
        assert client.get("/site/auth/google/start", follow_redirects=False).status_code == 404
    finally:
        with Session(engine) as db:
            set_setting(db, "google_client_secret", "GOCSPX-fakefakefakefake")


def test_connect_needs_a_confirmed_email(client):
    signup(client, email="ana@example.com", verify=False)
    state, nonce, challenge = _start(client, "/site/auth/google/start?connect=1")
    code = fakes.make_google_code(CLIENT, nonce, "stranger@gmail.example", challenge=challenge)
    r = client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)
    assert "error=verify-first" in r.headers["location"]
    assert client.get("/site/api/me").json()["google"] is False


def test_changing_your_email_keeps_google_and_your_devices(client):
    from tests.helpers import last_code
    signup(client)
    state, nonce, challenge = _start(client, "/site/auth/google/start?connect=1")
    code = fakes.make_google_code(CLIENT, nonce, "ana@gmail.example", challenge=challenge)
    client.get(f"/site/auth/google/callback?state={state}&code={code}", follow_redirects=False)
    assert client.patch("/site/api/me", json={"email": "ana.new@example.com"}).json()["verified"] is False
    me = client.post("/site/api/auth/verify", json={"code": last_code("ana.new@example.com")}).json()
    assert me["verified"] and me["google"] and me["password"]

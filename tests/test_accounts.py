"""Email and password accounts: sign up, verify, sign in and out, reset, the guards."""

from tests.helpers import last_code, last_link, mails, signup


def test_signup_verify_signin_signout(client):
    me = signup(client)
    assert me["verified"] and me["first_name"] == "Ana" and me["password"]
    assert client.get("/site/api/me").json()["signed_in"]
    assert client.post("/site/api/auth/signout").status_code == 200
    assert client.get("/site/api/me").json()["signed_in"] is False
    r = client.post("/site/api/auth/signin", json={"email": "ANA@example.com ", "password": "correct horse battery"})
    assert r.status_code == 200 and r.json()["email"] == "ana@example.com"


def test_wrong_password_and_unknown_email_read_the_same(client):
    signup(client)
    client.cookies.clear()
    a = client.post("/site/api/auth/signin", json={"email": "ana@example.com", "password": "wrong wrong wrong"})
    b = client.post("/site/api/auth/signin", json={"email": "nobody@example.com", "password": "wrong wrong wrong"})
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"]


def test_signup_with_taken_email_tells_the_owner_not_the_stranger(client):
    signup(client)
    client.cookies.clear()
    r = client.post("/site/api/auth/signup", json={"email": "ana@example.com", "password": "another long pass",
                                                   "first_name": "Eve", "last_name": "X"})
    assert r.status_code == 200 and r.json() == {"ok": True, "verify": True}
    assert "already have one" in mails("ana@example.com")[-1]["text"]
    assert client.get("/site/api/me").json()["signed_in"] is False  # no session for the stranger


def test_short_password_refused(client):
    r = client.post("/site/api/auth/signup", json={"email": "a@example.com", "password": "short", "first_name": "A", "last_name": "B"})
    assert r.status_code == 422 and "10 characters" in r.json()["detail"]


def test_wrong_code_five_times_burns_it(client):
    signup(client, verify=False)
    for _ in range(5):
        assert client.post("/site/api/auth/verify", json={"code": "000000"}).status_code == 422
    good = last_code("ana@example.com")
    r = client.post("/site/api/auth/verify", json={"code": good})
    assert r.status_code == 422 and "Too many" in r.json()["detail"]


def test_verify_link_works_on_another_device(client):
    signup(client, verify=False)
    link = last_link("ana@example.com", "verify")
    client.cookies.clear()
    r = client.post("/site/api/auth/verify", json={"link": link})
    assert r.status_code == 200 and r.json()["verified"]
    assert client.get("/site/api/me").json()["signed_in"]
    assert client.post("/site/api/auth/verify", json={"link": link}).status_code == 422  # used once


def test_forgot_and_reset_signs_out_other_devices(client):
    signup(client)
    old_cookie = client.cookies.get("sp_guest")
    client.cookies.clear()
    assert client.post("/site/api/auth/forgot", json={"email": "ana@example.com"}).json() == {"ok": True}
    assert client.post("/site/api/auth/forgot", json={"email": "nobody@example.com"}).json() == {"ok": True}
    link = last_link("ana@example.com", "reset")
    r = client.post("/site/api/auth/reset", json={"link": link, "password": "a brand new password"})
    assert r.status_code == 200
    client.cookies.clear()
    client.cookies.set("sp_guest", old_cookie)
    assert client.get("/site/api/me").json()["signed_in"] is False
    client.cookies.clear()
    assert client.post("/site/api/auth/signin", json={"email": "ana@example.com", "password": "a brand new password"}).status_code == 200


def test_changes_need_the_sites_own_origin(client):
    signup(client)
    r = client.patch("/site/api/me", json={"first_name": "Mallory"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.patch("/site/api/me", json={"first_name": "Ana Maria"})
    assert r.status_code == 200 and r.json()["first_name"] == "Ana Maria"


def test_signin_rate_limit(client):
    signup(client)
    client.cookies.clear()
    codes = [client.post("/site/api/auth/signin", json={"email": "ana@example.com", "password": "nope nope nope"}).status_code
             for _ in range(11)]
    assert codes[-1] == 429


def test_change_password_needs_the_current_one(client):
    signup(client)
    r = client.patch("/site/api/me", json={"password": "the next password", "current_password": "wrong"})
    assert r.status_code == 422
    r = client.patch("/site/api/me", json={"password": "the next password", "current_password": "correct horse battery"})
    assert r.status_code == 200


def test_change_email_needs_verifying_again(client):
    signup(client)
    r = client.patch("/site/api/me", json={"email": "ana.new@example.com"})
    assert r.status_code == 200 and r.json()["verified"] is False
    assert client.get("/site/api/stays").status_code == 403
    assert client.post("/site/api/auth/verify", json={"code": last_code("ana.new@example.com")}).json()["verified"]


def test_delete_account_erases_details_and_signs_out(client):
    signup(client)
    assert client.request("DELETE", "/site/api/me", json={"confirm": "nope"}).status_code == 422
    assert client.request("DELETE", "/site/api/me", json={"confirm": "delete"}).status_code == 200
    assert client.get("/site/api/me").json()["signed_in"] is False
    client.cookies.clear()
    r = client.post("/site/api/auth/signin", json={"email": "ana@example.com", "password": "correct horse battery"})
    assert r.status_code == 401


def test_emailed_links_ignore_the_host_the_request_claims(client):
    signup(client)
    client.cookies.clear()
    # a script can send any Host-like header it wants; the reset link must still point at the saved address
    r = client.post("/site/api/auth/forgot", json={"email": "ana@example.com"},
                    headers={"X-Forwarded-Host": "evil.example", "Origin": "http://testserver"})
    assert r.status_code == 200
    text = mails("ana@example.com")[-1]["text"]
    assert "https://stay.test/signin?reset=" in text and "evil.example" not in text


def test_forwarded_host_doesnt_pass_the_origin_check(client):
    r = client.post("/site/api/auth/forgot", json={"email": "ana@example.com"},
                    headers={"X-Forwarded-Host": "evil.example", "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/site/api/auth/forgot", json={"email": "ana@example.com"}, headers={"Origin": "https://stay.test"})
    assert r.status_code == 200  # the saved address is the site's own


def test_confirming_the_email_signs_out_whoever_signed_up_first(client):
    from sqlmodel import Session, select

    from server.db import engine
    from server.guest_accounts import GuestAccount
    signup(client, verify=False)  # a stranger signs up with Ana's address
    strangers = client.cookies.get("sp_guest")
    with Session(engine) as db:  # and somehow left a Google link on it (older accounts, say)
        a = db.exec(select(GuestAccount).where(GuestAccount.email == "ana@example.com")).one()
        a.google_sub = "stranger-sub"
        db.add(a)
        db.commit()
    link = last_link("ana@example.com", "verify")
    client.cookies.clear()
    assert client.post("/site/api/auth/verify", json={"link": link}).json()["google"] is False
    client.cookies.clear()
    client.cookies.set("sp_guest", strangers)
    assert client.get("/site/api/me").json()["signed_in"] is False


def test_reset_drops_a_google_link_made_before_the_email_was_proved(client):
    from sqlmodel import Session, select

    from server.db import engine
    from server.guest_accounts import GuestAccount
    signup(client, verify=False)
    with Session(engine) as db:
        a = db.exec(select(GuestAccount).where(GuestAccount.email == "ana@example.com")).one()
        a.google_sub = "stranger-sub"
        db.add(a)
        db.commit()
    client.cookies.clear()
    client.post("/site/api/auth/forgot", json={"email": "ana@example.com"})
    link = last_link("ana@example.com", "reset")
    me = client.post("/site/api/auth/reset", json={"link": link, "password": "a brand new password"}).json()
    assert me["verified"] and me["google"] is False

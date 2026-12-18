"""Stand-ins for every outside service the guest website talks to, on one local port:
Hospitable (/v2), Stripe (/v1 and a pretend checkout page), Resend (/emails) and Google sign-in (/google).

Nothing here reaches the internet. Tests and the test instance read and steer it through /_fake/...:
  GET  /_fake/state         everything it holds
  POST /_fake/reset         start clean
  POST /_fake/fail          {"op": "put-reservation" | "cancel-reservation" | "refund" | "checkout" | "create-reservation", "times": 1}
  GET  /_fake/mail?to=...   emails sent to an address, newest last
"""

import base64
import secrets
import time
from datetime import date, timedelta

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

app = FastAPI()

PROPS = {"584f46b1-ee58-4d02-b78c-f291b178a39c": 15000, "aaf713a3-0a11-41d9-baa0-5e5d8eb59478": 9000}
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "fake-google-1"


def _new_state() -> dict:
    return {"reservations": {}, "blocks": {p: set() for p in PROPS}, "min_stay": {}, "price": {}, "customers": {},
            "sessions": {}, "intents": {}, "refunds": {}, "idem": {}, "payment_methods": {}, "mail": [],
            "fail": {}, "google_codes": {}, "calls": []}


S = _new_state()


def _fail(op: str) -> bool:
    skip = S["fail"].get(op + ":skip", 0)  # let this many through first
    if skip and S["fail"].get(op, 0):
        S["fail"][op + ":skip"] = skip - 1
        return False
    n = S["fail"].get(op, 0)
    if n:
        S["fail"][op] = n - 1
        return True
    return False


def _nights(a: str, b: str) -> list[str]:
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return [(x + timedelta(days=i)).isoformat() for i in range((y - x).days)]


def _taken(prop: str, skip: str = "") -> set[str]:
    out = set(S["blocks"][prop])
    for rid, r in S["reservations"].items():
        if r["property_id"] == prop and r["status"] != "cancelled" and rid != skip:
            out |= set(_nights(r["check_in"], r["check_out"]))
    return out


# ---------- steering ----------


@app.get("/_fake/state")
def state():
    def enc(x):
        if isinstance(x, set):
            return sorted(x)
        if isinstance(x, dict):
            return {k: enc(v) for k, v in x.items()}
        if isinstance(x, list):
            return [enc(v) for v in x]
        return x
    return enc({k: v for k, v in S.items() if k != "idem"})


@app.post("/_fake/reset")
def reset():
    S.clear()
    S.update(_new_state())
    return {"ok": True}


@app.post("/_fake/fail")
async def fail(request: Request):
    b = await request.json()
    S["fail"][b["op"]] = int(b.get("times", 1))
    return {"ok": True}


@app.post("/_fake/calendar")
async def set_calendar(request: Request):
    """{"property": id, "block": [dates], "min_stay": {date: n}, "price": {date: cents}}"""
    b = await request.json()
    S["blocks"][b["property"]] |= set(b.get("block") or [])
    S["min_stay"].update(b.get("min_stay") or {})
    S["price"].update({f"{b['property']}:{k}": v for k, v in (b.get("price") or {}).items()})
    return {"ok": True}


@app.get("/_fake/mail")
def mail(to: str = ""):
    return [m for m in S["mail"] if not to or to in m["to"]]


# ---------- Hospitable ----------


@app.get("/v2/properties/{prop}/calendar")
def calendar(prop: str, start_date: str, end_date: str):
    if prop not in PROPS:
        raise HTTPException(404)
    taken = _taken(prop)
    a, b = date.fromisoformat(start_date), date.fromisoformat(end_date)
    days = []
    for i in range((b - a).days + 1):
        d = (a + timedelta(days=i)).isoformat()
        days.append({"date": d, "status": {"available": d not in taken},
                     "price": {"amount": S["price"].get(f"{prop}:{d}", PROPS[prop])},
                     "min_stay": S["min_stay"].get(d, 1), "closed_for_checkin": False, "closed_for_checkout": False})
    return {"data": {"days": days}}


@app.put("/v2/properties/{prop}/calendar")
async def put_calendar(prop: str, request: Request):
    b = await request.json()
    for d in b.get("dates") or []:
        (S["blocks"][prop].discard if d.get("available") else S["blocks"][prop].add)(d["date"])
    S["calls"].append({"op": "put-calendar", "property": prop, "dates": b.get("dates")})
    return {"data": {}}


@app.get("/v2/properties/{prop}/reviews")
def reviews(prop: str):
    return {"data": [], "meta": {"last_page": 1}}


def _check_body(b: dict):
    for f in ("property_id", "check_in", "check_out", "guest", "financials", "language"):
        if f not in b:
            raise HTTPException(422, {"message": f"missing {f}"})
    if int(b["guests"]["adults"]) < 1 or not b["guest"].get("email"):
        raise HTTPException(422, {"message": "bad guest"})
    if not isinstance(b["financials"].get("accommodation"), int):
        raise HTTPException(422, {"message": "accommodation must be cents"})


@app.post("/v2/reservations")
async def create_reservation(request: Request):
    b = await request.json()
    _check_body(b)
    if _fail("create-reservation"):
        return JSONResponse({"message": "Hospitable stand-in refused"}, status_code=400)
    clash = set(_nights(b["check_in"], b["check_out"])) & _taken(b["property_id"])
    if clash:
        return JSONResponse({"message": "Dates unavailable", "meta": sorted(clash)}, status_code=400)
    rid = "res-" + secrets.token_hex(4)
    S["reservations"][rid] = {**b, "id": rid, "status": "accepted", "code": "HM" + secrets.token_hex(3).upper()}
    S["calls"].append({"op": "create-reservation", "id": rid})
    return {"data": {"id": rid, "platform_id": S["reservations"][rid]["code"]}}


@app.put("/v2/reservations/{rid}")
async def update_reservation(rid: str, request: Request):
    b = await request.json()
    if rid not in S["reservations"]:
        raise HTTPException(404)
    _check_body(b)
    if _fail("put-reservation"):
        return JSONResponse({"message": "Hospitable stand-in refused the update"}, status_code=400)
    clash = set(_nights(b["check_in"], b["check_out"])) & _taken(b["property_id"], skip=rid) - S["blocks"][b["property_id"]]
    if clash:  # a PAT may go over blocked nights, never over another reservation
        return JSONResponse({"message": "Dates unavailable", "meta": sorted(clash)}, status_code=400)
    S["reservations"][rid].update(b)
    S["calls"].append({"op": "put-reservation", "id": rid, "check_in": b["check_in"], "check_out": b["check_out"],
                       "adults": b["guests"]["adults"], "accommodation": b["financials"]["accommodation"]})
    return {"data": {"id": rid}}


@app.post("/v2/reservations/{rid}/cancel")
def cancel_reservation(rid: str):
    if rid not in S["reservations"]:
        raise HTTPException(404)
    if _fail("cancel-reservation"):
        return JSONResponse({"message": "Hospitable stand-in refused the cancellation"}, status_code=400)
    S["reservations"][rid]["status"] = "cancelled"
    S["calls"].append({"op": "cancel-reservation", "id": rid})
    return {"data": {}}


@app.get("/v2/reservations/{rid}")
def get_reservation(rid: str):
    r = S["reservations"].get(rid)
    if not r:
        raise HTTPException(404)
    return {"data": {"id": rid, "arrival_date": r["check_in"], "departure_date": r["check_out"], "status": r["status"],
                     "reservation_status": {"current": {"category": r["status"]}}}}


# ---------- Stripe ----------


def _idem(request: Request, make):
    k = request.headers.get("idempotency-key")
    if k and k in S["idem"]:
        return S["idem"][k]
    out = make()
    if k:
        S["idem"][k] = out
    return out


@app.post("/v1/customers")
async def customers(request: Request):
    f = dict(await request.form())

    def make():
        cid = "cus_" + secrets.token_hex(6)
        S["customers"][cid] = f
        return {"id": cid, **f}
    return _idem(request, make)


@app.post("/v1/checkout/sessions")
async def checkout(request: Request):
    f = dict(await request.form())
    if _fail("checkout"):
        return JSONResponse({"error": {"message": "Stripe stand-in refused"}}, status_code=400)

    def make():
        sid = "cs_test_" + secrets.token_hex(8)
        base = str(request.base_url).rstrip("/")
        S["sessions"][sid] = {"id": sid, "form": f, "status": "open", "payment_status": "unpaid", "payment_intent": None,
                              "amount": int(f["line_items[0][price_data][unit_amount]"]), "customer": f.get("customer"),
                              "url": f"{base}/pay/{sid}"}
        return {"id": sid, "url": f"{base}/pay/{sid}"}
    return _idem(request, make)


@app.get("/v1/checkout/sessions/{sid}")
def get_session(sid: str):
    s = S["sessions"].get(sid)
    if not s:
        raise HTTPException(404)
    return {"id": sid, "status": s["status"], "payment_status": s["payment_status"], "payment_intent": s["payment_intent"],
            "customer_details": {"email": s["form"].get("customer_email") or "payer@example.com"}}


def pay(sid: str, last4: str = "4242") -> str:
    s = S["sessions"][sid]
    if s["status"] != "open":
        raise HTTPException(410, "This checkout page has expired.")
    pi = "pi_" + secrets.token_hex(8)
    S["intents"][pi] = {"id": pi, "amount": s["amount"], "amount_received": s["amount"], "refunded": 0,
                        "latest_charge": {"id": "ch_" + secrets.token_hex(6), "receipt_url": f"https://pay.stripe.test/receipts/{pi}",
                                          "payment_method_details": {"card": {"brand": "visa", "last4": last4}}}}
    s.update(status="complete", payment_status="paid", payment_intent=pi)
    if s["customer"] and s["form"].get("saved_payment_method_options[payment_method_save]") == "enabled":
        pm = "pm_" + secrets.token_hex(6)
        S["payment_methods"][pm] = {"id": pm, "customer": s["customer"], "card": {"brand": "visa", "last4": last4, "exp_month": 4, "exp_year": 2030}}
    return s["form"]["success_url"]


@app.get("/pay/{sid}", response_class=HTMLResponse)
def pay_page(sid: str):
    s = S["sessions"].get(sid)
    if not s:
        raise HTTPException(404)
    cancel = s["form"]["cancel_url"]
    return f"""<!doctype html><html><head><title>Stripe stand-in</title><meta name="viewport" content="width=device-width"></head>
<body style="font:16px system-ui;max-width:420px;margin:48px auto;padding:0 16px">
<h1 style="font-size:20px">Stripe stand-in: pay ${s['amount'] / 100:,.2f}</h1>
<p>{s['form'].get('line_items[0][price_data][product_data][name]', '')}</p>
<form method="post" action="/pay/{sid}"><button style="font-size:16px;padding:12px 20px">Pay with test card 4242</button></form>
<p><a href="{cancel}">Back</a></p></body></html>"""


@app.post("/pay/{sid}")
def pay_submit(sid: str):
    return RedirectResponse(pay(sid), status_code=303)


@app.post("/_fake/pay/{sid}")
def pay_api(sid: str):
    return {"success_url": pay(sid)}


@app.post("/v1/checkout/sessions/{sid}/expire")
def expire_session(sid: str):
    s = S["sessions"].get(sid)
    if not s:
        raise HTTPException(404)
    if s["status"] != "open":
        return JSONResponse({"error": {"message": "Only open sessions can be expired."}}, status_code=400)
    s["status"] = "expired"
    return {"id": sid, "status": "expired"}


@app.post("/_fake/expire/{sid}")
def expire(sid: str):
    S["sessions"][sid]["status"] = "expired"
    return {"ok": True}


@app.get("/v1/payment_intents/{pi}")
def intent(pi: str):
    p = S["intents"].get(pi)
    if not p:
        raise HTTPException(404)
    return p


@app.post("/v1/refunds")
async def refunds(request: Request):
    f = dict(await request.form())
    if _fail("refund"):
        return JSONResponse({"error": {"message": "Stripe stand-in refused the refund"}}, status_code=400)

    def make():
        p = S["intents"].get(f["payment_intent"])
        amount = int(f["amount"])
        if not p or amount > p["amount"] - p["refunded"]:
            return None
        p["refunded"] += amount
        rid = "re_" + secrets.token_hex(6)
        S["refunds"][rid] = {"id": rid, "amount": amount, "payment_intent": p["id"], "metadata": {k: v for k, v in f.items() if k.startswith("metadata")}}
        return {"id": rid, "status": "succeeded", "amount": amount}
    out = _idem(request, make)
    if out is None:
        return JSONResponse({"error": {"message": "Refund is more than what's left on the charge"}}, status_code=400)
    return out


@app.get("/v1/customers/{cid}/payment_methods")
def payment_methods(cid: str, type: str = "card"):
    return {"data": [m for m in S["payment_methods"].values() if m["customer"] == cid]}


@app.post("/v1/payment_methods/{pm}/detach")
def detach(pm: str):
    S["payment_methods"].pop(pm, None)
    return {"id": pm}


# ---------- Resend ----------


@app.post("/emails")
async def emails(request: Request):
    b = await request.json()
    S["mail"].append({"to": b["to"], "subject": b["subject"], "text": b["text"], "at": time.time()})
    return {"id": "email-" + secrets.token_hex(4)}


# ---------- Google ----------


def _b64(n: int) -> str:
    return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()


@app.get("/google/certs")
def certs():
    pub = KEY.public_key().public_numbers()
    return {"keys": [{"kty": "RSA", "kid": KID, "use": "sig", "alg": "RS256", "n": _b64(pub.n), "e": _b64(pub.e)}]}


@app.get("/google/auth", response_class=HTMLResponse)
def google_auth(client_id: str, redirect_uri: str, state: str, nonce: str, code_challenge: str = "", scope: str = ""):
    return f"""<!doctype html><html><head><title>Google stand-in</title><meta name="viewport" content="width=device-width"></head>
<body style="font:16px system-ui;max-width:420px;margin:48px auto;padding:0 16px"><h1 style="font-size:20px">Google stand-in</h1>
<form method="post" action="/google/auth">
<input type="hidden" name="client_id" value="{client_id}"><input type="hidden" name="redirect_uri" value="{redirect_uri}">
<input type="hidden" name="state" value="{state}"><input type="hidden" name="nonce" value="{nonce}">
<input type="hidden" name="code_challenge" value="{code_challenge}">
<label>Email <input name="email" value="ana.google@example.com"></label><br><br>
<label>First name <input name="given" value="Ana"></label> <label>Last name <input name="family" value="Ruiz"></label><br><br>
<button>Continue as this Google account</button></form></body></html>"""


@app.post("/google/auth")
def google_auth_post(client_id: str = Form(...), redirect_uri: str = Form(...), state: str = Form(...), nonce: str = Form(...),
                     code_challenge: str = Form(""), email: str = Form(...), given: str = Form(""), family: str = Form("")):
    code = make_google_code(client_id, nonce, email, given, family, code_challenge)
    return RedirectResponse(f"{redirect_uri}?code={code}&state={state}", status_code=303)


def make_google_code(client_id: str, nonce: str, email: str, given: str = "", family: str = "", challenge: str = "",
                     **overrides) -> str:
    code = secrets.token_urlsafe(12)
    S["google_codes"][code] = {"client_id": client_id, "nonce": nonce, "email": email, "given": given, "family": family,
                               "challenge": challenge, "overrides": overrides}
    return code


@app.post("/_fake/google/code")
async def google_code_api(request: Request):
    b = await request.json()
    return {"code": make_google_code(**b)}


@app.post("/google/token")
async def google_token(request: Request):
    f = dict(await request.form())
    c = S["google_codes"].pop(f.get("code", ""), None)
    if not c or c["client_id"] != f.get("client_id"):
        return JSONResponse({"error": "invalid_grant"}, status_code=400)
    if c["challenge"]:
        import hashlib
        want = base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
        if want != c["challenge"]:
            return JSONResponse({"error": "invalid_grant", "error_description": "PKCE"}, status_code=400)
    now = int(time.time())
    claims = {"iss": "https://accounts.google.com", "aud": c["client_id"], "sub": "g-" + c["email"], "email": c["email"],
              "email_verified": True, "given_name": c["given"], "family_name": c["family"], "nonce": c["nonce"],
              "iat": now, "exp": now + 3600}
    claims.update(c["overrides"])
    key = KEY
    if claims.pop("bad_signature", False):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": KID})
    return {"id_token": token, "access_token": "fake", "token_type": "Bearer"}


def main():
    import os

    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("FAKE_PORT", "8898")), log_level="warning")


if __name__ == "__main__":
    main()


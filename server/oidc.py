"""Sign in with Google (OpenID Connect, authorization code flow with PKCE).

Felipe creates the OAuth client in Google Cloud and pastes its Client ID and secret into
Settings → Website; until then the Google button doesn't show. The redirect address is the
website's own: https://<site host>/auth/google/callback.

Each sign-in carries a state (tied to this browser by a short cookie), a nonce (inside the ID token)
and a PKCE verifier. The ID token's signature is checked against Google's published keys, with
its issuer, audience, expiry and nonce; the email must be verified by Google.

Written generally (one PROVIDERS entry) so another provider can be added later.
"""

import base64
import hashlib
import logging
import os
import secrets
import time

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from . import guest_accounts as ga
from .db import engine, get_setting, utcnow

log = logging.getLogger("savannah.oidc")
router = APIRouter()

GOOGLE = {
    "auth": os.environ.get("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth"),
    "token": os.environ.get("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token"),
    "jwks": os.environ.get("GOOGLE_JWKS_URL", "https://www.googleapis.com/oauth2/v3/certs"),
    "issuers": tuple(os.environ.get("GOOGLE_ISSUERS", "https://accounts.google.com,accounts.google.com").split(",")),
}
STATE_COOKIE = "sp_oauth"
STATE_SECONDS = 600

_pending: dict[str, dict] = {}  # state → {nonce, verifier, next, connect, at}
_jwks: dict = {"client": None}


def keys(db: Session) -> tuple[str, str]:
    return (get_setting(db, "google_client_id") or "", get_setting(db, "google_client_secret") or "")


def _redirect_uri(request: Request) -> str:
    from .site_api import _base_url
    return _base_url(request) + "auth/google/callback"


def _safe_next(raw: str) -> str:
    """Only places inside the portal, never another site."""
    raw = (raw or "").lstrip("/")
    return raw if raw.startswith("account") and "//" not in raw and "\\" not in raw else "account"


def _jwk_client() -> jwt.PyJWKClient:
    if not _jwks["client"]:
        _jwks["client"] = jwt.PyJWKClient(GOOGLE["jwks"], cache_keys=True, lifespan=3600)
    return _jwks["client"]


def verify_id_token(token: str, client_id: str, nonce: str) -> dict:
    """The claims of a Google ID token, or HTTPException if anything about it is off."""
    try:
        key = _jwk_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=client_id, issuer=list(GOOGLE["issuers"]),
                            options={"require": ["exp", "iat", "iss", "aud", "sub"]}, leeway=60)
    except (jwt.PyJWTError, jwt.PyJWKClientError) as e:
        log.warning("Google ID token refused: %s", e)
        raise HTTPException(400, "Google sign-in didn't go through. Try again.")
    if not nonce or claims.get("nonce") != nonce:
        raise HTTPException(400, "Google sign-in didn't go through. Try again.")
    if not claims.get("email") or not claims.get("email_verified"):
        raise HTTPException(400, "Your Google account's email isn't verified, so it can't be used to sign in here.")
    return claims


@router.get("/site/auth/google/start")
def google_start(request: Request, next: str = "account", connect: int = 0):
    with Session(engine) as db:
        client_id, secret = keys(db)
    if not client_id or not secret:
        raise HTTPException(404, "Google sign-in isn't set up yet.")
    now = time.time()
    for k in [k for k, v in _pending.items() if now - v["at"] > STATE_SECONDS]:
        _pending.pop(k, None)
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    _pending[state] = {"nonce": nonce, "verifier": verifier, "next": _safe_next(next), "connect": bool(connect), "at": now}
    params = {
        "client_id": client_id, "redirect_uri": _redirect_uri(request), "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
    }
    url = str(httpx.URL(GOOGLE["auth"], params=params))
    resp = RedirectResponse(url, status_code=303)
    resp.set_cookie(STATE_COOKIE, state, max_age=STATE_SECONDS, httponly=True, samesite="lax",
                    secure=ga.secure_cookie(request), path="/")
    return resp


def _back(request: Request, path: str) -> RedirectResponse:
    from .site_api import _base_url
    resp = RedirectResponse(_base_url(request) + path, status_code=303)
    resp.delete_cookie(STATE_COOKIE, path="/")
    return resp


@router.get("/site/auth/google/callback")
async def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    pending = _pending.pop(state, None) if state else None
    if error:
        return _back(request, "signin?error=google-cancelled")
    if not pending or request.cookies.get(STATE_COOKIE) != state or time.time() - pending["at"] > STATE_SECONDS or not code:
        return _back(request, "signin?error=google-expired")
    with Session(engine) as db:
        client_id, secret = keys(db)
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(GOOGLE["token"], data={
                "code": code, "client_id": client_id, "client_secret": secret, "redirect_uri": _redirect_uri(request),
                "grant_type": "authorization_code", "code_verifier": pending["verifier"]})
        token = r.json().get("id_token") if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        token = None
    if not token:
        log.warning("Google token exchange failed")
        return _back(request, "signin?error=google-failed")
    try:
        claims = verify_id_token(token, client_id, pending["nonce"])
    except HTTPException:
        return _back(request, "signin?error=google-failed")

    sub, email = str(claims["sub"]), str(claims["email"]).strip().lower()
    resp = _back(request, pending["next"])
    with Session(engine) as db:
        me = ga.current(db, request)
        owner = db.exec(select(ga.GuestAccount).where(ga.GuestAccount.google_sub == sub)).first()
        if pending["connect"] and me:
            if not me.email_verified_at:  # prove the email first, or a stranger's Google could sit on your account
                return _back(request, "account/profile?error=verify-first")
            if owner and owner.id != me.id:
                return _back(request, "account/profile?error=google-taken")
            me = db.get(ga.GuestAccount, me.id)
            me.google_sub = sub
            db.add(me)
            db.commit()
            return _back(request, "account/profile?connected=google")
        acct = owner
        if acct and acct.deleted_at:
            acct = None
        if not acct:
            acct = ga.by_email(db, email)
            if acct:  # Google proved this email: link the two
                if not acct.email_verified_at and acct.email == email and not (me and me.id == acct.id):
                    # Whoever made this account never proved the email, so their password can't come along:
                    # otherwise someone could sign up with your address first and get into your account later.
                    acct.password_hash = ""
                    ga.end_all_sessions(db, acct.id)
                    acct.email_verified_at = utcnow()
                acct.google_sub = sub
                db.add(acct)
                db.commit()
        if not acct:
            acct = ga.new_account(db, email, google_sub=sub, email_verified_at=utcnow(),
                                  first_name=ga._name(claims.get("given_name", ""), "", required=False),
                                  last_name=ga._name(claims.get("family_name", ""), "", required=False))
        ga.start_session(db, request, resp, acct)
        ga.link_stays(db, acct)
    return resp

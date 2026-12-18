"""Guest accounts on the website: sign up, verify the email, sign in, reset the password, your details.

Guests are completely apart from Felipe's own login (server/auth.py): their own tables, their own
cookie (sp_guest), and only routes under /site, which is all the website's public address can reach.

- A session cookie holds a random token; the database keeps only its sha256.
- Codes (verify an email, reset a password, add an email) are 6 digits plus a link token,
  both stored hashed, valid 30 minutes, 5 tries.
- Every request that changes something must come from the website itself (Origin check) and carry JSON.
- Messages never say whether an email has an account.
"""

import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from . import mailer
from .auth import check_password, hash_password, slow_down
from .db import engine, utcnow

log = logging.getLogger("savannah.guests")
router = APIRouter()

COOKIE = "sp_guest"
SESSION_DAYS = 30
CODE_MINUTES = 30
CODE_TRIES = 5
MIN_PASSWORD = 10


# ---------- tables ----------


class GuestAccount(SQLModel, table=True):
    id: str = Field(primary_key=True)
    email: str = Field(index=True, unique=True)  # lowercase
    email_verified_at: datetime | None = None
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    password_hash: str = ""
    google_sub: str | None = Field(default=None, index=True, unique=True)
    stripe_customer: str = ""
    bill_name: str = ""
    bill_company: str = ""
    bill_address: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    last_seen_at: datetime = Field(default_factory=utcnow)
    deleted_at: datetime | None = None


class GuestEmail(SQLModel, table=True):
    """Another verified email on an account (a stay booked with a different address)."""

    email: str = Field(primary_key=True)
    account_id: str = Field(index=True)
    verified_at: datetime = Field(default_factory=utcnow)


class GuestSession(SQLModel, table=True):
    token_hash: str = Field(primary_key=True)
    account_id: str = Field(index=True)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    user_agent: str = ""


class GuestCode(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account_id: str = Field(index=True)
    purpose: str  # verify | reset | add-email
    email: str = ""  # the address being proved
    code_hash: str
    link_hash: str = Field(index=True)
    expires_at: datetime
    used_at: datetime | None = None
    tries: int = 0


# ---------- small helpers ----------


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_email(raw: str) -> str:
    e = (raw or "").strip().lower()
    if not EMAIL.match(e) or len(e) > 200:
        raise HTTPException(422, "Check your email address.")
    return e


def _name(raw: str, which: str, required: bool = True) -> str:
    v = re.sub(r"\s+", " ", (raw or "").strip())[:60]
    if required and not v:
        raise HTTPException(422, f"Add your {which}.")
    return v


def _password(raw: str) -> str:
    if len(raw or "") < MIN_PASSWORD:
        raise HTTPException(422, f"Use at least {MIN_PASSWORD} characters for your password.")
    if len(raw) > 200:
        raise HTTPException(422, "That password is too long.")
    return raw


def same_site(request: Request) -> None:
    """Only the website's own pages may change things (a simple, strict CSRF guard)."""
    from .site_api import site_host
    origin = (request.headers.get("origin") or "").split("://", 1)[-1].rstrip("/").lower()
    # The browser sets Origin and Host itself; X-Forwarded-Host is anyone's to send, so it never counts here.
    allowed = {(request.headers.get("host") or "").lower(), site_host().lower()} - {""}
    if not origin or origin not in allowed:
        raise HTTPException(403, "Open the website and try again.")


def _limit(request: Request, what: str, per_10min: int, extra: str = "") -> None:
    from .site_api import _limit as limit
    limit(request, what, per_10min)
    if extra:
        from .site_api import _hits
        import time
        key, now = f"{what}:{extra}", time.time()
        recent = [t for t in _hits.get(key, []) if now - t < 600]
        if len(recent) >= per_10min:
            raise HTTPException(429, "That's a lot of tries. Wait a few minutes, or text us.")
        _hits[key] = recent + [now]


def secure_cookie(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return proto == "https"


# ---------- sessions ----------


def start_session(db: Session, request: Request, response: Response, account: GuestAccount) -> None:
    token = secrets.token_urlsafe(32)
    db.add(GuestSession(token_hash=_sha(token), account_id=account.id,
                        expires_at=utcnow() + timedelta(days=SESSION_DAYS),
                        user_agent=request.headers.get("user-agent", "")[:200]))
    account.last_seen_at = utcnow()
    db.add(account)
    db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=secure_cookie(request), path="/")


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        row = db.get(GuestSession, _sha(token))
        if row:
            db.delete(row)
            db.commit()
    response.delete_cookie(COOKIE, path="/")


def end_all_sessions(db: Session, account_id: str) -> None:
    for s in db.exec(select(GuestSession).where(GuestSession.account_id == account_id)).all():
        db.delete(s)
    db.commit()


def current(db: Session, request: Request) -> GuestAccount | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    row = db.get(GuestSession, _sha(token))
    if not row:
        return None
    if _aware(row.expires_at) < utcnow():
        db.delete(row)
        db.commit()
        return None
    acct = db.get(GuestAccount, row.account_id)
    if not acct or acct.deleted_at:
        return None
    now = utcnow()
    if now - _aware(acct.last_seen_at) > timedelta(hours=1):  # sliding: a guest who keeps coming back stays signed in
        acct.last_seen_at = now
        row.expires_at = now + timedelta(days=SESSION_DAYS)
        db.add(acct)
        db.add(row)
        db.commit()
    return acct


def get_db():
    with Session(engine) as db:
        yield db


def require_guest(request: Request, db: Session = Depends(get_db)) -> GuestAccount:
    acct = current(db, request)
    if not acct:
        raise HTTPException(401, "Sign in to see this.")
    return acct


def require_verified(acct: GuestAccount = Depends(require_guest)) -> GuestAccount:
    if not acct.email_verified_at:
        raise HTTPException(403, "Confirm your email first. We sent you a code.")
    return acct


# ---------- codes ----------


def _new_code(db: Session, acct: GuestAccount, purpose: str, email: str) -> tuple[str, str]:
    for old in db.exec(select(GuestCode).where(GuestCode.account_id == acct.id, GuestCode.purpose == purpose,
                                               GuestCode.used_at.is_(None))).all():
        old.used_at = utcnow()  # one live code per purpose
        db.add(old)
    code = f"{secrets.randbelow(1_000_000):06d}"
    link = secrets.token_urlsafe(24)
    db.add(GuestCode(account_id=acct.id, purpose=purpose, email=email, code_hash=_sha(f"{acct.id}:{code}"),
                     link_hash=_sha(link), expires_at=utcnow() + timedelta(minutes=CODE_MINUTES)))
    db.commit()
    return code, link


def _use_code(db: Session, purpose: str, *, link: str = "", acct: GuestAccount | None = None, code: str = "") -> GuestCode:
    bad = HTTPException(422, "That code didn't work. Check it, or send a new one.")
    if link:
        row = db.exec(select(GuestCode).where(GuestCode.link_hash == _sha(link), GuestCode.purpose == purpose)).first()
    elif acct and code:
        row = db.exec(select(GuestCode).where(GuestCode.account_id == acct.id, GuestCode.purpose == purpose,
                                              GuestCode.used_at.is_(None)).order_by(GuestCode.id.desc())).first()
        if row:
            row.tries += 1
            db.add(row)
            db.commit()
            if row.tries > CODE_TRIES:
                row.used_at = utcnow()
                db.add(row)
                db.commit()
                raise HTTPException(422, "Too many tries. Send a new code.")
            digits = re.sub(r"\D", "", code)
            if row.code_hash != _sha(f"{acct.id}:{digits}"):
                raise bad
    else:
        raise bad
    if not row or row.used_at or _aware(row.expires_at) < utcnow():
        raise HTTPException(422, "That code or link has expired. Send a new one.")
    row.used_at = utcnow()
    db.add(row)
    db.commit()
    return row


def _site_link(request: Request, path: str) -> str:
    from .site_api import email_root
    return email_root(request) + path


async def _send(to: str, subject: str, lead: str, link: str, button: str, greeting: str = "Hi,", quote: list[str] | None = None) -> None:
    from .site_api import settings
    with Session(engine) as db:
        brand = settings(db)["brand"]
        if not mailer.configured(db):
            log.warning("email isn't set up; not sending %r", subject)
            return
    text, body = mailer.page(brand=brand, greeting=greeting, lead=lead, quote=quote or [], link=link, button=button,
                             note="")
    try:
        await mailer.send(to, subject, text, body)
    except Exception as e:
        log.warning("guest email %r: %s", subject, e)


async def send_verify(request: Request, acct: GuestAccount, email: str = "", purpose: str = "verify") -> None:
    with Session(engine) as db:
        acct = db.get(GuestAccount, acct.id)
        to, first = email or acct.email, acct.first_name
        code, link = _new_code(db, acct, purpose, to)
    await _send(to, f"Your code: {code}", f"Your code is {code}. Type it on the page, or use the button. It works for {CODE_MINUTES} minutes."
                + (" If you didn't make an account, ignore this and nothing happens." if purpose == "verify" else ""),
                _site_link(request, f"account?verify={link}" if purpose == "verify" else f"account/profile?add={link}"),
                "Confirm my email", greeting=f"Hi {first}," if first else "Hi,")


# ---------- linking stays ----------


def emails_of(db: Session, acct: GuestAccount) -> set[str]:
    out = {acct.email} if acct.email_verified_at else set()
    out |= {e.email for e in db.exec(select(GuestEmail).where(GuestEmail.account_id == acct.id)).all()}
    return out


def link_stays(db: Session, acct: GuestAccount) -> int:
    """Attach every website booking made with one of the account's verified emails."""
    from sqlalchemy import func
    from .site_api import SiteRequest
    emails = emails_of(db, acct)
    if not emails:
        return 0
    rows = db.exec(select(SiteRequest).where(SiteRequest.kind == "booking", SiteRequest.account_id == "",
                                             func.lower(SiteRequest.email).in_(emails))).all()
    for r in rows:
        r.account_id = acct.id
        db.add(r)
    db.commit()
    return len(rows)


def public(db: Session, acct: GuestAccount) -> dict:
    from .site_api import site_google
    return {
        "signed_in": True, "id": acct.id, "email": acct.email, "verified": bool(acct.email_verified_at),
        "first_name": acct.first_name, "last_name": acct.last_name, "phone": acct.phone,
        "google": bool(acct.google_sub), "password": bool(acct.password_hash), "google_ready": site_google(db),
        "emails": sorted(e.email for e in db.exec(select(GuestEmail).where(GuestEmail.account_id == acct.id)).all()),
        "bill": {"name": acct.bill_name, "company": acct.bill_company, "address": acct.bill_address},
    }


def new_account(db: Session, email: str, **fields) -> GuestAccount:
    acct = GuestAccount(id="ga-" + secrets.token_hex(8), email=email, **fields)
    db.add(acct)
    db.commit()
    db.refresh(acct)
    return acct


def by_email(db: Session, email: str) -> GuestAccount | None:
    acct = db.exec(select(GuestAccount).where(GuestAccount.email == email, GuestAccount.deleted_at.is_(None))).first()
    if acct:
        return acct
    extra = db.get(GuestEmail, email)
    return db.get(GuestAccount, extra.account_id) if extra else None


# ---------- routes: email and password ----------


class SignupBody(BaseModel):
    email: str
    password: str
    first_name: str
    last_name: str
    phone: str = ""
    company: str = ""  # a trap for robots


@router.post("/site/api/auth/signup")
async def signup(body: SignupBody, request: Request, response: Response, db: Session = Depends(get_db)):
    same_site(request)
    _limit(request, "signup", 5)
    if body.company:
        raise HTTPException(422, "Something went wrong. Try again.")
    from .site_api import _phone
    email = clean_email(body.email)
    first, last = _name(body.first_name, "first name"), _name(body.last_name, "last name")
    phone = _phone(body.phone) if body.phone.strip() else ""
    password = _password(body.password)
    existing = by_email(db, email)
    if existing:
        # Never say an email has an account: tell its owner instead, and answer like a new sign-up.
        await _send(email, "Someone tried to make an account with your email",
                    "Someone (maybe you) tried to make a new account with this email, but you already have one. "
                    "Sign in, or reset your password if you forgot it. If it wasn't you, you can ignore this.",
                    _site_link(request, "signin"), "Sign in")
        await slow_down()
        return {"ok": True, "verify": True}
    acct = new_account(db, email, first_name=first, last_name=last, phone=phone, password_hash=hash_password(password))
    start_session(db, request, response, acct)
    await send_verify(request, acct)
    return {"ok": True, "verify": True}


class SigninBody(BaseModel):
    email: str
    password: str


@router.post("/site/api/auth/signin")
async def signin(body: SigninBody, request: Request, response: Response, db: Session = Depends(get_db)):
    same_site(request)
    email = (body.email or "").strip().lower()
    _limit(request, "signin", 10, extra=email)
    acct = by_email(db, email) if email else None
    if not acct or not acct.password_hash or not check_password(body.password or "", acct.password_hash):
        await slow_down()
        raise HTTPException(401, "That email and password don't match. Try again, or reset your password.")
    start_session(db, request, response, acct)
    if acct.email_verified_at:
        link_stays(db, acct)
    return public(db, acct)


@router.post("/site/api/auth/signout")
def signout(request: Request, response: Response, db: Session = Depends(get_db)):
    same_site(request)
    end_session(db, request, response)
    return {"ok": True}


@router.post("/site/api/auth/signout-everywhere")
def signout_everywhere(request: Request, response: Response, acct: GuestAccount = Depends(require_guest), db: Session = Depends(get_db)):
    same_site(request)
    end_all_sessions(db, acct.id)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class VerifyBody(BaseModel):
    code: str = ""
    link: str = ""


@router.post("/site/api/auth/verify")
def verify(body: VerifyBody, request: Request, response: Response, db: Session = Depends(get_db)):
    same_site(request)
    _limit(request, "verify", 20)
    me = current(db, request)
    row = _use_code(db, "verify", link=body.link, acct=me, code=body.code)
    acct = db.get(GuestAccount, row.account_id)
    if not acct or acct.deleted_at:
        raise HTTPException(422, "That link has expired. Send a new one.")
    same_browser = bool(me and me.id == acct.id)
    if row.email == acct.email and not acct.email_verified_at:
        acct.email_verified_at = utcnow()
        if not same_browser:
            # Proved from a browser that isn't signed in to this account: whoever set the account up may not be
            # the person who owns the email (someone could sign up with your address first). So a Google link
            # made before now goes, and every device signed in before now is signed out. (The password stays:
            # the email said to ignore it if you didn't make the account, and the usual case is signing up on
            # a laptop and confirming on a phone.) In the account's own browser, it's simply confirmed: that's
            # the owner, after an email change, say.
            acct.google_sub = None
        db.add(acct)
        db.commit()
        if not same_browser:
            end_all_sessions(db, acct.id)
            start_session(db, request, response, acct)
    elif not same_browser:
        start_session(db, request, response, acct)  # the link proves the email, so it signs in on this device too
    linked = link_stays(db, acct)
    return {**public(db, acct), "linked": linked}


@router.post("/site/api/auth/resend")
async def resend(request: Request, acct: GuestAccount = Depends(require_guest)):
    same_site(request)
    _limit(request, "resend", 3, extra=acct.id)
    if acct.email_verified_at:
        return {"ok": True}
    await send_verify(request, acct)
    return {"ok": True}


class ForgotBody(BaseModel):
    email: str


@router.post("/site/api/auth/forgot")
async def forgot(body: ForgotBody, request: Request, db: Session = Depends(get_db)):
    same_site(request)
    email = clean_email(body.email)
    _limit(request, "forgot", 5, extra=email)
    acct = by_email(db, email)
    if acct:
        code, link = _new_code(db, acct, "reset", acct.email)
        await _send(acct.email, "Reset your password",
                    "Use the button to choose a new password. It works for 30 minutes. If you didn't ask, ignore this; your password stays the same.",
                    _site_link(request, f"signin?reset={link}"), "Choose a new password",
                    greeting=f"Hi {acct.first_name}," if acct.first_name else "Hi,")
    else:
        await slow_down()
    return {"ok": True}


class ResetBody(BaseModel):
    link: str
    password: str


@router.post("/site/api/auth/reset")
def reset(body: ResetBody, request: Request, response: Response, db: Session = Depends(get_db)):
    same_site(request)
    _limit(request, "reset", 10)
    password = _password(body.password)
    row = _use_code(db, "reset", link=body.link)
    acct = db.get(GuestAccount, row.account_id)
    if not acct or acct.deleted_at:
        raise HTTPException(422, "That link has expired. Ask for a new one.")
    acct.password_hash = hash_password(password)
    if not acct.email_verified_at:  # the link proves the email; a Google link made before that can't be trusted
        acct.email_verified_at = utcnow()
        acct.google_sub = None
    db.add(acct)
    db.commit()
    end_all_sessions(db, acct.id)
    start_session(db, request, response, acct)
    link_stays(db, acct)
    return public(db, acct)


# ---------- routes: your details ----------


@router.get("/site/api/me")
def me(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    acct = current(db, request)
    if not acct:
        from .site_api import site_google
        return {"signed_in": False, "google_ready": site_google(db)}
    return public(db, acct)


class MeBody(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    email: str | None = None
    password: str | None = None
    current_password: str | None = None
    bill_name: str | None = None
    bill_company: str | None = None
    bill_address: str | None = None


@router.patch("/site/api/me")
async def update_me(body: MeBody, request: Request, response: Response, acct: GuestAccount = Depends(require_guest), db: Session = Depends(get_db)):
    same_site(request)
    acct = db.get(GuestAccount, acct.id)
    from .site_api import _phone
    if body.first_name is not None:
        acct.first_name = _name(body.first_name, "first name")
    if body.last_name is not None:
        acct.last_name = _name(body.last_name, "last name")
    if body.phone is not None:
        acct.phone = _phone(body.phone) if body.phone.strip() else ""
    for f in ("bill_name", "bill_company"):
        v = getattr(body, f)
        if v is not None:
            setattr(acct, f, re.sub(r"\s+", " ", v.strip())[:100])
    if body.bill_address is not None:
        acct.bill_address = body.bill_address.strip()[:400]
    if body.password is not None:
        if acct.password_hash and not check_password(body.current_password or "", acct.password_hash):
            await slow_down()
            raise HTTPException(422, "Your current password isn't right.")
        acct.password_hash = hash_password(_password(body.password))
        db.add(acct)
        db.commit()
        end_all_sessions(db, acct.id)  # a new password signs out every other device
        start_session(db, request, response, acct)
    if body.email is not None:
        email = clean_email(body.email)
        if email != acct.email:
            if by_email(db, email):
                raise HTTPException(422, "Use a different email.")
            acct.email, acct.email_verified_at = email, None
            db.add(acct)
            db.commit()
            await send_verify(request, acct)
    db.add(acct)
    db.commit()
    db.refresh(acct)
    return public(db, acct)


class AddEmailBody(BaseModel):
    email: str


@router.post("/site/api/me/emails")
async def add_email(body: AddEmailBody, request: Request, acct: GuestAccount = Depends(require_verified), db: Session = Depends(get_db)):
    """'Booked with another email?' Prove you own it, and its stays join your account."""
    same_site(request)
    _limit(request, "add-email", 5, extra=acct.id)
    email = clean_email(body.email)
    if email in emails_of(db, acct):
        return {"ok": True, "sent": False}
    if not by_email(db, email):
        await send_verify(request, acct, email=email, purpose="add-email")
    else:
        await slow_down()
    return {"ok": True, "sent": True}


@router.post("/site/api/me/emails/verify")
def verify_email(body: VerifyBody, request: Request, acct: GuestAccount = Depends(require_verified), db: Session = Depends(get_db)):
    same_site(request)
    row = _use_code(db, "add-email", link=body.link, acct=acct if not body.link else None, code=body.code)
    if row.account_id != acct.id:
        raise HTTPException(422, "That link is for another account.")
    if not by_email(db, row.email):
        db.add(GuestEmail(email=row.email, account_id=acct.id))
        db.commit()
    return {**public(db, acct), "linked": link_stays(db, acct)}


@router.delete("/site/api/me/emails/{email}")
def remove_email(email: str, request: Request, acct: GuestAccount = Depends(require_guest), db: Session = Depends(get_db)):
    same_site(request)
    row = db.get(GuestEmail, email.lower())
    if row and row.account_id == acct.id:
        db.delete(row)
        db.commit()
    return public(db, acct)


@router.delete("/site/api/me/providers/google")
def disconnect_google(request: Request, acct: GuestAccount = Depends(require_guest), db: Session = Depends(get_db)):
    same_site(request)
    acct = db.get(GuestAccount, acct.id)
    if not acct.password_hash:
        raise HTTPException(422, "Set a password first, so you still have a way to sign in.")
    acct.google_sub = None
    db.add(acct)
    db.commit()
    return public(db, acct)


class DeleteBody(BaseModel):
    confirm: str


@router.delete("/site/api/me")
def delete_me(body: DeleteBody, request: Request, response: Response, acct: GuestAccount = Depends(require_guest), db: Session = Depends(get_db)):
    """Erase the account's personal details. Bookings and payments stay, unlinked, for tax records."""
    same_site(request)
    if body.confirm.strip().lower() != "delete":
        raise HTTPException(422, "Type delete to confirm.")
    from .site_api import SiteRequest
    acct = db.get(GuestAccount, acct.id)
    for r in db.exec(select(SiteRequest).where(SiteRequest.account_id == acct.id)).all():
        r.account_id = ""
        db.add(r)
    for e in db.exec(select(GuestEmail).where(GuestEmail.account_id == acct.id)).all():
        db.delete(e)
    for c in db.exec(select(GuestCode).where(GuestCode.account_id == acct.id)).all():
        db.delete(c)
    end_all_sessions(db, acct.id)
    acct.email = f"deleted-{acct.id}@invalid"
    acct.first_name = acct.last_name = acct.phone = acct.password_hash = ""
    acct.bill_name = acct.bill_company = acct.bill_address = ""
    acct.google_sub, acct.email_verified_at, acct.deleted_at = None, None, utcnow()
    db.add(acct)
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


# ---------- for Savannah (signed-in owner) ----------


def accounts_summary(db: Session) -> dict:
    from sqlalchemy import func
    from .site_api import SiteRequest
    rows = db.exec(select(GuestAccount).where(GuestAccount.deleted_at.is_(None)).order_by(GuestAccount.created_at.desc()).limit(25)).all()
    counts = dict(db.exec(select(SiteRequest.account_id, func.count()).where(SiteRequest.account_id != "").group_by(SiteRequest.account_id)).all())
    total = db.exec(select(func.count()).select_from(GuestAccount).where(GuestAccount.deleted_at.is_(None))).one()
    return {"total": total, "recent": [{
        "name": f"{a.first_name} {a.last_name}".strip(), "email": a.email, "verified": bool(a.email_verified_at),
        "ways": [w for w, on in (("Google", bool(a.google_sub)), ("Password", bool(a.password_hash))) if on],
        "stays": counts.get(a.id, 0), "since": a.created_at.isoformat()} for a in rows]}


async def stripe_customer(account_id: str) -> str:
    """The guest's Stripe customer, made the first time they pay while signed in (so saved cards and receipts stay together)."""
    from .stay_money import _stripe
    with Session(engine) as db:
        acct = db.get(GuestAccount, account_id)
        if not acct:
            return ""
        if acct.stripe_customer:
            return acct.stripe_customer
        data = {"email": acct.email, "name": f"{acct.first_name} {acct.last_name}".strip(), "metadata[account]": acct.id}
        if acct.phone:
            data["phone"] = acct.phone
    try:
        c = await _stripe("POST", "/customers", data, idem=f"customer-{account_id}")
    except HTTPException as e:
        log.warning("Stripe customer for %s: %s", account_id, e.detail)
        return ""
    with Session(engine) as db:
        acct = db.get(GuestAccount, account_id)
        acct.stripe_customer = c["id"]
        db.add(acct)
        db.commit()
    return c["id"]

"""Emails to website guests, sent through Resend (resend.com).

The email is only a nudge: it carries the reply and a button to the guest's private page, where
the conversation lives. Guests answer there, so nothing has to read their emails.

Settings → Website holds the Resend API key and the address emails come from (on a domain verified in Resend).
"""

import asyncio
import html
import logging
import os

import httpx
from sqlmodel import Session

from .db import engine, get_setting

log = logging.getLogger("savannah.mail")

RESEND = os.environ.get("RESEND_API_URL", "https://api.resend.com/emails")  # tests point this at a stand-in
GATHER_SECONDS = 60  # replies sent close together go out as one email


def configured(db: Session) -> bool:
    return bool(get_setting(db, "resend_key") and get_setting(db, "mail_from"))


async def send(to: str, subject: str, text: str, html_body: str) -> None:
    """Send one email. Raises RuntimeError with Resend's reason when it won't."""
    with Session(engine) as db:
        key, sender = get_setting(db, "resend_key"), get_setting(db, "mail_from")
    if not key or not sender:
        raise RuntimeError("Email isn't set up. Add a Resend key and a from address in Settings → Website.")
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(RESEND, headers={"Authorization": f"Bearer {key}"},
                         json={"from": sender, "to": [to], "subject": subject, "text": text, "html": html_body})
    if r.status_code >= 300:
        try:
            reason = r.json().get("message") or r.text
        except ValueError:
            reason = r.text
        raise RuntimeError(f"Resend said {r.status_code}: {reason[:200]}")


def page(*, brand: str, greeting: str, lead: str, quote: list[str], link: str, button: str,
         note: str = "This is your private page. Reply there, not to this email.") -> tuple[str, str]:
    """The email as plain text and as simple HTML that reads well in every mail app."""
    e = html.escape
    text = "\n\n".join([greeting, lead, *quote, f"{button}: {link}", *([note] if note else [])]) + f"\n\n{brand}\n"
    quoted = "".join(
        f'<p style="margin:0 0 12px;white-space:pre-wrap">{e(q)}</p>' for q in quote)
    block = (f'<div style="border-left:3px solid #c9b79c;padding:4px 0 4px 16px;margin:20px 0;color:#2b2621">{quoted}</div>'
             if quote else "")
    body = f"""<!doctype html><html><body style="margin:0;background:#f6f2ec">
<div style="max-width:520px;margin:0 auto;padding:32px 24px;font:16px/1.55 Georgia,'Times New Roman',serif;color:#2b2621">
<p style="margin:0 0 16px">{e(greeting)}</p>
<p style="margin:0 0 16px">{e(lead)}</p>
{block}
<p style="margin:24px 0"><a href="{e(link)}" style="display:inline-block;background:#2b2621;color:#fff;text-decoration:none;padding:12px 22px;border-radius:6px;font:600 15px/1 -apple-system,Segoe UI,sans-serif">{e(button)}</a></p>
{f'<p style="margin:0 0 24px;color:#6b6259;font-size:14px">{e(note)}</p>' if note else ''}
<p style="margin:0;color:#6b6259;font-size:14px">{e(brand)}</p>
</div></body></html>"""
    return text, body


# ---------- replies, gathered ----------

_waiting: dict[str, list[str]] = {}  # conversation id → replies not emailed yet


def reply_sent(conversation_id: str, text: str, mail) -> None:
    """Felipe answered a website guest. Within a minute, email them what he wrote and the link.

    `mail` is a function that turns the gathered replies into (to, subject, text, html), or None
    when there's no one to email."""
    first = conversation_id not in _waiting
    _waiting.setdefault(conversation_id, []).append(text)
    if not first:
        return

    async def later():
        await asyncio.sleep(GATHER_SECONDS)
        replies = _waiting.pop(conversation_id, [])
        try:
            msg = mail(replies)
            if msg:
                await send(*msg)
        except Exception as e:
            log.warning("emailing the reply in %s: %s", conversation_id, e)

    try:
        asyncio.get_running_loop().create_task(later())
    except RuntimeError:
        _waiting.pop(conversation_id, None)

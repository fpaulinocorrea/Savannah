"""AI-written automatic messages: Felipe writes instructions, Claude writes each message for the stay.

Hard rules, checked in code after Claude writes (a message that breaks one is never sent on its own):
  - under the length limit
  - no number (door code, time, date, price, address) that isn't in the stay's facts or the instructions
  - none of the "never say" items, and no discounts / refunds / early or late check-in unless the instructions allow them
  - every "must include" item is there
  - no placeholders like [Name]
The guest's language comes from Hospitable when it knows it; Claude is asked to write in it.
"""

import json
import re

from sqlmodel import Session

from . import conversations, drafting, reply_skills
from .db import get_setting

PROMISES = ["discount", "refund", "free night", "early check-in", "early checkin", "late check-out", "late checkout", "upgrade"]
LANGS = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese", "it": "Italian", "nl": "Dutch",
         "zh": "Chinese", "ja": "Japanese", "ko": "Korean"}
TONES = {"warm": "warm and friendly, like the host's own replies", "practical": "short and practical"}

SYSTEM = """You write one automatic message to a short-term rental guest on behalf of the host, {host}.
Follow the host's instructions. Write the way {host} writes: copy the tone, greeting, sign-off and emoji habits in the samples.
Use ONLY the facts listed under <facts>. Never invent a door code, address, time, date, price, phone number, restaurant hours or any other fact.
If the instructions ask for something the facts don't cover, leave it out instead of guessing.
Never promise discounts, refunds, free nights, upgrades, or early/late check-in unless the instructions clearly allow it.
No placeholders or notes to the host. Reply with the message text only."""


def _facts(vals: dict[str, str], stay: dict) -> str:
    from .scheduled import FIELDS

    lines = []
    for k, v in vals.items():
        if v:
            lines.append(f"- {FIELDS.get(k, k.replace('_', ' '))}: {v}")
    lines.append(f"- Stay status: booked, arriving {stay.get('arrival', '')[:10]}, leaving {stay.get('departure', '')[:10]}")
    return "\n".join(lines)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def check(text: str, ai: dict, vals: dict[str, str], allowed_text: str) -> list[tuple[bool, str]]:
    """Every hard rule as (passed, plain words)."""
    from .scheduled import FIELDS

    out: list[tuple[bool, str]] = []
    words = len(text.split())
    limit = int(ai.get("max_words") or 80)
    out.append((words <= limit, f"{words} words (limit {limit})"))
    bad_nums = sorted(_numbers(text) - _numbers(allowed_text))
    out.append((not bad_nums, "No made-up numbers" if not bad_nums else f"Numbers not in the stay's facts: {', '.join(bad_nums)}"))
    low = text.lower()
    allowed_low = (ai.get("instructions") or "").lower()
    never = [n for n in ai.get("never", []) if isinstance(n, str) and n.strip()]
    never += [p for p in PROMISES if p not in allowed_low]
    said = [n for n in never if n.lower().strip() in low]
    out.append((not said, "Nothing from “never say”" if not said else f"Says: {', '.join(said)}"))
    labels = {v.lower(): k for k, v in FIELDS.items()}
    missing = []
    for m in ai.get("must", []):
        if not isinstance(m, str) or not m.strip():
            continue
        key = labels.get(m.lower().strip())
        need = vals.get(key, "") if key else m.strip()
        if need and need.lower() not in low:
            missing.append(m)
    out.append((not missing, "Has every “must include”" if not missing else f"Missing: {', '.join(missing)}"))
    out.append((not reply_skills.has_placeholder(text), "No placeholders"))
    return out


async def write_for_stay(db: Session, rule, stay: dict, vals: dict[str, str]) -> tuple[str, str, bool]:
    """(text, notes, ok). ok=False means a hard rule failed or Claude couldn't write it: hold, never send."""
    ai = json.loads(rule.ai_json or "{}") if isinstance(rule.ai_json, str) else {}
    key = get_setting(db, "claude_key") or ""
    if not key:
        return "", "Claude isn't connected (Settings → Connections).", False
    host = get_setting(db, "owner_name") or "the host"
    facts = _facts(vals, stay)
    forecast_note = ""
    if ai.get("weather"):
        from . import calendar_api, weather

        prop = next((p for p in calendar_api.load_properties() if p.get("home") == stay.get("property_name")), {})
        lines = await weather.for_stay(stay, prop.get("city", ""), prop.get("state", ""))
        if lines:
            facts += "\n- Weather forecast for the start of their stay (Open-Meteo):\n" + "\n".join("  - " + x for x in lines)
            forecast_note = "used the Open-Meteo forecast"
        else:
            facts += "\n- Weather forecast: not available (more than 2 weeks away, or the service didn't answer). Talk about the season, not the forecast."
            forecast_note = "no forecast available, wrote about the season"
    convo = conversations.load(stay.get("id", "")) or {}
    thread = drafting._format_thread(convo.get("messages", [])) if convo.get("messages") else "(no messages yet)"
    samples = conversations.similar(ai.get("instructions", ""), stay.get("property_name", ""), k=4)
    lang = LANGS.get((stay.get("language") or "").lower()[:2], "")
    prompt = f"""<facts>
{facts}
</facts>

<conversation_so_far>
{thread}
</conversation_so_far>

<host_samples>
{chr(10).join('- ' + s['host'] for s in samples) or '(none yet)'}
</host_samples>

<instructions>
{ai.get('instructions', '')}
</instructions>

Tone: {TONES.get(ai.get('tone', 'warm'), TONES['warm'])}.
Length: at most {int(ai.get('max_words') or 80)} words.
{"Must include: " + ", ".join(ai.get('must', [])) + "." if ai.get('must') else ""}
{"Never mention: " + ", ".join(ai.get('never', [])) + "." if ai.get('never') else ""}
{f"Write in {lang}, the guest's language." if lang else "Write in the language the guest uses in the conversation (English if there's none)."}"""
    allowed = facts + "\n" + (ai.get("instructions") or "") + "\n" + " ".join(ai.get("must", []))
    system = SYSTEM.format(host=host)
    text, results = "", []
    for _attempt in range(2):
        try:
            text = (await drafting._ask(key, system, prompt)).strip()
        except drafting.DraftError as e:
            return "", f"Claude couldn't write it: {e}", False
        results = check(text, ai, vals, allowed)
        if all(ok for ok, _ in results):
            break
        prompt += "\n\nYour last try broke these rules, fix them: " + "; ".join(msg for ok, msg in results if not ok)
    ok = all(r for r, _ in results)
    notes = "; ".join(("OK: " if r else "FAILED: ") + m for r, m in results)
    if lang:
        notes += f"; asked to write in {lang}"
    if forecast_note:
        notes += f"; {forecast_note}"
    return text, notes, ok

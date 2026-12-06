"""One-time import of Felipe's Hospitable auto-messages (Dec 2026) into Savannah, all switched OFF.

Hospitable still sends these. Each one is switched over by hand from its editor:
  1) preview it with a real stay  2) turn it off in Hospitable  3) turn it on in Savannah.
Text is copied exactly from handoff/settings-messages/existing-messages.md (server/hospitable_messages.json).
"""

import json
import logging
from pathlib import Path

from sqlmodel import Session, select

from .db import get_setting, set_setting

log = logging.getLogger("savannah.import")
DONE_KEY = "messages_imported_2026_12"
TEXTS = Path(__file__).with_name("hospitable_messages.json")


def _t(timing: str, amount: int = 0, unit: str = "hours", at: str = "12:00", weekday: int = 0) -> dict:
    return {"timing": timing, "amount": amount, "unit": unit, "at": at, "condition": "always", "weekday": weekday}


def _homes(db: Session) -> tuple[str, str] | None:
    from . import calendar_api

    names = [p["home"] for p in calendar_api.load_properties()] or (calendar_api._load() or {}).get("homes", [])
    craftsman = next((n for n in names if "craftsman" in n.lower()), "")
    cottage = next((n for n in names if "cottage" in n.lower()), "")
    return (craftsman, cottage) if craftsman and cottage else None


WEATHER_KEY = "weather_forecast_added_2026_12"
WEATHER_AI = {
    "weather": True,
    "instructions": ("A short, warm note the day before they arrive about the weather for the first days of their stay, "
                     "using the forecast in the facts (in plain words; mention a temperature only if it helps, like a cold "
                     "night or snow). If snow or ice is likely, ask them to drive carefully. If there's no forecast, talk "
                     "about the season instead: in winter, that it can get cold and snowy; between May and November, the "
                     "South Pearl Street Farmers Market on Sundays. Mention the check-in time."),
}
WEATHER_NOTE = ("New AI-written message, off. Claude writes it for each stay with the Open-Meteo weather forecast "
                "(free, no key) and you OK each one. Stays more than 2 weeks out get a note about the season instead.")


def add_forecast(db: Session) -> None:
    """Dec 6, 2026: give the weather note the live forecast (Felipe said yes). Leaves it off and in Suggest."""
    from .scheduled import ScheduledRule

    if get_setting(db, WEATHER_KEY):
        return
    rule = db.exec(select(ScheduledRule).where(ScheduledRule.name == "Weather and seasonal note")).first()
    if rule:
        ai = json.loads(rule.ai_json or "{}")
        ai.update(WEATHER_AI)
        rule.ai_json = json.dumps(ai)
        rule.note = WEATHER_NOTE
        db.add(rule)
        db.commit()
    set_setting(db, WEATHER_KEY, "yes")


def run(db: Session) -> str:
    from .scheduled import ScheduledRule

    if get_setting(db, DONE_KEY):
        add_forecast(db)
        return "already done"
    homes = _homes(db)
    if not homes:
        return "waiting: homes not known yet (connect Hospitable)"  # tried again next start
    craftsman, cottage = homes
    texts = json.loads(TEXTS.read_text())
    DOOR = (" Door code: Hospitable's API returned no door code for any of your stays (checked Dec 5, 2026), so this"
            " message would wait for your OK every time. Keep it in Hospitable for now, or use a home field if the code never changes.")
    switch_note = "Imported from Hospitable, switched off. Hospitable still sends this: switch it over with the checklist."
    items = [
        dict(name="Trash collection tomorrow", body=texts["trash"], homes=[craftsman], mode="auto",
             triggers=[_t("weekly", at="16:00", weekday=1)],
             hosp=["Trash Collection Tomorrow", "trash collection is on Wednesdays"],
             note=switch_note + " Hospitable sends it every Tuesday; its send time wasn't in your file, so Savannah uses 4 PM. Change it if needed."),
        dict(name="After a new reservation", body=texts["after_booking"], homes=[], mode="auto",
             triggers=[_t("after_booking", 5, "minutes")],
             hosp=["After a new reservation", "Thanks for booking with us! Your reservation is confirmed"],
             note=switch_note + " The text says check-in instructions arrive “72 hours before”, but you chose 4 days. Change “72 hours” to “4 days” before switching it on."),
        dict(name="Check-in instructions", body=texts["checkin_craftsman"], homes=[craftsman], mode="auto",
             triggers=[_t("before_checkin", 96, "hours")],
             hosp=["Check-in instructions", "The house has a RED DOOR"],
             note=switch_note + DOOR),
        dict(name="Check-in instructions (Cottage)", body=texts["checkin_cottage"], homes=[cottage], mode="auto",
             triggers=[_t("before_checkin", 96, "hours")],
             hosp=["Check-in Instructions Cottage House", "You’re staying in the BACK house"],
             note=switch_note + DOOR + " Add the gate photo under Photos (a public https link) so it goes with the message."),
        dict(name="Restaurant recommendations", body=texts["restaurants"], homes=[], mode="auto",
             triggers=[_t("after_checkin", 3, "hours")],
             hosp=["Restaurant Recommendations", "Here are a few local favorites near the house"], note=switch_note),
        dict(name="Check-out instructions", body=texts["checkout"], homes=[], mode="auto",
             triggers=[_t("before_checkout", 24, "hours")],
             hosp=["Check-out instructions", "Our check-out instructions are quite simple"], note=switch_note),
        dict(name="Review request", body=texts["review"], homes=[], mode="auto",
             triggers=[_t("after_checkout", 72, "hours")],
             hosp=["Review request", "It was a pleasure hosting you in"], note=switch_note),
        dict(name="First morning", body="", homes=[], mode="suggest",
             triggers=[_t("after_checkin", 18, "hours")], hosp=["First morning"],
             note="Needs text: it wasn't in your file. It's also off in Hospitable."),
        dict(name="Landscaping tomorrow", body="", homes=[], mode="suggest",
             triggers=[_t("weekly", at="16:00", weekday=3)], hosp=["Landscaping Tomorrow"],
             note="Needs text: it wasn't in your file. It's also off in Hospitable. Send time 4 PM is a guess; change it if needed."),
        dict(name="Payment issue", body="", homes=[], mode="suggest",
             triggers=[_t("hospitable_only")], hosp=["Pre-Booking: Payment issue"],
             note="Needs text, and Savannah can't send it: Hospitable's API doesn't report payment issues. Keep it in Hospitable."),
    ]
    ai_weather = {
        "instructions": ("A short, warm note the day before they arrive about the season in our area: in winter, that it can get "
                         "cold and snowy and to drive carefully; between May and November, the South Pearl Street Farmers Market "
                         "on Sundays. Mention the check-in time."),
        "tone": "warm", "max_words": 70, "must": ["Guest first name"], "never": [], "fallback": "hold",
    }
    ai_weather.update(WEATHER_AI)
    have = {r.name for r in db.exec(select(ScheduledRule)).all()}
    if "Weather and seasonal note" not in have:
        db.add(ScheduledRule(
            name="Weather and seasonal note", body="", homes_json="[]", mode="suggest", active=False, kind="ai",
            triggers_json=json.dumps([_t("before_checkin", 1, "days", at="10:00")]), ai_json=json.dumps(ai_weather),
            note=WEATHER_NOTE,
        ))
    made = 0
    for it in items:
        if it["name"] in have:
            continue
        db.add(ScheduledRule(
            name=it["name"], body=it["body"], homes_json=json.dumps(it["homes"]), mode=it["mode"], active=False,
            triggers_json=json.dumps(it["triggers"]), kind="template",
            hosp_json=json.dumps({"title": it["hosp"][0], "match": it["hosp"]}),
            switch_json=json.dumps({"previewed": False, "hosp_off": False}), note=it["note"],
        ))
        made += 1
    db.commit()
    set_setting(db, DONE_KEY, f"imported {made} messages (off)")
    set_setting(db, WEATHER_KEY, "yes")
    log.info("imported %s Hospitable messages (off)", made)
    return f"imported {made}"

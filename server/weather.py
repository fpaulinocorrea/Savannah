"""Weather forecast for a stay, from Open-Meteo (free, no key, no account).

Only the home's city and state go to Open-Meteo (to find it on the map), then its map point (to get the forecast).
Forecasts reach 16 days ahead; a stay further out gets no forecast and the message talks about the season instead.
Results are cached for 3 hours so the planner never hammers the service.
"""

import json
import logging
import time
from datetime import date, timedelta

import httpx

from . import config

log = logging.getLogger("savannah.weather")
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEO_FILE = "weather_places.json"
FRESH = 3 * 3600
_cache: dict[tuple[float, float], tuple[float, dict]] = {}

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine",
    "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
    "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}

# WMO weather codes in plain words
CODES = {
    0: "clear skies", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "rain showers", 81: "rain showers",
    82: "heavy rain showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    99: "thunderstorms with hail",
}


def _places() -> dict:
    p = config.DATA_DIR / GEO_FILE
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except ValueError:
        return {}


async def locate(city: str, state: str) -> tuple[float, float] | None:
    """Map point for a city, saved after the first lookup."""
    if not city:
        return None
    key = f"{city}|{state}".lower()
    saved = _places()
    if key in saved:
        return tuple(saved[key])  # type: ignore[return-value]
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(GEO_URL, params={"name": city, "count": 10, "language": "en", "format": "json"})
        r.raise_for_status()
    results = r.json().get("results") or []
    want = STATES.get(state.upper(), state).lower() if state else ""
    hit = next((x for x in results if want and (x.get("admin1") or "").lower() == want), None) or (results[0] if results else None)
    if not hit:
        return None
    point = (round(hit["latitude"], 3), round(hit["longitude"], 3))
    saved[key] = point
    (config.DATA_DIR / GEO_FILE).write_text(json.dumps(saved, indent=1))
    return point


async def _daily(point: tuple[float, float]) -> dict:
    hit = _cache.get(point)
    if hit and time.time() - hit[0] < FRESH:
        return hit[1]
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(FORECAST_URL, params={
            "latitude": point[0], "longitude": point[1], "timezone": "auto", "forecast_days": 16,
            "temperature_unit": "fahrenheit", "precipitation_unit": "inch",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,snowfall_sum",
        })
        r.raise_for_status()
    daily = r.json().get("daily") or {}
    _cache[point] = (time.time(), daily)
    return daily


def describe(daily: dict, first: date, last: date) -> list[str]:
    """One plain line per day of the forecast that falls inside [first, last]."""
    out = []
    days = daily.get("time") or []
    for i, d in enumerate(days):
        try:
            day = date.fromisoformat(d)
        except ValueError:
            continue
        if not first <= day <= last:
            continue
        hi = daily["temperature_2m_max"][i]
        lo = daily["temperature_2m_min"][i]
        if hi is None or lo is None:
            continue
        words = CODES.get(daily["weather_code"][i], "mixed weather")
        rain = daily.get("precipitation_probability_max", [None] * len(days))[i]
        snow = daily.get("snowfall_sum", [0] * len(days))[i] or 0
        line = f"{day.strftime('%A %b')} {day.day}: {words}, high {round(hi)}°F, low {round(lo)}°F"
        if rain and rain >= 20:
            line += f", {rain}% chance of rain or snow"
        if snow >= 0.5:
            line += f", about {round(snow)} inches of snow"
        out.append(line)
    return out


async def for_stay(stay: dict, city: str, state: str, days: int = 3) -> list[str]:
    """Forecast lines for the first few days of the stay ([] when it's too far out or Open-Meteo is unreachable)."""
    try:
        arrive = date.fromisoformat((stay.get("arrival") or "")[:10])
        leave = date.fromisoformat((stay.get("departure") or "")[:10])
    except ValueError:
        return []
    if arrive > date.today() + timedelta(days=15):
        return []
    try:
        point = await locate(city, state)
        if not point:
            return []
        return describe(await _daily(point), arrive, min(leave, arrive + timedelta(days=days - 1)))
    except (httpx.HTTPError, KeyError, ValueError, IndexError) as e:
        log.warning("weather forecast unavailable: %s", e)
        return []

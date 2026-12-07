"""Commute time from a listing to the user's destination.

Public transport providers, tried in order:
  1. VBB REST (Berlin and Brandenburg only)            https://v6.vbb.transport.rest
  2. Transitous (all of Germany; MOTIS 2 API)          https://api.transitous.org
     Only enabled when net.PROJECT_URL is set: its policy requires a contact in the User-Agent,
     an open-source project and attribution (https://transitous.org/sources/).
  3. Straight-line estimate (always available, labelled "estimate").
Bike, walk and car always use the straight-line estimate.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

import net
from geo import haversine_m
from net import HttpError, get_json

BERLIN_BRANDENBURG_BOX = (51.3, 11.2, 53.6, 14.8)  # lat_min, lon_min, lat_max, lon_max
DETOUR = 1.3
SPEED_KMH = {"public_transport": 18, "bike": 15, "walk": 4.8, "car": 25}
OVERHEAD_MIN = {"public_transport": 10, "bike": 2, "walk": 0, "car": 8}


def next_weekday_8am(today: Optional[date] = None) -> datetime:
    """A typical commute departure: next Tuesday–Thursday at 08:00 local time (naive)."""
    day = (today or date.today()) + timedelta(days=1)
    while day.weekday() not in (1, 2, 3):
        day += timedelta(days=1)
    return datetime.combine(day, time(8, 0))


def _in_box(lat: float, lon: float) -> bool:
    lat_min, lon_min, lat_max, lon_max = BERLIN_BRANDENBURG_BOX
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def _minutes_between(start: str, end: str) -> Optional[int]:
    try:
        a, b = datetime.fromisoformat(start), datetime.fromisoformat(end)
    except (TypeError, ValueError):
        return None
    return round((b - a).total_seconds() / 60)


def vbb_minutes(origin, dest, departure: datetime, cache_dir) -> Optional[int]:
    data = get_json("https://v6.vbb.transport.rest/journeys", {
        "from.latitude": origin[0], "from.longitude": origin[1], "from.address": "Start",
        "to.latitude": dest[0], "to.longitude": dest[1], "to.address": "Destination",
        "departure": departure.strftime("%Y-%m-%dT%H:%M"), "results": 3, "pretty": "false",
    }, cache_dir=cache_dir, timeout=60)  # the public instance can take ~20 s
    best = None
    for journey in (data or {}).get("journeys", []):
        legs = journey.get("legs") or []
        if legs:
            minutes = _minutes_between(legs[0].get("departure") or legs[0].get("plannedDeparture"),
                                       legs[-1].get("arrival") or legs[-1].get("plannedArrival"))
            if minutes is not None and (best is None or minutes < best):
                best = minutes
    return best


def transitous_minutes(origin, dest, departure: datetime, cache_dir) -> Optional[int]:
    data = get_json("https://api.transitous.org/api/v1/plan", {
        "fromPlace": f"{origin[0]},{origin[1]}", "toPlace": f"{dest[0]},{dest[1]}",
        "time": departure.strftime("%Y-%m-%dT%H:%M:%S"), "arriveBy": "false",
    }, cache_dir=cache_dir)
    durations = [it.get("duration") for it in (data or {}).get("itineraries", []) if it.get("duration")]
    return round(min(durations) / 60) if durations else None


def estimate_minutes(origin, dest, transport: str) -> int:
    km = haversine_m(origin[0], origin[1], dest[0], dest[1]) / 1000 * DETOUR
    return round(km / SPEED_KMH[transport] * 60 + OVERHEAD_MIN[transport])


def commute(origin: tuple, dest: tuple, transport: str, cache_dir: Optional[Path] = None,
            departure: Optional[datetime] = None) -> dict:
    departure = departure or next_weekday_8am()
    if transport == "public_transport":
        providers = []
        if _in_box(*origin) and _in_box(*dest):
            providers.append(("VBB", vbb_minutes))
        if net.PROJECT_URL:
            providers.append(("Transitous", transitous_minutes))
        errors = []
        for name, fn in providers:
            try:
                minutes = fn(origin, dest, departure, cache_dir)
            except HttpError as exc:
                errors.append(str(exc))
                continue
            if minutes is not None:
                return {"minutes": minutes, "source": name, "estimate": False}
        result = {"minutes": estimate_minutes(origin, dest, transport), "source": "straight-line estimate",
                  "estimate": True}
        if errors:
            result["errors"] = errors
        return result
    return {"minutes": estimate_minutes(origin, dest, transport), "source": "straight-line estimate",
            "estimate": True}

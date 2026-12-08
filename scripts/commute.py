"""Commute time from a listing to the user's destination.

Only the finalists of a run are checked here (the triage model estimates the rest):
  1. Transitous (all of Germany, MOTIS 2 API, free for open-source non-commercial use)
     https://api.transitous.org — needs a contact URL in the User-Agent (net.PROJECT_URL) and
     attribution (https://transitous.org/sources/). Answers in well under a second; we wait at most 5 s.
  2. Fallback: the triage model's estimate, else a straight-line estimate (labelled "estimate").
After two failures in a row Transitous is skipped for the rest of the run, so an outage costs seconds, not minutes.
Bike, walk and car always use the straight-line estimate.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

import net
from geo import haversine_m
from net import HttpError, get_json

TIMEOUT_S = 5
MAX_FAILURES = 2
DETOUR = 1.3
SPEED_KMH = {"public_transport": 18, "bike": 15, "walk": 4.8, "car": 25}
OVERHEAD_MIN = {"public_transport": 10, "bike": 2, "walk": 0, "car": 8}
_failures = {"transitous": 0}


def reset_failures() -> None:
    _failures["transitous"] = 0


def next_weekday_8am(today: Optional[date] = None) -> datetime:
    """A typical commute departure: next Tuesday–Thursday at 08:00 local time (naive)."""
    day = (today or date.today()) + timedelta(days=1)
    while day.weekday() not in (1, 2, 3):
        day += timedelta(days=1)
    return datetime.combine(day, time(8, 0))


def _last_sunday(year: int, month: int) -> date:
    day = date(year, month, 31)
    return day - timedelta(days=(day.weekday() + 1) % 7)


def german_time_to_utc(local: datetime) -> datetime:
    """Naive German local time -> naive UTC (CET +1, CEST +2 from the last Sunday of March to that of October)."""
    summer = _last_sunday(local.year, 3) <= local.date() < _last_sunday(local.year, 10)
    return local - timedelta(hours=2 if summer else 1)


def transitous_route(origin, dest, departure: datetime, cache_dir) -> Optional[dict]:
    """Fastest itinerary: {"minutes", "transfers"} or None."""
    data = get_json("https://api.transitous.org/api/v1/plan", {
        "fromPlace": f"{origin[0]},{origin[1]}", "toPlace": f"{dest[0]},{dest[1]}",
        "time": german_time_to_utc(departure).strftime("%Y-%m-%dT%H:%M:%SZ"),  # the API wants UTC
    }, cache_dir=cache_dir, timeout=TIMEOUT_S)
    best = None
    for it in (data or {}).get("itineraries", []):
        if it.get("duration") and (best is None or it["duration"] < best["duration"]):
            best = it
    if best is None:
        return None
    return {"minutes": round(best["duration"] / 60), "transfers": best.get("transfers")}


def estimate_minutes(origin, dest, transport: str) -> int:
    km = haversine_m(origin[0], origin[1], dest[0], dest[1]) / 1000 * DETOUR
    return round(km / SPEED_KMH[transport] * 60 + OVERHEAD_MIN[transport])


def commute(origin: tuple, dest: tuple, transport: str, cache_dir: Optional[Path] = None,
            departure: Optional[datetime] = None, fallback: Optional[dict] = None) -> dict:
    """`fallback` = an earlier estimate (e.g. from triage) used when Transitous cannot answer."""
    def estimate(errors=None):
        if fallback and fallback.get("minutes") is not None:
            result = dict(fallback, estimate=True)
        else:
            result = {"minutes": estimate_minutes(origin, dest, transport), "source": "straight-line estimate",
                      "estimate": True}
        if errors:
            result["errors"] = errors
        return result

    if transport != "public_transport":
        return estimate()
    if not net.PROJECT_URL or _failures["transitous"] >= MAX_FAILURES:
        return estimate()
    try:
        route = transitous_route(origin, dest, departure or next_weekday_8am(), cache_dir)
    except (HttpError, OSError, ValueError) as exc:
        _failures["transitous"] += 1
        return estimate([str(exc)[:120]])
    _failures["transitous"] = 0
    if route is None:
        return estimate(["no route found"])
    return {"minutes": route["minutes"], "transfers": route["transfers"], "source": "Transitous", "estimate": False}

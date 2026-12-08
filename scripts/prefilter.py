"""Result-page stage: filter and rank listings using only what the search results show.

Nothing here opens a listing. Clear mismatches are rejected before any page load; the rest are ranked so a
run opens the most promising listings first. Unknown values never reject and score neutral.
"""
from __future__ import annotations

import math
import re
from typing import Optional

from listing import parse_de_number

SWAP_TITLE_RE = re.compile(r"^\s*tauschwohnung", re.IGNORECASE)
WBS_TITLE_RE = re.compile(r"\bWBS\b|wohnberechtigungsschein", re.IGNORECASE)
NO_WBS_RE = re.compile(r"(kein|ohne)(en)?\s+WBS", re.IGNORECASE)
NEUTRAL = 0.5
# Weights of the pre-open rank (0-100). Distance only counts when a centre point is known.
RANK_WEIGHTS = {"distance": 40, "price": 30, "size": 20, "photos": 10}


def result_record(entry: dict) -> dict:
    """Compact store record from one extract_results.js entry."""
    lid = str(entry["id"])
    return {
        "id": lid,
        "url": f"https://www.immobilienscout24.de/expose/{lid}",
        "title": entry.get("title"),
        "address": entry.get("address"),
        "lat": entry.get("lat"),
        "lon": entry.get("lon"),
        "result_warm_rent": parse_de_number(entry.get("warmRent")),
        "result_cold_rent": parse_de_number(entry.get("coldRent")),
        "rooms": parse_de_number(entry.get("rooms")),
        "living_space": parse_de_number(entry.get("livingSpace")),
        "private_offer": entry.get("privateOffer"),
        "result_photo_count": entry.get("photoCount"),
        "result_plus_only": bool(entry.get("plusOnly")),
        "source": "results",
    }


def result_reasons(record: dict, profile: dict) -> list[str]:
    """Hard-filter reasons that the result page alone can prove (same codes as hard_filter.REASONS)."""
    s, household = profile.get("search") or {}, profile.get("household") or {}
    reasons = []
    title = record.get("title") or ""
    if s.get("exclude_swap_listings", True) and SWAP_TITLE_RE.search(title):
        reasons.append("swap_listing")
    budget = s.get("warm_rent_max")
    warm, cold = record.get("result_warm_rent"), record.get("result_cold_rent")
    if budget and ((warm is not None and warm > budget) or (cold is not None and cold > budget)):
        reasons.append("over_budget")
    rooms = record.get("rooms")
    if rooms is not None and s.get("rooms_min") and rooms < s["rooms_min"]:
        reasons.append("too_few_rooms")
    if rooms is not None and s.get("rooms_max") and rooms > s["rooms_max"]:
        reasons.append("too_many_rooms")
    size = record.get("living_space")
    if size is not None and s.get("living_space_min") and size < s["living_space_min"]:
        reasons.append("too_small")
    if not household.get("has_wbs") and WBS_TITLE_RE.search(title) and not NO_WBS_RE.search(title):
        reasons.append("wbs_required")
    return reasons


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def rank(record: dict, profile: dict, center: Optional[dict] = None, radius_km: Optional[float] = None) -> float:
    """Pre-open score 0-100. A rough guess to decide what to open first, not the final score."""
    s = profile.get("search") or {}
    parts = {}
    if center and record.get("lat") is not None and record.get("lon") is not None:
        d = distance_km(center["lat"], center["lon"], record["lat"], record["lon"])
        parts["distance"] = max(0.0, 1 - d / (radius_km or 10.0))
    else:
        parts["distance"] = NEUTRAL
    budget = s.get("warm_rent_max")
    warm = record.get("result_warm_rent")
    if warm is None and record.get("result_cold_rent") is not None:
        warm = record["result_cold_rent"] * 1.25  # rough warm estimate from cold rent
    parts["price"] = (0.5 + 0.5 * max(0.0, min(1.0, (budget - warm) / (0.3 * budget)))) if budget and warm else NEUTRAL
    size, size_min = record.get("living_space"), s.get("living_space_min")
    parts["size"] = min(1.0, size / (size_min * 1.4)) if size and size_min else NEUTRAL
    photos = record.get("result_photo_count")
    parts["photos"] = NEUTRAL if photos is None else 1.0 if photos >= (s.get("min_photos") or 1) else 0.3
    return round(sum(RANK_WEIGHTS[k] * v for k, v in parts.items()), 1)

"""Deterministic, explainable base score (0–100) for a listing.

Weights (points):
  price     25  how far under budget the warm rent is
  area      40  the user's ranked area priorities (weights 3-2-1 by rank, then 1)
  commute   20  minutes vs the user's maximum (moved to area when there is no commute criterion)
  features  10  "preferred" features that are present
  style      5  lively vs residential, from the density of bars/cafés nearby
Every criterion returns a 0–1 value plus a short explanation; unknown data scores 0.5 ("neutral")
so missing information neither helps nor hurts.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

NEUTRAL = 0.5
ROUTE_TOLERANCE, ESTIMATE_TOLERANCE = 1.15, 1.25
TRANSFER_PENALTY = 0.25  # commute part, per transfer above the maximum
SAFETY_VALUE = {"lower": 1.0, "average": 0.6, "higher": 0.2}
DATASETS = Path(__file__).resolve().parent.parent / "datasets" / "safety"


def _linear(value: float, good: float, bad: float) -> float:
    """1.0 at `good` or better, 0.0 at `bad` or worse, linear in between."""
    if good == bad:
        return 1.0 if value <= good else 0.0
    t = (value - good) / (bad - good)
    return max(0.0, min(1.0, 1 - t))


def safety_tier(listing: dict) -> tuple[Optional[str], str]:
    """Look up datasets/safety/<city>.json: {"source","year","licence","areas": {name: tier}}."""
    city = (listing.get("city") or "").strip().lower()
    path = DATASETS / f"{city}.json"
    if not city or not path.exists():
        return None, "no safety data for this city"
    data = json.loads(path.read_text(encoding="utf-8"))
    areas = {k.lower(): v for k, v in (data.get("areas") or {}).items()}
    for name in (listing.get("neighbourhood"), listing.get("district"), "*"):
        if name and name.lower() in areas:
            level = "city-wide" if name == "*" else "area"
            return areas[name.lower()], f"{data.get('source')} {data.get('year')} ({level})"
    return None, "area not in safety data"


def area_criterion(name: str, area: dict, listing: dict, profile: dict) -> tuple[float, str]:
    if not area or area.get("error"):
        return NEUTRAL, "no area data"
    if name == "transit":
        minutes = area.get("transit_walk_min")
        limit = (profile.get("area") or {}).get("transit_max_walk_minutes") or 10
        if minutes is None:
            return 0.0, "no station within 1.5 km"
        return _linear(minutes, limit, limit * 2), f"{area.get('transit_kind') or 'station'} ~{minutes} min walk"
    if name == "supermarket":
        m = area.get("supermarket_m")
        return (0.0, "no supermarket within 1 km") if m is None else (_linear(m, 400, 1000), f"supermarket ~{m} m")
    if name == "green_space":
        m = area.get("park_m")
        return (0.0, "no park within 1 km") if m is None else (_linear(m, 300, 1000), f"park ~{m} m")
    if name == "schools_kitas":
        n = area.get("schools_kitas_1km") or 0
        return min(1.0, n / 3), f"{n} schools/Kitas within 1 km"
    if name == "nightlife":
        n = area.get("nightlife_400m") or 0
        return min(1.0, n / 20), f"{n} bars/cafés/restaurants within 400 m"
    if name == "quiet":
        n = area.get("nightlife_400m") or 0
        return _linear(n, 3, 25), f"{n} bars/cafés/restaurants within 400 m"
    if name == "safety":
        tier, source = safety_tier(listing)
        if tier is None:
            return NEUTRAL, source
        return SAFETY_VALUE.get(tier, NEUTRAL), f"crime level {tier} ({source})"
    return NEUTRAL, "unknown criterion"


def score(listing: dict, profile: dict) -> dict:
    search, area_prefs = profile.get("search") or {}, profile.get("area") or {}
    location = profile.get("location") or {}
    area = listing.get("area") or {}
    parts: dict = {}

    # Price
    budget, warm = search.get("warm_rent_max"), listing.get("warm_rent")
    if budget and warm:
        parts["price"] = (_linear(warm / budget, 0.7, 1.0), f"{warm:.0f} € of {budget} € budget")
    else:
        parts["price"] = (NEUTRAL, "warm rent unknown")

    # Commute
    has_commute = location.get("mode") in ("commute", "both")
    commute = listing.get("commute") or {}
    max_transfers = (location.get("commute") or {}).get("max_transfers")
    if has_commute:
        limit = (location.get("commute") or {}).get("max_minutes") or 30
        minutes = commute.get("minutes")
        if minutes is None:
            parts["commute"] = (NEUTRAL, "commute unknown")
        else:
            label = f"{minutes} min ({'estimate' if commute.get('estimate') else commute.get('source')})"
            value = _linear(minutes, limit * 0.5, limit * 1.2)
            transfers = commute.get("transfers")
            if transfers is not None:
                label += f", {transfers} transfer{'s' if transfers != 1 else ''}"
                if max_transfers is not None and transfers > max_transfers:
                    value = max(0.0, value - TRANSFER_PENALTY * (transfers - max_transfers))
            parts["commute"] = (value, label)

    # Area priorities, weighted by rank
    priorities = area_prefs.get("priorities") or []
    area_values = []
    for rank, name in enumerate(priorities):
        weight = (3, 2, 1)[rank] if rank < 3 else 1
        value, why = area_criterion(name, area, listing, profile)
        area_values.append((weight, value))
        parts[f"area:{name}"] = (value, why)
    area_value = (sum(w * v for w, v in area_values) / sum(w for w, _ in area_values)) if area_values else NEUTRAL

    # Preferred features present
    preferred = [f for f in ("fitted_kitchen", "balcony", "elevator") if search.get(f) == "preferred"]
    if preferred:
        hits = sum(1 for f in preferred if listing.get(f) is True)
        parts["features"] = (hits / len(preferred), f"{hits}/{len(preferred)} preferred features")
    else:
        parts["features"] = (1.0, "no preferred features set")

    # Style
    style = area_prefs.get("style")
    if style in ("lively", "residential") and area and not area.get("error"):
        n = area.get("nightlife_400m") or 0
        value = min(1.0, n / 20) if style == "lively" else _linear(n, 3, 25)
        parts["style"] = (value, f"{style} wanted, {n} bars/cafés nearby")
    else:
        parts["style"] = (1.0 if style == "flexible" else NEUTRAL, f"style {style or 'not set'}")

    weights = {"price": 25, "area": 40, "commute": 20, "features": 10, "style": 5}
    if not has_commute:
        weights["area"] += weights.pop("commute")
    total = (
        weights["price"] * parts["price"][0]
        + weights["area"] * area_value
        + weights.get("commute", 0) * (parts["commute"][0] if has_commute else 0)
        + weights["features"] * parts["features"][0]
        + weights["style"] * parts["style"][0]
    )
    # A real route may exceed the limit by 15 %; a rough estimate by 25 % before the listing is dropped.
    tolerance = ESTIMATE_TOLERANCE if commute.get("estimate") else ROUTE_TOLERANCE
    over_limit = bool(has_commute and commute.get("minutes") is not None
                      and commute["minutes"] > (location.get("commute") or {}).get("max_minutes", 999) * tolerance)
    # Real routes: more transfers than allowed drops the listing; estimates get one transfer of slack.
    transfers = commute.get("transfers")
    transfers_over = bool(has_commute and max_transfers is not None and transfers is not None
                          and transfers > max_transfers + (1 if commute.get("estimate") else 0))
    return {
        "transfers_over_limit": transfers_over,
        "base_score": round(total),
        "weights": weights,
        "parts": {k: {"value": round(v, 2), "why": why} for k, (v, why) in parts.items()},
        "commute_over_limit": over_limit,
    }

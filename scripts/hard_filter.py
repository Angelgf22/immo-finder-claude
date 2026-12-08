"""Deterministic filters on numbers and structured flags.

A listing is rejected only on a clear, known mismatch. Missing data never rejects: it is listed in
`unknowns` and left to the Haiku triage, which reads the description.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

# Reasons are machine-readable so reports can count them.
REASONS = {
    "inactive": "listing removed or deactivated",
    "swap_listing": "apartment swap (Tauschwohnung)",
    "too_few_photos": "fewer photos than required",
    "over_budget": "warm rent above budget",
    "too_few_rooms": "fewer rooms than required",
    "too_many_rooms": "more rooms than wanted",
    "too_small": "living space below minimum",
    "deposit_too_high": "deposit above maximum",
    "available_too_late": "available after the latest move-in date",
    "temporary_rental": "temporary rental, long-term wanted",
    "no_fitted_kitchen": "no fitted kitchen",
    "no_balcony": "no balcony",
    "no_elevator": "no elevator",
    "ground_floor": "ground floor or basement",
    "high_floor_no_elevator": "floor too high without an elevator",
    "wbs_required": "WBS certificate required",
    "no_pets": "pets not allowed",
}


def _date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def hard_filter(listing: dict, profile: dict, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    search = profile.get("search", {})
    household = profile.get("household", {})
    reasons: list[str] = []
    unknowns: list[str] = []
    flags: list[str] = []

    def need(field: str) -> bool:
        if listing.get(field) is None:
            unknowns.append(field)
            return False
        return True

    if listing.get("active") is False or listing.get("removed"):
        return {"verdict": "reject", "reasons": ["inactive"], "unknowns": [], "flags": []}

    if search.get("exclude_swap_listings", True):
        if listing.get("swap_title"):
            reasons.append("swap_listing")
        elif listing.get("swap_mentioned"):
            unknowns.append("swap")

    min_photos = search.get("min_photos") or 0
    if need("photo_count") and listing["photo_count"] < min_photos:
        reasons.append("too_few_photos")

    budget = search.get("warm_rent_max")
    if budget:
        if listing.get("warm_rent") is not None:
            if listing["warm_rent"] > budget:
                reasons.append("over_budget")
            elif listing.get("warm_rent_estimated"):
                flags.append("warm_rent_estimated")
        elif listing.get("cold_rent") is not None and listing["cold_rent"] > budget:
            reasons.append("over_budget")
        else:
            unknowns.append("warm_rent")

    rooms_min, rooms_max = search.get("rooms_min"), search.get("rooms_max")
    if (rooms_min or rooms_max) and need("rooms"):
        if rooms_min and listing["rooms"] < rooms_min:
            reasons.append("too_few_rooms")
        if rooms_max and listing["rooms"] > rooms_max:
            reasons.append("too_many_rooms")

    if search.get("living_space_min") and need("living_space"):
        if listing["living_space"] < search["living_space_min"]:
            reasons.append("too_small")

    if search.get("deposit_max") and listing.get("deposit") is not None:
        if listing["deposit"] > search["deposit_max"]:
            reasons.append("deposit_too_high")

    latest = _date((search.get("move_in") or {}).get("latest"))
    available = _date(listing.get("available_from"))
    if latest:
        if available:
            if available > latest:
                reasons.append("available_too_late")
        elif listing.get("available_kind") != "negotiable":
            unknowns.append("available_from")

    if search.get("duration") == "long_term" and listing.get("limited"):
        reasons.append("temporary_rental")

    for field, reason in (("fitted_kitchen", "no_fitted_kitchen"), ("balcony", "no_balcony"), ("elevator", "no_elevator")):
        if search.get(field) == "required":
            if listing.get(field) is False:
                reasons.append(reason)
            elif listing.get(field) is None:
                unknowns.append(field)

    level, kind = listing.get("floor_level"), listing.get("floor_kind")
    if search.get("no_ground_floor"):
        if kind in ("ground", "basement"):
            reasons.append("ground_floor")
        elif kind in (None, "raised_ground"):
            unknowns.append("floor")  # triage reads "Erdgeschoss" / "Hochparterre" in the text
    max_floor = search.get("max_floor_without_elevator")
    if max_floor is not None and listing.get("elevator") is not True:
        high = (level is not None and level > max_floor) or (kind == "top" and level is None)
        if high and listing.get("elevator") is False and level is not None:
            reasons.append("high_floor_no_elevator")
        elif high or level is None:
            unknowns.append("floor_and_elevator")

    if listing.get("wbs_required") and not household.get("has_wbs"):
        reasons.append("wbs_required")
    elif listing.get("wbs_mentioned") and not household.get("has_wbs"):
        unknowns.append("wbs")

    if (household.get("pets") or "none") != "none" and listing.get("pets") == "not_allowed":
        reasons.append("no_pets")

    plus_until = listing.get("plus_only_until")
    if plus_until and not profile.get("immoscout_plus"):
        try:
            if datetime.fromisoformat(plus_until) > now:
                flags.append("plus_only")
        except ValueError:
            pass

    return {
        "verdict": "reject" if reasons else "pass",
        "reasons": reasons,
        "unknowns": sorted(set(unknowns)),
        "flags": flags,
    }

"""Scam-risk indicator per listing: 🟢 low · 🟡 medium · 🔴 high, with the signals behind it.

A rough, explainable guide, not a verdict. Strong signals count 2 points, weak ones 1:
high from 4 points, medium from 2. Hidden addresses or few photos alone are common in genuine ads,
so they only ever reach "medium" together.
"""
from __future__ import annotations

from statistics import median
from typing import Iterable, Optional

MIN_REFERENCE_SAMPLES = 15
FAR_BELOW, BELOW = 0.55, 0.70  # share of the typical €/m² in this city
SHORT_TEXT_CHARS = 150
EMOJI = {"low": "🟢", "medium": "🟡", "high": "🔴"}


def rent_per_m2(listing: dict) -> Optional[float]:
    warm, size = listing.get("warm_rent"), listing.get("living_space")
    if warm and size and size > 0:
        return warm / size
    return None


def rent_reference(listings: Iterable[dict], city: Optional[str]) -> Optional[float]:
    """Median warm rent per m² of the listings opened so far in this city (None until enough samples)."""
    values = [v for l in listings
              if l.get("extractor_version") is not None and (not city or l.get("city") == city)
              for v in [rent_per_m2(l)] if v]
    return median(values) if len(values) >= MIN_REFERENCE_SAMPLES else None


def scam_risk(listing: dict, reference: Optional[float]) -> dict:
    strong, weak = [], []
    for signal in (listing.get("triage") or {}).get("scam_signals") or []:
        strong.append(str(signal)[:100])
    per_m2 = rent_per_m2(listing)
    if reference and per_m2:
        if per_m2 < reference * FAR_BELOW:
            strong.append(f"rent far below the usual for this city ({per_m2:.0f} vs ~{reference:.0f} €/m²)")
        elif per_m2 < reference * BELOW:
            weak.append(f"rent well below the usual for this city ({per_m2:.0f} vs ~{reference:.0f} €/m²)")
    cold, deposit = listing.get("cold_rent"), listing.get("deposit")
    if cold and deposit and deposit > cold * 3 + 1:
        strong.append("deposit above the legal maximum of 3 cold rents")
    photos = listing.get("photo_count")
    if photos is not None and photos < 3:
        weak.append(f"only {photos} photo{'s' if photos != 1 else ''}")
    if listing.get("lat") is None:
        weak.append("address hidden")
    text = listing.get("description_excerpt")
    if text is not None and len(text) < SHORT_TEXT_CHARS:
        weak.append("very short description")
    points = 2 * len(strong) + len(weak)
    level = "high" if points >= 4 else "medium" if points >= 2 else "low"
    return {"level": level, "emoji": EMOJI[level], "signals": strong + weak}

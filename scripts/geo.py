"""Geocoding, distances and area facts (OpenStreetMap: Nominatim + Overpass)."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

from net import HttpError, get_json

NOMINATIM = "https://nominatim.openstreetmap.org/search"
AREA_TIMEOUT_S = 15
AREA_MAX_FAILURES = 2
_area_failures = {"count": 0}
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
WALK_M_PER_MIN = 80  # ~4.8 km/h
STRAIGHT_TO_WALK = 1.25  # streets are not straight lines


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def walk_minutes(distance_m: Optional[float]) -> Optional[int]:
    if distance_m is None:
        return None
    return max(1, round(distance_m * STRAIGHT_TO_WALK / WALK_M_PER_MIN))


def geocode(query: str, cache_dir: Optional[Path]) -> Optional[tuple[float, float]]:
    results = get_json(NOMINATIM, {"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "de"},
                       cache_dir=cache_dir)
    if isinstance(results, list) and results:
        return float(results[0]["lat"]), float(results[0]["lon"])
    return None


def locate_listing(listing: dict, cache_dir: Optional[Path]) -> Optional[dict]:
    """Exact coordinates when the listing has them, otherwise postcode/neighbourhood centroid."""
    if listing.get("lat") is not None and listing.get("lon") is not None:
        return {"lat": listing["lat"], "lon": listing["lon"], "precision": "exact"}
    city = listing.get("city") or ""
    for query in (f"{listing.get('postcode') or ''} {city}", f"{listing.get('neighbourhood') or ''}, {city}",
                  f"{listing.get('district') or ''}, {city}"):
        if query.strip(" ,") and query.strip(" ,") != city:
            point = geocode(query.strip(" ,"), cache_dir)
            if point:
                return {"lat": point[0], "lon": point[1], "precision": "area"}
    return None


def _overpass_query(lat: float, lon: float) -> str:
    def around(radius: int, selector: str) -> str:
        return f"nwr{selector}(around:{radius},{lat},{lon});"

    parts = [
        around(1500, '["railway"~"^(station|halt|tram_stop)$"]'),
        around(1500, '["station"="subway"]'),
        around(1000, '["shop"~"^(supermarket|discount)$"]'),
        around(1000, '["leisure"="park"]'),
        around(400, '["amenity"~"^(bar|pub|restaurant|cafe|nightclub|biergarten)$"]'),
        around(1000, '["amenity"~"^(kindergarten|school)$"]'),
    ]
    return f"[out:json][timeout:{AREA_TIMEOUT_S}];({''.join(parts)});out center tags;"


def area_facts(lat: float, lon: float, cache_dir: Optional[Path]) -> dict:
    """Nearest transit stop, supermarket, park; counts of nightlife spots and schools/Kitas."""
    lat_r, lon_r = round(lat, 3), round(lon, 3)  # ~100 m grid: neighbours share the cache
    query = _overpass_query(lat_r, lon_r)
    data, last_error = None, None
    for endpoint in OVERPASS_ENDPOINTS:  # public instances are often overloaded (502/504/429)
        try:
            data = get_json(endpoint, data={"data": query}, cache_dir=cache_dir, timeout=AREA_TIMEOUT_S)
            break
        except HttpError as exc:
            last_error = exc
            if exc.status not in (None, 429, 502, 503, 504):
                raise
    if data is None:
        raise last_error
    nearest = {"transit": None, "supermarket": None, "park": None}
    counts = {"nightlife_400m": 0, "schools_kitas_1km": 0}
    transit_kind = None
    for el in (data or {}).get("elements", []):
        tags = el.get("tags", {})
        e_lat = el.get("lat") or (el.get("center") or {}).get("lat")
        e_lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if e_lat is None:
            continue
        dist = haversine_m(lat, lon, e_lat, e_lon)

        def keep(key: str):
            if nearest[key] is None or dist < nearest[key]:
                nearest[key] = dist
                return True
            return False

        if tags.get("railway") in ("station", "halt", "tram_stop") or tags.get("station") == "subway":
            if keep("transit"):
                transit_kind = "tram" if tags.get("railway") == "tram_stop" else (
                    "U-Bahn" if tags.get("station") == "subway" or tags.get("subway") == "yes" else "train/S-Bahn")
        elif tags.get("shop") in ("supermarket", "discount"):
            keep("supermarket")
        elif tags.get("leisure") == "park":
            keep("park")
        elif tags.get("amenity") in ("kindergarten", "school"):
            counts["schools_kitas_1km"] += 1
        elif tags.get("amenity"):
            counts["nightlife_400m"] += 1
    return {
        "transit_walk_min": walk_minutes(nearest["transit"]),
        "transit_kind": transit_kind,
        "supermarket_m": round(nearest["supermarket"]) if nearest["supermarket"] is not None else None,
        "park_m": round(nearest["park"]) if nearest["park"] is not None else None,
        **counts,
        "source": "OpenStreetMap (Overpass)",
    }


def safe_area_facts(lat: float, lon: float, cache_dir: Optional[Path]) -> dict:
    """Area facts, or {"error": ...}. After two failed listings in a row the rest of the run skips Overpass."""
    if _area_failures["count"] >= AREA_MAX_FAILURES:
        return {"error": "skipped: OpenStreetMap area service unavailable this run"}
    try:
        facts = area_facts(lat, lon, cache_dir)
    except HttpError as exc:
        _area_failures["count"] += 1
        return {"error": str(exc)}
    _area_failures["count"] = 0
    return facts

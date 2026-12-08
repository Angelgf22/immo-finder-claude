#!/usr/bin/env python3
"""Build the ImmoScout24 search URL(s) for a profile, so the user does not have to set filters by hand.

    python search_url.py build --profile P [--cache DIR]

Prints JSON: {"urls": [{"label", "url"}], "fallback": {...} | null, "center": {...} | null,
"radius_km": n | null, "filters": [...], "notes": [...]}.

URL format (checked on the live site, 2026-12):
- City:      /Suche/de/<state-slug>/<city-slug>/wohnung-mieten
- District:  /Suche/de/berlin/berlin/<district-slug>/wohnung-mieten   (one URL per district)
- Radius:    /Suche/radius/wohnung-mieten?geocoordinates=<lat>;<lon>;<km>
- Filters:   price=-1300.0&pricetype=calculatedtotalrent (warm rent), numberofrooms=2.0-[3.0],
             livingspace=50.0-, equipment=builtinkitchen,balcony,lift, sorting=2 (newest first)
An unknown city slug answers HTTP 410, so every city URL comes with a radius fallback.
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE = "https://www.immobilienscout24.de"
CITY_STATES = {"berlin": "berlin", "hamburg": "hamburg", "bremen": "bremen"}
# Straight-line km a commuter covers per minute of door-to-door time (generous: the radius only pre-selects;
# the real commute is checked later).
KM_PER_MINUTE = {"public_transport": 0.3, "bike": 0.25, "walk": 0.07, "car": 0.5}
MIN_RADIUS_KM, MAX_RADIUS_KM, CITY_FALLBACK_RADIUS_KM = 2.0, 30.0, 10.0
EQUIPMENT = (("fitted_kitchen", "builtinkitchen", "fitted kitchen"), ("balcony", "balcony", "balcony / terrace"),
             ("elevator", "lift", "elevator"))


def slug(name: str) -> str:
    """'Treptow-Köpenick' -> 'treptow-koepenick', 'Frankfurt am Main' -> 'frankfurt-am-main'."""
    text = name.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    out = "".join(c if c.isalnum() else "-" for c in text)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")


def _num(value: float) -> str:
    return f"{float(value):.1f}"


def filter_params(profile: dict) -> tuple[dict, list[str]]:
    s = profile.get("search") or {}
    params, described = {}, []
    if s.get("warm_rent_max"):
        params["price"] = f"-{_num(s['warm_rent_max'])}"
        params["pricetype"] = "calculatedtotalrent"
        described.append(f"warm rent up to {s['warm_rent_max']:g} €")
    if s.get("rooms_min") or s.get("rooms_max"):
        params["numberofrooms"] = f"{_num(s['rooms_min']) if s.get('rooms_min') else ''}-" \
                                  f"{_num(s['rooms_max']) if s.get('rooms_max') else ''}"
        lo, hi = s.get("rooms_min"), s.get("rooms_max")
        described.append(f"{lo:g}–{hi:g} rooms" if lo and hi else f"from {lo:g} rooms" if lo else f"up to {hi:g} rooms")
    if s.get("living_space_min"):
        params["livingspace"] = f"{_num(s['living_space_min'])}-"
        described.append(f"from {s['living_space_min']:g} m²")
    equipment = [code for key, code, _ in EQUIPMENT if s.get(key) == "required"]
    described += [label for key, _, label in EQUIPMENT if s.get(key) == "required"]
    if equipment:
        params["equipment"] = ",".join(equipment)
    params["sorting"] = "2"
    return params, described


def _url(path: str, params: dict) -> str:
    return f"{BASE}{path}?{urllib.parse.urlencode(params, safe=',;-')}"


def radius_km(commute_cfg: dict) -> float:
    per_min = KM_PER_MINUTE.get(commute_cfg.get("transport") or "public_transport", 0.3)
    km = float(commute_cfg.get("max_minutes") or 30) * per_min
    return round(max(MIN_RADIUS_KM, min(MAX_RADIUS_KM, km)), 1)


def radius_url(lat: float, lon: float, km: float, params: dict) -> str:
    return _url("/Suche/radius/wohnung-mieten", dict(params, geocoordinates=f"{lat:.4f};{lon:.4f};{km:g}"))


def lookup(query: str, cache: Optional[Path]) -> Optional[dict]:
    """Nominatim: coordinates and state of a place in Germany (cached)."""
    from geo import NOMINATIM
    from net import HttpError, get_json
    try:
        results = get_json(NOMINATIM, {"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "de",
                                       "addressdetails": 1}, cache_dir=cache, timeout=10)
    except (HttpError, OSError, ValueError):
        return None
    if not isinstance(results, list) or not results:
        return None
    top = results[0]
    return {"lat": float(top["lat"]), "lon": float(top["lon"]), "state": (top.get("address") or {}).get("state")}


def build(profile: dict, cache: Optional[Path] = None, lookup_fn=lookup) -> dict:
    params, described = filter_params(profile)
    loc = profile.get("location") or {}
    city = (loc.get("city") or "").strip()
    mode = loc.get("mode") or "districts"
    districts = [d for d in loc.get("districts") or [] if d]
    commute_cfg = loc.get("commute") or {}
    urls, notes, center, km, fallback = [], [], None, None, None

    city_key = slug(city)
    state_slug = CITY_STATES.get(city_key)
    city_point = None
    if not state_slug and city:
        city_point = lookup_fn(city, cache)
        if city_point and city_point.get("state"):
            state_slug = slug(city_point["state"])

    if mode in ("districts", "both") and districts and state_slug:
        for d in districts:
            urls.append({"label": d, "url": _url(f"/Suche/de/{state_slug}/{city_key}/{slug(d)}/wohnung-mieten", params)})
        if city_key != "berlin":
            notes.append("District URLs outside Berlin are unverified; if one shows no results list, use the fallback.")
    elif mode in ("commute", "both") and commute_cfg.get("destination"):
        point = lookup_fn(commute_cfg["destination"], cache)
        if point:
            km = radius_km(commute_cfg)
            center = {"lat": point["lat"], "lon": point["lon"]}
            urls.append({"label": f"{km:g} km around the commute destination",
                         "url": radius_url(point["lat"], point["lon"], km, params)})
        else:
            notes.append("Commute destination not found on OpenStreetMap; searching the whole city instead.")
    if not urls and state_slug and city_key:
        urls.append({"label": city, "url": _url(f"/Suche/de/{state_slug}/{city_key}/wohnung-mieten", params)})

    if city:
        point = city_point or (lookup_fn(city, cache) if city_key in CITY_STATES and not center else None)
        if point:
            fallback = {"label": f"{CITY_FALLBACK_RADIUS_KM:g} km around {city}",
                        "url": radius_url(point["lat"], point["lon"], CITY_FALLBACK_RADIUS_KM, params)}
    if not urls and fallback:
        urls.append(fallback)
        fallback = None
    if not urls:
        notes.append("Could not build a search URL: ask the user to open their search on ImmoScout24.")
    return {"urls": urls, "fallback": fallback, "center": center, "radius_km": km,
            "filters": described, "notes": notes}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build"); p.add_argument("--profile", required=True); p.add_argument("--cache")
    args = parser.parse_args(argv)
    profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    print(json.dumps(build(profile, Path(args.cache) if args.cache else None), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

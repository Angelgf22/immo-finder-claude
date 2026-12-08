#!/usr/bin/env python3
"""Validate and summarise an immo-finder profile (profile.json).

Usage:
    python profile.py validate <profile.json>
    python profile.py summary  <profile.json>

`validate` prints one line per problem ("ERROR: ..." or "WARNING: ...") and
exits with status 1 if there is at least one error, 0 otherwise.
`summary` prints a short human-readable overview of the profile.

Standard library only, so the plugin works without installing anything.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

BROWSERS = {"chrome-extension", "built-in"}
DURATIONS = {"long_term", "temporary", "flexible"}
FURNISHED = {"furnished", "unfurnished", "flexible"}
FEATURE_LEVELS = {"required", "preferred", "flexible"}
INCLUDED_COSTS = {"heating", "hot_water", "electricity", "internet"}
LOCATION_MODES = {"districts", "commute", "both"}
TRANSPORT = {"public_transport", "bike", "walk", "car"}
AREA_PRIORITIES = {
    "transit",
    "supermarket",
    "safety",
    "green_space",
    "schools_kitas",
    "nightlife",
    "quiet",
}
AREA_STYLES = {"lively", "residential", "flexible"}
SALUTATIONS = {"mr", "ms", "none"}
EMPLOYMENT_TYPES = {
    "permanent",
    "probation",
    "fixed_term",
    "self_employed",
    "student",
    "other",
}
DOCUMENTS = {
    "schufa",
    "payslips",
    "rent_clearance",
    "id",
    "employment_contract",
    "liability_insurance",
}
BERLIN_DISTRICTS = {
    "Charlottenburg-Wilmersdorf",
    "Friedrichshain-Kreuzberg",
    "Lichtenberg",
    "Marzahn-Hellersdorf",
    "Mitte",
    "Neukölln",
    "Pankow",
    "Reinickendorf",
    "Spandau",
    "Steglitz-Zehlendorf",
    "Tempelhof-Schöneberg",
    "Treptow-Köpenick",
}

# Landlords commonly expect the warm rent to be at most about a third of the
# household's net income. Above this ratio we warn, we do not block.
RENT_TO_INCOME_WARNING = 0.40
MANY_PRIORITIES = 3
MAX_WISHES_CHARS = 300
RUN_LIMITS = {"max_listings_per_run": 60, "max_applications_per_run": 30, "max_applications_per_day": 30}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9 ()/-]{6,20}$")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


def _get(obj: dict, path: str) -> Any:
    cur: Any = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _require(obj: dict, path: str, kind: type | tuple, r: Report, nullable: bool = False) -> Any:
    value = _get(obj, path)
    if value is None:
        if not nullable:
            r.error(f"{path} is missing")
        return None
    # bool is a subclass of int: never accept it where a number is expected.
    if isinstance(value, bool) and kind in (int, float, (int, float)):
        r.error(f"{path} must be a number, got a boolean")
        return None
    if not isinstance(value, kind):
        r.error(f"{path} has the wrong type ({type(value).__name__})")
        return None
    return value


def _enum(obj: dict, path: str, allowed: set[str], r: Report) -> str | None:
    value = _require(obj, path, str, r)
    if value is not None and value not in allowed:
        r.error(f"{path} must be one of {sorted(allowed)}, got {value!r}")
        return None
    return value


def _positive(obj: dict, path: str, r: Report, nullable: bool = True) -> float | None:
    value = _require(obj, path, (int, float), r, nullable=nullable)
    if value is not None and value <= 0:
        r.error(f"{path} must be greater than 0")
        return None
    return value


def _date(obj: dict, path: str, r: Report) -> date | None:
    value = _require(obj, path, str, r, nullable=True)
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        r.error(f"{path} must be a date in YYYY-MM-DD format, got {value!r}")
        return None


def _subset(obj: dict, path: str, allowed: set[str], r: Report) -> list[str]:
    value = _require(obj, path, list, r)
    if value is None:
        return []
    unknown = [v for v in value if v not in allowed]
    if unknown:
        r.error(f"{path} contains unknown values {unknown}; allowed: {sorted(allowed)}")
    if len(set(value)) != len(value):
        r.warn(f"{path} contains duplicates")
    return [v for v in value if v in allowed]


def validate(profile: dict, today: date | None = None) -> Report:
    today = today or date.today()
    r = Report()

    if profile.get("schema_version") != SCHEMA_VERSION:
        r.error(f"schema_version must be {SCHEMA_VERSION}")
    _enum(profile, "browser", BROWSERS, r)
    _require(profile, "immoscout_plus", bool, r)

    # Household
    adults = _require(profile, "household.adults", int, r)
    if adults is not None and adults < 1:
        r.error("household.adults must be at least 1")
    children = _require(profile, "household.children", int, r)
    if children is not None and children < 0:
        r.error("household.children cannot be negative")
    _require(profile, "household.pets", str, r)
    _require(profile, "household.smokers", bool, r)
    _require(profile, "household.has_wbs", bool, r)

    # Search
    rent = _positive(profile, "search.warm_rent_max", r, nullable=False)
    rooms_min = _positive(profile, "search.rooms_min", r)
    rooms_max = _positive(profile, "search.rooms_max", r)
    if rooms_min and rooms_max and rooms_min > rooms_max:
        r.error("search.rooms_min is greater than search.rooms_max")
    _positive(profile, "search.living_space_min", r)
    deposit = _positive(profile, "search.deposit_max", r)
    earliest = _date(profile, "search.move_in.earliest", r)
    latest = _date(profile, "search.move_in.latest", r)
    if earliest and latest and earliest > latest:
        r.error("search.move_in.earliest is after search.move_in.latest")
    if latest and latest < today:
        r.warn("search.move_in.latest is in the past")
    _enum(profile, "search.duration", DURATIONS, r)
    _enum(profile, "search.furnished", FURNISHED, r)
    for feature in ("fitted_kitchen", "balcony", "elevator"):
        _enum(profile, f"search.{feature}", FEATURE_LEVELS, r)
    _subset(profile, "search.included_costs_required", INCLUDED_COSTS, r)
    _require(profile, "search.exclude_swap_listings", bool, r)
    photos = _require(profile, "search.min_photos", int, r)
    if photos is not None and photos < 0:
        r.error("search.min_photos cannot be negative")
    # Optional finer criteria (missing = flexible).
    _require(profile, "search.no_ground_floor", bool, r, nullable=True)
    max_floor = _require(profile, "search.max_floor_without_elevator", int, r, nullable=True)
    if max_floor is not None and not 0 <= max_floor <= 20:
        r.error("search.max_floor_without_elevator must be between 0 and 20")
    wishes = _require(profile, "search.extra_wishes", str, r, nullable=True)
    if wishes and len(wishes) > MAX_WISHES_CHARS:
        r.error(f"search.extra_wishes is longer than {MAX_WISHES_CHARS} characters")
    if rent and deposit and deposit > rent * 3:
        r.warn(
            "search.deposit_max is above 3x the rent; by law (§ 551 BGB) the deposit "
            "is capped at 3 months of cold rent, so this filter will never trigger"
        )

    # Location (any German city; Berlin gets an extra district-name check)
    city = _require(profile, "location.city", str, r)
    if city is not None and not city.strip():
        r.error("location.city is empty")
    mode = _enum(profile, "location.mode", LOCATION_MODES, r)
    districts = _require(profile, "location.districts", list, r) or []
    if city and city.strip().lower() == "berlin":
        unknown_districts = [d for d in districts if d not in BERLIN_DISTRICTS]
        if unknown_districts:
            r.warn(
                f"location.districts has names that are not Berlin Bezirke {unknown_districts}; "
                "fine if they are Ortsteile (e.g. 'Moabit'), check the spelling"
            )
    if mode in ("districts", "both") and not districts:
        r.error("location.mode needs districts but location.districts is empty")
    if mode in ("commute", "both"):
        _require(profile, "location.commute.destination", str, r)
        minutes = _positive(profile, "location.commute.max_minutes", r, nullable=False)
        if minutes and minutes > 120:
            r.warn("location.commute.max_minutes is over 2 hours")
        _enum(profile, "location.commute.transport", TRANSPORT, r)
        transfers = _require(profile, "location.commute.max_transfers", int, r, nullable=True)
        if transfers is not None and not 0 <= transfers <= 5:
            r.error("location.commute.max_transfers must be between 0 and 5")

    # Area
    priorities = _subset(profile, "area.priorities", AREA_PRIORITIES, r)
    if len(priorities) > MANY_PRIORITIES:
        r.warn(
            f"{len(priorities)} area priorities selected; every extra priority filters out "
            "more listings, so expect fewer results"
        )
    _enum(profile, "area.style", AREA_STYLES, r)
    _positive(profile, "area.transit_max_walk_minutes", r)

    # Applicant
    _enum(profile, "applicant.salutation", SALUTATIONS, r)
    for field in ("first_name", "last_name", "occupation", "employer", "about"):
        value = _require(profile, f"applicant.{field}", str, r)
        if value is not None and not value.strip():
            r.error(f"applicant.{field} is empty")
    email = _require(profile, "applicant.email", str, r)
    if email and not EMAIL_RE.match(email):
        r.error("applicant.email does not look like an email address")
    phone = _require(profile, "applicant.phone", str, r)
    if phone and not PHONE_RE.match(phone):
        r.error("applicant.phone does not look like a phone number")
    for field in ("street", "house_number", "postcode", "city"):
        value = _require(profile, f"applicant.current_address.{field}", str, r)
        if value is not None and not value.strip():
            r.error(f"applicant.current_address.{field} is empty")
    employment = _enum(profile, "applicant.employment_type", EMPLOYMENT_TYPES, r)
    since = _require(profile, "applicant.employed_since", str, r, nullable=True)
    if since and not MONTH_RE.match(since):
        r.error("applicant.employed_since must be YYYY-MM")
    income = _positive(profile, "applicant.net_household_income_monthly", r, nullable=False)
    docs = _subset(profile, "applicant.documents_ready", DOCUMENTS, r)
    _require(profile, "applicant.languages", list, r)

    # Run limits (optional section; defaults apply when missing). Upper bounds keep the
    # plugin at human pace whatever the user writes.
    for field, upper in RUN_LIMITS.items():
        value = _get(profile, f"run.{field}")
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= upper:
            r.error(f"run.{field} must be a whole number between 1 and {upper}")

    if rent and income and rent / income > RENT_TO_INCOME_WARNING:
        r.warn(
            f"warm rent budget is {rent / income:.0%} of net household income; many landlords "
            "expect at most about a third, so some applications may be rejected"
        )
    if "schufa" not in docs:
        r.warn("no SCHUFA report ready; most landlords in Germany ask for one")
    if employment == "probation":
        r.warn("employment in probation; the message will emphasise stability and documents")
    return r


def summary(profile: dict) -> str:
    s, loc, area, app, hh = (
        profile.get(k, {}) for k in ("search", "location", "area", "applicant", "household")
    )

    def flex(value: Any) -> str:
        return "flexible" if value in (None, "flexible") else str(value)

    move_in = s.get("move_in", {})
    lines = [
        f"Household: {hh.get('adults')} adult(s), {hh.get('children')} child(ren), "
        f"pets: {hh.get('pets')}, smokers: {'yes' if hh.get('smokers') else 'no'}, "
        f"WBS: {'yes' if hh.get('has_wbs') else 'no'}",
        f"Budget: up to {s.get('warm_rent_max')} EUR warm rent, deposit max {flex(s.get('deposit_max'))}",
        f"Size: rooms {flex(s.get('rooms_min'))}-{flex(s.get('rooms_max'))}, "
        f"min {flex(s.get('living_space_min'))} m2",
        f"Move-in: {flex(move_in.get('earliest'))} to {flex(move_in.get('latest'))}, "
        f"duration: {flex(s.get('duration'))}, furnished: {flex(s.get('furnished'))}",
        f"Kitchen: {s.get('fitted_kitchen')}, balcony: {s.get('balcony')}, "
        f"elevator: {s.get('elevator')}, rent must include: "
        f"{', '.join(s.get('included_costs_required') or []) or 'nothing specific'}",
    ]
    lines.append(f"City: {loc.get('city')}")
    if loc.get("mode") in ("districts", "both"):
        lines.append(f"Districts: {', '.join(loc.get('districts') or [])}")
    if loc.get("mode") in ("commute", "both"):
        c = loc.get("commute") or {}
        lines.append(
            f"Commute: max {c.get('max_minutes')} min by {c.get('transport')} to {c.get('destination')}"
        )
    lines += [
        f"Area priorities: {', '.join(area.get('priorities') or []) or 'none'}; style: {area.get('style')}",
        f"Applicant: {app.get('first_name')} {app.get('last_name')}, {app.get('occupation')} "
        f"({app.get('employment_type')}), net household income {app.get('net_household_income_monthly')} EUR",
        f"Documents ready: {', '.join(app.get('documents_ready') or []) or 'none'}",
        f"ImmoScout24 Plus: {'yes' if profile.get('immoscout_plus') else 'no'}; "
        f"browser: {profile.get('browser')}",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("validate", "summary"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    path = Path(argv[2])
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: {path} not found")
        return 1
    except json.JSONDecodeError as exc:
        print(f"ERROR: {path} is not valid JSON ({exc})")
        return 1
    if not isinstance(profile, dict):
        print("ERROR: the profile must be a JSON object")
        return 1

    if argv[1] == "summary":
        print(summary(profile))
        return 0

    report = validate(profile)
    for msg in report.errors:
        print(f"ERROR: {msg}")
    for msg in report.warnings:
        print(f"WARNING: {msg}")
    if not report.errors and not report.warnings:
        print("OK: profile is valid")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

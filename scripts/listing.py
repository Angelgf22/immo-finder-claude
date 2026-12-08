"""Turn raw ImmoScout24 extraction output (scripts/extract_expose.js) into a compact listing record.

All parsing of German number and date formats lives here. Unknown or unparseable values become
None: the plugin never guesses. Standard library only.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

DESCRIPTION_LIMIT = 1200
EXTRACTOR_VERSION = 1

_NUMBER_RE = re.compile(r"\d[\d.,]*")
_SWAP_RE = re.compile(r"\btausch", re.IGNORECASE)
_WBS_RE = re.compile(r"\bWBS\b|wohnberechtigungsschein", re.IGNORECASE)
_NO_INFO = {"", "keine angabe", "k.a.", "no_information", "n/a"}
_IMMEDIATE = {"sofort", "ab sofort", "bezugsfrei", "frei"}


def parse_de_number(value: Any) -> Optional[float]:
    """'1.240,73 €' -> 1240.73, '+ 264 €' -> 264, '3722.19' -> 3722.19, '1.543' -> 1543."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _NUMBER_RE.search(str(value))
    if not match:
        return None
    token = match.group(0).rstrip(".,")
    if "," in token:  # German format: dots are thousands, comma is decimal
        token = token.replace(".", "").replace(",", ".")
    elif token.count(".") == 1 and len(token.split(".")[1]) == 3:
        token = token.replace(".", "")  # '1.543' = thousands separator
    elif token.count(".") > 1:
        token = token.replace(".", "")
    try:
        return float(token)
    except ValueError:
        return None


def parse_de_date(value: Any, today: date) -> tuple[Optional[date], Optional[str]]:
    """Return (date, kind). kind: 'date' | 'immediate' | 'negotiable' | None.

    '15.12.2026' and '08.12.26' -> dates; 'sofort' -> today; 'nach Vereinbarung' -> negotiable.
    """
    if value is None:
        return None, None
    text = str(value).strip().lower()
    if text in _NO_INFO:
        return None, None
    if text in _IMMEDIATE or text.startswith("ab sofort") or text == "sofort frei":
        return today, "immediate"
    if "vereinbarung" in text or "absprache" in text:
        return None, "negotiable"
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
        try:
            return date(year, month, day), "date"
        except ValueError:
            return None, None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), "date"
        except ValueError:
            return None, None
    return None, None


def yes_no(value: Any) -> Optional[bool]:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("y", "yes", "true", "ja"):
        return True
    if text in ("n", "no", "false", "nein"):
        return False
    return None


def pets_policy(value: Any) -> Optional[str]:
    text = (str(value).strip().lower() if value is not None else "")
    if text in ("y", "yes", "ja", "true"):
        return "allowed"
    if text in ("n", "no", "nein", "false"):
        return "not_allowed"
    if "negotiable" in text or "vereinbarung" in text:
        return "negotiable"
    return None


def _label(labels: dict, *names: str) -> Optional[str]:
    """Labels may contain soft hyphens or slightly different wording; match loosely."""
    norm = {re.sub(r"\s+", " ", k.replace("\u00ad", "")).strip().lower(): v for k, v in labels.items()}
    for name in names:
        value = norm.get(name.lower())
        if value is not None:
            return value
    return None


def _parse_iso(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _first(*values: Any) -> Any:
    """First value that is not None (0 is a valid value, unlike with `or`)."""
    for value in values:
        if value is not None:
            return value
    return None


def _clean_district(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return value.replace("_Bezirk", "").replace("_", " ").strip() or None


def _deposit(raw_value: Optional[str], cold_rent: Optional[float]) -> Optional[float]:
    """'2811', '3.722,19 €', '3 Nettokaltmieten' -> euros. Text without a number -> None."""
    if raw_value is None:
        return None
    text = raw_value.lower()
    months = re.search(r"(\d)\s*(netto)?kaltmiete|(\d)\s*monatsmiete", text)
    if months and cold_rent:
        count = int(months.group(1) or months.group(3))
        return round(count * cold_rent, 2)
    amount = parse_de_number(raw_value)
    # Small integers are month counts without the word "Kaltmiete" (e.g. '3').
    if amount is not None and amount <= 6 and cold_rent:
        return round(amount * cold_rent, 2)
    return amount


_FLOOR_NUM_RE = re.compile(r"-?\d+")


def parse_floor(value: Any) -> tuple[Optional[int], Optional[str]]:
    """Floor as (level, kind). kind: basement | ground | raised_ground | upper | top.

    '0' / 'EG' / 'Erdgeschoss' -> (0, ground); 'Hochparterre' -> (0, raised_ground);
    'Souterrain' / 'UG' / '-1' -> (-1, basement); '3 von 5' / '3. OG' -> (3, upper); 'DG' -> (None, top).
    """
    if value is None or isinstance(value, bool):
        return None, None
    text = str(value).strip().lower()
    if not text:
        return None, None
    if "hochparterre" in text:
        return 0, "raised_ground"
    if any(w in text for w in ("souterrain", "untergeschoss", "keller", "tiefparterre")) or text in ("ug", "sou"):
        return -1, "basement"
    if "erdgeschoss" in text or text in ("eg", "parterre"):
        return 0, "ground"
    match = _FLOOR_NUM_RE.search(text)
    if match:
        level = int(match.group(0))
        return level, "basement" if level < 0 else "ground" if level == 0 else "upper"
    if "dach" in text or text == "dg":
        return None, "top"
    return None, None


def normalize(raw: dict, now: Optional[datetime] = None) -> dict:
    """Build the compact listing record from one extract_expose.js result."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    listing_id = str(raw.get("id") or "")
    record: dict = {
        "id": listing_id,
        "url": raw.get("url") or f"https://www.immobilienscout24.de/expose/{listing_id}",
        "extractor_version": EXTRACTOR_VERSION,
        "last_checked": now.isoformat(timespec="seconds"),
    }
    if raw.get("removed"):
        record.update(active=False, removed=True)
        return record
    if raw.get("blocked") or raw.get("unknownPage"):
        record.update(active=None, blocked=bool(raw.get("blocked")), unknown_page=bool(raw.get("unknownPage")))
        return record

    utag = raw.get("utag") or {}
    expose = raw.get("expose") or {}
    contact = raw.get("contact") or {}
    labels = raw.get("labels") or {}
    sections = raw.get("sections") or {}
    title = raw.get("title") or ""

    cold = _first(parse_de_number(utag.get("obj_baseRent")), parse_de_number(expose.get("baseRent")),
                  parse_de_number(_label(labels, "Kaltmiete")))
    utilities = _first(parse_de_number(utag.get("obj_serviceCharge")), parse_de_number(_label(labels, "Nebenkosten")))
    heating_label = _label(labels, "Heizkosten")
    heating = _first(parse_de_number(utag.get("obj_heatingCosts")), parse_de_number(heating_label))
    heating_included: Optional[bool] = None
    if heating_label:
        low = heating_label.lower()
        if "nicht" in low and "enthalten" in low:
            heating_included = False
        elif "enthalten" in low or heating is not None:
            heating_included = True

    total_label = _label(labels, "Gesamtmiete")
    estimated_label = _label(labels, "Geschätzte Gesamtmiete")
    warm = _first(parse_de_number(utag.get("obj_totalRent")), parse_de_number(expose.get("totalRent")),
                  parse_de_number(total_label), parse_de_number(estimated_label))
    warm_estimated = total_label is None and estimated_label is not None
    if warm is None and cold is not None and utilities is not None:
        warm = round(cold + utilities + (heating or 0), 2)
        warm_estimated = heating is None

    available_raw = _label(labels, "Bezugsfrei ab")
    available, available_kind = parse_de_date(available_raw, today)
    start_date, _ = parse_de_date(expose.get("startRentalDate"), today)
    if available is None and start_date:
        available, available_kind = start_date, "date"
    end_date, _ = parse_de_date(expose.get("endRentalDate"), today)
    limited = bool(end_date or expose.get("maxRentalTime"))

    floor_raw = _first(utag.get("obj_floor"), _label(labels, "Etage"))
    floor_level, floor_kind = parse_floor(floor_raw)

    plus_until = None
    if contact.get("plusOnly"):
        start = _parse_iso(contact.get("plusWindowStart")) or _parse_iso(raw.get("onlineSince"))
        hours = contact.get("plusWindowHours") or 48
        if start:
            plus_until = (start + timedelta(hours=float(hours))).isoformat(timespec="minutes")

    description = " ".join(
        f"[{name}] {sections[name]}" for name in ("Objektbeschreibung", "Ausstattung", "Lage", "Sonstiges")
        if sections.get(name)
    )[:DESCRIPTION_LIMIT]
    text_for_flags = f"{title} {description}"
    photo_counts = [c for c in (parse_de_number(utag.get("obj_picturecount")), expose.get("imageCount")) if c is not None]

    record.update(
        active=not expose.get("isDeactivated", False),
        title=title or None,
        city=utag.get("obj_regio2") or None,
        district=_clean_district(utag.get("obj_regio3")),
        neighbourhood=_clean_district(utag.get("obj_regio4")),
        postcode=utag.get("obj_zipCode") or None,
        cold_rent=cold,
        utilities=utilities,
        heating_costs=heating,
        heating_included=heating_included,
        warm_rent=warm,
        warm_rent_estimated=warm_estimated,
        deposit=_deposit(_label(labels, "Kaution o. Genossenschaftsanteile", "Kaution"), cold),
        rooms=_first(parse_de_number(utag.get("obj_noRooms")), parse_de_number(_label(labels, "Zimmer"))),
        living_space=_first(parse_de_number(utag.get("obj_livingSpace")),
                            parse_de_number(_label(labels, "Wohnfläche ca.", "Wohnfläche"))),
        floor=floor_raw,
        floor_level=floor_level,
        floor_kind=floor_kind,
        available_from=available.isoformat() if available else None,
        available_kind=available_kind,
        limited_until=end_date.isoformat() if end_date else None,
        limited=limited,
        fitted_kitchen=yes_no(utag.get("obj_hasKitchen")),
        balcony=yes_no(utag.get("obj_balcony")),
        elevator=yes_no(utag.get("obj_lift")),
        pets=pets_policy(utag.get("obj_petsAllowed")) or pets_policy(_label(labels, "Haustiere")),
        wbs_required=bool(contact.get("wbsRequired")),
        wbs_mentioned=bool(_WBS_RE.search(text_for_flags)),
        swap_title=title.lower().startswith("tauschwohnung"),
        swap_mentioned=bool(_SWAP_RE.search(text_for_flags)),
        plus_only_until=plus_until,
        photo_count=int(max(photo_counts)) if photo_counts else None,
        private_offer=yes_no(utag.get("obj_privateOffer")),
        form_fields=contact.get("formConfig") or {},
        description_excerpt=description or None,
    )
    return record

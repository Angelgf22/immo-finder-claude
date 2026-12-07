#!/usr/bin/env python3
"""Deterministic steps of /immo-finder:apply. Nothing here sends anything; the skill does, after confirmation.

    python apply_run.py queue --store S --profile P --messages DIR --out plan.json
    python apply_run.py recheck --store S --profile P --id ID --raw expose.json
    python apply_run.py mark  --store S --id ID --result applied|failed|inactive|skipped [--reason TEXT]

`queue` picks liked listings that were never applied to, respecting the per-run and per-day caps,
composes each German message (plus the English mirror for the user) and lists the form values.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from compose_message import check, compose  # noqa: E402
from listing import normalize  # noqa: E402
from review_run import _plus_window_open  # noqa: E402
from store import Store  # noqa: E402

DEFAULT_PER_RUN, HARD_PER_RUN = 5, 10
DEFAULT_PER_DAY, HARD_PER_DAY = 15, 30
SALUTATION = {"mr": "Herr", "ms": "Frau"}
EMPLOYMENT = {  # German wording; the skill picks the closest option the form offers
    "permanent": "Angestellt (unbefristet)", "probation": "Angestellt (Probezeit)",
    "fixed_term": "Angestellt (befristet)", "self_employed": "Selbstständig",
    "student": "Student/in", "other": "Sonstiges",
}


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _out(obj) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    return 0


def caps(profile: dict) -> tuple[int, int]:
    run = profile.get("run") or {}
    per_run = min(int(run.get("max_applications_per_run") or DEFAULT_PER_RUN), HARD_PER_RUN)
    per_day = min(int(run.get("max_applications_per_day") or DEFAULT_PER_DAY), HARD_PER_DAY)
    return max(1, per_run), max(1, per_day)


def applied_today(store: Store, now: datetime) -> int:
    today = now.date().isoformat()
    return sum(1 for e in store.listings.values()
               for h in e.get("history") or [] if h.get("status") == "applied" and h.get("at", "").startswith(today))


def form_values(profile: dict, form_fields: dict) -> tuple[dict, list[str]]:
    """Values for the fields this listing's form shows. Returns (values, missing_mandatory)."""
    a, hh, s = profile.get("applicant") or {}, profile.get("household") or {}, profile.get("search") or {}
    addr = a.get("current_address") or {}
    pets = hh.get("pets") or "none"
    adults, kids = hh.get("adults") or 1, hh.get("children") or 0
    available = {
        "salutation": SALUTATION.get(a.get("salutation")),
        "firstName": a.get("first_name"), "lastName": a.get("last_name"),
        "emailAddress": a.get("email"), "phoneNumber": a.get("phone"),
        "street": addr.get("street"), "houseNumber": addr.get("house_number"),
        "postcode": addr.get("postcode"), "city": addr.get("city"),
        "numberOfPersons": adults + kids, "numberOfAdults": adults, "numberOfKids": kids,
        "hasPets": pets != "none", "petsInHousehold": None if pets == "none" else pets,
        "smoker": bool(hh.get("smokers")),
        "moveInDate": (s.get("move_in") or {}).get("earliest"),
        "income": a.get("net_household_income_monthly"),
        "incomeAmount": a.get("net_household_income_monthly"),
        "employmentRelationship": EMPLOYMENT.get(a.get("employment_type")),
        "employmentStatus": EMPLOYMENT.get(a.get("employment_type")),
    }
    values, missing = {}, []
    for field, level in (form_fields or {}).items():
        if field == "message":
            continue  # filled with the composed message
        if field in ("applicationPackageCompleted",):
            continue  # ImmoScout24's own application package: never touched
        value = available.get(field)
        if value is None:
            if level == "MANDATORY":
                missing.append(field)
            continue
        values[field] = value
    return values, missing


def cmd_queue(args) -> int:
    store, profile = Store(args.store), _load(args.profile)
    messages = Path(args.messages)
    now = datetime.now(timezone.utc)
    try:
        template_de = (messages / "template.de.md").read_text(encoding="utf-8")
        template_en = (messages / "template.en.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        return _out({"error": "message templates missing: run /immo-finder:message"})
    per_run, per_day = caps(profile)
    room_today = max(0, per_day - applied_today(store, now))
    limit = min(per_run, room_today)
    liked = sorted(store.by_status("liked"), key=lambda e: -((e.get("score") or {}).get("final") or 0))
    plan, blocked = [], []
    for entry in liked[:limit]:
        review = entry.get("review") or {}
        message_de = compose(template_de, review.get("greeting_de"), review.get("listing_hook_de"), "de")
        message_en = compose(template_en, review.get("greeting_en"), review.get("listing_hook_en"), "en")
        problems = check(message_de)
        values, missing = form_values(profile, entry.get("form_fields") or {})
        item = {"id": entry["id"], "url": entry.get("url"), "title": entry.get("title"),
                "place": " / ".join(x for x in (entry.get("neighbourhood"), entry.get("district")) if x),
                "warm_rent": entry.get("warm_rent"), "message_de": message_de, "message_en": message_en,
                "form_values": values, "missing_mandatory": missing, "problems": problems}
        (blocked if problems or missing else plan).append(item)
    Path(args.out).write_text(json.dumps({"listings": plan}, ensure_ascii=False, indent=1), encoding="utf-8")
    return _out({"ready": [p["id"] for p in plan],
                 "blocked": [{"id": b["id"], "problems": b["problems"], "missing_mandatory": b["missing_mandatory"]}
                             for b in blocked],
                 "liked_waiting": max(0, len(liked) - limit), "cap_per_run": per_run,
                 "left_today": room_today})


def cmd_recheck(args) -> int:
    """Re-read one listing right before applying (raw = extract_expose.js output for it)."""
    store, profile, raw = Store(args.store), _load(args.profile), _load(args.raw)
    entry = store.get(args.id)
    if entry is None:
        return _out({"error": f"unknown listing {args.id}"})
    now = datetime.now(timezone.utc)
    record = normalize(raw, now)
    if record.get("blocked") or record.get("unknown_page"):
        return _out({"id": args.id, "ok": False, "action": "ask_user",
                     "message": "CAPTCHA, block or unexpected page: ask the user to solve or check it, then retry."})
    if record.get("removed") or record.get("active") is False:
        store.set_status(args.id, "inactive", "removed or deactivated before applying", force=True)
        store.save()
        return _out({"id": args.id, "ok": False, "action": "skip", "message": "listing is no longer active"})
    if raw.get("loggedIn") is False:
        return _out({"id": args.id, "ok": False, "action": "ask_user",
                     "message": "not logged in: ask the user to log in to ImmoScout24 themselves, then retry."})
    plus_until = _plus_window_open(record, profile, now)
    if plus_until:
        store.set_status(args.id, "waiting_exclusive", "Plus-only window still open", force=True)
        store.save()
        return _out({"id": args.id, "ok": False, "action": "skip", "message": f"Plus-only until {plus_until}"})
    changes = {k: [entry.get(k), record.get(k)] for k in ("warm_rent", "cold_rent", "available_from")
               if record.get(k) is not None and entry.get(k) != record.get(k)}
    entry["form_fields"] = record.get("form_fields") or entry.get("form_fields") or {}
    entry["last_checked"] = record.get("last_checked")
    for key, (_, new) in changes.items():
        entry[key] = new
    store.save()
    values, missing = form_values(profile, entry["form_fields"])
    return _out({"id": args.id, "ok": not missing, "action": "apply" if not missing else "ask_user",
                 "changes": changes, "form_values": values, "missing_mandatory": missing})


def cmd_mark(args) -> int:
    store = Store(args.store)
    entry = store.get(args.id)
    if entry is None:
        return _out({"error": f"unknown listing {args.id}"})
    if entry.get("status") == "applied":
        return _out({"error": f"{args.id} already applied; nothing changed"})
    if args.result == "skipped":
        return _out({"id": args.id, "status": entry.get("status"), "note": "unchanged"})
    status = {"applied": "applied", "failed": "apply_failed", "inactive": "inactive"}[args.result]
    store.set_status(args.id, status, args.reason, force=True)
    store.save()
    return _out({"id": args.id, "status": status})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("queue"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--messages", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("recheck"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--id", required=True); p.add_argument("--raw", required=True)
    p = sub.add_parser("mark"); p.add_argument("--store", required=True); p.add_argument("--id", required=True); p.add_argument("--result", required=True, choices=["applied", "failed", "inactive", "skipped"]); p.add_argument("--reason")
    args = parser.parse_args(argv)
    return {"queue": cmd_queue, "recheck": cmd_recheck, "mark": cmd_mark}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

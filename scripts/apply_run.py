#!/usr/bin/env python3
"""Deterministic steps of /immo-finder:apply. Nothing here sends anything; the skill does, after confirmation.

    python apply_run.py check-batch --store S --profile P --messages DIR --out final_batch.json
    python apply_run.py apply-check --store S --check check_1.json [--check check_2.json …]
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
from review_run import CONSENT_FIELDS, _plus_window_open  # noqa: E402
from score_run import REVIEW_FIELDS, _clean_review, _compact  # noqa: E402
from store import Store  # noqa: E402

DEFAULT_PER_RUN, HARD_PER_RUN = 30, 30  # liked flats are sent in one batch
CHECK_CHUNK = 8  # listings per final-check (Opus) call
DEFAULT_PER_DAY, HARD_PER_DAY = 30, 30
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


def _templates(messages: Path) -> tuple[str, str]:
    return ((messages / "template.de.md").read_text(encoding="utf-8"),
            (messages / "template.en.md").read_text(encoding="utf-8"))


def selection(store: Store, profile: dict, now: datetime) -> tuple[list, list, int, int]:
    """(selected, all liked, per-run cap, room left today): the liked listings this run will send."""
    per_run, per_day = caps(profile)
    room_today = max(0, per_day - applied_today(store, now))
    liked = sorted(store.by_status("liked"), key=lambda e: -((e.get("score") or {}).get("final") or 0))
    return liked[:min(per_run, room_today)], liked, per_run, room_today


def cmd_check_batch(args) -> int:
    """Final check (Opus) only for the liked listings about to be sent, in parts for parallel agents."""
    store, profile = Store(args.store), _load(args.profile)
    try:
        template_de, _ = _templates(Path(args.messages))
    except FileNotFoundError:
        return _out({"error": "message templates missing: run /immo-finder:message"})
    selected, _, _, _ = selection(store, profile, datetime.now(timezone.utc))
    todo = [e for e in selected if (e.get("check") or {}).get("ok") is None and e.get("review")]
    out_path, parts = Path(args.out), []
    for n, start in enumerate(range(0, len(todo), CHECK_CHUNK), 1):
        part = out_path.with_name(f"{out_path.stem}.part{n}{out_path.suffix}")
        part.write_text(json.dumps({"template_de": template_de,
                                    "listings": [dict(_compact(e), review=e["review"]) for e in todo[start:start + CHECK_CHUNK]]},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
        parts.append(str(part))
    return _out({"to_check": len(todo), "parts": parts, "already_checked": len(selected) - len(todo)})


def cmd_apply_check(args) -> int:
    """Apply final-check results: whitelisted text fixes, issues recorded. Statuses do not change."""
    store = Store(args.store)
    counts, problems = {"ok": 0, "fixed": 0, "flagged": 0}, []
    for path in args.check:
        output = _load(path)
        items = output.get("results") if isinstance(output, dict) else output
        if not isinstance(items, list):
            problems.append(f"{path}: output is not a list")
            continue
        for item in items:
            entry = store.get(str(item.get("id"))) if isinstance(item, dict) else None
            if entry is None:
                problems.append(f"unexpected item {str(item)[:60]}")
                continue
            fixes = {k: v for k, v in (item.get("fixes") or {}).items() if k in REVIEW_FIELDS}
            entry.setdefault("review", {}).update(_clean_review(fixes))
            ok = bool(item.get("ok"))
            entry["check"] = {"ok": ok, "issues": [str(i)[:200] for i in item.get("issues") or []][:5],
                              "fixed": sorted(fixes)}
            counts["flagged" if not ok else "fixed" if fixes else "ok"] += 1
    store.save()
    return _out({"counts": counts, "problems": problems})


def cmd_queue(args) -> int:
    store, profile = Store(args.store), _load(args.profile)
    now = datetime.now(timezone.utc)
    try:
        template_de, template_en = _templates(Path(args.messages))
    except FileNotFoundError:
        return _out({"error": "message templates missing: run /immo-finder:message"})
    selected, liked, per_run, room_today = selection(store, profile, now)
    limit = len(selected)
    plan, blocked = [], []
    for entry in selected:
        review = entry.get("review") or {}
        message_de = compose(template_de, review.get("greeting_de"), review.get("listing_hook_de"), "de")
        message_en = compose(template_en, review.get("greeting_en"), review.get("listing_hook_en"), "en")
        problems = check(message_de)
        if (entry.get("check") or {}).get("ok") is False:
            problems.append("final check: " + "; ".join(entry["check"].get("issues") or ["flagged"]))
        values, missing = form_values(profile, entry.get("form_fields") or {})
        consent = (entry.get("feedback") or {}).get("consent")
        changed = consent is None or any(consent.get(k) != review.get(k) for k in CONSENT_FIELDS)
        item = {"text_changed_since_like": changed,"id": entry["id"], "url": entry.get("url"), "title": entry.get("title"),
                "place": " / ".join(x for x in (entry.get("neighbourhood"), entry.get("district")) if x),
                "warm_rent": entry.get("warm_rent"), "message_de": message_de, "message_en": message_en,
                "form_values": values, "missing_mandatory": missing, "problems": problems}
        (blocked if problems or missing else plan).append(item)
    Path(args.out).write_text(json.dumps({"listings": plan}, ensure_ascii=False, indent=1), encoding="utf-8")
    return _out({"ready": [p["id"] for p in plan],
                 "needs_new_ok": [p["id"] for p in plan if p["text_changed_since_like"]],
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
    p = sub.add_parser("check-batch"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--messages", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("apply-check"); p.add_argument("--store", required=True); p.add_argument("--check", required=True, action="append")
    p = sub.add_parser("queue"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--messages", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("recheck"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--id", required=True); p.add_argument("--raw", required=True)
    p = sub.add_parser("mark"); p.add_argument("--store", required=True); p.add_argument("--id", required=True); p.add_argument("--result", required=True, choices=["applied", "failed", "inactive", "skipped"]); p.add_argument("--reason")
    args = parser.parse_args(argv)
    return {"check-batch": cmd_check_batch, "apply-check": cmd_apply_check, "queue": cmd_queue, "recheck": cmd_recheck, "mark": cmd_mark}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

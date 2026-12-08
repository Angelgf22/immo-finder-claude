#!/usr/bin/env python3
"""Like / dislike review of shortlisted listings (/immo-finder:review).

    python review_run.py pending  --store S --profile P [--limit 30]
    python review_run.py decide   --store S --profile P --set ID=like --set ID=dislike:too dark --set ID=later
    python review_run.py release  --store S --profile P
    python review_run.py feedback --store S

`release` turns `waiting_exclusive` listings into `liked` once their Plus-only window has ended.
All commands print JSON.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from store import Store  # noqa: E402

DECISIONS = {"like", "dislike", "later"}
CARD_FIELDS = ("id", "url", "title", "district", "neighbourhood", "warm_rent", "warm_rent_estimated", "rooms",
               "living_space", "available_from", "available_kind", "plus_only_until")


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _out(obj) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    return 0


CONSENT_FIELDS = ("greeting_de", "listing_hook_de")


def _plus_window_open(entry: dict, profile: dict, now: datetime) -> Optional[str]:
    """Return the opening time if the user cannot contact this listing yet."""
    until = entry.get("plus_only_until")
    if not until or profile.get("immoscout_plus"):
        return None
    try:
        return until if datetime.fromisoformat(until) > now else None
    except ValueError:
        return None


def card(entry: dict) -> dict:
    data = {k: entry.get(k) for k in CARD_FIELDS}
    review, score = entry.get("review") or {}, entry.get("score") or {}
    commute = entry.get("commute") or {}
    data.update(
        score=score.get("final", score.get("base_score")),
        commute_min=commute.get("minutes"), commute_estimate=commute.get("estimate"),
        commute_transfers=commute.get("transfers"),
        scam_risk=entry.get("scam_risk"),
        summary=review.get("summary"), pros=review.get("pros") or [], cons=review.get("cons") or [],
        # The listing-specific part of the message: what a Like agrees to send (with the approved template).
        greeting_de=review.get("greeting_de"), listing_hook_de=review.get("listing_hook_de"),
        listing_hook_en=review.get("listing_hook_en"),
    )
    return data


def cmd_pending(args) -> int:
    store, profile = Store(args.store), _load(args.profile)
    now = datetime.now(timezone.utc)
    pending = sorted(store.by_status("ready_for_review"),
                     key=lambda e: -((e.get("score") or {}).get("final") or 0))
    cards = []
    for entry in pending[: args.limit]:
        c = card(entry)
        c["plus_only_opens"] = _plus_window_open(entry, profile, now)
        cards.append(c)
    return _out({"pending": len(pending), "cards": cards})


def parse_decision(text: str) -> tuple[str, str, Optional[str]]:
    if "=" not in text:
        raise ValueError(f"expected ID=decision, got {text!r}")
    lid, rest = text.split("=", 1)
    decision, _, reason = rest.partition(":")
    decision = decision.strip().lower()
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {sorted(DECISIONS)}, got {decision!r}")
    return lid.strip(), decision, (reason.strip()[:200] or None)


def cmd_decide(args) -> int:
    store, profile = Store(args.store), _load(args.profile)
    now = datetime.now(timezone.utc)
    results, errors = Counter(), []
    for raw in args.set:
        try:
            lid, decision, reason = parse_decision(raw)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        entry = store.get(lid)
        if entry is None:
            errors.append(f"{lid}: unknown listing")
            continue
        if entry.get("status") in ("applied", "apply_failed"):
            errors.append(f"{lid}: already {entry['status']}, not changed")
            continue
        if decision == "later":
            results["later"] += 1
            continue
        if decision == "dislike":
            entry["feedback"] = {"decision": "dislike", "reason": reason, "at": now.isoformat(timespec="seconds")}
            store.set_status(lid, "disliked", reason, force=True)
            results["disliked"] += 1
            continue
        review = entry.get("review") or {}
        # A like is the user's consent to send the approved template with exactly this greeting and line.
        entry["feedback"] = {"decision": "like", "at": now.isoformat(timespec="seconds"),
                             "consent": {k: review.get(k) for k in CONSENT_FIELDS}}
        opens = _plus_window_open(entry, profile, now)
        if opens:
            store.set_status(lid, "waiting_exclusive", f"Plus-only until {opens}", force=True)
            results["waiting_exclusive"] += 1
        else:
            store.set_status(lid, "liked", None, force=True)
            results["liked"] += 1
    store.save()
    return _out({"counts": dict(results), "errors": errors})


def cmd_release(args) -> int:
    store, profile = Store(args.store), _load(args.profile)
    now = datetime.now(timezone.utc)
    released = []
    for entry in store.by_status("waiting_exclusive"):
        if not _plus_window_open(entry, profile, now):
            store.set_status(entry["id"], "liked", "Plus-only window ended", force=True)
            released.append(entry["id"])
    store.save()
    return _out({"released": released, "still_waiting": len(store.by_status("waiting_exclusive"))})


def cmd_feedback(args) -> int:
    store = Store(args.store)
    reasons = Counter((e.get("feedback") or {}).get("reason") or "no reason"
                      for e in store.by_status("disliked"))
    return _out({"liked": len(store.by_status("liked", "waiting_exclusive")),
                 "disliked": len(store.by_status("disliked")), "dislike_reasons": dict(reasons.most_common())})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pending"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--limit", type=int, default=30)
    p = sub.add_parser("decide"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--set", action="append", default=[], required=True)
    p = sub.add_parser("release"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True)
    p = sub.add_parser("feedback"); p.add_argument("--store", required=True)
    args = parser.parse_args(argv)
    return {"pending": cmd_pending, "decide": cmd_decide, "release": cmd_release, "feedback": cmd_feedback}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

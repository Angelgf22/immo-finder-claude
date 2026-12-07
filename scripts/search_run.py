#!/usr/bin/env python3
"""Deterministic steps of /immo-finder:search. The skill calls these; models only do the triage.

    python search_run.py unseen       --store S --profile P --results results.json
    python search_run.py ingest       --store S --profile P --raw raw.json --batch-out batch.json [--results results.json]
    python search_run.py apply-triage --store S --batch batch.json --triage triage.json
    python search_run.py pause        [--min 15] [--max 45]
    python search_run.py summary      --store S [--since ISO-TIMESTAMP]

All commands print JSON to stdout.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hard_filter import hard_filter  # noqa: E402
from listing import normalize  # noqa: E402
from store import Store  # noqa: E402

DEFAULT_MAX_LISTINGS = 10
HARD_CAP_LISTINGS = 20
TRIAGE_VERDICTS = {"pass", "reject", "unsure"}
# Fields the triage model needs; everything else stays out of its prompt to save tokens.
TRIAGE_FIELDS = (
    "id", "title", "district", "neighbourhood", "cold_rent", "warm_rent", "warm_rent_estimated",
    "heating_included", "deposit", "rooms", "living_space", "available_from", "available_kind",
    "limited", "fitted_kitchen", "balcony", "elevator", "pets", "wbs_required", "photo_count",
    "private_offer", "description_excerpt",
)


def _load(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _out(obj) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    return 0


def max_listings(profile: dict) -> int:
    wanted = (profile.get("run") or {}).get("max_listings_per_run") or DEFAULT_MAX_LISTINGS
    return max(1, min(int(wanted), HARD_CAP_LISTINGS))


def cmd_unseen(args) -> int:
    store, profile, results = Store(args.store), _load(args.profile), _load(args.results)
    if results.get("blocked"):
        return _out({"blocked": True, "message": "CAPTCHA or block page: ask the user to solve it, then retry."})
    entries = results.get("entries") or []
    unseen = [e for e in entries if not store.seen(e["id"])]
    limit = max_listings(profile)
    return _out({
        "page_entries": len(entries),
        "already_seen": len(entries) - len(unseen),
        "to_open": [e["id"] for e in unseen[:limit]],
        "left_for_next_run": max(0, len(unseen) - limit),
        "next_page": (results.get("paging") or {}).get("next"),
    })


def triage_profile(profile: dict) -> dict:
    return {
        "city": (profile.get("location") or {}).get("city"),
        "household": profile.get("household"),
        "search": profile.get("search"),
    }


def cmd_ingest(args) -> int:
    store, profile, raws = Store(args.store), _load(args.profile), _load(args.raw)
    # Coordinates only appear on the result page (when the landlord shows the address).
    coords = {}
    if args.results:
        for e in _load(args.results).get("entries") or []:
            if e.get("lat") is not None and e.get("lon") is not None:
                coords[str(e["id"])] = (e["lat"], e["lon"])
    now = datetime.now(timezone.utc)
    batch, counts, blocked = [], Counter(), []
    for raw in raws:
        record = normalize(raw, now)
        if not record.get("id"):
            counts["no_id"] += 1
            continue
        if record.get("blocked") or record.get("unknown_page"):
            blocked.append(record["id"])
            continue  # not stored: the listing will be retried next run
        if record["id"] in coords:
            record["lat"], record["lon"] = coords[record["id"]]
        entry = store.upsert(record)
        if record.get("active") is False:
            store.set_status(entry["id"], "inactive", "removed or deactivated")
            counts["inactive"] += 1
            continue
        result = hard_filter(record, profile, now)
        entry["filter"] = result
        if result["verdict"] == "reject":
            store.set_status(entry["id"], "rejected", ",".join(result["reasons"]))
            counts.update(f"rejected:{r}" for r in result["reasons"])
        else:
            store.set_status(entry["id"], "filtered", None)
            counts["to_triage"] += 1
            compact = {k: record.get(k) for k in TRIAGE_FIELDS}
            compact["unknowns"] = result["unknowns"]
            compact["flags"] = result["flags"]
            batch.append(compact)
    store.save()
    Path(args.batch_out).write_text(
        json.dumps({"profile": triage_profile(profile), "listings": batch}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return _out({"stored": len(raws) - len(blocked), "blocked_or_unknown": blocked,
                 "to_triage": len(batch), "counts": dict(counts)})


def validate_triage(batch_ids: list[str], output) -> tuple[dict, list[str]]:
    """Return ({id: verdict-dict}, problems). Listings missing from the output become 'unsure'."""
    problems: list[str] = []
    items = output.get("results") if isinstance(output, dict) else output
    if not isinstance(items, list):
        return {i: {"verdict": "unsure", "reasons": ["triage output unreadable"]} for i in batch_ids}, ["output is not a list"]
    verdicts: dict = {}
    for item in items:
        if not isinstance(item, dict) or str(item.get("id")) not in batch_ids:
            problems.append(f"unexpected item {str(item)[:60]}")
            continue
        verdict = item.get("verdict")
        if verdict not in TRIAGE_VERDICTS:
            problems.append(f"{item.get('id')}: bad verdict {verdict!r}")
            verdict = "unsure"
        reasons = item.get("reasons") if isinstance(item.get("reasons"), list) else []
        if verdict == "reject" and not reasons:
            problems.append(f"{item['id']}: reject without reason")
            verdict = "unsure"
        verdicts[str(item["id"])] = {
            "verdict": verdict,
            "reasons": [str(r)[:200] for r in reasons][:5],
            "scam_signals": [str(s)[:200] for s in item.get("scam_signals") or []][:5],
            "corrections": item.get("corrections") if isinstance(item.get("corrections"), dict) else {},
        }
    for missing in set(batch_ids) - set(verdicts):
        problems.append(f"{missing}: missing from output")
        verdicts[missing] = {"verdict": "unsure", "reasons": ["not triaged"], "scam_signals": [], "corrections": {}}
    return verdicts, problems


def cmd_apply_triage(args) -> int:
    store, batch, output = Store(args.store), _load(args.batch), _load(args.triage)
    ids = [str(l["id"]) for l in batch["listings"]]
    verdicts, problems = validate_triage(ids, output)
    status_for = {"pass": "triaged", "reject": "rejected", "unsure": "unsure"}
    counts = Counter()
    for lid, v in verdicts.items():
        entry = store.get(lid)
        if entry is None:
            continue
        entry["triage"] = v
        if v["scam_signals"] and v["verdict"] == "pass":
            v["verdict"] = "unsure"  # never pass a listing with scam signals without a second look
        store.set_status(lid, status_for[v["verdict"]], "; ".join(v["reasons"]) or None)
        counts[v["verdict"]] += 1
    store.save()
    return _out({"counts": dict(counts), "problems": problems})


def cmd_pause(args) -> int:
    seconds = random.uniform(args.min, args.max)
    time.sleep(seconds)
    return _out({"paused_seconds": round(seconds, 1)})


def cmd_summary(args) -> int:
    store = Store(args.store)
    listings = list(store.listings.values())
    if args.since:
        listings = [l for l in listings if (l.get("history") or [{}])[-1].get("at", "") >= args.since]
    reasons = Counter()
    for l in listings:
        if l.get("status") == "rejected":
            reasons.update((l.get("filter") or {}).get("reasons") or ["triage"])
    shortlist = [
        {k: l.get(k) for k in ("id", "status", "district", "neighbourhood", "warm_rent", "rooms",
                               "living_space", "available_from", "url")}
        | {"note": "; ".join((l.get("triage") or {}).get("reasons") or [])}
        for l in listings if l.get("status") in ("triaged", "unsure")
    ]
    return _out({"by_status": dict(Counter(l.get("status") for l in listings)),
                 "rejected_by_reason": dict(reasons), "candidates": shortlist})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("unseen"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--results", required=True)
    p = sub.add_parser("ingest"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--raw", required=True); p.add_argument("--batch-out", required=True); p.add_argument("--results")
    p = sub.add_parser("apply-triage"); p.add_argument("--store", required=True); p.add_argument("--batch", required=True); p.add_argument("--triage", required=True)
    p = sub.add_parser("pause"); p.add_argument("--min", type=float, default=15); p.add_argument("--max", type=float, default=45)
    p = sub.add_parser("summary"); p.add_argument("--store", required=True); p.add_argument("--since")
    args = parser.parse_args(argv)
    return {"unseen": cmd_unseen, "ingest": cmd_ingest, "apply-triage": cmd_apply_triage,
            "pause": cmd_pause, "summary": cmd_summary}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Deterministic steps of /immo-finder:search. The skill calls these; models only do the triage.

    python search_run.py results      --store S --profile P --results page.json      (once per result page)
    python search_run.py pick         --store S --profile P [--center LAT,LON --radius KM]
    python search_run.py ingest       --store S --profile P --raw raw.json --batch-out batch.json [--results results.json]
    python search_run.py apply-triage --store S --batch batch.json --triage t1.json [--triage t2.json …]
    python search_run.py pause        [--min 1] [--max 2]
    python search_run.py summary      --store S [--since ISO-TIMESTAMP]
    python search_run.py stats        --store S

All commands print JSON to stdout.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hard_filter import hard_filter  # noqa: E402
from listing import normalize  # noqa: E402
from prefilter import rank, result_reasons, result_record  # noqa: E402
from store import Store  # noqa: E402

DEFAULT_MAX_LISTINGS = 45   # listings opened per run; the best 30 of them reach review
HARD_CAP_LISTINGS = 60
MAX_RESULT_PAGES = 30       # 20 results per page; the skill stops earlier when pages hold nothing new
PLUS_WINDOW = timedelta(hours=48)
TRIAGE_VERDICTS = {"pass", "reject", "unsure"}
TRIAGE_CHUNK = 15  # listings per triage agent call
# Fields the triage model needs; everything else stays out of its prompt to save tokens.
TRIAGE_FIELDS = (
    "id", "title", "address", "postcode", "district", "neighbourhood", "cold_rent", "warm_rent", "warm_rent_estimated",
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


def cmd_results(args) -> int:
    """Store one result page: new listings become candidates, rejected or plus_only. Nothing is opened."""
    store, profile, results = Store(args.store), _load(args.profile), _load(args.results)
    if results.get("blocked"):
        return _out({"blocked": True, "message": "CAPTCHA or block page: ask the user to solve it, then retry."})
    if not results.get("structured", True) and not results.get("entries"):
        return _out({"no_results_list": True, "message": "No result list on this page (wrong URL?): use the fallback."})
    has_plus = bool(profile.get("immoscout_plus"))
    counts, new = Counter(), 0
    for item in results.get("entries") or []:
        if not item.get("id"):
            continue
        existing = store.get(item["id"])
        if existing is not None:
            counts["known"] += 1
            if existing.get("status") == "candidate":  # refresh what the result page shows
                existing.update({k: v for k, v in result_record(item).items() if v is not None})
            continue
        new += 1
        record = result_record(item)
        reasons = result_reasons(record, profile)
        entry = store.upsert(record)
        if reasons:
            entry["filter"] = {"verdict": "reject", "reasons": reasons, "unknowns": [], "flags": [], "stage": "results"}
            store.set_status(entry["id"], "rejected", ",".join(reasons))
            counts.update(f"rejected:{r}" for r in reasons)
        elif record["result_plus_only"] and not has_plus:
            store.set_status(entry["id"], "plus_only", "MieterPlus only for now")
            counts["plus_only"] += 1
        else:
            store.set_status(entry["id"], "candidate")
            counts["candidate"] += 1
    store.save()
    paging = results.get("paging") or {}
    return _out({"page": paging.get("page"), "pages": paging.get("pages"), "hits": paging.get("hits"),
                 "new": new, "counts": dict(counts), "next_page": paging.get("next"),
                 "nothing_new": new == 0, "max_pages": MAX_RESULT_PAGES})


def plus_window_over(entry: dict, now: datetime) -> bool:
    until = entry.get("plus_only_until")
    try:
        if until:
            return datetime.fromisoformat(until) <= now
        first = datetime.fromisoformat(entry.get("first_seen"))
        return first + PLUS_WINDOW <= now
    except (TypeError, ValueError):
        return False


def cmd_pick(args) -> int:
    """Rank every candidate (and Plus-only listings whose window ended) and choose what to open."""
    store, profile = Store(args.store), _load(args.profile)
    now = datetime.now(timezone.utc)
    has_plus = bool(profile.get("immoscout_plus"))
    center = None
    if args.center:
        lat, lon = (float(x) for x in args.center.split(","))
        center = {"lat": lat, "lon": lon}
    eligible = store.by_status("candidate") + [
        e for e in store.by_status("plus_only") if has_plus or plus_window_over(e, now)]
    for entry in eligible:
        entry["prerank"] = rank(entry, profile, center, args.radius)
    eligible.sort(key=lambda e: e["prerank"], reverse=True)
    limit = max_listings(profile)
    store.save()
    waiting = len(store.by_status("plus_only")) - sum(1 for e in eligible if e.get("status") == "plus_only")
    to_open = [e["id"] for e in eligible[:limit]]
    return _out({"eligible": len(eligible), "to_open": to_open, "estimated_minutes": estimated_minutes(len(to_open)),
                 "left_for_next_run": max(0, len(eligible) - limit), "plus_only_waiting": waiting})


def estimated_minutes(to_open: int) -> int:
    """Rough run time after picking: ~7 s per listing opened, plus triage, route/area checks and scoring."""
    return round(to_open * 7 / 60 + (5 if to_open else 0))


def stats(store: Store, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    listings = list(store.listings.values())
    by_status = Counter(l.get("status") for l in listings)
    today = now.date().isoformat()
    return {
        "seen_total": len(listings),
        "opened_total": sum(1 for l in listings if l.get("extractor_version") is not None),
        "new_today": sum(1 for l in listings if (l.get("first_seen") or "").startswith(today)),
        "applied_total": by_status.get("applied", 0),
        "liked_waiting_to_apply": by_status.get("liked", 0),
        "ready_for_review": by_status.get("ready_for_review", 0),
        "plus_only_waiting": by_status.get("plus_only", 0),
        "candidates_not_opened": by_status.get("candidate", 0),
        "by_status": dict(by_status),
    }


def cmd_stats(args) -> int:
    return _out(stats(Store(args.store)))


def triage_profile(profile: dict) -> dict:
    loc = profile.get("location") or {}
    cfg = loc.get("commute") or {}
    commute = None
    if loc.get("mode") in ("commute", "both") and cfg.get("destination"):
        commute = {k: cfg.get(k) for k in ("destination", "transport", "max_minutes")}
    return {"city": loc.get("city"), "household": profile.get("household"), "search": profile.get("search"),
            "commute": commute}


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
        if result["verdict"] != "reject" and "plus_only" in result["flags"]:
            store.set_status(entry["id"], "plus_only", f"MieterPlus only until {record.get('plus_only_until')}")
            counts["plus_only"] += 1
            continue
        if result["verdict"] == "reject":
            store.set_status(entry["id"], "rejected", ",".join(result["reasons"]))
            counts.update(f"rejected:{r}" for r in result["reasons"])
        else:
            store.set_status(entry["id"], "filtered", None)
            counts["to_triage"] += 1
            compact = {k: entry.get(k) for k in TRIAGE_FIELDS}
            compact["unknowns"] = result["unknowns"]
            compact["flags"] = result["flags"]
            batch.append(compact)
    store.save()
    out_path = Path(args.batch_out)
    out_path.write_text(
        json.dumps({"profile": triage_profile(profile), "listings": batch}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    # Parts of at most TRIAGE_CHUNK listings, so several triage agents can run in parallel.
    parts = []
    for n, start in enumerate(range(0, len(batch), TRIAGE_CHUNK), 1):
        part = out_path.with_name(f"{out_path.stem}.part{n}{out_path.suffix}")
        part.write_text(json.dumps({"profile": triage_profile(profile), "listings": batch[start:start + TRIAGE_CHUNK]},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
        parts.append(str(part))
    return _out({"stored": len(raws) - len(blocked), "blocked_or_unknown": blocked,
                 "to_triage": len(batch), "triage_parts": parts, "counts": dict(counts)})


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
        commute = None
        minutes, transfers = item.get("commute_minutes"), item.get("commute_transfers")
        if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and 1 <= minutes <= 300:
            commute = {"minutes": round(minutes), "source": "AI estimate", "estimate": True}
            if isinstance(transfers, int) and not isinstance(transfers, bool) and 0 <= transfers <= 8:
                commute["transfers"] = transfers
        verdicts[str(item["id"])] = {
            "commute_estimate": commute,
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
    store, batch = Store(args.store), _load(args.batch)
    merged, problems = [], []
    for path in args.triage:  # one file per triage agent call
        output = _load(path)
        items = output.get("results") if isinstance(output, dict) else output
        if isinstance(items, list):
            merged.extend(items)
        else:
            problems.append(f"{path}: output is not a list")
    ids = [str(l["id"]) for l in batch["listings"]]
    verdicts, more = validate_triage(ids, {"results": merged})
    problems += more
    status_for = {"pass": "triaged", "reject": "rejected", "unsure": "unsure"}
    counts = Counter()
    for lid, v in verdicts.items():
        entry = store.get(lid)
        if entry is None:
            continue
        entry["triage"] = v
        if v.get("commute_estimate") and not (entry.get("commute") and not entry["commute"].get("estimate")):
            entry["commute"] = v["commute_estimate"]  # a real route (Transitous) is never overwritten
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
    p = sub.add_parser("results"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--results", required=True)
    p = sub.add_parser("pick"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--center"); p.add_argument("--radius", type=float)
    p = sub.add_parser("stats"); p.add_argument("--store", required=True)
    p = sub.add_parser("ingest"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--raw", required=True); p.add_argument("--batch-out", required=True); p.add_argument("--results")
    p = sub.add_parser("apply-triage"); p.add_argument("--store", required=True); p.add_argument("--batch", required=True); p.add_argument("--triage", required=True, action="append")
    p = sub.add_parser("pause"); p.add_argument("--min", type=float, default=1); p.add_argument("--max", type=float, default=2)
    p = sub.add_parser("summary"); p.add_argument("--store", required=True); p.add_argument("--since")
    args = parser.parse_args(argv)
    return {"results": cmd_results, "pick": cmd_pick, "stats": cmd_stats, "ingest": cmd_ingest, "apply-triage": cmd_apply_triage,
            "pause": cmd_pause, "summary": cmd_summary}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

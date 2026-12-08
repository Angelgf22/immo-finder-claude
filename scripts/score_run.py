#!/usr/bin/env python3
"""Phase 3 of /immo-finder:search: area data, scoring, shortlist and report.

    python score_run.py finalists    --store S --profile P --out finalists.json
    python score_run.py enrich       --store S --profile P --cache DIR [--only finalists.json]
    python score_run.py score        --store S --profile P --template-de T --batch-out scorer_batch.json [--only finalists.json]
    python score_run.py apply-scores --store S --batch scorer_batch.json --scores scores.json --final-out final_batch.json
    python score_run.py apply-check  --store S --batch final_batch.json --check check.json
    python score_run.py report       --store S --out report.md [--since ISO]

All commands print JSON to stdout (report also writes Markdown).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from commute import commute, reset_failures  # noqa: E402
from geo import _area_failures, geocode, locate_listing, safe_area_facts  # noqa: E402
from net import HttpError  # noqa: E402
from scam import rent_reference, scam_risk  # noqa: E402
from score import score  # noqa: E402
from store import Store  # noqa: E402

CANDIDATES = ("triaged", "unsure")
MAX_SCORED_PER_RUN = 30  # the best 30 of a run reach review
FINALISTS = 30           # only these get area data and a real route (slow public APIs)
SHORTLIST_SIZE = 8  # Opus double-checks at most this many (the top ones) per run
REVIEW_FIELDS = ("summary", "pros", "cons", "greeting_de", "greeting_en", "listing_hook_de", "listing_hook_en")
LISTING_FIELDS = (
    "id", "url", "title", "city", "district", "neighbourhood", "postcode", "cold_rent", "warm_rent",
    "warm_rent_estimated", "heating_included", "deposit", "rooms", "living_space", "floor", "available_from",
    "available_kind", "fitted_kitchen", "balcony", "elevator", "pets", "photo_count", "private_offer",
    "plus_only_until", "description_excerpt",
)


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _out(obj) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    return 0


def _compact(entry: dict) -> dict:
    data = {k: entry.get(k) for k in LISTING_FIELDS}
    data.update(triage=(entry.get("triage") or {}).get("reasons"), area=entry.get("area"),
                scam_risk=entry.get("scam_risk"),
                commute=entry.get("commute"), geo_precision=(entry.get("geo") or {}).get("precision"),
                score=entry.get("score"))
    return data


def _only(args) -> Optional[set]:
    if not getattr(args, "only", None):
        return None
    return {str(i) for i in _load(args.only).get("ids", [])}


def _commute_reason(entry: dict, result: dict) -> str:
    c = entry.get("commute") or {}
    est = " (estimate)" if c.get("estimate") else ""
    if result["commute_over_limit"]:
        return f"commute {c.get('minutes')} min over limit{est}"
    return f"{c.get('transfers')} transfers, more than allowed{est}"


def cmd_finalists(args) -> int:
    """Rank all candidates with the triage commute estimate (no API calls) and keep the best FINALISTS."""
    store, profile = Store(args.store), _load(args.profile)
    rejected, ranked = [], []
    for entry in store.by_status(*CANDIDATES):
        result = score(entry, profile)
        if result["commute_over_limit"] or result["transfers_over_limit"]:
            entry["score"] = result
            store.set_status(entry["id"], "rejected", _commute_reason(entry, result))
            rejected.append(entry["id"])
        else:
            ranked.append((result["base_score"], entry["id"]))
    ranked.sort(reverse=True)
    ids = [lid for _, lid in ranked[:FINALISTS]]
    store.save()
    Path(args.out).write_text(json.dumps({"ids": ids}, indent=1), encoding="utf-8")
    return _out({"finalists": len(ids), "rejected_commute_estimate": rejected,
                 "not_finalists": max(0, len(ranked) - len(ids))})


def cmd_enrich(args) -> int:
    store, profile, cache = Store(args.store), _load(args.profile), Path(args.cache)
    loc = profile.get("location") or {}
    commute_cfg = loc.get("commute") if loc.get("mode") in ("commute", "both") else None
    destination, problems = None, []
    if commute_cfg:
        try:
            destination = geocode(commute_cfg["destination"], cache / "geo")
        except HttpError as exc:
            problems.append(f"destination geocoding failed: {exc}")
        if destination is None:
            problems.append("commute destination not found; commute will be skipped")
    done, only = 0, _only(args)
    reset_failures()
    _area_failures["count"] = 0
    for entry in store.by_status(*CANDIDATES):
        if only is not None and entry["id"] not in only:
            continue
        has_route = (entry.get("commute") or {}).get("estimate") is False
        if entry.get("area") and (has_route or not destination):
            continue
        try:
            point = locate_listing(entry, cache / "geo")
        except HttpError as exc:
            problems.append(f"{entry['id']}: geocoding failed ({exc})")
            continue
        if not point:
            problems.append(f"{entry['id']}: location not found")
            continue
        entry["geo"] = point
        entry["area"] = safe_area_facts(point["lat"], point["lon"], cache / "area")
        if destination:
            earlier = entry.get("commute") if (entry.get("commute") or {}).get("estimate") else None
            entry["commute"] = commute((point["lat"], point["lon"]), destination,
                                       commute_cfg.get("transport", "public_transport"), cache / "commute",
                                       fallback=earlier)
        done += 1
        store.save()  # save as we go: API calls are slow
    return _out({"enriched": done, "problems": problems})


def cmd_score(args) -> int:
    store, profile = Store(args.store), _load(args.profile)
    template = Path(args.template_de).read_text(encoding="utf-8") if args.template_de else ""
    rejected, scored, only = [], [], _only(args)
    reference = rent_reference(store.listings.values(), (profile.get("location") or {}).get("city"))
    for entry in store.by_status(*CANDIDATES):
        if only is not None and entry["id"] not in only:
            continue
        entry["scam_risk"] = scam_risk(entry, reference)
        result = score(entry, profile)
        entry["score"] = result
        if result["commute_over_limit"] or result["transfers_over_limit"]:
            store.set_status(entry["id"], "rejected", _commute_reason(entry, result))
            rejected.append(entry["id"])
        else:
            scored.append(entry)
    scored.sort(key=lambda e: e["score"]["base_score"], reverse=True)
    batch = scored[:MAX_SCORED_PER_RUN]
    store.save()
    Path(args.batch_out).write_text(json.dumps({
        "profile": {"household": profile.get("household"), "area": profile.get("area"),
                    "location": {"city": (profile.get("location") or {}).get("city")},
                    "extra_wishes": (profile.get("search") or {}).get("extra_wishes")},
        "template_de": template, "listings": [_compact(e) for e in batch],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return _out({"to_scorer": len(batch), "rejected_commute": rejected,
                 "left_for_next_run": max(0, len(scored) - len(batch))})


def _clean_review(item: dict) -> dict:
    review = {}
    for key in REVIEW_FIELDS:
        value = item.get(key)
        if key in ("pros", "cons"):
            review[key] = [str(v)[:80] for v in value][:3] if isinstance(value, list) else []
        elif isinstance(value, str):
            review[key] = value.strip()[:400]
    return review


def cmd_apply_scores(args) -> int:
    store, batch, output = Store(args.store), _load(args.batch), _load(args.scores)
    ids = [l["id"] for l in batch["listings"]]
    items = {str(i.get("id")): i for i in (output.get("results") if isinstance(output, dict) else output) or []
             if isinstance(i, dict)}
    problems, ranked = [], []
    for lid in ids:
        entry, item = store.get(lid), items.get(lid)
        if entry is None:
            continue
        base = entry["score"]["base_score"]
        if item is None:
            problems.append(f"{lid}: missing from scorer output")
            entry["review"], adjustment = {}, 0
        else:
            adjustment = item.get("adjustment") if isinstance(item.get("adjustment"), int) else 0
            adjustment = max(-10, min(10, adjustment))
            entry["review"] = _clean_review(item)
            if adjustment:
                entry["review"]["adjustment_reason"] = str(item.get("adjustment_reason") or "")[:200]
        entry["score"]["adjustment"] = adjustment
        entry["score"]["final"] = max(0, min(100, base + adjustment))
        # Reviewable now; the Opus final check may still flag the top ones (they then go back to "scored").
        store.set_status(lid, "ready_for_review" if entry["review"] else "scored")
        ranked.append(entry)
    ranked.sort(key=lambda e: e["score"]["final"], reverse=True)
    shortlist = [e for e in ranked if e.get("review")][:SHORTLIST_SIZE]
    store.save()
    final_batch = {"template_de": batch.get("template_de", ""),
                   "listings": [dict(_compact(e), review=e["review"]) for e in shortlist]}
    Path(args.final_out).write_text(json.dumps(final_batch, ensure_ascii=False, indent=1), encoding="utf-8")
    return _out({"scored": len(ranked), "shortlist": [e["id"] for e in shortlist], "problems": problems})


def cmd_apply_check(args) -> int:
    store, batch, output = Store(args.store), _load(args.batch), _load(args.check)
    items = {str(i.get("id")): i for i in (output.get("results") if isinstance(output, dict) else output) or []
             if isinstance(i, dict)}
    counts, problems = Counter(), []
    for listing in batch["listings"]:
        lid, entry = listing["id"], store.get(listing["id"])
        item = items.get(lid)
        if entry is None:
            continue
        if item is None:
            problems.append(f"{lid}: missing from final check")
            entry["check"] = {"ok": None, "issues": ["not checked"]}
            counts["unchecked"] += 1  # stays reviewable, like listings below the top 8
            continue
        fixes = {k: v for k, v in (item.get("fixes") or {}).items() if k in REVIEW_FIELDS}
        entry["review"].update(_clean_review(fixes))
        entry["check"] = {"ok": bool(item.get("ok")), "issues": [str(i)[:200] for i in item.get("issues") or []][:5],
                          "fixed": sorted(fixes)}
        if entry["check"]["ok"]:
            if entry.get("status") != "ready_for_review":
                store.set_status(lid, "ready_for_review")
            counts["fixed" if fixes else "ok"] += 1
        else:
            store.set_status(lid, "scored", "final check flagged an issue")
            counts["flagged"] += 1  # back to "scored"; the report shows the issue
    store.save()
    return _out({"counts": dict(counts), "problems": problems})


def _row(e: dict) -> str:
    def fmt(v, suffix=""):
        return "?" if v is None else f"{v:g}{suffix}" if isinstance(v, (int, float)) else str(v)
    place = " / ".join(x for x in (e.get("neighbourhood"), e.get("district")) if x) or "?"
    warm = fmt(e.get("warm_rent"), " €") + (" (est.)" if e.get("warm_rent_estimated") else "")
    commute = e.get("commute") or {}
    commute_txt = "–"
    if commute.get("minutes"):
        commute_txt = f"{commute['minutes']} min" + (" (est.)" if commute.get("estimate") else "")
        if commute.get("transfers") is not None:
            commute_txt += f" · {commute['transfers']} transfer{'s' if commute['transfers'] != 1 else ''}"
    score = (e.get("score") or {}).get("final", (e.get("score") or {}).get("base_score", "?"))
    summary = ((e.get("review") or {}).get("summary") or "").replace("|", "/")
    risk = e.get("scam_risk") or {}
    risk_txt = risk.get("emoji", "")
    if risk.get("level") in ("medium", "high"):
        risk_txt += " " + "; ".join(risk.get("signals") or []).replace("|", "/")
    return (f"| {score} | {place} | {warm} | {fmt(e.get('rooms'))} | {fmt(e.get('living_space'), ' m²')} | "
            f"{e.get('available_from') or e.get('available_kind') or '?'} | {commute_txt} | {risk_txt} | {summary} | [open]({e.get('url')}) |")


def cmd_report(args) -> int:
    store = Store(args.store)
    entries = list(store.listings.values())
    if args.since:
        entries = [e for e in entries if any(h.get("at", "") >= args.since for h in e.get("history") or [])]
    ready = sorted(store.by_status("ready_for_review"), key=lambda e: -e["score"].get("final", 0))
    flagged = [e for e in entries if e.get("status") == "scored" and e.get("check") and e["check"]["ok"] is False]
    reasons = Counter()
    for e in entries:
        if e.get("status") == "rejected":
            reasons.update((e.get("filter") or {}).get("reasons") or ["triage or commute"])
    head = ("| Score | Area | Warm rent | Rooms | Size | Available | Commute | Scam risk | Summary | Link |\n"
            "|---|---|---|---|---|---|---|---|---|---|")
    lines = ["# immo-finder report", "", f"## Ready for review ({len(ready)})", "", head, *[_row(e) for e in ready]]
    if flagged:
        lines += ["", "## Needs a look (final check flagged)", "", head, *[_row(e) for e in flagged],
                  *[f"- {e['id']}: {'; '.join(e['check']['issues'])}" for e in flagged]]
    if reasons:
        lines += ["", "## Rejected this run", "", *[f"- {n} × {r}" for r, n in reasons.most_common()]]
    lines += ["", "_Area facts: © OpenStreetMap contributors. Commute: [Transitous](https://transitous.org/sources/) "
              "for the finalists, otherwise an estimate (marked est.). Scores are estimates; judge the flat at the viewing._"]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _out({"report": str(args.out), "ready": len(ready), "flagged": len(flagged), "rejected": dict(reasons)})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("finalists"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("enrich"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--cache", required=True); p.add_argument("--only")
    p = sub.add_parser("score"); p.add_argument("--store", required=True); p.add_argument("--profile", required=True); p.add_argument("--template-de"); p.add_argument("--batch-out", required=True); p.add_argument("--only")
    p = sub.add_parser("apply-scores"); p.add_argument("--store", required=True); p.add_argument("--batch", required=True); p.add_argument("--scores", required=True); p.add_argument("--final-out", required=True)
    p = sub.add_parser("apply-check"); p.add_argument("--store", required=True); p.add_argument("--batch", required=True); p.add_argument("--check", required=True)
    p = sub.add_parser("report"); p.add_argument("--store", required=True); p.add_argument("--out", required=True); p.add_argument("--since")
    args = parser.parse_args(argv)
    return {"finalists": cmd_finalists, "enrich": cmd_enrich, "score": cmd_score, "apply-scores": cmd_apply_scores,
            "apply-check": cmd_apply_check, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

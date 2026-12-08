"""Tests for hard_filter.py, store.py and search_run.py (end to end on synthetic fixtures)."""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import search_run  # noqa: E402
from hard_filter import REASONS, hard_filter  # noqa: E402
from listing import normalize  # noqa: E402
from store import Store  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "raw_exposes.json"
RAW = {r["id"]: r for r in json.loads(FIXTURES.read_text(encoding="utf-8"))}
PROFILE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


def listing(listing_id, **overrides):
    record = normalize(RAW[listing_id], NOW)
    record.update(overrides)
    return record


class HardFilter(unittest.TestCase):
    def test_good_listing_passes(self):
        result = hard_filter(listing("900000001"), PROFILE, NOW)
        self.assertEqual(result["verdict"], "pass", result)
        self.assertEqual(result["reasons"], [])

    def test_rejections(self):
        cases = {
            "900000002": "over_budget",
            "900000003": "swap_listing",
            "900000005": "wbs_required",
            "900000006": "temporary_rental",
            "900000007": "inactive",
        }
        for lid, reason in cases.items():
            with self.subTest(lid=lid):
                result = hard_filter(listing(lid), PROFILE, NOW)
                self.assertEqual(result["verdict"], "reject")
                self.assertIn(reason, result["reasons"])
                self.assertIn(reason, REASONS)

    def test_missing_data_never_rejects(self):
        result = hard_filter(listing("900000001", warm_rent=None, cold_rent=None, fitted_kitchen=None), PROFILE, NOW)
        self.assertEqual(result["verdict"], "pass")
        self.assertIn("warm_rent", result["unknowns"])
        self.assertIn("fitted_kitchen", result["unknowns"])

    def test_required_kitchen_missing(self):
        result = hard_filter(listing("900000001", fitted_kitchen=False), PROFILE, NOW)
        self.assertIn("no_fitted_kitchen", result["reasons"])

    def test_plus_only_is_a_flag_not_a_rejection(self):
        result = hard_filter(listing("900000004"), PROFILE, NOW)
        self.assertEqual(result["verdict"], "pass")
        self.assertIn("plus_only", result["flags"])
        with_plus = dict(PROFILE, immoscout_plus=True)
        self.assertNotIn("plus_only", hard_filter(listing("900000004"), with_plus, NOW)["flags"])

    def test_pets(self):
        profile = copy.deepcopy(PROFILE)
        profile["household"]["pets"] = "cat"
        self.assertIn("no_pets", hard_filter(listing("900000009"), profile, NOW)["reasons"])
        self.assertNotIn("no_pets", hard_filter(listing("900000009"), PROFILE, NOW)["reasons"])

    def test_estimated_warm_rent_is_flagged(self):
        profile = copy.deepcopy(PROFILE)
        profile["search"]["fitted_kitchen"] = "flexible"
        result = hard_filter(listing("900000009"), profile, NOW)
        self.assertIn("warm_rent_estimated", result["flags"])


class StoreTests(unittest.TestCase):
    def test_final_status_is_not_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "listings.json")
            store.upsert({"id": "1"})
            store.set_status("1", "applied")
            self.assertFalse(store.set_status("1", "filtered"))
            store.upsert({"id": "1", "warm_rent": 900})  # refresh keeps status
            self.assertEqual(store.get("1")["status"], "applied")
            store.save()
            self.assertEqual(Store(Path(tmp) / "listings.json").get("1")["warm_rent"], 900)

    def test_unknown_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "listings.json")
            store.upsert({"id": "1"})
            with self.assertRaises(ValueError):
                store.set_status("1", "maybe")


class Pipeline(unittest.TestCase):
    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = search_run.main(list(argv))
        self.assertEqual(code, 0)
        return json.loads(buf.getvalue())

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store, profile = str(tmp / "listings.json"), str(tmp / "profile.json")
            (tmp / "profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
            results = {"kind": "results", "entries": [{"id": i} for i in RAW]}
            (tmp / "results.json").write_text(json.dumps(results), encoding="utf-8")

            page = self.run_cmd("results", "--store", store, "--profile", profile, "--results", str(tmp / "results.json"))
            self.assertEqual(page["new"], 9)
            picked = self.run_cmd("pick", "--store", store, "--profile", profile)
            self.assertEqual(len(picked["to_open"]), 9)  # 9 fixtures, all unknown on the result page

            ingest = self.run_cmd("ingest", "--store", store, "--profile", profile,
                                  "--raw", str(FIXTURES), "--batch-out", str(tmp / "batch.json"))
            self.assertEqual(ingest["blocked_or_unknown"], ["900000008"])
            batch = json.loads((tmp / "batch.json").read_text(encoding="utf-8"))
            batch_ids = [l["id"] for l in batch["listings"]]
            self.assertIn("900000001", batch_ids)
            self.assertNotIn("900000002", batch_ids)
            self.assertNotIn("form_fields", batch["listings"][0])  # kept out of the model prompt
            self.assertNotIn("900000004", batch_ids)  # Plus-only window open: waits, no triage
            self.assertEqual(Store(store).get("900000004")["status"], "plus_only")
            self.assertIn("900000009", batch_ids)

            triage = {"results": [
                {"id": "900000001", "verdict": "pass", "reasons": []},
                {"id": "900000009", "verdict": "reject", "reasons": ["'nur befristet' in text"]},
                {"id": "999", "verdict": "pass"},
            ]}
            (tmp / "triage.json").write_text(json.dumps(triage), encoding="utf-8")
            applied = self.run_cmd("apply-triage", "--store", store, "--batch", str(tmp / "batch.json"),
                                   "--triage", str(tmp / "triage.json"))
            self.assertTrue(any("unexpected item" in p for p in applied["problems"]))
            s = Store(store)
            self.assertEqual(s.get("900000001")["status"], "triaged")
            self.assertEqual(s.get("900000009")["status"], "rejected")
            self.assertEqual(s.get("900000008")["status"], "candidate")  # blocked page: still a candidate, retried
            for lid in set(batch_ids) - {"900000001", "900000009"}:
                self.assertEqual(s.get(lid)["status"], "unsure")  # missing from output

            again = self.run_cmd("results", "--store", store, "--profile", profile, "--results", str(tmp / "results.json"))
            self.assertTrue(again["nothing_new"])
            picked = self.run_cmd("pick", "--store", store, "--profile", profile)
            self.assertEqual(picked["to_open"], ["900000008"])

    def test_scam_signal_never_passes(self):
        verdicts, _ = search_run.validate_triage(["1"], {"results": [
            {"id": "1", "verdict": "pass", "reasons": [], "scam_signals": ["keys by post"]}]})
        self.assertEqual(verdicts["1"]["scam_signals"], ["keys by post"])

    def test_reject_without_reason_becomes_unsure(self):
        verdicts, problems = search_run.validate_triage(["1"], [{"id": "1", "verdict": "reject"}])
        self.assertEqual(verdicts["1"]["verdict"], "unsure")
        self.assertTrue(problems)

    def test_run_cap(self):
        self.assertEqual(search_run.max_listings({"run": {"max_listings_per_run": 500}}), search_run.HARD_CAP_LISTINGS)
        self.assertEqual(search_run.max_listings({}), search_run.DEFAULT_MAX_LISTINGS)


if __name__ == "__main__":
    unittest.main()

"""Tests for the finer search criteria (floors, transfers, extra wishes) and the scam-risk indicator."""
import copy
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import profile as profile_mod  # noqa: E402
from hard_filter import hard_filter  # noqa: E402
from listing import parse_floor  # noqa: E402
from scam import rent_reference, scam_risk  # noqa: E402
from score import score  # noqa: E402

PROFILE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
# Example profile: no ground floor, max 3rd floor without elevator, max 1 transfer, 35 min.


def flat(**kw):
    base = {"id": "1", "active": True, "warm_rent": 1100, "rooms": 2, "living_space": 60, "fitted_kitchen": True,
            "photo_count": 8, "floor_level": 2, "floor_kind": "upper", "elevator": False}
    base.update(kw)
    return base


class Floors(unittest.TestCase):
    def test_parse_floor(self):
        cases = {"0": (0, "ground"), "EG": (0, "ground"), "Hochparterre": (0, "raised_ground"),
                 "Souterrain": (-1, "basement"), "3 von 5": (3, "upper"), "DG": (None, "top"), None: (None, None)}
        for raw, expected in cases.items():
            self.assertEqual(parse_floor(raw), expected, raw)

    def reasons(self, **kw):
        return hard_filter(flat(**kw), PROFILE)

    def test_ground_floor_rejected(self):
        self.assertIn("ground_floor", self.reasons(floor_level=0, floor_kind="ground")["reasons"])
        self.assertIn("ground_floor", self.reasons(floor_level=-1, floor_kind="basement")["reasons"])

    def test_raised_ground_and_unknown_go_to_triage(self):
        raised = self.reasons(floor_level=0, floor_kind="raised_ground")
        self.assertNotIn("ground_floor", raised["reasons"])
        self.assertIn("floor", raised["unknowns"])
        self.assertIn("floor", self.reasons(floor_level=None, floor_kind=None)["unknowns"])

    def test_high_floor_without_elevator(self):
        self.assertIn("high_floor_no_elevator", self.reasons(floor_level=4)["reasons"])
        self.assertEqual(self.reasons(floor_level=3)["reasons"], [])
        self.assertEqual(self.reasons(floor_level=5, elevator=True)["reasons"], [])
        unknown_lift = self.reasons(floor_level=5, elevator=None)
        self.assertNotIn("high_floor_no_elevator", unknown_lift["reasons"])
        self.assertIn("floor_and_elevator", unknown_lift["unknowns"])

    def test_flexible_profile_ignores_floors(self):
        profile = copy.deepcopy(PROFILE)
        profile["search"].pop("no_ground_floor")
        profile["search"].pop("max_floor_without_elevator")
        self.assertEqual(hard_filter(flat(floor_level=0, floor_kind="ground"), profile)["reasons"], [])
        self.assertEqual(hard_filter(flat(floor_level=6), profile)["reasons"], [])


class Transfers(unittest.TestCase):
    def result(self, transfers, estimate=False):
        return score(flat(commute={"minutes": 25, "transfers": transfers, "source": "x", "estimate": estimate}), PROFILE)

    def test_limits(self):
        self.assertFalse(self.result(1)["transfers_over_limit"])
        self.assertTrue(self.result(2)["transfers_over_limit"])
        self.assertFalse(self.result(2, estimate=True)["transfers_over_limit"])  # one transfer of slack
        self.assertTrue(self.result(3, estimate=True)["transfers_over_limit"])

    def test_fewer_transfers_score_higher_and_label(self):
        direct, one = self.result(0), self.result(1)
        self.assertGreaterEqual(direct["base_score"], one["base_score"])
        profile = copy.deepcopy(PROFILE)
        profile["location"]["commute"]["max_transfers"] = 0
        penalised = score(flat(commute={"minutes": 25, "transfers": 1, "source": "x", "estimate": True}), profile)
        self.assertLess(penalised["parts"]["commute"]["value"], direct["parts"]["commute"]["value"])
        self.assertIn("1 transfer", one["parts"]["commute"]["why"])


class Profile(unittest.TestCase):
    def errors(self, mutate):
        p = copy.deepcopy(PROFILE)
        mutate(p)
        return profile_mod.validate(p, today=date(2026, 12, 1)).errors

    def test_new_fields(self):
        self.assertEqual(self.errors(lambda p: None), [])
        self.assertTrue(self.errors(lambda p: p["search"].update(max_floor_without_elevator=-1)))
        self.assertTrue(self.errors(lambda p: p["search"].update(no_ground_floor="yes")))
        self.assertTrue(self.errors(lambda p: p["search"].update(extra_wishes="x" * 301)))
        self.assertTrue(self.errors(lambda p: p["location"]["commute"].update(max_transfers=9)))
        self.assertEqual(self.errors(lambda p: p["location"]["commute"].pop("max_transfers")), [])


class ScamRisk(unittest.TestCase):
    def reference_listings(self):
        return [{"extractor_version": 1, "city": "Berlin", "warm_rent": 1200, "living_space": 60} for _ in range(20)]

    def test_reference_needs_enough_samples(self):
        self.assertEqual(rent_reference(self.reference_listings(), "Berlin"), 20)
        self.assertIsNone(rent_reference(self.reference_listings()[:5], "Berlin"))
        self.assertIsNone(rent_reference(self.reference_listings(), "Hamburg"))

    def test_levels(self):
        ok = {"warm_rent": 1150, "living_space": 60, "photo_count": 10, "lat": 52.5, "lon": 13.4,
              "description_excerpt": "x" * 400, "cold_rent": 900, "deposit": 2700}
        self.assertEqual(scam_risk(ok, 20)["level"], "low")
        hidden = dict(ok, lat=None, photo_count=2)
        self.assertEqual(scam_risk(hidden, 20)["level"], "medium")
        cheap = dict(ok, warm_rent=500, triage={"scam_signals": ["landlord abroad, keys by post"]})
        risk = scam_risk(cheap, 20)
        self.assertEqual((risk["level"], risk["emoji"]), ("high", "🔴"))
        self.assertTrue(any("far below" in s for s in risk["signals"]))
        self.assertIn("deposit above the legal maximum of 3 cold rents",
                      scam_risk(dict(ok, deposit=4000), 20)["signals"])
        self.assertEqual(scam_risk(ok, None)["level"], "low")  # no reference yet: price is not judged


if __name__ == "__main__":
    unittest.main()

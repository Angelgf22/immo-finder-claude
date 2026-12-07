"""Tests for scripts/profile.py. Run with: python -m unittest discover tests"""
import copy
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import profile as profile_mod  # noqa: E402  (scripts/profile.py, shadows stdlib 'profile')

EXAMPLE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 7)


def validate(p):
    return profile_mod.validate(p, today=TODAY)


class ExampleProfile(unittest.TestCase):
    def test_example_is_valid_without_warnings(self):
        report = validate(EXAMPLE)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

    def test_summary_mentions_budget_and_commute(self):
        text = profile_mod.summary(EXAMPLE)
        self.assertIn("1300 EUR warm rent", text)
        self.assertIn("Commute: max 35 min", text)


class Errors(unittest.TestCase):
    def setUp(self):
        self.p = copy.deepcopy(EXAMPLE)

    def test_missing_budget(self):
        del self.p["search"]["warm_rent_max"]
        self.assertIn("search.warm_rent_max is missing", validate(self.p).errors)

    def test_boolean_is_not_a_number(self):
        self.p["search"]["warm_rent_max"] = True
        self.assertTrue(any("boolean" in e for e in validate(self.p).errors))

    def test_bad_enum(self):
        self.p["search"]["furnished"] = "maybe"
        self.assertTrue(any("search.furnished" in e for e in validate(self.p).errors))

    def test_move_in_order(self):
        self.p["search"]["move_in"] = {"earliest": "2027-06-01", "latest": "2027-01-01"}
        self.assertTrue(any("earliest is after" in e for e in validate(self.p).errors))

    def test_districts_mode_needs_districts(self):
        self.p["location"]["mode"] = "districts"
        self.assertTrue(any("districts is empty" in e for e in validate(self.p).errors))

    def test_city_is_required(self):
        del self.p["location"]["city"]
        self.assertIn("location.city is missing", validate(self.p).errors)

    def test_bad_email(self):
        self.p["applicant"]["email"] = "not-an-email"
        self.assertTrue(any("applicant.email" in e for e in validate(self.p).errors))


class Warnings(unittest.TestCase):
    def setUp(self):
        self.p = copy.deepcopy(EXAMPLE)

    def test_too_many_priorities(self):
        self.p["area"]["priorities"] = ["transit", "supermarket", "safety", "quiet"]
        self.assertTrue(any("fewer results" in w for w in validate(self.p).warnings))

    def test_rent_to_income(self):
        self.p["search"]["warm_rent_max"] = 2500
        self.assertTrue(any("of net household income" in w for w in validate(self.p).warnings))

    def test_no_schufa(self):
        self.p["applicant"]["documents_ready"] = ["payslips"]
        self.assertTrue(any("SCHUFA" in w for w in validate(self.p).warnings))

    def test_other_city_districts_are_not_checked_against_berlin(self):
        self.p["location"]["city"] = "München"
        self.p["location"]["mode"] = "districts"
        self.p["location"]["districts"] = ["Schwabing", "Maxvorstadt"]
        report = validate(self.p)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

    def test_ortsteil_is_only_a_warning(self):
        self.p["location"]["mode"] = "both"
        self.p["location"]["districts"] = ["Moabit"]
        report = validate(self.p)
        self.assertEqual(report.errors, [])
        self.assertTrue(any("Ortsteile" in w for w in report.warnings))


if __name__ == "__main__":
    unittest.main()

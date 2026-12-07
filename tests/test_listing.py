"""Tests for scripts/listing.py (German parsing and normalisation)."""
import json
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from listing import normalize, parse_de_date, parse_de_number  # noqa: E402

RAW = {r["id"]: r for r in json.loads((ROOT / "tests" / "fixtures" / "raw_exposes.json").read_text(encoding="utf-8"))}
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


class Numbers(unittest.TestCase):
    def test_formats(self):
        cases = {
            "1.240,73 €": 1240.73, "+ 264 €": 264, "3722.19": 3722.19, "1.543 €": 1543,
            "60,46 m²": 60.46, "2,5": 2.5, "1.160,50 €": 1160.5, "12.345.678": 12345678,
            2: 2.0, "keine Angabe": None, None: None, True: None,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_de_number(raw), expected)


class Dates(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_de_date("15.12.2026", TODAY), (date(2026, 12, 15), "date"))
        self.assertEqual(parse_de_date("08.12.26", TODAY), (date(2026, 12, 8), "date"))
        self.assertEqual(parse_de_date("sofort", TODAY), (TODAY, "immediate"))
        self.assertEqual(parse_de_date("ab sofort", TODAY), (TODAY, "immediate"))
        self.assertEqual(parse_de_date("nach Vereinbarung", TODAY), (None, "negotiable"))
        self.assertEqual(parse_de_date("2027-09-30", TODAY), (date(2027, 9, 30), "date"))
        self.assertEqual(parse_de_date("31.02.2027", TODAY), (None, None))
        self.assertEqual(parse_de_date("keine Angabe", TODAY), (None, None))


class Normalize(unittest.TestCase):
    def test_good_listing(self):
        l = normalize(RAW["900000001"], NOW)
        self.assertTrue(l["active"])
        self.assertEqual(l["district"], "Mitte")
        self.assertEqual(l["neighbourhood"], "Moabit")
        self.assertEqual(l["warm_rent"], 1160.5)
        self.assertFalse(l["warm_rent_estimated"])
        self.assertEqual(l["deposit"], round(3 * 890.5, 2))  # "3 Nettokaltmieten"
        self.assertEqual(l["available_from"], "2027-04-01")
        self.assertTrue(l["fitted_kitchen"])
        self.assertFalse(l["elevator"])
        self.assertIsNone(l["pets"])  # no_information
        self.assertEqual(l["photo_count"], 9)
        self.assertTrue(l["heating_included"])
        self.assertIn("[Objektbeschreibung]", l["description_excerpt"])

    def test_labels_only_fallback(self):
        l = normalize(RAW["900000009"], NOW)
        self.assertEqual(l["cold_rent"], 950)
        self.assertEqual(l["warm_rent"], 1230)
        self.assertTrue(l["warm_rent_estimated"])
        self.assertEqual(l["rooms"], 2.5)
        self.assertEqual(l["living_space"], 64.5)
        self.assertEqual(l["pets"], "not_allowed")
        self.assertIsNone(l["heating_costs"])
        self.assertIsNone(l["fitted_kitchen"])

    def test_flags(self):
        self.assertTrue(normalize(RAW["900000003"], NOW)["swap_title"])
        self.assertTrue(normalize(RAW["900000005"], NOW)["wbs_required"])
        temp = normalize(RAW["900000006"], NOW)
        self.assertTrue(temp["limited"])
        self.assertEqual(temp["limited_until"], "2027-09-30")
        plus = normalize(RAW["900000004"], NOW)
        self.assertTrue(plus["plus_only_until"].startswith("2026-12-09T10:00"))
        self.assertEqual(plus["available_kind"], "negotiable")

    def test_removed_and_blocked(self):
        self.assertFalse(normalize(RAW["900000007"], NOW)["active"])
        blocked = normalize(RAW["900000008"], NOW)
        self.assertTrue(blocked["blocked"])
        self.assertIsNone(blocked["active"])


if __name__ == "__main__":
    unittest.main()

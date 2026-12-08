"""Tests for score.py, geo/commute helpers and score_run.py (network mocked)."""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import commute  # noqa: E402
from net import HttpError  # noqa: E402
import geo  # noqa: E402
import score_run  # noqa: E402
from score import score  # noqa: E402
from store import Store  # noqa: E402

PROFILE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
GOOD_AREA = {"transit_walk_min": 4, "transit_kind": "U-Bahn", "supermarket_m": 250, "park_m": 200,
             "nightlife_400m": 4, "schools_kitas_1km": 3}
BAD_AREA = {"transit_walk_min": 25, "transit_kind": "tram", "supermarket_m": None, "park_m": 1500,
            "nightlife_400m": 40, "schools_kitas_1km": 0}


def listing(**kw):
    base = {"id": "1", "city": "Berlin", "warm_rent": 1000, "fitted_kitchen": True, "balcony": True,
            "area": GOOD_AREA, "commute": {"minutes": 20, "source": "Transitous", "estimate": False}}
    base.update(kw)
    return base


class Scoring(unittest.TestCase):
    def test_good_beats_bad(self):
        good = score(listing(), PROFILE)
        bad = score(listing(warm_rent=1290, balcony=False, area=BAD_AREA,
                            commute={"minutes": 40, "source": "Transitous", "estimate": False}), PROFILE)
        self.assertGreater(good["base_score"], bad["base_score"] + 30)
        self.assertLessEqual(good["base_score"], 100)
        self.assertGreaterEqual(bad["base_score"], 0)

    def test_every_part_is_explained(self):
        parts = score(listing(), PROFILE)["parts"]
        for name in ("price", "commute", "area:transit", "area:supermarket", "area:safety", "features", "style"):
            self.assertIn(name, parts)
            self.assertTrue(parts[name]["why"])

    def test_unknown_data_is_neutral(self):
        parts = score(listing(area={}, warm_rent=None), PROFILE)["parts"]
        self.assertEqual(parts["price"]["value"], 0.5)
        self.assertEqual(parts["area:transit"]["value"], 0.5)
        self.assertEqual(parts["area:safety"]["why"], "no area data")

    def test_no_safety_dataset_is_neutral(self):
        parts = score(listing(), PROFILE)["parts"]
        self.assertEqual(parts["area:safety"]["value"], 0.5)
        self.assertIn("no safety data", parts["area:safety"]["why"])

    def test_commute_limit_tolerances(self):
        # Example profile: max 35 min. Real routes may exceed it by 15 % (40 min), estimates by 25 % (43 min).
        over = lambda minutes, est: score(listing(commute={"minutes": minutes, "source": "x", "estimate": est}),
                                          PROFILE)["commute_over_limit"]
        self.assertFalse(over(40, False))
        self.assertTrue(over(41, False))
        self.assertFalse(over(43, True))
        self.assertTrue(over(44, True))

    def test_without_commute_area_gets_the_weight(self):
        profile = copy.deepcopy(PROFILE)
        profile["location"]["mode"] = "districts"
        profile["location"]["districts"] = ["Mitte"]
        result = score(listing(), profile)
        self.assertNotIn("commute", result["weights"])
        self.assertEqual(result["weights"]["area"], 60)


class Helpers(unittest.TestCase):
    def test_haversine(self):
        # Two points ~1.11 km apart along a meridian.
        self.assertAlmostEqual(geo.haversine_m(52.0, 13.0, 52.01, 13.0), 1112, delta=5)

    def test_commute_departure_is_midweek_morning(self):
        dep = commute.next_weekday_8am(date(2026, 12, 7))  # a Monday
        self.assertIn(dep.weekday(), (1, 2, 3))
        self.assertEqual(dep.hour, 8)

    def test_departure_sent_in_utc(self):
        from datetime import datetime
        self.assertEqual(commute.german_time_to_utc(datetime(2026, 12, 9, 8)), datetime(2026, 12, 9, 7))
        self.assertEqual(commute.german_time_to_utc(datetime(2027, 6, 9, 8)), datetime(2027, 6, 9, 6))
        self.assertEqual(commute.german_time_to_utc(datetime(2027, 3, 28, 8)), datetime(2027, 3, 28, 6))  # DST starts

    def test_transitous_route_and_fallbacks(self):
        commute.reset_failures()
        with mock.patch.object(commute, "transitous_route", return_value={"minutes": 23, "transfers": 1}):
            result = commute.commute((52.52, 13.41), (52.51, 13.37), "public_transport")
        self.assertEqual((result["minutes"], result["transfers"], result["source"]), (23, 1, "Transitous"))
        self.assertFalse(result["estimate"])
        ai = {"minutes": 31, "transfers": 2, "source": "AI estimate", "estimate": True}
        with mock.patch.object(commute, "transitous_route", side_effect=HttpError(None, "timeout")):
            first = commute.commute((52.52, 13.41), (52.51, 13.37), "public_transport", fallback=ai)
            commute.commute((52.52, 13.41), (52.51, 13.37), "public_transport")
        self.assertEqual((first["minutes"], first["source"], first["estimate"]), (31, "AI estimate", True))
        # After two failures in a row Transitous is not called again this run.
        with mock.patch.object(commute, "transitous_route", side_effect=AssertionError("must not call")):
            self.assertTrue(commute.commute((52.52, 13.41), (52.51, 13.37), "public_transport")["estimate"])
        commute.reset_failures()
        with mock.patch.object(commute, "transitous_route", side_effect=AssertionError("must not call")):
            self.assertEqual(commute.commute((52.52, 13.41), (52.51, 13.37), "bike")["source"], "straight-line estimate")

    def test_area_facts_parsing(self):
        fake = {"elements": [
            {"lat": 52.5205, "lon": 13.4095, "tags": {"railway": "station", "station": "subway"}},
            {"lat": 52.5210, "lon": 13.4100, "tags": {"shop": "supermarket"}},
            {"center": {"lat": 52.5250, "lon": 13.4100}, "tags": {"leisure": "park"}},
            {"lat": 52.5201, "lon": 13.4051, "tags": {"amenity": "bar"}},
            {"lat": 52.5202, "lon": 13.4052, "tags": {"amenity": "kindergarten"}},
        ]}
        with mock.patch.object(geo, "get_json", return_value=fake):
            facts = geo.area_facts(52.52, 13.405, None)
        self.assertEqual(facts["transit_kind"], "U-Bahn")
        self.assertEqual(facts["nightlife_400m"], 1)
        self.assertEqual(facts["schools_kitas_1km"], 1)
        self.assertIsNotNone(facts["supermarket_m"])
        self.assertIsNotNone(facts["park_m"])


class Pipeline(unittest.TestCase):
    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(score_run.main(list(argv)), 0)
        return json.loads(buf.getvalue())

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store_path, profile_path = tmp / "listings.json", tmp / "profile.json"
            profile_path.write_text(json.dumps(PROFILE), encoding="utf-8")
            (tmp / "t.de.md").write_text("{{greeting}}\n\n{{listing_hook}} Wir sind ...", encoding="utf-8")
            store = Store(store_path)
            for lid, warm in (("a", 1000), ("b", 1250), ("c", 1100)):
                store.upsert({"id": lid, "city": "Berlin", "warm_rent": warm, "postcode": "10115",
                              "lat": 52.53, "lon": 13.38, "fitted_kitchen": True, "url": f"https://x/{lid}"})
                store.set_status(lid, "triaged")
            store.save()

            with mock.patch.object(score_run, "geocode", return_value=(52.52, 13.41)), \
                 mock.patch.object(score_run, "safe_area_facts", return_value=GOOD_AREA), \
                 mock.patch.object(score_run, "commute",
                                   side_effect=[{"minutes": 20, "source": "Transitous", "estimate": False},
                                                {"minutes": 90, "source": "Transitous", "estimate": False},
                                                {"minutes": 25, "source": "Transitous", "estimate": False}]):
                enriched = self.run_cmd("enrich", "--store", str(store_path), "--profile", str(profile_path),
                                        "--cache", str(tmp / "cache"))
            self.assertEqual(enriched["enriched"], 3)

            scored = self.run_cmd("score", "--store", str(store_path), "--profile", str(profile_path),
                                  "--template-de", str(tmp / "t.de.md"), "--batch-out", str(tmp / "sb.json"))
            self.assertEqual(scored["rejected_commute"], ["b"])
            self.assertEqual(scored["to_scorer"], 2)

            (tmp / "scores.json").write_text(json.dumps({"results": [
                {"id": "a", "summary": "Bright flat.", "pros": ["U-Bahn"], "cons": [], "adjustment": 50,
                 "adjustment_reason": "too much", "greeting_de": "Sehr geehrte Damen und Herren,",
                 "listing_hook_de": "mit Interesse habe ich Ihre Anzeige gelesen.", "evil": "ignored"},
            ]}), encoding="utf-8")
            applied = self.run_cmd("apply-scores", "--store", str(store_path), "--batch", str(tmp / "sb.json"),
                                   "--scores", str(tmp / "scores.json"), "--final-out", str(tmp / "fb.json"))
            self.assertEqual(applied["shortlist"], ["a"])  # c has no review
            self.assertTrue(any("c: missing" in p for p in applied["problems"]))
            a = Store(store_path).get("a")
            self.assertEqual(a["score"]["adjustment"], 10)  # clamped
            self.assertNotIn("evil", a["review"])

            (tmp / "check.json").write_text(json.dumps({"results": [
                {"id": "a", "ok": True, "fixes": {"listing_hook_de": "mit großem Interesse habe ich Ihre Anzeige gelesen.",
                                                   "url": "https://evil"}}]}), encoding="utf-8")
            checked = self.run_cmd("apply-check", "--store", str(store_path), "--batch", str(tmp / "fb.json"),
                                   "--check", str(tmp / "check.json"))
            self.assertEqual(checked["counts"], {"fixed": 1})
            a = Store(store_path).get("a")
            self.assertEqual(a["status"], "ready_for_review")
            self.assertEqual(a["url"], "https://x/a")  # fixes cannot touch listing data
            self.assertTrue(a["review"]["listing_hook_de"].startswith("mit großem"))

            report = self.run_cmd("report", "--store", str(store_path), "--out", str(tmp / "r.md"))
            self.assertEqual(report["ready"], 1)
            text = (tmp / "r.md").read_text(encoding="utf-8")
            self.assertIn("Bright flat.", text)
            self.assertIn("OpenStreetMap", text)


class Finalists(unittest.TestCase):
    def test_estimates_rank_and_far_ones_drop(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store = Store(tmp / "listings.json")
            for i in range(1, 36):
                minutes = 60 if i == 1 else 10 + i // 2  # example profile: max 35 min
                store.upsert(dict(listing(), id=str(i),
                                  commute={"minutes": minutes, "source": "AI estimate", "estimate": True}))
                store.set_status(str(i), "triaged")
            store.save()
            (tmp / "profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                score_run.main(["finalists", "--store", str(tmp / "listings.json"), "--profile",
                                str(tmp / "profile.json"), "--out", str(tmp / "finalists.json")])
            out = json.loads(buf.getvalue())
            self.assertEqual(out["rejected_commute_estimate"], ["1"])
            ids = json.loads((tmp / "finalists.json").read_text(encoding="utf-8"))["ids"]
            self.assertEqual(len(ids), score_run.FINALISTS)
            self.assertIn("2", ids)  # shortest commute ranks in


if __name__ == "__main__":
    unittest.main()

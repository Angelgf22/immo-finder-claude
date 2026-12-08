"""Tests for search_url.py, prefilter.py and the result-page commands of search_run.py (synthetic data, no network)."""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import prefilter  # noqa: E402
import search_run  # noqa: E402
import search_url  # noqa: E402
from store import Store  # noqa: E402

PROFILE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
ALEX = {"lat": 52.5219, "lon": 13.4132, "state": "Berlin"}


def fake_lookup(point):
    return lambda query, cache: point


class SearchUrl(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(search_url.slug("Treptow-Köpenick"), "treptow-koepenick")
        self.assertEqual(search_url.slug("Frankfurt am Main"), "frankfurt-am-main")
        self.assertEqual(search_url.slug("Neukölln"), "neukoelln")
        self.assertEqual(search_url.slug("Weißensee"), "weissensee")

    def test_filters_from_profile(self):
        params, described = search_url.filter_params(PROFILE)
        self.assertEqual(params["price"], "-1300.0")
        self.assertEqual(params["pricetype"], "calculatedtotalrent")
        self.assertEqual(params["numberofrooms"], "2.0-")
        self.assertEqual(params["livingspace"], "50.0-")
        self.assertEqual(params["equipment"], "builtinkitchen")  # balcony is only "preferred"
        self.assertEqual(params["sorting"], "2")
        self.assertIn("fitted kitchen", described)

    def test_commute_mode_uses_radius(self):
        out = search_url.build(PROFILE, None, fake_lookup(ALEX))
        url = urlparse(out["urls"][0]["url"])
        self.assertEqual(url.path, "/Suche/radius/wohnung-mieten")
        self.assertEqual(parse_qs(url.query)["geocoordinates"], ["52.5219;13.4132;10.5"])  # 35 min × 0.3 km
        self.assertEqual(out["center"], {"lat": 52.5219, "lon": 13.4132})

    def test_districts_mode_one_url_each(self):
        profile = copy.deepcopy(PROFILE)
        profile["location"].update(mode="districts", districts=["Mitte", "Treptow-Köpenick"])
        paths = [urlparse(u["url"]).path for u in search_url.build(profile, None, fake_lookup(ALEX))["urls"]]
        self.assertEqual(paths, ["/Suche/de/berlin/berlin/mitte/wohnung-mieten",
                                 "/Suche/de/berlin/berlin/treptow-koepenick/wohnung-mieten"])

    def test_other_city_uses_state_and_has_fallback(self):
        profile = copy.deepcopy(PROFILE)
        profile["location"].update(city="Köln", mode="districts", districts=[])
        out = search_url.build(profile, None, fake_lookup({"lat": 50.94, "lon": 6.96, "state": "Nordrhein-Westfalen"}))
        self.assertEqual(urlparse(out["urls"][0]["url"]).path, "/Suche/de/nordrhein-westfalen/koeln/wohnung-mieten")
        self.assertIn("/Suche/radius/", out["fallback"]["url"])

    def test_nothing_found(self):
        profile = copy.deepcopy(PROFILE)
        profile["location"].update(city="Nirgendwo", mode="districts", districts=[])
        out = search_url.build(profile, None, fake_lookup(None))
        self.assertEqual(out["urls"], [])
        self.assertTrue(out["notes"])


def entry(lid, **kw):
    base = {"id": lid, "title": "2 Zimmer mit Balkon", "warmRent": "1.100 €", "rooms": 2, "livingSpace": "60 m²",
            "photoCount": 8, "plusOnly": False, "lat": 52.52, "lon": 13.41}
    base.update(kw)
    return base


class Prefilter(unittest.TestCase):
    def test_result_reasons(self):
        reasons = lambda **kw: prefilter.result_reasons(prefilter.result_record(entry("1", **kw)), PROFILE)
        self.assertEqual(reasons(), [])
        self.assertEqual(reasons(warmRent="1.450 €"), ["over_budget"])
        self.assertEqual(reasons(warmRent=None, coldRent="1.350 €"), ["over_budget"])
        self.assertEqual(reasons(rooms=1), ["too_few_rooms"])
        self.assertEqual(reasons(livingSpace="35 m²"), ["too_small"])
        self.assertEqual(reasons(title="Tauschwohnung: 2 gegen 3 Zimmer"), ["swap_listing"])
        self.assertEqual(reasons(title="Neubau, WBS erforderlich"), ["wbs_required"])
        self.assertEqual(reasons(title="Neubau, kein WBS nötig"), [])
        self.assertEqual(reasons(warmRent=None, rooms=None, livingSpace=None), [])  # unknown never rejects

    def test_rank_prefers_close_cheap_large(self):
        center = {"lat": 52.52, "lon": 13.41}
        rec = lambda **kw: prefilter.result_record(entry("1", **kw))
        near = prefilter.rank(rec(), PROFILE, center, 10)
        far = prefilter.rank(rec(lat=52.60, lon=13.55), PROFILE, center, 10)
        pricey = prefilter.rank(rec(warmRent="1.300 €"), PROFILE, center, 10)
        self.assertGreater(near, far)
        self.assertGreater(near, pricey)
        self.assertTrue(0 <= far <= 100)


class ResultsCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.store, self.profile, self.page = tmp / "listings.json", tmp / "profile.json", tmp / "page.json"
        self.profile.write_text(json.dumps(PROFILE), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            search_run.main([str(a) for a in argv])
        return json.loads(buf.getvalue())

    def page_cmd(self, entries, **paging):
        self.page.write_text(json.dumps({"kind": "results", "structured": True, "entries": entries,
                                         "paging": dict({"page": 1, "pages": 3, "hits": 50, "next": "/p2"}, **paging)}),
                             encoding="utf-8")
        return self.run_cmd("results", "--store", self.store, "--profile", self.profile, "--results", self.page)

    def test_page_sorts_new_listings(self):
        out = self.page_cmd([entry("1"), entry("2", warmRent="2.000 €"), entry("3", plusOnly=True), entry("4")])
        self.assertEqual(out["new"], 4)
        self.assertEqual(out["counts"], {"candidate": 2, "rejected:over_budget": 1, "plus_only": 1})
        store = Store(self.store)
        self.assertEqual(store.get("2")["filter"]["stage"], "results")
        again = self.page_cmd([entry("1"), entry("2")])
        self.assertTrue(again["nothing_new"])
        self.assertEqual(again["next_page"], "/p2")

    def test_blocked_and_wrong_page(self):
        self.page.write_text(json.dumps({"kind": "results", "blocked": True}), encoding="utf-8")
        self.assertTrue(self.run_cmd("results", "--store", self.store, "--profile", self.profile,
                                     "--results", self.page)["blocked"])
        self.page.write_text(json.dumps({"kind": "results", "structured": False, "entries": []}), encoding="utf-8")
        self.assertTrue(self.run_cmd("results", "--store", self.store, "--profile", self.profile,
                                     "--results", self.page)["no_results_list"])

    def test_pick_ranks_caps_and_waits_for_plus(self):
        self.page_cmd([entry(str(i), lat=52.52 + i / 100) for i in range(1, 51)] + [entry("plus", plusOnly=True)])
        out = self.run_cmd("pick", "--store", self.store, "--profile", self.profile,
                           "--center", "52.52,13.41", "--radius", "10")
        self.assertEqual(len(out["to_open"]), search_run.DEFAULT_MAX_LISTINGS)
        self.assertEqual(out["to_open"][0], "1")  # closest first
        self.assertNotIn("plus", out["to_open"])
        self.assertEqual(out["plus_only_waiting"], 1)
        # 48 h later the Plus window is over and the listing competes like any other.
        store = Store(self.store)
        store.get("plus")["first_seen"] = (datetime.now(timezone.utc) - timedelta(hours=49)).isoformat()
        store.save()
        out = self.run_cmd("pick", "--store", self.store, "--profile", self.profile)
        self.assertEqual(out["plus_only_waiting"], 0)
        self.assertEqual(out["eligible"], 51)

    def test_plus_members_see_plus_listings(self):
        profile = dict(PROFILE, immoscout_plus=True)
        self.profile.write_text(json.dumps(profile), encoding="utf-8")
        out = self.page_cmd([entry("plus", plusOnly=True)])
        self.assertEqual(out["counts"], {"candidate": 1})

    def test_coordinates_survive_opening(self):
        self.page_cmd([entry("1")])
        store = Store(self.store)
        store.upsert({"id": "1", "title": "from the expose", "lat": None})
        self.assertEqual(store.get("1")["lat"], 52.52)
        self.assertEqual(store.get("1")["status"], "candidate")

    def test_stats(self):
        self.page_cmd([entry("1"), entry("2", warmRent="2.000 €"), entry("3", plusOnly=True)])
        stats = self.run_cmd("stats", "--store", self.store)
        self.assertEqual(stats["seen_total"], 3)
        self.assertEqual(stats["new_today"], 3)
        self.assertEqual(stats["candidates_not_opened"], 1)
        self.assertEqual(stats["plus_only_waiting"], 1)
        self.assertEqual(stats["opened_total"], 0)

    def test_triage_parts_and_merge(self):
        raws = [{"kind": "expose", "id": str(i), "title": "Wohnung", "utag": {}, "expose": {}, "contact": {}}
                for i in range(1, 18)]
        raw = Path(self.tmp.name) / "raw.json"
        raw.write_text(json.dumps(raws), encoding="utf-8")
        batch = Path(self.tmp.name) / "batch.json"
        out = self.run_cmd("ingest", "--store", self.store, "--profile", self.profile, "--raw", raw, "--batch-out", batch)
        self.assertEqual(len(out["triage_parts"]), 2)  # 17 listings, 15 per part
        t1, t2 = Path(self.tmp.name) / "t1.json", Path(self.tmp.name) / "t2.json"
        t1.write_text(json.dumps({"results": [{"id": "1", "verdict": "pass", "reasons": []}]}), encoding="utf-8")
        t2.write_text(json.dumps({"results": [{"id": "17", "verdict": "reject", "reasons": ["too far"]}]}), encoding="utf-8")
        res = self.run_cmd("apply-triage", "--store", self.store, "--batch", batch, "--triage", t1, "--triage", t2)
        self.assertEqual(res["counts"], {"pass": 1, "reject": 1, "unsure": 15})

    def test_triage_commute_estimate_is_stored(self):
        verdicts, problems = search_run.validate_triage(["1", "2"], {"results": [
            {"id": "1", "verdict": "pass", "reasons": [], "commute_minutes": 27, "commute_transfers": 1},
            {"id": "2", "verdict": "pass", "reasons": [], "commute_minutes": "far", "commute_transfers": 99}]})
        self.assertEqual(verdicts["1"]["commute_estimate"],
                         {"minutes": 27, "source": "AI estimate", "estimate": True, "transfers": 1})
        self.assertIsNone(verdicts["2"]["commute_estimate"])
        self.assertIsNotNone(search_run.triage_profile(PROFILE)["commute"])

    def test_estimated_minutes(self):
        self.assertEqual(search_run.estimated_minutes(0), 0)
        self.assertEqual(search_run.estimated_minutes(45), 10)


if __name__ == "__main__":
    unittest.main()

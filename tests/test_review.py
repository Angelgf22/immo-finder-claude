"""Tests for scripts/review_run.py."""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import review_run  # noqa: E402
from store import Store  # noqa: E402

PROFILE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))


class Review(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.store_path, self.profile_path = tmp / "listings.json", tmp / "profile.json"
        self.profile_path.write_text(json.dumps(PROFILE), encoding="utf-8")
        future = (datetime.now(timezone.utc) + timedelta(hours=20)).isoformat(timespec="minutes")
        store = Store(self.store_path)
        for lid, final, plus in (("a", 80, None), ("b", 90, future), ("c", 60, None), ("d", 70, None)):
            store.upsert({"id": lid, "warm_rent": 1000, "plus_only_until": plus,
                          "score": {"base_score": final, "final": final}, "review": {"summary": f"flat {lid}"}})
            store.set_status(lid, "ready_for_review")
        store.set_status("d", "applied")
        store.save()

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(review_run.main(list(argv)), 0)
        return json.loads(buf.getvalue())

    def common(self):
        return ["--store", str(self.store_path), "--profile", str(self.profile_path)]

    def test_pending_sorted_by_score_with_plus_flag(self):
        result = self.run_cmd("pending", *self.common())
        self.assertEqual([c["id"] for c in result["cards"]], ["b", "a", "c"])
        self.assertIsNotNone(result["cards"][0]["plus_only_opens"])
        self.assertEqual(result["cards"][1]["summary"], "flat a")

    def test_decisions(self):
        result = self.run_cmd("decide", *self.common(), "--set", "a=like", "--set", "b=Like",
                              "--set", "c=dislike: too dark", "--set", "d=like", "--set", "x=like", "--set", "a=maybe")
        self.assertEqual(result["counts"], {"liked": 1, "waiting_exclusive": 1, "disliked": 1})
        self.assertEqual(len(result["errors"]), 3)  # d applied, x unknown, bad decision
        store = Store(self.store_path)
        self.assertEqual(store.get("a")["status"], "liked")
        self.assertEqual(store.get("b")["status"], "waiting_exclusive")
        self.assertEqual(store.get("c")["feedback"]["reason"], "too dark")
        self.assertEqual(store.get("d")["status"], "applied")

    def test_later_keeps_listing_pending(self):
        self.run_cmd("decide", *self.common(), "--set", "a=later")
        self.assertEqual(Store(self.store_path).get("a")["status"], "ready_for_review")

    def test_user_with_plus_likes_directly(self):
        profile = copy.deepcopy(PROFILE)
        profile["immoscout_plus"] = True
        self.profile_path.write_text(json.dumps(profile), encoding="utf-8")
        self.run_cmd("decide", *self.common(), "--set", "b=like")
        self.assertEqual(Store(self.store_path).get("b")["status"], "liked")

    def test_release_after_window(self):
        self.run_cmd("decide", *self.common(), "--set", "b=like")
        store = Store(self.store_path)
        store.get("b")["plus_only_until"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        store.save()
        result = self.run_cmd("release", *self.common())
        self.assertEqual(result["released"], ["b"])
        self.assertEqual(Store(self.store_path).get("b")["status"], "liked")

    def test_feedback(self):
        self.run_cmd("decide", *self.common(), "--set", "a=dislike:too far", "--set", "c=dislike:too far")
        result = self.run_cmd("feedback", "--store", str(self.store_path))
        self.assertEqual(result["dislike_reasons"], {"too far": 2})

    def test_like_records_consent_to_the_shown_text(self):
        store = Store(self.store_path)
        store.get("a")["review"].update(greeting_de="Sehr geehrte Frau Beispiel,", listing_hook_de="der Balkon gefällt uns.",
                                        listing_hook_en="we like the balcony.")
        store.save()
        card = next(c for c in self.run_cmd("pending", *self.common())["cards"] if c["id"] == "a")
        self.assertEqual(card["listing_hook_de"], "der Balkon gefällt uns.")
        self.assertEqual(card["listing_hook_en"], "we like the balcony.")
        self.run_cmd("decide", *self.common(), "--set", "a=like")
        consent = Store(self.store_path).get("a")["feedback"]["consent"]
        self.assertEqual(consent, {"greeting_de": "Sehr geehrte Frau Beispiel,", "listing_hook_de": "der Balkon gefällt uns."})


if __name__ == "__main__":
    unittest.main()

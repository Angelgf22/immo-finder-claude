"""Tests for scripts/compose_message.py and scripts/apply_run.py (synthetic data only)."""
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

import apply_run  # noqa: E402
from compose_message import check, compose  # noqa: E402
from store import Store  # noqa: E402

PROFILE = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
BODY_DE = " ".join(["wir sind ein ruhiges Paar und suchen langfristig eine Wohnung."] * 7)
TEMPLATE_DE = "{{greeting}}\n\n{{listing_hook}} " + BODY_DE + "\n\nMit freundlichen Grüßen\nMax Mustermann"
TEMPLATE_EN = "{{greeting}}\n\n{{listing_hook}} We are a quiet couple looking for a long-term home. " * 1 + "\n\nKind regards\nMax"
FORM = {"salutation": "MANDATORY", "firstName": "MANDATORY", "lastName": "MANDATORY", "emailAddress": "MANDATORY",
        "street": "MANDATORY", "houseNumber": "MANDATORY", "postcode": "MANDATORY", "city": "MANDATORY",
        "phoneNumber": "OPTIONAL", "message": "OPTIONAL", "numberOfPersons": "OPTIONAL",
        "applicationPackageCompleted": "OPTIONAL"}


class Compose(unittest.TestCase):
    def test_fills_placeholders_and_defaults_greeting(self):
        text = compose(TEMPLATE_DE, None, "die Wohnung mit Balkon gefällt uns sehr.")
        self.assertTrue(text.startswith("Sehr geehrte Damen und Herren,"))
        self.assertNotIn("{{", text)
        self.assertEqual(check(text), [])

    def test_check_blocks_problems(self):
        self.assertIn("unfilled placeholder", check("{{greeting}} " + BODY_DE))
        self.assertTrue(any(p.startswith("too short") for p in check("Hallo")))
        self.assertTrue(any(p.startswith("too long") for p in check(BODY_DE * 4)))
        self.assertIn("contains IBAN", check(BODY_DE + " DE89 3704 0044 0532 0130 00"))
        self.assertIn("contains date of birth", check(BODY_DE + " geboren am 01.01.1990"))


class ApplyRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.store_path, self.profile_path = tmp / "listings.json", tmp / "profile.json"
        self.messages, self.plan = tmp / "messages", tmp / "plan.json"
        self.messages.mkdir()
        (self.messages / "template.de.md").write_text(TEMPLATE_DE, encoding="utf-8")
        (self.messages / "template.en.md").write_text(TEMPLATE_EN, encoding="utf-8")
        profile = dict(PROFILE, run={"max_applications_per_run": 2, "max_applications_per_day": 15})
        self.profile_path.write_text(json.dumps(profile), encoding="utf-8")
        store = Store(self.store_path)
        for lid, final in (("a", 80), ("b", 90), ("c", 70)):
            store.upsert({"id": lid, "url": f"https://example.com/{lid}", "warm_rent": 1000, "form_fields": FORM,
                          "score": {"final": final},
                          "review": {"greeting_de": "Sehr geehrte Frau Beispiel,", "listing_hook_de": "der Balkon gefällt uns."}})
            store.set_status(lid, "liked")
        store.upsert({"id": "x", "form_fields": FORM})
        store.set_status("x", "applied")
        store.save()

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            apply_run.main(list(argv))
        return json.loads(buf.getvalue())

    def queue(self):
        return self.run_cmd("queue", "--store", str(self.store_path), "--profile", str(self.profile_path),
                            "--messages", str(self.messages), "--out", str(self.plan))

    def test_queue_respects_run_cap_and_score_order(self):
        out = self.queue()
        self.assertEqual(out["ready"], ["b", "a"])
        self.assertEqual(out["liked_waiting"], 1)
        plan = json.loads(self.plan.read_text(encoding="utf-8"))["listings"]
        first = plan[0]
        self.assertTrue(first["message_de"].startswith("Sehr geehrte Frau Beispiel,"))
        self.assertEqual(first["form_values"]["salutation"], "Herr")
        self.assertEqual(first["form_values"]["numberOfPersons"], 2)
        self.assertNotIn("applicationPackageCompleted", first["form_values"])
        self.assertNotIn("message", first["form_values"])

    def test_daily_cap_counts_applied_today(self):
        profile = json.loads(self.profile_path.read_text(encoding="utf-8"))
        profile["run"]["max_applications_per_day"] = 1
        self.profile_path.write_text(json.dumps(profile), encoding="utf-8")
        out = self.queue()  # "x" was applied today
        self.assertEqual(out["ready"], [])
        self.assertEqual(out["left_today"], 0)

    def test_caps_never_exceed_hard_limits(self):
        self.assertEqual(apply_run.caps({"run": {"max_applications_per_run": 99, "max_applications_per_day": 99}}),
                         (apply_run.HARD_PER_RUN, apply_run.HARD_PER_DAY))

    def test_missing_mandatory_field_blocks(self):
        values, missing = apply_run.form_values({"applicant": {}}, {"firstName": "MANDATORY", "phoneNumber": "OPTIONAL"})
        self.assertEqual((values, missing), ({}, ["firstName"]))

    def test_missing_templates(self):
        (self.messages / "template.de.md").unlink()
        self.assertIn("error", self.queue())

    def recheck(self, raw):
        raw_path = Path(self.tmp.name) / "raw.json"
        raw_path.write_text(json.dumps(raw), encoding="utf-8")
        return self.run_cmd("recheck", "--store", str(self.store_path), "--profile", str(self.profile_path),
                            "--id", "a", "--raw", str(raw_path))

    def test_recheck_removed_marks_inactive(self):
        out = self.recheck({"id": "a", "removed": True})
        self.assertEqual(out["action"], "skip")
        self.assertEqual(Store(self.store_path).get("a")["status"], "inactive")

    def test_recheck_blocked_asks_user_and_changes_nothing(self):
        out = self.recheck({"id": "a", "blocked": True})
        self.assertEqual(out["action"], "ask_user")
        self.assertEqual(Store(self.store_path).get("a")["status"], "liked")

    def test_recheck_plus_window(self):
        start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        out = self.recheck({"kind": "expose", "id": "a", "loggedIn": True, "utag": {}, "expose": {},
                            "contact": {"plusOnly": True, "plusWindowStart": start, "plusWindowHours": 48,
                                        "formConfig": FORM}})
        self.assertEqual(out["action"], "skip")
        self.assertEqual(Store(self.store_path).get("a")["status"], "waiting_exclusive")

    def test_recheck_ok_keeps_review(self):
        out = self.recheck({"kind": "expose", "id": "a", "loggedIn": True, "utag": {}, "expose": {},
                            "contact": {"formConfig": FORM}})
        self.assertEqual(out["action"], "apply")
        entry = Store(self.store_path).get("a")
        self.assertIn("review", entry)
        self.assertEqual(entry["status"], "liked")

    def test_mark(self):
        args = ("--store", str(self.store_path), "--id", "a")
        self.assertEqual(self.run_cmd("mark", *args, "--result", "applied")["status"], "applied")
        self.assertIn("error", self.run_cmd("mark", *args, "--result", "failed"))  # already applied
        self.assertEqual(self.run_cmd("mark", "--store", str(self.store_path), "--id", "b",
                                      "--result", "failed", "--reason", "form error")["status"], "apply_failed")

    def test_final_check_only_for_selected_and_flags_block(self):
        tmp = Path(self.tmp.name)
        out = self.run_cmd("check-batch", "--store", str(self.store_path), "--profile", str(self.profile_path),
                           "--messages", str(self.messages), "--out", str(tmp / "final.json"))
        self.assertEqual(out["to_check"], 2)  # per-run cap 2: only "b" and "a"
        part = json.loads(Path(out["parts"][0]).read_text(encoding="utf-8"))
        self.assertEqual([l["id"] for l in part["listings"]], ["b", "a"])
        check = tmp / "check.json"
        check.write_text(json.dumps({"results": [
            {"id": "b", "ok": True, "issues": [], "fixes": {"listing_hook_de": "die Lage gefällt uns.", "warm_rent": 1}},
            {"id": "a", "ok": False, "issues": ["hook claims a balcony the ad does not mention"]}]}), encoding="utf-8")
        res = self.run_cmd("apply-check", "--store", str(self.store_path), "--check", str(check))
        self.assertEqual(res["counts"], {"ok": 0, "fixed": 1, "flagged": 1})
        store = Store(self.store_path)
        self.assertEqual(store.get("b")["review"]["listing_hook_de"], "die Lage gefällt uns.")
        self.assertNotIn("warm_rent", store.get("b")["review"])  # only review fields can be fixed
        self.assertEqual(store.get("a")["status"], "liked")
        queue = self.queue()
        self.assertEqual(queue["ready"], ["b"])
        self.assertTrue(queue["blocked"][0]["problems"][0].startswith("final check:"))
        again = self.run_cmd("check-batch", "--store", str(self.store_path), "--profile", str(self.profile_path),
                             "--messages", str(self.messages), "--out", str(tmp / "final.json"))
        self.assertEqual(again["to_check"], 0)  # checked listings are not checked twice

    def test_like_is_consent_until_the_text_changes(self):
        import review_run
        store = Store(self.store_path)
        for lid in ("a", "b"):
            store.set_status(lid, "ready_for_review", force=True)
        store.save()
        with redirect_stdout(io.StringIO()):
            review_run.main(["decide", "--store", str(self.store_path), "--profile", str(self.profile_path),
                             "--set", "a=like", "--set", "b=like"])
        self.assertEqual(self.queue()["needs_new_ok"], [])
        tmp = Path(self.tmp.name)
        check = tmp / "check.json"
        check.write_text(json.dumps({"results": [
            {"id": "b", "ok": True, "fixes": {"listing_hook_de": "die Lage gefällt uns."}}]}), encoding="utf-8")
        self.run_cmd("apply-check", "--store", str(self.store_path), "--check", str(check))
        out = self.queue()
        self.assertEqual(out["ready"], ["b", "a"])
        self.assertEqual(out["needs_new_ok"], ["b"])  # corrected after the like: ask again

    def test_default_caps(self):
        self.assertEqual(apply_run.caps({}), (30, 30))


if __name__ == "__main__":
    unittest.main()

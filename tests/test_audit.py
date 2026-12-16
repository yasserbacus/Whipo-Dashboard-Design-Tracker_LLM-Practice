"""End-to-end tests on a synthetic Figma file. Run:  python -m unittest discover -s tests -v"""
from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import fixtures  # noqa: E402
from whipo_audit import config as config_mod  # noqa: E402
from whipo_audit import pipeline  # noqa: E402
from whipo_audit.pairing import frame_similarity, section_topic  # noqa: E402
from whipo_audit.util import classify_copy_diff, dates_in, name_similarity  # noqa: E402


class UnitBits(unittest.TestCase):
    def test_section_topic(self):
        self.assertEqual(section_topic("Provider Center | Help Center (v0.4 content)")[0], "Help Center")
        base, _, updated = section_topic("App | Updates · My bookings (Requests, Confirmed)")
        self.assertEqual(base, "My bookings")
        self.assertTrue(updated)

    def test_name_similarity(self):
        self.assertGreater(name_similarity("Servbice Profile and Portfolio", "Service profile & Portfolio"), 0.8)
        self.assertGreater(name_similarity("Payouts", "Payouts"), 0.99)
        self.assertLess(name_similarity("Analytics", "Cart"), 0.4)

    def test_frame_pairing_keys(self):
        a = "Payouts – Request payout (e-wallet, filled)"
        self.assertGreater(frame_similarity(a, "App – Payouts – Request payout (e-wallet, filled)"),
                           frame_similarity(a, "App – Payouts – Request payout (bank account, filled)"))
        w = "Seeker Web – Cart (Instant selected)"
        self.assertGreater(frame_similarity(w, "App – Cart – Selected (Instant)"),
                           frame_similarity(w, "App – Cart – Selected (By approval)"))

    def test_copy_kinds(self):
        self.assertEqual(classify_copy_diff("Request payout", "Request Payout"), "case")
        self.assertEqual(classify_copy_diff("Total earnings", "Total earning"), "plural")
        self.assertEqual(classify_copy_diff("Total earnings", "Total earnigns"), "typo")
        self.assertEqual(classify_copy_diff("Enter an amount", "Enter amount"), "wording")

    def test_dates(self):
        import datetime as dt
        self.assertEqual(dates_in("Payouts (Nov 25)", dt.date(2026, 12, 8)), ["2026-11-25"])


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="whipo-test-"))
        self.cfg = config_mod.load(ROOT / "config.example.toml")
        with open(ROOT / "rules" / "design_rules.example.toml", "rb") as f:
            self.cfg["_rules"] = tomllib.load(f)
        self.cfg["storage"] = {"data_dir": str(self.tmp), "keep_snapshots": 5, "keep_reports": 5}
        self.cfg["llm"] = {"enabled": False}
        self._orig = pipeline.FigmaClient
        pipeline.FigmaClient = fixtures.FakeClient
        fixtures.FakeClient.version = "v1"
        import os
        os.environ.setdefault("FIGMA_TOKEN", "test-token")

    def tearDown(self):
        pipeline.FigmaClient = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _find(self, rep, category, contains=""):
        return [f for f in rep["findings"] if f["category"] == category and contains.lower() in
                (f["title"] + " " + f["detail"]).lower()]

    def test_full_run(self):
        rep = pipeline.run(self.cfg, log=lambda *_: None)
        self.assertEqual(rep["run"]["mode"], "live", rep["run"]["warnings"])
        groups = {g["title"]: g for g in rep["pairs"]}
        self.assertIn("Payouts", groups)
        pay = groups["Payouts"]
        self.assertEqual(len(pay["frame_pairs"]), 2)
        self.assertEqual(pay["latest"], "web")                 # web dated Dec 7, app Nov 25
        self.assertTrue(any("No earnings" in u["name"] for u in pay["unmatched_web"]))
        self.assertTrue(self._find(rep, "missing-section", "Analytics"))
        self.assertTrue(any(f.get("draft_hint") for f in self._find(rep, "missing-section", "Analytics")))
        self.assertTrue(self._find(rep, "missing-section", "Favorites"))
        copy = self._find(rep, "copy")
        kinds = {i["kind"] for f in copy for i in f["items"]}
        self.assertTrue({"case", "typo", "wording"} <= kinds, kinds)
        self.assertTrue(any(i["text"] == "Withdraw anytime" for f in self._find(rep, "content") for i in f["items"]))
        comp = self._find(rep, "component")
        ckinds = {i["kind"] for f in comp for i in f["items"]}
        self.assertIn("variant", ckinds)                       # Paid: Status=Paid vs Status=Pending
        self.assertIn("detached", ckinds)                      # Confirmed: chip on web, plain text on app
        self.assertTrue(self._find(rep, "style"))
        rules = {f["rule"] for f in rep["findings"] if f["category"] == "rule"}
        self.assertIn("seeker-my-purchases", rules)            # "My bookings" on seeker app
        self.assertIn("provider-expires-not-pay-by", rules)    # "Pay by" on provider side
        self.assertIn("brand-casing", rules)                   # WHIPO vs Whipo
        self.assertIn("sentence-case", rules)                  # "Request Payout"
        self.assertTrue(self._find(rep, "deprecated"))
        self.assertTrue(self._find(rep, "accessibility", "tap target"))
        self.assertTrue(self._find(rep, "accessibility", "contrast"))
        self.assertTrue(self._find(rep, "hygiene", "unnamed"))
        threads = {t["id"]: t for t in rep["comments"]}
        self.assertEqual(threads["c1"]["status"], "team-says-done")
        self.assertEqual(threads["c3"]["status"], "waiting-on-team")
        self.assertEqual(threads["c1"]["location"]["frame"], "App – Payouts – Booking transactions")
        self.assertEqual(threads["c4"]["status"], "resolved")
        self.assertIn("Someone New", rep["unknown_authors"])
        self.assertEqual(rep["summary"]["client_comments_unresolved"], 2)

    def test_section_batches_give_the_same_result(self):
        self.cfg["figma"]["fetch_strategy"] = "page"
        whole = pipeline.run(self.cfg, log=lambda *_: None)
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.cfg["figma"]["fetch_strategy"] = "section"
        self.cfg["figma"]["max_nodes_per_request"] = 20      # forces several requests per page
        parts = pipeline.run(self.cfg, log=lambda *_: None)
        self.assertGreater(parts["run"]["api_calls"], whole["run"]["api_calls"])
        self.assertEqual([(p["key"], p["sections"], p["frames"]) for p in whole["pages"]],
                         [(p["key"], p["sections"], p["frames"]) for p in parts["pages"]])
        self.assertEqual(sorted(f["id"] for f in whole["findings"]), sorted(f["id"] for f in parts["findings"]))

    def test_every_finding_and_open_thread_has_a_fix_prompt(self):
        from whipo_audit import prompts
        rep = pipeline.run(self.cfg, log=lambda *_: None)
        ids = [f["id"] for f in rep["findings"]] + [t["id"] for t in rep["comments"] if t["status"] != "resolved"]
        self.assertTrue(ids)
        for i in ids:
            text = prompts.build(self.cfg, rep, i)
            self.assertIn(self.cfg.file_key, text, i)
            self.assertIn("wait for my OK", text, i)
        copy = next(f for f in rep["findings"] if f["category"] == "copy")
        self.assertIn("Web says", prompts.build(self.cfg, rep, copy["id"]))
        self.assertIsNone(prompts.build(self.cfg, rep, "no-such-id"))

    def test_report_archive_is_compressed(self):
        pipeline.run(self.cfg, log=lambda *_: None)
        reports = sorted(p.name for p in (self.tmp / "reports").iterdir())
        self.assertIn("latest.json", reports)
        self.assertTrue(any(n.endswith(".json.gz") for n in reports), reports)
        self.assertFalse([n for n in reports if n.endswith(".json") and n not in ("latest.json", "index.json")])

    def test_second_run_detects_designer_change_and_tags_dev(self):
        pipeline.run(self.cfg, log=lambda *_: None)
        rep_same = pipeline.run(self.cfg, log=lambda *_: None)
        self.assertFalse(rep_same["run"]["fetched"])           # unchanged version -> snapshot reused
        fixtures.FakeClient.version = "v2"
        rep = pipeline.run(self.cfg, log=lambda *_: None)
        self.assertTrue(rep["run"]["fetched"])
        ch = [c for c in rep["changes"] if c["frame"]["id"] == "11:1"]
        self.assertEqual(len(ch), 1)
        self.assertEqual(ch[0]["kind"], "modified")
        self.assertIn("New: instant payouts", ch[0]["detail"]["text_added"])
        self.assertIn("@dev-app", [t["tag"] for t in ch[0]["tags"]])
        self.assertIn("Design Team", ch[0]["by"])
        self.assertEqual(rep["summary"]["changes_pending_ack"], 1)
        # history now knows the app frame changed after the web one
        pay = next(g for g in rep["pairs"] if g["title"] == "Payouts")
        fp = next(p for p in pay["frame_pairs"] if p["app"]["id"] == "11:1")
        self.assertEqual(fp["latest"], "app")

    def test_missing_rules_file_is_reported_not_silent(self):
        self.cfg["_rules"] = {}
        rep = pipeline.run(self.cfg, log=lambda *_: None)
        self.assertTrue(any("No design rules loaded" in w for w in rep["run"]["warnings"]), rep["run"]["warnings"])
        self.assertFalse([f for f in rep["findings"] if f["category"] == "rule"])
        self.assertTrue(rep["findings"])                        # the other checks still run

    def test_offline_rerun_uses_snapshot(self):
        pipeline.run(self.cfg, log=lambda *_: None)
        rep = pipeline.run(self.cfg, offline=True, log=lambda *_: None)
        self.assertEqual(rep["run"]["mode"], "offline")
        self.assertTrue(rep["findings"])


if __name__ == "__main__":
    unittest.main()

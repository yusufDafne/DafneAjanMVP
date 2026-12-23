import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.regressions import (
    RegressionRunStore,
    candidate_id,
    compare_runs,
    decide_candidate,
    evaluate_case,
    pending_candidates,
)
from nora.modules.conversations.turn_signals import append_regression_candidates


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_expect_forbid_and_max_seconds(self):
        case = {"question": "en son ödeme?", "expect": ["MUSTAQBEL", "18 Aralık|18.12.2026"], "forbid": ["2025"],
                "maxSeconds": 30}
        good = evaluate_case(case, status_code=200, answer="MUSTAQBEL, 18.12.2026", signals=["tool_error:x"],
                             seconds=10)
        stale = evaluate_case(case, status_code=200, answer="MUSTAQBEL, 18 Aralık 2025", signals=[], seconds=10)
        slow = evaluate_case(case, status_code=200, answer="MUSTAQBEL 18 Aralık", signals=[], seconds=31)
        gap = evaluate_case(case, status_code=200, answer="MUSTAQBEL 18 Aralık", signals=["capability_gap"],
                            seconds=1)

        self.assertTrue(good["ok"])  # kurtarılmış araç hatası başarısızlık değil
        self.assertEqual(stale["forbidden"], ["2025"])
        self.assertFalse(stale["ok"])
        self.assertTrue(slow["slow"])
        self.assertFalse(gap["ok"])

    def test_compare_reports_newly_broken_fixed_and_slower(self):
        baseline = [{"question": "a", "ok": True, "seconds": 10}, {"question": "b", "ok": False, "seconds": 10},
                    {"question": "c", "ok": True, "seconds": 10}]
        current = [{"question": "a", "ok": False, "seconds": 10}, {"question": "b", "ok": True, "seconds": 10},
                   {"question": "c", "ok": True, "seconds": 16}, {"question": "new", "ok": False, "seconds": 1}]

        diff = compare_runs(baseline, current)

        self.assertEqual(diff, {"newlyBroken": ["a"], "newlyFixed": ["b"], "slower": ["c"]})

    def test_runs_are_stored_and_listed(self):
        store = RegressionRunStore(self.root / "nora.sqlite3")
        run_id = store.save([{"question": "a", "ok": True, "seconds": 1}], git_sha="abc", gas_version="v")

        self.assertEqual(store.get(run_id)["results"][0]["question"], "a")
        self.assertEqual(store.recent()[0], {"runId": run_id, "startedAt": store.recent()[0]["startedAt"],
                                             "gitSha": "abc", "gasVersion": "v", "clean": 1, "total": 1})

    def test_candidate_decisions_write_case_and_are_not_shown_again(self):
        append_regression_candidates({"unmetNeeds": [{"needLabel": "erişim listesi", "signals": ["capability_gap"]},
                                                     {"needLabel": "reklam", "signals": ["step_limit"]}]}, self.root)
        candidates = pending_candidates(self.root)
        self.assertEqual([c["question"] for c in candidates], ["erişim listesi", "reklam"])

        self.assertTrue(decide_candidate(self.root, candidate_id("erişim listesi"), "add", expect=["ISPARTA"],
                                         forbid=["2025"]))
        self.assertTrue(decide_candidate(self.root, candidate_id("reklam"), "ignore"))
        self.assertFalse(decide_candidate(self.root, candidate_id("reklam"), "ignore"))

        self.assertEqual(pending_candidates(self.root), [])
        case = json.loads((self.root / "chat_regressions.jsonl").read_text(encoding="utf-8"))
        self.assertEqual((case["question"], case["expect"], case["forbid"]), ("erişim listesi", ["ISPARTA"], ["2025"]))
        # işaretli aday aynı etiket tekrar gelse de yeniden eklenmez
        self.assertEqual(append_regression_candidates(
            {"unmetNeeds": [{"needLabel": "erişim listesi", "signals": []}]}, self.root), 0)


if __name__ == "__main__":
    unittest.main()

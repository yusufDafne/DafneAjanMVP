import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.turn_signals import (
    TurnSignalStore,
    append_regression_candidates,
    chat_health,
    session_signals,
    extract_signals,
    need_label,
    write_chat_gap_review,
)
from nora.modules.planning.autonomous_jobs import NightlyImprovementWorker, build_idea_discovery_context

# 2026-12-23 canlı vaka: "erişemediğin e tablo var mı" → boş arama + dürtme + alakasız cevap.
GAP_TRACE = [
    {"step": "tool_call", "tool": "find_registered_sources"},
    {"step": "tool_result", "tool": "find_registered_sources", "error": False, "empty": True},
    {"step": "tool_call", "tool": "report_table_query"},
    {"step": "tool_result", "tool": "report_table_query", "error": True, "empty": False},
    {"step": "no_data_read_retry"},
    {"step": "control_echo"},
]


class TurnSignalTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = TurnSignalStore(Path(self.temporary.name) / "nora.sqlite3")

    def test_signals_come_from_the_trace_and_answer_only(self):
        extracted = extract_signals(GAP_TRACE, "Erişilemeyen dosyaları listeleyemiyorum.")

        self.assertEqual(extracted["signals"], [
            "capability_gap", "control_echo", "empty_source_search", "nudge_data_read",
            "tool_error:report_table_query",
        ])
        self.assertEqual(extract_signals([], "Son hakediş 30.11.2026.")["signals"], [])
        access_turn = [{"step": "tool_call", "tool": "source_access_status"}]
        self.assertEqual(extract_signals(access_turn, "ISPARTA dosyalarına erişimim yok.")["signals"], [])

    def test_need_label_is_masked_and_bounded(self):
        label = need_label("12345678950 numaralı kişinin " + "çok uzun soru " * 20)
        self.assertNotIn("12345678950", label)
        self.assertLessEqual(len(label), 80)

    def test_health_flags_control_echo_as_critical_and_old_rows_expire(self):
        now = time.time()
        self.store.record("s1", admin=True, message="erişemediğin e tablo var mı", trace=GAP_TRACE,
                          answer="Anladım.", now=now)
        self.store.record("s2", admin=False, message="son hakediş", trace=[], answer="30.11.2026", now=now)
        self.store.record("old", admin=False, message="eski", trace=GAP_TRACE, answer="", now=now - 40 * 86400)
        self.store.record("s3", admin=False, message="tetikle", trace=[], answer="", now=now)  # eskiyi siler

        health = chat_health(self.store, now=now)

        self.assertEqual(health["turns"], 3)
        self.assertTrue(health["critical"])
        self.assertEqual(health["counts"]["control_echo"], 1)
        self.assertEqual(health["counts"]["tool_error"], 1)
        self.assertEqual([n["needLabel"] for n in health["unmetNeeds"]], ["erişemediğin e tablo var mı"])
        path = write_chat_gap_review(health, Path(self.temporary.name) / "plans", "2026-12-23")
        self.assertIn("erişemediğin e tablo var mı", path.read_text(encoding="utf-8"))
        self.assertIsNone(write_chat_gap_review({"unmetNeeds": []}, Path(self.temporary.name), "x"))
        eval_dir = Path(self.temporary.name) / "eval"
        self.assertEqual(append_regression_candidates(health, eval_dir), 1)
        self.assertEqual(append_regression_candidates(health, eval_dir), 0)  # tekrar eklenmez
        self.assertIn("control_echo", session_signals(self.store, "s1")[0])

    def test_chat_signals_become_idea_signals_and_notification_table(self):
        self.store.record("s1", admin=True, message="erişim listesi", trace=GAP_TRACE, answer="yapamıyorum")
        health = chat_health(self.store)

        context = build_idea_discovery_context([], [], {}, chat_signals=health)
        details = NightlyImprovementWorker._notification_details("2026-12-23", "COMPLETED", "ok", [], None, health)

        self.assertIn("chat:capability_gap", context["availableDiscoverySignals"])
        self.assertIn("chat:empty_source_search", context["availableDiscoverySignals"])
        self.assertNotIn("chat:idea_recorded", context["availableDiscoverySignals"])
        self.assertEqual(context["chatUnmetNeeds"][0]["needLabel"], "erişim listesi")
        self.assertIn("Sohbet sağlığı (son 24 saat) — KRİTİK", details)
        self.assertIn("| control_echo | 1 |", details)
        self.assertNotIn("Sohbet sağlığı", NightlyImprovementWorker._notification_details(
            "2026-12-23", "COMPLETED", "ok", [], None, None))

    def test_usage_is_recorded_and_recent_turns_carry_no_answer(self):
        started = time.monotonic() - 1.5
        turn = self.store.record("s1", admin=False, message="toplam ne?", trace=GAP_TRACE, answer="gizli cevap",
                                 usage={"model": "m1", "modelCalls": 3, "inputTokens": 900, "outputTokens": 40,
                                        "cachedTokens": 800, "startedAt": started})

        row = self.store.recent_turns(5)[0]
        self.assertEqual(row["id"], turn["id"])
        self.assertEqual((row["model"], row["modelCalls"], row["inputTokens"], row["cachedTokens"]),
                         ("m1", 3, 900, 800))
        self.assertGreaterEqual(row["durationMs"], 1500)
        self.assertNotIn("gizli cevap", str(row))
        health = chat_health(self.store)
        self.assertEqual(health["totalTokens"], 940)
        self.assertIsNotNone(health["medianDurationMs"])

    def test_old_table_schema_is_migrated(self):
        import sqlite3
        from contextlib import closing
        path = Path(self.temporary.name) / "old.sqlite3"
        with closing(sqlite3.connect(path)) as connection:
            connection.execute(
                "CREATE TABLE chat_turn_signals (id INTEGER PRIMARY KEY AUTOINCREMENT, session_hash TEXT NOT NULL, "
                "created_at REAL NOT NULL, admin INTEGER NOT NULL, tools_json TEXT NOT NULL, "
                "tool_errors_json TEXT NOT NULL, signals_json TEXT NOT NULL, need_label TEXT NOT NULL)")
        store = TurnSignalStore(path)
        store.record("s", admin=True, message="x", trace=[], answer="", usage={"model": "m"})
        self.assertEqual(store.recent_turns(1)[0]["model"], "m")

    def test_feedback_requires_same_session_and_feeds_the_nightly_loop(self):
        turn = self.store.record("s1", admin=False, message="en son ödeme kime?", trace=[], answer="x")
        note = "Doğrusu MUSTAQBEL, ara 0532 123 45 67 " + "a" * 400

        self.assertFalse(self.store.record_feedback(turn["id"], "başka-oturum", "down", note))
        self.assertTrue(self.store.record_feedback(turn["id"], "s1", "down", note))

        row = self.store.recent_turns(1)[0]
        self.assertEqual((row["feedback"], row["signals"]), ("down", ["user_negative"]))
        health = chat_health(self.store)
        self.assertEqual(health["counts"]["user_negative"], 1)
        need = health["unmetNeeds"][0]
        self.assertLessEqual(len(need["note"]), 300)
        self.assertNotIn("0532", need["note"])
        with tempfile.TemporaryDirectory() as eval_dir:
            append_regression_candidates(health, Path(eval_dir))
            candidate = (Path(eval_dir) / "chat_regression_candidates.jsonl").read_text(encoding="utf-8")
        self.assertIn("Doğrusu MUSTAQBEL", candidate)
        # sonraki geri bildirim günceller; 👍 sinyali kaldırır
        self.assertTrue(self.store.record_feedback(turn["id"], "s1", "up"))
        self.assertEqual(self.store.recent_turns(1)[0]["signals"], [])


class LoggingSetupTests(unittest.TestCase):
    def test_configure_logging_is_idempotent_and_writes_file(self):
        import logging
        from nora.platform.logging_setup import configure_logging
        with tempfile.TemporaryDirectory() as temporary:
            root = logging.getLogger()
            before = list(root.handlers)
            try:
                path = configure_logging("test", Path(temporary))
                configure_logging("test", Path(temporary))
                handlers = [h for h in root.handlers if getattr(h, "baseFilename", None) == str(path)]
                self.assertEqual(len(handlers), 1)
                logging.getLogger("nora.test").info("satır")
                handlers[0].flush()
                self.assertIn("satır", path.read_text(encoding="utf-8"))
            finally:
                for handler in list(root.handlers):
                    if handler not in before:
                        root.removeHandler(handler)
                        handler.close()


if __name__ == "__main__":
    unittest.main()

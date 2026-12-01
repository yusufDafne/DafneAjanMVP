import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.planning.autonomous_jobs import NightlyImprovementWorker
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.planning.development_backlog import DevelopmentIdeaStore


class DevelopmentBacklogTests(unittest.TestCase):
    def test_explicit_idea_saves_once_and_bounds_user_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "ideas.sqlite3")
            initial_count = store.open_count()

            first = store.add_idea("Markdown", "Render bold text safely")
            duplicate = store.add_idea("Markdown", "Render bold text safely")

            self.assertEqual(first["id"], duplicate["id"])
            self.assertEqual(store.open_count(), initial_count + 1)
            with self.assertRaisesRegex(ValueError, "200 karakter"):
                store.add_idea("x" * 201, "Long title")

    def test_completed_review_marks_selected_ideas_reviewed(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "ideas.sqlite3")
            selected = store.open_ideas(1)[0]

            store.record_review(
                "2026-11-27",
                "COMPLETED",
                "Öncelik: başlık indeksinin kaynak değişiminde yenilenmesini test et.",
                "gemini-3.5-flash-lite",
                [selected["id"]],
            )

            self.assertEqual(store.open_count(), 6)
            self.assertEqual(store.review_for_date("2026-11-27")["status"], "COMPLETED")
            self.assertEqual(
                store.review_history()[0]["ideas"][0]["id"],
                selected["id"],
            )
            with closing(sqlite3.connect(store.db_path)) as connection:
                status = connection.execute(
                    "SELECT status FROM development_ideas WHERE id = ?",
                    (selected["id"],),
                ).fetchone()[0]
            self.assertEqual(status, "REVIEWED")


class NightlyImprovementWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_nightly_review_uses_quota_router_for_complex_work(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        generate = Mock(
            return_value=(
                SimpleNamespace(text=(
                    '{"status":"COMPLETED","report":"Öncelik: başlık değişimini test et.",'
                    '"agenticPlan":null}'
                )),
                "gemini-4-hydrogen",
            )
        )
        agent.model_router.generate_content = generate
        ideas = [{"title": "Header index", "description": "Review schema cache."}]

        with patch("google.genai.Client", return_value=Mock()):
            result = await agent.review_development_ideas(ideas)

        self.assertEqual(result["model"], "gemini-4-hydrogen")
        self.assertEqual(generate.call_args.kwargs["complexity"], "complex")
        self.assertEqual(generate.call_args.kwargs["estimated_tokens"] > 0, True)
        instruction = generate.call_args.kwargs["config"].system_instruction
        self.assertIn("## Kısa özet", instruction)
        self.assertIn("## Önerilen sonraki adım", instruction)

    async def test_empty_backlog_skips_without_calling_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "ideas.sqlite3")
            with closing(sqlite3.connect(store.db_path)) as connection:
                with connection:
                    connection.execute("UPDATE development_ideas SET status = 'DONE'")
            reviewer = AsyncMock()
            worker = NightlyImprovementWorker(store, reviewer)

            result = await worker.run_once("2026-11-27")

            self.assertEqual(result["status"], "skipped")
            self.assertTrue(Path(result["reviewReport"]).is_file())
            reviewer.assert_not_awaited()
            self.assertEqual(store.review_for_date("2026-11-27")["status"], "SKIPPED")

    async def test_actionable_backlog_uses_reviewer_and_persists_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "ideas.sqlite3")
            reviewer = AsyncMock(
                return_value={
                    "report": "Öncelik: başlık indeksini testlerle doğrula.",
                    "model": "gemini-3.5-flash-lite",
                }
            )
            worker = NightlyImprovementWorker(store, reviewer)

            result = await worker.run_once("2026-11-27")

            self.assertEqual(result["status"], "completed")
            reviewer.assert_awaited_once()
            self.assertEqual(store.review_for_date("2026-11-27")["idea_count"], 5)

    async def test_substantial_review_writes_bounded_plan_and_notifies_upper_mind(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = DevelopmentIdeaStore(root / "ideas.sqlite3")
            reviewer = AsyncMock(return_value={
                "status": "COMPLETED",
                "report": "Önemli çalışma daha sonra operatörle yapılmalı.",
                "model": "gemini-4-hydrogen",
                "agenticPlan": {
                    "title": "Güvenli indeks yenileme",
                    "rationale": "Başlık değişiminde eski indeksin kullanılması risklidir.",
                    "boundedScope": "Yalnızca izinli tabloların başlık önbelleğini kapsa.",
                    "acceptanceCriteria": [
                        "Başlık değişimi indeksi geçersiz kılar.",
                        "İzin dışı tabloya erişim oluşmaz.",
                    ],
                },
            })
            notify = AsyncMock(return_value={"sent": True})
            worker = NightlyImprovementWorker(
                store,
                reviewer,
                notify,
                plans_dir=root / "plans",
                review_dir=root / "reviews",
            )

            result = await worker.run_once("2026-11-27")

            self.assertEqual(result["status"], "completed")
            self.assertTrue(Path(result["agenticPlan"]).is_file())
            self.assertIn(
                "Kabul ölçütleri",
                Path(result["agenticPlan"]).read_text(encoding="utf-8"),
            )
            self.assertTrue(Path(result["reviewReport"]).is_file())
            review_text = Path(result["reviewReport"]).read_text(encoding="utf-8")
            self.assertIn(Path(result["agenticPlan"]).name, review_text)
            self.assertIn("commit/push veya", review_text)
            self.assertEqual(
                notify.await_args.args,
                ("nightly_review_complete", "Ajan"),
            )
            self.assertIn("Önemli çalışma", notify.await_args.kwargs["details"])

    async def test_failed_review_writes_packet_and_notifies_upper_mind(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = DevelopmentIdeaStore(root / "ideas.sqlite3")
            reviewer = AsyncMock(side_effect=RuntimeError("provider detail"))
            notify = AsyncMock(return_value={"sent": True})
            worker = NightlyImprovementWorker(
                store,
                reviewer,
                notify,
                review_dir=root / "reviews",
            )

            result = await worker.run_once("2026-11-28")

            report = Path(result["reviewReport"]).read_text(encoding="utf-8")
            self.assertEqual(result["status"], "failed")
            self.assertIn("RuntimeError", report)
            self.assertNotIn("provider detail", report)
            self.assertEqual(
                notify.await_args.args,
                ("nightly_review_failed", "Ajan"),
            )
            self.assertIn("FAILED", notify.await_args.kwargs["details"])


if __name__ == "__main__":
    unittest.main()

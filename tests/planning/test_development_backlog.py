import json
import sys
import tempfile
import unittest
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
            store = DevelopmentIdeaStore(Path(temporary) / "agentic_reviews")
            initial_count = store.open_count()

            first = store.add_idea(
                "Markdown",
                "Render bold text safely",
                created_on="2026-12-03",
                model_name="gemini-3.1-flash-lite",
            )
            duplicate = store.add_idea(
                "Markdown",
                "Render bold text safely",
                created_on="2026-12-03",
            )

            self.assertEqual(first["id"], duplicate["id"])
            self.assertEqual(store.open_count(), initial_count + 1)
            self.assertEqual(first["filename"], "2026-12-03-00-review.md")
            self.assertTrue(
                (Path(temporary) / "agentic_reviews" / first["filename"]).is_file()
            )
            saved_markdown = (
                Path(temporary) / "agentic_reviews" / first["filename"]
            ).read_text(encoding="utf-8")
            self.assertEqual(
                first["generation_model"],
                "gemini-3.1-flash-lite",
            )
            self.assertIn(
                "**Üreten model:** `gemini-3.1-flash-lite`",
                saved_markdown,
            )
            with self.assertRaisesRegex(ValueError, "200 karakter"):
                store.add_idea("x" * 201, "Long title")

    def test_file_names_increment_daily_and_reset_for_a_new_day(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "reviews")

            first = store.add_idea(
                "First",
                "First idea",
                created_on="2026-12-03",
            )
            second = store.add_idea(
                "Second",
                "Second idea",
                created_on="2026-12-03",
            )
            third = store.add_idea(
                "Third",
                "Third idea",
                created_on="2026-12-03",
            )
            (store.review_dir / second["filename"]).unlink()
            after_gap = store.add_idea(
                "Fourth",
                "Fourth idea",
                created_on="2026-12-03",
            )
            next_day = store.add_idea(
                "Fifth",
                "Fifth idea",
                created_on="2026-12-04",
            )

        self.assertEqual(first["id"], "2026-12-03-00-review")
        self.assertEqual(second["id"], "2026-12-03-01-review")
        self.assertEqual(third["id"], "2026-12-03-02-review")
        self.assertEqual(after_gap["id"], "2026-12-03-03-review")
        self.assertEqual(next_day["id"], "2026-12-04-00-review")

    def test_completed_review_marks_selected_ideas_reviewed(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "reviews")
            store.add_idea("Markdown", "Render bold text safely")
            selected = store.open_ideas(1)[0]

            store.record_review(
                "2026-11-27",
                "COMPLETED",
                "Öncelik: başlık indeksinin kaynak değişiminde yenilenmesini test et.",
                "claude-sonnet-5-5",
                [selected["id"]],
            )

            self.assertEqual(store.open_count(), 0)
            self.assertEqual(store.review_for_date("2026-11-27")["status"], "COMPLETED")
            self.assertEqual(
                store.review_history()[0]["ideas"][0]["id"],
                selected["id"],
            )
            reloaded = DevelopmentIdeaStore(store.review_dir).all_ideas()[0]
            self.assertEqual(reloaded["status"], "REVIEWED")
            self.assertEqual(
                {path.suffix for path in store.review_dir.iterdir()},
                {".md"},
            )


class NightlyImprovementWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_generates_one_validated_idea(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_ai_available = Mock()
        discovery_context = {
            "availableDiscoverySignals": ["sheet:schema_change:warning"],
            "signals": [{"id": "sheet:schema_change:warning", "count": 2}],
        }
        response = SimpleNamespace(
            text=(
                '{"title":"Yerel önbellek","description":"Onaylı veriyi önbelleğe al.",'
                '"rationale":"Şema değişiklikleri tekrar ediyor.",'
                '"discoverySignals":["sheet:schema_change:warning"],'
                '"expectedBenefit":"Daha az yinelenen işlem.",'
                '"boundedScope":"Yalnızca metadata önbelleği.",'
                '"acceptanceCriteria":["Şema değişince önbellek yenilenir."]}'
            )
        )
        agent.model_router.generate_content = Mock(
            return_value=(response, "gemini-3.1-flash-lite")
        )

        idea = await agent.generate_development_idea(
            ["Existing idea"],
            discovery_context,
        )

        self.assertEqual(idea["title"], "Yerel önbellek")
        self.assertEqual(idea["model"], "gemini-3.1-flash-lite")
        self.assertEqual(
            idea["discoverySignals"],
            ["sheet:schema_change:warning"],
        )
        request = agent.model_router.generate_content.call_args.kwargs
        self.assertEqual(request["complexity"], "complex")
        input_json = json.loads(request["contents"][0].parts[0].text)
        self.assertIn("Existing idea", input_json["existingIdeaTitles"])
        self.assertEqual(input_json["discoveryContext"], discovery_context)
        self.assertIn("expectedBenefit", request["config"].system_instruction)
        self.assertEqual(
            request["config"].response_mime_type,
            "application/json",
        )

    async def test_idea_generator_rejects_unavailable_discovery_signals(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_ai_available = Mock()
        invalid = (
            '{"title":"Fikir","description":"Açıklama","rationale":"Gerekçe",'
            '"discoverySignals":["sheet:secret:signal"],'
            '"expectedBenefit":"Fayda","boundedScope":"Kapsam",'
            '"acceptanceCriteria":["Test"]}'
        )
        valid = (
            '{"title":"Fikir","description":"Açıklama","rationale":"Gerekçe",'
            '"discoverySignals":[],"expectedBenefit":"Fayda",'
            '"boundedScope":"Kapsam","acceptanceCriteria":["Test"]}'
        )
        generate = Mock(side_effect=[
            (SimpleNamespace(text=invalid), "gemini-3.1-flash-lite"),
            (SimpleNamespace(text=valid), "gemini-3.1-flash-lite"),
        ])
        agent.model_router.generate_content = generate

        result = await agent.generate_development_idea([], {
            "availableDiscoverySignals": [],
        })

        self.assertEqual(result["discoverySignals"], [])
        self.assertEqual(generate.call_count, 2)

    async def test_nightly_review_uses_sonnet_router_for_complex_work(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_ai_available = Mock()
        generate = Mock(
            return_value=(
                SimpleNamespace(text=(
                    '{"status":"COMPLETED","report":"Öncelik: başlık değişimini test et.",'
                    '"agenticPlan":null}'
                )),
                "claude-sonnet-5-5",
            )
        )
        agent.model_router.generate_content = generate
        ideas = [{"title": "Header index", "description": "Review schema cache."}]

        result = await agent.review_development_ideas(ideas)

        self.assertEqual(result["model"], "claude-sonnet-5-5")
        self.assertEqual(generate.call_args.kwargs["complexity"], "complex")
        self.assertEqual(generate.call_args.kwargs["estimated_tokens"] > 0, True)
        instruction = generate.call_args.kwargs["config"].system_instruction
        self.assertIn("## Kısa özet", instruction)
        self.assertIn("## Önerilen sonraki adım", instruction)
        self.assertIn("KESİNLİKLE", instruction)
        self.assertIn("exactly these keys", instruction)

    async def test_invalid_json_is_sent_for_one_correction_request(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_ai_available = Mock()
        invalid_output = '{"status":'
        valid_output = (
            '{"status":"SKIPPED","report":"İşlem gerekmiyor.",'
            '"agenticPlan":null}'
        )
        generate = Mock(
            side_effect=[
                (SimpleNamespace(text=invalid_output), "claude-sonnet-5-5"),
                (SimpleNamespace(text=valid_output), "claude-sonnet-5-5"),
            ]
        )
        agent.model_router.generate_content = generate

        result = await agent.review_development_ideas(
            [{"title": "Header index", "description": "Review schema cache."}]
        )

        self.assertEqual(result["status"], "SKIPPED")
        self.assertEqual(generate.call_count, 2)
        correction = generate.call_args_list[1].kwargs["contents"][-1]
        self.assertIn(json.dumps(invalid_output), correction.parts[0].text)
        self.assertIn("güvenilmeyen veri", correction.parts[0].text)

    async def test_invalid_agentic_plan_schema_is_corrected(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_ai_available = Mock()
        invalid_output = (
            '{"status":"COMPLETED","report":"Rapor.",'
            '"agenticPlan":{"title":"Plan"}}'
        )
        valid_output = (
            '{"status":"COMPLETED","report":"Rapor.","agenticPlan":'
            '{"title":"Plan","rationale":"Gerekçe","boundedScope":"Kapsam",'
            '"acceptanceCriteria":["Test et"]}}'
        )
        generate = Mock(
            side_effect=[
                (SimpleNamespace(text=invalid_output), "claude-sonnet-5-5"),
                (SimpleNamespace(text=valid_output), "claude-sonnet-5-5"),
            ]
        )
        agent.model_router.generate_content = generate

        result = await agent.review_development_ideas(
            [{"title": "Header index", "description": "Review schema cache."}]
        )

        self.assertEqual(result["agenticPlan"]["acceptanceCriteria"], ["Test et"])
        self.assertEqual(generate.call_count, 2)
        correction = generate.call_args_list[1].kwargs["contents"][-1]
        self.assertIn(
            json.dumps(invalid_output, ensure_ascii=False),
            correction.parts[0].text,
        )

    async def test_second_invalid_reviewer_response_raises_explicit_error(self):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_ai_available = Mock()
        generate = Mock(
            side_effect=[
                (SimpleNamespace(text="not json"), "claude-sonnet-5-5"),
                (SimpleNamespace(text="still not json"), "claude-sonnet-5-5"),
            ]
        )
        agent.model_router.generate_content = generate

        with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
            await agent.review_development_ideas(
                [{"title": "Header index", "description": "Review schema cache."}]
            )

        self.assertEqual(generate.call_count, 2)

    async def test_empty_backlog_skips_without_calling_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "reviews")
            reviewer = AsyncMock()
            worker = NightlyImprovementWorker(store, reviewer)

            result = await worker.run_once("2026-11-27")

            self.assertEqual(result["status"], "skipped")
            self.assertEqual(result["ideaCount"], 0)
            self.assertEqual(list(store.review_dir.iterdir()), [])
            reviewer.assert_not_awaited()

    async def test_actionable_backlog_uses_reviewer_and_persists_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "reviews")
            store.add_idea("Index", "Review the local schema cache")
            reviewer = AsyncMock(
                return_value={
                    "report": "Öncelik: başlık indeksini testlerle doğrula.",
                    "model": "claude-sonnet-5-5",
                }
            )
            worker = NightlyImprovementWorker(store, reviewer)

            result = await worker.run_once("2026-11-27")

            self.assertEqual(result["status"], "completed")
            reviewer.assert_awaited_once()
            self.assertEqual(store.review_for_date("2026-11-27")["idea_count"], 1)

    async def test_substantial_review_writes_bounded_plan_and_notifies_upper_mind(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = DevelopmentIdeaStore(root / "reviews")
            store.add_idea("Index", "Review the local schema cache")
            reviewer = AsyncMock(return_value={
                "status": "COMPLETED",
                "report": "Önemli çalışma daha sonra operatörle yapılmalı.",
                "model": "claude-sonnet-5-5",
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
            )

            result = await worker.run_once("2026-11-27")

            self.assertEqual(result["status"], "completed")
            self.assertTrue(Path(result["agenticPlan"]).is_file())
            self.assertIn(
                "Kabul ölçütleri",
                Path(result["agenticPlan"]).read_text(encoding="utf-8"),
            )
            review_text = store.review_history()[0]["report"]
            self.assertIn("Önemli çalışma", review_text)
            self.assertEqual(len(result["reviewFiles"]), 1)
            self.assertEqual(
                notify.await_args.args,
                ("nightly_review_complete", "Ajan"),
            )
            self.assertIn("Önemli çalışma", notify.await_args.kwargs["details"])

    async def test_failed_review_writes_packet_and_notifies_upper_mind(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = DevelopmentIdeaStore(root / "reviews")
            store.add_idea("Index", "Review the local schema cache")
            reviewer = AsyncMock(side_effect=RuntimeError("provider detail"))
            notify = AsyncMock(return_value={"sent": True})
            worker = NightlyImprovementWorker(
                store,
                reviewer,
                notify,
            )

            result = await worker.run_once("2026-11-28")

            report = store.review_history()[0]["report"]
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


class MergedIdeaFileTests(unittest.TestCase):
    def test_merged_adet_files_are_read_but_do_not_shift_new_ids_and_bad_ones_are_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary))
            first = store.add_idea("Birinci", "Açıklama.", source="ai-generated", created_on="2026-12-22")
            merged = DevelopmentIdeaStore._render_file(
                {"id": "2026-12-22-018-adet", "status": "SKIPPED", "source": "ai-generated",
                 "created_at": 1.0, "updated_at": 1.0, "fingerprint": "f" * 24},
                "Birleşik küme", "Özet.\n\nBirleşen fikirler (1):\n- Eski fikir", "",
            )
            (Path(temporary) / "2026-12-22-018-adet.md").write_text(merged, encoding="utf-8")
            (Path(temporary) / "2026-12-22-002-adet.md").write_text("bozuk", encoding="utf-8")
            second = store.add_idea("İkinci", "Açıklama.", source="ai-generated", created_on="2026-12-22")

            titles = {idea["title"]: idea["status"] for idea in store.all_ideas(limit=None)}
            self.assertEqual(first["filename"], "2026-12-22-00-review.md")
            self.assertEqual(second["filename"], "2026-12-22-01-review.md")
            self.assertEqual(titles["Birleşik küme"], "SKIPPED")
            self.assertEqual(store.open_count(), 2)

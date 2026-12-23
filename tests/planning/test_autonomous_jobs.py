import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.planning.autonomous_jobs import (
    DevelopmentIdeaGenerationWorker,
    NightlyImprovementWorker,
    build_idea_discovery_context,
    detect_procurement_data_quality_findings,
)
from nora.modules.planning.development_backlog import DevelopmentIdeaStore


def idea_candidate(title, description):
    return {
        "title": title,
        "description": description,
        "rationale": "Bu öneri tekrarlayan kalite sinyalini azaltır.",
        "discoverySignals": [],
        "expectedBenefit": "Sorunlar daha erken fark edilir.",
        "boundedScope": "Yalnızca yerel raporlama akışı değişir.",
        "acceptanceCriteria": ["İlgili testler geçer."],
        "model": "gemini-3.1-flash-lite",
    }


def report(future=0, invalid=0):
    return {
        "latestByDateType": {
            "request": {
                "available": True,
                "futureDateRecordCount": future,
                "invalidDateCount": invalid,
            },
            "delivery": {
                "available": True,
                "futureDateRecordCount": 0,
                "invalidDateCount": 0,
            },
            "invoice": {
                "available": False,
                "futureDateRecordCount": 0,
                "invalidDateCount": 0,
            },
        }
    }


class ProcurementQualityFindingTests(unittest.TestCase):
    def test_finds_only_nonzero_invalid_or_future_date_counts(self):
        findings = detect_procurement_data_quality_findings(report(2, 1))

        self.assertEqual(
            {finding["fingerprint"] for finding in findings},
            {"request:future_date", "request:invalid_date"},
        )
        self.assertTrue(
            all(
                finding["detail"]["dateColumn"] == "TALEP TARİHİ"
                for finding in findings
            )
        )

    def test_rejects_an_invalid_quality_summary(self):
        with self.assertRaisesRegex(ValueError, "invalid result"):
            detect_procurement_data_quality_findings({})


class IdeaDiscoveryContextTests(unittest.TestCase):
    def test_gas_capability_summary_adds_catalog_coverage_and_signals_without_source_data(self):
        context = build_idea_discovery_context([], [], {}, None, {
            "eligibleTabs": 5, "analyzedTabs": 3, "pendingTabs": 2, "largeTabsWithoutScript": 1,
            "sourceName": "Private spreadsheet", "spreadsheetId": "private-id",
        })

        # bekleyen analiz kapsama yazılır ama sinyal değildir
        self.assertEqual(context["availableDiscoverySignals"], ["gas:large_tab_without_script"])
        self.assertEqual(context["gasCapabilities"]["coverage"], {
            "eligibleTabs": 5, "analyzedTabs": 3, "pendingTabs": 2, "largeTabsWithoutScript": 1,
        })
        self.assertEqual(
            [s["name"] for s in context["gasCapabilities"]["analysisScripts"]],
            ["matrix_summary", "long_table_summary"],
        )
        self.assertNotIn("Private", str(context))
        self.assertNotIn("private-id", str(context))
        self.assertFalse(context["containsSourceContent"])

    def test_gas_capability_signals_are_absent_when_nothing_is_pending(self):
        context = build_idea_discovery_context([], [], {})
        self.assertEqual(context["availableDiscoverySignals"], [])
        self.assertEqual(context["gasCapabilities"]["coverage"]["pendingTabs"], 0)

    def test_only_safe_aggregates_and_allowlisted_signals_reach_generator(self):
        context = build_idea_discovery_context(
            [
                {
                    "status": "OPEN",
                    "category": "schema_change",
                    "severity": "warning",
                    "sourceName": "Private spreadsheet",
                    "summary": "Private cell text",
                    "evidence": "Sensitive data",
                },
                {
                    "status": "CLOSED",
                    "category": "data_quality",
                    "severity": "critical",
                },
            ],
            [
                {
                    "status": "OPEN",
                    "category": "profile_mismatch",
                    "sourceId": "private-source-id",
                    "tabName": "Private tab",
                },
            ],
            {
                "knownTabs": 7,
                "profileCoveragePercent": 70.7,
                "spreadsheetName": "Private spreadsheet",
            },
            {
                "status": "COMPLETED_WITH_GAPS",
                "filesSeen": 20,
                "pagesScanned": 4,
                "sharedDrives": 2,
                "incompleteScopes": 1,
                "currentScope": "Private drive name",
                "runId": "private-run-id",
            },
        )

        self.assertEqual(
            context["availableDiscoverySignals"],
            [
                "sheet:schema_change:warning",
                "profile:profile_mismatch",
                "drive:inventory_gaps",
            ],
        )
        self.assertEqual(context["metrics"], {
            "knownTabs": 7,
            "profileCoveragePercent": 71,
        })
        self.assertEqual(context["driveInventory"], {
            "status": "COMPLETED_WITH_GAPS",
            "filesSeen": 20,
            "pagesScanned": 4,
            "sharedDrives": 2,
            "incompleteScopes": 1,
        })
        serialized = str(context)
        for private_value in (
            "Private spreadsheet",
            "Private cell text",
            "Sensitive data",
            "private-source-id",
            "Private tab",
            "Private drive name",
            "private-run-id",
        ):
            self.assertNotIn(private_value, serialized)


class IdeaGenerationWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_generation_uses_cumulative_daily_markdown_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "agentic_reviews")
            store.add_idea(
                "Existing",
                "Avoid generating the same idea again.",
                source="ai-generated",
                created_on="2026-12-03",
            )
            generator = AsyncMock(side_effect=[
                idea_candidate(
                    "Existing",
                    "Avoid generating the same idea again.",
                ),
                idea_candidate("New idea", "Add a bounded capability with tests."),
                idea_candidate(
                    "Another idea",
                    "Record a separate useful improvement.",
                ),
            ])
            discovery_context = {
                "availableDiscoverySignals": ["sheet:data_quality:warning"],
            }
            worker = DevelopmentIdeaGenerationWorker(
                store,
                generator,
                discovery_context_provider=lambda: discovery_context,
            )

            first = await worker.run_once("2026-12-03")
            second = await worker.run_once("2026-12-03")

            self.assertEqual(first["filename"], "2026-12-03-01-review.md")
            self.assertEqual(second["filename"], "2026-12-03-02-review.md")
            self.assertEqual(generator.await_count, 3)
            self.assertIn("Existing", generator.await_args_list[1].args[0])
            self.assertEqual(
                generator.await_args_list[0].args[1],
                discovery_context,
            )
            self.assertEqual(store.open_count(), 3)
            self.assertEqual(
                len(list((Path(temporary) / "agentic_reviews").glob("*.md"))),
                3,
            )

    async def test_generation_skips_when_every_signal_already_has_a_recent_idea(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "agentic_reviews")
            signal = "profile:profile_mismatch"
            generator = AsyncMock(side_effect=[
                {**idea_candidate("Profil uyumsuzluğu modeli", "İlk fikir."), "discoverySignals": [signal]},
                {**idea_candidate("Başka başlıkla aynı fikir", "Tekrar."), "discoverySignals": [signal]},
                {**idea_candidate("Üçüncü kez aynı fikir", "Tekrar."), "discoverySignals": [signal]},
            ])
            context = {"availableDiscoverySignals": [signal], "signals": [{"id": signal}]}
            worker = DevelopmentIdeaGenerationWorker(store, generator, discovery_context_provider=lambda: context)

            first = await worker.run_once("2026-12-23")
            second = await worker.run_once("2026-12-23")
            context["availableDiscoverySignals"] = [signal, "gas:large_tab_without_script"]
            with self.assertRaisesRegex(RuntimeError, "duplicates"):
                await worker.run_once("2026-12-23")  # yeni sinyal var ama model eskisini tekrarladı

        self.assertEqual(first["status"], "generated")
        self.assertEqual(second, {"status": "skipped", "run_date": "2026-12-23", "reason": "no_new_discovery_signals"})
        self.assertEqual(generator.await_count, 3)

    async def test_generation_resets_sequence_on_a_new_date(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "agentic_reviews")
            generator = AsyncMock(
                return_value=idea_candidate("A new idea", "A bounded improvement.")
            )
            worker = DevelopmentIdeaGenerationWorker(store, generator)

            result = await worker.run_once("2026-12-04")

        self.assertEqual(result["filename"], "2026-12-04-00-review.md")


class NightlyMaintenanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_force_run_bypasses_existing_completed_review(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            idea_store = DevelopmentIdeaStore(root / "reviews")
            review_calls = []

            async def review(ideas):
                review_calls.append([idea["id"] for idea in ideas])
                return {
                    "status": "COMPLETED",
                    "report": "Manual idea generation",
                    "agenticPlan": None,
                }

            for index in range(6):
                idea_store.add_idea(
                    f"Manual idea {index}",
                    f"Review candidate {index}",
                    source="admin",
                )
            worker = NightlyImprovementWorker(
                idea_store,
                review,
                plans_dir=root / "plans",
            )

            first = await worker.run_once("2025-01-15")
            forced = await worker.run_once("2025-01-15", force=True)

        self.assertEqual(first["status"], "completed")
        self.assertEqual(forced["status"], "completed")
        self.assertEqual(len(review_calls), 2)

    async def test_force_run_retries_terminal_failed_review_as_new_run(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            idea_store = DevelopmentIdeaStore(root / "reviews")
            review_calls = []

            async def review(ideas):
                review_calls.append(ideas)
                return {
                    "status": "COMPLETED",
                    "report": "Manual retry worked",
                    "agenticPlan": None,
                }

            idea_store.add_idea(
                "Existing idea",
                "Review this idea",
                source="admin",
            )
            idea_store.record_review(
                "2025-01-15",
                "FAILED",
                "Previous provider failure",
                attempt_count=2,
                error_type="RuntimeError",
                terminal=True,
            )
            worker = NightlyImprovementWorker(
                idea_store,
                review,
                plans_dir=root / "plans",
            )

            retried = await worker.run_once("2025-01-15", force=True)

        self.assertEqual(retried["status"], "completed")
        self.assertEqual(len(review_calls), 1)

    async def test_empty_forced_review_does_not_replace_a_completed_markdown_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DevelopmentIdeaStore(Path(temporary) / "reviews")
            idea = store.add_idea(
                "Keep review",
                "The existing review must remain available.",
                created_on="2025-01-15",
            )
            worker = NightlyImprovementWorker(
                store,
                AsyncMock(return_value={
                    "status": "COMPLETED",
                    "report": "The original successful review.",
                    "model": "gemini-3.1-flash-lite",
                }),
            )

            completed = await worker.run_once("2025-01-15")
            skipped = await worker.run_once("2025-01-15", force=True)
            saved = Path(temporary) / "reviews" / idea["filename"]
            content = saved.read_text(encoding="utf-8")
            latest_review = store.review_for_date("2025-01-15")

        self.assertEqual(completed["status"], "completed")
        self.assertEqual(skipped["status"], "skipped")
        self.assertIn("The original successful review.", content)
        self.assertEqual(latest_review["status"], "COMPLETED")

    async def test_nightly_maintenance_runs_even_when_review_already_exists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            idea_store = DevelopmentIdeaStore(root / "reviews")
            maintenance_calls = []

            async def review(ideas):
                return {"status": "SKIPPED", "report": "No changes needed"}

            async def maintenance():
                maintenance_calls.append(True)
                return {"activatedAdminFeedbackCount": 1}

            worker = NightlyImprovementWorker(
                idea_store,
                review,
                plans_dir=root / "plans",
                nightly_maintenance=maintenance,
            )

            first = await worker.run_once("2025-01-15")
            second = await worker.run_once("2025-01-15")

        self.assertEqual(len(maintenance_calls), 1)
        self.assertEqual(
            first["nightlyMaintenance"]["activatedAdminFeedbackCount"],
            1,
        )
        self.assertEqual(second["status"], "skipped")


if __name__ == "__main__":
    unittest.main()


class NearDuplicateIdeaTitleTests(unittest.TestCase):
    def test_paraphrased_theme_is_a_duplicate_but_new_theme_is_not(self):
        from nora.modules.planning.autonomous_jobs import (
            IDEA_DISCOVERY_METRICS, _merged_member_titles, _near_duplicate,
        )

        known = [
            "GAS 'Betiği Olmayan Büyük Sekme' Veri Kalitesi ve Boyut Ön İnceleme Analiz Modülü",
            "GAS 'Kritik Veri Kalitesi ve Profil Sapma' Eşik Bazlı Uyarı Mekanizması",
        ]
        self.assertTrue(_near_duplicate("GAS 'Analiz Edilmemiş Büyük Sekme' Kritik Boşluk Analizcisi", known))
        self.assertTrue(_near_duplicate(
            "GAS 'Kritik Veri Kalitesi ve Profil Uyumsuzluk' Çapraz İzolasyon Analizcisi", known))
        self.assertFalse(_near_duplicate("Toplantı notlarından eylem takibi ve hatırlatma", known))
        self.assertEqual(
            _merged_member_titles("Özet.\n\nBirleşen fikirler (2):\n- A fikri\n- B fikri\n"),
            ["A fikri", "B fikri"],
        )
        self.assertNotIn("headerCompletenessPercent", IDEA_DISCOVERY_METRICS)

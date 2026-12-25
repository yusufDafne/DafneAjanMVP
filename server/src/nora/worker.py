import asyncio
import json
import logging
import secrets
import time
from datetime import datetime

from nora.modules.catalog.catalog import CatalogStore
from nora.modules.monitoring.source_onboarding import onboard_source
from nora.modules.planning.learning_loop import LearningLoop
from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.conversations.turn_signals import TurnSignalStore, chat_health
from nora.platform.logging_setup import configure_logging
from nora.modules.monitoring.autonomous_discovery import (
    AutonomousSheetDiscoveryWorker,
    local_discovery_recommendation,
)
from nora.modules.monitoring.drive_inventory import (
    DriveInventoryStore,
    DriveInventoryWorker,
)
from nora.modules.monitoring.knowledge_notes import (
    RELATIONSHIP_KIND,
    KnowledgeStore,
)
from nora.modules.monitoring.analysis_scripts import (
    capability_coverage,
    run_analysis_session,
)
from nora.modules.monitoring.note_quality import run_quality_session
from nora.modules.monitoring.sheet_discovery import SheetDiscoveryStore
from nora.modules.reports.audit_session import run_audit_session
from nora.modules.planning.autonomous_jobs import (
    DevelopmentIdeaGenerationWorker,
    NightlyImprovementWorker,
    _night_session_date,
    build_idea_discovery_context,
)
from nora.modules.planning.tool_cadence import ToolCadenceStore
from nora.modules.work.reminder_scheduler import (
    LocalReminderScheduler,
    ReminderStore,
    deliver_reminder_via_gas,
)
from nora.platform.queue.work_queue import WorkQueue
from nora.platform.queue.worker import WorkWorker
from nora.platform.operation_log import OperationEventStore

LOGGER = logging.getLogger(__name__)
STRATEGY_RECOMMENDATION_BUDGET = 3000


async def _record_worker_heartbeats(
    store: OperationEventStore,
    stop: asyncio.Event,
) -> None:
    while not stop.is_set():
        try:
            store.record("worker", "heartbeat", "succeeded")
        except Exception as log_error:
            LOGGER.error(
                "Could not persist background worker heartbeat (error_type=%s)",
                type(log_error).__name__,
            )
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass


async def _run() -> None:
    configure_logging("worker")
    operation_store = OperationEventStore()
    try:
        operation_store.record("worker", "process", "started")
    except Exception as log_error:
        LOGGER.error(
            "Could not persist background worker startup (error_type=%s)",
            type(log_error).__name__,
        )
    agent = AgentEngine()
    learning = LearningLoop(agent.admin_registry.db_path)  # Kök 09
    sheet_discovery_store = SheetDiscoveryStore()
    drive_inventory_store = DriveInventoryStore()
    reviews = NightlyImprovementWorker(
        agent.development_ideas,
        agent.review_development_ideas,
        agent.notify_upper_mind,
        nightly_maintenance=agent.run_nightly_maintenance,
        operation_store=agent.operation_store,
    )

    def idea_discovery_context() -> dict:
        # Kök 09: fikir üretimine ham profil sinyali değil açık karar kartları girer.
        card_findings = [
            {"status": "OPEN",
             "category": "profile_mismatch" if card["kind"] in ("schema_change", "quality_drift", "schema_mismatch")
             else "other"}
            for card in LearningLoop(agent.admin_registry.db_path).cards("OPEN", limit=100)
        ]
        return build_idea_discovery_context(
            sheet_discovery_store.list_findings(limit=100),
            card_findings,
            agent.sheet_context_index.discovery_metrics(),
            drive_inventory_store.latest_completed_summary(),
            capability_coverage(
                agent.admin_registry, agent.sheet_context_index, knowledge,
                [sheet["spreadsheetId"] for sheet in agent.admin_registry.list_sheets(limit=100)],
            ),
            chat_health(TurnSignalStore(agent.admin_registry.db_path)),
            tool_cadence.due(
                _night_session_date(datetime.now().astimezone()).isoformat(),
                TurnSignalStore(agent.admin_registry.db_path).tool_stats(time.time() - 30 * 86400),
            ),
        )

    tool_cadence = ToolCadenceStore(agent.admin_registry.db_path)
    idea_generation = DevelopmentIdeaGenerationWorker(
        agent.development_ideas,
        agent.generate_development_idea,
        discovery_context_provider=idea_discovery_context,
        learning_loop=learning,
        tool_cadence=tool_cadence,
    )

    async def run_development_review(payload: dict) -> dict:
        result = await reviews.run_once(
            payload["run_date"],
            force=bool(payload.get("force", False)),
        )
        return {
            "status": result["status"],
            "run_date": result.get("runDate"),
            "error_type": result.get("errorType"),
            "attempt_count": result.get("attemptCount"),
        }

    async def run_idea_generation(payload: dict) -> dict:
        result = await idea_generation.run_once(payload["run_date"])
        return {
            "status": result["status"],
            "run_date": result["run_date"],
            "idea_id": result.get("idea_id"),
            "filename": result.get("filename"),
            "model": result.get("model"),
            "reason": result.get("reason"),
        }

    knowledge = KnowledgeStore()

    async def run_knowledge_deepen(payload: dict) -> dict:
        source_ids = [
            sheet["spreadsheetId"] for sheet in agent.admin_registry.list_sheets(limit=100)
        ]
        target = payload.get("spreadsheetId") or knowledge.next_deepen_target(source_ids)
        if not target or target not in source_ids:
            return {"status": "skipped", "reason": "nothing_to_deepen"}
        found = agent.sheet_context_index.ai_review_evidence(target)
        if not found:
            return {"status": "skipped", "reason": "no_evidence"}
        hints = knowledge.hint_texts(target)
        analysis = await agent.analyze_source_relationships(found["evidence"], hints)
        note_id = knowledge.add_note(
            "source", target, RELATIONSHIP_KIND, analysis, "ai",
            confidence=analysis["confidence"], depth=4,
        )
        return {
            "status": "completed",
            "noteId": note_id,
            "relationships": len(analysis["relationships"]),
            "usedHints": len(hints),
        }

    async def run_knowledge_quality(payload: dict) -> dict:
        source_ids = [
            sheet["spreadsheetId"] for sheet in agent.admin_registry.list_sheets(limit=100)
        ]
        return run_quality_session(knowledge, agent.admin_registry, source_ids)

    async def run_knowledge_analysis(payload: dict) -> dict:
        source_ids = [
            sheet["spreadsheetId"] for sheet in agent.admin_registry.list_sheets(limit=100)
        ]
        return await run_analysis_session(
            gas, agent.admin_registry, agent.sheet_context_index, knowledge, source_ids
        )

    async def run_source_onboarding(payload: dict) -> dict:
        return await onboard_source(gas, agent, str(payload.get("spreadsheetId") or ""))

    async def run_report_audit(payload: dict) -> dict:
        return await run_audit_session(gas, agent.admin_registry, knowledge, ReminderStore())

    def record_context_mismatch(record: dict) -> None:
        """Kök 09: sütun bulgusu dosya üretmez; olay olur. Yalnızca karar kartı türü tek inceleme dosyası açar."""
        source = record["source"]
        tab = record["tab"]
        mismatch = record["mismatch"]
        catalog = CatalogStore(agent.admin_registry.db_path)
        outcome = learning.ingest(
            source=source["displayName"], tab=tab["name"], change_types=list(mismatch["changes"] or []),
            columns=[{"header": mismatch["header"], "columnIndex": mismatch["columnIndex"],
                      "changes": mismatch["changes"]}],
            matrix_tab=bool(tab.get("matrixLayout")),
            tab_kind=catalog.tab_kind(source["spreadsheetId"], tab["name"]) if source.get("spreadsheetId") else "unknown",
        )
        if not outcome["cardCreated"]:
            return
        card = next((c for c in learning.cards("OPEN") if c["cardId"] == outcome["cardId"]), None)
        idea = agent.development_ideas.add_idea(
            title=(f"Kaynak bağlamını incele: {source['displayName'][:100]} / {tab['name'][:70]}")[:200],
            description=(
                f"Karar kartı ({outcome['kind']}, Kök 09). {card['summary'] if card else ''} "
                "Seçenekler: notu güncelle · denetime ekle · beklenen davranış · yok say."
            )[:3900],
            source="sheet-context-discovery",
        )
        learning.link_idea(outcome["cardId"], idea.get("id") or "")

    sheet_discovery_worker = AutonomousSheetDiscoveryWorker(
        gas,
        agent.admin_registry,
        sheet_discovery_store,
        agent.review_sheet_discovery_change,
        agent.notify_data_quality_contact,
        agent._notify_sheet_revocation,
        context_reviewer=agent.review_sheet_discovery_context,
        notify_ai_quota=agent.notify_upper_mind,
        reviewer_enabled=lambda: agent.model_router.has_enabled_gemini_models,
        context_index=agent.sheet_context_index,
        strategy_recommender=agent.recommend_sheet_discovery,
        local_usage_snapshot=agent.model_router.local_usage_snapshot,
        record_context_mismatch=record_context_mismatch,
    )
    drive_inventory_worker = DriveInventoryWorker(
        gas,
        store=drive_inventory_store,
    )

    async def run_sheet_template_index(payload: dict) -> dict:
        run_id = payload.get("driveInventoryRunId")
        if not isinstance(run_id, str) or not run_id:
            run_id = secrets.token_hex(16)
        try:
            drive_result = await drive_inventory_worker.run(run_id)
        except Exception as error:
            LOGGER.exception(
                "Admin Drive inventory job failed (run_id=%s)",
                run_id,
            )
            drive_result = {
                "runId": run_id,
                "status": "FAILED",
                "errorType": type(error).__name__,
            }
        ai_review = payload.get("aiReview", True)
        if not isinstance(ai_review, bool):
            raise ValueError("aiReview must be a boolean")
        ai_intensity = payload.get("aiIntensity", "medium")
        if ai_intensity not in {"low", "medium", "high"}:
            raise ValueError("aiIntensity must be low, medium, or high")
        sheet_result = await sheet_discovery_worker.run_template_index_job(
            ai_review=ai_review,
            ai_intensity=ai_intensity,
            full_refresh=payload.get("fullRefresh") is True,
        )
        strategy_metrics = {
            **agent.sheet_context_index.discovery_metrics(),
            **sheet_result.get("discoveryMetrics", {}).get("run", {}),
        }
        strategy_metrics["localUsage"] = (
            agent.model_router.local_usage_snapshot()
        )
        strategy_decision_source = "local_fallback"
        strategy_error_type = None
        strategy_estimate = STRATEGY_RECOMMENDATION_BUDGET
        can_recommend_with_ai = (
            ai_review
            and agent.model_router.has_enabled_gemini_models
            and strategy_metrics.get("registeredSources", 0) > 0
            and sheet_result.get("claudeRequests", 0)
            < sheet_result.get("maxAiCalls", 0)
            and sheet_result.get("estimatedTokens", 0) + strategy_estimate
            <= sheet_result.get("maxEstimatedTokens", 0)
        )
        if can_recommend_with_ai:
            try:
                recommendation = await agent.recommend_sheet_discovery(
                    strategy_metrics,
                    purpose="next_manual",
                    max_estimated_tokens=(
                        sheet_result["maxEstimatedTokens"]
                        - sheet_result["estimatedTokens"]
                    ),
                )
                strategy_decision_source = "ai"
                sheet_result["claudeRequests"] += 1
                sheet_result["estimatedTokens"] += recommendation[
                    "estimatedTokens"
                ]
                sheet_result["routerEstimatedTokens"] += recommendation[
                    "estimatedTokens"
                ]
                sheet_result["actualTokens"] += recommendation["actualTokens"]
                run_metrics = sheet_result.setdefault(
                    "discoveryMetrics",
                    {},
                ).setdefault("run", {})
                run_metrics["claudeRequests"] = sheet_result["claudeRequests"]
                run_metrics["estimatedTokens"] = sheet_result["estimatedTokens"]
                run_metrics["routerEstimatedTokens"] = (
                    sheet_result["routerEstimatedTokens"]
                )
                run_metrics["actualTokens"] = sheet_result["actualTokens"]
            except Exception as error:
                strategy_error_type = type(error).__name__
                LOGGER.warning(
                    "Admin discovery strategy uses local fallback (%s)",
                    strategy_error_type,
                )
                recommendation = local_discovery_recommendation(
                    strategy_metrics,
                    "next_manual",
                )
        else:
            recommendation = local_discovery_recommendation(
                strategy_metrics,
                "next_manual",
            )
            if not ai_review:
                recommendation["fallbackReason"] = (
                    "Bu keşifte AI incelemesi kapalı."
                )
            elif not agent.model_router.has_enabled_gemini_models:
                recommendation["fallbackReason"] = (
                    "Gemini etkin değil (arka plan işleri yalnızca Gemini kullanır)."
                )
            elif strategy_metrics.get("registeredSources", 0) <= 0:
                recommendation["fallbackReason"] = (
                    "Öneri üretmek için kayıtlı kaynak yok."
                )
            else:
                recommendation["fallbackReason"] = (
                    "Seçilen keşif yoğunluğunun çağrı/token bütçesi dolu."
                )
        if strategy_error_type:
            recommendation["fallbackErrorType"] = strategy_error_type
        recommendation["decisionSource"] = strategy_decision_source
        strategy_record = agent.sheet_context_index.save_discovery_strategy(
            "manual",
            datetime.now().astimezone().date().isoformat(),
            recommendation,
            strategy_metrics,
            strategy_decision_source,
        )
        sheet_result["strategyRecommendation"] = strategy_record["strategy"]
        sheet_result["strategyDecisionSource"] = strategy_decision_source
        sheet_result.setdefault("discoveryMetrics", {})[
            "nextRecommendation"
        ] = strategy_record["strategy"]
        sheet_result["discoveryMetrics"]["memory"] = (
            agent.sheet_context_index.discovery_metrics()
        )
        LOGGER.info(
            "Admin discovery job %s intensity=%s; next=%s (%s); "
            "Claude calls=%d estimated tokens=%d actual tokens=%d",
            sheet_result.get("jobId", "unknown"),
            ai_intensity,
            recommendation["recommendedLevel"],
            strategy_decision_source,
            sheet_result.get("claudeRequests", 0),
            sheet_result.get("estimatedTokens", 0),
            sheet_result.get("actualTokens", 0),
        )
        has_errors = (
            drive_result.get("status") not in {"COMPLETED", "COMPLETED_WITH_GAPS"}
            or sheet_result.get("status") not in {"completed", "completed_with_errors"}
            or bool(sheet_result.get("failedSources"))
            or bool(sheet_result.get("contextIdeaFailures"))
            or bool(sheet_result.get("aiReviewFailures"))
        )
        return {
            "status": "completed_with_errors" if has_errors else "completed",
            "driveInventory": drive_result,
            "sheetDiscovery": sheet_result,
        }

    worker = WorkWorker(
        WorkQueue(),
        "nora-background-worker",
        {
            "development_review": run_development_review,
            "idea_generation": run_idea_generation,
            "sheet_template_index": run_sheet_template_index,
            "knowledge_deepen": run_knowledge_deepen,
            "knowledge_quality": run_knowledge_quality,
            "knowledge_analysis": run_knowledge_analysis,
            "report_audit": run_report_audit,
            "source_onboarding": run_source_onboarding,
        },
    )
    reminder_worker = LocalReminderScheduler(
        deliver_reminder_via_gas,
        ReminderStore(),
    )
    worker_task = asyncio.create_task(worker.run(), name="work-queue-worker")
    reminder_task = asyncio.create_task(
        reminder_worker.run(),
        name="local-reminder-worker",
    )
    heartbeat_stop = asyncio.Event()
    heartbeat_task = asyncio.create_task(
        _record_worker_heartbeats(operation_store, heartbeat_stop),
        name="operation-log-heartbeat",
    )
    try:
        await asyncio.gather(worker_task, reminder_task)
    finally:
        worker.stop()
        await reminder_worker.stop()
        heartbeat_stop.set()
        await heartbeat_task
        await asyncio.gather(
            worker_task,
            reminder_task,
            return_exceptions=True,
        )
        try:
            operation_store.record("worker", "process", "stopped")
        except Exception as log_error:
            LOGGER.error(
                "Could not persist background worker shutdown (error_type=%s)",
                type(log_error).__name__,
            )


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Background worker stopped")


if __name__ == "__main__":
    main()

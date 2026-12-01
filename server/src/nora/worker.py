import asyncio
import json
import logging
import secrets

from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.monitoring.autonomous_discovery import (
    AutonomousSheetDiscoveryWorker,
)
from nora.modules.monitoring.drive_inventory import (
    DriveInventoryStore,
    DriveInventoryWorker,
)
from nora.modules.monitoring.sheet_discovery import SheetDiscoveryStore
from nora.modules.planning.autonomous_jobs import NightlyImprovementWorker
from nora.modules.work.reminder_scheduler import (
    LocalReminderScheduler,
    ReminderStore,
    deliver_reminder_via_gas,
)
from nora.platform.queue.work_queue import WorkQueue
from nora.platform.queue.worker import WorkWorker


async def _run() -> None:
    logging.basicConfig(level=logging.INFO)
    agent = AgentEngine()
    reviews = NightlyImprovementWorker(
        agent.development_ideas,
        agent.review_development_ideas,
        agent.notify_upper_mind,
        nightly_maintenance=agent.run_nightly_maintenance,
    )

    async def run_development_review(payload: dict) -> dict:
        result = await reviews.run_once(payload["run_date"])
        return {"status": result["status"], "run_date": result.get("runDate")}

    def record_context_mismatch(record: dict) -> None:
        source = record["source"]
        tab = record["tab"]
        mismatch = record["mismatch"]
        details = {
            "source": source["displayName"],
            "tab": tab["name"],
            "columnIndex": mismatch["columnIndex"],
            "header": mismatch["header"],
            "changes": mismatch["changes"],
            "previous": mismatch["previous"],
            "current": mismatch["current"],
        }
        agent.development_ideas.add_idea(
            title=(
                f"Kaynak bağlamını incele: "
                f"{source['displayName'][:100]} / {tab['name'][:70]}"
            )[:200],
            description=(
                "Keşif profilinde önceki bağlamla uyuşmayan yapısal/veri "
                "kalitesi farkı bulundu. Ham hücre değeri saklanmadı. "
                + json.dumps(details, ensure_ascii=False)[:3500]
            ),
            source="sheet-context-discovery",
        )

    sheet_discovery_worker = AutonomousSheetDiscoveryWorker(
        gas,
        agent.admin_registry,
        SheetDiscoveryStore(),
        agent.review_sheet_discovery_change,
        agent.notify_data_quality_contact,
        agent._notify_sheet_revocation,
        context_reviewer=agent.review_sheet_discovery_context,
        notify_ai_quota=agent.notify_upper_mind,
        reviewer_enabled=bool(agent.api_key),
        record_context_mismatch=record_context_mismatch,
    )
    drive_inventory_worker = DriveInventoryWorker(gas)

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
        sheet_result = await sheet_discovery_worker.run_template_index_job(
            ai_review=ai_review,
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
            "sheet_template_index": run_sheet_template_index,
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
    try:
        await asyncio.gather(worker_task, reminder_task)
    finally:
        worker.stop()
        await reminder_worker.stop()
        await asyncio.gather(
            worker_task,
            reminder_task,
            return_exceptions=True,
        )


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Background worker stopped")


if __name__ == "__main__":
    main()

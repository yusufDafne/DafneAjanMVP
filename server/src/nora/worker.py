import asyncio
import logging

from nora.modules.conversations.agent_engine import AgentEngine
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

    worker = WorkWorker(
        WorkQueue(),
        "nora-background-worker",
        {"development_review": run_development_review},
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

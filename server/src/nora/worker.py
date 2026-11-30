import asyncio
import logging

from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.planning.autonomous_jobs import NightlyImprovementWorker
from nora.platform.queue.work_queue import WorkQueue
from nora.platform.queue.worker import WorkWorker


async def _run() -> None:
    logging.basicConfig(level=logging.INFO)
    agent = AgentEngine()
    reviews = NightlyImprovementWorker(
        agent.development_ideas,
        agent.review_development_ideas,
        agent.notify_upper_mind,
    )

    async def run_development_review(payload: dict) -> dict:
        result = await reviews.run_once(payload["run_date"])
        return {"status": result["status"], "run_date": result.get("runDate")}

    worker = WorkWorker(
        WorkQueue(),
        "nora-background-worker",
        {"development_review": run_development_review},
    )
    await worker.run()


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Background worker stopped")


if __name__ == "__main__":
    main()

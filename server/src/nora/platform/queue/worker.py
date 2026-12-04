import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from nora.platform.ai_exchange_log import AgentRunLedger
from nora.platform.ai_preference import AI_PROVIDER_PREFERENCE
from nora.platform.operation_log import OPERATION_CONTEXT, OperationEventStore
from nora.platform.queue.work_queue import WorkItem, WorkQueue


logger = logging.getLogger(__name__)
WorkHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]] | dict[str, Any]]


class WorkWorker:
    def __init__(
        self,
        queue: WorkQueue,
        worker_id: str,
        handlers: dict[str, WorkHandler],
        *,
        poll_seconds: float = 1,
        lease_seconds: float = 300,
        operation_store: OperationEventStore | None = None,
    ):
        self.queue = queue
        self.worker_id = worker_id
        self.handlers = handlers
        self.poll_seconds = poll_seconds
        self.lease_seconds = lease_seconds
        self.operation_store = operation_store or OperationEventStore(queue.db_path)
        self.run_ledger = AgentRunLedger(queue.db_path)
        self._stop = asyncio.Event()

    async def run_once(self) -> bool:
        item = self.queue.claim_next(
            self.worker_id,
            lease_seconds=self.lease_seconds,
        )
        if item is None:
            return False
        operation = f"work.{item.kind}"
        self._record_operation(operation, "started", item.id)
        handler = self.handlers.get(item.kind)
        if handler is None:
            self.queue.fail(
                item.id,
                self.worker_id,
                error_code="handler_not_found",
                retryable=False,
            )
            logger.error(
                "No handler registered for work item",
                extra={"work_item_id": item.id, "work_kind": item.kind},
            )
            self._record_operation(
                operation,
                "failed",
                item.id,
                error_type="HandlerNotFound",
                error_code="handler_not_found",
            )
            return True
        logger.info(
            "Starting work item",
            extra={"work_item_id": item.id, "work_kind": item.kind},
        )
        lease_lost = asyncio.Event()
        heartbeat_stop = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_lease(item, heartbeat_stop, lease_lost)
        )
        self.run_ledger.start(item.kind, "queue", run_id=item.id)
        context_token = OPERATION_CONTEXT.set((item.id, "background"))
        preference_token = AI_PROVIDER_PREFERENCE.set("gemini")
        try:
            result = handler(item.payload)
            if inspect.isawaitable(result):
                result = await result
            heartbeat_stop.set()
            await heartbeat
            self._finish_run(item.id, result)
            if lease_lost.is_set():
                logger.error(
                    "Work item lease was lost before completion",
                    extra={"work_item_id": item.id, "work_kind": item.kind},
                )
                self._record_operation(
                    operation,
                    "stopped",
                    item.id,
                    error_code="lease_lost",
                )
                return True
            self.queue.complete(item.id, self.worker_id, result)
            logger.info(
                "Completed work item",
                extra={
                    "work_item_id": item.id,
                    "work_kind": item.kind,
                    "result_status": (
                        result.get("status")
                        if isinstance(result, dict)
                        else None
                    ),
                },
            )
            self._record_operation(operation, "succeeded", item.id)
        except Exception as error:
            heartbeat_stop.set()
            await heartbeat
            self.run_ledger.finish(item.id, "failed", error=error)
            status = self.queue.fail(
                item.id,
                self.worker_id,
                error_code=type(error).__name__,
                retryable=True,
            )
            logger.error(
                "Work item execution failed",
                extra={
                    "work_item_id": item.id,
                    "work_kind": item.kind,
                    "error_type": type(error).__name__,
                    "resulting_status": status,
                },
            )
            self._record_operation(
                operation,
                "failed",
                item.id,
                error_type=type(error).__name__,
                error_code=status,
            )
        finally:
            OPERATION_CONTEXT.reset(context_token)
            AI_PROVIDER_PREFERENCE.reset(preference_token)
        return True

    def _finish_run(self, run_id: str, result: Any) -> None:
        status = result.get("status") if isinstance(result, dict) else None
        if status in {"failed"}:
            self.run_ledger.finish(run_id, "failed", detail=result)
        elif status in {"skipped", "already_reviewed"}:
            reason = result.get("reason") or result.get("skip_reason") or status
            self.run_ledger.finish(
                run_id, "skipped", skip_reason=str(reason)[:80], detail=result
            )
        else:
            self.run_ledger.finish(run_id, "ran", detail=result)

    def _record_operation(
        self,
        operation: str,
        status: str,
        correlation_id: str,
        *,
        error_type: str | None = None,
        error_code: str | None = None,
    ) -> None:
        try:
            self.operation_store.record(
                "worker",
                operation,
                status,
                error_type=error_type,
                error_code=error_code,
                correlation_id=correlation_id,
            )
        except Exception as log_error:
            logger.error(
                "Could not persist background work event "
                "(operation=%s, error_type=%s)",
                operation,
                type(log_error).__name__,
            )

    async def _maintain_lease(
        self,
        item: WorkItem,
        stop: asyncio.Event,
        lease_lost: asyncio.Event,
    ) -> None:
        interval = max(self.lease_seconds / 3, 0.1)
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                return
            except TimeoutError:
                if not self.queue.renew_lease(
                    item.id,
                    self.worker_id,
                    lease_seconds=self.lease_seconds,
                ):
                    lease_lost.set()
                    return

    async def run(self) -> None:
        while not self._stop.is_set():
            if await self.run_once():
                continue
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                pass

    def stop(self) -> None:
        self._stop.set()

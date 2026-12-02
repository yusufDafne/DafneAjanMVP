import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from nora.platform.operation_log import OperationEventStore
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
        try:
            result = handler(item.payload)
            if inspect.isawaitable(result):
                result = await result
            heartbeat_stop.set()
            await heartbeat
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
        return True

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

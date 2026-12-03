import asyncio
import json
import logging
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from nora.modules.monitoring.index_retry import index_rate_limit_delay
from nora.platform.config import DATABASE_PATH
from nora.platform.database.migrations import migrate_database


LOGGER = logging.getLogger(__name__)
MAX_DRIVE_PAGE_SIZE = 100
MAX_DRIVE_PAGE_TOKEN_CHARS = 2048


class DriveInventoryStore:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else DATABASE_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        migrate_database(self.db_path)

    def start_or_resume(self, run_id: str) -> dict:
        if not isinstance(run_id, str) or not run_id or len(run_id) > 128:
            raise ValueError("Drive inventory run ID is invalid")
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO drive_inventory_runs (
                        run_id, status, started_at, updated_at
                    ) VALUES (?, 'RUNNING', ?, ?)
                    """,
                    (run_id, now, now),
                )
                connection.execute(
                    """
                    UPDATE drive_inventory_runs
                    SET status = CASE
                            WHEN status IN ('COMPLETED', 'COMPLETED_WITH_GAPS')
                            THEN status ELSE 'RUNNING'
                        END,
                        error_type = NULL,
                        retry_at = NULL,
                        completed_at = CASE
                            WHEN status IN ('COMPLETED', 'COMPLETED_WITH_GAPS')
                            THEN completed_at ELSE NULL
                        END,
                        updated_at = ?
                    WHERE run_id = ?
                    """,
                    (now, run_id),
                )
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM drive_inventory_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Drive inventory run not found: {run_id}")
        return {
            "runId": row["run_id"],
            "status": row["status"],
            "sharedDrives": json.loads(row["shared_drives_json"]),
            "sharedDrivesPageToken": row["shared_drives_page_token"],
            "sharedDrivesLoaded": bool(row["shared_drives_loaded"]),
            "scopeIndex": row["scope_index"],
            "pageToken": row["page_token"],
            "scopeIncomplete": bool(row["scope_incomplete"]),
            "filesSeen": row["files_seen"],
            "pagesScanned": row["pages_scanned"],
            "incompleteScopes": row["incomplete_scopes"],
            "errorType": row["error_type"],
            "retryAt": row["retry_at"],
            "startedAt": row["started_at"],
            "updatedAt": row["updated_at"],
            "completedAt": row["completed_at"],
        }

    def save_shared_drives_page(
        self,
        run_id: str,
        drives: list[dict],
        next_page_token: str | None,
    ) -> dict:
        state = self.get_run(run_id)
        existing = {
            str(drive["id"]): drive
            for drive in state["sharedDrives"]
        }
        for drive in drives:
            drive_id = drive["id"]
            if drive_id not in existing:
                existing[drive_id] = drive
        shared_drives = list(existing.values())
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE drive_inventory_runs
                    SET shared_drives_json = ?,
                        shared_drives_page_token = ?,
                        shared_drives_loaded = ?,
                        error_type = NULL,
                        retry_at = NULL,
                        updated_at = ?
                    WHERE run_id = ?
                    """,
                    (
                        json.dumps(shared_drives, ensure_ascii=False),
                        next_page_token,
                        int(next_page_token is None),
                        now,
                        run_id,
                    ),
                )
        return self.get_run(run_id)

    def record_files_page(
        self,
        run_id: str,
        files: list[dict],
        next_page_token: str | None,
        incomplete_search: bool,
    ) -> dict:
        state = self.get_run(run_id)
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                for file in files:
                    metadata = {
                        "fileId": file["id"],
                        "name": file["name"],
                        "mimeType": file["mimeType"],
                        "modifiedTime": file.get("modifiedTime"),
                        "driveId": file.get("driveId"),
                        "parentIds": file.get("parents", []),
                        "contentIndexed": False,
                    }
                    context_text = (
                        f"Drive metaverisi: {file['name']} "
                        f"({file['mimeType']}); "
                        f"değişiklik={file.get('modifiedTime') or 'bilinmiyor'}. "
                        "Dosya içeriği bu envanter kapsamında okunmadı."
                    )[:2000]
                    connection.execute(
                        """
                        INSERT INTO drive_inventory_files (
                            file_id, name, mime_type, drive_id, parent_ids_json,
                            modified_at, web_view_link, size_bytes, context_json,
                            context_text, first_seen_at, last_seen_at,
                            last_seen_run_id, present
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                        ON CONFLICT(file_id) DO UPDATE SET
                            name = excluded.name,
                            mime_type = excluded.mime_type,
                            drive_id = excluded.drive_id,
                            parent_ids_json = excluded.parent_ids_json,
                            modified_at = excluded.modified_at,
                            web_view_link = excluded.web_view_link,
                            size_bytes = excluded.size_bytes,
                            context_json = excluded.context_json,
                            context_text = excluded.context_text,
                            last_seen_at = excluded.last_seen_at,
                            last_seen_run_id = excluded.last_seen_run_id,
                            present = 1
                        """,
                        (
                            file["id"],
                            file["name"],
                            file["mimeType"],
                            file.get("driveId"),
                            json.dumps(file.get("parents", [])),
                            file.get("modifiedTime"),
                            file.get("webViewLink"),
                            file.get("sizeBytes"),
                            json.dumps(metadata, ensure_ascii=False),
                            context_text,
                            now,
                            now,
                            run_id,
                        ),
                    )

                ended_scope = next_page_token is None
                connection.execute(
                    """
                    UPDATE drive_inventory_runs
                    SET scope_index = ?,
                        page_token = ?,
                        scope_incomplete = ?,
                        files_seen = files_seen + ?,
                        pages_scanned = pages_scanned + 1,
                        incomplete_scopes = incomplete_scopes + ?,
                        error_type = NULL,
                        retry_at = NULL,
                        updated_at = ?
                    WHERE run_id = ?
                    """,
                    (
                        state["scopeIndex"] + int(ended_scope),
                        next_page_token,
                        0 if ended_scope else int(
                            state["scopeIncomplete"] or incomplete_search
                        ),
                        len(files),
                        int(ended_scope and (
                            state["scopeIncomplete"] or incomplete_search
                        )),
                        now,
                        run_id,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self.get_run(run_id)

    def set_error(
        self,
        run_id: str,
        error_type: str,
        retry_after_seconds: int,
    ) -> None:
        retry_at = time.time() + retry_after_seconds
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE drive_inventory_runs
                    SET error_type = ?, retry_at = ?, updated_at = ?
                    WHERE run_id = ? AND status = 'RUNNING'
                    """,
                    (error_type[:128], retry_at, time.time(), run_id),
                )

    def fail(self, run_id: str, error_type: str) -> None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE drive_inventory_runs
                    SET status = 'FAILED', error_type = ?,
                        retry_at = NULL, updated_at = ?, completed_at = ?
                    WHERE run_id = ?
                    """,
                    (error_type[:128], now, now, run_id),
                )

    def complete(self, run_id: str) -> dict:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                row = connection.execute(
                    """
                    SELECT incomplete_scopes FROM drive_inventory_runs
                    WHERE run_id = ?
                    """,
                    (run_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(f"Drive inventory run not found: {run_id}")
                if row["incomplete_scopes"] == 0:
                    connection.execute(
                        """
                        UPDATE drive_inventory_files
                        SET present = 0
                        WHERE last_seen_run_id != ? AND present = 1
                        """,
                        (run_id,),
                    )
                connection.execute(
                    """
                    UPDATE drive_inventory_runs
                    SET status = CASE WHEN incomplete_scopes > 0
                        THEN 'COMPLETED_WITH_GAPS' ELSE 'COMPLETED' END,
                        error_type = NULL,
                        retry_at = NULL,
                        updated_at = ?, completed_at = ?
                    WHERE run_id = ?
                    """,
                    (now, now, run_id),
                )
        return self.summary(run_id)

    def summary(self, run_id: str) -> dict:
        state = self.get_run(run_id)
        total_scopes = (
            1 + len(state["sharedDrives"])
            if state["sharedDrivesLoaded"]
            else None
        )
        current_scope = None
        if total_scopes is not None and state["scopeIndex"] < total_scopes:
            current_scope = (
                "My Drive"
                if state["scopeIndex"] == 0
                else state["sharedDrives"][state["scopeIndex"] - 1]["name"]
            )
        return {
            "runId": state["runId"],
            "status": state["status"],
            "filesSeen": state["filesSeen"],
            "pagesScanned": state["pagesScanned"],
            "sharedDrives": len(state["sharedDrives"]),
            "sharedDrivesLoaded": state["sharedDrivesLoaded"],
            "scopeIndex": state["scopeIndex"],
            "totalScopes": total_scopes,
            "currentScope": current_scope,
            "hasMoreInScope": bool(state["pageToken"]),
            "incompleteScopes": state["incompleteScopes"],
            "errorType": state["errorType"],
            "retryAt": (
                datetime.fromtimestamp(state["retryAt"])
                .astimezone()
                .isoformat(timespec="seconds")
                if state["retryAt"] is not None
                else None
            ),
            "startedAt": state["startedAt"],
            "updatedAt": state["updatedAt"],
            "completedAt": state["completedAt"],
        }

    def latest_summary(self) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT run_id FROM drive_inventory_runs
                ORDER BY started_at DESC LIMIT 1
                """
            ).fetchone()
        if row is None:
            return {"status": "idle"}
        return self.summary(row[0])

    def latest_completed_summary(self) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT run_id FROM drive_inventory_runs
                WHERE status IN ('COMPLETED', 'COMPLETED_WITH_GAPS')
                ORDER BY started_at DESC LIMIT 1
                """
            ).fetchone()
        if row is None:
            return {"status": "idle"}
        return self.summary(row[0])


class DriveInventoryWorker:
    def __init__(
        self,
        gas_client,
        store: DriveInventoryStore | None = None,
        *,
        page_size: int = MAX_DRIVE_PAGE_SIZE,
    ):
        if isinstance(page_size, bool) or not 1 <= page_size <= MAX_DRIVE_PAGE_SIZE:
            raise ValueError("Drive page size must be between 1 and 100")
        self.gas = gas_client
        self.store = store or DriveInventoryStore()
        self.page_size = page_size

    async def run(self, run_id: str) -> dict:
        state = self.store.start_or_resume(run_id)
        if state["status"] in {"COMPLETED", "COMPLETED_WITH_GAPS"}:
            return self.store.summary(run_id)
        try:
            return await self._run_pages(run_id, state)
        except Exception as error:
            self.store.fail(run_id, type(error).__name__)
            LOGGER.exception("Drive inventory %s failed", run_id)
            raise

    async def _run_pages(self, run_id: str, initial_state: dict) -> dict:
        LOGGER.info(
            "Drive inventory %s started/resumed: page=%d, files_seen=%d",
            run_id,
            initial_state["pagesScanned"],
            initial_state["filesSeen"],
        )
        while True:
            state = self.store.get_run(run_id)
            if not state["sharedDrivesLoaded"]:
                params = {"pageSize": self.page_size}
                if state["sharedDrivesPageToken"]:
                    params["pageToken"] = state["sharedDrivesPageToken"]
                result = await self._call_with_quota_wait(
                    run_id,
                    "drive_list_shared_drives",
                    params,
                )
                drives, next_token = self._validate_shared_drive_page(result)
                if len(drives) > self.page_size:
                    raise ValueError("Shared-drive inventory page is oversized")
                state = self.store.save_shared_drives_page(
                    run_id,
                    drives,
                    next_token,
                )
                LOGGER.info(
                    "Drive inventory %s: shared-drive page saved "
                    "(discovered=%d, more=%s)",
                    run_id,
                    len(state["sharedDrives"]),
                    bool(next_token),
                )
                continue

            scopes = [{"scopeType": "user", "driveId": None}]
            scopes.extend(
                {
                    "scopeType": "shared_drive",
                    "driveId": drive["id"],
                    "driveName": drive["name"],
                }
                for drive in state["sharedDrives"]
            )
            if state["scopeIndex"] >= len(scopes):
                summary = self.store.complete(run_id)
                LOGGER.info(
                    "Drive inventory %s %s: files=%d pages=%d "
                    "shared_drives=%d incomplete_scopes=%d",
                    run_id,
                    summary["status"],
                    summary["filesSeen"],
                    summary["pagesScanned"],
                    summary["sharedDrives"],
                    summary["incompleteScopes"],
                )
                return summary

            scope = scopes[state["scopeIndex"]]
            params = {
                "scopeType": scope["scopeType"],
                "driveId": scope["driveId"],
                "pageSize": self.page_size,
            }
            if state["pageToken"]:
                params["pageToken"] = state["pageToken"]
            result = await self._call_with_quota_wait(
                run_id,
                "drive_inventory_page",
                params,
            )
            files, next_token, incomplete = self._validate_files_page(result)
            if len(files) > self.page_size:
                raise ValueError("Drive inventory page is oversized")
            state = self.store.record_files_page(
                run_id,
                files,
                next_token,
                incomplete,
            )
            LOGGER.info(
                "Drive inventory %s: scope=%d/%d type=%s "
                "name=%s page=%d files=%d total=%d more=%s incomplete=%s",
                run_id,
                state["scopeIndex"] + int(next_token is not None),
                len(scopes),
                scope["scopeType"],
                scope.get("driveName") or "My Drive",
                state["pagesScanned"],
                len(files),
                state["filesSeen"],
                bool(next_token),
                incomplete,
            )

    async def _call_with_quota_wait(
        self,
        run_id: str,
        action: str,
        params: dict,
    ):
        attempt = 0
        while True:
            attempt += 1
            try:
                return await self.gas.call(action, params)
            except Exception as error:
                retry_delay = index_rate_limit_delay(error, attempt)
                if retry_delay is None:
                    raise
                self.store.set_error(
                    run_id,
                    type(error).__name__,
                    retry_delay,
                )
                LOGGER.warning(
                    "Drive inventory %s paused at API quota "
                    "(action=%s, attempt=%d, retry_in=%ds)",
                    run_id,
                    action,
                    attempt,
                    retry_delay,
                )
                await asyncio.sleep(retry_delay)

    @staticmethod
    def _validate_shared_drive_page(result: object) -> tuple[list[dict], str | None]:
        if not isinstance(result, dict) or not isinstance(result.get("drives"), list):
            raise ValueError("Invalid shared-drive inventory response")
        drives = []
        for drive in result["drives"]:
            if not isinstance(drive, dict):
                raise ValueError("Invalid shared-drive metadata")
            drive_id = drive.get("id")
            name = drive.get("name")
            if (
                not isinstance(drive_id, str)
                or not drive_id
                or len(drive_id) > 256
                or not isinstance(name, str)
                or not name
                or len(name) > 500
            ):
                raise ValueError("Invalid shared-drive metadata")
            drives.append({"id": drive_id, "name": name})
        next_token = result.get("nextPageToken")
        if next_token is not None and (
            not isinstance(next_token, str)
            or not next_token
            or len(next_token) > MAX_DRIVE_PAGE_TOKEN_CHARS
        ):
            raise ValueError("Invalid shared-drive page token")
        return drives, next_token

    @staticmethod
    def _validate_files_page(
        result: object,
    ) -> tuple[list[dict], str | None, bool]:
        if not isinstance(result, dict) or not isinstance(result.get("files"), list):
            raise ValueError("Invalid Drive inventory response")
        files = []
        for file in result["files"]:
            if not isinstance(file, dict):
                raise ValueError("Invalid Drive file metadata")
            file_id = file.get("id")
            name = file.get("name")
            mime_type = file.get("mimeType")
            parents = file.get("parents", [])
            if (
                not isinstance(file_id, str)
                or not file_id
                or len(file_id) > 256
                or not isinstance(name, str)
                or not name
                or len(name) > 500
                or not isinstance(mime_type, str)
                or not mime_type
                or len(mime_type) > 160
                or not isinstance(parents, list)
                or len(parents) > 100
                or any(not isinstance(parent, str) or len(parent) > 256 for parent in parents)
            ):
                raise ValueError("Invalid Drive file metadata")
            modified_time = file.get("modifiedTime")
            drive_id = file.get("driveId")
            web_view_link = file.get("webViewLink")
            if (
                modified_time is not None
                and (
                    not isinstance(modified_time, str)
                    or len(modified_time) > 80
                )
                or drive_id is not None
                and (
                    not isinstance(drive_id, str)
                    or len(drive_id) > 256
                )
                or web_view_link is not None
                and (
                    not isinstance(web_view_link, str)
                    or len(web_view_link) > 2000
                )
            ):
                raise ValueError("Invalid Drive file metadata")
            size = file.get("size")
            if size is not None:
                try:
                    size = int(size)
                except (TypeError, ValueError, OverflowError) as error:
                    raise ValueError("Invalid Drive file size") from error
                if size < 0:
                    raise ValueError("Invalid Drive file size")
            files.append({
                "id": file_id,
                "name": name,
                "mimeType": mime_type,
                "modifiedTime": modified_time,
                "driveId": drive_id,
                "parents": parents,
                "webViewLink": web_view_link,
                "sizeBytes": size,
            })
        next_token = result.get("nextPageToken")
        if next_token is not None and (
            not isinstance(next_token, str)
            or not next_token
            or len(next_token) > MAX_DRIVE_PAGE_TOKEN_CHARS
        ):
            raise ValueError("Invalid Drive page token")
        incomplete = result.get("incompleteSearch", False)
        if not isinstance(incomplete, bool):
            raise ValueError("Invalid Drive incompleteSearch flag")
        return files, next_token, incomplete

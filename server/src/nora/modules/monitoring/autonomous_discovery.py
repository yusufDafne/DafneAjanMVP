import asyncio
import csv
import io
import json
import logging
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring.sheet_discovery import (
    MAX_NIGHTLY_AI_CALLS,
    MAX_NIGHTLY_ESTIMATED_TOKENS,
    MAX_SNAPSHOT_CELLS,
    MAX_SNAPSHOT_CHARS,
    MAX_SNAPSHOT_ROWS,
    SheetDiscoveryStore,
    fingerprint,
)
from nora.modules.planning.autonomous_jobs import (
    NIGHTLY_REVIEW_HOUR,
    _is_night_mode,
    _night_session_date,
)
from nora.platform.config import PROJECT_ROOT


LOGGER = logging.getLogger(__name__)
MAX_SOURCES_PER_NIGHT = 20
MAX_SCANS_PER_CYCLE = 3
MAX_EVENTS_PER_CYCLE = 10
IDLE_POLL_SECONDS = 300
ACTIVE_POLL_SECONDS = 60
PLAN_DIRECTORY = PROJECT_ROOT / "AgentPlans"


def _normalize_header(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = text.replace("ı", "i")
    return " ".join(text.split())


def _parse_profile_date(value: str) -> str | None:
    text = value.strip()
    iso_match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:$|[T ])", text)
    if iso_match:
        try:
            return datetime.strptime(
                "-".join(iso_match.groups()),
                "%Y-%m-%d",
            ).date().isoformat()
        except ValueError:
            return None

    localized_match = re.fullmatch(
        r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})",
        text,
    )
    if localized_match:
        day, month, year = (int(part) for part in localized_match.groups())
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            return None

    javascript_date_match = re.match(
        r"^[A-Za-z]{3} ([A-Za-z]{3}) (\d{1,2}) (\d{4})\b",
        text,
    )
    if javascript_date_match:
        month, day, year = javascript_date_match.groups()
        try:
            return datetime.strptime(
                f"{day} {month} {year}",
                "%d %b %Y",
            ).date().isoformat()
        except ValueError:
            return None
    return None


def _date_ranges(headers: list[str], rows: list[list[str]]) -> list[dict]:
    ranges = []
    for column, header in enumerate(headers):
        normalized = _normalize_header(header)
        if not any(token in normalized for token in ("date", "tarih", "time", "zaman")):
            continue
        parsed_dates = [
            parsed
            for row in rows
            if column < len(row)
            for parsed in [_parse_profile_date(row[column])]
            if parsed is not None
        ]
        if parsed_dates:
            ranges.append({
                "column": header,
                "minDate": min(parsed_dates),
                "maxDate": max(parsed_dates),
                "validValueCount": len(parsed_dates),
            })
    return ranges


PROCUREMENT_REQUIRED_HEADERS = {
    "TALEP NO",
    "ENVANTER",
    "BİRİM",
    "AÇIKLAMA",
    "TALEP MİKTARI",
    "TALEP DURUMU",
    "TEDARİK EDİLEN FİRMA",
    "BİRİM FİYAT",
    "PARA BİRİMİ",
    "TUTAR (KDV HARİÇ)",
    "TUTAR (KDV DAHİL)",
    "TESLİM ALINAN MİKTAR",
    "KALAN MİKTAR",
}
REPORT_CAPABILITY_CATALOG = (
    {
        "capability": "procurement_quality_summary",
        "action": "procurement_quality_summary",
        "requiredHeaders": frozenset(
            _normalize_header(value) for value in PROCUREMENT_REQUIRED_HEADERS
        ),
    },
)


class AutonomousSheetDiscoveryWorker:
    def __init__(
        self,
        gas_client,
        registry: AdminRegistryStore,
        store: SheetDiscoveryStore,
        reviewer: Callable[[dict, dict], Awaitable[dict]],
        notify_finding: Callable[[str, str], Awaitable[dict]] | None = None,
        notify_revocation: Callable[[dict], Awaitable[None]] | None = None,
        *,
        maintenance_active: Callable[[], bool] | None = None,
        reviewer_enabled: bool = True,
        plans_dir: Path | None = None,
    ):
        self.gas = gas_client
        self.registry = registry
        self.store = store
        self.reviewer = reviewer
        self.notify_finding = notify_finding
        self.notify_revocation = notify_revocation
        self.maintenance_active = maintenance_active or (lambda: False)
        self.reviewer_enabled = reviewer_enabled
        self.plans_dir = plans_dir or PLAN_DIRECTORY
        self._stop_event = asyncio.Event()
        self.running = False
        self.last_cycle: dict | None = None

    async def run_once(
        self,
        run_date: str | None = None,
        now: datetime | None = None,
    ) -> dict:
        current = now or datetime.now().astimezone()
        date_key = run_date or _night_session_date(current).isoformat()
        usage = self.store.nightly_usage(date_key)
        revoked_alerts = 0
        for sheet in self.registry.detect_removed_sheets():
            try:
                await self._notify_revocation(sheet)
                revoked_alerts += 1
            except Exception as error:
                LOGGER.error(
                    "Removed-source notification failed (%s)",
                    type(error).__name__,
                )
        remaining_scans = max(
            0,
            MAX_SOURCES_PER_NIGHT - int(usage["sources_scanned"]),
        )
        scan_limit = min(MAX_SCANS_PER_CYCLE, remaining_scans)
        scanned = 0
        changed = 0
        failed = 0

        for _ in range(scan_limit):
            source = self.store.claim_next_source(now=current.timestamp())
            if source is None:
                break
            result = await self._scan_source(source, date_key)
            scanned += result["scanned"]
            changed += result["changed"]
            failed += result["failed"]

        reviewed, review_failures = await self._review_pending_events(date_key)
        notified = await self._notify_pending_findings()
        result = {
            "runDate": date_key,
            "scanned": scanned,
            "changed": changed,
            "failed": failed,
            "reviewedEvents": reviewed,
            "reviewFailures": review_failures,
            "notificationsSent": notified,
            "revokedAccessAlerts": revoked_alerts,
            "maintenanceOverride": bool(self.maintenance_active()),
            "usage": self.store.nightly_usage(date_key),
        }
        self.last_cycle = result
        return result

    async def _scan_source(self, source: dict, run_date: str) -> dict:
        spreadsheet_id = source["spreadsheet_id"]
        lease_owner = source["leaseOwner"]
        access = {}
        try:
            cached = self.registry.cached_sheet_metadata(spreadsheet_id)
            access = self.registry.check_sheet_access(spreadsheet_id)
            if access.get("status") != "granted":
                if access.get("status") == "revoked":
                    await self._notify_revocation(access.get("sheet") or {})
                self.store.record_scan_failure(
                    spreadsheet_id,
                    lease_owner,
                    "AccessNotGranted",
                )
                return {"scanned": 0, "changed": 0, "failed": 1}
            metadata = await self.gas.call(
                "sheet_get_metadata",
                {"spreadsheetId": spreadsheet_id},
            )
            tabs = _validate_tab_metadata(metadata)
            modified_at = _modified_at(tabs)
            inventory_unchanged = (
                cached is not None
                and _metadata_signature(cached.get("tabs", []))
                == _metadata_signature(tabs)
            )
            state = self.store.source_state(spreadsheet_id)
            has_snapshots = bool(self.store.snapshot_names(spreadsheet_id))
            if (
                state
                and state.get("last_scan_at") is not None
                and modified_at
                and modified_at == state.get("last_modified_at")
                and inventory_unchanged
                and has_snapshots
            ):
                self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
                self.store.record_unchanged_scan(
                    spreadsheet_id,
                    lease_owner,
                    modified_at,
                    run_date=run_date,
                )
                return {"scanned": 1, "changed": 0, "failed": 0}

            self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
            snapshots = []
            for tab in tabs:
                rows = tab.get("dataRows", 0)
                columns = tab.get("dataColumns", 0)
                if (
                    rows > MAX_SNAPSHOT_ROWS
                    or rows * columns > MAX_SNAPSHOT_CELLS
                ):
                    raise ValueError("SnapshotLimitExceeded")
                access = self.registry.check_sheet_access(spreadsheet_id)
                if access.get("status") != "granted":
                    if access.get("status") == "revoked":
                        await self._notify_revocation(access.get("sheet") or {})
                    raise ValueError("AccessNotGranted")
                csv_text = await self.gas.call(
                    "sheet_export_csv",
                    {
                        "spreadsheetId": spreadsheet_id,
                        "sheetName": tab["name"],
                        "maxCells": MAX_SNAPSHOT_CELLS,
                        "maxCharacters": MAX_SNAPSHOT_CHARS,
                    },
                )
                if (
                    not isinstance(csv_text, str)
                    or len(csv_text) > MAX_SNAPSHOT_CHARS
                ):
                    raise ValueError("InvalidCsvResponse")
                snapshots.append(_snapshot_from_csv(tab, csv_text))

            recorded = self.store.record_scan(
                spreadsheet_id,
                lease_owner,
                modified_at,
                snapshots,
                run_date=run_date,
            )
            return {
                "scanned": 1,
                "changed": int(bool(recorded["changes"])),
                "failed": 0,
            }
        except Exception as error:
            LOGGER.error(
                "Allowlisted spreadsheet discovery scan failed (%s)",
                type(error).__name__,
            )
            self.store.record_scan_failure(
                spreadsheet_id,
                lease_owner,
                type(error).__name__,
            )
            if _is_access_denied(error):
                await self._notify_revocation(access.get("sheet") or {})
            return {"scanned": 0, "changed": 0, "failed": 1}

    async def _review_pending_events(self, run_date: str) -> tuple[int, int]:
        if not self.reviewer_enabled:
            return 0, 0
        reviewed = 0
        failures = 0
        report_cache = {}
        for _ in range(MAX_EVENTS_PER_CYCLE):
            event = self.store.claim_pending_event()
            if event is None:
                break
            event_id = event["event_id"]
            lease_owner = event["leaseOwner"]
            access = self.registry.check_sheet_access(event["spreadsheet_id"])
            if access.get("status") != "granted":
                if access.get("status") == "revoked":
                    await self._notify_revocation(access.get("sheet") or {})
                self.store.complete_event(event_id, lease_owner)
                continue

            source = access["sheet"]
            change = event["change"]
            summary = _review_summary(source, change)
            estimated_tokens = min(
                MAX_NIGHTLY_ESTIMATED_TOKENS,
                max(500, len(json.dumps(summary, ensure_ascii=False)) // 3 + 800),
            )
            if not self.store.reserve_nightly_ai_call(
                run_date,
                estimated_tokens,
                max_calls=MAX_NIGHTLY_AI_CALLS,
                max_tokens=MAX_NIGHTLY_ESTIMATED_TOKENS,
            ):
                self.store.release_event(event_id, lease_owner)
                break

            try:
                report = await self._include_specialized_report(
                    source,
                    change,
                    summary,
                    report_cache,
                )
                reviewed_result = await self.reviewer(source, report)
                if not isinstance(reviewed_result, dict):
                    raise ValueError("Discovery review result must be an object")
                review_status = reviewed_result.get("status")
                if review_status not in {"COMPLETED", "SKIPPED"}:
                    raise ValueError("Discovery review status is invalid")
                finding = reviewed_result.get("finding")
                if review_status == "SKIPPED" and finding is not None:
                    raise ValueError("Skipped discovery review cannot include a finding")
                if finding is not None and _finding_supported(
                    finding,
                    change,
                    report,
                ):
                    self._save_finding(event, source, change, finding)
                elif finding is not None:
                    LOGGER.warning(
                        "Discovery finding rejected by the evidence gate"
                    )
                self.store.complete_event(event_id, lease_owner)
                reviewed += 1
            except Exception as error:
                LOGGER.error(
                    "Discovery event review failed (%s)",
                    type(error).__name__,
                )
                self.store.release_event(event_id, lease_owner)
                failures += 1
                break
        return reviewed, failures

    async def _include_specialized_report(
        self,
        source: dict,
        change: dict,
        summary: dict,
        report_cache: dict,
    ) -> dict:
        if change.get("tabRemoved"):
            return summary
        headers = {
            _normalize_header(header)
            for header in change.get("headers", [])
            if isinstance(header, str)
        }
        capability = next(
            (
                item
                for item in REPORT_CAPABILITY_CATALOG
                if item["requiredHeaders"].issubset(headers)
            ),
            None,
        )
        if capability is None:
            return summary

        spreadsheet_id = source["spreadsheetId"]
        cache_key = (spreadsheet_id, capability["capability"])
        if cache_key in report_cache:
            return {
                **summary,
                "specializedReport": report_cache[cache_key],
            }
        access = self.registry.check_sheet_access(spreadsheet_id)
        if access.get("status") != "granted":
            if access.get("status") == "revoked":
                await self._notify_revocation(access.get("sheet") or {})
            raise ValueError("AccessNotGranted")
        try:
            report = await self.gas.call(
                capability["action"],
                {
                    "spreadsheetId": spreadsheet_id,
                    "sheetName": change["sheetName"],
                },
            )
        except (RuntimeError, ValueError, httpx.HTTPError) as error:
            LOGGER.error(
                "Applicable specialized report could not run (%s)",
                type(error).__name__,
            )
            if _is_access_denied(error):
                await self._notify_revocation(access.get("sheet") or {})
            result = {"status": "unavailable"}
            report_cache[cache_key] = result
            return {**summary, "specializedReport": result}
        result = {
            "capability": capability["capability"],
            "result": _safe_report_aggregate(report),
        }
        report_cache[cache_key] = result
        return {
            **summary,
            "specializedReport": result,
        }

    def _save_finding(
        self,
        event: dict,
        source: dict,
        change: dict,
        finding: dict,
    ) -> None:
        validated = _validate_finding(finding)
        finding_id = fingerprint(
            f"{event['event_id']}:{validated['category']}"
        )
        evidence = {
            "eventId": event["event_id"],
            "baseline": bool(change.get("baseline")),
            "schemaChanged": bool(change.get("schemaChanged")),
            "contentChanged": bool(change.get("contentChanged")),
            "addedRows": int(change.get("addedRows", 0)),
            "removedRows": int(change.get("removedRows", 0)),
            "rowCount": int(change.get("rowCount", 0)),
            "columnCount": int(change.get("columnCount", 0)),
            "blankCellCount": int(change.get("blankCellCount", 0)),
            "duplicateRowCount": int(change.get("duplicateRowCount", 0)),
            "duplicateHeaderCount": int(change.get("duplicateHeaderCount", 0)),
            "blankHeaderCount": int(change.get("blankHeaderCount", 0)),
        }
        created = self.store.record_finding(
            finding_id,
            source["spreadsheetId"],
            change["sheetKey"],
            change["sheetName"],
            validated["category"],
            validated["severity"],
            validated["summary"],
            evidence,
        )
        if not created:
            return
        plan_path = self._write_plan(event["event_id"], source, change, validated)
        try:
            stored_path = str(plan_path.relative_to(PROJECT_ROOT))
        except ValueError:
            stored_path = str(plan_path)
        self.store.mark_finding_plan(
            finding_id,
            stored_path,
        )

    def _write_plan(
        self,
        event_id: str,
        source: dict,
        change: dict,
        finding: dict,
    ) -> Path:
        title = finding["title"]
        slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:48]
        if not slug:
            slug = "kesif-bulgusu"
        path = self.plans_dir / f"{event_id[:12]}-{slug}.md"
        content = (
            f"# {title}\n\n"
            f"**Tarih:** {_night_session_date(datetime.now().astimezone()).isoformat()}\n\n"
            f"**Kaynak:** {_clean_text(source.get('displayName'), 120)}\n"
            f"**Sekme:** {_clean_text(change.get('sheetName'), 120)}\n\n"
            f"## Bulgu\n{finding['summary']}\n\n"
            f"## Gerekçe\n{finding['rationale']}\n\n"
            f"## Sınırlı kapsam\n{finding['boundedScope']}\n\n"
            "## Kabul ölçütleri\n"
            + "".join(
                f"- [ ] {criterion}\n"
                for criterion in finding["acceptanceCriteria"]
            )
            + "\nBu plan yalnızca öneridir; kendiliğinden kod değişikliği, "
            "e-posta gönderimi, commit veya dağıtım yetkisi vermez.\n"
        )
        self.plans_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_suffix(".md.tmp")
        temporary_path.write_text(content, encoding="utf-8")
        temporary_path.replace(path)
        return path

    async def _notify_pending_findings(self) -> int:
        if self.notify_finding is None:
            return 0
        sent = 0
        for finding in self.store.pending_notifications(limit=5):
            result = await self.notify_finding(
                "data_quality_review",
                finding["business_unit"] or finding["display_name"],
            )
            if isinstance(result, dict) and result.get("sent") is True:
                self.store.mark_finding_notified(finding["fingerprint"])
                sent += 1
        return sent

    async def _notify_revocation(self, sheet: dict) -> None:
        if self.notify_revocation is not None:
            await self.notify_revocation(sheet)

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                current = datetime.now().astimezone()
                maintenance_override = self.maintenance_active()
                if _is_night_mode(current) or maintenance_override:
                    try:
                        result = await self.run_once()
                    except Exception as error:
                        LOGGER.error(
                            "Autonomous discovery cycle failed (%s)",
                            type(error).__name__,
                        )
                        result = {}
                    delay = (
                        ACTIVE_POLL_SECONDS
                        if result.get("scanned") or result.get("reviewedEvents")
                        else IDLE_POLL_SECONDS
                    )
                else:
                    next_run = current.replace(
                        hour=NIGHTLY_REVIEW_HOUR,
                        minute=0,
                        second=0,
                        microsecond=0,
                    )
                    if current >= next_run:
                        next_run += timedelta(days=1)
                    delay = max(1, (next_run - current).total_seconds())
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=delay,
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()

    def status(self) -> dict:
        return {
            "workerRunning": self.running,
            "lastCycle": self.last_cycle,
            **self.store.status(),
        }


def _validate_tab_metadata(value: object) -> list[dict]:
    if not isinstance(value, list) or not value:
        raise ValueError("GAS returned invalid Sheet metadata")
    tabs = []
    seen = set()
    for tab in value:
        if not isinstance(tab, dict):
            raise ValueError("Sheet metadata entry is invalid")
        name = _clean_text(tab.get("name"), 200)
        if not name:
            raise ValueError("Sheet metadata is missing a tab name")
        sheet_id = tab.get("sheetId")
        if sheet_id is not None:
            sheet_id = _clean_text(sheet_id, 100)
        grid_rows = tab.get("rows")
        grid_columns = tab.get("columns")
        key = f"gid:{sheet_id}" if sheet_id else f"name:{_normalize_header(name)}"
        if key in seen:
            raise ValueError("Sheet metadata contains duplicate tab identities")
        seen.add(key)
        rows = tab.get("dataRows", 0)
        columns = tab.get("dataColumns", 0)
        if (
            isinstance(rows, bool)
            or not isinstance(rows, int)
            or rows < 0
            or isinstance(columns, bool)
            or not isinstance(columns, int)
            or columns < 0
            or isinstance(grid_rows, bool)
            or not isinstance(grid_rows, int)
            or grid_rows < 1
            or isinstance(grid_columns, bool)
            or not isinstance(grid_columns, int)
            or grid_columns < 1
        ):
            raise ValueError("Sheet metadata dimensions are invalid")
        tabs.append({
            "name": name,
            "sheetId": sheet_id,
            "rows": grid_rows,
            "columns": grid_columns,
            "dataRows": rows,
            "dataColumns": columns,
            "modifiedAt": _clean_text(tab.get("modifiedAt"), 80) or None,
        })
    return tabs


def _metadata_signature(tabs: list[dict]) -> tuple:
    return tuple(
        sorted(
            (
                item.get("sheetId") or "",
                _normalize_header(item.get("name", "")),
                int(item.get("dataRows", 0)),
                int(item.get("dataColumns", 0)),
            )
            for item in tabs
        )
    )


def _modified_at(tabs: list[dict]) -> str | None:
    values = {item["modifiedAt"] for item in tabs if item.get("modifiedAt")}
    if len(values) > 1:
        raise ValueError("Sheet metadata has inconsistent modification times")
    return next(iter(values), None)


def _snapshot_from_csv(tab: dict, csv_text: str) -> dict:
    reader = csv.reader(io.StringIO(csv_text))
    parsed_rows = list(reader)
    if not parsed_rows:
        headers = []
        data_rows = []
        column_count = tab["dataColumns"]
    else:
        headers = [str(value).strip()[:160] for value in parsed_rows[0]]
        data_rows = [
            [str(value) for value in row]
            for row in parsed_rows[1:]
            if any(str(value).strip() for value in row)
        ]
        column_count = max(
            tab["dataColumns"],
            len(headers),
            max((len(row) for row in parsed_rows), default=0),
        )
    if len(data_rows) > MAX_SNAPSHOT_ROWS or len(data_rows) * column_count > MAX_SNAPSHOT_CELLS:
        raise ValueError("SnapshotLimitExceeded")

    row_hash_counts = Counter(
        fingerprint(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
        for row in data_rows
    )
    normalized_headers = [_normalize_header(header) for header in headers]
    header_counts = Counter(header for header in normalized_headers if header)
    duplicate_header_count = sum(
        count - 1 for count in header_counts.values() if count > 1
    )
    blank_header_count = sum(not header for header in normalized_headers)
    schema_fingerprint = fingerprint(json.dumps(
        normalized_headers,
        ensure_ascii=False,
        separators=(",", ":"),
    ))
    return {
        "sheetKey": (
            f"gid:{tab['sheetId']}"
            if tab.get("sheetId")
            else f"name:{_normalize_header(tab['name'])}"
        ),
        "sheetId": tab.get("sheetId"),
        "sheetName": tab["name"],
        "rowCount": len(data_rows),
        "columnCount": column_count,
        "headers": headers[:200],
        "dateRanges": _date_ranges(headers, data_rows),
        "duplicateHeaderCount": duplicate_header_count,
        "blankHeaderCount": blank_header_count,
        "blankCellCount": sum(
            not str(value).strip()
            for row in data_rows
            for value in row
        ),
        "duplicateRowCount": len(data_rows) - len(row_hash_counts),
        "schemaFingerprint": schema_fingerprint,
        "contentFingerprint": fingerprint(csv_text),
        "rowHashCounts": dict(row_hash_counts),
    }


def _review_summary(source: dict, change: dict) -> dict:
    return {
        "source": {
            "displayName": _clean_text(source.get("displayName"), 120),
            "businessUnit": _clean_text(source.get("businessUnit"), 120),
        },
        "change": {
            key: change.get(key)
            for key in (
                "sheetName",
                "baseline",
                "tabRemoved",
                "schemaChanged",
                "contentChanged",
                "addedRows",
                "removedRows",
                "rowCount",
                "columnCount",
                "headers",
                "dateRanges",
                "blankCellCount",
                "duplicateRowCount",
                "duplicateHeaderCount",
                "blankHeaderCount",
                "previousFingerprint",
                "currentFingerprint",
            )
        },
    }


def _validate_finding(finding: object) -> dict:
    if not isinstance(finding, dict):
        raise ValueError("Discovery finding must be an object")
    category = finding.get("category")
    severity = finding.get("severity")
    if category not in {"data_quality", "schema_change", "tab_removed", "other"}:
        raise ValueError("Discovery finding category is invalid")
    if severity not in {"info", "warning", "critical"}:
        raise ValueError("Discovery finding severity is invalid")
    result = {
        "category": category,
        "severity": severity,
        "title": _clean_required(finding.get("title"), 160),
        "summary": _clean_required(finding.get("summary"), 1200),
        "rationale": _clean_required(finding.get("rationale"), 800),
        "boundedScope": _clean_required(finding.get("boundedScope"), 1200),
    }
    criteria = finding.get("acceptanceCriteria")
    if not isinstance(criteria, list) or not 1 <= len(criteria) <= 8:
        raise ValueError("Discovery plan must have one to eight criteria")
    result["acceptanceCriteria"] = [
        _clean_required(item, 240) for item in criteria
    ]
    return result


def _finding_supported(finding: object, change: dict, report: dict) -> bool:
    if not isinstance(finding, dict):
        return False
    category = finding.get("category")
    if category == "tab_removed":
        return bool(change.get("tabRemoved"))
    if category == "schema_change":
        return bool(change.get("schemaChanged"))
    if category != "data_quality":
        return False
    if change.get("duplicateHeaderCount", 0) or change.get("blankHeaderCount", 0):
        return True
    specialized = report.get("specializedReport")
    result = specialized.get("result") if isinstance(specialized, dict) else None
    if not isinstance(result, dict):
        return False
    return any(
        isinstance(count, int) and count > 0
        for group in result.values()
        if isinstance(group, dict)
        for count in (
            group.get("futureDateRecordCount"),
            group.get("invalidDateCount"),
        )
    )


def _safe_report_aggregate(report: object) -> dict:
    if not isinstance(report, dict):
        raise ValueError("Specialized report returned an invalid object")
    groups = report.get("latestByDateType")
    if not isinstance(groups, dict):
        raise ValueError("Specialized report is missing aggregate groups")
    result = {}
    for name, group in groups.items():
        if not isinstance(group, dict):
            continue
        result[_clean_text(name, 60)] = {
            key: group.get(key)
            for key in (
                "available",
                "futureDateRecordCount",
                "invalidDateCount",
            )
            if isinstance(group.get(key), (bool, int))
        }
    return result


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", "").split())[:limit]


def _clean_required(value: object, limit: int) -> str:
    result = _clean_text(value, limit)
    if not result:
        raise ValueError("Discovery finding text is required")
    return result


def _is_access_denied(error: Exception) -> bool:
    message = str(error).casefold()
    return any(
        phrase in message
        for phrase in (
            "permission denied",
            "do not have permission",
            "does not have permission",
            "access denied",
            "not authorized",
            "unauthorized",
            "forbidden",
        )
    )

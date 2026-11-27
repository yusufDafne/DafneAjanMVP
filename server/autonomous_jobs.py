import asyncio
import json
import logging
import random
import sqlite3
import time
from contextlib import closing
from datetime import datetime, time as local_time, timedelta
from pathlib import Path
from typing import Awaitable, Callable

from development_backlog import DevelopmentIdeaStore


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MONITOR_DB = ROOT / "workspace" / "data_quality_monitor.sqlite3"
LOGGER = logging.getLogger(__name__)
NIGHTLY_REVIEW_HOUR = 2
NIGHTLY_REVIEW_MINUTE = 30
MONITOR_MIN_INTERVAL_SECONDS = 2 * 60 * 60
MONITOR_MAX_INTERVAL_SECONDS = 4 * 60 * 60


class NightlyImprovementWorker:
    def __init__(
        self,
        idea_store: DevelopmentIdeaStore,
        reviewer: Callable[[list[dict]], Awaitable[dict]],
    ):
        self.idea_store = idea_store
        self.reviewer = reviewer
        self._stop_event = asyncio.Event()
        self.running = False

    async def run_once(self, run_date: str | None = None) -> dict:
        date_key = run_date or datetime.now().astimezone().date().isoformat()
        existing = self.idea_store.review_for_date(date_key)
        if existing and existing["status"] in {"COMPLETED", "SKIPPED"}:
            return {"status": "already_reviewed", "runDate": date_key}

        ideas = self.idea_store.open_ideas()
        if not ideas:
            self.idea_store.record_review(
                date_key,
                "SKIPPED",
                "İncelenecek açık geliştirme fikri bulunmadığı için bu oturum atlandı.",
            )
            return {"status": "skipped", "runDate": date_key}

        try:
            result = await self.reviewer(ideas)
            report = str(result.get("report", "")).strip()
            model_name = result.get("model")
            if not report:
                raise RuntimeError("Nightly reviewer returned an empty report")
            self.idea_store.record_review(
                date_key,
                "COMPLETED",
                report,
                model_name,
                [idea["id"] for idea in ideas],
            )
            return {
                "status": "completed",
                "runDate": date_key,
                "ideaCount": len(ideas),
                "model": model_name,
            }
        except Exception as error:
            LOGGER.exception("Nightly improvement review failed")
            self.idea_store.record_review(
                date_key,
                "FAILED",
                f"Değerlendirme tamamlanamadı: {type(error).__name__}",
                idea_ids=[idea["id"] for idea in ideas],
            )
            return {"status": "failed", "runDate": date_key}

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                delay = self._seconds_until_next_run()
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    try:
                        await self.run_once()
                    except Exception:
                        LOGGER.exception("Nightly improvement worker failed")
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()

    @staticmethod
    def _seconds_until_next_run(now: datetime | None = None) -> float:
        current = now or datetime.now().astimezone()
        scheduled = current.replace(
            hour=NIGHTLY_REVIEW_HOUR,
            minute=NIGHTLY_REVIEW_MINUTE,
            second=0,
            microsecond=0,
        )
        if current >= scheduled:
            scheduled += timedelta(days=1)
        return max(0.0, (scheduled - current).total_seconds())


class DataQualityMonitorStore:
    def __init__(
        self,
        db_path: Path | str | None = None,
        rng: random.Random | None = None,
    ):
        self.db_path = Path(db_path) if db_path else DEFAULT_MONITOR_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.rng = rng or random.Random()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        next_check_at REAL NOT NULL,
                        last_check_at REAL,
                        last_status TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_findings (
                        fingerprint TEXT PRIMARY KEY,
                        category TEXT NOT NULL,
                        detail_json TEXT NOT NULL,
                        active INTEGER NOT NULL,
                        notification_sent INTEGER NOT NULL DEFAULT 0,
                        first_seen_at REAL NOT NULL,
                        last_seen_at REAL NOT NULL,
                        last_notified_at REAL
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO monitor_state (id, next_check_at)
                    VALUES (1, ?)
                    """,
                    (next_daytime_check(self.rng).timestamp(),),
                )

    def next_check_at(self) -> float:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT next_check_at FROM monitor_state WHERE id = 1"
            ).fetchone()
        return float(row[0])

    def claim_due_check(self, now: float, next_check_at: float) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT next_check_at FROM monitor_state WHERE id = 1"
                ).fetchone()
                if row is None or float(row[0]) > now:
                    connection.commit()
                    return False
                connection.execute(
                    "UPDATE monitor_state SET next_check_at = ? WHERE id = 1",
                    (next_check_at,),
                )
                connection.commit()
                return True
            except Exception:
                connection.rollback()
                raise

    def sync_findings(self, findings: list[dict], now: float | None = None) -> list[dict]:
        occurred_at = now or time.time()
        current = {finding["fingerprint"]: finding for finding in findings}
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                active_rows = connection.execute(
                    "SELECT fingerprint FROM monitor_findings WHERE active = 1"
                ).fetchall()
                for row in active_rows:
                    if row["fingerprint"] not in current:
                        connection.execute(
                            """
                            UPDATE monitor_findings
                            SET active = 0, notification_sent = 0
                            WHERE fingerprint = ?
                            """,
                            (row["fingerprint"],),
                        )

                for fingerprint, finding in current.items():
                    existing = connection.execute(
                        """
                        SELECT active FROM monitor_findings WHERE fingerprint = ?
                        """,
                        (fingerprint,),
                    ).fetchone()
                    detail_json = json.dumps(
                        finding["detail"],
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    if existing:
                        reactivated = not bool(existing["active"])
                        connection.execute(
                            """
                            UPDATE monitor_findings
                            SET category = ?, detail_json = ?, active = 1,
                                notification_sent = CASE WHEN ? THEN 0
                                    ELSE notification_sent END,
                                first_seen_at = CASE WHEN ? THEN ?
                                    ELSE first_seen_at END,
                                last_seen_at = ?
                            WHERE fingerprint = ?
                            """,
                            (
                                finding["category"],
                                detail_json,
                                int(reactivated),
                                int(reactivated),
                                occurred_at,
                                occurred_at,
                                fingerprint,
                            ),
                        )
                    else:
                        connection.execute(
                            """
                            INSERT INTO monitor_findings (
                                fingerprint, category, detail_json, active,
                                notification_sent, first_seen_at, last_seen_at
                            ) VALUES (?, ?, ?, 1, 0, ?, ?)
                            """,
                            (
                                fingerprint,
                                finding["category"],
                                detail_json,
                                occurred_at,
                                occurred_at,
                            ),
                        )

                pending = connection.execute(
                    """
                    SELECT fingerprint, category, detail_json
                    FROM monitor_findings
                    WHERE active = 1 AND notification_sent = 0
                    ORDER BY first_seen_at
                    """
                ).fetchall()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return [
            {
                "fingerprint": row["fingerprint"],
                "category": row["category"],
                "detail": json.loads(row["detail_json"]),
            }
            for row in pending
        ]

    def mark_notified(self, fingerprints: list[str], now: float | None = None) -> None:
        if not fingerprints:
            return
        notified_at = now or time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executemany(
                    """
                    UPDATE monitor_findings
                    SET notification_sent = 1, last_notified_at = ?
                    WHERE fingerprint = ? AND active = 1
                    """,
                    ((notified_at, fingerprint) for fingerprint in fingerprints),
                )

    def mark_check(self, status: str, checked_at: float | None = None) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE monitor_state
                    SET last_check_at = ?, last_status = ?
                    WHERE id = 1
                    """,
                    (checked_at or time.time(), status),
                )

    def status(self) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            state = connection.execute(
                """
                SELECT next_check_at, last_check_at, last_status
                FROM monitor_state WHERE id = 1
                """
            ).fetchone()
            active_count = connection.execute(
                "SELECT COUNT(*) FROM monitor_findings WHERE active = 1"
            ).fetchone()[0]
        return {
            "nextCheckAt": (
                datetime.fromtimestamp(state["next_check_at"]).astimezone().isoformat()
                if state
                else None
            ),
            "lastCheckAt": (
                datetime.fromtimestamp(state["last_check_at"]).astimezone().isoformat()
                if state and state["last_check_at"]
                else None
            ),
            "lastStatus": state["last_status"] if state else None,
            "activeFindingCount": int(active_count),
        }


class ProactiveDataQualityMonitor:
    def __init__(
        self,
        gas_client,
        notify_upper_mind: Callable[[str, str], Awaitable[dict]],
        store: DataQualityMonitorStore | None = None,
    ):
        self.gas = gas_client
        self.notify_upper_mind = notify_upper_mind
        self.store = store or DataQualityMonitorStore()
        self._stop_event = asyncio.Event()
        self.running = False

    async def run_once(self) -> dict:
        result = await self.gas.call("procurement_quality_summary")
        findings = detect_procurement_data_quality_findings(result)
        pending = self.store.sync_findings(findings)
        if pending:
            notification = await self.notify_upper_mind(
                "data_quality_review",
                "PROCUREMENT_DATA",
            )
            if notification.get("sent") is True:
                self.store.mark_notified(
                    [finding["fingerprint"] for finding in pending]
                )
        else:
            notification = {"sent": False, "reason": "no_new_findings"}

        self.store.mark_check("findings" if findings else "clean")
        return {
            "status": "findings" if findings else "clean",
            "findingCount": len(findings),
            "notification": notification,
        }

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                delay = max(0.0, self.store.next_check_at() - time.time())
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                    continue
                except asyncio.TimeoutError:
                    pass

                next_at = next_daytime_check().timestamp()
                if not self.store.claim_due_check(time.time(), next_at):
                    continue
                try:
                    await self.run_once()
                except Exception:
                    LOGGER.exception("Proactive data-quality check failed")
                    self.store.mark_check("failed")
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()

    def status(self) -> dict:
        return {"running": self.running, **self.store.status()}


def detect_procurement_data_quality_findings(result: dict) -> list[dict]:
    groups = result.get("latestByDateType") if isinstance(result, dict) else None
    if not isinstance(groups, dict):
        raise ValueError("procurement_get_latest returned an invalid result")

    labels = {
        "request": "TALEP TARİHİ",
        "delivery": "İRSALİYE TARİHİ",
        "invoice": "FATURA TARİHİ",
    }
    findings = []
    for date_type, label in labels.items():
        group = groups.get(date_type)
        if not isinstance(group, dict) or group.get("available") is False:
            continue
        for field, category, issue in (
            ("futureDateRecordCount", "future_date", "gelecek_tarihli_kayit"),
            ("invalidDateCount", "invalid_date", "gecersiz_tarih"),
        ):
            count = group.get(field, 0)
            if isinstance(count, bool) or not isinstance(count, (int, float)):
                raise ValueError(f"{date_type}.{field} is not numeric")
            if count <= 0:
                continue
            findings.append(
                {
                    "fingerprint": f"{date_type}:{category}",
                    "category": category,
                    "detail": {
                        "dateColumn": label,
                        "issue": issue,
                        "count": int(count),
                    },
                }
            )
    return findings


def next_daytime_check(
    rng: random.Random | None = None,
    now: datetime | None = None,
) -> datetime:
    source = rng or random.Random()
    current = now or datetime.now().astimezone()
    candidate = current + timedelta(
        seconds=source.randint(
            MONITOR_MIN_INTERVAL_SECONDS,
            MONITOR_MAX_INTERVAL_SECONDS,
        )
    )
    if candidate.hour < 9:
        candidate = datetime.combine(
            candidate.date(),
            local_time(9, source.randint(0, 59)),
            tzinfo=candidate.tzinfo,
        )
    elif candidate.hour >= 18:
        next_day = candidate.date() + timedelta(days=1)
        candidate = datetime.combine(
            next_day,
            local_time(9, source.randint(0, 59)),
            tzinfo=candidate.tzinfo,
        )
    return candidate

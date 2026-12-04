"""Tek şema: tüm tablolar `IF NOT EXISTS` ile kurulur (migration dosyası yok).

Şema değişince buradaki CREATE'i düzenle. Mevcut tabloya sütun eklemek için
CREATE TABLE IF NOT EXISTS yetmez: geliştirme DB'sinde elle ALTER TABLE çalıştır.
"""
from pathlib import Path

from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import connect_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS work_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'running', 'waiting_approval', 'completed', 'failed', 'cancelled')
    ),
    priority INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    available_at REAL NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    lease_owner TEXT,
    lease_until REAL,
    idempotency_key TEXT UNIQUE,
    approval_required INTEGER NOT NULL DEFAULT 0 CHECK (approval_required IN (0, 1)),
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    result_json TEXT,
    error_code TEXT
);

CREATE INDEX IF NOT EXISTS work_items_ready_idx
    ON work_items(status, priority, available_at, created_at);
CREATE INDEX IF NOT EXISTS work_items_lease_idx
    ON work_items(status, lease_until);

CREATE TABLE IF NOT EXISTS source_contexts (
    spreadsheet_id TEXT PRIMARY KEY,
    context_json TEXT NOT NULL,
    context_text TEXT NOT NULL,
    modified_at TEXT,
    context_fingerprint TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sheet_tab_profiles (
    spreadsheet_id TEXT NOT NULL,
    sheet_id TEXT NOT NULL,
    sheet_name TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    context_text TEXT NOT NULL,
    structural_fingerprint TEXT NOT NULL,
    quality_fingerprint TEXT NOT NULL,
    sampled_rows INTEGER NOT NULL,
    blank_rows INTEGER NOT NULL,
    column_count INTEGER NOT NULL,
    headers_complete INTEGER NOT NULL,
    updated_at REAL NOT NULL,
    profile_fingerprint TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (spreadsheet_id, sheet_id)
);

CREATE TABLE IF NOT EXISTS sheet_column_profiles (
    spreadsheet_id TEXT NOT NULL,
    sheet_id TEXT NOT NULL,
    column_index INTEGER NOT NULL,
    header TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    context_text TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (spreadsheet_id, sheet_id, column_index)
);

CREATE TABLE IF NOT EXISTS sheet_context_findings (
    fingerprint TEXT PRIMARY KEY,
    spreadsheet_id TEXT NOT NULL,
    sheet_id TEXT NOT NULL,
    sheet_name TEXT NOT NULL,
    category TEXT NOT NULL,
    details_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN'
        CHECK (status IN ('OPEN', 'RESOLVED', 'DISMISSED')),
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sheet_context_findings_status
    ON sheet_context_findings(status, updated_at);

CREATE TABLE IF NOT EXISTS drive_inventory_runs (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL
        CHECK (status IN ('RUNNING', 'COMPLETED', 'COMPLETED_WITH_GAPS', 'FAILED')),
    shared_drives_json TEXT NOT NULL DEFAULT '[]',
    shared_drives_page_token TEXT,
    shared_drives_loaded INTEGER NOT NULL DEFAULT 0
        CHECK (shared_drives_loaded IN (0, 1)),
    scope_index INTEGER NOT NULL DEFAULT 0,
    page_token TEXT,
    scope_incomplete INTEGER NOT NULL DEFAULT 0
        CHECK (scope_incomplete IN (0, 1)),
    files_seen INTEGER NOT NULL DEFAULT 0,
    pages_scanned INTEGER NOT NULL DEFAULT 0,
    incomplete_scopes INTEGER NOT NULL DEFAULT 0,
    error_type TEXT,
    retry_at REAL,
    started_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    completed_at REAL
);

CREATE TABLE IF NOT EXISTS drive_inventory_files (
    file_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    drive_id TEXT,
    parent_ids_json TEXT NOT NULL DEFAULT '[]',
    modified_at TEXT,
    web_view_link TEXT,
    size_bytes INTEGER,
    context_json TEXT NOT NULL,
    context_text TEXT NOT NULL,
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    last_seen_run_id TEXT NOT NULL,
    present INTEGER NOT NULL DEFAULT 1
        CHECK (present IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_drive_inventory_files_name
    ON drive_inventory_files(name COLLATE NOCASE);

CREATE INDEX IF NOT EXISTS idx_drive_inventory_files_type
    ON drive_inventory_files(mime_type, last_seen_at);


CREATE TABLE IF NOT EXISTS sheet_ai_context_notes (
    spreadsheet_id TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('source', 'tab')),
    sheet_id TEXT NOT NULL DEFAULT '',
    profile_fingerprint TEXT NOT NULL,
    note_json TEXT NOT NULL,
    note_text TEXT NOT NULL,
    confidence REAL NOT NULL
        CHECK (confidence >= 0 AND confidence <= 1),
    priority TEXT NOT NULL
        CHECK (priority IN ('low', 'review', 'high')),
    context_char_budget INTEGER NOT NULL
        CHECK (context_char_budget BETWEEN 200 AND 2400),
    review_after_days INTEGER NOT NULL
        CHECK (review_after_days BETWEEN 1 AND 90),
    model_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'CURRENT'
        CHECK (status IN ('CURRENT', 'STALE')),
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    next_review_at REAL NOT NULL,
    PRIMARY KEY (spreadsheet_id, scope, sheet_id)
);

CREATE INDEX IF NOT EXISTS idx_sheet_ai_context_notes_review
    ON sheet_ai_context_notes(status, next_review_at);

CREATE TABLE IF NOT EXISTS sheet_tab_access_observations (
    spreadsheet_id TEXT NOT NULL,
    sheet_id TEXT NOT NULL,
    sheet_name TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'unknown'
        CHECK (visibility IN ('visible', 'hidden', 'unknown')),
    protection_count INTEGER,
    access_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (access_status IN ('accessible', 'inaccessible', 'unknown')),
    error_type TEXT,
    cause_hint TEXT,
    observed_at REAL NOT NULL,
    PRIMARY KEY (spreadsheet_id, sheet_id)
);

CREATE TABLE IF NOT EXISTS nightly_discovery_strategies (
    run_date TEXT PRIMARY KEY,
    strategy_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    decision_source TEXT NOT NULL
        CHECK (decision_source IN ('ai', 'local_fallback')),
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS discovery_strategies (
    strategy_key TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('manual', 'nightly')),
    run_date TEXT NOT NULL,
    strategy_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    decision_source TEXT NOT NULL
        CHECK (decision_source IN ('ai', 'local_fallback')),
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_discovery_strategies_recent
ON discovery_strategies (purpose, run_date DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS operation_events (
    event_id TEXT PRIMARY KEY,
    occurred_at REAL NOT NULL,
    component TEXT NOT NULL,
    operation TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('started', 'succeeded', 'failed', 'stopped')
    ),
    duration_ms INTEGER,
    error_type TEXT,
    error_code TEXT,
    http_status INTEGER,
    correlation_id TEXT,
    resource_id TEXT,
    mode TEXT,
    run_id TEXT,
    attempt_no INTEGER,
    provider TEXT,
    model_name TEXT,
    retry_decision TEXT,
    notification_status TEXT,
    source_key TEXT,
    metadata_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_operation_events_recent
    ON operation_events (occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_operation_events_status_recent
    ON operation_events (status, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_operation_events_correlation
    ON operation_events (correlation_id, occurred_at);


CREATE INDEX IF NOT EXISTS idx_operation_events_mode_run
    ON operation_events (mode, run_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_operation_events_component_operation
    ON operation_events (component, operation, occurred_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_operation_events_source_key
    ON operation_events (source_key)
    WHERE source_key IS NOT NULL;


CREATE TABLE IF NOT EXISTS operation_imports (
    import_key TEXT PRIMARY KEY,
    completed_at REAL NOT NULL,
    imported_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS api_response_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at REAL NOT NULL,
    component TEXT NOT NULL CHECK (component = 'gas'),
    operation TEXT NOT NULL,
    request_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
    duration_ms INTEGER,
    http_status INTEGER,
    error_type TEXT,
    error_code TEXT,
    request_json TEXT,
    response_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_api_response_logs_time
    ON api_response_logs (occurred_at DESC);

CREATE INDEX IF NOT EXISTS idx_api_response_logs_operation
    ON api_response_logs (operation, occurred_at DESC);

"""


def ensure_schema(path: str | Path = DATABASE_PATH) -> None:
    connection = connect_db(path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
    finally:
        connection.close()

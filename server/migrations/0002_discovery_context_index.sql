CREATE TABLE source_contexts (
    spreadsheet_id TEXT PRIMARY KEY,
    context_json TEXT NOT NULL,
    context_text TEXT NOT NULL,
    modified_at TEXT,
    context_fingerprint TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE sheet_tab_profiles (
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
    PRIMARY KEY (spreadsheet_id, sheet_id)
);

CREATE TABLE sheet_column_profiles (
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

CREATE TABLE sheet_context_findings (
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

CREATE INDEX idx_sheet_context_findings_status
    ON sheet_context_findings(status, updated_at);

CREATE TABLE drive_inventory_runs (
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

CREATE TABLE drive_inventory_files (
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

CREATE INDEX idx_drive_inventory_files_name
    ON drive_inventory_files(name COLLATE NOCASE);

CREATE INDEX idx_drive_inventory_files_type
    ON drive_inventory_files(mime_type, last_seen_at);

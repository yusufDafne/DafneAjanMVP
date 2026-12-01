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

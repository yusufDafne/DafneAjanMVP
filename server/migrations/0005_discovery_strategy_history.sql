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

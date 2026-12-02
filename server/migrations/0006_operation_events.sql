CREATE TABLE operation_events (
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
    resource_id TEXT
);

CREATE INDEX idx_operation_events_recent
    ON operation_events (occurred_at DESC);
CREATE INDEX idx_operation_events_status_recent
    ON operation_events (status, occurred_at DESC);
CREATE INDEX idx_operation_events_correlation
    ON operation_events (correlation_id, occurred_at);

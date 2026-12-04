CREATE TABLE api_response_logs (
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

CREATE INDEX idx_api_response_logs_time
    ON api_response_logs (occurred_at DESC);

CREATE INDEX idx_api_response_logs_operation
    ON api_response_logs (operation, occurred_at DESC);

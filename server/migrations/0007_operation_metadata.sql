ALTER TABLE operation_events ADD COLUMN mode TEXT;
ALTER TABLE operation_events ADD COLUMN run_id TEXT;
ALTER TABLE operation_events ADD COLUMN attempt_no INTEGER;
ALTER TABLE operation_events ADD COLUMN provider TEXT;
ALTER TABLE operation_events ADD COLUMN model_name TEXT;
ALTER TABLE operation_events ADD COLUMN retry_decision TEXT;
ALTER TABLE operation_events ADD COLUMN notification_status TEXT;
ALTER TABLE operation_events ADD COLUMN source_key TEXT;

CREATE INDEX idx_operation_events_mode_run
    ON operation_events (mode, run_id, occurred_at);
CREATE INDEX idx_operation_events_component_operation
    ON operation_events (component, operation, occurred_at);
CREATE UNIQUE INDEX idx_operation_events_source_key
    ON operation_events (source_key)
    WHERE source_key IS NOT NULL;

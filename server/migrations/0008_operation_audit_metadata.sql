ALTER TABLE operation_events ADD COLUMN metadata_json TEXT;

CREATE TABLE operation_imports (
    import_key TEXT PRIMARY KEY,
    completed_at REAL NOT NULL,
    imported_count INTEGER NOT NULL
);

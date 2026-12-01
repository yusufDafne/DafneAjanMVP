ALTER TABLE sheet_tab_profiles
    ADD COLUMN profile_fingerprint TEXT NOT NULL DEFAULT '';

CREATE TABLE sheet_ai_context_notes (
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

CREATE INDEX idx_sheet_ai_context_notes_review
    ON sheet_ai_context_notes(status, next_review_at);

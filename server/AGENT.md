# Server working notes

This guide covers the Python/API application. Read the repository-level
[AGENT.md](../AGENT.md) for shared safety and project decisions.

## Structure

- `src/nora/api/`: FastAPI application, route dependencies, schemas, and routes.
- `src/nora/modules/`: administration, conversations, contacts, mail, monitoring,
  planning, and work domain behavior.
- `src/nora/modules/monitoring/autonomous_discovery.py` coordinates allowlisted
  Sheet scans, while `sheet_discovery.py` persists snapshots, event leases,
  adaptive cadence, findings, and nightly quota usage in the shared database.
- `src/nora/adapters/`: Google Apps Script and Anthropic Claude integrations.
- `src/nora/platform/`: configuration, authentication context, SQLite
  connections/schema, and the persistent work queue.
- `src/nora/web/static/`: browser interface and its [AGENT.md](src/nora/web/static/AGENT.md).
- Schema: `nora/platform/database/schema.py` (single idempotent CREATE script; the `server/migrations/` directory was removed 2026-12-04).
- `install_startup_task.ps1`: registers the Windows API startup task.

The package root is `src/nora`; launch the API as
`uvicorn nora.api.app:app --app-dir src`. Run the separately scalable worker
with `python -m nora.worker`.

## Data and access rules

- Resolve workspace, database, static assets, directives, and GAS paths through
  `nora.platform.config`; do not recreate paths from a module's `__file__`.
- The default SQLite file is `workspace/nora.sqlite3`. Store test databases in
  temporary directories; never access or modify live workspace data in tests.
- All production stores share the configured `DATABASE_PATH` (override:
  `NORA_DATABASE_PATH`). Do not create module-specific `*.sqlite3` files.
  Legacy files were consolidated on 2026-11-30; any future data movement needs
  an explicit migration and verification before deleting its source.
- `workspace/agentic_reviews/` is the sole source of truth for development ideas.
  Store one idea per `YYYY-MM-DD-NN-review.md`; increment the sequence within
  each local day and keep the idea status and evaluation in that same file. Do
  not persist idea records or review reports in SQLite. The admin
  `/api/v1/review-plan-feed` reads those files alongside proposals in
  `workspace/agentic_plans/` and Sheet-discovery plans. Plans are not execution
  approvals. `workspace/escalations/` is an active
  ticket queue written by the GAS bridge and read by the admin API; do not
  remove these directories just because they are empty.
- Admin routes use `nora.api.dependencies.require_admin`, which checks the
  transport peer IP and never trusts forwarded headers.
- Keep personal content, secrets, and raw external-service errors out of logs.
- `operation_events` is the privacy-safe operational history: store lifecycle
  status, timing, safe error class/code, and opaque correlation IDs only. Never
  add request/response payloads, prompts, mail content, or raw exception text.
- 2026-12-04 operator decision (temporary, until the sensitive-data review):
  full Claude/Gemini request and response bodies are stored in `ai_exchanges`
  (system prompt + tools deduplicated in `prompt_blobs`), GAS request (without
  `secret`) and response in `api_response_logs`, and mail/chat content stays in
  its own tables. `operation_events` itself still carries no payloads, but mail
  reply-generation failures store a short `error_message` in `metadata_json`.
  No retention is applied yet; restore redaction/retention and admin-only access
  controls before sharing the database or widening admin access. Admins read runs
  through `/admin/runs` and `/admin/runs/{id}/exchanges`.
- `agent_runs` is the central run ledger (queue jobs, nightly review, sheet
  discovery loop). Background work (queue jobs, nightly review, discovery) is
  Gemini-only via `nora.platform.ai_preference`; it never falls back to Claude.
  `DiscoverySessionScheduler` enqueues idea/index jobs while maintenance or
  off-hours modes allow it. After a completed index job it also enqueues `knowledge_quality`
  (`monitoring/note_quality.py`): metadata-only check of admin notes/descriptions
  against tab names and headers; suspicious notes become `quality_finding` notes
  (never auto-edited), shown in the admin memory card, no AI calls. GAS request metadata is logged by `doPost` into the
  `GAS_Log` sheet (script property `GAS_LOG_SPREADSHEET_ID`), read only through
  `system.logs.read` with `GAS_LOG_SECRET_KEY`.
- `knowledge_analysis` (enqueued like `knowledge_quality` after a completed index job, max 4/day, <=12 GAS calls per run) runs the GAS analysis scripts (`monitoring/analysis_scripts.py`): the script is chosen from the stored tab profile (date series -> `matrix_summary`, else >=1000-row tables -> `long_table_summary`), the result is stored as an `analysis:<script>:<sheetId>` system note (skipped while file `modifiedAt` and script version are unchanged) and surfaces to chat as `measuredFacts` one-liners. No raw cells, no AI calls. Idea generation receives `gasCapabilities` (script catalog + coverage counts from `capability_coverage`) and the `gas:*` signals through `build_idea_discovery_context`; counts and catalog text only.
- Admin sheet discovery (`sheet_template_index`) skips a source when the file `modifiedAt`,
  the tab signature and stored profiles are unchanged (same rule as the nightly loop);
  `fullRefresh` (admin checkbox / `full_refresh=true`) forces a full re-profile. Profile
  calls are planned as row blocks x column strips (`_profile_plan`): at most
  `GAS_PROFILE_BATCH_ROWS` rows (default 2500, max 5000) per call and rows x columns <=
  250,000 cells (GAS `PROFILE_BATCH_MAX_CELLS` must match), up to 2,000 columns per tab.
  Consecutive date-header columns (>= 7) collapse into one `tarih sütunları` series
  column (first/last date, count, last filled day) by header pattern, not sheet name; a
  profile never stores more than 100 columns. Deploy GAS before Python when limits change.
  Incremental profile: a changed source whose tab only gained rows (same columns/headers, no
  date series, last full read < 7 days) reads just the new rows and merges them into the stored
  profile (`merge_profile_increment`); anything else, or admin `fullRefresh`, reads fully.
  The profile also stores `fullProfiledAt` and `growth` (not part of the profile fingerprint).
- Never run deployment, external writes, or code execution without explicit
  operator approval.
- Gmail polling remains 24/7 at its existing randomized interval, but inbound
  mail processing is limited to 08:30–19:00 in the server's local timezone and
  pauses during maintenance. Only internal senders receive one deferral
  acknowledgement. Automatic replies fetch only the queued Gmail `threadId`;
  at most 8 preceding messages and 12,000 combined body/context characters are
  provided to the model, with the current message included once. If history is
  empty or unavailable, continue with the current message and record the
  outcome. Internal bodies are stored in SQLite for 90 days and then erased;
  never copy raw bodies or thread content to audit/logs or agentic plans.
  Process internal requests through existing chat tools as a non-admin user;
  preserve the registered-source allowlist and its read-only access for normal
  users, including Yusuf. Reply in the original thread; reply-all is automatic
  only when current headers and thread participants verify an entirely
  permitted internal recipient set and exclude Nora's own addresses. Otherwise
  leave the message for review. External mail stays on the admin review path
  and its body is not stored. Capability gaps create bounded, privacy-safe
  plans in `workspace/agentic_plans/`; a plan is not execution approval.
- Background discovery runs from 19:00–07:00 local time or while admin
  maintenance mode is active. It only reads sources currently registered in
  SQLite and checks access before every GAS call. Its per-night limits are 20
  sources, 3 scans per cycle, 10 model calls, and 50,000 estimated tokens.
- Discovery keeps row hashes and aggregate counts locally, not raw row values.
  Claude receives schema/change summaries and compact, aggregate-profile-based
  source/tab/selected-column context reviews only; raw cell values are never sent. Admin runs
  can disable AI review, and nightly review runs only when a profile changes or
  a stored note reaches its review date. AI notes are fingerprinted, bounded,
  and treated as untrusted hints. Sheet-discovery mini plans are written to the
  repository-root `AgentPlans/`; leave those individual files visible and
  untracked. The admin `/api/v1/review-plan-feed` also exposes these pending
  plans and the applied history file with source/status labels. After a plan is
  implemented and verified, append its full contents to
  `AgentPlans/UygulananPlanlar.md`, then remove the individual file. The
  combined history is eligible for normal commits. The discovery worker does
  not modify source code.

## Validation

From the repository root, install the package with `pip install -r requirements.txt`.
Run unit tests with `python -m unittest discover -s tests -t .`; run focused
tests with `python -m unittest tests.work.test_work_queue` or
`python -m unittest tests.monitoring.test_sheet_discovery`.
Do not start, stop, or restart an existing server process during development.

## Local live testing (operator-approved 2026-12-04)

- The agent may start/stop the local API and worker for live tests with
  `server/start_agent.ps1 all` / `stop_agent.ps1 all` (scheduled tasks; the API
  listens on port 7000, not the `.env` PORT). Restart both after code changes.
- Live discovery/idea tests: enable maintenance via `MaintenanceStore.set_manual`
  plus `set_mode("idea"|"discovery", True)`, watch `agent_runs` / `ai_exchanges`
  in `workspace/nora.sqlite3`, then turn everything off again. Always restore
  maintenance mode when the test ends.
- Background AI entry points in `agent_engine.py` must call
  `ensure_ai_available()`, not `ensure_claude_available()` (the latter made
  discovery fall back to `local_fallback` whenever Claude was disabled). Only
  mail drafting keeps the Claude requirement.
- `AIModelRouter.has_enabled_gemini_models` looks at the selected model list,
  not the `enabled` flag in `ai_provider_settings`; clear the list to turn
  Gemini off for background work.
- Tests must not depend on `.env` secrets (the GAS log lookup is disabled in
  `tests/integrations/test_gas_contract.py` via a patch).

## Knowledge notes and depth layers (Stage 3)

- `knowledge_notes` (`modules/monitoring/knowledge_notes.py`) holds free-form notes:
  `subject_type`/`subject_id`, free `kind`, `payload_json`, `origin` admin|ai|system.
  A new note of the same subject/kind/origin links to the previous via `supersedes_id`.
- Depth is computed, not stored: 0 registered source, 1 tab profiles, 2 column
  profiles, 3 AI context notes, 4 `relationships` AI note. `knowledge_deepen`
  queue jobs (scheduled by `DiscoverySessionScheduler`, max 6/day, 30 min gap)
  take one source from level 3, or refresh a level-4 note older than 7 days or
  older than the newest admin hint.
- Admins feed hints with `POST /admin/hints` (`spreadsheetId`, `text`, optional
  `tab`); hints reach both the context review prompt and the relationship
  analysis as trusted `adminHints`. `GET /admin/knowledge?spreadsheetId=` lists
  notes and the current depth.
- Discovery failures are logged to `operation_events` as `discovery.ai_review` /
  `discovery.source_index` with a short `error_message` in `metadata_json`.

## Discovery session schedule and data growth (2026-12-04)

- `DiscoverySessionScheduler` (`modules/planning/discovery_session.py`) enqueues
  while maintenance (manual + `idea`/`discovery` modes) or the 19:00-07:00
  off-hours window allows it. Minimum gaps / daily caps: `idea_generation`
  5 min / 12, `sheet_template_index` 2 h / 4, `knowledge_deepen` 30 min / 6.
  The gap is a minimum; a reached daily cap stops enqueueing. One worker runs
  jobs in sequence. `AutonomousSheetDiscoveryWorker` is a separate loop with its
  own budget (`NORA_DISCOVERY_MAX_AI_CALLS`=60, `..._ESTIMATED_TOKENS`=300000).
- Known gap (Ponytail #6): off-hours also starts discovery without maintenance
  mode. Turning maintenance off does not stop the night window.
- Growth: no retention anywhere. `ai_exchanges` grows fastest (tool loops resend
  the whole conversation, ~1 MB per mail), then `api_response_logs`. `GAS_Log`
  sheet keeps at most 5000 rows (oldest 1000 are dropped at the cap). Measure
  table sizes before widening any schedule.
- Open review items live in `docs/ponytail_review_2026-12-04.md` (not applied
  yet; item 1 = anonymous callers can write `GAS_Log` rows).
- Staged plan status: stages 0-3 done and committed; stage 4 (chat/mail queries
  over `knowledge_notes`) and stage 5 (MVP trial; migrations already removed)
  pending. `Puantaj ana veri` stays at depth 0; check `discovery.source_index`
  events for the cause.


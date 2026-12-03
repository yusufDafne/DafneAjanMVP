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
  connections/migrations, and the persistent work queue.
- `src/nora/web/static/`: browser interface and its [AGENT.md](src/nora/web/static/AGENT.md).
- `migrations/`: versioned SQL schema changes.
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

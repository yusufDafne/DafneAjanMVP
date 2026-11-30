# Server working notes

This guide covers the Python/API application. Read the repository-level
[AGENT.md](../AGENT.md) for shared safety and project decisions.

## Structure

- `src/nora/api/`: FastAPI application, route dependencies, schemas, and routes.
- `src/nora/modules/`: administration, conversations, contacts, mail, monitoring,
  planning, and work domain behavior.
- `src/nora/adapters/`: Google Apps Script and Gemini integrations.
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
- `workspace/agentic_reviews/` and `workspace/agentic_plans/` are active
  nightly-worker outputs. `workspace/escalations/` is an active ticket queue
  written by the GAS bridge and read by the admin API; do not remove these
  directories just because they are empty.
- Admin routes use `nora.api.dependencies.require_admin`, which checks the
  transport peer IP and never trusts forwarded headers.
- Keep personal content, secrets, and raw external-service errors out of logs.
- Never run deployment, external writes, or code execution without explicit
  operator approval.

## Validation

From the repository root, install the package with `pip install -r requirements.txt`.
Run unit tests with `python -m unittest discover -s tests -t .`; run focused
tests with `python -m unittest tests.test_work_queue`.
Do not start, stop, or restart an existing server process during development.

# RowEcho usage guide

This guide covers the local dashboard, CLI, agent workflow, security boundaries and tests. Return to the [project overview](../README.md) for the quick start.

## Quick start

With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed and Python 3.10+ available, install directly from GitHub in one command (not PyPI):

```sh
uv tool install 'rowecho[postgres] @ git+https://github.com/N-NeelPatel/rowecho.git'
```

Launch `rowecho ui`, then select **Try checkout demo**. No PostgreSQL instance needed for the demo.

Alternatively, clone and run the dependency-free demo with Python 3.10+:

```sh
git clone https://github.com/N-NeelPatel/rowecho.git
cd rowecho
python -m rowecho ui
```

The command starts an ephemeral localhost-only HTTP server and prints the URL, opening your browser if available. Click **Try checkout demo** to see an end-to-end synthetic HTTP request and before/after diff without PostgreSQL. Stop the server with Ctrl+C. Use `--no-open` if you prefer opening the printed URL yourself.

For a real local PostgreSQL-backed application, install the optional dependency once:

```sh
python -m venv .venv
source .venv/bin/activate
pip install -e '.[postgres]'
rowecho ui
```

1. Enter the isolated local test database DSN and confirm local-dev use.
2. Find and select up to 10 primary-key tables. All values are redacted unless you opt to reveal a column.
3. Enter an HTTP method, a loopback URL with explicit port (1024–65535), and optional JSON body. Capture, then download standalone HTML or JSON.

The browser dashboard does not send commands or follow redirects. Only plain HTTP on IPv4 loopback is supported for target requests; the UI excludes its own port. Requests have a 16 KiB body, an aggregate 32 KiB response-header limit (including interim HTTP responses), and a 10-second deadline; response bodies are not retained. The UI caps each table at 1,000 rows and each report at 2 MiB. Credentials are only held in the form and transient API request, never written to disk, URLs, logs or reports. Clear the form or close the tab when done. Local host, origin and per-process request-token checks prevent cross-site browser requests. This is not a sandbox or production security boundary.

## CLI demo in 10 seconds

With Python 3.10+, no extra dependencies:

```sh
python -m rowecho demo --output demo.html
```

Open demo.html. A simulated checkout retry makes a real local HTTP request and writes an isolated SQLite fixture. It intentionally creates a duplicate payment; the report shows that explicit fixture assertion failing. No PostgreSQL, credentials, network access or setup needed for the demo beyond local loopback.

## Test a real local PostgreSQL-backed app

```sh
python -m venv .venv
source .venv/bin/activate
pip install -e '.[postgres]'
export ROWECHO_DSN='postgresql://localhost/my_test_database'
rowecho run --local-dev --table public.orders --table public.payments \
  --show public.orders.status --output checkout.html -- \
  curl --fail-with-body -sS -X POST http://127.0.0.1:8000/checkout
```

Use a read-only database role for capture, a disposable test database, and non-sensitive local request data. Only an explicitly supplied command runs; it executes with your own permissions, not in a sandbox. The tool doesn't collect command arguments, command output, credentials or raw primary keys in the reports. By default every cell is redacted; opt in to a non-sensitive column with `--show schema.table.column`. Column and table names are visible. Reports are private files with HTML and companion JSON. Both destination paths are checked before the command runs, and writes are exclusive. If a process creates one destination afterward, output can fail and a partial report may remain; no existing file is overwritten. Do not share sensitive data even if it appears in a local report.

`--fail-on-change` exits 1 on any detected row change, useful in a test for idempotency. The demo deliberately shows a failing business invariant; running demo itself exits 0 because report creation succeeded.

## For coding agents and CI

The same CLI works without interactive prompts. Use `--json` for one machine-readable JSON object on stdout (no HTML/JSON files generated):

```sh
rowecho demo --json
rowecho run --local-dev --table public.orders --max-rows 250 --json -- \
  curl --fail-with-body -sS -X POST http://127.0.0.1:8000/test-checkout
```

Set `ROWECHO_DSN` in the environment, never in logs or command arguments. Select a disposable local test database, not production. Exit 0 means capture succeeded; exit 1 means the command or requested change gate failed (the JSON report is still emitted); exit 2 means an error and stderr provides the message. The command may already have changed data, so do not retry blindly.

See [AGENTS.md](../AGENTS.md) for machine-readable flow and safety guidance, and [the RowEcho skill](../skills/rowecho/SKILL.md) for Codex or Claude Code. No extra agent-specific service is required. Finite floating-point cell values are emitted as JSON numbers; non-finite floats and exact PostgreSQL decimals use tagged objects.

## Boundaries

- Loopback PostgreSQL only. Explicit `--local-dev`, selected 1–10 small tables; default 1,000 rows/table, maximum 10,000. Exceeding cap fails rather than truncating.
- Primary keys required, including composite keys. No primary key: entire capture refuses. Snapshots use read-only repeatable-read transactions. Numerically equal PostgreSQL primary keys match regardless of decimal scale; JSON objects and scalar values are compared structurally. Schema/table changes out of scope.
- Only net row changes observed between two snapshots. Concurrent writes cannot be attributed; transient or asynchronously delayed effects may not appear. Wait for all work in the supplied command. No production database support.
- No database rollback, generic duplicate inference, network tracing or automated test generation yet.
- SQLite demo verifies actual HTTP and data flow; connecting to PostgreSQL requires psycopg and a real local server. The optional integration tests expect ROWECHO_TEST_DSN to refer to a disposable PostgreSQL database. Both the CLI and browser API capture were integration-tested with PostgreSQL 16.2.
- A command may fail or time out after making changes; no rollback is implied. Timeout produces no report; the command may already have changed data. After-capture or output failures warn that the command ran. A nonzero command return produces a report and exits 1 if capture succeeds.
- Early-stage software, MIT licensed. Use only on a disposable local development database.

Run tests: `python -m unittest discover -s tests -v`.

Optional browser smoke test: `pip install playwright && playwright install chromium && python tests/browser_smoke.py`.

<p align="center">
  <img src="docs/assets/rowecho-cover.svg" alt="RowEcho — see what your API actually did. Git diff for backend requests." width="960">
</p>

<p align="center">
  <a href="https://github.com/N-NeelPatel/rowecho/actions/workflows/ci.yml"><img src="https://github.com/N-NeelPatel/rowecho/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-ff90e8?labelColor=222222" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-f4a261?labelColor=222222" alt="Python 3.10 or newer">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#see-it-in-action">Demo</a> ·
  <a href="#use-it-with-coding-agents">Coding agents</a> ·
  <a href="docs/usage.md">Documentation</a> ·
  <a href="#contributing">Contribute</a>
</p>

**Git diff for backend requests.** A `200 OK` response tells you the request succeeded, but not what it changed. RowEcho compares selected PostgreSQL tables before and after a local action, then shows the inserts, updates and deletes as a visual, field-level diff or machine-readable JSON.

No account. No cloud service. No application instrumentation. Values redacted by default.

## Quick start

With [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.10+ available, install directly from GitHub (not PyPI):

```sh
uv tool install 'rowecho[postgres] @ git+https://github.com/N-NeelPatel/rowecho.git'
```

```sh
rowecho ui
```

Click **Try checkout demo**. The built-in demo needs no database server, API key or external service. If you don't have uv, see the [dependency-free clone and run instructions](docs/usage.md#quick-start).

## See it in action

<p align="center">
  <img src="docs/assets/rowecho-demo.gif" alt="Real RowEcho browser demo: checkout retry returns HTTP 200, showing a changed order, an extra payment and interactive diff filters." width="760">
</p>

A deliberately faulty synthetic checkout retry returns HTTP 200. Here's what actually happened:

| Table | Change | Detail |
| --- | --- | --- |
| `orders` | Updated | Status: `pending` → `paid` |
| `payments` | Inserted | A second payment for the same event |

The demo's explicit fixture assertion detects the duplicate payment. RowEcho shows what changed; it does not infer every possible business invariant in your own application.

## Why RowEcho?

- **Debug backend behavior**, not just response codes. Inspect row-level and field-level changes without adding instrumentation to your application.
- **Check idempotency.** Replay a test request or webhook and use `--fail-on-change` to catch unexpected additional changes.
- **Make verification visible.** Filter inserts, updates and deletes in a local dashboard; save standalone HTML or JSON for a reproducible bug report.
- **Give agents real evidence.** Let coding agents inspect machine-readable database changes rather than guessing what a request did.

## How it works

```text
  Before snapshot     →     Authorized local action     →     After snapshot
          │                                                         │
          └──────────────────── compare by primary key ────────────┘
                                  ↓
                       Visual diff / JSON report
```

Use a disposable local PostgreSQL test database. In the dashboard, connect with a read-only capture role, choose up to 10 primary-key tables, and run an HTTP request against your local test service. RowEcho compares the resulting net changes.

For automation, the CLI can wrap an explicitly supplied command:

```sh
export ROWECHO_DSN='postgresql://localhost/my_test_database'
rowecho run --local-dev --table public.orders --table public.payments \
  --show public.orders.status --output checkout.html -- \
  curl --fail-with-body -sS -X POST http://127.0.0.1:8000/checkout
```

This creates a standalone HTML report and a companion JSON file. Column values stay redacted unless explicitly selected for display.

## Use it with coding agents

Coding agents such as Codex and Claude Code can use RowEcho directly through the CLI, without a browser or extra service:

```sh
rowecho demo --json
```

For a real local test, set `ROWECHO_DSN` in the environment and use `--json` to emit one machine-readable JSON object on stdout:

```sh
rowecho run --local-dev --table public.orders --max-rows 250 --json -- \
  curl --fail-with-body -sS -X POST http://127.0.0.1:8000/test-checkout
```

Agents can read `events[].kind`, `events[].table` and `events[].changes`, then use the result as evidence in their tests and reports. See [agent instructions](AGENTS.md) and the [RowEcho skill](skills/rowecho/SKILL.md) for exact output, exit codes and safety guidance.

## What RowEcho does not do

RowEcho is an early-stage, local-development tool, not a production observability service or a sandbox. It compares net changes in selected small primary-key tables; concurrent writes cannot be attributed to a particular action, and transient or delayed effects may be missed. It does not roll back the action. The dashboard only targets local loopback HTTP services. Use a disposable database with non-sensitive test data, and review any command before running it.

See the [full usage guide](docs/usage.md#boundaries) for row caps, network limits, privacy, error behavior and test commands.

## Contributing

Have a real backend-testing use case? Try RowEcho and [open an issue](https://github.com/N-NeelPatel/rowecho/issues) with a reproduction, expected output or workflow suggestion. Focused fixes and tests are welcome.

```sh
python -m unittest discover -s tests -v
```

See [development and integration test instructions](docs/usage.md#boundaries) for PostgreSQL and browser tests.

## License

[MIT](LICENSE).

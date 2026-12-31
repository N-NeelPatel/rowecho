import argparse
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from urllib.request import Request, urlopen

from .core import CaptureError, Table, make_diff, parse_show, snapshot_postgres, table_name
from .report import html_report

def report_paths(path):
    """Preflight both destinations; exclusive writes still guard later races."""
    path = Path(path)
    if path.suffix.lower() != ".html":
        raise CaptureError("Choose a new .html output path; reports never overwrite existing files.")
    jsonpath = path.with_suffix(".json")
    if os.path.lexists(path) or os.path.lexists(jsonpath):
        raise CaptureError("Choose a new .html output path; reports never overwrite existing files.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise CaptureError("Report directory could not be created.") from None
    if not path.parent.is_dir() or not os.access(path.parent, os.W_OK | os.X_OK):
        raise CaptureError("Report directory is not writable.")
    return path, jsonpath


def save_report(path, report):
    path, jsonpath = report_paths(path)

    # Private files even if the caller explicitly opted into values.
    for filename, body in [(path, html_report(report)), (jsonpath, json.dumps(report, indent=2))]:
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
    print(f"Report: {path} | JSON: {jsonpath}")

def demo():
    # Entirely synthetic isolated local data, with a real HTTP call that mutates SQLite.
    with tempfile.TemporaryDirectory(prefix="rowecho-demo-") as directory:
        fname = str(Path(directory) / "demo.db")
        with sqlite3.connect(fname) as db:
            db.executescript("""
                CREATE TABLE orders(id INTEGER PRIMARY KEY, status TEXT, total_cents INTEGER);
                CREATE TABLE payments(id INTEGER PRIMARY KEY, order_id INTEGER, amount_cents INTEGER, event_id TEXT);
                INSERT INTO orders VALUES (42,'pending',4900);
                INSERT INTO payments VALUES (100,42,4900,'demo-payment-42');
            """)
        def capture():
            with sqlite3.connect(fname) as db:
                db.row_factory = sqlite3.Row
                return {"demo.orders": Table(("id",), [dict(r) for r in db.execute("SELECT * FROM orders")]),
                        "demo.payments": Table(("id",), [dict(r) for r in db.execute("SELECT * FROM payments")])}
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path != "/checkout/retry":
                    self.send_error(404)
                    return
                with sqlite3.connect(fname) as db:
                    db.execute("UPDATE orders SET status='paid' WHERE id=42")
                    db.execute("INSERT INTO payments VALUES (101,42,4900,'demo-payment-42')")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
            def log_message(self, *args):
                pass
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                before = capture()
                start = time.monotonic()
                with urlopen(Request(f"http://127.0.0.1:{server.server_port}/checkout/retry", data=b"", method="POST"), timeout=5) as resp:
                    status = resp.status
                elapsed = round((time.monotonic() - start) * 1000, 1)
                after = capture()
            finally:
                server.shutdown()
                thread.join()
        show = {(name, col) for name, table in after.items() for col in table.rows[0]}
        events = make_diff(before, after, show, b"synthetic-demo-only")
        # Explicit fixture invariant, not a general-purpose inference.
        duplicate = sum(r["event_id"] == "demo-payment-42" for r in after["demo.payments"].rows)
        return {"label": "Checkout retry", "demo": True, "result": f"HTTP {status} OK",
                "duration_ms": elapsed, "tables": sorted(before), "events": events,
                "checks": [{"label": "One payment per event ID (demo fixture)", "passed": duplicate == 1,
                            "detail": f"Expected 1 payment; observed {duplicate} for the same synthetic event ID."}]}

def run(args):
    dsn = os.environ.get("ROWECHO_DSN")
    if not dsn:
        raise CaptureError("Set ROWECHO_DSN to an isolated localhost test database.")
    if not args.local_dev:
        raise CaptureError("Confirm isolated test data with --local-dev.")
    names = sorted(set(table_name(n) for n in args.table))
    if not 1 <= len(names) <= 10 or not 1 <= args.max_rows <= 10000:
        raise CaptureError("Select 1–10 tables and a row cap between 1 and 10,000.")
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise CaptureError("Supply a command after --, for example curl localhost:8000/test.")
    show = parse_show(args.show, {".".join(n) for n in names})
    if not args.json:
        report_paths(args.output or "rowecho.html")
    before = snapshot_postgres(dsn, names, args.max_rows)
    # No shell, command stdout/stderr, env, URL or argv in report.
    start = time.monotonic()
    try:
        completed = subprocess.run(command, timeout=args.timeout, check=False,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise CaptureError("Command timed out and may have changed data. No report was produced. No rollback was performed.") from None
    except OSError:
        raise CaptureError("Command could not start. No report was produced.") from None
    elapsed = round((time.monotonic() - start) * 1000, 1)
    try:
        after = snapshot_postgres(dsn, names, args.max_rows)
        events = make_diff(before, after, show, secrets.token_bytes(32))
    except CaptureError as exc:
        raise CaptureError(f"Command already ran; after-capture failed: {exc} No rollback was performed.") from None
    report = {"label":"Local request", "demo":False, "result":f"Command exit {completed.returncode}",
              "duration_ms":elapsed, "tables":sorted(before), "events":events,
              "checks":[]}
    try:
        if args.json:
            print(json.dumps(report, ensure_ascii=True))
        else:
            save_report(args.output or "rowecho.html", report)
            print(f"{len(report['events'])} changed rows")
    except (CaptureError, OSError):
        detail = "report output failed" if args.json else "report output failed and files may be incomplete"
        raise CaptureError(f"Command already ran; {detail}. No rollback was performed.") from None
    return 1 if completed.returncode or (args.fail_on_change and report["events"]) else 0

def main(argv=None):
    parser = argparse.ArgumentParser(prog="rowecho", description="Git diff for backend actions")
    subs = parser.add_subparsers(dest="mode", required=True)
    d = subs.add_parser("demo", help="Run synthetic checkout retry and generate interactive report")
    d_mode = d.add_mutually_exclusive_group()
    d_mode.add_argument("--output", help="Create HTML and companion JSON report (default: rowecho-demo.html)")
    d_mode.add_argument("--json", action="store_true", help="Write only machine-readable JSON to stdout")
    u = subs.add_parser("ui", help="Open local browser dashboard")
    u.add_argument("--port",type=int,default=0)
    u.add_argument("--no-open",action="store_true")
    r = subs.add_parser("run", help="Capture local PostgreSQL before and after a command")
    r.add_argument("--table", action="append", required=True)
    r.add_argument("--show", action="append", default=[])
    r.add_argument("--max-rows", type=int, default=1000)
    r.add_argument("--timeout", type=float, default=30)
    r_mode = r.add_mutually_exclusive_group()
    r_mode.add_argument("--output", help="Create HTML and companion JSON report (default: rowecho.html)")
    r_mode.add_argument("--json", action="store_true", help="Write only machine-readable JSON to stdout")
    r.add_argument("--local-dev", action="store_true")
    r.add_argument("--fail-on-change", action="store_true")
    r.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.mode == "ui":
            from .ui import serve
            if not 0 <= args.port <= 65535:
                raise CaptureError("Port must be between 0 and 65535.")
            return serve(args.port,not args.no_open)
        if args.mode == "demo":
            if not args.json:
                report_paths(args.output or "rowecho-demo.html")
            report = demo()
            if args.json:
                print(json.dumps(report, ensure_ascii=True))
            else:
                save_report(args.output or "rowecho-demo.html", report)
            return 0
        if not 0 < args.timeout <= 300:
            raise CaptureError("Timeout must be between 0 and 300 seconds.")
        return run(args)
    except CaptureError as exc:
        print(f"rowecho: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("rowecho: report output failed.", file=sys.stderr)
        return 2

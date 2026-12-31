"""Regression tests for concrete runtime bugs found in the audit."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from rowecho.cli import main
from rowecho.core import CaptureError, Table, make_diff, snapshot_postgres
from rowecho.ui import request_local


class CliRegressions(unittest.TestCase):
    def test_invalid_output_does_not_run_action(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for case in ("existing-html", "existing-json", "bad-suffix", "dangling-link", "parent-file", "unnamed"):
                with self.subTest(case=case):
                    target = root / case
                    target.mkdir()
                    output = target / "report.html"
                    if case == "existing-html":
                        output.write_text("keep")
                    elif case == "existing-json":
                        output.with_suffix(".json").write_text("keep")
                    elif case == "bad-suffix":
                        output = target / "report.txt"
                    elif case == "dangling-link":
                        output.symlink_to(target / "missing")
                    elif case == "unnamed":
                        output = Path(".")
                    else:
                        blocked = target / "file"
                        blocked.write_text("keep")
                        output = blocked / "report.html"
                    marker = target / "action-ran"
                    command = [sys.executable, "-c", f"from pathlib import Path; Path({str(marker)!r}).touch()"]
                    stderr = io.StringIO()
                    with patch.dict(os.environ, {"ROWECHO_DSN": "postgresql://localhost/test"}), \
                         patch("rowecho.cli.snapshot_postgres", return_value={"public.orders": Table(("id",), [])}), \
                         contextlib.redirect_stderr(stderr):
                        code = main(["run","--local-dev","--table","public.orders","--output",str(output),"--",*command])
                    self.assertEqual(code, 2)
                    self.assertFalse(marker.exists(), "Side effect occurred despite invalid report destination")

    def test_output_collision_created_by_action_preserves_file(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/"report.html"
            command=[sys.executable,"-c",f"from pathlib import Path; Path({str(output)!r}).write_text('do not replace')"]
            stderr=io.StringIO()
            with patch.dict(os.environ, {"ROWECHO_DSN":"postgresql://localhost/test"}), \
                 patch("rowecho.cli.snapshot_postgres",return_value={"public.orders":Table(("id",),[])}), \
                 contextlib.redirect_stderr(stderr):
                code=main(["run","--local-dev","--table","public.orders","--output",str(output),"--",*command])
            self.assertEqual(code,2)
            self.assertEqual(output.read_text(),"do not replace")
            self.assertFalse(output.with_suffix(".json").exists())
            self.assertIn("already ran",stderr.getvalue())
            self.assertIn("rollback",stderr.getvalue())

    def test_timeout_warns_side_effects_may_have_occurred(self):
        with tempfile.TemporaryDirectory() as directory:
            marker=Path(directory)/"ran"
            command=[sys.executable,"-c",f"from pathlib import Path; import time; Path({str(marker)!r}).touch(); time.sleep(5)"]
            stderr=io.StringIO()
            with patch.dict(os.environ, {"ROWECHO_DSN":"postgresql://localhost/test"}), \
                 patch("rowecho.cli.snapshot_postgres",return_value={"public.orders":Table(("id",),[])}), \
                 contextlib.redirect_stderr(stderr):
                code=main(["run","--local-dev","--table","public.orders","--timeout","1","--json","--",*command])
            self.assertEqual(code,2)
            self.assertTrue(marker.exists())
            self.assertIn("may have changed data",stderr.getvalue())
            self.assertIn("rollback",stderr.getvalue())

    def test_after_snapshot_failure_warns_action_already_ran(self):
        with tempfile.TemporaryDirectory() as directory:
            marker=Path(directory)/"ran"
            command=[sys.executable,"-c",f"from pathlib import Path; Path({str(marker)!r}).touch()"]
            stderr=io.StringIO()
            with patch.dict(os.environ, {"ROWECHO_DSN":"postgresql://localhost/test"}), \
                 patch("rowecho.cli.snapshot_postgres",side_effect=[{"public.orders":Table(("id",),[])},CaptureError("row cap exceeded")]), \
                 contextlib.redirect_stderr(stderr):
                code=main(["run","--local-dev","--table","public.orders","--json","--",*command])
            self.assertEqual(code,2)
            self.assertTrue(marker.exists())
            self.assertIn("already ran",stderr.getvalue())
            self.assertIn("rollback",stderr.getvalue())
            self.assertIn("row cap exceeded",stderr.getvalue())


class HttpRegression(unittest.TestCase):
    def test_interim_headers_count_against_limit_and_switch_is_refused(self):
        for mode in ("too-large", "switch"):
            with self.subTest(mode=mode):
                class App(BaseHTTPRequestHandler):
                    protocol_version="HTTP/1.1"
                    def do_GET(self):
                        try:
                            if mode == "switch":
                                self.send_response_only(101)
                                self.end_headers()
                            else:
                                for _ in range(2):
                                    self.send_response_only(103)
                                    self.send_header("X-Hint", "x" * 18000)
                                    self.end_headers()
                                self.send_response(200)
                                self.send_header("Content-Length", "0")
                                self.end_headers()
                        except OSError:
                            pass
                    def log_message(self,*args): pass
                with HTTPServer(("127.0.0.1",0),App) as app:
                    thread=threading.Thread(target=app.serve_forever,daemon=True)
                    thread.start()
                    try:
                        expected="Protocol switching" if mode=="switch" else "32 KiB"
                        with self.assertRaisesRegex(CaptureError, expected):
                            request_local("GET",f"http://127.0.0.1:{app.server_port}/checkout","",-1)
                    finally:
                        app.shutdown()
                        thread.join()

    def test_early_hints_then_final_status(self):
        requests=[]
        class App(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def do_POST(self):
                requests.append(self.path)
                self.send_response_only(103)
                self.send_header("Link","</style.css>; rel=preload; as=style")
                self.end_headers()
                self.send_response(201)
                self.send_header("Content-Length","0")
                self.end_headers()
            def log_message(self,*args): pass
        with HTTPServer(("127.0.0.1",0),App) as app:
            thread=threading.Thread(target=app.serve_forever,daemon=True);thread.start()
            try:
                status=request_local("POST",f"http://127.0.0.1:{app.server_port}/checkout","{}",-1)
                self.assertEqual(status,201)
                self.assertEqual(requests,["/checkout"])
            finally:
                app.shutdown();thread.join()


@unittest.skipUnless(os.environ.get("ROWECHO_TEST_DSN"),"No disposable PostgreSQL DSN configured")
class PostgresRegressions(unittest.TestCase):
    def test_json_scalar_to_object_is_a_real_change(self):
        import psycopg
        from psycopg import sql
        import uuid
        dsn=os.environ["ROWECHO_TEST_DSN"]
        schema="jsonreg_"+uuid.uuid4().hex
        q=sql.Identifier(schema)
        with psycopg.connect(dsn,autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(q))
            try:
                conn.execute(sql.SQL("CREATE TABLE {}.capture(id int PRIMARY KEY,payload jsonb)").format(q))
                conn.execute(sql.SQL("INSERT INTO {}.capture VALUES(1,'1.5'::jsonb)").format(q))
                before=snapshot_postgres(dsn,[(schema,"capture")],10)
                conn.execute(sql.SQL("UPDATE {}.capture SET payload=%s::jsonb").format(q),('{"$float":"1.5"}',))
                after=snapshot_postgres(dsn,[(schema,"capture")],10)
                events=make_diff(before,after,{(schema+".capture","payload")},b"salt")
                self.assertEqual(len(events),1)
                self.assertEqual(events[0]["kind"],"updated")
                self.assertNotEqual(events[0]["changes"][0]["before"],events[0]["changes"][0]["after"])
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(q))

    def test_equivalent_numeric_primary_key_matches_same_row(self):
        import psycopg
        from psycopg import sql
        import uuid
        dsn=os.environ["ROWECHO_TEST_DSN"]
        schema="numreg_"+uuid.uuid4().hex
        q=sql.Identifier(schema)
        with psycopg.connect(dsn,autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(q))
            try:
                conn.execute(sql.SQL("CREATE TABLE {}.capture(id numeric PRIMARY KEY,status text)").format(q))
                conn.execute(sql.SQL("INSERT INTO {}.capture VALUES(1.0,'pending')").format(q))
                before=snapshot_postgres(dsn,[(schema,"capture")],10)
                conn.execute(sql.SQL("UPDATE {}.capture SET id=1.00,status='paid'").format(q))
                after=snapshot_postgres(dsn,[(schema,"capture")],10)
                events=make_diff(before,after,{(schema+".capture","status")},b"salt")
                self.assertEqual([event["kind"] for event in events],["updated"])
                self.assertEqual([c for c in events[0]["changes"] if c["column"]=="status"][0]["after"],"paid")
                # Equivalent scale alone is not a change. Preserve large keys exactly and canonicalize zero.
                conn.execute(sql.SQL("INSERT INTO {}.capture VALUES(0.0,'zero'),(1234567890123456789012345678901234567890.0,'large')").format(q))
                before=snapshot_postgres(dsn,[(schema,"capture")],10)
                conn.execute(sql.SQL("UPDATE {}.capture SET id=id::numeric(50,4)").format(q))
                after=snapshot_postgres(dsn,[(schema,"capture")],10)
                self.assertEqual(make_diff(before,after,set(),b"salt"),[])
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(q))

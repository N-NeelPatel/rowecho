import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from rowecho.core import Table, CaptureError, make_diff, table_name, parse_show, snapshot_postgres
from rowecho.cli import demo
from rowecho.report import html_report

class DiffTests(unittest.TestCase):
    def test_composite_keys_net_effect_redaction(self):
        name = "public.orders"
        before = {name: Table(("tenant","id"), [{"tenant":1,"id":2,"secret":"private-before","status":"pending"},{"tenant":2,"id":2,"status":"old"}])}
        after = {name: Table(("tenant","id"), [{"tenant":1,"id":2,"secret":"private-after","status":"paid"},{"tenant":3,"id":2,"status":"new"}])}
        events = make_diff(before, after, {(name,"status")}, b"fixed")
        self.assertEqual([x["kind"] for x in events], ["updated","deleted","inserted"])
        payload = json.dumps(events)
        self.assertNotIn("private-before", payload)
        self.assertNotIn("private-after", payload)
        self.assertIn("paid", payload)
        self.assertEqual(events, make_diff(before, after, {(name,"status")}, b"fixed"))

    def test_pk_changed_rejected(self):
        with self.assertRaises(CaptureError):
            make_diff({"x": Table(("id",), [])}, {"x": Table(("other",), [])}, set(), b"fixed")

    def test_duplicate_rejected(self):
        table = Table(("id",), [{"id":1}, {"id":1}])
        with self.assertRaises(CaptureError):
            make_diff({"x": table}, {"x": table}, set(), b"fixed")

    def test_no_change(self):
        t = {"x":Table(("id",), [{"id":1,"c":None}])}
        self.assertEqual(make_diff(t,t,set(),b"fixed"), [])

    def test_input_validation(self):
        self.assertEqual(table_name("orders"), ("public","orders"))
        with self.assertRaises(CaptureError):
            table_name("orders;drop")
        with self.assertRaises(CaptureError):
            parse_show(["public.other.secret"], {"public.orders"})

    def test_demo_actual_request_and_fixture(self):
        r = demo()
        self.assertEqual(r["result"], "HTTP 200 OK")
        self.assertEqual(sorted(x["kind"] for x in r["events"]), ["inserted","updated"])
        self.assertFalse(r["checks"][0]["passed"])
        html = html_report(r)
        self.assertIn("FIXTURE CHECK FAILED", html)
        self.assertIn("paid", html)

    def test_html_escaping(self):
        r = demo()
        r["label"] = "<script>danger</script>"
        self.assertIn("&lt;script&gt;danger",html_report(r))
        self.assertNotIn("<script>danger",html_report(r))

    def test_cli_and_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"report.html"
            args = [sys.executable,"-m","rowecho","demo","--output",str(path)]
            self.assertEqual(subprocess.run(args, capture_output=True).returncode,0)
            self.assertTrue(path.is_file())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertTrue(path.with_suffix(".json").is_file())
            self.assertEqual(subprocess.run(args, capture_output=True).returncode,2)

    @unittest.skipUnless(os.environ.get("ROWECHO_TEST_DSN"), "No disposable PostgreSQL DSN configured")
    def test_postgres_fixture(self):
        import psycopg
        import uuid
        dsn=os.environ["ROWECHO_TEST_DSN"]
        schema="rowecho_"+uuid.uuid4().hex
        with psycopg.connect(dsn,autocommit=True) as conn:
            from psycopg import sql
            q=sql.Identifier(schema)
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(q))
            try:
                conn.execute(sql.SQL("CREATE TABLE {}.orders(id int PRIMARY KEY,status text)").format(q))
                conn.execute(sql.SQL("INSERT INTO {}.orders VALUES(1,'pending')").format(q))
                before=snapshot_postgres(dsn,[(schema,"orders")],10)
                conn.execute(sql.SQL("UPDATE {}.orders SET status='paid'").format(q))
                after=snapshot_postgres(dsn,[(schema,"orders")],10)
                changes=make_diff(before,after,{(schema+".orders","status")},b"salt")
                self.assertEqual(changes[0]["changes"][0]["after"],"paid")
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(q))

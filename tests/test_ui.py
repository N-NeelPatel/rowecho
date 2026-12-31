import http.client
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from rowecho.core import CaptureError
from rowecho.ui import LocalServer, parse_target, request_local, MAX_REQUEST

class TestUI(unittest.TestCase):
    def setUp(self):
        self.ui=LocalServer()
        self.thread=threading.Thread(target=self.ui.serve_forever,daemon=True)
        self.thread.start()
    def tearDown(self):
        self.ui.shutdown()
        self.ui.server_close()
        self.thread.join()
    def request(self,path,data=None,**overrides):
        headers={"Origin":self.ui.origin,"X-RowEcho-Token":self.ui.token,"Content-Type":"application/json"}
        headers.update(overrides)
        c=http.client.HTTPConnection("127.0.0.1",self.ui.server_port,timeout=20)
        try:
            c.request("GET" if data is None else "POST",path,body=None if data is None else json.dumps(data),headers=headers)
            res=c.getresponse()
            return res.status,res.read(),dict(res.getheaders())
        finally:
            c.close()
    def test_dashboard_and_demo(self):
        status,body,headers=self.request("/")
        self.assertEqual(status,200)
        self.assertIn(b'01 / CONNECT',body)
        self.assertIn(b'03 / CAPTURE',body)
        self.assertEqual(headers["Cache-Control"],"no-store")
        status,body,_=self.request("/api/demo",{})
        self.assertEqual(status,200)
        payload=json.loads(body)
        self.assertEqual(payload["report"]["result"],"HTTP 200 OK")
        self.assertEqual(len(payload["report"]["events"]),2)
        self.assertIn("FIXTURE CHECK FAILED",payload["html"])
    def test_csrf_and_host(self):
        for overrides in [{"Origin":"https://evil.example"},{"Origin":"null"},{"X-RowEcho-Token":"wrong"},{"Host":"evil.example"}]:
            self.assertEqual(self.request("/api/demo",{},**overrides)[0],403)
        self.assertEqual(self.request("/",Host="evil.example")[0],403)
    def test_validation(self):
        self.assertEqual(self.request("/api/capture",{"dsn":"postgresql://x@localhost/db"})[0],400)
        self.assertEqual(self.request("/api/demo",{},**{"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.request("/api/demo",{"x":"x"*70000})[0],400)
        self.assertEqual(self.request("/other",{})[0],404)
    def test_invalid_targets(self):
        for url in ["http://example.com:8000","http://127.0.0.1.evil.com:8000","http://localhost:80",
                    f"http://localhost:{self.ui.server_port}", "https://localhost:8000",
                    "http://alice:pw@localhost:8000","http://localhost:8000/a\nX: y",
                    "http://localhost:8000//example.com","http://localhost:8000/a#x", "http://localhost"]:
            with self.subTest(url=url),self.assertRaises(CaptureError):
                parse_target(url,self.ui.server_port)
        self.assertEqual(parse_target("http://localhost:8000/a?q=1",1),(8000,"/a?q=1"))
    def test_redirect_is_not_followed(self):
        hits=[]
        class App(BaseHTTPRequestHandler):
            def do_POST(self):
                hits.append(self.path)
                self.send_response(302)
                self.send_header("Location","http://127.0.0.1:1/never")
                self.end_headers()
            def log_message(self,*args): pass
        with HTTPServer(("127.0.0.1",0),App) as app:
            t=threading.Thread(target=app.serve_forever,daemon=True)
            t.start()
            try:
                url=f"http://localhost:{app.server_port}/test"
                self.assertEqual(request_local("POST",url,"{}",self.ui.server_port),302)
                self.assertEqual(hits,["/test"])
                with self.assertRaises(CaptureError): request_local("GET",url,"{}",self.ui.server_port)
                with self.assertRaises(CaptureError): request_local("POST",url,"x"*(MAX_REQUEST+1),self.ui.server_port)
                self.assertEqual(hits,["/test"])
            finally:
                app.shutdown();t.join()
    @unittest.skipUnless(os.environ.get("ROWECHO_TEST_DSN"),"No disposable PostgreSQL DSN")
    def test_postgres_dashboard_real_http(self):
        import psycopg
        from psycopg import sql
        import uuid
        dsn=os.environ["ROWECHO_TEST_DSN"]
        schema="ui_"+uuid.uuid4().hex
        q=sql.Identifier(schema)
        with psycopg.connect(dsn,autocommit=True) as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(q))
            try:
                c.execute(sql.SQL("CREATE TABLE {}.orders(id int PRIMARY KEY,status text,secret text)").format(q))
                c.execute(sql.SQL("INSERT INTO {}.orders VALUES(1,'pending','sensitive-cell')").format(q))
                class App(BaseHTTPRequestHandler):
                    def do_POST(self):
                        with psycopg.connect(dsn) as db:
                            db.execute(sql.SQL("UPDATE {}.orders SET status='paid',secret='other-secret'").format(q))
                        self.send_response(200);self.end_headers()
                    def log_message(self,*args): pass
                with HTTPServer(("127.0.0.1",0),App) as app:
                    t=threading.Thread(target=app.serve_forever,daemon=True);t.start()
                    try:
                        req={"dsn":dsn,"local_dev":True}
                        status,body,_=self.request("/api/tables",req)
                        self.assertEqual(status,200,body)
                        self.assertIn({"name":schema+".orders","columns":["id","status","secret"]},json.loads(body)["tables"])
                        req.update({"tables":[schema+".orders"],"show":[schema+".orders.status"],"method":"POST",
                                    "url":f"http://localhost:{app.server_port}/some-private-path","body":"private-request-body"})
                        status,body,_=self.request("/api/capture",req)
                        self.assertEqual(status,200,body)
                        payload=json.loads(body)
                        self.assertEqual(payload["report"]["result"],"HTTP 200")
                        self.assertEqual(len(payload["report"]["events"]),1)
                        changes={x["column"]:x for x in payload["report"]["events"][0]["changes"]}
                        self.assertEqual(changes["status"]["after"],"paid")
                        self.assertEqual(changes["secret"]["before"],"[redacted]")
                        for forbidden in [dsn,"sensitive-cell","other-secret","private-request-body","some-private-path"]:
                            self.assertNotIn(forbidden,body.decode())
                    finally:
                        app.shutdown();t.join()
            finally:
                c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(q))

"""Local web UI and bounded loopback HTTP capture; no shell operations."""
import json
import re
import secrets
import socket
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit
from .core import CaptureError, discover_tables, make_diff, parse_show, snapshot_postgres, table_name
from .report import html_report

MAX_FORM = 64 * 1024
MAX_REQUEST = 16 * 1024
MAX_HEADERS = 32 * 1024
MAX_REPORT = 2 * 1024 * 1024
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}

def parse_target(url, self_port):
    if not isinstance(url, str) or len(url) > 2048 or not all(33 <= ord(c) < 127 for c in url):
        raise CaptureError("Enter an ASCII HTTP URL with no spaces or control characters.")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise CaptureError("Invalid loopback URL.") from None
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost")
            or parsed.username is not None or parsed.password is not None
            or parsed.fragment or "#" in url or port is None or not 1024 <= port <= 65535
            or port == self_port):
        raise CaptureError("Only http://localhost:PORT or http://127.0.0.1:PORT on another unprivileged port is supported.")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        raise CaptureError("Invalid local request path.")
    return port, path

def request_local(method, url, body, self_port):
    """Send one bounded HTTP request; never follow redirects or retain body."""
    if method not in METHODS or not isinstance(body, str):
        raise CaptureError("Invalid HTTP method or body.")
    raw = body.encode("utf-8")
    if len(raw) > MAX_REQUEST or (method in ("GET","HEAD") and raw):
        raise CaptureError("Request body must be at most 16 KiB; GET/HEAD bodies are unsupported.")
    port, path = parse_target(url, self_port)
    headers = (f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
               f"Connection: close\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n\r\n").encode("ascii")
    deadline = time.monotonic() + 10
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.settimeout(max(.01, deadline-time.monotonic()))
            sock.sendall(headers + raw)
            data = bytearray()
            consumed = 0
            while True:
                # A request may receive interim 100/103 headers first. Bound
                # the aggregate headers, even if several arrive in one read.
                boundary = data.find(b"\r\n\r\n")
                if boundary >= 0:
                    first_line = data[:boundary].split(b"\r\n", 1)[0]
                    consumed += boundary + 4
                    del data[:boundary+4]
                    match = re.fullmatch(rb"HTTP/1\.[01] ([1-5][0-9][0-9])(?: .*)?", first_line)
                    if not match or consumed > MAX_HEADERS:
                        raise CaptureError("Unsupported HTTP response; request may already have changed data.")
                    status = int(match.group(1))
                    if status == 101:
                        raise CaptureError("Protocol switching is unsupported; request may already have changed data.")
                    if status >= 200:
                        return status
                    continue
                left = deadline - time.monotonic()
                remaining = MAX_HEADERS - consumed - len(data)
                if left <= 0 or remaining <= 0:
                    raise CaptureError("Response headers timed out or exceeded 32 KiB; request may already have changed data.")
                sock.settimeout(left)
                chunk = sock.recv(min(4096, remaining))
                if not chunk:
                    raise CaptureError("Incomplete HTTP response; request may already have changed data.")
                data.extend(chunk)
    except CaptureError:
        raise
    except OSError:
        raise CaptureError("Local request failed or timed out; it may already have changed data.") from None

def connection_fields(data):
    if data.get("local_dev") is not True:
        raise CaptureError("Confirm this is an isolated local development database.")
    dsn = data.get("dsn")
    if not isinstance(dsn,str) or not 1 <= len(dsn) <= 4096:
        raise CaptureError("Enter a local PostgreSQL connection string.")
    # Accept only ordinary credentials/connection settings in the browser flow.
    try:
        import psycopg
        params = psycopg.conninfo.conninfo_to_dict(dsn)
    except ImportError:
        raise CaptureError('Install PostgreSQL support: pip install -e ".[postgres]"') from None
    except Exception:
        raise CaptureError("Invalid PostgreSQL connection string.") from None
    if (set(params) - {"host","port","dbname","user","password","sslmode"}
            or params.get("host") not in ("localhost","127.0.0.1","::1")
            or not params.get("dbname")):
        raise CaptureError("Use an explicit loopback database and ordinary connection credentials only.")
    return dsn

def capture(data, self_port):
    dsn = connection_fields(data)
    tables = data.get("tables")
    show = data.get("show",[])
    cap = data.get("max_rows",1000)
    if (not isinstance(tables,list) or not 1 <= len(tables) <= 10
            or not all(isinstance(t,str) for t in tables)
            or not isinstance(show,list) or len(show)>200 or not all(isinstance(c,str) for c in show)
            or type(cap) is not int or not 1 <= cap <= 1000):
        raise CaptureError("Choose 1–10 tables, optional columns and up to 1,000 rows per table.")
    names = sorted(set(table_name(t) for t in tables))
    visible = parse_show(show, {".".join(n) for n in names})
    method, url, body = data.get("method"), data.get("url"), data.get("body","")
    # Validate the action before first capture; no request is sent on validation failure.
    parse_target(url, self_port)
    if not isinstance(method,str) or method not in METHODS or not isinstance(body,str) or len(body.encode("utf-8")) > MAX_REQUEST or (method in ("GET","HEAD") and body):
        raise CaptureError("Invalid method or body (16 KiB maximum; no GET/HEAD body).")
    before = snapshot_postgres(dsn,names,cap)
    start = time.monotonic()
    status = request_local(method,url,body,self_port)
    elapsed = round((time.monotonic()-start)*1000,1)
    try:
        after = snapshot_postgres(dsn,names,cap)
        events = make_diff(before,after,visible,secrets.token_bytes(32))
    except CaptureError:
        raise CaptureError("After-snapshot failed; the local request has already been sent. No rollback was performed.") from None
    return {"label":"Local HTTP request","demo":False,"result":f"HTTP {status}",
            "duration_ms":elapsed,"tables":sorted(before),"events":events,"checks":[]}

class LocalServer(HTTPServer):
    def __init__(self,port=0):
        super().__init__(("127.0.0.1",port), Handler)
        self.origin=f"http://127.0.0.1:{self.server_port}"
        self.token=secrets.token_urlsafe(32)
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(15)
        return sock,addr

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def respond(self,status,body,content_type):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
    def j(self,status,value):
        self.respond(status,json.dumps(value,ensure_ascii=True).encode(),"application/json; charset=utf-8")
    def valid_host(self):
        return self.headers.get_all("Host",[]) == [f"127.0.0.1:{self.server.server_port}"]
    def do_GET(self):
        if not self.valid_host():
            self.j(403,{"error":"Invalid host."})
        elif self.path == "/":
            self.respond(200, dashboard(self.server.token).encode(),"text/html; charset=utf-8")
        else:
            self.j(404,{"error":"Not found."})
    def do_POST(self):
        if (not self.valid_host() or self.headers.get_all("Origin",[]) != [self.server.origin]
                or self.headers.get_all("X-RowEcho-Token",[]) != [self.server.token]):
            self.j(403,{"error":"Invalid local origin or request token."})
            return
        if self.path not in ("/api/demo","/api/tables","/api/capture"):
            self.j(404,{"error":"Not found."})
            return
        if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Type") != "application/json":
            self.j(415,{"error":"Expected bounded JSON request."})
            return
        try:
            lengths=self.headers.get_all("Content-Length",[])
            if len(lengths)!=1 or not re.fullmatch(r"[0-9]{1,6}",lengths[0]):
                raise ValueError()
            size=int(lengths[0])
            if not 0 < size <= MAX_FORM:
                raise ValueError()
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError()
        except (ValueError, OSError, UnicodeError):
            self.j(400,{"error":"Invalid or oversized JSON request."})
            return
        try:
            if self.path == "/api/tables":
                self.j(200,{"tables":discover_tables(connection_fields(data))})
                return
            if self.path == "/api/demo":
                from .cli import demo
                report=demo()
            else:
                report=capture(data,self.server.server_port)
            rendered=html_report(report)
            if len(rendered.encode()) + len(json.dumps(report).encode()) > MAX_REPORT:
                raise CaptureError("Report exceeds 2 MiB. Select fewer tables or reveal fewer values. No rollback was performed.")
            self.j(200,{"report":report,"html":rendered})
        except CaptureError as exc:
            self.j(400,{"error":str(exc)})
        except Exception:
            self.j(500,{"error":"Capture failed. A submitted action may have changed data; no rollback was performed."})

def serve(port=0,open_browser=True):
    with LocalServer(port) as server:
        print(f"RowEcho is running at {server.origin}",flush=True)
        if open_browser:
            try:
                webbrowser.open(server.origin)
            except Exception:
                pass
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("RowEcho stopped.")
    return 0

def dashboard(token, preview=None):
    # Offline preview uses only synthetic fixture data and disables real requests.
    preview_json = json.dumps(preview).replace("<","\\u003c") if preview else "null"
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RowEcho | Local capture</title>
<style>
:root{color-scheme:light;--paper:#fff9ed;--card:#fffdf8;--ink:#211c1c;--muted:#665d58;--pink:#ff93ca;--green:#aee5bb;--line:#211c1c;--shadow:3px 3px 0 var(--ink)}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,sans-serif}main{max-width:1140px;margin:auto;padding:20px 24px 36px}
header{display:flex;align-items:center;justify-content:space-between;border-bottom:2px solid var(--ink);padding-bottom:13px;gap:10px}.brand{font-weight:900;font-size:25px;letter-spacing:-1.2px}.accent{display:inline-grid;place-items:center;background:var(--pink);color:var(--ink);border:2px solid;width:31px;height:30px;line-height:1;border-radius:6px;margin-right:6px;font-size:20px}.badge{font:700 10px ui-monospace,monospace;padding:7px 9px;border:1.5px solid var(--ink);border-radius:99px;background:var(--green);white-space:nowrap}
h1{font-size:clamp(30px,5vw,52px);line-height:.99;letter-spacing:-2.2px;margin:3px 0 12px;max-width:650px}p{color:var(--muted)}.intro{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(220px,1fr);gap:20px;align-items:center;padding:28px 0 20px}.intro p{max-width:620px;margin:8px 0}.eyebrow{font:800 11px ui-monospace,monospace;text-transform:uppercase;letter-spacing:.6px}
.demo-card{background:var(--pink);border:2px solid;border-radius:10px;padding:17px;box-shadow:var(--shadow)}.demo-card strong{font-size:18px}.demo-card p{color:var(--ink);font-size:13px;margin:4px 0 11px}
button{font:700 13px system-ui,sans-serif;border:2px solid var(--ink);cursor:pointer;border-radius:7px;color:var(--ink);transition:transform .1s,box-shadow .1s}.primary{background:var(--ink);color:white;padding:10px 16px;box-shadow:2px 2px 0 var(--pink)}.demo-card .primary{background:var(--card);color:var(--ink);box-shadow:var(--shadow);width:100%}.secondary{background:var(--card);padding:8px 13px;box-shadow:2px 2px 0 var(--ink)}button:hover:enabled{transform:translate(-1px,-1px)}button:disabled{opacity:.5;cursor:not-allowed;box-shadow:none}button:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #9f3f80;outline-offset:2px}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px}.panel{background:var(--card);border:2px solid var(--ink);border-radius:10px;padding:17px 18px;box-shadow:var(--shadow);min-width:0}.panel h2{font-size:20px;letter-spacing:-.5px;margin:0 0 6px}.step{font:800 10px ui-monospace,monospace;display:inline-block;background:var(--pink);border:1.5px solid;border-radius:5px;padding:4px 7px;margin-bottom:8px}.panel p{font-size:13px;margin:5px 0 9px}.field{display:block;margin:9px 0;font-weight:650;font-size:12px}input:not([type=checkbox]),textarea,select{background:#fff;border:1.5px solid var(--ink);border-radius:6px;color:var(--ink);padding:9px;width:100%;font:13px ui-monospace,monospace;margin-top:5px}textarea{min-height:65px;resize:vertical}input:disabled,textarea:disabled,select:disabled{opacity:.65;background:#efebe4}input[type=checkbox]{accent-color:var(--ink)}.confirm{display:flex;align-items:flex-start;font-size:12px;color:var(--muted);gap:7px;margin:10px 0}.confirm input{margin-top:4px}.status{font-size:12px;color:var(--muted);margin-left:8px}.table-list{max-height:190px;overflow:auto;min-height:54px}.empty{display:flex;align-items:center;border:1.5px dashed #9a9087;border-radius:6px;background:#f8f1e4;padding:12px;color:var(--muted);font-size:13px}.table-card{background:white;border:1.5px solid var(--ink);border-radius:6px;margin:6px 0;padding:7px;overflow-wrap:anywhere}.column{display:block;font-size:12px;color:var(--muted);margin-left:22px}.table-card summary{cursor:pointer;color:var(--muted);font-size:12px;margin:5px 0 0 22px}.row{display:grid;grid-template-columns:110px minmax(0,1fr);gap:10px}.last{grid-column:1/-1}.note{background:#fff0b9;color:var(--ink);border:1.5px solid var(--ink);padding:7px 10px;border-radius:6px;font-size:12px}.security-strip{display:flex;flex-wrap:wrap;gap:7px;margin:10px 0}.security-strip span{font:700 10px ui-monospace,monospace;border:1px solid var(--ink);padding:4px 7px;border-radius:99px;background:#f3e9d8}.error{background:#ffdce3;border:2px solid var(--ink);color:var(--ink);padding:12px;border-radius:8px;white-space:pre-wrap;overflow-wrap:anywhere}.report{margin-top:20px;scroll-margin-top:10px}.report-top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}.report h2{font-size:22px;margin:0;letter-spacing:-.6px}.actions{display:flex;gap:8px;flex-wrap:wrap}iframe{border:2px solid var(--ink);width:100%;height:clamp(480px,77vh,740px);border-radius:10px;margin-top:10px;background:var(--paper);box-shadow:var(--shadow)}[hidden]{display:none!important}footer{font-size:11px;color:var(--muted);margin-top:24px}
@media(max-width:700px){main{padding:14px 13px 28px}.intro{grid-template-columns:1fr;gap:12px;padding:20px 0 16px}.grid{grid-template-columns:1fr}.panel{padding:14px}.row{grid-template-columns:85px minmax(0,1fr)}.brand{font-size:22px}.badge{font-size:9px}iframe{height:70vh;min-height:450px}.status{display:block;margin:7px 0}.actions button{font-size:12px}}
@media(prefers-reduced-motion:reduce){button{transition:none}}
</style></head><body><main><header><div class="brand"><span class="accent">R</span> RowEcho.</div><span class="badge" id="mode-badge">LOCAL WORKSPACE</span></header>
<div class="intro"><div><div class="eyebrow">Before → request → after</div><h1>See what your API actually did.</h1><p>Compare local PostgreSQL rows before and after one HTTP request. No cloud. No credentials saved.</p></div><div class="demo-card"><strong>Try it in seconds.</strong><p>A real local request with simulated checkout data. No database or setup required.</p><button class="primary" id="demo">Try checkout demo →</button><span class="status" id="demo-status" role="status"></span></div></div>
<p class="note" id="preview-note" hidden>Offline visual preview. Try the synthetic demo here; run <code>rowecho ui</code> to connect to a real local database.</p>
<div class="grid">
<section class="panel"><span class="step">01 / CONNECT</span><h2>Local PostgreSQL</h2><p>Use a read-only connection to a disposable test database.</p>
<label class="field">Connection URL<input id="dsn" type="password" spellcheck="false" autocomplete="off" placeholder="postgresql://user:password@localhost/test_db"></label>
<label class="confirm"><input id="local" type="checkbox">This is isolated local development data, not production.</label>
<button class="secondary" id="connect">Find tables →</button><span class="status" id="connection-status" role="status">Not connected</span></section>
<section class="panel"><span class="step">02 / SELECT</span><h2>Choose what to watch</h2><p>Only tables with a primary key and SELECT permission are offered. All cell values are redacted unless you reveal a column.</p><div id="tables" class="table-list"><div class="empty">Connect to a database to choose tables.</div></div><div class="security-strip"><span id="selection-count">0 / 10 selected</span><span>Values redacted by default</span></div><label class="field">Maximum rows per table<input type="number" id="cap" min="1" max="1000" value="1000"></label></section>
<section class="panel last"><span class="step">03 / CAPTURE</span><h2>Send one local request</h2><p>HTTP loopback targets only. Response status is retained; URL, body and response contents are not exported. No redirects or arbitrary commands.</p>
<div class="row"><label class="field">Method<select id="method"><option>GET</option><option selected>POST</option><option>PUT</option><option>PATCH</option><option>DELETE</option><option>HEAD</option></select></label><label class="field">Local HTTP URL<input type="url" id="url" spellcheck="false" autocomplete="off" placeholder="http://localhost:8000/checkout"></label></div>
<label class="field">Optional JSON body<textarea id="body" spellcheck="false" placeholder='{"order_id":42}'></textarea></label>
<p class="note">The request can actually change your local data. RowEcho observes before/after state; it does not undo side effects or attribute concurrent writes.</p>
<div class="security-strip"><span>Loopback only</span><span>16 KiB request</span><span>1,000 rows / table</span><span>10s request limit</span></div><button class="primary" id="capture" disabled>Capture changes →</button><span class="status" id="run-status" role="status">Connect and select tables to start.</span>
</section></div>
<p class="error" id="error" role="alert" hidden></p>
<section class="report" id="result" hidden><div class="report-top"><div><h2>Capture result</h2><span class="status" id="result-summary"></span></div><div class="actions"><button class="secondary" id="html-download">Download HTML</button><button class="secondary" id="json-download">Download JSON</button></div></div><iframe title="Captured database changes" id="report-frame" sandbox="allow-scripts"></iframe></section>
<footer>RowEcho · early-stage local tool · No persistence of connection details · Reports show net changes, not a transaction trace · No rollback.</footer></main>
<script>
const token=__TOKEN__, preview=__PREVIEW__;
const $=id=>document.getElementById(id);
let report=null, html=null, busy=false, connected=false;
const selected=()=>[...document.querySelectorAll(".selected-table:checked")];
function error(message){$('error').textContent=message;$('error').hidden=!message}
function fields(){return {dsn:$('dsn').value,local_dev:$('local').checked}}
function updateControls(){
 const count=selected().length;
 $('selection-count').textContent=count+' / 10 selected';
 $('capture').disabled=busy||!!preview||!connected||count<1||count>10;
 $('demo').disabled=busy;
 $('connect').disabled=busy||!!preview;
 if(!busy&&!report) $('run-status').textContent=count>10?'Select at most 10 tables.':connected&&count?'Ready to capture.':'Connect and select tables to start.';
 for(const id of ['dsn','local','url','method','cap'])$(id).disabled=busy||!!preview;
 $('body').disabled=busy||!!preview||['GET','HEAD'].includes($('method').value);
 document.querySelectorAll('.selected-table').forEach(c=>c.disabled=busy);
 document.querySelectorAll('.column-select').forEach(c=>c.disabled=busy||!c.closest('.table-card').querySelector('.selected-table').checked);
}
function setBusy(value){busy=value;document.querySelector('main').setAttribute('aria-busy',String(value));updateControls()}
function resetConnection(){connected=false;$('tables').textContent='';const empty=document.createElement('div');empty.className='empty';empty.textContent='Connect to a database to choose tables.';$('tables').append(empty);$('connection-status').textContent='Not connected';updateControls()}
$('dsn').addEventListener('input',resetConnection);$('local').addEventListener('change',resetConnection);
$('method').addEventListener('change',()=>{if(['GET','HEAD'].includes($('method').value))$('body').value='';updateControls()});

async function api(path,data){
 const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-RowEcho-Token':token},body:JSON.stringify(data),cache:'no-store'});
 const obj=await response.json();if(!response.ok)throw new Error(obj.error||'Request failed.');return obj;
}
function showResult(obj){report=obj.report;html=obj.html;$('report-frame').srcdoc=html;$('result-summary').textContent=report.events.length+' changed rows · '+report.result+(report.demo?' · Synthetic demo':'');$('result').hidden=false;$('result').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});}
function clearResult(){report=null;html=null;$('result').hidden=true;$('report-frame').srcdoc='';}
function fail(e){error(e.message||'Request failed.');$('error').scrollIntoView({block:'nearest'});}
function addTables(tables){
 $('tables').replaceChildren();
 if(!tables.length){$('tables').textContent='No selectable primary-key tables found.';return}
 for(const t of tables){
  const box=document.createElement('div');box.className='table-card';
  const label=document.createElement('label'), cb=document.createElement('input');cb.type='checkbox';cb.className='selected-table';cb.value=t.name;
  label.append(cb,' '+t.name);box.append(label);
  const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Reveal non-sensitive fields (optional)';details.append(summary);
  for(const col of t.columns){if(!/^[A-Za-z_][A-Za-z_0-9]*$/.test(col))continue;const cl=document.createElement('label'),c=document.createElement('input');cl.className='column';c.type='checkbox';c.className='column-select';c.value=t.name+'.'+col;c.disabled=true;cl.append(c,' '+col);details.append(cl)}
  cb.addEventListener('change',()=>{details.querySelectorAll('input').forEach(c=>{c.disabled=!cb.checked;if(!cb.checked)c.checked=false});updateControls()});box.append(details);$('tables').append(box)
 }
}
$('connect').onclick=async()=>{if(busy)return;setBusy(true);error('');$('connection-status').textContent='Connecting…';$('tables').textContent='';connected=false;try{const data=await api('/api/tables',fields());addTables(data.tables);connected=true;$('connection-status').textContent=data.tables.length+' eligible tables'}catch(e){resetConnection();fail(e)}finally{setBusy(false)}};
$('capture').onclick=async()=>{if(busy)return;setBusy(true);error('');clearResult();$('run-status').textContent='Capturing…';try{const tables=[...document.querySelectorAll('.selected-table:checked')].map(c=>c.value),show=[...document.querySelectorAll('.column-select:checked')].map(c=>c.value);showResult(await api('/api/capture',{...fields(),tables,show,max_rows:Number($('cap').value),method:$('method').value,url:$('url').value,body:$('body').value}));$('run-status').textContent='Done'}catch(e){$('run-status').textContent='Capture stopped';fail(e)}finally{setBusy(false)}};
$('demo').onclick=async()=>{if(busy)return;setBusy(true);$('demo-status').textContent='Running demo…';error('');clearResult();try{showResult(preview||await api('/api/demo',{}));$('demo-status').textContent='Demo complete'}catch(e){$('demo-status').textContent='Demo stopped';fail(e)}finally{setBusy(false)}};
function download(filename,type,value){const blob=new Blob([value],{type}),link=document.createElement('a'),url=URL.createObjectURL(blob);link.href=url;link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
$('html-download').onclick=()=>{if(html)download('rowecho-capture.html','text/html',html)};
$('json-download').onclick=()=>{if(report)download('rowecho-capture.json','application/json',JSON.stringify(report,null,2))};
if(preview){$('preview-note').hidden=false;$('mode-badge').textContent='OFFLINE PREVIEW'}
setBusy(false)
</script></body></html>""".replace("__TOKEN__",json.dumps(token)).replace("__PREVIEW__",preview_json)

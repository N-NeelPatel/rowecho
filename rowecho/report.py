"""Offline report; no external assets, scripts, or network requests."""
from collections import Counter
from html import escape
import json

def e(value):
    return escape(str(value), quote=True)

def display(value, present):
    if not present:
        return "—"
    if isinstance(value, str):
        return e(value)
    return e(json.dumps(value, ensure_ascii=False))

def html_report(report):
    counts = Counter(x["kind"] for x in report["events"])
    checks = "".join(
        f'<aside class="check {"pass" if c["passed"] else "fail"}"><strong>{"PASS" if c["passed"] else "FIXTURE CHECK FAILED"} · {e(c["label"])}</strong><br>{e(c["detail"])}</aside>'
        for c in report["checks"])
    events = []
    for event in report["events"]:
        rows = "".join(f'<tr><th>{e(c["column"])}</th><td class="old">{display(c["before"],c["before_present"])}</td><td class="new">{display(c["after"],c["after_present"])}</td></tr>' for c in event["changes"])
        events.append(f'<details class="event {e(event["kind"])}" open data-kind="{e(event["kind"])}"><summary><span class="kind">{e(event["kind"])}</span><b>{e(event["table"])}</b><small>row {e(event["row"])}</small><span class="right">{len(event["changes"])} fields</span></summary><div class="body"><table><thead><tr><th>Column</th><th>Before</th><th>After</th></tr></thead><tbody>{rows}</tbody></table></div></details>')
    cards = "".join(f'<button class="metric {kind}" data-filter="{kind}" aria-pressed="false"><span>{label}</span><strong>{counts[kind]}</strong></button>' for kind, label in [("inserted","Inserted"),("updated","Updated"),("deleted","Deleted")])
    mode = "SYNTHETIC DEMO · SQLITE" if report["demo"] else "LOCAL POSTGRESQL · SELECTED TABLES"
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>RowEcho — {e(report["label"])}</title>
<style>
:root{{--bg:#0b111c;--panel:#121d2c;--line:#29384b;--text:#e9f0f7;--muted:#9cb0c6;--green:#70e5ab;--red:#ff8c95;--amber:#ffd28a;--cyan:#9bccfa}}*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at 70% 0,#1a2e46 0,transparent 50%),var(--bg);color:var(--text);font:16px/1.5 system-ui,sans-serif}}main{{max-width:1100px;margin:auto;padding:36px 24px 60px}}header{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding-bottom:18px}}.brand{{font-weight:800;font-size:24px;letter-spacing:-.8px}}.logo{{color:var(--green)}}.pill{{font:11px/1.3 ui-monospace,monospace;background:#243349;color:var(--cyan);padding:8px 10px;border-radius:5px}}h1{{font-size:clamp(32px,5vw,52px);line-height:1.1;letter-spacing:-2px;margin:34px 0 6px}}p{{color:var(--muted);margin:8px 0}}.timeline{{display:flex;gap:12px;align-items:center;margin:25px 0;flex-wrap:wrap;font-size:13px}}.step{{border:1px solid var(--line);border-radius:12px;padding:12px 18px;background:var(--panel)}}.arrow{{color:var(--muted)}}.status{{color:var(--green)}}.metrics{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:20px 0}}.metric{{border:1px solid var(--line);background:var(--panel);border-radius:14px;text-align:left;padding:18px;color:var(--text);cursor:pointer}}.metric:hover,.metric[aria-pressed=true]{{border-color:var(--cyan);background:#18283a}}.metric span{{display:block;color:var(--muted)}}.metric strong{{font-size:40px;font-weight:650}}.inserted strong,.inserted .kind{{color:var(--green)}}.updated strong,.updated .kind{{color:var(--amber)}}.deleted strong,.deleted .kind{{color:var(--red)}}.check{{padding:14px 18px;border-radius:10px;margin:0 0 22px;border:1px solid #a14d59;background:#381e28;color:#ffc7c7;font-size:14px}}.check.pass{{border-color:#2a7050;background:#183829;color:var(--green)}}.section{{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap}}h2{{font-size:22px;margin:12px 0}}.reset{{background:transparent;color:var(--cyan);border:0;cursor:pointer;padding:10px;font-size:14px}}.event{{background:var(--panel);border:1px solid var(--line);border-radius:12px;margin:10px 0;overflow:hidden}}summary{{padding:14px 18px;cursor:pointer;display:flex;gap:14px;align-items:center;flex-wrap:wrap;list-style:none}}summary::before{{content:'▸';color:var(--muted)}}details[open] summary::before{{content:'▾'}}.kind{{font:12px ui-monospace,monospace;text-transform:uppercase}}small,.right{{color:var(--muted);font-size:12px}}.right{{margin-left:auto}}.body{{overflow-x:auto;border-top:1px solid var(--line)}}table{{width:100%;border-collapse:collapse;text-align:left;font:13px/1.6 ui-monospace,monospace}}th,td{{padding:11px 18px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere;min-width:100px;max-width:420px}}thead th{{font:12px system-ui;color:var(--muted)}}tbody th{{font-weight:500}}.old{{background:#2d202d;color:#f4b7bc}}.new{{background:#17302e;color:#9be9c2}}footer{{margin-top:25px;color:var(--muted);font-size:12px}}[hidden]{{display:none!important}}@media(max-width:550px){{main{{padding:20px 12px}}.brand{{font-size:20px}}.metric{{padding:12px}}.metric strong{{font-size:28px}}th,td{{padding:8px}}.pill{{font-size:9px}}}}
</style></head><body><main><header><div class="brand"><span class="logo">↳</span> rowecho<span class="logo">.</span></div><span class="pill">{mode}</span></header>
<h1>{e(report["label"])}</h1><p>See what happened after the request, not just what it returned.</p>
<div class="timeline"><span class="step">① Before snapshot</span><span class="arrow">→</span><span class="step">② <span class="status">{e(report["result"])}</span> · {e(report["duration_ms"])} ms</span><span class="arrow">→</span><span class="step">③ After snapshot</span></div>
<div class="metrics">{cards}</div>{checks}
<div class="section"><h2>Changes · {len(report["events"])} rows</h2><button class="reset">Show all changes</button></div><p>Selected tables: {e(", ".join(report["tables"]))}. Select a card to filter, or expand a row for field-level changes.</p>
<div id="events">{"".join(events) or '<p>No changed rows in selected tables.</p>'}</div>
<footer>Local report · Row identifiers are run-scoped hashes · Values hidden unless explicitly selected (demo data is synthetic). Before/after snapshots do not attribute concurrent activity to this request. No network assets.</footer></main>
<script>
const cards=[...document.querySelectorAll('[data-filter]')]; const rows=[...document.querySelectorAll('[data-kind]')];
function filter(kind){{cards.forEach(c=>c.setAttribute('aria-pressed',String(c.dataset.filter===kind)));rows.forEach(r=>r.hidden=!!kind&&r.dataset.kind!==kind)}}
cards.forEach(c=>c.addEventListener('click',()=>filter(c.getAttribute('aria-pressed')==='true'?null:c.dataset.filter)));document.querySelector('.reset').addEventListener('click',()=>filter(null));
</script></body></html>"""

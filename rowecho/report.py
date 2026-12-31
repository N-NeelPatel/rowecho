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
:root{{--paper:#fff9ed;--card:#fffdf8;--ink:#211c1c;--muted:#665d58;--pink:#ff93ca;--green:#b8edbe;--red:#ffd1d8;--amber:#ffe7a7}}*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.45 system-ui,sans-serif}}main{{max-width:1070px;margin:auto;padding:16px 19px 24px}}header{{display:flex;justify-content:space-between;gap:8px;align-items:center;border-bottom:2px solid;padding-bottom:10px}}.brand{{font-weight:900;font-size:21px;letter-spacing:-.8px}}.logo{{display:inline-grid;place-items:center;background:var(--pink);border:1.5px solid;width:26px;height:24px;border-radius:5px;margin-right:5px;font-size:15px}}.pill{{font:700 10px ui-monospace,monospace;background:#f2e6d2;padding:5px 8px;border:1.5px solid;border-radius:99px}}h1{{font-size:clamp(28px,4vw,40px);line-height:1.05;letter-spacing:-1.7px;margin:14px 0 4px}}p{{color:var(--muted);margin:5px 0;font-size:13px}}.timeline{{display:flex;gap:7px;align-items:center;margin:13px 0;flex-wrap:wrap;font-size:12px}}.step{{border:1.5px solid;border-radius:6px;padding:7px 11px;background:var(--card)}}.status{{font-weight:800}}.metrics{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:12px 0}}.metric{{border:2px solid var(--ink);background:var(--card);border-radius:8px;text-align:left;padding:9px 12px;color:var(--ink);cursor:pointer;box-shadow:2px 2px 0 var(--ink)}}.metric:hover,.metric[aria-pressed=true]{{background:var(--pink)}}.metric span{{display:block;font-weight:700;font-size:12px}}.metric strong{{font-size:30px;font-weight:850;line-height:1.15}}.inserted strong{{color:#1c6a33}}.updated strong{{color:#805817}}.deleted strong{{color:#8e2837}}.check{{padding:9px 12px;border-radius:7px;margin:0 0 10px;border:1.5px solid var(--ink);background:var(--red);color:var(--ink);font-size:12px}}.check.pass{{background:var(--green)}}.section{{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap}}h2{{font-size:18px;margin:6px 0;letter-spacing:-.4px}}.reset{{background:white;color:var(--ink);border:1.5px solid;border-radius:5px;cursor:pointer;padding:5px 8px;font-size:11px;font-weight:700}}.event{{background:var(--card);border:1.5px solid var(--ink);border-radius:7px;margin:7px 0;overflow:hidden}}summary{{padding:8px 10px;cursor:pointer;display:flex;gap:8px;align-items:center;flex-wrap:wrap;list-style:none}}summary::before{{content:'▸';color:var(--muted)}}details[open] summary::before{{content:'▾'}}.kind{{font:800 10px ui-monospace,monospace;text-transform:uppercase;border:1px solid var(--ink);padding:3px 5px;border-radius:4px}}.inserted .kind{{background:var(--green)}}.updated .kind{{background:var(--amber)}}.deleted .kind{{background:var(--red)}}small,.right{{color:var(--muted);font-size:10px}}.right{{margin-left:auto}}.body{{overflow-x:auto;border-top:1.5px solid var(--ink)}}table{{width:100%;border-collapse:collapse;text-align:left;font:12px/1.45 ui-monospace,monospace}}th,td{{padding:6px 10px;border-bottom:1px solid #d8cebd;vertical-align:top;overflow-wrap:anywhere;min-width:78px;max-width:380px}}thead th{{font:700 11px system-ui;color:var(--muted)}}tbody th{{font-weight:500}}.old{{background:#ffe8eb;color:#802d39}}.new{{background:#d9f5da;color:#205c32}}footer{{margin-top:13px;color:var(--muted);font-size:11px}}[hidden]{{display:none!important}}button:focus-visible,summary:focus-visible{{outline:3px solid #a0437b;outline-offset:2px}}@media(max-width:550px){{main{{padding:12px 10px}}.brand{{font-size:18px}}.metric{{padding:8px}}.metric strong{{font-size:25px}}th,td{{padding:6px}}.pill{{font-size:8px}}.right{{margin-left:0}}}}
</style></head><body><main><header><div class="brand"><span class="logo">R</span> RowEcho.</div><span class="pill">{mode}</span></header>
<h1>{e(report["label"])}</h1><p>See what happened after the request, not just what it returned.</p>
<div class="timeline"><span class="step">1. Before snapshot</span><span class="arrow">→</span><span class="step">2. <span class="status">{e(report["result"])}</span> · {e(report["duration_ms"])} ms</span><span class="arrow">→</span><span class="step">3. After snapshot</span></div>
<div class="metrics">{cards}</div>{checks}
<div class="section"><h2>Changes · {len(report["events"])} rows</h2><button class="reset">Show all changes</button></div><p>Selected tables: {e(", ".join(report["tables"]))}. Select a card to filter, or expand a row for field-level changes.</p>
<div id="events">{"".join(events) or '<p>No changed rows in selected tables.</p>'}</div><p id="filter-empty" hidden>No rows match this filter.</p>
<footer>Local report · Row identifiers are run-scoped hashes · Values hidden unless explicitly selected (demo data is synthetic). Before/after snapshots do not attribute concurrent activity to this request. No network assets.</footer></main>
<script>
const cards=[...document.querySelectorAll('[data-filter]')]; const rows=[...document.querySelectorAll('[data-kind]')];
function filter(kind){{cards.forEach(c=>c.setAttribute('aria-pressed',String(c.dataset.filter===kind)));rows.forEach(r=>r.hidden=!!kind&&r.dataset.kind!==kind);document.querySelector('#filter-empty').hidden=!kind||rows.some(r=>!r.hidden)}}
cards.forEach(c=>c.addEventListener('click',()=>filter(c.getAttribute('aria-pressed')==='true'?null:c.dataset.filter)));document.querySelector('.reset').addEventListener('click',()=>filter(null));
</script></body></html>"""

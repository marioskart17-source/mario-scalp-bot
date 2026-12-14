"""Local dashboard for the XAUUSD candle bot. DEMO ONLY. Opens in your browser at http://127.0.0.1:8002
Run:  python -m scalp_lab.dashboard        (or double-click start_scalp_dashboard.bat)
Listens on 127.0.0.1 only (this PC), POST calls are checked so other websites cannot press the buttons."""
from __future__ import annotations
import argparse, json, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .runner import BotRunner

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mario Scalp Bot</title><style>
:root{--bg:#f4f5f7;--card:#fff;--ink:#14171f;--mute:#667085;--line:#e4e7ec;--good:#0a8f5a;--bad:#d1334a;--accent:#2f5bea}
@media (prefers-color-scheme:dark){:root{--bg:#0e1116;--card:#171b22;--ink:#eef1f6;--mute:#98a2b3;--line:#262c36;--good:#35c486;--bad:#ff6b81;--accent:#6c8cff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,Segoe UI,sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding:20px 16px 48px}
header{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;margin-bottom:16px}
h1{font-size:20px;margin:0}.badge{font-size:12px;font-weight:700;letter-spacing:.04em;padding:4px 10px;border-radius:99px;background:var(--accent);color:#fff}
.pill{display:inline-flex;align-items:center;gap:6px;font-weight:600}.dot{width:10px;height:10px;border-radius:50%;background:var(--mute)}
.on .dot{background:var(--good);box-shadow:0 0 0 4px color-mix(in srgb,var(--good) 25%,transparent)}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(165px,1fr))}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.k{color:var(--mute);font-size:12px;text-transform:uppercase;letter-spacing:.05em}.v{font-size:19px;font-weight:700;margin-top:2px;font-variant-numeric:tabular-nums}
.good{color:var(--good)}.bad{color:var(--bad)}
.controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:14px 0}
button{font:inherit;font-weight:700;border:0;border-radius:10px;padding:12px 22px;cursor:pointer;color:#fff}
#start{background:var(--good)}#stop{background:var(--bad)}button:disabled{opacity:.4;cursor:not-allowed}
.settings{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(120px,1fr))}
label{font-size:12px;color:var(--mute);display:block}input,select{width:100%;padding:8px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink);font:inherit}
.msg{padding:10px 14px;border-radius:10px;margin:10px 0;font-weight:600}.err{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}.warn{background:color-mix(in srgb,#d99100 18%,transparent)}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);font-size:14px}th{color:var(--mute);font-size:12px;text-transform:uppercase}
.two{display:grid;gap:12px;grid-template-columns:1fr 1fr}@media(max-width:760px){.two{grid-template-columns:1fr}}
.log{font:12.5px/1.6 ui-monospace,Consolas,monospace;color:var(--mute);max-height:230px;overflow:auto}
h2{font-size:15px;margin:0 0 8px}small{color:var(--mute)}svg{width:100%;height:150px}
</style></head><body><div class="wrap">
<header><div><h1>Mario Scalp Bot <span class="badge">DEMO ONLY</span></h1><small>XAUUSD scalper: stacks up to 5 buys on a green candle or 5 sells on a red one, stop-loss on every position, closes on a small reversal</small></div>
<div id="status" class="pill"><span class="dot"></span><span id="stxt">Stopped</span></div></header>
<div id="alert"></div>
<div class="card"><div class="controls"><button id="start">Start bot</button><button id="stop" disabled>Stop bot</button>
<small id="acct"></small></div>
<div class="controls" style="margin-top:0"><small>Presets:</small><button type="button" id="p1" style="background:var(--accent);padding:8px 14px">Careful (5 x 0.01)</button><button type="button" id="p2" style="background:#b7791f;padding:8px 14px">Video-style (10 x 0.02, basket)</button></div>
<div class="settings" id="settings">
<div><label>Mode</label><select id="mode"><option value="stack" selected>Tick stacker</option><option value="candle">Candle</option></select></div>
<div><label>Candle colour timeframe</label><select id="tf"><option selected>M1</option><option>M5</option><option>M15</option></select></div>
<div><label>Lot per position</label><input id="lot" type="number" step="0.01" min="0.01" max="0.05" value="0.01"></div>
<div><label>Stop loss ($/oz)</label><input id="sl" type="number" step="0.1" min="0.5" value="0.8"></div>
<div><label>Reward : risk</label><select id="rr"><option value="3" selected>1 : 3</option><option value="4">1 : 4</option><option value="5">1 : 5</option></select></div>
<div><label>Max stacked positions</label><input id="max_stack" type="number" min="1" max="10" value="5"></div>
<div><label>Reversal lock ($)</label><input id="reverse" type="number" step="0.05" min="0.05" value="0.3"></div>
<div><label>Close after (seconds)</label><input id="max_hold_s" type="number" min="5" value="90"></div>
<div><label>Daily loss cap ($)</label><input id="max_daily_loss" type="number" min="1" value="20"></div>
<div><label>Basket target ($)</label><input id="basket_tp" type="number" step="0.5" min="0" value="0"></div>
<div><label>Basket stop ($)</label><input id="basket_sl" type="number" step="0.5" min="0" value="0"></div>
<div><label>Safety stop per position ($/oz)</label><input id="disaster_sl" type="number" step="0.5" min="0" value="0"></div>
<div><label>Seconds between entries</label><input id="step_s" type="number" step="0.1" min="0.2" value="2"></div>
<div><label>Equity stop (% of start)</label><input id="equity_stop_pct" type="number" min="0" value="15"></div>
<div><label>Candle mode: take profit ($)</label><input id="tp" type="number" step="0.5" min="0.5" value="2.4"></div>
<div><label>Candle mode: close after (candles)</label><input id="max_hold" type="number" min="1" value="3"></div></div>
<small id="riskline"></small></div>
<div style="height:12px"></div>
<div class="grid">
<div class="card"><div class="k">Net profit (all time)</div><div class="v" id="net">$0.00</div></div>
<div class="card"><div class="k">Today</div><div class="v" id="today">$0.00</div></div>
<div class="card"><div class="k">Trades / win rate</div><div class="v" id="wr">0 / 0%</div></div>
<div class="card"><div class="k">Wins / losses</div><div class="v" id="wl">0 / 0</div></div>
<div class="card"><div class="k">Avg win / avg loss</div><div class="v" id="avg">0 / 0</div></div>
<div class="card"><div class="k">Worst trade / drawdown</div><div class="v" id="worst">0 / 0</div></div>
<div class="card"><div class="k">Balance / equity</div><div class="v" id="bal">-</div></div>
<div class="card"><div class="k">Open trade</div><div class="v" id="open">none</div></div></div>
<div style="height:12px"></div>
<div class="card"><h2>Cumulative profit</h2><svg id="chart" viewBox="0 0 600 150" preserveAspectRatio="none"></svg></div>
<div style="height:12px"></div>
<div class="two"><div class="card"><h2>Recent trades</h2><table><thead><tr><th>Time (UTC)</th><th>Side</th><th>Entry</th><th>Closed by</th><th>P/L</th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="card"><h2>Activity</h2><div class="log" id="log"></div></div></div>
<p><small>Past results are not a promise. Our tests of candle-direction rules lost money after costs, so expect losses on average. Stacking 5 positions multiplies both wins and losses. Demo account only. Not financial advice.</small></p>
</div><script>
const $=id=>document.getElementById(id), money=v=>(v<0?'-':'')+'$'+Math.abs(v).toFixed(2);
const cls=(el,v)=>{el.classList.toggle('good',v>0);el.classList.toggle('bad',v<0)};
async function api(path,body){const r=await fetch(path,{method:body?'POST':'GET',headers:{'X-Scalp':'1','Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});return r.json()}
const IDS=['mode','tf','lot','sl','rr','max_stack','reverse','max_hold_s','max_daily_loss','tp','max_hold','basket_tp','basket_sl','disaster_sl','step_s','equity_stop_pct'];
const PRE={p1:{mode:'stack',tf:'M1',lot:0.01,sl:0.8,rr:3,max_stack:5,reverse:0.3,max_hold_s:90,max_daily_loss:20,basket_tp:0,basket_sl:0,disaster_sl:0,step_s:2,equity_stop_pct:15},p2:{mode:'stack',tf:'M1',lot:0.02,sl:0.8,rr:3,max_stack:10,reverse:0.3,max_hold_s:120,max_daily_loss:30,basket_tp:4,basket_sl:10,disaster_sl:4,step_s:0.5,equity_stop_pct:15}};
function preset(k){for(const f in PRE[k])$(f).value=PRE[k][f];riskline()}
$('p1').onclick=()=>preset('p1');$('p2').onclick=()=>preset('p2');
function settings(){const o={};IDS.forEach(k=>o[k]=$(k).tagName==='SELECT'&&k!=='mode'&&k!=='tf'?+$(k).value:($(k).type==='number'?+$(k).value:$(k).value));return o}
function riskline(){const l=+$('lot').value,sl=+$('sl').value,n=+$('max_stack').value,rr=+$('rr').value,bs=+$('basket_sl').value,bt=+$('basket_tp').value;let t;if(bs>0){t=`Basket mode: up to ${n} positions x ${l} lots (${(n*l).toFixed(2)} lots total). The whole basket closes at +$${bt} or -$${bs} (plus spread and slippage). Daily loss cap $${$('max_daily_loss').value}, equity stop ${$('equity_stop_pct').value}%.`}else{const risk=n*sl*l*100;t=`A full stack of ${n} positions risks about $${risk.toFixed(2)} if every stop is hit (plus spread) and aims for about $${(risk*rr).toFixed(2)} (1:${rr}). Daily loss cap $${$('max_daily_loss').value}.`}$('riskline').textContent=t}
IDS.forEach(k=>$(k).addEventListener('input',riskline));
$('start').onclick=async()=>{$('start').disabled=true;const r=await api('/api/start',settings());if(r.error)alert(r.error);refresh()};
$('stop').onclick=async()=>{$('stop').disabled=true;await api('/api/stop',{});refresh()};
function draw(c){const s=$('chart');if(!c.length){s.innerHTML='';return}const mn=Math.min(0,...c),mx=Math.max(0,...c),r=(mx-mn)||1,n=c.length;
const pts=c.map((v,i)=>[(n==1?300:i*600/(n-1)).toFixed(1),(140-(v-mn)/r*130).toFixed(1)]),z=(140-(0-mn)/r*130).toFixed(1);
s.innerHTML=`<line x1="0" x2="600" y1="${z}" y2="${z}" stroke="currentColor" opacity=".2" stroke-dasharray="4"/><polyline fill="none" stroke="var(--accent)" stroke-width="2.5" points="${pts.map(p=>p.join(',')).join(' ')}"/>`}
let first=true;
async function refresh(){try{const d=await api('/api/status'),s=d.state,t=d.stats,td=d.today;
$('status').classList.toggle('on',s.running);$('stxt').textContent=s.running?'Running':'Stopped';
$('start').disabled=s.running;$('stop').disabled=!s.running;IDS.forEach(k=>$(k).disabled=s.running);
if(first||s.running){const st=d.settings;for(const k in st)if($(k)&&first)$(k).value=st[k];first=false;riskline()}
$('acct').textContent=s.account?('Demo account '+s.account+(s.started_at?' | started '+s.started_at+' UTC':'')):'';
let a='';if(s.error)a+=`<div class="msg err">${s.error}</div>`;if(s.halted)a+=`<div class="msg warn">${s.halted}</div>`;$('alert').innerHTML=a;
$('net').textContent=money(t.net);cls($('net'),t.net);$('today').textContent=money(td.net);cls($('today'),td.net);
$('wr').textContent=t.trades+' / '+t.win_pct+'%';$('wl').textContent=t.wins+' / '+t.losses;$('avg').textContent=money(t.avg_win)+' / '+money(t.avg_loss);
$('worst').textContent=money(t.worst)+' / '+money(-t.max_drawdown);$('bal').textContent=s.balance==null?'-':money(s.balance).replace('-','')+' / '+money(s.equity||0).replace('-','');
$('open').textContent=s.open?(s.open.side+' @ '+(+s.open.entry).toFixed(2)):'none';draw(t.curve);
$('rows').innerHTML=d.recent.map(r=>`<tr><td>${r.utc.slice(5,16)}</td><td>${r.side}</td><td>${(+r.entry).toFixed(2)}</td><td>${r.close_reason}</td><td class="${+r.pnl_money>=0?'good':'bad'}">${money(+r.pnl_money)}</td></tr>`).join('')||'<tr><td colspan="5"><small>No trades yet.</small></td></tr>';
$('log').innerHTML=d.events.map(e=>'<div>'+e+'</div>').join('')||'<small>Nothing yet. Press Start.</small>'}catch(e){$('stxt').textContent='Dashboard server not reachable'}}
refresh();setInterval(refresh,2000);
</script></body></html>"""


def make_handler(runner: BotRunner, port: int):
    allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/api/status":
                self._send(200, json.dumps(runner.snapshot()).encode())
            else:
                self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            origin = self.headers.get("Origin")
            if self.headers.get("X-Scalp") != "1" or (origin and origin not in allowed):
                return self._send(403, b'{"error":"forbidden"}')
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                body = {}
            try:
                if self.path == "/api/start":
                    runner.start(body)
                elif self.path == "/api/stop":
                    threading.Thread(target=runner.stop, daemon=True).start()
                else:
                    return self._send(404, b'{"error":"not found"}')
                self._send(200, b'{"ok":true}')
            except ValueError as e:
                self._send(200, json.dumps({"error": str(e)}).encode())
    return H


def serve(runner: BotRunner, port: int = 8002, open_browser: bool = True) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(runner, port))
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--port", type=int, default=8002); ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    r = BotRunner()
    print(f"Mario Scalp Bot dashboard: http://127.0.0.1:{a.port}   (DEMO ONLY). Press Ctrl+C to quit.")
    s = serve(r, a.port, not a.no_browser)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    r.stop(); print("Bye.")

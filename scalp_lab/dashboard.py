"""Local dashboard for the XAUUSD scalper (Mario AI design). DEMO ONLY. Opens at http://127.0.0.1:8002
Run:  python -m scalp_lab.dashboard        (or double-click start_scalp_dashboard.bat)
Listens on 127.0.0.1 only (this PC). POST calls are checked so other websites cannot press the buttons.
The page reads real data from MT5 (read-only) and from results/candle_bot_trades.csv."""
from __future__ import annotations
import argparse, json, os, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from . import prefs as prefs_mod
from .btrun import STRATS, Job
from .feed import Feed
from .runner import BotRunner, clean_settings
from .shadow import ShadowLab, VARIANTS

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")


def make_handler(runner: BotRunner, port: int, feed: Feed | None = None):
    allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    feed = feed or Feed(runner)
    job = Job(on_done=lambda m: runner.event(m, 'backtest'))
    shadow = ShadowLab(runner.mt5)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def _json(self, obj) -> None:
            self._send(200, json.dumps(obj).encode())

        def do_GET(self):
            u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path in ("/", "/index.html"):
                with open(WEB, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            elif u.path == "/api/status":
                self._json(runner.snapshot())
            elif u.path == "/api/account":
                self._json(feed.account())
            elif u.path == "/api/positions":
                self._json(feed.positions())
            elif u.path == "/api/candles":
                self._json(feed.candles(q.get("symbol", "XAUUSD").upper(), q.get("tf", "M15").upper(), int(q.get("n", 110) or 110)))
            elif u.path == "/api/trades":
                self._json(dict(trades=runner.trades()[-5000:]))
            elif u.path == "/api/prefs":
                self._json(prefs_mod.load())
            elif u.path == "/api/backtest":
                self._json(dict(job.state, strategies={k: v[0] for k, v in STRATS.items()}))
            elif u.path == "/api/shadow":
                self._json(dict(shadow.status(), variants=list(VARIANTS)))
            elif u.path == "/api/report":
                p = os.path.join("results", "replay_report.txt")
                self._json(dict(text=open(p, encoding="utf-8", errors="replace").read()[:30000] if os.path.exists(p) else ""))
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
                elif self.path == "/api/backtest/run":
                    job.start(str(body.get("strategy", "")), int(body.get("months", 6)), float(body.get("initial", 10000)),
                              float(body.get("lot", 0.01)))
                elif self.path == "/api/shadow/start":
                    shadow.start()
                elif self.path == "/api/shadow/stop":
                    shadow.stop()
                elif self.path == "/api/prefs":
                    bot = clean_settings(body["bot"]) if isinstance(body.get("bot"), dict) else None
                    prefs_mod.save(bot, body.get("ui") if isinstance(body.get("ui"), dict) else None)
                    if bot is not None and not runner.state["running"]:
                        runner.settings = bot
                else:
                    return self._send(404, b'{"error":"not found"}')
                self._send(200, b'{"ok":true}')
            except (ValueError, TypeError, KeyError) as e:
                self._json({"error": str(e)})
    return H


def serve(runner: BotRunner, port: int = 8002, open_browser: bool = True) -> ThreadingHTTPServer:
    try:
        saved = prefs_mod.load().get("bot")
        if saved:
            runner.settings = clean_settings(saved)
    except ValueError:
        pass
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(runner, port))
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--port", type=int, default=8002); ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    r = BotRunner()
    print(f"Mario AI dashboard: http://127.0.0.1:{a.port}   (DEMO ONLY). Press Ctrl+C to quit.")
    s = serve(r, a.port, not a.no_browser)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    r.stop(); print("Bye.")

import json, threading, urllib.request
from scalp_lab.dashboard import make_handler
from scalp_lab.feed import Feed
from scalp_lab.runner import BotRunner
from http.server import ThreadingHTTPServer
from tests.fake_mt5 import FakeMT5


def get(port, path):
    return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}{path}").read())


def test_api_endpoints(tmp_path):
    r = BotRunner(mt5=FakeMT5(), log_path=str(tmp_path / "t.csv"), poll_s=0.01)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(r, 0, Feed(r, str(tmp_path / "meta.json"))))
    port = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        a = get(port, "/api/account")
        assert a["connected"] and a["demo"] and a["start_balance"] == 1000.0
        c = get(port, "/api/candles?symbol=XAUUSD&tf=M15&n=60")
        assert c["connected"] and len(c["candles"]) >= 3 and len(c["candles"][0]) == 5
        assert get(port, "/api/candles?symbol=BTCUSD&tf=M15")["connected"] is False       # not on the allow-list
        assert get(port, "/api/candles?symbol=XAUUSD&tf=W9")["connected"] is False
        assert get(port, "/api/positions")["connected"]
        assert "signals" in get(port, "/api/status") and "trades" in get(port, "/api/trades")
        html = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        assert "Mario AI" in html and "Search pairs" in html
    finally:
        srv.shutdown()

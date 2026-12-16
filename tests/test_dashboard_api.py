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


def test_prefs_and_backtest_endpoints(tmp_path, monkeypatch):
    import numpy as np, pandas as pd, time
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    rng = np.random.default_rng(1); n = 30000
    t = np.cumsum(rng.integers(100, 400, n)) / 1000.0 + 1_700_000_000; mid = 2000 + np.cumsum(rng.normal(0, 0.08, n))
    pd.DataFrame(dict(time_msc=(t * 1000).astype("int64"), bid=mid - .075, ask=mid + .075)).to_csv("data/ticks_XAUUSD.csv", index=False)
    r = BotRunner(mt5=FakeMT5(), log_path="results/t.csv", poll_s=0.01)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(r, 0, Feed(r, "results/meta.json")))
    port = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(path, body):
        rq = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                    headers={"X-Scalp": "1", "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(rq).read())
    try:
        assert post("/api/prefs", {"ui": {"theme": "light", "sound": True, "evil": 1}})["ok"]
        assert get(port, "/api/prefs")["ui"] == {"theme": "light", "sound": True}
        assert "error" in post("/api/prefs", {"bot": {"lot": 9}})                         # unsafe settings are refused
        assert post("/api/backtest/run", {"strategy": "nope"})["error"]
        assert post("/api/backtest/run", {"strategy": "stack_careful", "initial": 10000, "lot": 0.01})["ok"]
        for _ in range(100):
            st = get(port, "/api/backtest")
            if st["status"] != "running":
                break
            time.sleep(0.2)
        assert st["status"] == "done", st
        assert st["result"]["trades"] > 0 and len(st["result"]["log"]) <= 5 and st["result"]["curve"]
        assert any(e["kind"] == "backtest" for e in get(port, "/api/status")["events"])
    finally:
        srv.shutdown()

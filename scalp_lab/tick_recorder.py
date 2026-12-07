"""READ-ONLY tick recorder for the MT5 demo terminal (Windows). Places NO trades.
Run:  python -m scalp_lab.tick_recorder --symbol XAUUSD --out data/ticks_XAUUSD.csv
Stop with Ctrl+C. Leave MT5 open and logged in to your demo account."""
from __future__ import annotations
import argparse, csv, os, time


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--poll", type=float, default=0.05, help="seconds between checks")
    a = ap.parse_args()
    import MetaTrader5 as mt5                         # imported here so tests/analysis work without MT5
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    ai = mt5.account_info()
    if ai is None or ai.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        mt5.shutdown(); raise SystemExit("Not a DEMO account. Refusing to run.")
    mt5.symbol_select(a.symbol, True)
    new = not os.path.exists(a.out) or os.path.getsize(a.out) == 0
    last = None; n = 0
    with open(a.out, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_msc", "bid", "ask"])
        try:
            while True:
                t = mt5.symbol_info_tick(a.symbol)
                if t is not None and (t.time_msc, t.bid, t.ask) != last:
                    last = (t.time_msc, t.bid, t.ask); w.writerow(last); n += 1
                    if n % 200 == 0:
                        f.flush(); print(f"{n} ticks recorded", end="\r")
                time.sleep(a.poll)
        except KeyboardInterrupt:
            pass
    mt5.shutdown(); print(f"\nDone. {n} ticks -> {a.out}")


if __name__ == "__main__":
    main()

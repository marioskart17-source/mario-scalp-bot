"""XAUUSD candle bot: BUY after a green candle, SELL after a red one. DEMO ONLY. Not financial advice.

Rules (all configurable):
  - on every newly CLOSED candle: green -> buy, red -> sell (skip if the candle body is tiny or spread is wide)
  - every order has a hard stop-loss (your per-trade loss limit) and a small take-profit
  - a trade closes early when a closed candle turns against it ("any reverse closes it"), or after max-hold candles
  - one trade at a time, max trades per day, daily loss cap, STOP.txt kill switch, lot cap 0.05, demo accounts only

Run (Windows, from the mario-scalp-bot-main folder, MT5 open on the demo account, Algo Trading green):
  python -m scalp_lab.candle_bot --tf M5 --lot 0.01 --sl 3 --tp 2
"""
from __future__ import annotations
from .mt5util import order_send as _ord
import argparse, csv, os, time

MAGIC = 770078
MAX_LOT = 0.05


def signal_from_bar(o: float, c: float, min_body: float = 0.0) -> int:
    """+1 after a green candle, -1 after a red one, 0 for a doji / tiny body."""
    body = c - o
    return 1 if body > min_body else -1 if body < -min_body else 0


def should_close(side: int, o: float, c: float, bars_held: int, max_hold: int) -> str | None:
    """Close when a closed candle goes against the trade, or after max_hold candles."""
    if side == 1 and c < o:
        return "reversal"
    if side == -1 and c > o:
        return "reversal"
    if bars_held >= max_hold:
        return "max-hold"
    return None


def day_ok(trades: int, pnl: float, max_trades: int, max_loss: float) -> bool:
    return trades < max_trades and pnl > -max_loss


def main() -> None:
    ap = argparse.ArgumentParser(description="XAUUSD candle bot (demo only)")
    ap.add_argument("--symbol", default="XAUUSD"); ap.add_argument("--tf", default="M5", choices=["M1", "M5", "M15"])
    ap.add_argument("--lot", type=float, default=0.01)
    ap.add_argument("--sl", type=float, default=3.0, help="stop-loss distance in dollars per oz (your loss limit)")
    ap.add_argument("--tp", type=float, default=2.0, help="take-profit distance in dollars per oz")
    ap.add_argument("--min-body", type=float, default=0.0); ap.add_argument("--max-spread", type=float, default=0.40)
    ap.add_argument("--max-hold", type=int, default=3, help="close after this many candles")
    ap.add_argument("--max-trades-day", type=int, default=50); ap.add_argument("--max-daily-loss", type=float, default=20.0)
    a = ap.parse_args()
    import MetaTrader5 as mt5
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    ai = mt5.account_info()
    if ai is None or ai.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        mt5.shutdown(); raise SystemExit("Not a DEMO account. Refusing to run.")
    if a.lot > MAX_LOT:
        raise SystemExit(f"Lot above the safety cap {MAX_LOT}.")
    info = mt5.symbol_info(a.symbol)
    if info is None or not mt5.symbol_select(a.symbol, True):
        raise SystemExit(f"Symbol {a.symbol} not available.")
    tf = {"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15}[a.tf]
    fm = info.filling_mode
    fill = mt5.ORDER_FILLING_IOC if fm & 2 else mt5.ORDER_FILLING_FOK if fm & 1 else mt5.ORDER_FILLING_RETURN
    min_d = (info.trade_stops_level + 2) * info.point
    os.makedirs("results", exist_ok=True)
    logf = open("results/candle_bot_trades.csv", "a", newline=""); w = csv.writer(logf)
    if logf.tell() == 0:
        w.writerow(["utc", "side", "entry", "spread", "close_reason", "pnl_money"])
    print(f"DEMO account {ai.login}, balance {ai.balance}. Timeframe {a.tf}. Ctrl+C or STOP.txt to stop.")
    last_bar = None; cur = None; held = 0; day = None; trades = 0; pnl_day = 0.0

    def ours():
        return [x for x in (mt5.positions_get(symbol=a.symbol) or []) if x.magic == MAGIC]

    def close_ours(reason: str) -> None:
        nonlocal cur
        for pos in ours():
            tk = mt5.symbol_info_tick(a.symbol)
            _ord(mt5, dict(action=mt5.TRADE_ACTION_DEAL, symbol=a.symbol, volume=pos.volume,
                type=mt5.ORDER_TYPE_SELL if pos.type == 0 else mt5.ORDER_TYPE_BUY, position=pos.ticket,
                price=tk.bid if pos.type == 0 else tk.ask, deviation=20, magic=MAGIC,
                comment="candle_bot close", type_filling=fill))
        if cur:
            cur["reason"] = reason

    try:
        while True:
            if os.path.exists("STOP.txt"):
                print("STOP.txt found: closing our trade and exiting."); close_ours("kill"); break
            dkey = int(time.time() // 86400)
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0
            if cur and not ours():                                     # closed by stop / target / us
                deals = mt5.history_deals_get(position=cur["ticket"]) or []
                pnl = sum(x.profit + x.commission + x.swap for x in deals)
                pnl_day += pnl; trades += 1
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), cur["side"], cur["entry"],
                            cur["spr"], cur.get("reason", "broker sl/tp"), round(pnl, 2)]); logf.flush()
                print(f"closed ({cur.get('reason', 'broker sl/tp')}): {pnl:+.2f}   today {pnl_day:+.2f}"); cur = None
            rates = mt5.copy_rates_from_pos(a.symbol, tf, 0, 3)
            if rates is None or len(rates) < 3:
                time.sleep(0.5); continue
            bar = rates[-2]                                            # last CLOSED candle
            if last_bar is None:
                last_bar = bar["time"]
            elif bar["time"] != last_bar:                              # a new candle just closed
                last_bar = bar["time"]; o, c = float(bar["open"]), float(bar["close"])
                if cur:
                    held += 1
                    why = should_close(cur["s"], o, c, held, a.max_hold)
                    if why:
                        close_ours(why)
                if not ours() and not cur and day_ok(trades, pnl_day, a.max_trades_day, a.max_daily_loss):
                    s = signal_from_bar(o, c, a.min_body); tk = mt5.symbol_info_tick(a.symbol)
                    if s and tk and tk.ask - tk.bid <= a.max_spread:
                        px = tk.ask if s == 1 else tk.bid
                        r = _ord(mt5, dict(action=mt5.TRADE_ACTION_DEAL, symbol=a.symbol, volume=a.lot,
                            type=mt5.ORDER_TYPE_BUY if s == 1 else mt5.ORDER_TYPE_SELL, price=px,
                            sl=round(px - s * max(a.sl, min_d), info.digits), tp=round(px + s * max(a.tp, min_d), info.digits),
                            deviation=20, magic=MAGIC, comment="candle_bot", type_filling=fill))
                        if r is not None and r.retcode == mt5.TRADE_RETCODE_DONE:
                            time.sleep(0.3); mine = ours()
                            if mine:
                                cur = dict(ticket=mine[0].ticket, s=s, side="buy" if s == 1 else "sell",
                                           entry=r.price, spr=round(tk.ask - tk.bid, 3)); held = 0
                                print(f"opened {cur['side']} at {r.price}")
                        else:
                            print("order rejected:", None if r is None else (r.retcode, r.comment))
            if pnl_day <= -a.max_daily_loss:
                print("Daily loss cap reached. Standing down for today."); close_ours("loss cap"); time.sleep(60)
            time.sleep(0.5)
    except KeyboardInterrupt:
        close_ours("ctrl-c")
    logf.close(); mt5.shutdown(); print("Stopped.")


if __name__ == "__main__":
    main()

"""Signals use ONLY the closed candle i. The backtester enters at the open of candle i+1."""
from __future__ import annotations
import numpy as np
import pandas as pd


def candle_signals(df: pd.DataFrame, trend_n: int = 0, session: list | None = None,
                   min_body: float = 0.0) -> np.ndarray:
    """+1 after a green candle, -1 after a red one, 0 otherwise.
    trend_n>0: only trade WITH the trend (close vs SMA(trend_n) of closed bars).
    session=[start_hour,end_hour) in UTC: only signal on candles that close inside it."""
    o, c = df["open"].to_numpy(), df["close"].to_numpy()
    sig = np.zeros(len(df), dtype=np.int8)
    body = c - o
    sig[body > min_body] = 1
    sig[body < -min_body] = -1
    if trend_n > 0:
        sma = pd.Series(c).rolling(trend_n).mean().to_numpy()
        ok_up = c > sma
        ok_dn = c < sma
        sig = np.where((sig == 1) & ok_up, 1, np.where((sig == -1) & ok_dn, -1, 0)).astype(np.int8)
    if session:
        h = df["timestamp"].dt.hour.to_numpy()
        inside = (h >= session[0]) & (h < session[1])
        sig = np.where(inside, sig, 0).astype(np.int8)
    return sig
